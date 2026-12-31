"""cocotb testbench for ``rtl/eth_rmii.v``, the RMII Rev 1.2 MAC
interface, through its test-only top ``verification/rmii_tb.v``: the block
between ``eth_100basetx_line`` and ``eth_10baset``, with a far-end
10BASE-T block on its own clock and the bench acting as the channel and an
ideal CDR on the 100BASE-TX side.

The claims under test, each against ``rmii_model.py`` -- a model written
from the RMII and Ethernet rules that shares no structure with the RTL --
except where a test says it leans on the line-coding models for the wire
format alone:

- transmit at 100 Mb/s: the first preamble octet is consumed (it is /J/
  /K/ on the wire) and the nibbles the line block accepts are the model's;
  through the line block's loopback receiver the same frame comes back
  and the RMII receive cycles, preamble regenerated, equal the model's,
  with nothing on RMII between frames;
- transmit at 10 Mb/s: the preamble and SFD are consumed and the bits the
  10BASE-T block is offered at its cell starts are the model's; the
  far-end block, on a clock 100 ppm off, recovers the frame bit for bit
  with an end of frame and no error;
- receive elasticity (proposed row 21): the far-end source at +100 ppm
  and at -100 ppm from REF_CLK over two 1526-byte frames and a short one
  at each speed, every RMII cycle equal to the model's, no fault bit set;
- CRS_DV follows independently observed carrier onset and loss at either
  speed, including a preamble without data and a false carrier;
- a full FIFO rejects a write after its pointers wrap, and a dropped
  write is reported even if it never overlaps a REF_CLK edge;
- RXD and RX_ER carry coding and end delimiter errors and the receiver
  accepts the next clean frame;
- reset clears the RMII outputs and the fault bits.

Driving and sampling follow ``gf180-usb2-phy``'s testbenches: inputs
change on a ``FallingEdge`` and registered outputs are read on the
``FallingEdge`` after the ``RisingEdge`` that clocked them. The 10BASE-T
cell grids start at each block's reset release: the bench releases the
resets on a falling edge, so the next rising edge starts cell 0 of the
local and of the far-end grid. The ideal CDR delivers, per 125 MHz clock,
the symbols whose unit-interval centres fell in that clock: zero, one or
two, earliest in the low bits, which is the contract ``eth_100basetx_rx``
gets from ``eth_100basetx_cdr``. Nothing here claims a spec row as met.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-rmii.json``), not
a pytest module.
"""

import random
from bisect import bisect_left
from zlib import crc32

import cocotb
import eth_10baset_model as ten_model
import pcs_line_model as line_model
import rmii_model as model
from cocotb.clock import Clock
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

#: REF_CLK 50 MHz, the line block's 125 MHz and the 10BASE-T block's 100 MHz.
REF_NS = 20
LINE_NS = 8
TEN_NS = 10
#: 10BASE-T bit cells per clock: ten edges each.
CELL_EDGES = 10
SEED = 20261226
RATE_OFFSETS_PPM = (100, -100)
#: the minimum interpacket gap as REF_CLK cycles (100 Mb/s) and di-bits (10 Mb/s).
IPG_100_CYCLES = 96
IPG_10_DIBITS = 48
#: idle code groups between far-end frames on the 100 Mb/s line: the minimum gap.
IDLE_GROUPS = 24
#: The minimum interpacket gap in far-end 10BASE-T bit cells.
GAP_CELLS = 2 * IPG_10_DIBITS
#: pseudorandom frame lengths, in bytes from destination address to FCS.
LENGTHS = (64, 1518, 65, 300)
#: row 21's frame: 1526 bytes of preamble, SFD and frame.
ROW_21_LENGTHS = (1518, 1518, 64)
PREAMBLE_SFD_BITS = ten_model.PREAMBLE_SFD_BITS
#: cells of preamble and SFD the 10BASE-T block sends before the first data cell
PREAMBLE_CELLS = ten_model.PREAMBLE_SFD_BITS
#: cocotb ends a test's clocks and monitors with the test: a bench starts
#: its own at its first start(), and restarts them at a later one in the
#: same test.


def frames_of(rng, lengths):
    return [[rng.randrange(256) for _ in range(length)] for length in lengths]


def sign(ppm):
    return "plus" if ppm > 0 else "minus"


