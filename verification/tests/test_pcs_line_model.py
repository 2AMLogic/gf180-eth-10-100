"""Hermetic tests for the 100BASE-TX line-coding golden model
(``verification/pcs_line_model.py``): every data and control code group,
MLT-3 stepping, the 2047-bit period of scrambled IDLE, descrambler lock
inside the spec's 88-bit window, and frames recovered unchanged. No
simulator needed.
"""

from __future__ import annotations

import random

import pytest

import pcs_code_groups as code
import pcs_line_model as model

PHASES = (1, 2, 0x123, 0x7FF, 2047)


def least_period(sequence, candidates):
    """The first of ``candidates`` that is a period of ``sequence``."""
    for period in candidates:
        if all(sequence[index] == sequence[index + period] for index in range(len(sequence) - period)):
            return period
    return None


def payload(kind, length, rng):
    if kind == "pseudorandom":
        return [rng.randrange(256) for _ in range(length)]
    if kind == "all-zero":
        return [0] * length
    return [0x55 if position % 2 == 0 else 0xAA for position in range(length)]


def framed(kind, scrambler_state=model.SCRAMBLER_RESET_STATE, mlt3_state=0, seed=1):
    """A transmitter in the given phase sending three frames of ``kind``
    behind a legal interpacket gap, and the receiver's parse of its line."""
    rng = random.Random(seed)
    transmitter = model.Transmitter(scrambler_state=scrambler_state, mlt3_state=mlt3_state)
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    frames = []
    for length in (64, 7, 1518):
        nibbles = model.byte_nibbles(payload(kind, length, rng))
        transmitter.send_frame(nibbles)
        transmitter.send_idle(model.MIN_IPG_GROUPS + rng.randrange(20))
        frames.append(nibbles)
    steps = transmitter.drain()
    bits = model.line_decode([step.level for step in steps], model.MLT3_LEVEL[mlt3_state])
    return frames, model.parse_stream(bits, rng.randrange(1 << 11))


def test_code_groups_are_serialised_in_clause_24_table_order():
    for nibble in range(16):
        assert model.symbol_bits(nibble) == list(map(int, f"{code.encode(nibble):05b}"))
    for name, group in code.CONTROL_CODES.items():
        assert model.symbol_bits(name) == list(map(int, f"{group:05b}"))
    assert model.symbol_bits("J") == [1, 1, 0, 0, 0]
    assert model.symbol_bits("K") == [1, 0, 0, 0, 1]
    assert model.symbol_bits("T") == [0, 1, 1, 0, 1]
    assert model.symbol_bits("R") == [0, 0, 1, 1, 1]
    assert model.symbol_bits("I") == [1, 1, 1, 1, 1]
    assert model.symbol_bits("H") == [0, 0, 1, 0, 0]
    assert model.symbol_bits(model.Group(0b00000)) == [0, 0, 0, 0, 0]
    assert model.frame_symbols([0x1, 0x2]) == ["J", "K", 0x1, 0x2, "T", "R"]
    assert model.SSD_BITS == model.symbol_bits("J") + model.symbol_bits("K")


@pytest.mark.parametrize("kind", ["pseudorandom", "all-zero", "alternating"])
@pytest.mark.parametrize("scrambler_state", PHASES)
@pytest.mark.parametrize("mlt3_state", (0, 1, 2, 3))
def test_frames_round_trip_through_every_phase(kind, scrambler_state, mlt3_state):
    frames, parsed = framed(kind, scrambler_state, mlt3_state)
    assert [list(frame) for frame in parsed.frames] == frames
    assert parsed.errors == ()
    assert parsed.lock_index is not None and parsed.lock_index < model.SYNC_WINDOW_BITS
    assert all(not event.valid and not event.error and not event.eop for event in parsed.events[: model.MIN_IPG_GROUPS * 5])
    assert sum(event.valid for event in parsed.events) == sum(len(frame) for frame in frames)
    assert sum(event.eop for event in parsed.events) == len(frames)
    # In a frame from the bit the start delimiter matched to the bit its /R/
    # completed, and not before or after.
    events = parsed.events
    cursor = 0
    for frame in frames:
        first = next(index for index in range(cursor, len(events)) if events[index].valid)
        end = next(index for index in range(first, len(events)) if events[index].eop)
        assert end - first == 5 * (len(frame) + 1)
        assert not events[first - 6].in_frame
        assert all(event.in_frame for event in events[first - 5:end])
        assert not events[end].in_frame
        cursor = end + 1


