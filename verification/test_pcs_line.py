"""cocotb testbench for ``rtl/eth_100basetx_line.v``, the 100BASE-TX
line-coding chain: scrambler, NRZI and MLT-3 on the transmit side, their
inverses and the 4B/5B decoder on the receive side.

The claim under test is that the RTL is bit-exact against
``pcs_line_model.py`` -- a model written from the coding rules that shares
no structure with the RTL -- at every stage, not only end to end:

- the three transmit observables (scrambled bit, NRZI level, MLT-3 level)
  equal the model's on every unit interval, over 2^14 symbols of scrambled
  IDLE and over framed pseudorandom, all-zero and alternating payloads with
  the standard's delimiters and legal interpacket gaps;
- the receiver's output registers equal the model's parse of the same
  stream on every unit interval, both through the symbol loopback and from
  an external line the model drives from scrambler phases and line levels
  of its own, which also measures descrambler acquisition against the 88-bit
  window the target spec cites;
- literal wire vectors check both directions, including recovery after a
  false lock during payload;
- a corrupt code group pulses ``rx_error`` where the model says, and the
  receiver recovers on the next frame;
- reset clears every register and the chain restarts from its reset state.

The loopback alone would let a matching mistake in the encoder and the
decoder cancel, so the transmit observables are compared directly and the
receive side is also driven from the model.

Driving and sampling follow ``gf180-usb2-phy``'s testbenches: inputs change
on a ``FallingEdge`` and registered outputs are read on the ``FallingEdge``
after the ``RisingEdge`` that clocked them. One clock is one unit interval.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-pcs-line.json``), not
a pytest module.
"""

import random
from collections import deque
from typing import NamedTuple
from zlib import crc32

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

import pcs_line_model as model

#: 125 MBd: one unit interval per clock.
CLK_PERIOD_NS = 8
#: symbols of scrambled IDLE the first comparison runs over (spec section 6.2 asks 2^14 UI per pattern).
IDLE_SYMBOLS = 1 << 14
SEED = 20261219


def idle(groups):
    """``groups`` idle slots between frames, one /I/ each."""
    return ("idle", groups)


def frame(nibbles):
    """A frame: its nibbles, then the slot that ends it (/T/ /R/)."""
    return ["frame", list(nibbles), False]


def expected_steps(plan):
    """The model's transmit chain over a plan: the /I/ group the reset loads,
    then the plan's idle and frames."""
    transmitter = model.Transmitter()
    transmitter.send_idle(1)
    for item in plan:
        if item[0] == "frame":
            transmitter.send_frame(item[1])
        else:
            transmitter.send_idle(item[1])
    return transmitter.drain()


def traffic():
    """Framed pseudorandom, all-zero and alternating payloads, each followed
    by an interpacket gap of at least the minimum. Returns the plan for the
    DUT and the frames as ``(kind, length in bytes, nibbles)``."""
    rng = random.Random(SEED)
    plan, frames = [idle(model.MIN_IPG_GROUPS)], []
    for kind in ("pseudorandom", "all-zero", "alternating"):
        for length in (64, 1518, 46, 300):
            if kind == "pseudorandom":
                data = [rng.randrange(256) for _ in range(length)]
            elif kind == "all-zero":
                data = [0] * length
            else:
                data = [0x55 if position % 2 == 0 else 0xAA for position in range(length)]
            nibbles = model.byte_nibbles(data)
            plan += [frame(nibbles), idle(model.MIN_IPG_GROUPS + rng.randrange(20))]
            frames.append((kind, length, list(nibbles)))
    return plan, frames


#: line_clk cycles the receive pipeline adds to the fixed-rate line path
#: (issue #166), measured by test_external_rx_decodes_clause_24_wire_order.
RX_LATENCY = 2
RX_FIELDS = ("nibble", "valid", "eop", "error", "locked", "in_frame")


class Sample(NamedTuple):
    scr: int        #: tx_scr_bit
    nrzi: int       #: tx_nrzi_level
    level: int      #: tx_level: 0, 1 (+1) or 3 (-1)
    nibble: int     #: rx_nibble
    valid: int      #: rx_valid
    eop: int        #: rx_eop
    error: int      #: rx_error
    locked: int     #: rx_locked
    in_frame: int   #: rx_in_frame


