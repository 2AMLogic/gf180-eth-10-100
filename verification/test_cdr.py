"""Interim §6.2 test of the CDR and the actual PCS line receiver, in series."""

import cmath
import itertools
import math
import random
from bisect import bisect_right
from collections import Counter, deque

import cocotb
import pcs_line_model as pcs
from cdr_stimulus import (
    EOP,
    IDLE_UI,
    IN_FRAME,
    JITTER_START,
    PAYLOAD_BYTES,
    PHASES,
    PROBE_END,
    VALID,
    source,
)
from cocotb.triggers import Timer

# DR-0003, nominal transition density 1/2 and gain 1/8 per transition.
A = 1 / 16
# A registered error gives H(z) = A*z^-2 / (1 - z^-1 + A*z^-2).
# At half power u = 1-cos(omega) solves 4*A*u^2 + (2-6*A)*u = A^2.
B = 2 - 6 * A
HALF_POWER_U = 2 * A**2 / (B + math.sqrt(B**2 + 16 * A**3))
BANDWIDTH = round(125e6 * math.acos(1 - HALF_POWER_U) / math.tau)
# Repeat the original loop's half-power point for direct comparison.
GRID = sorted(
    [scale * 10**d for d in range(3, 7) for scale in (1, 2, 5)]
    + [10**7, 1_284_399, BANDWIDTH]
)
RATES = (-100, 100)
#: line_clk cycles the receive pipeline adds (issue #166): outputs for the
#: symbols registered at one edge appear this many edges later than they did
#: with the single-cycle receiver. Every output is compared cycle for cycle
#: at this offset, so a different latency fails the bench.
RX_LATENCY = 2


def idle_states():
    """Expected descrambler phase after each bit of the acquisition IDLE."""
    state = pcs.SCRAMBLER_RESET_STATE
    for _ in range(IDLE_UI):
        state = pcs.lfsr_step(state)
        yield state


IDLE_STATES = list(idle_states())


async def clock_words(dut, tx, freeze):
    """Yield, for each local clock, the number of the word the receiver's
    outputs now answer, the CDR outputs it took for it, the descrambler state
    after it and the number of the clock now ending."""
    dut.clk.value = 0
    dut.freeze.value = int(freeze)
    dut.rst_n.value = 0
    dut.samples.value = 0
    half = Timer(4, unit="ns")
    await half
    dut.clk.value = 1
    await half
    dut.clk.value = 0
    assert not int(dut.rx_locked.value)
    dut.rst_n.value = 1

    pick = None
    pending = deque()
    # At the end of word w the receiver takes the CDR register for w-1. Its
    # descrambler has advanced over it one edge later, and its outputs answer
    # it RX_LATENCY edges later.
    for w, word in enumerate(itertools.chain(tx.words(), [0] * (1 + RX_LATENCY))):
        dut.samples.value = word
        await half
        count = int(dut.count.value)
        phase, pick = pick, int(dut.pick.value)
        levels = int(dut.levels.value)
        dut.clk.value = 1
        await half
        dut.clk.value = 0
        if w == 0:
            assert count == 0
            continue
        assert (pick - phase) % PHASES in (0, 1, PHASES - 1)
        assert count == {(0, 7): 2, (7, 0): 0}.get((phase, pick), 1)
        if freeze:
            assert phase == 4 and count == 1
        pending.append([w, count, phase, levels])
        if len(pending) > 1:
            pending[-2].append(int(dut.receiver.lfsr_q.value))
        if len(pending) > RX_LATENCY:
            word_number, count, phase, levels, lfsr = pending.popleft()
            yield word_number, count, phase, levels, lfsr, w