class Rmii:
    """Clocks, resets and the monitors; one log per interface."""

    def __init__(self, dut):
        self.dut = dut
        self.rx_log = []      # (rxd, crs_dv, rx_er) per REF_CLK cycle
        self.rx_times = []
        self.carrier_starts = []
        self.carrier_ends = []
        self.tx100_log = []   # (tx_valid, tx_nibble) per tx_ready interval of the line block
        self.tx10_log = []    # (tx_bit_valid, tx_bit) per local cell start
        self.far_log = []     # ("bit" | "eop" | "error", value) from the far-end receiver
        self.far_k = 0        # the far-end rising edge the next falling edge precedes
        self.clocks = None
        self.far_clock = None
        self.far_ppm = None
        self.monitors = []

    async def start(self, ppm=0.0, watch=(), speed_100=0, loopback_en=0, rx100_select=0, rx10_select=0):
        """Clocks, two edges in reset, then the monitors named in
        ``watch`` (any of ``rx``, ``tx100``, ``tx10``, ``far``)."""
        dut = self.dut
        for name, value in (("txd", 0), ("tx_en", 0), ("speed_100", speed_100), ("loopback_en", loopback_en),
                            ("rx100_select", rx100_select), ("far_count", 0), ("far_levels", 0),
                            ("far_tx_bit", 0), ("far_tx_valid", 0), ("rx10_select", rx10_select),
                            ("rx10_from_bench", 0), ("rx10_driven", 0)):
            getattr(dut, name).value = value
        dut.rst_n.value = 0
        dut.far_rst_n.value = 0
        for task in self.monitors:
            task.cancel()
        self.monitors = []
        for log in (self.rx_log, self.rx_times, self.carrier_starts, self.carrier_ends,
                    self.tx100_log, self.tx10_log, self.far_log):
            log.clear()
        # The local clocks are started at the first start() of a test; the
        # far clock again whenever its rate offset changes, in picoseconds
        # so 100 ppm (1 ps per period) stays on the simulator's grid.
        if self.clocks is None:
            self.clocks = [cocotb.start_soon(Clock(signal, period, unit="ns").start())
                           for signal, period in ((dut.ref_clk, REF_NS), (dut.line_clk, LINE_NS), (dut.ten_clk, TEN_NS))]
        if self.far_ppm != ppm:
            if self.far_clock is not None:
                self.far_clock.cancel()
            far_period_ps = round(TEN_NS * 1000 / (1 + ppm * 1e-6))
            self.far_clock = cocotb.start_soon(
                Clock(dut.ten_clk_far, far_period_ps, unit="ps", period_high=far_period_ps // 2).start())
            self.far_ppm = ppm
        # Held across three REF_CLK edges: the slowest clock must see the
        # synchronous reset in every domain, and the reset pulse of an
        # earlier test's end must not leave two domains reset at different times.
        for _ in range(3):
            await RisingEdge(dut.ref_clk)
        # Released on a falling edge: the next rising edge starts cell 0.
        await FallingEdge(dut.ten_clk)
        dut.rst_n.value = 1
        if "tx10" in watch:
            self.monitors.append(cocotb.start_soon(self._ten_tx_monitor()))
        for _ in range(3):
            await RisingEdge(dut.ten_clk_far)
        await FallingEdge(dut.ten_clk_far)
        dut.far_rst_n.value = 1
        self.monitors.append(cocotb.start_soon(self._far_edge_counter()))
        if "far" in watch:
            self.monitors.append(cocotb.start_soon(self._far_rx_monitor()))
        if "rx" in watch:
            self.monitors.append(cocotb.start_soon(self._rx_monitor()))
            self.monitors.append(cocotb.start_soon(self._carrier_monitor(speed_100)))
        if "tx100" in watch:
            self.monitors.append(cocotb.start_soon(self._line_tx_monitor()))
        await FallingEdge(dut.ref_clk)

    async def _rx_monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.ref_clk)
            self.rx_log.append((int(dut.rxd.value), int(dut.crs_dv.value), int(dut.rx_er.value)))
            self.rx_times.append(get_sim_time(unit="ns"))

    async def _carrier_monitor(self, speed_100):
        carrier = self.dut.rx_carrier if speed_100 else self.dut.squelch_carrier
        while True:
            await RisingEdge(carrier)
            self.carrier_starts.append(get_sim_time(unit="ns"))
            await FallingEdge(carrier)
            self.carrier_ends.append(get_sim_time(unit="ns"))

    async def _line_tx_monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.line_clk)
            if int(dut.ready_from_line.value):
                valid = int(dut.u_dut.tx_valid.value)
                self.tx100_log.append((valid, int(dut.u_dut.tx_nibble.value) if valid else 0))

    async def _ten_tx_monitor(self):
        """The bits the 10BASE-T block samples at each cell start, from the
        falling edge before cell 0. The 64 cells of the line block's own
        preamble and SFD carry tx_bit_valid with a tx_bit it does not look
        at, so they are not logged."""
        dut = self.dut
        k, skip, was_valid = 0, 0, 0
        while True:
            if k % CELL_EDGES == 0:
                valid = int(dut.u_dut.tx_bit_valid.value)
                if valid and not was_valid:
                    skip = ten_model.PREAMBLE_SFD_BITS
                if valid and skip:
                    skip -= 1
                else:
                    self.tx10_log.append((valid, int(dut.u_dut.tx_bit.value) if valid else 0))
                was_valid = valid
            await FallingEdge(dut.ten_clk)
            k += 1

    async def _far_edge_counter(self):
        """Counts far-end edges from the one before cell 0, so a driver can
        find the falling edges that precede cell starts."""
        dut = self.dut
        k = 0
        while True:
            self.far_k = k
            await FallingEdge(dut.ten_clk_far)
            k += 1

    async def _far_rx_monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.ten_clk_far)
            if int(dut.far_rx_valid.value):
                self.far_log.append(("bit", int(dut.far_rx_bit.value)))
            if int(dut.far_rx_eop.value):
                self.far_log.append(("eop", 0))
            if int(dut.far_rx_error.value):
                self.far_log.append(("error", 0))

    async def mac_send_100(self, frame, gap=IPG_100_CYCLES):
        """A frame from the MAC at 100 Mb/s: one di-bit per REF_CLK cycle,
        then ``gap`` cycles of interpacket gap."""
        dut = self.dut
        await FallingEdge(dut.ref_clk)
        for dibit in model.dibits(model.mac_frame(frame)):
            dut.txd.value = dibit
            dut.tx_en.value = 1
            await FallingEdge(dut.ref_clk)
        dut.tx_en.value = 0
        dut.txd.value = 0
        for _ in range(gap):
            await FallingEdge(dut.ref_clk)

    async def mac_send_10(self, frame, gap_dibits=IPG_10_DIBITS):
        """A frame from the MAC at 10 Mb/s: each di-bit held ten REF_CLK
        cycles from the tx_en rise, then the gap."""
        dut = self.dut
        await FallingEdge(dut.ref_clk)
        for dibit in model.dibits(model.mac_frame(frame)):
            dut.txd.value = dibit
            dut.tx_en.value = 1
            for _ in range(CELL_EDGES):
                await FallingEdge(dut.ref_clk)
        dut.tx_en.value = 0
        dut.txd.value = 0
        for _ in range(gap_dibits * CELL_EDGES):
            await FallingEdge(dut.ref_clk)

    async def far_send_10(self, bits, gap_cells=GAP_CELLS):
        """The far-end 10BASE-T block sends ``bits`` after its own preamble
        and SFD, one per far cell, then the gap."""
        dut = self.dut
        # The block adds 64 cells of preamble and SFD before it looks at
        # tx_bit, so the first bit is held from the cell that starts them.
        await self._far_cell_edge()
        dut.far_tx_valid.value = 1
        dut.far_tx_bit.value = bits[0]
        for _ in range(PREAMBLE_CELLS * CELL_EDGES):
            await FallingEdge(dut.ten_clk_far)
        for bit in bits:
            dut.far_tx_bit.value = bit
            for _ in range(CELL_EDGES):
                await FallingEdge(dut.ten_clk_far)
        dut.far_tx_valid.value = 0
        for _ in range(gap_cells * CELL_EDGES):
            await FallingEdge(dut.ten_clk_far)

    async def _far_cell_edge(self):
        while self.far_k % CELL_EDGES:
            await FallingEdge(self.dut.ten_clk_far)

    async def far_stream_100(self, levels, ppm):
        """Drive the far-end receiver with ``levels`` (the model's MLT-3
        codes, one per unit interval) at ``ppm`` from the local clock: the
        ideal CDR hands ``eth_100basetx_rx`` the symbols whose unit-interval
        centres fell in each 125 MHz clock. Returns when the stream is over."""
        dut = self.dut
        # Use relative phase in integer half-period units. A source period
        # is 2 * scale and each local period advances by 2 * rate. The first
        # source interval starts half a local cycle after the first window.
        scale = 1_000_000
        rate = scale + ppm
        window_end = -rate
        next_center = scale
        source = 0
        await FallingEdge(dut.line_clk)
        count_seen, word_seen = -1, -1
        while True:
            count = word = 0
            while source < len(levels) and next_center <= window_end:
                word |= levels[source] << (2 * count)
                count += 1
                source += 1
                next_center += 2 * scale
            assert count <= 2, f"CDR word overfilled at source symbol {source}"
            if count != count_seen:
                dut.far_count.value = count
                count_seen = count
            if word != word_seen:
                dut.far_levels.value = word
                word_seen = word
            if source == len(levels) and not count:
                return
            window_end += 2 * rate
            await FallingEdge(dut.line_clk)

    async def wait(self, ns):
        await Timer(ns, unit="ns")


