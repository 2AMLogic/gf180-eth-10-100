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
- CRS_DV follows independently observed carrier loss and toggles on any
  data that remains buffered at either speed;
- a full FIFO rejects a write after its pointers wrap, and a dropped
  write is reported even if it never overlaps a REF_CLK edge;
- a frame the line side abandons ends on RMII with the error cycle at
  both speeds, and the frame that follows is received whole;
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

import math
import random
from bisect import bisect_left

import cocotb
import eth_10baset_model as ten_model
import pcs_line_model as line_model
import rmii_model as model
from cocotb.clock import Clock
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, First, RisingEdge, Timer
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
#: idle bit cells between far-end frames on the 10 Mb/s line.
GAP_CELLS = 150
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
        self.carrier_ends = [] # carrier loss times at the physical line receiver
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
                            ("rx10_from_bench", 0)):
            getattr(dut, name).value = value
        dut.rst_n.value = 0
        dut.far_rst_n.value = 0
        for task in self.monitors:
            task.cancel()
        self.monitors = []
        for log in (self.rx_log, self.rx_times, self.carrier_ends, self.tx100_log, self.tx10_log, self.far_log):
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
            self.monitors.append(cocotb.start_soon(self._carrier_end_monitor(speed_100)))
        if "tx100" in watch:
            self.monitors.append(cocotb.start_soon(self._line_tx_monitor()))
        await FallingEdge(dut.ref_clk)

    async def _rx_monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.ref_clk)
            self.rx_log.append((int(dut.rxd.value), int(dut.crs_dv.value), int(dut.rx_er.value)))
            self.rx_times.append(get_sim_time(unit="ns"))

    async def _carrier_end_monitor(self, speed_100):
        dut = self.dut
        while True:
            if speed_100:
                await FallingEdge(dut.rx_in_frame)
            else:
                await First(RisingEdge(dut.bit_eop_from_line), RisingEdge(dut.bit_error_from_line))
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
        period = LINE_NS / (1 + ppm * 1e-6)
        await FallingEdge(dut.line_clk)
        t_start = get_sim_time(unit="ns") + LINE_NS    # unit interval 0 starts at the next local edge
        last = len(levels) - 1
        count_seen, word_seen = -1, -1
        while True:
            now = get_sim_time(unit="ns")              # halfway through clock k
            k = (now - LINE_NS / 2) / LINE_NS
            low = max(math.floor((k * LINE_NS - t_start) / period - 0.5) + 1, 0)
            high = min(math.floor(((k + 1) * LINE_NS - t_start) / period - 0.5), last)
            count = max(high - low + 1, 0)
            word = levels[low] | (levels[high] << 2) if count == 2 else (levels[low] if count == 1 else 0)
            if count != count_seen:
                dut.far_count.value = count
                count_seen = count
            if word != word_seen:
                dut.far_levels.value = word
                word_seen = word
            if low > last:
                return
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
    assert len(bench.carrier_ends) == len(expected_frames), (
        f"{what}: line receiver ended {len(bench.carrier_ends)} frames, expected {len(expected_frames)}")
    position = 0
    for index, (expected, carrier_end) in enumerate(zip(expected_frames, bench.carrier_ends)):
        start = model.frame_start(log, position)
        assert start is not None, f"{what}: frame {index} never appeared on RMII"
        span = len(expected) * hold
        seen = log[start:start + span]
        assert len(seen) == span, (
            f"{what}: frame {index}: {len(seen)} cycles of carrier sense, the model has {span}")
        slots = [seen[slot * hold:(slot + 1) * hold] for slot in range(len(expected))]
        for slot, cycles in enumerate(slots):
            assert all(cycle == cycles[0] for cycle in cycles), (
                f"{what}: frame {index}: RMII cycle {start + slot * hold} to {start + (slot + 1) * hold - 1} "
                f"changed within a di-bit: {cycles}")
        samples = [slot[0] for slot in slots]
        data = [(rxd, rx_er) for rxd, _, rx_er in samples]
        expected_data = [(rxd, rx_er) for rxd, _, rx_er in expected]
        where = first_difference(data, expected_data)
        assert where is None, (
            f"{what}: frame {index}: slot {where} (rxd, rx_er) = {data[where]}, expected {expected_data[where]}")

        # Allow for the phase of the two clocks, the two-stage synchronizer
        # and registered outputs. At 10 Mb/s the source holds carrier until
        # it samples EOP, and CRS_DV can change only at a di-bit boundary.
        times = bench.rx_times[start:start + span:hold]
        earliest = bisect_left(times, carrier_end + 3 * REF_NS)
        latest = bisect_left(times, carrier_end + 5 * REF_NS + (TEN_NS if hold > 1 else 0))
        assert any(samples == model.with_carrier(expected, active) for active in range(earliest, latest + 1)), (
            f"{what}: frame {index}: CRS_DV did not encode carrier loss at {carrier_end:g} ns "
            f"(expected drain starting at slots {earliest}..{latest}); "
            f"first low slot was {next((i for i, (_, crs, _) in enumerate(samples) if not crs), None)}")
        end = start + span
        quiet = log[start - hold:start] + log[end:end + hold]
        assert all(cycle == model.IDLE for cycle in quiet), (
            f"{what}: frame {index}: carrier sense did not stay low for a whole di-bit time "
            f"before and after the frame: {quiet}")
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