def test_every_data_code_group_travels_in_a_frame_of_its_own():
    transmitter = model.Transmitter()
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    for nibble in range(16):
        transmitter.send_frame([nibble])
        transmitter.send_idle(model.MIN_IPG_GROUPS)
    parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
    assert parsed.frames == tuple((nibble,) for nibble in range(16))


def test_control_groups_inside_a_frame_are_rejected():
    for name in ("I", "S", "H", "R", "J", "K"):
        transmitter = model.Transmitter()
        transmitter.send_idle(model.MIN_IPG_GROUPS)
        transmitter.send_symbols(["J", "K", 0x1, name, 0x2, "T", "R"])
        transmitter.send_idle(model.MIN_IPG_GROUPS)
        transmitter.send_frame([0x3])
        parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
        assert parsed.frames == ((0x3,),)
        assert [(error.reason, error.group) for error in parsed.errors] == [(f"/{name}/ inside a frame", code.CONTROL_CODES[name])]
        index = error_index(parsed)
        assert parsed.events[index].error and not parsed.events[index].valid
        assert parsed.events[index].in_frame
    for group in code.invalid_codes():
        transmitter = model.Transmitter()
        transmitter.send_idle(model.MIN_IPG_GROUPS)
        transmitter.send_symbols(["J", "K", 0x1, model.Group(group), 0x2, "T", "R"])
        transmitter.send_frame([0x4])
        parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
        assert parsed.frames == ((0x4,),)
        assert [(error.reason, error.group) for error in parsed.errors] == [(f"{group:05b} inside a frame", group)]


def error_index(parsed):
    return next(index for index, event in enumerate(parsed.events) if event.error)


def test_a_broken_end_delimiter_reports_error_without_eop():
    transmitter = model.Transmitter()
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    transmitter.send_symbols(["J", "K", 0x7, 0x8, "T", 0x2])
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    transmitter.send_frame([0x9])
    parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
    assert parsed.frames == ((0x9,),)
    assert [error.reason for error in parsed.errors] == [
        "end delimiter is not /T/ /R/", "/I/ inside a frame", "IDLE without a complete end delimiter"
    ]
    first, _, last = (error.index for error in parsed.errors)
    assert parsed.events[first].in_frame and parsed.events[first].valid
    assert last == first + 10
    assert not any(event.eop for event in parsed.events[:last + 1])
    assert not parsed.events[last].in_frame


def test_false_carrier_ignores_embedded_ssd_until_qualified_idle():
    transmitter = model.Transmitter()
    transmitter.send_idle(24)
    transmitter.send_symbols(["J", model.Group(0), 3, *model.frame_symbols([1, 2, 3])])
    transmitter.send_idle(2)
    transmitter.send_frame([4])
    parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
    assert parsed.frames == ((4,),)
    assert [event.nibble for event in parsed.events if event.valid] == [4]


def test_mlt3_never_steps_between_plus_one_and_minus_one():
    rng = random.Random(20261219)
    for _ in range(200):
        bits = [rng.randrange(2) for _ in range(500)]
        for state in range(4):
            levels, _ = model.mlt3_encode(bits, state)
            for previous, level in zip([model.MLT3_LEVEL[state], *levels], levels):
                assert previous == 0 or level == 0 or level == previous
            assert set(levels) == {-1, 0, 1}
    levels, _ = model.mlt3_encode(model.scrambled_idle(5 * 2047))
    assert set(levels) == {-1, 0, 1}
    for previous, level in zip([0, *levels], levels):
        assert previous == 0 or level == 0 or level == previous
    assert model.mlt3_encode([1, 1, 1, 1], 0)[0] == [1, 0, -1, 0]
    assert model.mlt3_encode([0, 0, 0], 0)[0] == [0, 0, 0]
    assert model.mlt3_encode([1, 0, 1], 0)[0] == [1, 1, 0]