class Line:
    """Drives the DUT one unit interval at a time and reads it back.

    The plan feeds the nibble interface: a frame offers a nibble at every
    ``tx_ready`` pulse until its nibbles are exhausted, then offers nothing
    once, which ends it with /T/ /R/; an idle entry offers nothing for each
    of its slots, which sends an /I/ each. An optional list of levels drives
    the external line instead of the loopback.
    """

    def __init__(self, dut, plan=(), levels=None, loopback=True):
        self.dut = dut
        self.plan = deque(plan)
        self.levels = iter(levels) if levels is not None else None
        self.loopback = loopback
        self.accepting = False

    def _drive(self, nibble, valid, level):
        self.dut.tx_nibble.value = nibble
        self.dut.tx_valid.value = valid
        self.dut.rx_level_in.value = level

    async def start(self):
        """Clock, two edges in reset, then the first interval."""
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, unit="ns").start())
        self._drive(0, 0, 0)
        self.dut.loopback_en.value = int(self.loopback)
        self.dut.rst_n.value = 0
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        await FallingEdge(self.dut.clk)
        self.accepting = False

    async def ui(self):
        """One unit interval: drive, clock, read."""
        if self.accepting:
            nibble, valid = self._next_drive()
        else:
            nibble, valid = 0, 0
        level = next(self.levels, 0) if self.levels is not None else 0
        self._drive(nibble, valid, level)
        await RisingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)
        self.accepting = int(self.dut.tx_ready.value) == 1
        return self.read()

    def read(self):
        dut = self.dut
        return Sample(
            int(dut.tx_scr_bit.value), int(dut.tx_nrzi_level.value), int(dut.tx_level.value),
            int(dut.rx_nibble.value), int(dut.rx_valid.value), int(dut.rx_eop.value),
            int(dut.rx_error.value), int(dut.rx_locked.value), int(dut.rx_in_frame.value),
        )

    async def hold_reset(self):
        """Reset in mid-traffic and read the registers while it holds."""
        self.plan.clear()
        self._drive(0, 0, 0)
        self.dut.rst_n.value = 0
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)

    def release(self):
        """Release the reset held by :meth:`hold_reset`; the next rising edge
        is the first interval of the restarted chain."""
        self.dut.rst_n.value = 1
        self.accepting = False

    def _next_drive(self):
        """What to offer at a tx_ready pulse: the frame's next nibble; nothing
        at the slot that ends a frame (/T/ /R/); or nothing for one /I/ per
        idle slot left in the plan."""
        while self.plan:
            item = self.plan[0]
            if item[0] == "frame":
                if item[1]:
                    return item[1].pop(0), 1
                if not item[2]:
                    item[2] = True
                    return 0, 0
            elif item[1] > 0:
                self.plan[0] = (item[0], item[1] - 1)
                return 0, 0
            self.plan.popleft()
        return 0, 0


async def aligned(line, count):
    """``count`` intervals, each with its transmit observables and the
    receive outputs that answer it, which leave RX_LATENCY intervals later.
    Before the first of those the receive outputs must be at rest."""
    raw = []
    for index in range(count + RX_LATENCY):
        raw.append(await line.ui())
        if index < RX_LATENCY:
            seen = raw[-1]
            assert (seen.valid, seen.eop, seen.error, seen.in_frame, seen.locked) == (0, 0, 0, 0, 0), (
                f"unit interval {index}: receive outputs before the pipeline filled: {seen}"
            )
    return [
        sent._replace(**{name: getattr(later, name) for name in RX_FIELDS})
        for sent, later in zip(raw, raw[RX_LATENCY:])
    ]


def check_tx(index, seen, step):
    assert (seen.scr, seen.nrzi, seen.level) == (step.scrambled, step.nrzi_level, step.level_code), (
        f"unit interval {index}: RTL (scrambled, NRZI, MLT-3) = "
        f"({seen.scr}, {seen.nrzi}, {seen.level}), model {(step.scrambled, step.nrzi_level, step.level_code)}"
    )


def check_rx(index, seen, event):
    assert (seen.valid, seen.nibble if seen.valid else 0, seen.eop, seen.error, seen.in_frame, seen.locked) == (
        event.valid, event.nibble, event.eop, event.error, event.in_frame, event.locked
    ), (
        f"unit interval {index}: RTL (valid, nibble, eop, error, in_frame, locked) = "
        f"({seen.valid}, {seen.nibble}, {seen.eop}, {seen.error}, {seen.in_frame}, {seen.locked}), model {event}"
    )