def first_difference(seen, expected):
    for index, (a, b) in enumerate(zip(seen, expected)):
        if tuple(a) != tuple(b):
            return index
    return None


def check_rx(bench, expected_frames, what, hold=1):
    """Check every data and error slot, plus CRS_DV against line-side carrier."""
    log = bench.rx_log
    assert len(bench.carrier_starts) == len(bench.carrier_ends) == len(expected_frames), (
        f"{what}: line receiver saw {len(bench.carrier_starts)} onsets and {len(bench.carrier_ends)} losses, "
        f"expected {len(expected_frames)} frames")
    position = 0
    for index, (expected, carrier_start, carrier_end) in enumerate(
        zip(expected_frames, bench.carrier_starts, bench.carrier_ends)
    ):
        onset = model.frame_start(log, position)
        assert onset is not None, f"{what}: frame {index} never appeared on RMII"
        delay = bench.rx_times[onset] - carrier_start
        assert 0 <= delay <= 5 * REF_NS, f"{what}: carrier onset delayed {delay:g} ns"
        start = next((i for i in range(onset, len(log)) if log[i][0]), None)
        assert start is not None and start > onset, f"{what}: missing the carrier-only interval before data"
        assert all(cycle == (0, 1, 0) for cycle in log[onset:start]), (
            f"{what}: RMII did not hold carrier with RXD=00 before the preamble")
        assert all(cycle == model.IDLE for cycle in log[max(0, onset - hold):onset])
        # Two synchronizer stages and registered outputs, plus clock phase.
        # The 10 Mb/s reader can change its output only at a slot boundary.
        edges = [bisect_left(bench.rx_times, carrier_end + n * REF_NS, lo=start) for n in (3, 5)]
        earliest, latest = ((edge - start + hold - 1) // hold for edge in edges)
        for active in range(earliest, latest + 1):
            wanted = model.with_carrier(expected, active, hold_error=hold > 1)
            end = start + len(wanted) * hold
            samples = log[start:end:hold]
            if samples == wanted and log[end:end + hold] == [model.IDLE] * hold:
                break
        else:
            where = first_difference(samples, wanted)
            if where is None:
                mismatch = "frame length or gap"
            elif samples[where][0] != wanted[where][0]:
                mismatch = f"RXD mismatch at slot {where}: {samples[where][0]} vs {wanted[where][0]}"
            else:
                mismatch = f"slot {where}: {samples[where]} vs {wanted[where]}"
            raise AssertionError(f"{what}: frame {index}: {mismatch}; carrier loss at {carrier_end:g} ns, "
                                 f"drain expected at slots {earliest}..{latest}")
        if hold > 1:
            for slot, sample in enumerate(samples):
                offset = start + slot * hold
                assert log[offset:offset + hold] == [sample] * hold, (
                    f"{what}: frame {index}: pins changed within slot {slot}")
        position = end + hold
    extra = model.frame_start(log, position)
    assert extra is None, f"{what}: unexpected RMII activity at cycle {extra}: {log[extra]}"


def check_stream(log, expected_frames, what, what_per_frame):
    """The transmit log: each frame's entries as ``(1, value)`` in the
    model's order, ended by one ``(0, 0)``, with ``(0, 0)`` only between."""
    position = 0
    for index, values in enumerate(expected_frames):
        while position < len(log) and tuple(log[position]) == (0, 0):
            position += 1
        assert position < len(log), f"{what}: {what_per_frame} {index} never started"
        wanted = [(1, value) for value in values] + [(0, 0)]
        seen = log[position:position + len(wanted)]
        assert len(seen) == len(wanted), (
            f"{what}: {what_per_frame} {index}: {len(seen) - 1} entries after its start, the model has {len(values)}")
        where = first_difference(seen, wanted)
        assert where is None, (
            f"{what}: {what_per_frame} {index}: entry {where} is {tuple(seen[where])}, the model's {wanted[where]}; "
            f"RTL {log[position:position + 16]}, model {wanted[:16]}")
        position += len(wanted)
    assert all(tuple(entry) == (0, 0) for entry in log[position:]), (
        f"{what}: the line side was offered data after the last frame: {log[position:position + 4]}")


def check_far_frames(log, expected_frames, what):
    """The far-end receiver's log as frames: the model's bits, each closed
    by an end of frame, and no error."""
    frames, current = [], []
    for kind, value in log:
        if kind == "bit":
            current.append(value)
        else:
            frames.append((current, kind))
            current = []
    assert not current, f"{what}: the far end left {len(current)} bits open"
    assert [kind for _, kind in frames] == ["eop"] * len(expected_frames), (
        f"{what}: the far end closed its frames as {[kind for _, kind in frames]}, "
        f"expected {len(expected_frames)} clean ends")
    for index, (bits, expected) in enumerate(zip((bits for bits, _ in frames), expected_frames)):
        assert bits == expected, (
            f"{what}: frame {index}: the far end recovered {len(bits)} bits against the model's {len(expected)}; "
            f"first difference at bit {next((i for i, (a, b) in enumerate(zip(bits, expected)) if a != b), None)}")


def check_no_fault(dut, what):
    fault = int(dut.fault.value)
    assert fault == 0, (
        f"{what}: fault bits {fault:05b}: a receive buffer ran dry inside a frame ([0], [2]), "
        f"dropped an entry ([1], [3]) or the transmit buffer ran dry ([4])")


def far_levels_100(nibble_lists, tail_groups=200, gap_groups=IDLE_GROUPS):
    """The model's MLT-3 levels of ``nibble_lists`` sent as frames between
    gaps of idle, after idle for the receiver to lock."""
    return far_levels_100_symbols(
        (line_model.frame_symbols(nibbles) for nibbles in nibble_lists), tail_groups=tail_groups, gap_groups=gap_groups,
    )


def far_levels_100_symbols(symbols_lists, tail_groups=200, gap_groups=IDLE_GROUPS):
    """The same for lists of raw symbols, each sent as supplied."""
    transmitter = line_model.Transmitter()
    transmitter.send_idle(IDLE_GROUPS)
    for symbols in symbols_lists:
        transmitter.send_symbols(symbols)
        transmitter.send_idle(gap_groups)
    transmitter.send_idle(tail_groups)
    return [step.level_code for step in transmitter.drain()]


@cocotb.test()
async def test_ideal_cdr_delivers_all_symbols_at_shifted_epochs(dut):
    nibbles = [model.tx_nibbles_100(frame) for frame in frames_of(random.Random(SEED), (64, 64))]
    levels = far_levels_100(nibbles)
    b = Rmii(dut)
    # Start the clocks here before the other tests advance simulation.
    # The first stream straddles 2**17 ns on a sub-nanosecond phase.
    for delay_ps in (120_315_002, 32_001):
        await Timer(delay_ps, unit="ps")
        await b.start(watch=("rx",), speed_100=1)
        counts, delivered = [], []

        async def capture_words():
            while True:
                await RisingEdge(dut.line_clk)
                count = int(dut.far_count.value)
                word = int(dut.far_levels.value)
                if count or delivered:
                    counts.append(count)
                    delivered.extend((word >> (2 * lane)) & 3 for lane in range(count))

        capture = cocotb.start_soon(capture_words())
        await b.far_stream_100(levels, 0)
        capture.cancel()
        assert counts == [1] * len(levels), f"0 ppm lost timing at epoch offset {delay_ps} ps"
        assert delivered == levels
        await b.wait(3_000)
        check_rx(b, [model.rx_dibits_100(n) for n in nibbles], f"0 ppm at epoch offset {delay_ps} ps")
        check_no_fault(dut, "shifted CDR")


@cocotb.test()
async def test_tx_100_matches_the_golden_model_through_the_line_loopback(dut):
    """Transmit at 100 Mb/s: the first preamble octet is consumed, the
    nibbles the line block accepts are the model's, and through the line
    block's loopback the frame returns on RMII as the model lists it."""
    b = Rmii(dut)
    await b.start(watch=("rx", "tx100"), speed_100=1, loopback_en=1, rx100_select=1)
    await b.wait(2_000)    # the loopback receiver's descrambler locks on idle
    sent = frames_of(random.Random(SEED), LENGTHS)
    for frame in sent:
        await b.mac_send_100(frame)
    await b.wait(3_000)
    nibbles = [model.tx_nibbles_100(frame) for frame in sent]
    check_stream(b.tx100_log, nibbles, "100 Mb/s transmit", "frame")
    check_rx(b, [model.rx_dibits_100(n) for n in nibbles], "100 Mb/s loopback receive")
    check_no_fault(dut, "100 Mb/s transmit")


@cocotb.test()
async def test_tx_100_keeps_the_end_marker_in_a_full_buffer(dut):
    """A frame whose transmission starts late, at four queued entries, fills
    the transmit buffer by its end. The entry the line takes has to free its
    place in time for the end marker. The phases are ones at which it does so
    only if the read pointer moves on the edge that takes the entry. The
    later start is forced here: the bench's parameters are the top's."""
    b = Rmii(dut)
    tx = dut.u_dut
    frame = frames_of(random.Random(SEED), (64,))[0]
    for delay, phase_ns in [(d, p) for d in (0, 1) for p in range(3)]:
        await b.start(speed_100=1)
        for clock in b.clocks:
            clock.cancel()
        await Timer(REF_NS, unit="ns")
        b.clocks = [cocotb.start_soon(Clock(dut.ref_clk, REF_NS, unit="ns").start()),
                    cocotb.start_soon(Clock(dut.ten_clk, TEN_NS, unit="ns").start())]
        await Timer(phase_ns + 1, unit="ns")
        b.clocks.append(cocotb.start_soon(Clock(dut.line_clk, LINE_NS, unit="ns").start()))
        await b.start(watch=("tx100",), speed_100=1)
        tx.t100_short.value = Force(1)

        async def start_at_four():
            while int(tx.u_tx100.count.value) < 4:
                await FallingEdge(dut.line_clk)
            tx.t100_short.value = Release()

        starting = cocotb.start_soon(start_at_four())
        for _ in range(delay):
            await FallingEdge(dut.ref_clk)
        await b.mac_send_100(frame)
        await b.wait(1_000)
        assert starting.done(), "the buffer never held four entries"
        what = f"100 Mb/s transmit from a full buffer, phase {phase_ns} ns, delay {delay}"
        assert int(tx.u_tx100.overflow.value) == 0, f"{what}: an entry was dropped"
        check_stream(b.tx100_log, [model.tx_nibbles_100(frame)], what, "frame")
        check_no_fault(dut, what)


@cocotb.test()
async def test_tx_10_matches_the_golden_model_at_the_far_phy(dut):
    """Transmit at 10 Mb/s: the preamble and SFD are consumed, the bits the
    10BASE-T block samples are the model's, and the far-end block, on a
    clock 100 ppm faster, recovers the frame bit for bit."""
    b = Rmii(dut)
    await b.start(ppm=100, watch=("tx10", "far"))
    sent = frames_of(random.Random(SEED), LENGTHS)
    for frame in sent:
        await b.mac_send_10(frame)
    await b.wait(20_000)
    bits = [model.tx_bits_10(frame) for frame in sent]
    check_stream(b.tx10_log, bits, "10 Mb/s transmit", "frame")
    check_far_frames(b.far_log, bits, "the far-end 10BASE-T block")
    check_no_fault(dut, "10 Mb/s transmit")


@cocotb.test()
async def test_first_frame_after_each_speed_change(dut):
    """One idle REF_CLK period between a new selection and the first di-bit."""
    b = Rmii(dut)
    await b.start(watch=("tx10", "tx100", "far"), speed_100=1)
    frame_10, frame_100 = frames_of(random.Random(SEED), (64, 65))
    dut.speed_100.value = 0
    await b.mac_send_10(frame_10)
    dut.speed_100.value = 1
    await b.mac_send_100(frame_100)
    check_far_frames(b.far_log, [model.tx_bits_10(frame_10)], "first frame after switching to 10 Mb/s")
    check_stream(b.tx100_log, [model.tx_nibbles_100(frame_100)], "first frame after switching to 100 Mb/s", "frame")
    check_no_fault(dut, "speed changes")


async def elasticity_100(dut, ppm):
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1)
    sent = frames_of(random.Random(SEED + ppm), ROW_21_LENGTHS)
    nibbles = [model.tx_nibbles_100(frame) for frame in sent]
    await b.far_stream_100(far_levels_100(nibbles), ppm)
    await b.wait(3_000)
    what = f"100 Mb/s receive at {ppm:+d} ppm"
    check_rx(b, [model.rx_dibits_100(n) for n in nibbles], what)
    check_no_fault(dut, what)


