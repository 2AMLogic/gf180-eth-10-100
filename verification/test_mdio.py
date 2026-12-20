"""cocotb testbench for ``rtl/eth_mdio.v``, the IEEE 802.3 Clause 22
management slave, through its test-only top ``verification/mdio_tb.v``.

The claim under test is that the RTL is bit-exact against
``mdio_model.py`` -- a model written from the frame format and the register
rules that shares no structure with the RTL -- on every MDC bit time:

- every frame of a mixed sequence of writes and reads over registers 0 to 6
  and unimplemented addresses, at both ends of row 6's MDC range (400 ns and
  50 ns periods, 2.5 and 20 MHz), is compared on both MDC edges: what the
  station samples at the rising edge and what the PHY launches at the
  falling edge, drive and release included;
- literal wire vectors check the frame, the turnaround zero, the MSB-first
  data, the reset values and the writable masks without the model;
- a frame for another PHY address, a short preamble, a corrupted start or
  opcode and an invalid turnaround are ignored, and the next valid frame is
  decoded without an intervening reset;
- the reset bit restores the defaults and self-clears, read-only bits
  ignore writes;
- the status latches (link status latched low, fault events latched high
  and cleared on read) follow the inputs as the model says;
- the register block as the rest of the PHY sees it (the ``clk`` domain)
  follows the writes with a one-cycle pulse per reset or restart request,
  and an asynchronous reset releases the line at once and restores the
  defaults;
- the line is released while idle, and a preamble longer than 32 bits is
  accepted.

The station drives MDIO on the falling edge of MDC and samples it on the
rising edge, as the standard's STA does. The PHY samples on the rising edge
too (its serial engine is clocked by MDC) and launches read data on the
falling edge, so a read of the line a nanosecond after a falling edge sees
what the station will sample next. Drive is observed through ``mdio_oe``
as well as the line: in Icarus a testbench deposit supersedes a DUT driver,
so a wrongly driving PHY cannot be counted on to show as X. ``clk`` is the
spec's 50 MHz REF_CLK (row 8). Nothing here claims a spec row as met.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-mdio.json``), not a
pytest module.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.types import Logic

import mdio_model as model

#: RMII REF_CLK, the spec's row 8 clock: 50 MHz.
CLK_PERIOD_NS = 20
#: the two ends of row 6's MDC range: 2.5 MHz and 20 MHz.
MDC_PERIODS_NS = (400, 50)
#: MDC periods of idle after a write before the clk-domain copy is checked
#: (the write reaches clk within three clk edges, 60 ns).
SETTLE_PERIODS = 3
SEED = 20261220
#: the fixture identity of ``mdio_tb.v``: neither half of the identifier is
#: a palindrome, so a LSB-first read cannot pass as an MSB-first one.
PHY_ADDR = 0b00011
PHY_ID = 0x0BADC0DE
OTHER_ADDR = 0b10100
STATUS_PORTS = (
    "link_up", "an_complete", "remote_fault", "jabber_detect", "parallel_detect_fault",
    "lp_next_page_able", "page_received", "lp_an_able",
)


def line(dut):
    """The resolved MDIO as 0, 1 or ``None`` (released); X fails the test."""
    value = dut.mdio.value
    if value == Logic("z"):
        return None
    assert value.is_resolvable, f"MDIO is {value}"
    return int(value)


def word(bits):
    """A bit list as an integer, most significant bit first."""
    return int("".join(str(bit) for bit in bits), 2)


class Station:
    """The management station, with the model beside it.

    Every bit time it drives is fed to the model too, and both edges of
    every bit time are compared against the model's drive state: the one
    the PHY launched at the falling edge and the one the station samples at
    the rising edge are the same state, seen twice.
    """

    def __init__(self, dut):
        self.dut = dut
        self.mdc_clock = None
        self.pulses = []       #: (phy_reset, an_restart) for every clk cycle either was high
        self.samples = []      #: (line, mdio_oe) at every rising edge the station sampled
        self.status = model.Status()   #: what the PHY's inputs are set to
        self.restart_model()

    def restart_model(self):
        """The model as it is after a reset of the PHY. The status inputs do
        not change with a reset, so what they are set to carries over."""
        self.regs = model.RegisterBlock(phy_addr=PHY_ADDR, phy_id=PHY_ID)
        self.slave = model.Slave(self.regs)
        self.expected = model.RELEASED
        self.driven = None

    async def start(self):
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, unit="ns").start())
        cocotb.start_soon(self.watch())
        self.dut.rst_n.value = 0
        self.apply(model.Status())
        self.drive(None)
        await self.set_period(MDC_PERIODS_NS[0])
        await RisingEdge(self.dut.mdc)
        await RisingEdge(self.dut.mdc)
        self.dut.rst_n.value = 1

    async def set_period(self, period):
        """Run MDC at ``period`` ns. Called right after a rising edge: the
        old clock is stopped with the line high and the new one starts high,
        so the next edge is the falling edge of the bit time under way and
        no spurious edge reaches the PHY."""
        if self.mdc_clock is not None:
            self.mdc_clock.stop()
            await Timer(1, "ns")
        self.mdc_clock = Clock(self.dut.mdc, period, unit="ns")
        cocotb.start_soon(self.mdc_clock.start())

    async def watch(self):
        """Sample link status on clk and record reset and restart pulses."""
        while True:
            await RisingEdge(self.dut.clk)
            self.regs.phy_tick(self.status)
            await FallingEdge(self.dut.clk)
            reset, restart = int(self.dut.phy_reset.value), int(self.dut.an_restart.value)
            if reset or restart:
                self.pulses.append((reset, restart))

    async def reset(self):
        """``rst_n`` low across two MDC periods, released right after a
        rising edge."""
        await FallingEdge(self.dut.mdc)
        self.drive(None)
        self.dut.rst_n.value = 0
        await RisingEdge(self.dut.mdc)
        await Timer(1, "ns")
        self.compare(model.RELEASED, "while reset is asserted")
        await RisingEdge(self.dut.mdc)
        self.dut.rst_n.value = 1
        self.restart_model()
        self.pulses = []

    def apply(self, status):
        """Present the same live PHY inputs to the DUT and the model."""
        self.status = status
        for name in STATUS_PORTS:
            getattr(self.dut, name).value = int(getattr(status, "jabber" if name == "jabber_detect" else name))
        self.dut.lp_ability.value = status.lp_ability

    def drive(self, bit):
        """Drive MDIO with 0 or 1, or release it (``None``). Releasing a
        line already released is left alone: a second deposit would land in
        the same step as the PHY's launch and, in Icarus, mask it."""
        if bit is None and self.driven is None:
            return
        self.driven = bit
        self.dut.mdio.value = Logic("z") if bit is None else bit

    def compare(self, expected, when):
        oe = int(self.dut.mdio_oe.value)
        assert oe == int(expected.driving), (
            f"{when}: mdio_oe {oe}, the model has the PHY {'driving' if expected.driving else 'released'}"
        )
        seen = line(self.dut)
        if expected.driving:
            assert seen == expected.bit, f"{when}: MDIO {seen}, the model drives {expected.bit}"
        elif self.driven is None:
            assert seen is None, f"{when}: MDIO {seen} with both ends released"
        else:
            assert seen == self.driven, f"{when}: MDIO {seen}, the station drives {self.driven} and the PHY is released"

    async def send(self, bits):
        """One stretch of the station's bit stream, one MDC period each."""
        for index, bit in enumerate(bits):
            await FallingEdge(self.dut.mdc)
            self.drive(bit)
            await Timer(1, "ns")
            self.compare(self.expected, f"bit {index} after the falling edge")
            await RisingEdge(self.dut.mdc)
            self.compare(self.expected, f"bit {index} at the rising edge")
            self.samples.append((line(self.dut), int(self.dut.mdio_oe.value)))
            self.expected = self.slave.edge(bit, self.status)

    async def idle(self, periods):
        """Release the line for ``periods`` MDC periods."""
        await self.send([None] * periods)

    async def write(self, reg, data, ta=(1, 0), phyad=PHY_ADDR):
        """A write frame, then the idle the clk-domain copy needs, then the
        copy is checked against the model."""
        await self.send(model.write_frame(phyad, reg, data, ta=ta))
        await self.idle(SETTLE_PERIODS)
        self.check_copy()

    async def read(self, reg, phyad=PHY_ADDR):
        """A read frame and one idle period, in which the PHY's release shows."""
        self.samples.clear()
        await self.send(model.read_frame(phyad, reg))
        await self.idle(1)

    async def show(self, bits):
        """``send`` with the record of what the station saw cleared first."""
        self.samples.clear()
        await self.send(bits)

    def check_copy(self):
        """The register block as the rest of the PHY sees it equals the
        model's, and the pulses it raised are exactly the reset and restart
        requests the model's writes made."""
        regs = self.regs
        control, anar = int(self.dut.control.value), int(self.dut.an_advertisement.value)
        assert control == regs.value(model.REG_BMCR), (
            f"control {control:#06x}, the model's register 0 is {regs.value(model.REG_BMCR):#06x}"
        )
        assert anar == regs.value(model.REG_ANAR), (
            f"an_advertisement {anar:#06x}, the model's register 4 is {regs.value(model.REG_ANAR):#06x}"
        )
        expected = [(event == model.EVENT_RESET, event == model.EVENT_RESTART)
                    for event in regs.events if event != model.EVENT_NONE]
        assert self.pulses == expected, f"clk-domain pulses {self.pulses}, the model's writes raised {expected}"

    async def value(self, reg, phyad=PHY_ADDR):
        """Read ``reg`` and return what the station collected."""
        await self.read(reg, phyad)
        bits = [bit for bit, _ in self.samples[48:64]]
        assert all(bit is not None for bit in bits), f"the PHY released the line while reading register {reg}"
        return word(bits)

    def driven_bits(self, first, last):
        """What the station saw on the line from rising edge ``first`` to
        ``last`` (exclusive), as a string of 0, 1 and Z."""
        return "".join("Z" if bit is None else str(bit) for bit, _ in self.samples[first:last])

    def enables(self, first, last):
        return [oe for _, oe in self.samples[first:last]]