def test_line_decode_inverts_mlt3_and_nrzi():
    rng = random.Random(7)
    bits = [rng.randrange(2) for _ in range(2000)]
    for state in range(4):
        levels, _ = model.mlt3_encode(bits, state)
        assert model.line_decode(levels, model.MLT3_LEVEL[state]) == bits
    levels, _ = model.nrzi_encode(bits)
    assert model.line_decode(levels, 0) == bits
    assert model.line_decode([1, 1, 0, 0], 0) == [1, 0, 1, 0]
    assert model.nrzi_encode([0, 1, 1, 0, 1], 0)[0] == [0, 1, 0, 0, 1]
    assert model.nrzi_encode([0, 1], 1)[0] == [1, 0]


def test_scrambler_conventions():
    assert model.lfsr_output(model.SCRAMBLER_RESET_STATE) == 0
    assert model.lfsr_step(model.SCRAMBLER_RESET_STATE) == 0x7FE
    assert model.lfsr_output(0x7FE) == 0
    assert model.lfsr_output(0x400) == 1 and model.lfsr_output(0x100) == 1 and model.lfsr_output(0x500) == 0
    scrambled, state = model.scramble([1] * 5)
    assert scrambled == [1, 1, 1, 1, 1] and state == 0x7E0
    bits = [random.Random(3).randrange(2) for _ in range(300)]
    scrambled, state = model.scramble(bits, 0x123)
    assert model.descramble(scrambled, 0x123) == (bits, state)
    states = [model.SCRAMBLER_RESET_STATE]
    for _ in range(2047):
        states.append(model.lfsr_step(states[-1]))
    assert len(set(states[:-1])) == 2047 and states[0] == states[2047] and 0 not in states
    # r0 of each step is r10 ^ r8 of the one before it: x^11 + x^9 + 1.
    assert [model.lfsr_output(state) for state in states[:-1]] == [state & 1 for state in states[1:]]


def test_scrambled_idle_has_the_minimum_period_2047_bits():
    bits = model.scrambled_idle(5 * 2047)
    assert sum(bits[:2047]) == 1023 and bits[:2047].count(0) == 1024
    assert least_period(bits, (1, 23, 89, 2047)) == 2047
    assert bits[2047:] == bits[:-2047]


def test_the_mlt3_levels_of_scrambled_idle_have_period_8188_not_2047():
    bits = model.scrambled_idle(5 * 2047)
    levels, _ = model.mlt3_encode(bits)
    assert least_period(levels, (2047, 2 * 2047, 4 * 2047)) == 4 * 2047
    assert levels[:2047] != levels[2047:4094] and levels[:2047] != levels[4094:6141]
    # 1023 transitions per 2047 bits: the four-state cycle comes round only after four periods.
    assert sum(level != previous for previous, level in zip([0, *levels[:2047]], levels[:2047])) == 1023


@pytest.mark.parametrize("mlt3_state", (0, 1, 2, 3))
def test_descrambler_locks_inside_the_sync_window_from_every_phase(mlt3_state):
    for scrambler_state in range(1, 1 << 11):
        bits = model.scrambled_idle(120, scrambler_state)
        levels, _ = model.mlt3_encode(bits, mlt3_state)
        received = model.line_decode(levels, 0)
        for receiver_state in (0, scrambler_state, 0x7FF):
            # 11 bits of history and a 22-bit run: lock on the 33rd bit, or
            # the 34th when the first level is not the decoder's reset level
            # and so the first decoded bit is not the first scrambled one.
            assert model.lock_index(received, receiver_state) == 32 + int(received[0] != bits[0])
    assert model.lock_index([0] * 500) is None