async def elasticity_10(dut, ppm):
    b = Rmii(dut)
    await b.start(ppm=ppm, watch=("rx",))
    sent = frames_of(random.Random(SEED + ppm), ROW_21_LENGTHS)
    bits = [model.tx_bits_10(frame) for frame in sent]
    for frame_bits in bits:
        await b.far_send_10(frame_bits)
    await b.wait(50_000)
    what = f"10 Mb/s receive at {ppm:+d} ppm"
    check_rx(b, [model.rx_dibits_10(frame_bits) for frame_bits in bits], what, hold=CELL_EDGES)
    check_no_fault(dut, what)


@cocotb.test()
async def test_rx_elasticity_100_at_plus_100_ppm(dut):
    """Receive at 100 Mb/s with the far-end source 100 ppm faster than
    REF_CLK: two 1526-byte frames and a short one, every RMII cycle as the
    model lists it (proposed row 21)."""
    await elasticity_100(dut, 100)


@cocotb.test()
async def test_rx_elasticity_100_at_minus_100_ppm(dut):
    """Receive at 100 Mb/s with the far-end source 100 ppm slower than
    REF_CLK: two 1526-byte frames and a short one, every RMII cycle as the
    model lists it (proposed row 21)."""
    await elasticity_100(dut, -100)