def no_direct_step(previous, level):
    assert previous == 0 or level == 0 or level == previous, "MLT-3 stepped straight between +1 and -1"


@cocotb.test()
async def test_scrambled_idle_matches_the_golden_model_bit_for_bit(dut):
    """2^14 symbols of scrambled IDLE: the scrambled bit, the NRZI level and
    the MLT-3 level equal the model's on every unit interval, and the line
    never steps straight between +1 and -1."""
    steps = expected_steps([idle(IDLE_SYMBOLS)])
    assert len(steps) == 5 * (IDLE_SYMBOLS + 1) and all(step.bit == 1 for step in steps)
    line = Line(dut, [idle(IDLE_SYMBOLS)])
    await line.start()
    previous = None
    for index, step in enumerate(steps):
        seen = await line.ui()
        check_tx(index, seen, step)
        if previous is not None:
            no_direct_step(previous, seen.level)
        previous = seen.level


@cocotb.test()
async def test_framed_traffic_matches_the_golden_model_bit_for_bit(dut):
    """Pseudorandom, all-zero and alternating payloads with /J/ /K/, /T/ /R/
    and legal interpacket gaps: the three transmit observables equal the
    model's on every unit interval."""
    plan, _ = traffic()
    steps = expected_steps(plan)
    line = Line(dut, plan)
    await line.start()
    for index, step in enumerate(steps):
        check_tx(index, await line.ui(), step)


@cocotb.test()
async def test_tx_uses_clause_24_wire_order(dut):
    """Remove the scrambler sequence and check the literal /I/J/K/1/2/T/R/."""
    wire_bits = [int(bit) for bit in "11111 11000 10001 01001 10100 01101 00111".replace(" ", "")]
    mask, _ = model.scramble([0] * len(wire_bits))
    line = Line(dut, [frame([1, 2])])
    await line.start()
    for index, (expected, scrambler_bit) in enumerate(zip(wire_bits, mask)):
        seen = await line.ui()
        assert seen.scr ^ scrambler_bit == expected, f"wrong 4B/5B wire bit at interval {index}"


@cocotb.test()
async def test_loopback_recovers_frames_after_descrambler_lock(dut):
    """The same traffic through the symbol loopback: the receiver's output
    registers equal the model's parse on every unit interval, it locks inside
    the 88-bit window, and every frame comes back unchanged with no error."""
    plan, frames = traffic()
    steps = expected_steps(plan)
    # Through the loopback the receiver reads the encoder's level a register
    # later, so its first bit is a zero level before the first transmitted
    # one: the model parses the scrambled bits behind that leading zero.
    parsed = model.parse_stream([0] + [step.scrambled for step in steps])
    assert parsed.lock_index <= model.SYNC_WINDOW_BITS
    line = Line(dut, plan)
    await line.start()
    lock_ui = None
    recovered, current, errors = [], [], []
    for index, (step, seen) in enumerate(zip(steps, await aligned(line, len(steps)))):
        check_tx(index, seen, step)
        check_rx(index, seen, parsed.events[index])
        if seen.locked and lock_ui is None:
            lock_ui = index
        if seen.valid:
            current.append(seen.nibble)
        if seen.eop:
            recovered.append(current)
            current = []
        if seen.error:
            errors.append(index)
            current = []
    assert lock_ui == parsed.lock_index and lock_ui <= model.SYNC_WINDOW_BITS, f"locked on interval {lock_ui}"
    assert not errors, f"rx_error on intervals {errors[:8]}"
    assert recovered == [nibbles for _, _, nibbles in frames], "the loopback did not recover the frames"
    assert not current, "a frame was left open"