async def exercised(station, rng):
    """Writes of random words to every kind of register -- writable,
    read-only, unimplemented -- with both turnaround conventions, and
    reads of random addresses, in a random interleaving."""
    for reg in (0, 4, 1, 2, 3, 5, 6, 9, 31):
        for ta in ((1, 0), (0, 0)):
            await station.write(reg, rng.randrange(0x10000), ta=ta)
            await station.read(rng.randrange(32))
    for _ in range(12):
        await station.read(rng.randrange(32))
        await station.write(rng.choice((0, 4, 7)), rng.randrange(0x10000))


@cocotb.test()
async def test_read_and_write_frames_match_the_golden_model_bit_for_bit(dut):
    """At 2.5 MHz and at 20 MHz: every frame of a random mix of writes and
    reads over all 32 addresses matches the model on both MDC edges, the PHY
    drives only the turnaround zero and the 16 data bits of a read, and the
    clk-domain copy of the register block follows every write."""
    station = Station(dut)
    await station.start()
    for period in MDC_PERIODS_NS:
        await station.set_period(period)
        await station.idle(2)
        await exercised(station, random.Random(SEED))
        station.check_copy()


@cocotb.test()
async def test_literal_wire_vectors(dut):
    """Frames and read-back values written out by hand: the station's own
    write frame bit for bit, the turnaround zero the PHY drives, the data
    MSB first, the reset values and the writable masks."""
    station = Station(dut)
    await station.start()
    # The station's write of 0x1234 to register 2 of PHY 3, with the
    # turnaround 10 the datasheets show, as the PHY sees it.
    await station.show(model.write_frame(PHY_ADDR, 2, 0x1234, ta=(1, 0)))
    assert station.driven_bits(0, 64) == (
        "11111111111111111111111111111111" "01" "01" "00011" "00010" "10" "0001001000110100"
    )
    await station.idle(1)
    # The PHY's read of register 3: a zero for the second turnaround bit,
    # then the identifier's low half, MSB first, then the line is released.
    assert await station.value(3) == 0xC0DE
    assert station.driven_bits(47, 64) == "0" + "1100000011011110"
    assert station.driven_bits(0, 47) == "1" * 32 + "01" + "10" + "00011" + "00011" + "Z"
    assert station.driven_bits(64, 65) == "Z" and station.enables(47, 64) == [1] * 17
    assert station.enables(64, 65) == [0]
    assert await station.value(2) == 0x0BAD
    assert station.driven_bits(47, 64) == "0" + "0000101110101101"
    # Reset values, writable masks, the reset bit and the restart bit.
    assert await station.value(0) == 0x1000
    await station.show(model.write_frame(PHY_ADDR, 0, 0x7FFF, ta=(1, 0)))
    await station.idle(2)
    assert station.driven_bits(0, 64) == "1" * 32 + "01" + "01" + "00011" + "00000" + "10" + "0111111111111111"
    assert await station.value(0) == 0x7D80
    await station.write(0, 0x0040)
    assert await station.value(0) == 0 and int(dut.control.value) == 0
    pulse_count = len(station.pulses)
    await station.write(0, 0x0200)
    assert len(station.pulses) == pulse_count
    assert await station.value(0) == 0
    await station.write(0, 0x1200)
    assert station.pulses[pulse_count:] == [(0, 1)]
    assert await station.value(0) == 0x1000
    await station.write(4, 0xFFFF)
    assert await station.value(4) == 0x2DFF
    await station.write(4, 0x81E1)
    assert await station.value(4) == 0x01E1 and int(dut.an_advertisement.value) == 0x01E1
    await station.write(0, 0xFFFF)
    assert await station.value(0) == 0x1000, "the reset bit restores the defaults and reads 0"
    assert await station.value(4) == 0x01E1
    assert await station.value(1) == 0x7809
    assert await station.value(5) == 0x0000 and await station.value(6) == 0x0000
    # An unimplemented address reads 0: sixteen zeros are driven for it.
    await station.read(7)
    assert station.driven_bits(47, 64) == "0" * 17 and station.enables(47, 64) == [1] * 17
    assert station.enables(64, 65) == [0]


