"""cocotb testbench for ``rtl/eth_10_100_top.v``, the digital top level,
through its test-only top ``verification/eth_top_tb.v``: the top twice, the
PHY under test (``u_a``) and a link partner (``u_b``), joined by the channel
that file and this bench make between them.

The claims under test (issue #51; proposed spec rows 5 to 7, 10 and 21,
section 6.3; no spec row is claimed met):

- TX is disabled after reset until the two amplitude codes are written to
  the vendor shadow registers, read back and committed (section 6.3), in
  every startup mode: absent provisioning, a wrong commit key, a commit
  before both codes were written (rejected) and a sequence interrupted by
  reset all leave the line quiet; reset, hardware or through register 0,
  clears the committed state; a second commit while committed is rejected
  and the codes in use change only through disable, write and commit; the
  first emission in each mode is whole -- the 100BASE-TX idle stream from a
  quiet line under the MLT-3 cycle, a complete normal link pulse, a
  complete fast link pulse burst against the model;
- the reference start-up gates the transmitter with the commit: with the
  pair committed and the reference not ready nothing goes out, and losing
  the reference silences the line;
- with a link partner through the channel, the two PHYs negotiate a
  100BASE-TX full duplex link and then, with the advertisements changed
  and the negotiation restarted through register 0, a 10BASE-TX full
  duplex link, and at each speed frames pass both ways over RMII: what the
  MAC at one end sends is what the MAC at the other end receives, with no
  error flag and no buffer fault;
- for each link, MDIO reads show register 1 with auto-negotiation complete
  and the link up, register 4 as written and register 5 as the partner's
  word, and the resolved speed and duplex of the top agree with the highest
  mode the two words hold (``autoneg_model.resolve``); register 0 holds
  only what software wrote: the negotiated speed and duplex are in no bit
  of registers 0 to 6 but in register 5 and the resolved-mode outputs.

Driving and sampling follow the sibling benches: inputs change on a
``FallingEdge`` and registered outputs are read on the ``FallingEdge``
after the ``RisingEdge`` that clocked them. The 100BASE-TX channel is the
bench's sampler: every 125 MHz clock it hands each PHY the far side's
symbol stream as the eight slicer samples of that clock, the far symbol
changing ``SAMPLE_OFFSET_NS`` into the word, so the CDR inside each PHY
tracks a phase. The 10BASE-TX channel is wired in the test-only top. The
timers are that file's shortened ones. Nothing here is a timing claim.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-top.json``), not a
pytest module.
"""

import random

import autoneg_model as an_model
import mdio_model
import rmii_model as model
import cocotb
from cocotb.clock import Clock
from cocotb.handle import Logic
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

#: REF_CLK 50 MHz; the line clock 125 MHz and the 10BASE-T clock 100 MHz.
REF_NS = 20
LINE_NS = 8
TEN_NS = 10
#: 10BASE-T di-bit cells per REF_CLK cycle.
CELL_EDGES = 10
#: the management stations' MDC period: 20 MHz, the top of spec row 6.
MDC_NS = 50
#: fixtures of the test-only top.
PHY_ADDR = 0b00011
SEED = 20261227
#: the interpacket gap the MAC leaves, as REF_CLK cycles and as di-bits.
IPG_100_CYCLES = 96
IPG_10_DIBITS = 48
#: the test-only top's timers (eth_top_tb.v).
BURST_NS = 12_800
NLP_PERIOD_NS = 8_000
NLP_WIDTH_NS = 100
FLP_WIDTH_NS = 80
AN_PARAMS = an_model.Params(
    clk_period_ns=REF_NS, flp_width_ns=FLP_WIDTH_NS, flp_position_ns=320, flp_burst_ns=BURST_NS,
    rx_clock_min_ns=580, rx_clock_max_ns=700, rx_data_min_ns=280, rx_data_max_ns=360,
    rx_idle_ns=51_200, break_link_ns=38_400, autoneg_wait_ns=46_080, link_fail_inhibit_ns=153_600,
)
#: the bench's sampler: the far symbol changes this many ns into the word.
SAMPLE_OFFSET_NS = 3
#: the vendor registers of rtl/eth_tx_trim.v.
TRIM_100, TRIM_10, TRIM, STATUS = 16, 17, 18, 19
TRIM_COMMIT, TRIM_DISABLE = 0xA5C1, 0xA5C0
#: register 18's status bits, and the codes the bench provisions each PHY with.
ST_COMMITTED, ST_REF_READY, ST_TX_ENABLE, ST_REJECTED, ST_WRITTEN = 0x01, 0x02, 0x04, 0x08, 0x10
ST_LIVE = ST_COMMITTED | ST_REF_READY | ST_TX_ENABLE | ST_WRITTEN
CODE_A = (0x15, 0x2A)
CODE_B = (0x3C, 0x09)
#: register 0: auto-negotiation enabled (the reset value), the forced modes, restart, reset.
BMCR_AN = 0x1000
BMCR_FORCE_100 = 0x2100   # bits 13 and 8: 100 Mb/s, full duplex
BMCR_FORCE_10 = 0x0100    # 10 Mb/s, full duplex
BMCR_RESTART = 0x1200
BMCR_RESET = 0x8000
#: rtl/eth_autoneg.v's arbitration state ABILITY_DETECT.
AN_ABILITY = 2
#: register 4: every 10/100 mode (the reset value), and 10BASE-TX only.
ADV_ALL = 0x01E1
ADV_10_BOTH = 0x0061
ADV_10_FULL = 0x0041
#: what register 1 reads once negotiation is complete: the link latched low, then up.
BMSR_AN_DOWN = 0x7829
BMSR_AN_UP = 0x782D
#: the marker of a frame mismatch on RMII, which the CI negative control looks for.
MISMATCH = "RMII frame mismatch"
#: frame lengths in bytes from destination address to FCS.
LENGTHS_100 = (64, 65, 300)
LENGTHS_10 = (64, 65, 150)
#: how long a wait for an exchange may run: far beyond one at the shortened timers.
SPAN_NS = 3_000_000


