"""cocotb testbench for ``rtl/eth_10baset.v``, the 10BASE-T digital line
side (Manchester coding, link integrity and jabber), through its test-only
top ``verification/eth_10baset_tb.v``, which shortens the timers.

The claims under test, each against ``eth_10baset_model.py`` -- a model
written from the coding and timing rules that shares no structure with the
RTL -- except the first, which shares nothing with the model:

- the line uses the IEEE 802.3 Manchester order, a 1 low then high and a 0
  high then low, on transmit (every cell of the preamble, the SFD and the
  payload, of a frame started from idle and of one started at the end of
  the start-of-idle) and on receive (a 64-octet frame ending in a 0 and a
  shorter one ending in a 1, as a conforming partner sends them, recovered
  whole with an eop each, no error and the link up): against a line and
  expectations written here from the order alone. The model had the order
  reversed with the RTL (issue #45), so it cannot witness this one;
- the transmitter's level, enable and jabber flag equal the model's
  schedule on every cycle, for all-zero, all-one, alternating and seeded
  pseudorandom frames with the preamble, the SFD and the start-of-idle,
  offered at cycles that are not cell boundaries;
- idle carries a 100 ns link pulse every period of the schedule, none
  during a frame, and the schedule restarts a period after a frame;
- a transmission longer than the cut-off is cut off, flagged as a level,
  not sent, and released only after the release time, which a request
  during the release restarts;
- the decoder recovers model-encoded frames unchanged, bit for bit and
  flag for flag, at every sampling phase (the line shifted 0 to 9 ns
  against the clock), at 0 and at +-100 ppm rate offset, with every line
  transition placed with a seeded uniform jitter of +-2 ns;
- a code violation mid-frame flags an error, an inverted frame, a 50-bit
  preamble and a noise pulse decode to nothing, a 55-bit preamble is
  refused and a 56-bit one accepted, and the decoder recovers on the frame
  that follows;
- link_up follows seven link pulses or a frame and drops after the link
  failure time, within four cycles of the model's rule; pulses that are
  too short or too long do not count and one missing pulse does not drop
  the link;
- reset clears every output.

Driving and sampling follow ``gf180-usb2-phy``'s testbenches: inputs
change on a ``FallingEdge`` and registered outputs are read on the
``FallingEdge`` after the ``RisingEdge`` that clocked them. The receive
line is asynchronous to the clock and is driven at its own times. Nothing
here claims a spec row as met.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-10baset.json``), not
a pytest module.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

import eth_10baset_model as model

#: the block's clock: 100 MHz, five cycles per half bit.
CLK_PERIOD_NS = 10
#: a 10 Mb/s half bit, the unit of the line's levels.
HALF_BIT_NS = 50
#: the test-only top's timers (verification/eth_10baset_tb.v).
PARAMS = model.Params(
    nlp_period_ns=2_000, link_fail_ns=10_000, jabber_cutoff_ns=20_000,
    jabber_release_ns=10_000, nlp_quiet_ns=500,
)
BIT_CYCLES = PARAMS.bit_cycles
HALF_CYCLES = PARAMS.half_bit_cycles
SEED = 20261222
#: the edge jitter the receive stimulus applies: uniform on +-2 ns.
JITTER_NS = 2
RATE_OFFSETS_PPM = (0, 100, -100)
#: cycles of tolerance between the RTL's link_up changes and the model's rule.
LINK_TOLERANCE = 4
NLP_WIDTH_NS = model.DEFAULTS["nlp_width_ns"]


class Sample:
    """The DUT's outputs in one clock cycle."""

    def __init__(self, dut):
        self.level = int(dut.tx_level.value)
        self.en = int(dut.tx_en.value)
        self.jabber = int(dut.jabber.value)
        self.bit = int(dut.rx_bit.value)
        self.valid = int(dut.rx_valid.value)
        self.eop = int(dut.rx_eop.value)
        self.error = int(dut.rx_error.value)
        self.carrier = int(dut.rx_carrier.value)
        self.link = int(dut.link_up.value)

    def tx(self):
        """The transmitter's outputs as a plain tuple, in the order the
        model's steps keep theirs (they compare equal to it)."""
        return (self.level, self.en, self.jabber)


def idle_drive(cycles):
    return [(0, 0)] * cycles