@cocotb.test()
async def test_a_frame_for_another_phy_is_ignored(dut):
    """A write and a read addressed to another PHY: the write changes no
    register, the read draws no drive, and the PHY answers the next frame
    addressed to it."""
    station = Station(dut)
    await station.start()
    for period in MDC_PERIODS_NS:
        await station.set_period(period)
        await station.write(0, 0x7DC0, phyad=OTHER_ADDR)
        assert await station.value(0) == 0x1000
        await station.read(3, phyad=OTHER_ADDR)
        assert station.driven_bits(47, 64) == "Z" * 17 and station.enables(0, 65) == [0] * 65
        assert await station.value(3) == 0xC0DE
        await station.write(0, 0x7FFF, phyad=OTHER_ADDR ^ 0x1F)
        assert await station.value(0) == 0x1000


@cocotb.test()
async def test_malformed_frames_are_ignored_and_the_next_frame_decodes(dut):
    """A preamble of 31 bits, a start field of 00, opcodes of 00 and 11 and
    a read whose first turnaround bit is low: each is dropped without a
    register change or any drive, and the frame after it decodes with no
    reset in between."""
    # The 0 before the short preamble breaks the run of ones an idle line
    # leaves behind, so the count stands at 31 when the start field comes.
    broken = {
        "31-bit preamble": lambda frame: [0] + frame[1:],
        "start 00": lambda frame: frame[:33] + [0] + frame[34:],
        "opcode 00": lambda frame: frame[:34] + [0, 0] + frame[36:],
        "opcode 11": lambda frame: frame[:34] + [1, 1] + frame[36:],
    }
    station = Station(dut)
    await station.start()
    for period in MDC_PERIODS_NS:
        await station.set_period(period)
        for name, damage in broken.items():
            await station.show(damage(model.write_frame(PHY_ADDR, 0, 0x7DC0)))
            await station.idle(2)
            assert await station.value(0) == 0x1000, name
            await station.show(damage(model.read_frame(PHY_ADDR, 3)))
            await station.idle(2)
            assert station.enables(0, 64) == [0] * 64, name
            assert await station.value(3) == 0xC0DE, name
        await station.show(model.read_frame(PHY_ADDR, 3, ta1=0))
        await station.idle(2)
        assert station.driven_bits(46, 47) == "0" and station.driven_bits(47, 64) == "Z" * 17, "an invalid turnaround was driven"
        assert station.enables(0, 65) == [0] * 65
        assert await station.value(3) == 0xC0DE