def far_levels_100(nibble_lists, tail_groups=200):
    """The model's MLT-3 levels of ``nibble_lists`` sent as frames between
    the minimum gap of idle, after idle for the receiver to lock."""
    transmitter = line_model.Transmitter()
    transmitter.send_idle(IDLE_GROUPS)
    for nibbles in nibble_lists:
        transmitter.send_frame(nibbles)
        transmitter.send_idle(IDLE_GROUPS)
    transmitter.send_idle(tail_groups)
    return [step.level_code for step in transmitter.drain()]


def far_levels_100_symbols(symbols_lists, tail_groups=200):
    transmitter = line_model.Transmitter()
    transmitter.send_idle(IDLE_GROUPS)
    for symbols in symbols_lists:
        transmitter.send_symbols(symbols)
        transmitter.send_idle(IDLE_GROUPS)
    transmitter.send_idle(tail_groups)
    return [step.level_code for step in transmitter.drain()]


async def wait_us(ns):
    await Timer(ns, unit="ns")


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
async def test_crs_dv_toggles_after_carrier_loss_at_both_speeds(dut):
    """Ordinary 64-byte frames have data left to drain after carrier loss."""
    b = Rmii(dut)
    frame = [0xFF] * 64
    await b.start(watch=("rx",), speed_100=1)
    nibbles = model.tx_nibbles_100(frame)
    await b.far_stream_100(far_levels_100([nibbles]), 0)
    await b.wait(3_000)
    check_rx(b, [model.rx_dibits_100(nibbles)], "carrier loss at 100 Mb/s")
    assert (3, 0, 0) in b.rx_log, "100 Mb/s payload never drained with carrier low"
    check_no_fault(dut, "carrier loss at 100 Mb/s")

    await b.start(watch=("rx",))
    bits = model.tx_bits_10(frame)
    partial = [0, 0, 0, 0, 1, 1]
    await b.far_send_10(bits)
    await b.far_send_10(partial)
    await b.wait(50_000)
    assert (3, 0, 0) in b.rx_log, "10 Mb/s payload never drained with carrier low"
    check_rx(b, [model.rx_dibits_10(bits), model.rx_dibits_10(partial)], "carrier loss at 10 Mb/s", hold=CELL_EDGES)
    check_no_fault(dut, "carrier loss at 10 Mb/s")


class FifoDriver:
    """Drive one receive FIFO directly for directed CDC boundary conditions."""

    def __init__(self, dut, speed):
        adapter = dut.u_dut
        self.fifo = getattr(adapter, f"u_rx{speed}")
        self.push = getattr(adapter, f"rx{speed}_push")
        self.din = getattr(adapter, f"rx{speed}_din")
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


def manchester_changes(bits, violate_at=None, start_ns=0.0):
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
    # The start-of-idle: five half bits high, as the 10BASE-T block sends them.
    half_bits += [1] * (ten_model.eop_high_half_bits())
    changes = []
    previous = 0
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
        dut.rx10_from_bench.value = level


@cocotb.test()
async def test_rx_er_ends_a_frame_the_line_side_abandons_at_both_speeds(dut):
    """A code violation inside a frame ends it on RMII with one cycle of
    rxd 00, CRS_DV high and RX_ER high, after the data the line side did
    deliver, at both speeds; the frame that follows is received whole."""
    # 100 Mb/s: an invalid code group after 100 nibbles of a frame.
    b = Rmii(dut)
    await b.start(watch=("rx",), speed_100=1)
    rng = random.Random(SEED)
    cut = model.tx_nibbles_100(frames_of(rng, (64,))[0])[:100]
    whole = model.tx_nibbles_100(frames_of(rng, (64,))[0])
    broken = [*line_model.SSD, *cut, line_model.Group(0), *line_model.ESD]
    sound = [*line_model.SSD, *whole, *line_model.ESD]
    await b.far_stream_100(far_levels_100_symbols([broken, sound]), 0)
    await b.wait(3_000)
    expected = [model.rx_dibits_100(cut, error=True), model.rx_dibits_100(whole)]
    assert model.ERROR in expected[0] and model.ERROR not in expected[1]
    check_rx(b, expected, "an abandoned frame at 100 Mb/s")
    check_no_fault(dut, "an abandoned frame at 100 Mb/s")

    # 10 Mb/s: a cell without its mid-bit transition 200 bits into a frame.
    await b.start(watch=("rx",), rx10_select=1)
    payload = frames_of(rng, (64,))[0]
    bits = model.lsb_bits(payload)
    delivered = bits[:200]
    start_ns = get_sim_time(unit="ns") + 1_000
    violated = manchester_changes(ten_model.preamble_sfd_bits() + bits, violate_at=PREAMBLE_SFD_BITS + 200, start_ns=start_ns)
    await drive_line_10(dut, violated)
    await b.wait(10_000)
    # A whole frame after it, at a 10BASE-T block's start-of-idle spacing.
    start_ns = get_sim_time(unit="ns") + 1_000
    clean = manchester_changes(ten_model.preamble_sfd_bits() + bits, start_ns=start_ns)
    await drive_line_10(dut, clean)
    await b.wait(10_000)
    expected = [model.rx_dibits_10(delivered, error=True), model.rx_dibits_10(bits)]
    assert model.ERROR in expected[0] and model.ERROR not in expected[1]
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
