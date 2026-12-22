"""Tests for the auto-negotiation golden model
(``verification/autoneg_model.py``).

Hermetic: every expectation here is a literal worked out from the burst
format, the windows and the negotiation rules (pulse positions, cycle
counts, word values), not a value the model produced, so the model is
pinned independently of the RTL. The RTL's own parameter defaults are read
from its text and checked against the target spec's section 6.4 numbers in
nanoseconds and in 50 MHz clock cycles, and the bench's top is checked to
leave those defaults alone on the instance that is timed against them.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import autoneg_model as m

REPO_ROOT = Path(__file__).resolve().parents[2]
RTL = REPO_ROOT / "rtl" / "eth_autoneg.v"
WRAPPER = REPO_ROOT / "verification" / "autoneg_tb.v"
#: the module's defaults, written out: nanoseconds, and the acknowledge count
RTL_DEFAULTS = {
    "CLK_PERIOD_NS": 20,
    "FLP_WIDTH_NS": 100,
    "FLP_POSITION_NS": 62_500,
    "FLP_BURST_NS": 16_000_000,
    "RX_CLOCK_MIN_NS": 111_000,
    "RX_CLOCK_MAX_NS": 139_000,
    "RX_DATA_MIN_NS": 55_500,
    "RX_DATA_MAX_NS": 69_500,
    "RX_IDLE_NS": 64_000_000,
    "BREAK_LINK_NS": 1_500_000_000,
    "AUTONEG_WAIT_NS": 750_000_000,
    "LINK_FAIL_INHIBIT_NS": 800_000_000,
    "ACK_BURSTS": 8,
}
#: the shortened timers ``autoneg_tb.v`` gives u_a and u_b
SCALED = dict(
    clk_period_ns=20, flp_width_ns=40, flp_position_ns=160, flp_burst_ns=7_680,
    rx_clock_min_ns=280, rx_clock_max_ns=360, rx_data_min_ns=140, rx_data_max_ns=180,
    rx_idle_ns=30_720, break_link_ns=38_400, autoneg_wait_ns=46_080, link_fail_inhibit_ns=61_440,
)
SMALL = m.Params(**SCALED)


def integer_parameters(text: str, keyword: str) -> dict[str, int]:
    return {name: int(value.replace("_", ""))
            for name, value in re.findall(rf"{keyword}\s+integer\s+(\w+)\s*=\s*([\d_]+)", text)}


class TestSpecNumbers:
    def test_the_defaults_are_the_section_6_4_numbers(self):
        """100 ns pulses, clock pulses 125 us apart with the data pulse at
        62.5 us, a 16 ms burst period inside 16 ms +- 8 ms, and the 125 us
        +- 14 us window; at 50 MHz that is 5, 6250, 3125 and 800000 cycles."""
        p = m.Params()
        assert p.clk_period_ns == 20 and 1_000_000_000 // p.clk_period_ns == 50_000_000
        assert (p.flp_width_ns, p.flp_position_ns, p.clock_spacing_ns) == (100, 62_500, 125_000)
        assert p.flp_burst_ns == 16_000_000 and 16_000_000 - 8_000_000 <= p.flp_burst_ns <= 16_000_000 + 8_000_000
        assert (p.cycles("flp_width_ns"), p.clock_spacing_ns // 20, p.cycles("flp_position_ns"), p.cycles("flp_burst_ns")) == (
            5, 6250, 3125, 800_000,
        )
        assert (p.rx_clock_min_ns, p.rx_clock_max_ns) == (125_000 - 14_000, 125_000 + 14_000)
        assert (p.rx_data_min_ns, p.rx_data_max_ns) == (62_500 - 7_000, 62_500 + 7_000)
        assert [p.cycles(name) for name in ("rx_clock_min_ns", "rx_clock_max_ns", "rx_data_min_ns", "rx_data_max_ns")] == [
            5550, 6950, 2775, 3475,
        ]
        assert (m.CLOCK_PULSES, m.DATA_BITS, m.POSITIONS) == (17, 16, 33)
        assert p.burst_length_ns == 2_000_000

    def test_arbitration_defaults(self):
        p = m.Params()
        assert 1_200_000_000 <= p.break_link_ns <= 1_500_000_000
        assert 500_000_000 <= p.autoneg_wait_ns <= 1_000_000_000
        assert 750_000_000 <= p.link_fail_inhibit_ns <= 1_000_000_000
        # The no-word timeout is a project choice in nominal burst periods.
        assert p.rx_idle_ns == 4 * p.flp_burst_ns == 64_000_000
        assert 6 <= p.ack_bursts <= 8
        # Each fits the block's 32-bit signed parameters.
        assert max(getattr(p, name) for name in m.TIMERS) < 2**31

    def test_the_rtl_parameter_defaults_are_the_spec_numbers(self):
        """The module's defaults, read from its text, against literals and
        against the model's; every timer is a whole number of clock cycles."""
        found = integer_parameters(RTL.read_text(), "parameter")
        assert found == RTL_DEFAULTS
        assert {name.lower(): value for name, value in found.items()} == m.DEFAULTS
        assert all(value % 20 == 0 for name, value in found.items() if name != "ACK_BURSTS")
        assert found["FLP_WIDTH_NS"] // 20 == 5 and found["FLP_POSITION_NS"] // 20 == 3125
        assert 2 * found["FLP_POSITION_NS"] == 125_000 and found["FLP_BURST_NS"] // 20 == 800_000
        assert found["FLP_BURST_NS"] // found["FLP_POSITION_NS"] == 256

    def test_the_bench_top_times_u_def_with_the_module_defaults(self):
        """``u_def`` overrides the three arbitration timers section 6.4 does
        not give and nothing else; ``u_a`` and ``u_b`` take the shortened
        set, which the model accepts as a consistent one."""
        text = WRAPPER.read_text()
        instances = re.findall(r"eth_autoneg #\((.*?)\)\s+(u_\w+)\s*\(", text, re.DOTALL)
        overrides = {name: set(re.findall(r"\.(\w+)\s*\(", body)) for body, name in instances}
        assert set(overrides) == {"u_a", "u_b", "u_def"}
        assert overrides["u_def"] == {"BREAK_LINK_NS", "AUTONEG_WAIT_NS", "LINK_FAIL_INHIBIT_NS"}
        assert overrides["u_a"] == overrides["u_b"] == set(RTL_DEFAULTS) - {"ACK_BURSTS"}
        local = integer_parameters(text, "localparam")
        assert {name.lower(): value for name, value in local.items() if not name.startswith("D_")} == SCALED
        assert {local[name] for name in ("D_BREAK_LINK_NS", "D_AUTONEG_WAIT_NS", "D_LINK_FAIL_INHIBIT_NS")} == {100_000}
        assert [SMALL.cycles(name) for name in ("flp_width_ns", "flp_position_ns", "flp_burst_ns")] == [2, 8, 384]
        assert (SMALL.rx_idle_ns, SMALL.break_link_ns, SMALL.autoneg_wait_ns, SMALL.link_fail_inhibit_ns) == tuple(
            periods * SMALL.flp_burst_ns for periods in (4, 5, 6, 8)
        )

    def test_params_refuse_what_the_block_cannot_time(self):
        for bad in ({"clk_period_ns": 0}, {"clk_period_ns": 30}, {"flp_width_ns": 110}, {"flp_width_ns": 62_500},
                    {"flp_burst_ns": 16_000_020}, {"flp_burst_ns": 33 * 62_500}, {"rx_data_max_ns": 111_000},
                    {"rx_data_min_ns": 70_000}, {"rx_clock_min_ns": 126_000}, {"rx_clock_max_ns": 110_000},
                    {"rx_idle_ns": 16_000_000}, {"break_link_ns": 0}, {"ack_bursts": 0}, {"ack_bursts": True}):
            with pytest.raises(ValueError):
                m.Params(**bad)