@cocotb.test()
async def test_reset_self_clears_and_read_only_bits_ignore_writes(dut):
    """Writing bit 15 restores every register and the bit reads 0; bit 9
    reads 0 after a restart request; writes to the status, identifier, link
    partner and expansion registers and to unimplemented addresses change
    nothing."""
    station = Station(dut)
    await station.start()
    for period in MDC_PERIODS_NS:
        await station.set_period(period)
        await station.write(0, 0x7C40)
        await station.write(4, 0xA801)
        assert await station.value(0) == 0x7C00 and await station.value(4) == 0x2801
        await station.write(0, 0x87C0)
        assert await station.value(0) == 0x1000, "the other bits of a reset write are not kept"
        assert await station.value(4) == 0x01E1
        await station.write(0, 0x7E40)
        assert await station.value(0) == 0x7C00, "the restart bit self-clears"
        for reg in (1, 2, 3, 5, 6, 7, 31):
            await station.write(reg, 0xFFFF)
        assert [await station.value(reg) for reg in range(7)] == [0x7C00, 0x7809, 0x0BAD, 0xC0DE, 0x01E1, 0, 0]
        await station.write(0, 0x8000)
        assert await station.value(0) == 0x1000
        station.check_copy()


@cocotb.test()
async def test_status_latches_follow_the_clause_22_rules(dut):
    """Link status is latched low until a read, remote fault, jabber,
    parallel detection fault and page received latch high until a read, and
    the live bits follow their inputs; every read matches the model."""
    station = Station(dut)
    await station.start()
    station.apply(model.Status(link_up=True))
    await station.idle(4)
    assert await station.value(1) & 0x04 == 0, "latched low since reset"
    assert await station.value(1) & 0x04 == 0x04, "set by the read before"
    station.apply(model.Status())
    await station.idle(2)
    assert await station.value(1) & 0x04 == 0
    station.apply(model.Status(link_up=True))
    await station.idle(2)
    assert await station.value(1) & 0x04 == 0, "a good link alone does not clear the latch"
    assert await station.value(1) & 0x04 == 0x04
    # Stop MDC high after the idle bit. Only the PHY clock sees these outages.
    for period, outages_ns in zip(MDC_PERIODS_NS, [(2000,), (CLK_PERIOD_NS, CLK_PERIOD_NS)], strict=True):
        station.mdc_clock.stop()
        station.mdc_clock = None
        for duration in outages_ns:
            await FallingEdge(dut.clk)
            station.apply(model.Status())
            await Timer(duration, unit="ns")
            station.apply(model.Status(link_up=True))
            await RisingEdge(dut.clk)
        await station.set_period(period)
        assert await station.value(0) == 0x1000, "other reads leave the outage pending"
        assert await station.value(1) == 0x7809, "the outage survives stopped MDC"
        assert await station.value(1) == 0x780D, "the first status read consumed it"
    events = model.Status(link_up=True, remote_fault=True, jabber=True, parallel_detect_fault=True, page_received=True)
    station.apply(events)
    await station.idle(4)
    station.apply(model.Status(link_up=True))
    await station.idle(2)
    assert await station.value(1) & 0x14 == 0x14, "remote fault latched"
    assert await station.value(1) & 0x14 == 0x04, "and cleared by the read"
    assert await station.value(6) == 0x12, "reading register 1 leaves register 6's latches alone"
    assert await station.value(6) == 0x00
    # An input still asserted at the read stays latched.
    station.apply(model.Status(remote_fault=True))
    await station.idle(4)
    assert await station.value(1) & 0x10 == 0x10 and await station.value(1) & 0x10 == 0x10
    station.apply(model.Status())
    await station.idle(2)
    assert await station.value(1) & 0x10 == 0x10, "the read returns the latched value"
    assert await station.value(1) & 0x10 == 0, "and clears it once the input is gone"
    # The live bits and the link partner word.
    live = model.Status(an_complete=True, lp_ability=0xFFFF, lp_next_page_able=True, lp_an_able=True)
    station.apply(live)
    await station.idle(2)
    assert await station.value(1) == 0x7829
    assert await station.value(5) == 0xEFFF and await station.value(6) == 0x09
    # A software reset clears the latches: no read is involved.
    station.apply(model.Status(remote_fault=True))
    await station.idle(4)
    station.apply(model.Status())
    await station.idle(2)
    assert await station.value(1) & 0x10 == 0x10
    await station.write(0, 0x8000)
    assert await station.value(1) == 0x7809