@cocotb.test()
async def test_rx_elasticity_10_at_plus_100_ppm(dut):
    """Receive at 10 Mb/s from a far-end 10BASE-T block 100 ppm faster than
    REF_CLK: two 1526-byte frames and a short one, every RMII cycle as the
    model lists it (proposed row 21)."""
    await elasticity_10(dut, 100)


@cocotb.test()
async def test_rx_elasticity_10_at_minus_100_ppm(dut):
    """Receive at 10 Mb/s from a far-end 10BASE-T block 100 ppm slower than
    REF_CLK: two 1526-byte frames and a short one, every RMII cycle as the
    model lists it (proposed row 21)."""
    await elasticity_10(dut, -100)


@cocotb.test()
async def test_receive_interpacket_spacing_at_both_speeds(dut):
    """A MAC recovers RX_DV by ORing the two CRS_DV samples of each
    nibble. Check frame boundaries independently of the PHY's own state."""
    b = Rmii(dut)
    payload = bytes(range(60))
    frame = list(payload + crc32(payload).to_bytes(4, "little"))
    expected = model.dibits(model.mac_frame(frame))
    for speed in (10, 100):
        hold = CELL_EDGES if speed == 10 else 1
        for gap in (36, 60, 96):
            await b.start(watch=("rx",), speed_100=int(speed == 100))
            if speed == 10:
                for _ in range(2):
                    await b.far_send_10(model.tx_bits_10(frame), gap_cells=gap)
                await b.wait(12_000)
            else:
                levels = far_levels_100([model.tx_nibbles_100(frame)] * 2, gap_groups=gap // 4)
                await b.far_stream_100(levels, 0)
                await b.wait(1_000)

            what = f"{speed} Mb/s, {gap}-bit gap"
            check_no_fault(dut, what)
            assert not any(er for _, _, er in b.rx_log), what
            first = next(i for i, (data, _, _) in enumerate(b.rx_log) if data)
            samples = b.rx_log[first::hold]
            starts, received = [], []
            active = False
            for slot in range(0, len(samples) - 1, 2):
                low, high = samples[slot:slot + 2]
                valid = low[1] or high[1]
                if valid and not active:
                    starts.append(slot)
                    received.append([])
                if valid:
                    received[-1].extend([low[0], high[0]])
                active = valid
            assert len(received) == 2, f"{what}: MAC saw {len(received)} RX_DV intervals"
            # Carrier can precede the first preamble di-bit of a frame.
            idle = starts[1] - len(received[0])
            for i, data in enumerate(received):
                leading = len(data) - len(expected)
                assert leading >= 0 and not any(data[:leading]) and data[leading:] == expected, f"{what}: frame {i}"
                starts[i] += leading
            # /T/R/ occupies two more nibble times ahead of the IDLE
            # groups. /J/K/ replaces, rather than adds to, the preamble.
            spacing = gap + (8 if speed == 100 else 0)
            assert 2 * (starts[1] - starts[0] - len(expected)) == spacing, what
            # A full gap allows early carrier with zero RXD. With a
            # compressed gap allow only one leading carrier-only nibble.
            minimum_idle = gap - 4 if gap < 96 else 4
            assert 2 * idle >= minimum_idle, f"{what}: only {2 * idle} idle bits"


@cocotb.test()
async def test_crs_dv_toggles_after_carrier_loss_at_both_speeds(dut):
    """Ordinary 64-byte frames have data left to drain after carrier loss."""
    b = Rmii(dut)
    frame = [0xFF] * 64
    await b.start(watch=("rx",), speed_100=1)
    nibbles = model.tx_nibbles_100(frame)
    # The single nibble cannot reach RX100_START before the delimiter.
    await b.far_stream_100(far_levels_100([[5], nibbles]), 0)
    await b.wait(3_000)
    check_rx(b, [model.rx_dibits_100([5]), model.rx_dibits_100(nibbles)], "carrier loss at 100 Mb/s")
    assert (3, 0, 0) in b.rx_log, "100 Mb/s payload never drained with carrier low"
    check_no_fault(dut, "carrier loss at 100 Mb/s")

    await b.start(watch=("rx",))
    bits = model.tx_bits_10(frame)
    partial = [0, 0, 0, 0, 1, 1]
    await b.far_send_10(bits)
    await b.far_send_10(partial)
    await b.far_send_10([1, 0])
    await b.wait(50_000)
    assert (3, 0, 0) in b.rx_log, "10 Mb/s payload never drained with carrier low"
    check_rx(b, [model.rx_dibits_10(x) for x in (bits, partial, [1, 0])], "carrier loss at 10 Mb/s", hold=CELL_EDGES)
    check_no_fault(dut, "carrier loss at 10 Mb/s")


class FifoDriver:
    """Drive one receive FIFO directly for directed CDC boundary conditions."""

    def __init__(self, dut, speed):
        adapter = dut.u_dut
        self.fifo = getattr(adapter, f"u_rx{speed}")
        # The 100 Mb/s writer registers its entry on the way into the buffer
        # (issue #166): drive the buffer's own port, as at 10 Mb/s.
        stage = "_q" if speed == 100 else ""
        self.push = getattr(adapter, f"rx{speed}_push{stage}")
        self.din = getattr(adapter, f"rx{speed}_din{stage}")
        self.pop = getattr(adapter, f"rx{speed}_pop")
        self.wclk = dut.line_clk if speed == 100 else dut.ten_clk
        self.rclk = dut.ref_clk
        self.depth = 1 << (len(self.fifo.count) - 1)
        self.push.value = Force(0)
        self.pop.value = Force(0)

    async def write(self, values):
        await FallingEdge(self.wclk)
        for value in values:
            self.din.value = Force(value)
            self.push.value = Force(1)
            await FallingEdge(self.wclk)
        self.push.value = Force(0)

    async def drain(self, expected):
        for _ in range(3):
            await FallingEdge(self.rclk)
        assert int(self.fifo.count.value) == len(expected)
        for value in expected:
            assert int(self.fifo.dout.value) == value
            self.pop.value = Force(1)
            await FallingEdge(self.rclk)
        self.pop.value = Force(0)
        assert int(self.fifo.empty.value) == 1
        for _ in range(3):
            await FallingEdge(self.wclk)

    def release(self):
        self.push.value = Release()
        self.pop.value = Release()
        self.din.value = Release()


@cocotb.test()
async def test_fifo_full_after_wrap_preserves_unread_entries(dut):
    b = Rmii(dut)
    await b.start(speed_100=1)
    driver = FifoDriver(dut, 100)
    await driver.write(range(driver.depth))
    await driver.drain(range(driver.depth))

    refill = range(driver.depth, 2 * driver.depth)
    await driver.write(refill)
    await driver.write([63])
    assert int(driver.fifo.full.value) == 1, "a full FIFO appeared writable after pointer wrap"
    await driver.drain(refill)
    driver.release()


@cocotb.test()
async def test_rx_100_entry_reaches_the_buffer_one_line_clock_after_the_writer(dut):
    """The 100 Mb/s writer's entry is registered on the way into the receive
    buffer (issue #166). Measure that stage over a frame: the buffer's write
    pointer moves on exactly the line clock after each one in which the
    writer offered an entry, and on no other."""
    b = Rmii(dut)
    await b.start(speed_100=1)
    adapter = dut.u_dut
    payload = bytes(range(60))
    nibbles = model.tx_nibbles_100(list(payload + crc32(payload).to_bytes(4, "little")))
    offered, moved = [], []

    async def watch():
        pointer = int(adapter.u_rx100.wbin.value)
        cycle = 0
        while True:
            await FallingEdge(dut.line_clk)
            now = int(adapter.u_rx100.wbin.value)
            if now != pointer:
                moved.append(cycle)
            if int(adapter.rx100_push.value):
                offered.append(cycle)
            pointer = now
            cycle += 1

    monitor = cocotb.start_soon(watch())
    await b.far_stream_100(far_levels_100([nibbles]), 0)
    await b.wait(3_000)
    monitor.cancel()
    assert len(offered) >= len(nibbles)
    # An entry offered before edge n is held after it and written at edge
    # n + 1, so the pointer is seen to move two samples after the offer: one
    # line clock more than the unregistered write.
    assert moved == [cycle + 2 for cycle in offered]


@cocotb.test()
async def test_single_receive_overflow_crosses_to_ref_clk_at_both_speeds(dut):
    b = Rmii(dut)
    for speed, fault_bit in ((100, 1), (10, 3)):
        await b.start(speed_100=int(speed == 100))
        driver = FifoDriver(dut, speed)
        await driver.write([0] * driver.depth)
        assert int(driver.fifo.full.value) == 1
        assert not (int(dut.fault.value) & (1 << fault_bit))

        # Exactly one write attempt while full, entirely between REF_CLK
        # rising edges. A two-flop synchronizer alone misses the event.
        await RisingEdge(dut.ref_clk)
        edge = get_sim_time(unit="ns")
        await Timer(1, unit="ns")
        driver.push.value = Force(1)
        await RisingEdge(driver.wclk)
        await Timer(1, unit="ns")
        driver.push.value = Force(0)
        assert get_sim_time(unit="ns") < edge + REF_NS

        for _ in range(6):
            await FallingEdge(dut.ref_clk)
        assert int(dut.fault.value) & (1 << fault_bit), f"{speed} Mb/s FIFO overflow was lost"
        driver.release()
        dut.rst_n.value = 0
        await FallingEdge(dut.ref_clk)
        assert int(dut.fault.value) == 0


def manchester_changes(bits, violate_at=None, start_ns=0.0, idle_half_bits=None):
    """``(time in ns, level)`` changes of ``bits`` in IEEE 802.3 order on
    the 10BASE-T line, half bits of 50 ns from ``start_ns``, with the cell
    of bit ``violate_at`` left without a mid-bit transition (both halves
    low), then idle. This is the waveform, not a decode: the order alone
    is taken from the 10BASE-T model's constants."""
    half_bits = []
    for index, bit in enumerate(bits):
        if index == violate_at:
            half_bits += [0, 0]
        else:
            half_bits += [0, 1] if bit else [1, 0]
    # By default use the far transmitter's start-of-idle high time.
    half_bits += [1] * (ten_model.eop_high_half_bits() if idle_half_bits is None else idle_half_bits)
    changes = [(start_ns, half_bits[0])]
    previous = half_bits[0]
    for index, level in enumerate(half_bits):
        if level != previous:
            changes.append((start_ns + index * ten_model.HALF_BIT_NS, level))
            previous = level
    if previous:
        changes.append((start_ns + len(half_bits) * ten_model.HALF_BIT_NS, 0))
    return changes


async def drive_line_10(dut, changes):
    for time, level in changes:
        now = get_sim_time(unit="ns")
        if time > now:
            await Timer(round(time - now, 3), unit="ns")
        dut.rx10_driven.value = 1
        dut.rx10_from_bench.value = level
    dut.rx10_driven.value = 0


@cocotb.test()
async def test_short_10_mbps_frame_bridges_squelch_loss_before_playout(dut):
    b = Rmii(dut)
    bits = [1, 0]
    gaps = []
    for phase in range(0, CELL_EDGES * REF_NS, REF_NS):
        await b.start(watch=("rx",), rx10_select=1)
        # A 150 ns end pulse terminates this runt before the reader's next
        # di-bit boundary at some phases of the 200 ns RMII slot.
        start = get_sim_time(unit="ns") + 1_000 + phase
        changes = manchester_changes(ten_model.preamble_sfd_bits() + bits, start_ns=start, idle_half_bits=3)
        await drive_line_10(dut, changes)
        await b.wait(12_000)
        check_rx(b, [model.rx_dibits_10(bits)], "two-bit frame across squelch loss", hold=CELL_EDGES)
        first_data = next(i for i, (rxd, _, _) in enumerate(b.rx_log) if rxd)
        gaps.append(b.rx_times[first_data] - b.carrier_ends[0])
        check_no_fault(dut, "two-bit frame across squelch loss")
    assert max(gaps) >= 4 * REF_NS, "no phase lost carrier ahead of FIFO playout and its CDC latency"


@cocotb.test()
async def test_carrier_without_decoded_data_at_both_speeds(dut):
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1)
    # Neither an isolated zero nor just two adjacent zeros qualify. Once
    # false carrier has qualified, an embedded /J/K/ cannot start a frame.
    noise = [
        [line_model.Group(0b11011)], [line_model.Group(0b11001)],
        # The two zeros span eleven bits, one beyond the carrier window.
        [line_model.Group(0b01111), "I", line_model.Group(0b01111)],
    ]
    malformed = ["J", line_model.Group(0), 3, *line_model.frame_symbols([1, 2, 3]), *([0xF] * 40)]
    await b.far_stream_100(far_levels_100_symbols([*noise, malformed]), 0)
    await b.wait(500)
    active = [sample for sample in b.rx_log if sample != model.IDLE]
    assert active and active[0] == (0, 1, 0)
    assert active[-1] == (2, 1, 0)
    assert active.count((2, 1, 0)) >= 60, "bad SSD did not report false carrier through the remaining groups"
    check_carrier_only(b, [(0, 1, 0), (2, 1, 0)])

    await b.start(watch=("rx",), speed_100=1)
    # Zeros at the two ends of a ten-bit window just qualify.
    edge = [line_model.Group(0b01111), line_model.Group(0b11110)]
    await b.far_stream_100(far_levels_100_symbols([edge]), 0)
    await b.wait(500)
    check_carrier_only(b, [(2, 1, 0)])
    assert b.carrier_ends[0] - b.carrier_starts[0] == 10 * LINE_NS

    await b.start(watch=("rx",), rx10_select=1)
    preamble = ten_model.preamble_sfd_bits()[:32]
    await drive_line_10(dut, manchester_changes(preamble, start_ns=get_sim_time(unit="ns") + 1_000))
    await b.wait(2_000)
    check_carrier_only(b, [(0, 1, 0)])
    assert b.carrier_ends[0] - b.carrier_starts[0] >= 32 * 100
    check_no_fault(dut, "carrier without decoded data")