@cocotb.test()
async def test_external_rx_acquires_from_independent_scrambler_phases(dut):
    """With the loopback off, the model drives the line from scrambler phases,
    NRZI levels and MLT-3 levels of its own. The receiver starts from its own
    register, locks inside the 88-bit window at the bit the model predicts,
    matches the model's outputs on every unit interval and recovers frames."""
    rng = random.Random(SEED + 1)
    cases = [(1, 0), (model.SCRAMBLER_RESET_STATE, 3)] + [
        (rng.randrange(1, 1 << model.SCRAMBLER_BITS), rng.randrange(4)) for _ in range(4)
    ]
    for scrambler_state, mlt3_state in cases:
        frames = [model.byte_nibbles([rng.randrange(256) for _ in range(length)]) for length in (64, 7, 200, 46)]
        transmitter = model.Transmitter(
            scrambler_state=scrambler_state, nrzi_level=rng.randrange(2), mlt3_state=mlt3_state
        )
        transmitter.send_idle(model.MIN_IPG_GROUPS + rng.randrange(40))
        for nibbles in frames:
            transmitter.send_frame(nibbles)
            transmitter.send_idle(model.MIN_IPG_GROUPS + rng.randrange(20))
        steps = transmitter.drain()
        # The decoder's level before the first bit is its reset level, 0.
        parsed = model.parse_stream(model.line_decode([step.level for step in steps], 0), rng.randrange(1 << 11))
        assert [list(f) for f in parsed.frames] == frames and not parsed.errors
        where = f"scrambler {scrambler_state:#05x}, MLT-3 state {mlt3_state}: "
        line = Line(dut, levels=[step.level_code for step in steps], loopback=False)
        await line.start()
        lock_ui = None
        recovered, current = [], []
        for index, seen in enumerate(await aligned(line, len(steps))):
            check_rx(index, seen, parsed.events[index])
            if seen.locked and lock_ui is None:
                lock_ui = index
            if seen.valid:
                current.append(seen.nibble)
            if seen.eop:
                recovered.append(current)
                current = []
        assert lock_ui == parsed.lock_index and lock_ui <= model.SYNC_WINDOW_BITS, where + f"locked on interval {lock_ui}"
        assert lock_ui is not None and parsed.lock_index is not None, where + "never locked"
        assert recovered == frames, where + "frames not recovered"


@cocotb.test()
async def test_external_rx_decodes_clause_24_wire_order(dut):
    """Use the literal /J/K/1/2/T/R/ wire bits as the receive input."""
    wire_bits = [1] * 120 + [int(bit) for bit in "11000 10001 01001 10100 01101 00111".replace(" ", "")]
    scrambled, _ = model.scramble(wire_bits)
    levels, _ = model.mlt3_encode(scrambled)
    line = Line(dut, levels=[model.level_code(level) for level in levels], loopback=False)
    await line.start()
    # Read raw, without aligned(): the nibbles end on bits 134 and 139 and the
    # delimiter on bit 149, and each leaves RX_LATENCY intervals after that.
    samples = [await line.ui() for _ in range(len(wire_bits) + RX_LATENCY)]
    assert [(index, sample.nibble) for index, sample in enumerate(samples) if sample.valid] == [(136, 1), (141, 2)]
    assert [index for index, sample in enumerate(samples) if sample.eop] == [151]
    assert not any(sample.error for sample in samples)
    assert not samples[-1].in_frame


@cocotb.test()
async def test_external_rx_reacquires_after_locking_on_payload(dut):
    """Reset the receiver in payload that initially looks like scrambled IDLE."""
    # The second payload also produces a candidate /J/ /K/ spanning the
    # false lock boundary. Bits received before lock cannot start a frame.
    payloads = (
        "01010 10111 01111 11010 10111 10111 11010",  # 4 B 7 C B B C
        "01011 10111 11101 01011 11011 11101 10110",  # 5 B F 5 D F A
    )
    frame_bits = [int(bit) for bit in "11000 10001 01001 01101 00111".replace(" ", "")]
    for payload in payloads:
        tail = [int(bit) for bit in (payload + " 01101 00111").replace(" ", "")]
        wire_bits = tail + [1] * 120 + frame_bits
        scrambled, _ = model.scramble(wire_bits)
        levels, _ = model.mlt3_encode(scrambled)
        line = Line(dut, levels=[model.level_code(level) for level in levels], loopback=False)
        await line.start()
        samples = await aligned(line, len(wire_bits))
        for index, (sample, event) in enumerate(zip(samples, model.parse_stream(scrambled).events)):
            check_rx(index, sample, event)
        assert samples[32].locked, "the payload vector did not produce a false lock"
        unlocked = next((index for index, sample in enumerate(samples[33:], 33) if not sample.locked), None)
        assert unlocked is not None, "the receiver kept the false lock throughout IDLE"
        relocked = next((index for index in range(unlocked + 1, len(samples)) if samples[index].locked), None)
        assert relocked is not None and len(tail) <= relocked < len(tail) + model.SYNC_WINDOW_BITS
        start = len(tail) + 120
        assert [(index, sample.nibble) for index, sample in enumerate(samples) if sample.valid] == [(start + 14, 1)]
        assert [index for index, sample in enumerate(samples) if sample.eop] == [start + 24]
        assert not any(sample.error for sample in samples)