def now():
    return round(get_sim_time(unit="ns"))


def frames_of(rng, lengths):
    return [[rng.randrange(256) for _ in range(length)] for length in lengths]


def mlt3_step(previous, level):
    """Whether ``level`` may follow ``previous`` on an MLT-3 line."""
    return level in {0: (0, 1, 3), 1: (0, 1), 3: (0, 3)}[previous]


class Station:
    """The management station of one PHY: Clause 22 frames with MDC driven
    bit by bit. A bit goes out with the falling edge of MDC and the line is
    read just before the rising edge, as the standard's station does."""

    def __init__(self, dut, side, period=MDC_NS):
        self.mdc = getattr(dut, f"mdc_{side}")
        self.mdio = getattr(dut, f"mdio_{side}")
        self.half = period // 2
        self.driven = None
        self.where = f"station {side.upper()}"

    def drive(self, bit):
        # Releasing a line already released is left alone: in Icarus a
        # second deposit would mask what the PHY launches in the same step.
        if bit is None and self.driven is None:
            return
        self.driven = bit
        self.mdio.value = Logic("z") if bit is None else bit

    async def bit(self, value):
        self.mdc.value = 0
        self.drive(value)
        await Timer(self.half, "ns")
        seen = self.mdio.value
        self.mdc.value = 1
        await Timer(self.half, "ns")
        return seen

    async def idle(self, periods):
        for _ in range(periods):
            await self.bit(None)

    async def idle_until(self, signal, value, limit_ns, what):
        """MDC running with the line released until ``signal`` is ``value``."""
        limit = now() + limit_ns
        while int(signal.value) != value:
            assert now() < limit, f"{what}: not within {limit_ns / 1000:g} us"
            await self.bit(None)
        await self.idle(2)

    async def write(self, reg, data):
        for value in mdio_model.write_frame(PHY_ADDR, reg, data):
            await self.bit(value)
        await self.idle(2)

    async def read(self, reg):
        seen = [await self.bit(value) for value in mdio_model.read_frame(PHY_ADDR, reg)]
        await self.idle(1)
        assert seen[47] == Logic(0), f"{self.where}: register {reg}: no turnaround zero from the PHY"
        assert all(value.is_resolvable for value in seen[48:64]), f"{self.where}: register {reg}: the PHY released the line"
        return int("".join(str(int(value)) for value in seen[48:64]), 2)

    async def reads(self, reg, count=2):
        return [await self.read(reg) for _ in range(count)]