def check_carrier_only(bench, allowed):
    assert len(bench.carrier_starts) == len(bench.carrier_ends) == 1
    onset = model.frame_start(bench.rx_log)
    assert onset is not None, "line activity never asserted CRS_DV"
    end = next(i for i in range(onset, len(bench.rx_log)) if bench.rx_log[i] == model.IDLE)
    assert 0 <= bench.rx_times[onset] - bench.carrier_starts[0] <= 5 * REF_NS
    assert 0 <= bench.rx_times[end] - bench.carrier_ends[0] <= 5 * REF_NS
    assert all(sample in allowed for sample in bench.rx_log[onset:end])
    assert model.frame_start(bench.rx_log, end) is None


@cocotb.test()
async def test_malformed_esd_corrupts_a_frame_with_valid_fcs(dut):
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1)
    payload = bytes(frames_of(random.Random(SEED), (60,))[0])
    fcs = crc32(payload)
    nibbles = model.tx_nibbles_100(list(payload + fcs.to_bytes(4, "little")))
    sound = line_model.frame_symbols(nibbles)
    broken = [*sound[:-1], line_model.Group(0)]
    data_in_esd = [*sound[:-1], 2]
    empty_bad = [*line_model.SSD, "T", line_model.Group(0)]
    await b.far_stream_100(far_levels_100_symbols([sound, broken, data_in_esd, empty_bad, sound]), 0)
    await b.wait(3_000)
    clean = model.rx_dibits_100(nibbles)
    bad_fcs = model.rx_dibits_100(nibbles, bad_end=True)
    check_rx(b, [clean, bad_fcs, bad_fcs, model.rx_dibits_100([], bad_end=True), clean],
             "clean and malformed delimiters")
    # Recover the actual bytes on RXD without using RX_ER to reject them.
    # The error indication locates the last nibble of the malformed frame.
    first_error = next(i for i, (_, _, er) in enumerate(b.rx_log) if er)
    dibits = [data for data, _, _ in b.rx_log[first_error + 2 - 4 * 64:first_error + 2]]
    frame = bytes(sum(dibits[i + bit] << (2 * bit) for bit in range(4)) for i in range(0, len(dibits), 4))
    assert frame[:-4] == payload and int.from_bytes(frame[-4:], "little") != crc32(frame[:-4])
    check_no_fault(dut, "malformed ESD")