def frame_at(drive, arm_cycle, bits, tail=0):
    """Offer a frame to the MAC interface of ``drive``, in place: tx_valid
    rises at ``arm_cycle`` (which need not be a cell boundary), the frame
    starts at the first boundary at or after it, and ``bits`` is presented
    one per cell at the edges that start the cells after the preamble and
    SFD; tx_valid stays high to the end of the last bit's cell plus
    ``tail`` cycles (a jabbering MAC). Returns the cycle after the request."""
    first_cell = -(-arm_cycle // BIT_CYCLES) + model.PREAMBLE_SFD_BITS
    total = (first_cell + len(bits)) * BIT_CYCLES + tail
    drive += [(0, 0)] * (total - len(drive))
    for cycle in range(arm_cycle, total):
        drive[cycle] = (1, 0)
    for index, bit in enumerate(bits):
        drive[(first_cell + index) * BIT_CYCLES] = (1, bit)
    return total


def payloads(rng, lengths):
    """All-zero, all-one, alternating and pseudorandom payloads."""
    return [
        [0] * lengths[0],
        [1] * lengths[1],
        [index % 2 for index in range(lengths[2])],
        [rng.randrange(2) for _ in range(lengths[3])],
    ]


# The IEEE 802.3 Manchester order written from the rule alone, for the test
# that must not lean on the model (which had the order reversed with the
# RTL): a 1 is low then high, a 0 high then low. verification/tests/
# test_run_cocotb.py checks that that test reaches nothing named model.
PREAMBLE_SFD_WIRE = [1, 0] * 31 + [1, 1]   # 7 x 0x55 then 0xD5, least significant bit first
START_OF_IDLE_HIGH = [1] * 5               # 250 ns: the end-of-packet high time the block sends


def ieee_cells(bits):
    """Half-bit levels of ``bits`` in IEEE 802.3 order: the complement of the bit, then the bit."""
    levels = []
    for bit in bits:
        levels += [0, 1] if bit else [1, 0]
    return levels


def wire_bits(octets):
    """The bits of ``octets`` as Ethernet sends them, least significant bit first."""
    return [(byte >> shift) & 1 for byte in octets for shift in range(8)]


def octets_of(bits):
    """The octets of a frame's bits on the wire."""
    return [sum(bit << shift for shift, bit in enumerate(bits[index:index + 8])) for index in range(0, len(bits), 8)]


class Bench:
    """Clock, reset and one cycle at a time, counting cycles from the first
    edge after the reset."""

    def __init__(self, dut):
        self.dut = dut
        self.cycle = 0
        self.edge0 = 0.0     #: the simulation time of the first edge after the reset, ns

    async def start(self):
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, unit="ns").start())
        self.dut.tx_valid.value = 0
        self.dut.tx_bit.value = 0
        self.dut.rx_in.value = 0
        self.dut.rst_n.value = 0
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        self.edge0 = get_sim_time(unit="ns") + CLK_PERIOD_NS
        await FallingEdge(self.dut.clk)

    async def reset(self):
        """Reset in mid-traffic; the outputs are read while it holds, then
        the cycle count restarts."""
        self.dut.rst_n.value = 0
        self.dut.tx_valid.value = 0
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        self.edge0 = get_sim_time(unit="ns") + CLK_PERIOD_NS
        self.cycle = 0
        return Sample(self.dut)

    async def step(self, valid=0, bit=0):
        """One cycle: offer ``tx_valid`` and ``tx_bit`` at its starting edge,
        clock, read."""
        self.dut.tx_valid.value = valid
        self.dut.tx_bit.value = bit
        await RisingEdge(self.dut.clk)
        await FallingEdge(self.dut.clk)
        sample = Sample(self.dut)
        self.cycle += 1
        return sample

    def cycle_of(self, time_ns):
        """The first cycle whose starting edge is at or after ``time_ns``."""
        return max(0, -(-(int(round(time_ns - self.edge0)) // CLK_PERIOD_NS)))

    def time_of(self, cycle):
        """The starting time of ``cycle`` plus half a period, in ns: inside the cycle."""
        return self.edge0 + cycle * CLK_PERIOD_NS + CLK_PERIOD_NS / 2


async def run(bench, drive):
    samples = []
    for valid, bit in drive:
        samples.append(await bench.step(valid, bit))
    return samples


async def idle(bench, cycles):
    return await run(bench, idle_drive(cycles))


def check_tx(samples, expected, what):
    assert len(samples) == len(expected), f"{what}: {len(samples)} cycles run, the model has {len(expected)}"
    for index, (seen, step) in enumerate(zip(samples, expected)):
        assert seen.tx() == step, (
            f"{what}: cycle {index}: RTL (level, en, jabber) = {seen.tx()}, the model's schedule {step}"
        )


def frames_of(samples):
    """What the receiver made of the line: a list of ``(bits, end)``, and
    the bits of a frame left open."""
    frames, current = [], []
    for sample in samples:
        if sample.valid:
            current.append(sample.bit)
        if sample.eop or sample.error:
            frames.append((current, "eop" if sample.eop else "error"))
            current = []
    return frames, current


def line_changes(half_bits, start_ns, rate_ppm=0, jitter_ns=0, rng=None):
    """``(time in ns, level)`` changes for a stream of half bits that
    starts at ``start_ns``, every half bit 50 ns at the rate offset and
    every transition placed with up to ``jitter_ns`` of jitter, sorted by
    time and on a 1 ps grid."""
    half_ns = HALF_BIT_NS * (1 + rate_ppm * 1e-6)
    changes = []
    previous = 0
    for index, level in enumerate(half_bits):
        if level != previous:
            time = start_ns + index * half_ns
            if rng is not None and jitter_ns:
                time += rng.uniform(-jitter_ns, jitter_ns)
            changes.append((round(time, 3), level))
            previous = level
    if previous:
        changes.append((round(start_ns + len(half_bits) * half_ns, 3), 0))
    return sorted(changes)


async def drive_line(dut, changes):
    for time, level in changes:
        now = get_sim_time(unit="ns")
        if time > now:
            await Timer(round(time - now, 3), "ns")
        dut.rx_in.value = level


def nlp_changes(pulse_times, width_ns=NLP_WIDTH_NS):
    changes = [(time, 1) for time in pulse_times] + [(time + width_ns, 0) for time in pulse_times]
    return sorted(changes)


def stream_of(frames, gap_bits):
    """Half bits for frames back to back, each followed by ``gap_bits`` idle
    bit times; the stream starts with four idle bit times."""
    half_bits = [0] * 8
    for frame in frames:
        half_bits += frame + [0] * (2 * gap_bits)
    return half_bits


async def run_line(bench, changes, cycles):
    """Drive the line from ``changes`` while stepping ``cycles`` cycles with
    nothing to transmit."""
    cocotb.start_soon(drive_line(bench.dut, changes))
    return await idle(bench, cycles)


def runs_of(samples, pick):
    """The inclusive cycle ranges over which ``pick(sample)`` holds."""
    runs = []
    for index, sample in enumerate(samples):
        if pick(sample):
            if runs and index == runs[-1][1] + 1:
                runs[-1][1] = index
            else:
                runs.append([index, index])
    return runs


def transitions(samples, pick):
    """The ``(cycle, value)`` changes of ``pick(sample)``."""
    found, previous = [], None
    for index, sample in enumerate(samples):
        value = pick(sample)
        if previous is not None and value != previous:
            found.append((index, value))
        previous = value
    return found


def near(samples, expected, what):
    seen = transitions(samples, lambda sample: sample.link)
    assert [value for _, value in seen] == [value for _, value in expected], (
        f"{what}: link_up changes {seen}, the model's rule {expected}"
    )
    for (cycle, _), (rule, _) in zip(seen, expected):
        assert abs(cycle - rule) <= LINK_TOLERANCE, f"{what}: link_up changed at cycle {cycle}, the model's rule says {rule}"


@cocotb.test()
async def test_the_line_uses_the_ieee_802_3_manchester_order(dut):
    """From the IEEE 802.3 order alone, with nothing of the model's coding
    (the model had the order reversed with the RTL, issue #45). Transmit: a
    16-octet frame (the bench's shortened jabber timer cuts longer ones)
    sends the complement of every bit and then the bit -- the preamble's
    first 1 is low then high, so the line first moves 50 ns in; the SFD's
    1, 1 included -- and so does a short frame waiting at the end of the
    start-of-idle. Receive: a 64-octet frame and a shorter one ending in a
    1, as a conforming partner sends them, come back with every octet
    correct, one rx_eop each, no rx_error and link_up high, at three
    sampling phases with jitter and at 0 and at +-100 ppm."""
    rng = random.Random(SEED + 9)
    # Transmit. The frame is offered at a cell boundary and tx_valid drops
    # for the first cell of its start-of-idle; a second, short frame is
    # waiting from the next cell on, so it starts where the high ends.
    tx_octets = [rng.randrange(256) for _ in range(16)]
    cells = PREAMBLE_SFD_WIRE + wire_bits(tx_octets)
    start = 2 * BIT_CYCLES
    eol = start + len(cells) * BIT_CYCLES
    again = eol + 3 * BIT_CYCLES               # the start-of-idle is five half bits: three cells
    short_cells = PREAMBLE_SFD_WIRE + wire_bits([rng.randrange(256) for _ in range(2)])
    drive = idle_drive(again + (len(short_cells) + 1) * BIT_CYCLES)
    for cycle in range(start, eol):
        drive[cycle] = (1, 0)
    for index, bit in enumerate(cells[len(PREAMBLE_SFD_WIRE):]):
        drive[start + (len(PREAMBLE_SFD_WIRE) + index) * BIT_CYCLES] = (1, bit)
    for cycle in range(eol + BIT_CYCLES, len(drive) - BIT_CYCLES):
        drive[cycle] = (1, 0)
    for index, bit in enumerate(short_cells[len(PREAMBLE_SFD_WIRE):]):
        drive[again + (len(PREAMBLE_SFD_WIRE) + index) * BIT_CYCLES] = (1, bit)
    bench = Bench(dut)
    await bench.start()
    samples = await run(bench, drive)
    for frame_start, frame_cells in ((start, cells), (again, short_cells)):
        for index, bit in enumerate(frame_cells):
            cell = frame_start + index * BIT_CYCLES
            halves = (samples[cell].level, samples[cell + HALF_CYCLES].level)
            assert halves == (1 - bit, bit), (
                f"IEEE 802.3 order: transmit cell {index} of the frame at cycle {frame_start} is {halves[0]} then {halves[1]}"
                f"; the bit {bit} goes {1 - bit} then {bit}"
            )
            assert samples[cell].en == 1 and samples[cell + HALF_CYCLES].en == 1, f"IEEE 802.3 order: driver off in transmit cell {index}"
    assert not any(sample.jabber for sample in samples), "IEEE 802.3 order: jabber flagged on legal frames"
    # The first preamble bit is a 1: the line is still at the idle level when the frame starts.
    assert samples[start].level == 0 and samples[start].en == 1, "IEEE 802.3 order: the line moved at the start of the frame"
    # Each frame ends with 250 ns of high, then the idle level.
    high = len(START_OF_IDLE_HIGH) * HALF_CYCLES
    for frame_end in (eol, again + len(short_cells) * BIT_CYCLES):
        assert all((s.level, s.en, s.jabber) == (1, 1, 0) for s in samples[frame_end:frame_end + high]), (
            f"IEEE 802.3 order: the start-of-idle at cycle {frame_end} is not 250 ns of high"
        )
    assert all((s.level, s.en, s.jabber) == (0, 0, 0) for s in samples[eol + high:again]), (
        "IEEE 802.3 order: the line was driven between the start-of-idle and the next frame"
    )
    # Receive. A 64-octet frame ending in a 0, then a shorter one ending in a 1.
    octets = [rng.randrange(256) for _ in range(64)]
    octets[-1] &= 0xFE
    last_one = [rng.randrange(256) for _ in range(4)]
    last_one[-1] |= 1
    frames = (wire_bits(octets), wire_bits(last_one))
    line = [0] * 8
    for frame_bits in frames:
        line += ieee_cells(PREAMBLE_SFD_WIRE + frame_bits) + START_OF_IDLE_HIGH + [0] * 24
    cycles = len(line) * HALF_CYCLES + 2 * BIT_CYCLES
    for phase, rate in ((3, 0), (8, 100), (0, -100)):
        bench = Bench(dut)
        await bench.start()
        changes = line_changes(line, bench.time_of(3 * BIT_CYCLES) + phase, rate, JITTER_NS, random.Random(SEED + phase))
        samples = await run_line(bench, changes, cycles)
        where = f"phase {phase} ns, rate {rate:+d} ppm"
        recovered, current = [], []
        for sample in samples:
            if sample.valid:
                current.append(sample.bit)
            if sample.eop:
                recovered.append(current)
                current = []
        assert len(recovered) == 2 and not current, f"IEEE 802.3 order: {where}: {len(recovered)} rx_eop pulses for two frames"
        assert recovered == [list(frame_bits) for frame_bits in frames], (
            f"IEEE 802.3 order: {where}: recovered {[octets_of(frame_bits) for frame_bits in recovered]},"
            f" expected {octets} then {last_one}"
        )
        assert not any(sample.error for sample in samples), f"IEEE 802.3 order: {where}: rx_error"
        assert all(sample.carrier for sample in samples if sample.valid), f"{where}: carrier low while bits came out"
        assert not any(sample.carrier for sample in samples[-BIT_CYCLES:]), f"{where}: carrier stayed up after the last frame"
        first_cycle = bench.cycle_of(bench.time_of(3 * BIT_CYCLES) + phase) + 8 * HALF_CYCLES   # the line opens with four idle bit times
        up = next(index for index, sample in enumerate(samples) if sample.link)
        assert abs(up - (first_cycle + len(PREAMBLE_SFD_WIRE) * BIT_CYCLES)) <= LINK_TOLERANCE, (
            f"{where}: link_up first high at cycle {up}, not at the first frame's SFD"
        )
        assert samples[-1].link, f"{where}: link_up low after the frames"


@cocotb.test()
async def test_frames_match_the_golden_model_on_every_cycle(dut):
    """All-zero, all-one, alternating and pseudorandom frames, offered at
    cycles that are not cell boundaries and separated by idle gaps (the
    last frame carries two kinds of payload): level, enable and jabber flag equal the
    model's schedule on every cycle, and the literal preamble, SFD, first
    payload bits and start-of-idle are on the line."""
    rng = random.Random(SEED)
    bits = payloads(rng, (40, 40, 40, 80))
    drive = idle_drive(BIT_CYCLES * 2)
    arm = len(drive) + 3
    drive += idle_drive(3)
    end = frame_at(drive, arm, bits[0])
    start = -(-arm // BIT_CYCLES) * BIT_CYCLES
    drive += idle_drive(3 * BIT_CYCLES + 7)
    end = frame_at(drive, end + 3 * BIT_CYCLES + 7, bits[1])
    drive += idle_drive(5)
    frame_at(drive, end + 5, bits[2] + bits[3])
    drive += idle_drive(BIT_CYCLES)
    expected = model.transmit(drive, PARAMS)
    bench = Bench(dut)
    await bench.start()
    samples = await run(bench, drive)
    check_tx(samples, expected, "frames")
    # Literal: the frame begins at the first cell boundary after the offer, and each cell carries its bit in its second half.
    assert all(sample.tx() == model.IDLE for sample in samples[:start]), "not idle before the frame"
    wire = []
    for index in range(model.PREAMBLE_SFD_BITS + 4):
        cell = start + index * BIT_CYCLES
        first, second = samples[cell].level, samples[cell + HALF_CYCLES].level
        assert samples[cell].en == 1 and samples[cell + HALF_CYCLES].en == 1, f"driver disabled in cell {index}"
        assert second == 1 - first, f"cell {index}: halves {first}{second} are not Manchester"
        wire.append(second)
    assert wire[:62] == [1, 0] * 31 and wire[62:] == [1, 1] + bits[0][:4], "not 62 alternating bits, then the SFD's 1, 1, then the payload"
    # The start-of-idle: five half bits of high, then the idle level for the rest of that cell.
    eol = start + (model.PREAMBLE_SFD_BITS + len(bits[0])) * BIT_CYCLES
    high = model.eop_high_half_bits(PARAMS) * HALF_CYCLES
    assert all(sample.tx() == model.TxStep(1, 1, 0) for sample in samples[eol:eol + high]), "the start-of-idle is not 250 ns of high"
    assert all(sample.tx() == model.IDLE for sample in samples[eol + high:eol + BIT_CYCLES]), "the line did not go idle after the start-of-idle"
    assert not any(sample.jabber for sample in samples), "jabber flagged on legal frames"


@cocotb.test()
async def test_idle_sends_link_pulses_on_schedule_and_none_in_a_frame(dut):
    """Idle carries a link pulse of exactly 100 ns every period, the first
    one period after the reset; a frame longer than a period sends none,
    and the schedule restarts one period after the frame's last cell."""
    period = PARAMS.nlp_period_cells * BIT_CYCLES
    width = PARAMS.cycles(PARAMS.nlp_width_ns)
    bits = payloads(random.Random(SEED), (0, 0, 0, 120))[3]
    arm = 3 * period + 5 * BIT_CYCLES
    drive = idle_drive(arm)
    frame_at(drive, arm, bits)
    drive += idle_drive(4 * period)
    expected = model.transmit(drive, PARAMS)
    bench = Bench(dut)
    await bench.start()
    samples = await run(bench, drive)
    check_tx(samples, expected, "link pulses")
    pulses = runs_of(samples, lambda sample: sample.en)
    frame_end = arm + (model.PREAMBLE_SFD_BITS + len(bits)) * BIT_CYCLES
    high = model.eop_high_half_bits(PARAMS) * HALF_CYCLES
    eol_last_cell = (frame_end + high - 1) // BIT_CYCLES
    assert pulses[:3] == [[period, period + width - 1], [2 * period, 2 * period + width - 1], [3 * period, 3 * period + width - 1]], (
        f"the pulses before the frame are {pulses[:3]}"
    )
    assert pulses[3] == [arm, frame_end + high - 1], "the frame is not one enable from its first half bit to its start-of-idle"
    assert pulses[4:] == [[(eol_last_cell + k) * BIT_CYCLES, (eol_last_cell + k) * BIT_CYCLES + width - 1] for k in (20, 40, 60)], (
        f"the pulses after the frame are {pulses[4:]}"
    )
    assert all(sample.level == 1 for pulse in pulses[:3] + pulses[4:] for sample in samples[pulse[0]:pulse[1] + 1]), "a pulse is not high"
    assert not any(sample.jabber for sample in samples), "jabber flagged on a legal frame"


@cocotb.test()
async def test_a_long_transmission_is_cut_off_and_released_by_the_jabber_timers(dut):
    """A frame held past the cut-off is cut off at the cut-off cycle, the
    line idles and the jabber flag stays up while tx_valid is held and for
    the release time after it drops; a request during the release restarts
    that time and is not sent; after the release a frame goes out whole
    and the link pulses resume one period after the release."""
    cutoff = PARAMS.cycles(PARAMS.jabber_cutoff_ns)
    release = PARAMS.cycles(PARAMS.jabber_release_ns)
    period = PARAMS.nlp_period_cells * BIT_CYCLES
    rng = random.Random(SEED + 1)
    short, long = payloads(rng, (64, 400, 0, 0))[:2]
    long = payloads(rng, (0, 0, 0, 400))[3]
    short = payloads(rng, (0, 0, 0, 64))[3]
    gap = release // 2
    drive = idle_drive(BIT_CYCLES)
    end = frame_at(drive, BIT_CYCLES, long, tail=cutoff)
    start1, held_until = BIT_CYCLES, end - 1
    drive += idle_drive(release + gap)
    start2 = len(drive)
    end = frame_at(drive, start2, long, tail=cutoff // 4 + BIT_CYCLES)
    drive += idle_drive(gap)
    again_until = frame_at(drive, len(drive), long, tail=cutoff // 4 + BIT_CYCLES) - 1
    drive += idle_drive(release + BIT_CYCLES)
    whole_at = len(drive)
    frame_at(drive, whole_at, short)
    drive += idle_drive(release + 2 * period)
    expected = model.transmit(drive, PARAMS)
    bench = Bench(dut)
    await bench.start()
    samples = await run(bench, drive)
    check_tx(samples, expected, "jabber")
    flagged = runs_of(samples, lambda sample: sample.jabber)
    # Cut off at the cut-off cycle of each frame; the flag holds to the end
    # of the release time, counted from the last cycle that asserted tx_valid
    # (the second request during the release moved that cycle).
    assert flagged == [[start1 + cutoff, held_until + release - 1], [start2 + cutoff, again_until + release - 1]], f"jabber intervals {flagged}"
    assert all(sample.en == 0 and sample.level == 0 for interval in flagged for sample in samples[interval[0]:interval[1] + 1]), "the line was driven while jabbered"
    # A whole frame goes out after the release, and the pulses resume one
    # period after the frame, as after any frame.
    enabled = runs_of(samples[whole_at:], lambda sample: sample.en)
    frame_cycles = (model.PREAMBLE_SFD_BITS + len(short)) * BIT_CYCLES
    eol_last_cell = (whole_at + frame_cycles + model.eop_high_half_bits(PARAMS) * HALF_CYCLES - 1) // BIT_CYCLES
    assert enabled[0] == [0, frame_cycles + model.eop_high_half_bits(PARAMS) * HALF_CYCLES - 1], f"the frame after the release is {enabled[0]}"
    assert enabled[1][0] == (eol_last_cell + PARAMS.nlp_period_cells) * BIT_CYCLES - whole_at, f"the first pulse after the frame is at {enabled[1][0]}"
    assert not any(sample.jabber for sample in samples[flagged[1][1] + 1:])


@cocotb.test()
async def test_the_decoder_recovers_frames_at_every_phase_and_rate_offset(dut):
    """Model-encoded frames -- pseudorandom, all-zero, all-one and
    alternating -- reach the receiver through the line shifted by every
    sampling phase from 0 to 9 ns, at 0 and at +-100 ppm, every transition
    jittered by +-2 ns: the bits after the SFD come back unchanged with an
    eop each, no error, carrier over every bit, and the frame brings the
    link up."""
    rng = random.Random(SEED + 2)
    bits = payloads(rng, (64, 48, 48, 48))
    half_bits = stream_of([model.encode_frame(frame, PARAMS) for frame in bits], 12)
    expected = [(frame, "eop") for frame in bits]
    assert [(list(frame.bits), frame.end) for frame in model.decode_stream(half_bits)] == expected
    cycles = len(half_bits) * HALF_CYCLES + 2 * BIT_CYCLES
    for phase in range(CLK_PERIOD_NS):
        for rate in RATE_OFFSETS_PPM:
            bench = Bench(dut)
            await bench.start()
            changes = line_changes(half_bits, bench.time_of(3 * BIT_CYCLES) + phase, rate, JITTER_NS, random.Random(SEED + phase))
            samples = await run_line(bench, changes, cycles)
            where = f"phase {phase} ns, rate {rate:+d} ppm"
            got, open_frame = frames_of(samples)
            assert got == expected, f"{where}: recovered {[(len(b), e) for b, e in got]}, the model decodes {[(len(b), e) for b, e in expected]}"
            assert not open_frame, f"{where}: a frame left open"
            assert not any(sample.error for sample in samples), f"{where}: rx_error"
            assert all(sample.carrier for sample in samples if sample.valid), f"{where}: carrier low while bits came out"
            assert not any(sample.carrier for sample in samples[-BIT_CYCLES:]), f"{where}: carrier stayed up after the last frame"
            assert not any(sample.link for sample in samples[:3 * BIT_CYCLES]), f"{where}: link up before any frame"
            assert samples[-1].link, f"{where}: a frame did not bring the link up"


@cocotb.test()
async def test_the_decoder_flags_code_violations_and_recovers(dut):
    """A (0,0) cell and a (1,1) cell put in place of a payload bit: the
    frame ends there, the first with an error and the second as if the
    frame ended, the bits before it are kept, and the frame after it
    decodes. An inverted frame, a 50-bit preamble and a 20 ns pulse decode
    to nothing and raise no error; a 55-bit preamble is refused and a
    56-bit one accepted. Everything is as the model says."""
    rng = random.Random(SEED + 3)
    good = [rng.randrange(2) for _ in range(40)]
    zero_cell = model.encode_frame(good, PARAMS)
    zero_cell[model.PREAMBLE_SFD_BITS * 2 + 20:model.PREAMBLE_SFD_BITS * 2 + 22] = [0, 0]
    one_cell = model.encode_frame(good, PARAMS)
    one_cell[model.PREAMBLE_SFD_BITS * 2 + 40:model.PREAMBLE_SFD_BITS * 2 + 42] = [1, 1]
    inverted = [1 - level for level in model.encode_frame(good, PARAMS)]
    fifty = model.manchester([1, 0] * 25) + model.manchester([1, 1] + good) + [1] * model.eop_high_half_bits(PARAMS)
    fifty_five = model.manchester([1, 0] * 27 + [1]) + model.manchester([1, 1] + good) + [1] * model.eop_high_half_bits(PARAMS)
    fifty_six = model.manchester([1, 0] * 28) + model.manchester([1, 1] + good) + [1] * model.eop_high_half_bits(PARAMS)
    noise = [0] * 8 + [1] * 2 + [0] * 8
    half_bits = stream_of([zero_cell, one_cell, model.encode_frame(good, PARAMS), inverted, fifty, noise, fifty_five, fifty_six, model.encode_frame(good, PARAMS)], 12)
    decoded = model.decode_stream(half_bits)
    expected = [(list(frame.bits), frame.end) for frame in decoded]
    assert [end for _, end in expected] == ["error", "eop", "eop", "eop", "eop"], expected
    assert [bits for bits, _ in expected] == [good[:10], good[:20], good, good, good], expected
    bench = Bench(dut)
    await bench.start()
    changes = line_changes(half_bits, bench.time_of(2 * BIT_CYCLES), 0, JITTER_NS, random.Random(SEED + 4))
    samples = await run_line(bench, changes, len(half_bits) * HALF_CYCLES + 2 * BIT_CYCLES)
    got, open_frame = frames_of(samples)
    assert got == expected, f"recovered {[(len(b), e) for b, e in got]}, the model decodes {[(len(b), e) for b, e in expected]}"
    assert not open_frame, "a frame left open"
    errors = [index for index, sample in enumerate(samples) if sample.error]
    assert len(errors) == 1 and samples[errors[0]].valid == 0 and samples[errors[0]].eop == 0
    assert not any(sample.carrier for sample in samples[-BIT_CYCLES:]), "carrier stayed up after the last frame"


@cocotb.test()
async def test_link_integrity_follows_link_pulses_and_frames(dut):
    """Seven link pulses bring the link up and six do not; with nothing
    after them the link drops after the link failure time; a frame alone
    brings it up after a drop; pulses of 20 ns and 300 ns do not count;
    one missing pulse does not drop the link. Every change of link_up is
    within four cycles of the model's rule."""
    period = PARAMS.nlp_period_ns
    fail = PARAMS.cycles(PARAMS.link_fail_ns)
    quiet = PARAMS.cycles(PARAMS.nlp_quiet_ns)
    bits = payloads(random.Random(SEED + 5), (0, 0, 0, 48))[3]
    frame = model.encode_frame(bits, PARAMS)
    bench = Bench(dut)
    await bench.start()
    samples, pulses, sfd, carrier = [], [], [], []

    async def link_pulses(count, skip=()):
        first = max(pulses[-1] + period if pulses else 0.0, bench.time_of(bench.cycle + 2 * BIT_CYCLES))
        times = [first + k * period for k in range(count) if k not in skip]
        pulses.extend(times)
        samples.extend(await run_line(bench, nlp_changes(times), bench.cycle_of(times[-1] + NLP_WIDTH_NS) - bench.cycle + quiet + 2 * BIT_CYCLES))
        return times

    def rule():
        recognized = [bench.cycle_of(time + NLP_WIDTH_NS) + quiet for time in pulses]
        return model.link_timeline(recognized, sfd, carrier, len(samples), PARAMS)

    six = await link_pulses(6)
    assert not any(sample.link for sample in samples), "link up after six pulses"
    await link_pulses(1)
    near(samples, rule(), "link up at the seventh pulse")
    up = transitions(samples, lambda sample: sample.link)[-1][0]
    assert abs(up - (bench.cycle_of(six[-1] + period + NLP_WIDTH_NS) + quiet)) <= LINK_TOLERANCE, "the link came up at the wrong pulse"
    samples.extend(await idle(bench, fail + 2 * BIT_CYCLES))
    near(samples, rule(), "link loss after the failure time")
    down = transitions(samples, lambda sample: sample.link)[-1][0]
    assert fail <= down - up <= fail + LINK_TOLERANCE + 1, "the link did not drop one failure time after the last pulse"
    # A frame alone brings the link up at its SFD; the loss follows the carrier's end.
    start = bench.time_of(bench.cycle + 2 * BIT_CYCLES)
    first_cycle = bench.cycle_of(start)
    sfd.append(first_cycle + model.PREAMBLE_SFD_BITS * BIT_CYCLES)
    carrier.extend(range(first_cycle + PARAMS.min_preamble_bits * BIT_CYCLES, first_cycle + (model.PREAMBLE_SFD_BITS + len(bits) + 1) * BIT_CYCLES))
    samples.extend(await run_line(bench, line_changes(frame, start), len(frame) * HALF_CYCLES + fail + 3 * BIT_CYCLES))
    near(samples, rule(), "a frame brings the link up and the loss follows")
    assert not samples[-1].link, "still up after the frame's failure time"
    # Pulses that are too short or too long do not count.
    short = bench.time_of(bench.cycle + 2 * BIT_CYCLES)
    long = bench.time_of(bench.cycle + 2 * BIT_CYCLES + 4 * BIT_CYCLES)
    samples.extend(await run_line(bench, sorted([(short, 1), (short + 20, 0), (long, 1), (long + 300, 0)]), 8 * BIT_CYCLES + quiet))
    near(samples, rule(), "a 20 ns and a 300 ns pulse")
    # Six pulses with the fourth missing, then one more: up on the seventh.
    await link_pulses(7, skip=(3,))
    assert not any(sample.link for sample in samples[-fail:]), "link up with a pulse missing"
    await link_pulses(1)
    near(samples, rule(), "recovery with a missing pulse")
    assert samples[-1].link, "no link after seven pulses with one missing"


@cocotb.test()
async def test_reset_clears_every_output(dut):
    """Reset in the middle of a frame with the link up: every output is 0
    while it holds, and the transmitter restarts from its idle schedule."""
    bits = payloads(random.Random(SEED + 6), (0, 0, 0, 64))[3]
    bench = Bench(dut)
    await bench.start()
    cocotb.start_soon(drive_line(dut, line_changes(model.encode_frame(bits, PARAMS), bench.time_of(0))))
    tx = idle_drive(0)
    frame_at(tx, 0, bits)
    samples = await run(bench, tx[:(model.PREAMBLE_SFD_BITS + 20) * BIT_CYCLES])
    assert samples[-1].en and samples[-1].link and samples[-1].carrier, "not mid-frame with the link up"
    held = await bench.reset()
    assert (held.level, held.en, held.jabber, held.bit, held.valid, held.eop, held.error, held.carrier, held.link) == (0,) * 9, f"outputs while reset: {held.__dict__}"
    fresh = model.transmit(idle_drive(2 * PARAMS.nlp_period_cells * BIT_CYCLES), PARAMS)
    check_tx(await idle(bench, len(fresh)), fresh, "after reset")