@cocotb.test()
async def test_the_clk_domain_copy_follows_writes_and_reset_releases_the_line(dut):
    """The control and advertisement the rest of the PHY sees equal the
    register block after every write, each reset or restart request is one
    clk pulse, and an asynchronous reset in the middle of a read releases
    the line at once, restores the defaults and leaves the PHY decoding."""
    station = Station(dut)
    await station.start()
    await station.idle(1)
    station.check_copy()
    assert int(dut.control.value) == 0x1000 and int(dut.an_advertisement.value) == 0x01E1
    await station.write(0, 0x5A5A)
    await station.write(4, 0x5C00)
    await station.write(0, 0x0200)
    await station.write(0, 0x8000)
    assert int(dut.control.value) == 0x1000 and int(dut.an_advertisement.value) == 0x01E1
    frame = model.read_frame(PHY_ADDR, 3)
    await station.send(frame[:50])
    assert int(dut.mdio_oe.value) == 1, "not driving when the reset came"
    await station.reset()
    station.check_copy()
    assert int(dut.control.value) == 0x1000 and int(dut.an_advertisement.value) == 0x01E1
    assert await station.value(3) == 0xC0DE


@cocotb.test()
async def test_the_line_is_released_while_idle_and_a_long_preamble_is_accepted(dut):
    """Two hundred idle MDC periods draw no drive, and a frame whose
    preamble runs to 132 ones decodes: the PHY wants at least 32."""
    station = Station(dut)
    await station.start()
    await station.idle(200)
    assert station.enables(0, 200) == [0] * 200
    await station.show([1] * 100 + model.read_frame(PHY_ADDR, 2)[32:])
    assert station.driven_bits(0, 115) == "1" * 100 + "01" + "10" + "00011" + "00010" + "Z"
    assert station.driven_bits(115, 132) == "0" + "0000101110101101"
    await station.idle(1)
    assert await station.value(0) == 0x1000