@cocotb.test()
async def test_manchester_error_ignores_embedded_preamble_until_carrier_loss(dut):
    """The line decoder can find a second SFD without a new carrier event."""
    b = Rmii(dut)
    await b.start(watch=("rx",), rx10_select=1)
    payload = bytes(range(60))
    bits = model.tx_bits_10(list(payload + crc32(payload).to_bytes(4, "little")))
    preamble = ten_model.preamble_sfd_bits()
    damaged = preamble + bits[:200] + [0] + preamble + bits
    start = get_sim_time(unit="ns") + 1_000
    await drive_line_10(dut, manchester_changes(damaged, violate_at=len(preamble) + 200, start_ns=start))
    await drive_line_10(dut, manchester_changes(preamble + bits, start_ns=start + (len(damaged) + 96) * 100))
    await b.wait(12_000)
    check_no_fault(dut, "embedded SFD after a Manchester error")
    check_rx(b, [model.rx_dibits_10(bits[:200], error=True), model.rx_dibits_10(bits)],
             "embedded SFD after a Manchester error", hold=CELL_EDGES)


@cocotb.test()
async def test_rx_er_reports_coding_errors_at_both_speeds(dut):
    """100 Mb/s replaces the damaged suffix. At 10 Mb/s even an error just
    after SFD reaches the MAC on a complete nibble. Check frame recovery."""
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1)
    rng = random.Random(SEED)
    payload = bytearray(frames_of(rng, (60,))[0])
    frames, expected = [], []
    error_at = 64  # 14 post-SSD preamble/SFD nibbles + 50 payload nibbles
    for nibble, replacement in ((7, "I"), (15, "T"), (0, line_model.Group(0))):
        payload[25] = (payload[25] & 0xf0) | nibble
        fcs = crc32(payload).to_bytes(4, "little")
        data = model.tx_nibbles_100(list(payload + fcs))
        assert data[error_at] == nibble
        if isinstance(replacement, str):
            assert sum(a != b for a, b in zip(line_model.symbol_bits(nibble),
                                               line_model.symbol_bits(replacement))) == 1
        frames.append([*line_model.SSD, *data[:error_at], replacement, *data[error_at + 1:], *line_model.ESD])
        expected.append(model.rx_dibits_100(data, error_at=error_at))
        frames.append(line_model.frame_symbols(data))
        expected.append(model.rx_dibits_100(data))
    await b.far_stream_100(far_levels_100_symbols(frames), 0)
    await b.wait(3_000)
    check_rx(b, expected, "in-frame control or invalid code followed by a clean frame")
    check_no_fault(dut, "a coding error at 100 Mb/s")

    await b.start(watch=("rx",), rx10_select=1)
    bits = model.lsb_bits(frames_of(rng, (64,))[0])
    expected = []
    # Abort before any complete pair, after both di-bit parities, and
    # while carrier persists well past the decoder error.
    for delivered, continued in ((0, 2), (1, 2), (200, 2), (202, 2), (200, 300)):
        start_ns = get_sim_time(unit="ns") + 1_000
        waveform = ten_model.preamble_sfd_bits() + bits[:delivered + 1 + continued]
        violated = manchester_changes(waveform, violate_at=PREAMBLE_SFD_BITS + delivered, start_ns=start_ns)
        await drive_line_10(dut, violated)
        await b.wait(12_000)
        expected.append(model.rx_dibits_10(bits[:delivered], error=True))
    start_ns = get_sim_time(unit="ns") + 1_000
    clean = manchester_changes(ten_model.preamble_sfd_bits() + bits, start_ns=start_ns)
    await drive_line_10(dut, clean)
    await b.wait(12_000)
    expected.append(model.rx_dibits_10(bits))
    check_rx(b, expected, "an abandoned frame at 10 Mb/s", hold=CELL_EDGES)
    check_no_fault(dut, "an abandoned frame at 10 Mb/s")