async def exercise(
    dut, ppm, offset, hz=0, amplitude=0.7, *, freeze=False, acquire_only=False, expect_errors=False
):
    tx = source(ppm, offset, hz, amplitude, acquire_only)
    locked_at = probe_at = last_ui = None
    confirmed = False
    in_frame = 0
    margin = math.inf
    counts = Counter()
    slips = lost = bad = data_errors = received = ends = 0
    # Project the picked phase onto the injected tone over whole periods.
    response = 0j
    samples = 0
    omega = math.tau * hz * 1e-9
    periods = math.floor((len(tx.levels) - JITTER_START) * tx.period * hz * 1e-9)

    async for w, count, phase, levels, lfsr, now in clock_words(dut, tx, freeze):
        locked = int(dut.rx_locked.value)
        if locked_at is None:
            if not locked:
                assert not (dut.rx_valid.value or dut.rx_eop.value or dut.rx_error.value)
                continue
            locked_at = (now + 1) * 8 - offset
            assert locked_at <= 10_000
            assert count
        lost += not locked
        expected = 0
        for lane in range(count):
            # Absolute time tags detect slips even across equal line levels.
            t = 8 * (w - 1) + (phase if lane == 0 else 7)
            i = bisect_right(tx.times, t) - 1
            assert i >= 0
            if i >= len(tx.levels):
                break
            if last_ui is None:
                assert i + 256 <= IDLE_UI
            elif i != last_ui + 1:
                slips += 1
            last_ui = i
            assert (levels >> (2 * lane)) & 3 == tx.levels[i], (i, t)
            event = tx.events[i]
            in_frame = event & IN_FRAME
            expected |= event & ~IN_FRAME
            if i == PROBE_END - 1:
                probe_at = (now + 1) * 8 - offset
            if i >= JITTER_START:
                margin = min(margin, t - tx.times[i], tx.times[i + 1] - t)
                angle = omega * (i - JITTER_START) * tx.period
                if hz and not expect_errors and angle < periods * math.tau:
                    center = offset + (i + 0.5) * tx.period
                    response += (t - center) * cmath.exp(-1j * angle)
                    samples += 1

        if last_ui < IDLE_UI:
            assert lfsr == IDLE_STATES[last_ui]
        valid = int(dut.rx_valid.value)
        eop = int(dut.rx_eop.value)
        data = VALID | int(dut.rx_nibble.value) if valid else 0
        actual = data | (eop * EOP) | (int(dut.rx_in_frame.value) * IN_FRAME)
        bad += actual != (expected | in_frame) or int(dut.rx_error.value)
        data_errors += data != (expected & (VALID | 15))
        received += valid
        ends += eop
        if not confirmed or not expect_errors:
            assert not (bad or lost or slips), (
                ppm,
                offset,
                hz,
                w,
                last_ui,
                actual,
                expected | in_frame,
                bad,
                lost,
                slips,
            )
        if not confirmed and probe_at is not None:
            assert received == 71 * 2 and ends == 1 and not in_frame
            assert probe_at <= 10_000
            confirmed = True
        if confirmed:
            counts[count] += 1

    assert confirmed
    payload_bits = tx.frames * PAYLOAD_BYTES * 8
    if not acquire_only:
        assert payload_bits >= 2**15
    if hz:
        assert periods >= 10
        assert (tx.times[-1] - tx.times[JITTER_START]) * hz >= 10e9
    if expect_errors:
        assert slips and data_errors, (slips, data_errors)
    else:
        assert last_ui == len(tx.levels) - 1
        assert ends == tx.frames + 1
        assert received == 2 * (71 + tx.frames * (PAYLOAD_BYTES + 25))
    gain = 2 * abs(response) / (samples * amplitude) if samples else 0
    dut._log.info(
        "ppm=%+d offset=%.1f hz=%d peak=%.1f freeze=%d lock=%.1f probe=%.1f "
        "frames=%d bits=%d ns=%.2f zero=%d two=%d slips=%d unlocked=%d "
        "bad=%d data_errors=%d margin=%.4f gain=%.4f",
        ppm,
        offset,
        hz,
        amplitude if hz else 0,
        freeze,
        locked_at,
        probe_at,
        tx.frames,
        payload_bits,
        tx.times[-1] - tx.times[JITTER_START],
        counts[0],
        counts[2],
        slips,
        lost,
        bad,
        data_errors,
        margin,
        gain,
    )
    return counts


@cocotb.test()
async def registered_correction(dut):
    """Score the delayed update directly, including every signed error value."""
    rng = random.Random(166)
    phase, pending, level = 288, 0, 0
    errors = set()
    half = Timer(4, unit="ns")
    dut.clk.value = 0
    dut.rst_n.value = 0
    dut.freeze.value = 0
    dut.samples.value = 0
    await half
    dut.clk.value = 1
    await half
    dut.rst_n.value = 1

    for i in range(8192):
        # Include adjacent observations, several crossings in one word,
        # transition-free words, and freeze with a correction in flight.
        word, crossing = 0, None
        for tap in range(8):
            if rng.randrange(8) == 0:
                level ^= 1
                crossing = tap
            word |= level << (2 * tap)
        frozen = i % 101 == 47
        dut.clk.value = 0
        dut.samples.value = word
        dut.freeze.value = int(frozen)
        old_phase = phase
        if not frozen:
            phase = (phase + pending) % 512
        pending = 0
        if crossing is not None and not frozen:
            target = ((crossing + 4) % 8) * 64
            error = (target - old_phase + 256) % 512 - 256
            pending = (error + 4) // 8
            errors.add(error)

        old_tap, new_tap = old_phase // 64, phase // 64
        count = {(0, 7): 2, (7, 0): 0}.get((old_tap, new_tap), 1)
        await half
        dut.clk.value = 1
        await half
        assert int(dut.phase.value) == phase
        assert int(dut.count.value) == count
        assert int(dut.levels.value) == (level << 2) | ((word >> (2 * old_tap)) & 3)
    assert errors == set(range(-256, 256))


@cocotb.test()
async def acquisition(dut):
    for ppm in RATES:
        for k in range(2 * PHASES):
            await exercise(dut, ppm, k / 2, acquire_only=True)


@cocotb.test()
async def phase_wraps(dut):
    # At ±100 ppm each complete 10,000-UI beat must include a wrap.
    for ppm in RATES:
        counts = await exercise(dut, ppm, 0.5)
        assert counts[2 if ppm > 0 else 0] >= 4


@cocotb.test()
async def negative_controls(dut):
    for ppm in RATES:
        await exercise(dut, ppm, 0.5, freeze=True, expect_errors=True)
        await exercise(dut, ppm, 0.5, hz=10_000_000, amplitude=5.0, expect_errors=True)


@cocotb.test()
async def jitter_sweep(dut):
    for hz in reversed(GRID):
        for ppm in RATES:
            await exercise(dut, ppm, 0.5, hz)


@cocotb.test()
async def picked_phase_response(dut):
    # The 1 ns quantizer gives a different response from the linear loop.
    # Sample the rate beat, the peak-slew crossover and its neighborhood,
    # then resolve the measured fall through -3 dB (DR-0003).
    for hz in (12_500, 22_736, 25_000, 53_000, 55_000, 60_000):
        for ppm in RATES:
            await exercise(dut, ppm, 0.5, hz)