class TestBurst:
    def test_data_bits_go_out_d0_first(self):
        assert m.data_bits(0x01E1) == [1, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
        assert m.data_bits(0x8000) == [0] * 15 + [1]
        assert m.word_of([1, 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 1, 0]) == 0x41E1
        with pytest.raises(ValueError):
            m.word_of([1] * 15)

    def test_the_word_bits_are_the_register_4_bits(self):
        assert (m.T10_HALF, m.T10_FULL, m.TX_HALF, m.TX_FULL) == (0x0020, 0x0040, 0x0080, 0x0100)
        assert (m.REMOTE_FAULT, m.ACK, m.NEXT_PAGE, m.SELECTOR_802_3) == (0x2000, 0x4000, 0x8000, 0x0001)

    def test_the_block_sends_its_advertisement_its_own_acknowledge_and_no_next_page(self):
        assert m.transmitted_word(0x01E1, ack=False) == 0x01E1
        assert m.transmitted_word(0x01E1, ack=True) == 0x41E1
        assert m.transmitted_word(0xFFFF, ack=False) == 0x3FFF
        assert m.transmitted_word(0xFFFF, ack=True) == 0x7FFF

    def test_a_burst_has_17_to_33_pulses(self):
        assert [m.pulse_count(word) for word in (0x0000, 0x01E1, 0x3FFF, 0x7FFF, 0xFFFF)] == [17, 22, 31, 32, 33]

    def test_the_default_schedule_is_clock_pulses_125_us_apart_and_data_62_5_us_after(self):
        p = m.Params()
        assert m.burst_pulses(0x0000, p) == [125_000 * index for index in range(17)]
        assert m.burst_pulses(0x0001, p) == [0, 62_500] + [125_000 * index for index in range(1, 17)]
        assert m.burst_pulses(0x8000, p) == [125_000 * index for index in range(16)] + [1_937_500, 2_000_000]
        full = m.burst_pulses(0xFFFF, p)
        assert full == [62_500 * index for index in range(33)] and full[-1] == 2_000_000

    def test_a_spaced_burst_puts_every_pulse_where_its_gaps_say(self):
        gaps = [10 + index for index in range(16)]
        assert m.spaced_burst(0x0000, gaps, [5] * 16)[:4] == [0, 10, 21, 33]
        assert m.spaced_burst(0x0005, gaps, [5] * 16)[:6] == [0, 5, 10, 21, 26, 33]
        with pytest.raises(ValueError):
            m.spaced_burst(0, [10] * 15, [5] * 16)

    def test_pulses_are_cut_into_bursts_at_a_quiet_stretch(self):
        assert m.split_bursts([0, 10, 20, 100, 110, 300], 18) == [[0, 10, 20], [100, 110], [300]]
        assert m.split_bursts([0, 18, 37], 18) == [[0, 18], [37]] and m.split_bursts([], 18) == []


class TestReceiver:
    def test_the_blocks_own_bursts_decode_to_their_words(self):
        for params in (m.Params(), SMALL):
            for word in [0x0000, 0xFFFF, 0x01E1, 0x41E1, 0xA5C3] + [1 << index for index in range(16)]:
                times = [time // params.clk_period_ns for time in m.burst_pulses(word, params)]
                assert m.received(times, params) == [word]

    def test_both_ends_of_both_windows_are_taken_and_one_cycle_outside_is_not(self):
        """Default timers, in 20 ns cycles: clock pulses 5550 to 6950 apart
        and data pulses 2775 to 3475 after their clock pulse."""
        p = m.Params()
        for clock_gap, data_gap, taken in ((5550, 2775, True), (6950, 3475, True), (5549, 3125, False),
                                           (6951, 3125, False), (6250, 2774, False), (6250, 3476, False)):
            for index in (0, 8, 15):
                clock_gaps = [clock_gap if k == index else 6250 for k in range(16)]
                data_gaps = [data_gap if k == index else 3125 for k in range(16)]
                verdict = m.received(m.spaced_burst(0xFFFF, clock_gaps, data_gaps), p)
                assert ([word for word in verdict if word is not None] == [0xFFFF]) is taken, (clock_gap, data_gap, index)
        assert m.received(m.spaced_burst(0x5A5A, [5550] * 16, [2775] * 16), p) == [0x5A5A]
        assert m.received(m.spaced_burst(0x5A5A, [6950] * 16, [3475] * 16), p) == [0x5A5A]

    def test_a_burst_needs_exactly_17_clock_pulses(self):
        whole = m.spaced_burst(0x0000, [16] * 16, [8] * 16)
        assert m.received(whole, SMALL) == [0x0000]
        assert m.received(whole[:-1], SMALL) == [None]
        assert m.received(whole + [whole[-1] + 16], SMALL) == [None]
        assert m.received(whole + [whole[-1] + 8], SMALL) == [None]
        assert m.received([0], SMALL) == [None] and m.received([], SMALL) == []

    def test_link_pulses_are_not_bursts(self):
        assert m.received([384 * index for index in range(5)], SMALL) == [None] * 5

    def test_a_second_data_pulse_and_a_pulse_between_the_windows_reject_the_burst(self):
        whole = m.spaced_burst(0x0000, [16] * 16, [8] * 16)
        assert m.received(sorted(whole + [7, 9]), SMALL) == [None]
        assert m.received(sorted(whole + [12]), SMALL) == [None]
        assert m.received(sorted(whole + [3]), SMALL) == [None]

    def test_what_follows_a_broken_window_is_discarded_until_the_line_is_quiet(self):
        """A pulse at 12 breaks the first interval; the 16 clock pulses left
        would not make a word by themselves and are not offered as one. A
        burst after a quiet stretch longer than 18 cycles is taken; one
        exactly 18 after the last pulse is still part of the rejected one."""
        whole = m.spaced_burst(0x0000, [16] * 16, [8] * 16)
        broken = sorted(whole + [12])
        later = [whole[-1] + 19 + time for time in m.spaced_burst(0x8001, [16] * 16, [8] * 16)]
        assert m.received(broken + later, SMALL) == [None, 0x8001]
        sooner = [whole[-1] + 18 + time for time in m.spaced_burst(0x8001, [16] * 16, [8] * 16)]
        assert m.received(broken + sooner, SMALL) == [None]

    def test_a_gap_past_the_clock_window_ends_the_burst(self):
        clock_gaps = [19 if k == 3 else 16 for k in range(16)]
        assert m.received(m.spaced_burst(0x0000, clock_gaps, [8] * 16), SMALL) == [None, None]

    def test_pulse_times_must_ascend(self):
        with pytest.raises(ValueError):
            m.received([0, 16, 16], SMALL)


class TestMatching:
    A, B = 0x01E1, 0x0061

    def test_three_identical_words_match_and_two_or_a_changed_third_do_not(self):
        a, b = self.A, self.B
        assert m.ability_match_index([a, a, a]) == 2
        assert m.ability_match_index([a, a]) is None
        assert m.ability_match_index([a, a, b]) is None
        assert m.ability_match_index([a, a, b, a, a]) is None
        assert m.ability_match_index([a, a, b, b, b]) == 4
        assert m.ability_match_index([b, a, a, a, a]) == 3

    def test_the_acknowledge_bit_is_ignored_for_the_ability_match(self):
        a = self.A
        assert m.ability_match_index([a, a | m.ACK, a]) == 2
        assert m.ability_match_index([a | m.ACK, a, a | m.ACK]) == 2
        assert m.ability_match_index([a, a | m.NEXT_PAGE, a]) is None

    def test_the_acknowledge_match_needs_the_bit_in_three_identical_words(self):
        a, b = self.A | m.ACK, self.B | m.ACK
        assert m.acknowledge_match_index([a, a, a]) == 2
        assert m.acknowledge_match_index([self.A, self.A, self.A]) is None
        assert m.acknowledge_match_index([a, a, self.A, a, a]) is None
        assert m.acknowledge_match_index([a, a, self.A, a, a, a]) == 5
        assert m.acknowledge_match_index([a, a, b, b, b]) == 4

    def test_a_rejected_burst_breaks_a_run(self):
        a = self.A
        assert m.ability_match_index([a, a, None, a]) is None
        assert m.ability_match_index([a, a, None, a, a, a]) == 5
        assert m.acknowledge_match_index([a | m.ACK, None, a | m.ACK, a | m.ACK]) is None

    def test_consistency_compares_everything_but_the_acknowledge_bit(self):
        assert m.consistent(0x01E1, 0x41E1) and m.consistent(0x41E1, 0x41E1)
        assert not m.consistent(0x01E1, 0x41C1) and not m.consistent(0x01E1, 0xC1E1)


class TestResolution:
    def test_the_priority_order(self):
        assert [(mode.speed, mode.full_duplex, bit) for mode, bit in m.PRIORITY] == [
            (100, True, 0x0100), (100, False, 0x0080), (10, True, 0x0040), (10, False, 0x0020),
        ]

    def test_every_set_of_common_modes_resolves_to_its_highest(self):
        """All 16 sets of common abilities, written out: bit 8 wins, then
        7, then 6, then 5."""
        expected = {
            0x000: None, 0x020: (10, False), 0x040: (10, True), 0x060: (10, True),
            0x080: (100, False), 0x0A0: (100, False), 0x0C0: (100, False), 0x0E0: (100, False),
            0x100: (100, True), 0x120: (100, True), 0x140: (100, True), 0x160: (100, True),
            0x180: (100, True), 0x1A0: (100, True), 0x1C0: (100, True), 0x1E0: (100, True),
        }
        for common, mode in expected.items():
            resolved = m.resolve(0x01E1, common | 0x4001)
            assert (None if resolved is None else (resolved.speed, resolved.full_duplex)) == mode, hex(common)

    def test_only_what_both_words_hold_counts(self):
        assert m.resolve(0x0101, 0x00E1) is None and m.resolve(0x0021, 0x0041) is None
        assert m.resolve(0x0121, 0x00A1) == m.Mode(10, False)
        assert m.resolve(0x00C1, 0x00C1) == m.Mode(100, False)
        # Pause and remote fault are not modes.
        assert m.resolve(0x2C01, 0x2C01) is None

    def test_different_selectors_have_nothing_in_common(self):
        assert m.resolve(0x01E1, 0x01E2) is None
        assert m.resolve(0x01E2, 0x01E2) == m.Mode(100, True)

    def test_parallel_detection(self):
        assert m.parallel_detection(True, False) == 0x0080 and m.parallel_detection(False, True) == 0x0020
        assert m.parallel_detection(True, True) == m.FAULT and m.parallel_detection(False, False) is None
        assert m.resolve(0x01E1, 0x0080, parallel=True) == m.Mode(100, False)
        assert m.resolve(0x01E1, 0x0020, parallel=True) == m.Mode(10, False)
        # Without the half duplex mode advertised there is nothing to enable,
        # and without the parallel flag the missing selector decides.
        assert m.resolve(0x0101, 0x0080, parallel=True) is None
        assert m.resolve(0x01E1, 0x0080) is None

    def test_register_5_drops_bit_12(self):
        assert m.partner_register(0xFFFF) == 0xEFFF and m.partner_register(0x45E1) == 0x45E1


class TestModelIsPlain:
    def test_the_model_needs_nothing_beyond_the_standard_library(self):
        source = Path(m.__file__).read_text()
        imports = {line.strip() for line in source.splitlines() if line.startswith(("import ", "from "))}
        assert imports == {"from __future__ import annotations", "from dataclasses import dataclass", "from typing import NamedTuple"}