@cocotb.test()
async def test_external_rx_recovers_after_a_lost_symbol(dut):
    """A missed MLT-3 level shifts the free-running scrambler by one UI.
    Neither a well-aligned /T/R/ nor a decoded /I/ pair can be assumed."""
    payload = bytes(range(60))
    frame_bytes = b"\x55" * 6 + b"\xd5" + payload + crc32(payload).to_bytes(4, "little")
    nibbles = model.byte_nibbles(frame_bytes)
    steps = expected_steps([idle(23), frame(nibbles), idle(24), frame(nibbles), idle(24)])
    levels = [step.level for step in steps]
    second_start = 120 + (len(nibbles) + 4) * 5 + 120
    for missing in (200, 500, 700):
        damaged = levels[:missing] + levels[missing + 1:]
        line = Line(dut, levels=[model.level_code(level) for level in damaged], loopback=False)
        await line.start()
        samples = await aligned(line, len(damaged))
        decoded = model.parse_stream(model.line_decode(damaged))
        assert decoded.frames == (tuple(nibbles),)
        for index, (sample, event) in enumerate(zip(samples, decoded.events)):
            check_rx(index, sample, event)
        following = samples[second_start - 1:]
        assert [s.nibble for s in following if s.valid] == list(nibbles), f"lost symbol {missing}"
        assert [i for i, s in enumerate(following) if s.eop] == [(len(nibbles) + 4) * 5 - 1]
        assert not any(s.error for s in following)
        assert not samples[second_start - 2].in_frame
        assert samples[second_start - 2].locked


@cocotb.test()
async def test_external_rx_flags_a_corrupt_code_group(dut):
    """A frame with an invalid code group, one with /H/ inside it and one
    whose end delimiter is broken: each pulses rx_error on the interval the
    model says. Coding errors preserve group alignment, the malformed
    delimiter cannot yield EOP, and a later clean frame is accepted."""
    transmitter = model.Transmitter()
    plan = [
        ["J", "K", 0x1, 0x2, model.Group(0b00000), 0x3, "T", "R"],
        ["J", "K", 0x4, 0x5, "H", 0x6, "T", "R"],
        model.frame_symbols([0x9, 0xA]),
        ["J", "K", 0x7, 0x8, "T", 0x2],
        model.frame_symbols([0xB, 0xC]),
    ]
    for symbols in plan:
        transmitter.send_idle(model.MIN_IPG_GROUPS)
        transmitter.send_symbols(symbols)
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    steps = transmitter.drain()
    parsed = model.parse_stream([step.scrambled for step in steps])
    assert parsed.frames == ((0x9, 0xA), (0xB, 0xC))
    assert len(parsed.errors) == 5
    line = Line(dut, levels=[step.level_code for step in steps], loopback=False)
    await line.start()
    recovered, faults = [], []
    for index, seen in enumerate(await aligned(line, len(steps))):
        check_rx(index, seen, parsed.events[index])
        if seen.eop:
            recovered.append(index)
        if seen.error:
            faults.append(index)
    assert faults == [error.index for error in parsed.errors]
    assert len(recovered) == 4  # Every proper /T/ /R/, even after a data error.


@cocotb.test()
async def test_reset_clears_every_register_and_restarts_the_chain(dut):
    """A reset in mid-frame clears every output register, and after release
    the chain runs from its reset state exactly as the model does."""
    plan = [idle(12), frame(model.byte_nibbles(range(40))), idle(model.MIN_IPG_GROUPS)]
    line = Line(dut, plan)
    await line.start()
    for _ in range(150):
        seen = await line.ui()
    assert seen.in_frame == 1, "not inside the frame when the reset came"
    await line.hold_reset()
    seen = line.read()
    assert seen == Sample(0, 0, 0, 0, 0, 0, 0, 0, 0), f"registers after reset: {seen}"
    assert int(dut.tx_ready.value) == 0
    line.release()
    fresh = model.Transmitter()
    fresh.send_idle(25)
    for index, step in enumerate(fresh.drain()[:100]):
        check_tx(index, await line.ui(), step)