@cocotb.test()
async def test_reset_clears_the_rmii_outputs(dut):
    """Reset in mid-frame: rxd, crs_dv, rx_er and the fault bits read zero
    while it holds and stay so after release until a new frame arrives."""
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1, loopback_en=1, rx100_select=1)
    await b.wait(2_000)
    frame = frames_of(random.Random(SEED), (64,))[0]
    dibits = model.dibits(model.mac_frame(frame))
    sending = cocotb.start_soon(_send_until_reset(b, dibits))
    await b.wait(3_000)
    assert any(crs for _, crs, _ in b.rx_log), "loopback never started before reset"
    dut.rst_n.value = 0
    await FallingEdge(dut.ref_clk)
    await FallingEdge(dut.ref_clk)
    for _ in range(3):
        await FallingEdge(dut.ref_clk)
        assert (int(dut.rxd.value), int(dut.crs_dv.value), int(dut.rx_er.value), int(dut.fault.value)) == (0, 0, 0, 0), (
            f"reset: rxd, crs_dv, rx_er, fault read "
            f"{(int(dut.rxd.value), int(dut.crs_dv.value), int(dut.rx_er.value), int(dut.fault.value))}"
        )
    await sending
    dut.rst_n.value = 1
    await b.wait(2_000)
    assert (int(dut.rxd.value), int(dut.crs_dv.value), int(dut.rx_er.value), int(dut.fault.value)) == (0, 0, 0, 0), (
        "after reset: the RMII outputs did not stay clear with nothing to receive"
    )
    assert all(cycle == model.IDLE for cycle in b.rx_log[-100:]), "after reset: RMII activity with nothing to receive"


async def _send_until_reset(b, dibits):
    """Offer the frame's di-bits until the reset takes tx_en's place."""
    dut = b.dut
    for dibit in dibits:
        if int(dut.rst_n.value) == 0:
            break
        dut.txd.value = dibit
        dut.tx_en.value = 1
        await FallingEdge(dut.ref_clk)
    dut.tx_en.value = 0
    dut.txd.value = 0