def test_descrambled_bits_after_lock_are_the_transmitted_bits():
    rng = random.Random(11)
    for scrambler_state in PHASES:
        frames, parsed = framed("pseudorandom", scrambler_state)
        transmitter = model.Transmitter(scrambler_state=scrambler_state)
        transmitter.send_idle(model.MIN_IPG_GROUPS)
        for nibbles in frames:
            transmitter.send_frame(nibbles)
            transmitter.send_idle(model.MIN_IPG_GROUPS)
        steps = transmitter.drain()
        received = [step.scrambled for step in steps]
        descrambler = model.Descrambler(rng.randrange(1 << 11))
        output = [descrambler.feed(bit)[0] for bit in received]
        assert descrambler.locked
        assert output[parsed.lock_index:] == [step.bit for step in steps][parsed.lock_index:]
        assert all(bit == 1 for bit in output[parsed.lock_index:parsed.lock_index + 22])


def test_descrambler_reacquires_after_payload_but_keeps_lock_inside_a_frame():
    # This payload satisfies the IDLE recurrence for 22 bits from bit 11.
    payload = [0x4, 0xB, 0x7, 0xC, 0xB, 0xB, 0xC]
    transmitter = model.Transmitter()
    transmitter.send_symbols([*payload, "T", "R"])
    idle_start = len(transmitter.pending)
    transmitter.send_idle(model.MIN_IPG_GROUPS)
    transmitter.send_frame(payload)
    parsed = model.parse_stream([step.scrambled for step in transmitter.drain()])
    lock = [event.locked for event in parsed.events]
    assert parsed.lock_index == 32
    assert lock[32] and 0 in lock[33:idle_start + model.SYNC_WINDOW_BITS]
    assert all(lock[idle_start + model.SYNC_WINDOW_BITS - 1:])
    assert parsed.frames == (tuple(payload),)
    assert not parsed.errors


def test_the_transmitter_matches_the_stage_by_stage_functions():
    rng = random.Random(5)
    bits = [rng.randrange(2) for _ in range(3000)]
    for scrambler_state in PHASES:
        for mlt3_state in (0, 3):
            transmitter = model.Transmitter(scrambler_state=scrambler_state, nrzi_level=1, mlt3_state=mlt3_state)
            groups = (bits[index:index + 5] for index in range(0, len(bits), 5))
            transmitter.send_symbols(model.Group(int("".join(map(str, group)), 2)) for group in groups)
            steps = transmitter.drain()
            scrambled, _ = model.scramble(bits, scrambler_state)
            nrzi, _ = model.nrzi_encode(scrambled, 1)
            levels, _ = model.mlt3_encode(scrambled, mlt3_state)
            assert [step.bit for step in steps] == bits
            assert [step.scrambled for step in steps] == scrambled
            assert [step.nrzi_level for step in steps] == nrzi
            assert [step.level for step in steps] == levels
            assert model.steps_of(steps) == [(bit, level, model.LEVEL_CODE[line]) for bit, level, line in zip(scrambled, nrzi, levels)]


def test_byte_nibbles_are_low_nibble_first():
    assert model.byte_nibbles([0x12, 0xF0]) == [2, 1, 0, 0xF]


@pytest.mark.parametrize(
    "call",
    [
        lambda: model.Group(32),
        lambda: model.Group(-1),
        lambda: model.Group(True),
        lambda: model.Transmitter(scrambler_state=1 << 11),
        lambda: model.Transmitter(nrzi_level=2),
        lambda: model.Transmitter(mlt3_state=4),
        lambda: model.Descrambler(initial_state=-1),
        lambda: model.Descrambler().feed(2),
        lambda: model.scramble([0, 2]),
        lambda: model.scrambled_idle(7),
        lambda: model.nrzi_encode([1], 2),
        lambda: model.mlt3_encode([1], 4),
        lambda: model.line_decode([0, 2]),
        lambda: model.level_code(5),
        lambda: model.symbol_bits(16),
        lambda: model.symbol_bits("X"),
        lambda: model.Transmitter().step(),
    ],
)
def test_inputs_outside_the_alphabets_are_refused(call):
    with pytest.raises((ValueError, KeyError, IndexError)):
        call()