class Phy:
    """Clocks, reset, the channel and the monitors; one log per interface."""

    def __init__(self, dut):
        self.dut = dut
        self.clocks = None
        self.monitors = []
        self.rx_log = {"a": [], "b": []}     # (rxd, crs_dv, rx_er) per REF_CLK cycle
        self.flp = {"a": [], "b": []}        # (start ns, width ns, None) of each fast link pulse
        self.ten = {"a": [], "b": []}        # (start ns, width ns, level) of each 10BASE-T enable
        self.line100 = {"a": [], "b": []}    # (enable, level) per 125 MHz clock
        self.stations = {"a": Station(dut, "a"), "b": Station(dut, "b")}
        self.link_en = 1

    async def reset(self):
        """Three REF_CLK edges in reset, released on a 10BASE-T clock's
        falling edge: the next rising edges start the RMII and the 10BASE-T
        cell grids together."""
        dut = self.dut
        dut.rst_n.value = 0
        for _ in range(3):
            await RisingEdge(dut.ref_clk)
        await FallingEdge(dut.ten_clk)
        dut.rst_n.value = 1

    def set_link(self, link_en):
        self.link_en = link_en
        self.dut.link_en.value = link_en

    async def start(self, *, link_en=1, ref_ready=1, watch=()):
        """Inputs at rest, the reset, then the channel and the monitors
        named in ``watch`` (any of ``line100`` and ``ten``)."""
        dut = self.dut
        for name in ("txd_a", "tx_en_a", "txd_b", "tx_en_b", "rx_samples_a", "rx_samples_b", "mdc_a", "mdc_b"):
            getattr(dut, name).value = 0
        getattr(dut, "mdio_a").value = Logic("z")
        getattr(dut, "mdio_b").value = Logic("z")
        self.set_link(link_en)
        dut.ref_ready.value = ref_ready
        for task in self.monitors:
            task.cancel()
        self.monitors = []
        for log in (self.rx_log, self.flp, self.ten, self.line100):
            for entries in log.values():
                entries.clear()
        if self.clocks is None:
            self.clocks = [cocotb.start_soon(Clock(signal, period, unit="ns").start())
                           for signal, period in ((dut.ref_clk, REF_NS), (dut.line_clk, LINE_NS), (dut.ten_clk, TEN_NS))]
        await self.reset()
        self.monitors.append(cocotb.start_soon(self._channel()))
        for side in ("a", "b"):
            self.monitors.append(cocotb.start_soon(self._rx_monitor(side)))
            self.monitors.append(cocotb.start_soon(self._pulse_monitor(f"tx_pulse_{side}", self.flp[side])))
            if "ten" in watch:
                self.monitors.append(cocotb.start_soon(
                    self._pulse_monitor(f"tx_10_en_{side}", self.ten[side], f"tx_10_level_{side}")))
            if "line100" in watch:
                self.monitors.append(cocotb.start_soon(self._line100_monitor(side)))
        await FallingEdge(dut.ref_clk)
        # MDC edges never share a time step with the clocks.
        await self.wait(REF_NS // 2)

    async def _channel(self):
        """The 100BASE-TX channel and sampler: each PHY's receive word per
        125 MHz clock is the far side's symbol on the eight phases, with
        the symbol of the clock just started from ``SAMPLE_OFFSET_NS`` on."""
        dut = self.dut
        previous = {"a": 0, "b": 0}
        while True:
            await FallingEdge(dut.line_clk)
            for near, far in (("a", "b"), ("b", "a")):
                if self.link_en and int(getattr(dut, f"tx_pulse_{far}").value):
                    level = 1
                elif self.link_en and int(getattr(dut, f"tx_100_en_{far}").value):
                    level = int(getattr(dut, f"tx_100_level_{far}").value)
                else:
                    level = 0
                word = sum((previous[near] if tap < SAMPLE_OFFSET_NS else level) << (2 * tap) for tap in range(8))
                getattr(dut, f"rx_samples_{near}").value = word
                previous[near] = level

    async def _rx_monitor(self, side):
        rxd, crs, er = (getattr(self.dut, f"{name}_{side}") for name in ("rxd", "crs_dv", "rx_er"))
        log = self.rx_log[side]
        while True:
            await FallingEdge(self.dut.ref_clk)
            log.append((int(rxd.value), int(crs.value), int(er.value)))

    async def _pulse_monitor(self, name, log, level_name=None):
        """Every high of the signal: its start, its width and the level it
        rose with."""
        signal = getattr(self.dut, name)
        level = getattr(self.dut, level_name) if level_name else None
        while True:
            await RisingEdge(signal)
            start = now()
            # The level is registered with the enable: let that update land.
            await Timer(1, "ns")
            first = int(level.value) if level is not None else None
            await FallingEdge(signal)
            log.append((start, now() - start, first))

    async def _line100_monitor(self, side):
        dut = self.dut
        log = self.line100[side]
        while True:
            await FallingEdge(dut.line_clk)
            log.append((int(getattr(dut, f"tx_100_en_{side}").value), int(getattr(dut, f"tx_100_level_{side}").value)))

    async def mac_send(self, side, frame, speed):
        """A frame from the MAC at ``side``: preamble, SFD and frame, then
        the interpacket gap."""
        dut = self.dut
        txd, tx_en = getattr(dut, f"txd_{side}"), getattr(dut, f"tx_en_{side}")
        hold = 1 if speed == 100 else CELL_EDGES
        await FallingEdge(dut.ref_clk)
        for dibit in model.dibits(model.mac_frame(frame)):
            txd.value = dibit
            tx_en.value = 1
            for _ in range(hold):
                await FallingEdge(dut.ref_clk)
        tx_en.value = 0
        txd.value = 0
        for _ in range(IPG_100_CYCLES if speed == 100 else IPG_10_DIBITS * CELL_EDGES):
            await FallingEdge(dut.ref_clk)

    async def wait(self, ns):
        await Timer(ns, "ns")

    async def provision(self, side, codes):
        """Section 6.3: both codes written, read back, committed together;
        the status then reads committed, the reference ready and TX enabled."""
        station = self.stations[side]
        await station.write(TRIM_100, codes[0])
        await station.write(TRIM_10, codes[1])
        assert await station.read(TRIM_100) == codes[0], f"{station.where}: the 100BASE-TX code did not read back"
        assert await station.read(TRIM_10) == codes[1], f"{station.where}: the 10BASE-T code did not read back"
        await station.write(TRIM, TRIM_COMMIT)
        assert await station.read(TRIM) == ST_LIVE, f"{station.where}: the status after the commit"
        await self.wait(200)


async def wait_for(signal, value, what, limit_ns=SPAN_NS):
    """``signal`` at ``value`` within ``limit_ns``, polled each REF_CLK cycle."""
    limit = now() + limit_ns
    while int(signal.value) != value:
        assert now() < limit, f"{what}: not within {limit_ns / 1000:g} us"
        await Timer(REF_NS, "ns")


async def collect(log, count, what, limit_ns):
    """Wait for ``count`` entries in a monitor's log."""
    limit = now() + limit_ns
    while len(log) < count:
        assert now() < limit, f"{what}: only {len(log)} of {count} within {limit_ns / 1000:g} us"
        await Timer(REF_NS, "ns")


def codes(bench, side):
    return int(getattr(bench.dut, f"tx_trim_100_{side}").value), int(getattr(bench.dut, f"tx_trim_10_{side}").value)


def driver_off(bench, side, what):
    dut = bench.dut
    assert int(getattr(dut, f"tx_100_en_{side}").value) == 0, f"{what}: the 100BASE-TX driver is on"
    assert int(getattr(dut, f"tx_100_level_{side}").value) == 0, f"{what}: a 100BASE-TX symbol with the driver off"
    assert int(getattr(dut, f"tx_10_en_{side}").value) == 0, f"{what}: the 10BASE-T driver is on"
    assert int(getattr(dut, f"tx_pulse_{side}").value) == 0, f"{what}: a link pulse with the driver off"


def check_mlt3_from_quiet(history, what):
    """The 100BASE-TX line: level 0 while the driver is off, and from the
    first enabled symbol the MLT-3 cycle holds from the quiet line's own
    level 0."""
    first = next((i for i, (en, _) in enumerate(history) if en), None)
    assert first is not None, f"{what}: the 100BASE-TX driver never enabled"
    assert all(level == 0 for _, level in history[:first]), f"{what}: a symbol on the line with the driver off"
    previous = 0
    for index, (_, level) in enumerate(history[first:]):
        assert level in (0, 1, 3), f"{what}: symbol {index} is {level:#04b}, not an MLT-3 level"
        assert mlt3_step(previous, level), f"{what}: symbol {index} steps {previous} to {level}, outside the MLT-3 cycle"
        previous = level


def mac_frames(log, hold, what):
    """What a MAC receives from an RMII log. The di-bit grid is sampled
    every ``hold`` cycles from the first di-bit on the pins, which is a
    slot of the PHY's grid. A frame starts at a preamble di-bit (01 or 11)
    under carrier, so the carrier-only time before it and the false-carrier
    indication (RXD 10) are skipped as a MAC skips them; its di-bits are
    paired into nibbles from its own first di-bit, RX_DV being the OR of the
    two CRS_DV samples of a nibble, which is how a MAC reads the toggling
    of a draining frame; the nibbles make the bytes. Returns the frames as
    byte lists and raises on an error flag."""
    first = next((i for i, (rxd, _, _) in enumerate(log) if rxd), None)
    if first is None:
        return []
    slots = log[first::hold]
    frames, index = [], 0
    while index < len(slots):
        while index < len(slots) and not (slots[index][1] and slots[index][0] in (1, 3)):
            assert not slots[index][2], f"{what}: RX_ER at di-bit {index} outside a frame"
            index += 1
        if index == len(slots):
            break
        current, di_bits = [], []
        while index + 1 < len(slots):
            low, high = slots[index], slots[index + 1]
            assert not (low[2] or high[2]), f"{what}: RX_ER in frame {len(frames)} at nibble {len(di_bits) // 2 + 2 * len(current)}"
            if not (low[1] or high[1]):
                break
            di_bits.extend((low[0], high[0]))
            while len(di_bits) >= 4:
                current.append(di_bits[0] | (di_bits[1] << 2) | (di_bits[2] << 4) | (di_bits[3] << 6))
                di_bits = di_bits[4:]
            index += 2
        assert not di_bits, f"{what}: frame {len(frames)} ended inside a nibble"
        assert current, f"{what}: carrier with no frame under it"
        frames.append(current)
    return frames


def check_frames(bench, side, sent, speed, what):
    """The MAC at ``side`` received exactly ``sent``, byte for byte. Every
    failure here carries ``MISMATCH``: the CI negative control looks for it."""
    hold = 1 if speed == 100 else CELL_EDGES
    try:
        received = mac_frames(bench.rx_log[side], hold, what)
    except AssertionError as exc:
        raise AssertionError(f"{MISMATCH}: {exc}") from None
    expected = [model.mac_frame(frame) for frame in sent]
    if received != expected:
        for index, (got, want) in enumerate(zip(received, expected)):
            if got != want:
                where = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
                raise AssertionError(f"{what}: {MISMATCH} at frame {index}, byte {where}: "
                                     f"got {len(got)} bytes, the model {len(want)}")
        raise AssertionError(f"{what}: {MISMATCH}: {len(received)} frames received, {len(expected)} sent")
    assert not any(er for _, _, er in bench.rx_log[side]), f"{what}: RX_ER asserted"
    fault = int(getattr(bench.dut, f"fault_{side}").value)
    assert fault == 0, f"{what}: RMII fault bits {fault:05b} at {side.upper()}"


def check_quiet(bench, what):
    """No frame and no error flag on either RMII interface since its log was
    last cleared. Carrier with RXD 00 or 10 is allowed: the first is the
    carrier-only time before a preamble, the second the false-carrier
    indication, which a MAC discards and which the 100BASE-TX receiver
    raises for the few microseconds between a partner's driver going silent
    and its own signal detect releasing."""
    for side in ("a", "b"):
        log = bench.rx_log[side]
        first = next((i for i, (rxd, crs, er) in enumerate(log) if er or (crs and rxd in (1, 3))), None)
        assert first is None, (
            f"{what}: a frame or an error flag on the RMII of {side.upper()}: cycle {first} is {log[first]}, "
            f"then {log[first + 1:first + 13]}, after {log[max(0, first - 3):first]}")


def resolved(bench, side):
    return (100 if int(getattr(bench.dut, f"speed_100_{side}").value) else 10,
            bool(int(getattr(bench.dut, f"full_duplex_{side}").value)))


async def await_link(bench, what):
    """Both PHYs in auto-negotiation complete with the link up, each
    station's MDC running meanwhile so its latched bits see the exchange."""
    waiters = [cocotb.start_soon(station.idle_until(getattr(bench.dut, f"link_up_{side}"), 1, SPAN_NS,
                                                    f"{what}: the link at {side.upper()}"))
               for side, station in bench.stations.items()]
    for waiter in waiters:
        await waiter
    await bench.wait(2_000)


async def await_no_link(bench, what):
    for side in ("a", "b"):
        await wait_for(getattr(bench.dut, f"link_up_{side}"), 0, f"{what}: the link down at {side.upper()}")


async def check_registers(bench, side, advertisement, partner, mode, what):
    """Registers 1, 4, 5 and 6 after an exchange, register 0 as written and
    the top's resolved mode, against the model's resolution of the two words."""
    station = bench.stations[side]
    where = f"{what}: {side.upper()}"
    assert resolved(bench, side) == mode, f"{where}: the top resolved {resolved(bench, side)}, the bench {mode}"
    assert an_model.resolve(advertisement, partner) == an_model.Mode(*mode), "the bench's own expectation"
    assert await station.reads(1) == [BMSR_AN_DOWN, BMSR_AN_UP], f"{where}: register 1 does not show completion and the link"
    assert await station.read(4) == advertisement, f"{where}: register 4"
    assert await station.read(5) == an_model.partner_register(partner | an_model.ACK), f"{where}: register 5"
    assert await station.reads(6) == [0x0003, 0x0001], f"{where}: register 6"
    assert await station.read(0) == BMCR_AN, f"{where}: register 0 holds more than software wrote"
    assert await station.read(STATUS) == 0, f"{where}: the RMII fault bits are set"
    assert await station.read(TRIM) == ST_LIVE, f"{where}: the trim status"


async def exchange_frames(bench, speed, lengths, rng, what):
    """``lengths`` frames each way at ``speed``: each MAC receives exactly
    the other's, and nothing else."""
    settle = 5_000 if speed == 100 else 60_000
    hold = 1 if speed == 100 else CELL_EDGES
    a_to_b, b_to_a = frames_of(rng, lengths), frames_of(rng, lengths)
    for side in ("a", "b"):
        bench.rx_log[side].clear()
    for frame in a_to_b:
        await bench.mac_send("a", frame, speed)
    await bench.wait(settle)
    check_frames(bench, "b", a_to_b, speed, f"{what}: A to B")
    for side in ("a", "b"):
        bench.rx_log[side].clear()
    for frame in b_to_a:
        await bench.mac_send("b", frame, speed)
    await bench.wait(settle)
    check_frames(bench, "a", b_to_a, speed, f"{what}: B to A")
    assert mac_frames(bench.rx_log["b"], hold, f"{what}: B") == [], f"{what}: A sent again"


@cocotb.test()
async def test_tx_stays_disabled_until_the_trim_codes_are_committed(dut):
    """Forced 100BASE-TX: with nothing written, with a wrong key and with a
    commit before both codes were written, the mode is resolved and the
    driver stays off; both codes written, read back and committed bring it
    on with the codes on its trim inputs, and the idle stream from the
    quiet line keeps the MLT-3 cycle from its first symbol."""
    b = Phy(dut)
    await b.start(link_en=0, watch=("line100",))
    a = b.stations["a"]
    await a.write(0, BMCR_FORCE_100)
    await wait_for(dut.speed_100_a, 1, "the forced 100 Mb/s mode")
    assert resolved(b, "a") == (100, True)
    await b.wait(2 * BURST_NS)
    assert await a.read(TRIM) == ST_REF_READY, "the status with nothing written"
    assert codes(b, "a") == (0, 0)
    driver_off(b, "a", "nothing provisioned")

    await a.write(TRIM, 0xFFFF)
    assert await a.read(TRIM) == ST_REF_READY, "a wrong key did something"
    await a.write(TRIM_100, CODE_A[0])
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_REF_READY | ST_REJECTED, "a commit with one code written was not rejected"
    driver_off(b, "a", "a rejected commit")
    await a.write(TRIM_10, CODE_A[1])
    assert await a.read(TRIM_100) == CODE_A[0] and await a.read(TRIM_10) == CODE_A[1], "the read-back"
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_LIVE, "the status after the commit"
    await wait_for(dut.tx_100_en_a, 1, "the 100BASE-TX driver after the commit", limit_ns=2_000)
    assert codes(b, "a") == CODE_A, "the codes on the trim inputs"
    await b.wait(2_000)
    check_mlt3_from_quiet(b.line100["a"], "the first 100BASE-TX emission")
    assert not b.flp["a"] and int(dut.tx_10_en_a.value) == 0, "a link pulse or the 10BASE-TX driver in 100BASE-TX"


@cocotb.test()
async def test_the_first_10base_t_emission_is_a_whole_link_pulse(dut):
    """Forced 10BASE-TX with no partner: the mode is resolved and the line
    stays quiet for three link pulse periods with nothing provisioned;
    once the codes are committed the first emission is a whole normal link
    pulse, and the next comes a period later."""
    b = Phy(dut)
    await b.start(link_en=0, watch=("ten",))
    a = b.stations["a"]
    await a.write(0, BMCR_FORCE_10)
    assert resolved(b, "a") == (10, True) and int(dut.speed_100_a.value) == 0
    await b.wait(3 * NLP_PERIOD_NS)
    assert b.ten["a"] == [], "the 10BASE-TX driver emitted with nothing provisioned"
    assert int(dut.link_up_a.value) == 0, "a link with no partner"
    await b.provision("a", CODE_A)
    await collect(b.ten["a"], 3, "the link pulses after the commit", 3 * NLP_PERIOD_NS + 10_000)
    first, second = b.ten["a"][:2]
    assert first[1:] == (NLP_WIDTH_NS, 1), f"the first emission: {first[1]} ns at level {first[2]}"
    assert second[1:] == (NLP_WIDTH_NS, 1), f"the second emission: {second[1]} ns at level {second[2]}"
    assert second[0] - first[0] == NLP_PERIOD_NS, f"the link pulse period: {second[0] - first[0]} ns"
    assert not b.flp["a"] and int(dut.tx_100_en_a.value) == 0, "a fast link pulse or the 100BASE-TX driver in 10BASE-TX"


@cocotb.test()
async def test_the_first_fast_link_pulse_burst_is_whole(dut):
    """Auto-negotiation enabled and no partner: the arbitration reaches its
    transmit state and sends nothing for three burst periods with nothing
    provisioned; once the codes are committed the first burst is the
    model's schedule of the advertisement, pulse for pulse, and no data
    driver comes on while no mode is resolved."""
    b = Phy(dut)
    await b.start(link_en=0)
    a = b.stations["a"]
    await wait_for(dut.u_a.u_autoneg.an_state, AN_ABILITY, "the arbitration's ability detect state")
    await b.wait(3 * BURST_NS)
    assert b.flp["a"] == [], "fast link pulses with nothing provisioned"
    assert await a.read(TRIM) == ST_REF_READY, "the status with nothing written"
    driver_off(b, "a", "nothing provisioned")

    await b.provision("a", CODE_A)
    wanted = an_model.burst_pulses(an_model.transmitted_word(ADV_ALL, ack=False), AN_PARAMS)
    await collect(b.flp["a"], len(wanted), "the first burst", 2 * BURST_NS)
    pulses = b.flp["a"][:len(wanted)]
    starts = [pulse[0] for pulse in pulses]
    assert [start - starts[0] for start in starts] == wanted, "the first burst's pulse positions against the model"
    assert all(pulse[1] == FLP_WIDTH_NS for pulse in pulses), "the pulse widths"
    assert int(dut.tx_100_en_a.value) == 0 and int(dut.tx_10_en_a.value) == 0, "a data driver on with no mode resolved"


@cocotb.test()
async def test_interrupted_provisioning_and_reset_clear_the_committed_state(dut):
    """Codes written and the sequence cut by a reset commit nothing: after
    the reset the shadows, the written flags and the committed state are
    gone and a commit is rejected. Once committed, a second commit is
    rejected and a shadow write changes nothing in use; disable, write and
    commit change one code. A hardware reset and register 0's reset each
    clear the committed state and silence the line."""
    b = Phy(dut)
    await b.start(link_en=0)
    a = b.stations["a"]

    await a.write(0, BMCR_FORCE_10)
    await a.write(TRIM_100, CODE_A[0])
    await a.write(TRIM_10, CODE_A[1])
    await b.reset()
    await b.wait(200)
    assert await a.read(TRIM) == ST_REF_READY, "the committed state survived the reset"
    assert await a.read(TRIM_100) == 0 and await a.read(TRIM_10) == 0, "the shadows survived the reset"
    await a.write(0, BMCR_FORCE_10)
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_REF_READY | ST_REJECTED, "a commit took codes the reset had cleared"
    driver_off(b, "a", "the interrupted provisioning")

    await b.provision("a", CODE_A)
    assert codes(b, "a") == CODE_A
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_LIVE | ST_REJECTED, "a second commit was not rejected"
    assert codes(b, "a") == CODE_A, "a rejected commit changed the codes"
    await a.write(TRIM_100, 0x3C)
    assert await a.read(TRIM) == ST_LIVE | ST_REJECTED and codes(b, "a") == CODE_A, "a shadow write changed the codes in use"
    await a.write(TRIM, TRIM_DISABLE)
    assert await a.read(TRIM) == ST_REF_READY | ST_WRITTEN | ST_REJECTED, "the status after the disable"
    driver_off(b, "a", "the disabled transmitter")
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_LIVE, "the status after the commit behind the disable"
    assert codes(b, "a") == (0x3C, CODE_A[1]), "the codes after disable, write and commit"

    await b.reset()
    await b.wait(200)
    assert await a.read(TRIM) == ST_REF_READY and codes(b, "a") == (0, 0), "the hardware reset did not clear the committed state"
    driver_off(b, "a", "the hardware reset")
    await b.provision("a", CODE_A)
    await a.write(0, BMCR_RESET)
    await b.wait(200)
    assert await a.read(TRIM) == ST_REF_READY and codes(b, "a") == (0, 0), "register 0's reset did not clear the committed state"
    assert await a.read(0) == BMCR_AN, "register 0 did not return to its reset value"
    driver_off(b, "a", "register 0's reset")


@cocotb.test()
async def test_a_one_edge_reset_reaches_the_cdr_with_the_rmii_writer(dut):
    """rst_n held across a single line_clk edge: the CDR, and the receiver
    it holds, are in reset for that edge, the one that resets the RMII
    receive writer. A later reset would leave a pre-reset group on the
    receiver's outputs for the released writer to queue."""
    b = Phy(dut)
    await b.start()
    await FallingEdge(dut.line_clk)
    for level in (0, 1):
        dut.rst_n.value = level
        await ReadOnly()
        for side in (dut.u_a, dut.u_b):
            assert int(side.u_cdr.rst_n.value) == level, f"the CDR reset is not {level} with rst_n"
        await FallingEdge(dut.line_clk)


@cocotb.test()
async def test_reference_startup_gates_the_transmitter(dut):
    """The codes committed with the reference not ready leave the driver
    off; the reference ready brings it on, and losing it silences the line
    again while the pair stays committed."""
    b = Phy(dut)
    await b.start(link_en=0, ref_ready=0)
    a = b.stations["a"]
    await a.write(0, BMCR_FORCE_100)
    await a.write(TRIM_100, CODE_A[0])
    await a.write(TRIM_10, CODE_A[1])
    await a.write(TRIM, TRIM_COMMIT)
    assert await a.read(TRIM) == ST_COMMITTED | ST_WRITTEN, "committed, the reference not ready, TX enabled"
    await b.wait(2 * BURST_NS)
    driver_off(b, "a", "committed without the reference")
    dut.ref_ready.value = 1
    assert await a.read(TRIM) == ST_LIVE, "the status with the reference ready"
    await wait_for(dut.tx_100_en_a, 1, "the driver once the reference is ready", limit_ns=2_000)
    dut.ref_ready.value = 0
    await wait_for(dut.tx_100_en_a, 0, "the driver off when the reference is lost", limit_ns=2_000)
    driver_off(b, "a", "the reference lost")
    assert await a.read(TRIM) == ST_COMMITTED | ST_WRITTEN, "losing the reference changed the committed pair"
    assert codes(b, "a") == CODE_A


@cocotb.test()
async def test_100_link_passes_frames_both_ways_over_rmii(dut):
    """Both PHYs provisioned with every mode advertised: they negotiate a
    100BASE-TX full duplex link through the channel, the signal detect and
    the descrambler lock; the registers read the result and register 0 what
    software wrote; frames pass A to B and B to A over RMII, and nothing
    else appeared on either interface."""
    b = Phy(dut)
    await b.start()
    await b.provision("a", CODE_A)
    await b.provision("b", CODE_B)
    await await_link(b, "the 100BASE-TX link")
    for side in ("a", "b"):
        await check_registers(b, side, ADV_ALL, ADV_ALL, (100, True), "the 100BASE-TX link")
    check_quiet(b, "the 100BASE-TX link before any frame")
    for name in ("cdr_locked_a", "cdr_locked_b", "sd_a", "sd_b", "link_up_a", "link_up_b", "full_duplex_a", "full_duplex_b"):
        assert int(getattr(dut, name).value) == 1, f"{name} is not 1 on the 100BASE-TX link"
    assert codes(b, "a") == CODE_A and codes(b, "b") == CODE_B
    await exchange_frames(b, 100, LENGTHS_100, random.Random(SEED), "the 100BASE-TX link")


@cocotb.test()
async def test_10_link_passes_frames_both_ways_over_rmii(dut):
    """From a 100BASE-TX link, register 4 restricted to 10BASE-TX on both
    sides and a restart through register 0: the link drops, the two PHYs
    negotiate a 10BASE-TX full duplex link (the highest mode both words
    hold), the RMII speed follows, the registers read the result with
    register 0 unchanged, and frames pass both ways."""
    b = Phy(dut)
    await b.start()
    await b.provision("a", CODE_A)
    await b.provision("b", CODE_B)
    await await_link(b, "the 100BASE-TX link")
    await b.stations["a"].write(4, ADV_10_BOTH)
    await b.stations["a"].write(0, BMCR_RESTART)
    await b.stations["b"].write(4, ADV_10_FULL)
    await b.stations["b"].write(0, BMCR_RESTART)
    await await_no_link(b, "the restart")
    assert int(dut.speed_100_a.value) == 0 and int(dut.speed_100_b.value) == 0, "the RMII speed after the restart"
    await await_link(b, "the 10BASE-TX link")
    for side, advertisement, partner in (("a", ADV_10_BOTH, ADV_10_FULL), ("b", ADV_10_FULL, ADV_10_BOTH)):
        await check_registers(b, side, advertisement, partner, (10, True), "the 10BASE-TX link")
    for name in ("speed_100_a", "speed_100_b", "tx_100_en_a", "tx_100_en_b"):
        assert int(getattr(dut, name).value) == 0, f"{name} is not 0 on the 10BASE-TX link"
    check_quiet(b, "the 10BASE-TX link before any frame")
    await exchange_frames(b, 10, LENGTHS_10, random.Random(SEED), "the 10BASE-TX link")
