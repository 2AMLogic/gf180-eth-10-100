"""Tests for the 10BASE-T golden model (``verification/eth_10baset_model.py``).

Hermetic: every expectation here is a literal worked out from the coding and
timing rules (half-bit levels, cycle positions, timer lengths), not a value
the model produced, so the model is pinned independently of the RTL. The
RTL's own parameter defaults are read from its text and checked against the
target spec's section 6.4 numbers, which the simulator bench cannot time.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import eth_10baset_model as m

REPO_ROOT = Path(__file__).resolve().parents[2]
RTL = REPO_ROOT / "rtl" / "eth_10baset.v"
PREAMBLE_SFD = [1, 0] * 31 + [1, 1]
HIGH = m.DEFAULTS["eop_high_ns"] // m.HALF_BIT_NS   # 5 half bits of start-of-idle


def frame_half_bits(bits):
    """A frame's half bits written out: each bit is its complement, then itself (IEEE 802.3 order)."""
    levels = []
    for bit in bits:
        levels += [1 - bit, bit]
    return levels


class TestSpecNumbers:
    def test_the_defaults_are_the_spec_and_datasheet_numbers(self):
        p = m.Params()
        assert (p.clk_period_ns, p.half_bit_cycles, p.bit_cycles) == (10, 5, 10)
        assert m.DEFAULTS["nlp_width_ns"] == 100
        assert 8_000_000 <= m.DEFAULTS["nlp_period_ns"] <= 24_000_000 and m.DEFAULTS["nlp_period_ns"] == 16_000_000
        assert 50_000_000 <= m.DEFAULTS["link_fail_ns"] <= 150_000_000
        assert (m.DEFAULTS["jabber_cutoff_ns"], m.DEFAULTS["jabber_release_ns"]) == (85_000_000, 500_000_000)
        assert m.DEFAULTS["link_pulses_to_up"] == 7
        assert p.nlp_period_cells == 160_000

    def test_the_rtl_parameter_defaults_are_the_spec_numbers(self):
        """The module's defaults, read from its text: a 100 ns link pulse,
        a 16 ms period inside the spec's 16 ms +- 8 ms, a link failure inside
        the 50 to 150 ms window, and the datasheet's jabber timers."""
        text = RTL.read_text()

        def default(name):
            found = re.search(rf"parameter\s+integer\s+{name}\s*=\s*([\d_]+)", text)
            assert found, f"{name} has no integer default"
            return int(found.group(1).replace("_", ""))

        assert default("CLK_PERIOD_NS") == 10 and 50 % default("CLK_PERIOD_NS") == 0
        assert default("NLP_WIDTH_NS") == 100
        assert 16_000_000 - 8_000_000 <= default("NLP_PERIOD_NS") <= 16_000_000 + 8_000_000
        assert 50_000_000 <= default("LINK_FAIL_NS") <= 150_000_000
        assert (default("JABBER_CUTOFF_NS"), default("JABBER_RELEASE_NS")) == (85_000_000, 500_000_000)
        assert default("EOP_HIGH_NS") == 250
        for name in ("NLP_WIDTH_NS", "NLP_PERIOD_NS", "LINK_FAIL_NS", "JABBER_CUTOFF_NS", "JABBER_RELEASE_NS",
                     "EOP_HIGH_NS", "NLP_DETECT_MIN_NS", "NLP_DETECT_MAX_NS", "NLP_QUIET_NS"):
            assert default(name) == m.DEFAULTS[name.lower()], name
        assert default("LINK_PULSES_TO_UP") == m.DEFAULTS["link_pulses_to_up"]
        assert default("MIN_PREAMBLE_BITS") == m.DEFAULTS["min_preamble_bits"]

    def test_params_refuse_what_the_block_cannot_time(self):
        for bad in ({"clk_period_ns": 3}, {"clk_period_ns": 25}, {"nlp_width_ns": 150}, {"nlp_width_ns": 300},
                    {"nlp_period_ns": 2_000_050}, {"eop_high_ns": 240}, {"link_fail_ns": 0},
                    {"nlp_detect_min_ns": 200}, {"nlp_detect_max_ns": 40}, {"link_pulses_to_up": 0},
                    {"min_preamble_bits": 63}, {"min_preamble_bits": 0}):
            with pytest.raises(ValueError):
                m.Params(**bad)
        short = m.Params(nlp_period_ns=2_000, link_fail_ns=10_000, jabber_cutoff_ns=20_000, jabber_release_ns=10_000, nlp_quiet_ns=500)
        assert (short.bit_cycles, short.nlp_period_cells, short.cycles(10_000)) == (10, 20, 1_000)


class TestEncoding:
    def test_bytes_go_out_least_significant_bit_first(self):
        assert m.byte_bits(0x55) == [1, 0, 1, 0, 1, 0, 1, 0]
        assert m.byte_bits(0xD5) == [1, 0, 1, 0, 1, 0, 1, 1]
        assert m.byte_bits(0x01) == [1, 0, 0, 0, 0, 0, 0, 0]
        for bad in (256, -1, "1"):
            with pytest.raises(ValueError):
                m.byte_bits(bad)

    def test_the_preamble_and_sfd_are_62_alternating_bits_then_two_ones(self):
        bits = m.preamble_sfd_bits()
        assert len(bits) == 64 == m.PREAMBLE_SFD_BITS
        assert bits == PREAMBLE_SFD
        assert bits[:56] == [1, 0] * 28 and bits[56:] == [1, 0, 1, 0, 1, 0, 1, 1]

    def test_manchester_is_the_complement_then_the_bit(self):
        # IEEE 802.3 order: a 1 is a 0-to-1 transition at the middle of its bit, a 0 a 1-to-0.
        assert m.manchester([1]) == [0, 1]
        assert m.manchester([0]) == [1, 0]
        assert m.manchester([1, 0, 1]) == [0, 1, 1, 0, 0, 1]
        assert m.manchester([0, 0, 1, 1]) == [1, 0, 1, 0, 0, 1, 0, 1]
        with pytest.raises(ValueError):
            m.manchester([2])

    def test_a_frame_is_preamble_sfd_payload_then_250_ns_of_high(self):
        assert m.encode_frame([1, 0, 1]) == frame_half_bits(PREAMBLE_SFD) + [0, 1, 1, 0, 0, 1] + [1] * HIGH
        assert m.eop_high_half_bits() == 5
        # Preamble 1, 0: the line first moves 50 ns in, at the middle of the first bit.
        assert m.encode_frame([1, 0, 1])[:4] == [0, 1, 1, 0]
        # The last bit's cell is sent whole, then the high: 300 ns of high after a 1, whose second half
        # is already high, and 250 ns after a 0.
        assert m.encode_frame([])[-7:] == [0, 1] + [1] * 5        # the SFD's last 1, then the high: 300 ns of high
        assert m.encode_frame([1])[-7:] == [0, 1] + [1] * 5        # a 1 then the high: 300 ns of high
        assert m.encode_frame([0])[-7:] == [1, 0] + [1] * 5        # a 0 then the high: 250 ns of high


class TestDecoding:
    def test_every_frame_decodes_back_to_its_bits_with_an_eop(self):
        for bits in ([0] * 40, [1] * 40, [i % 2 for i in range(40)], [1, 0, 0, 1, 1, 1, 0, 0, 1, 0]):
            stream = [0] * 8 + m.encode_frame(bits) + [0] * 20
            frames = m.decode_stream(stream)
            assert [(list(f.bits), f.end) for f in frames] == [(bits, "eop")]
            # The hunt starts at the frame's first transition: the middle of its first preamble bit, one half bit in.
            assert frames[0].start == 9 and frames[0].stop == 8 + 2 * (m.PREAMBLE_SFD_BITS + len(bits) + 1)

    def test_two_frames_in_a_stream(self):
        stream = m.encode_frame([1, 1, 0]) + [0] * 12 + m.encode_frame([0]) + [0] * 8
        assert [(list(f.bits), f.end) for f in m.decode_stream(stream)] == [([1, 1, 0], "eop"), ([0], "eop")]

    def test_an_inverted_frame_decodes_to_nothing(self):
        # From the idle line, as the bench plays it: the complement of an IEEE-coded frame moves at the
        # start of its first bit, where no IEEE-coded frame does, and nothing in it parses as one.
        inverted = [1 - level for level in m.encode_frame([1, 0, 1, 1])]
        assert m.decode_stream(inverted) == []
        assert m.decode_stream([0] * 8 + inverted) == []

    def test_a_zero_zero_cell_in_a_frame_is_an_error_and_the_rest_is_hunted(self):
        frame = m.encode_frame([1, 0, 1, 1, 0], m.Params())
        at = m.PREAMBLE_SFD_BITS * 2 + 2 * 2
        frame[at:at + 2] = [0, 0]
        following = m.encode_frame([1, 1])
        frames = m.decode_stream(frame + [0] * 16 + following)
        assert [(list(f.bits), f.end) for f in frames] == [([1, 0], "error"), ([1, 1], "eop")]
        assert frames[0].stop == at + 2

    def test_a_one_one_cell_ends_the_frame_as_an_eop(self):
        frame = m.encode_frame([1, 0, 1, 1, 0])
        at = m.PREAMBLE_SFD_BITS * 2 + 2 * 1
        frame[at:at + 2] = [1, 1]
        assert [(list(f.bits), f.end) for f in m.decode_stream(frame)] == [([1], "eop")]

    def test_the_preamble_must_alternate_from_one_for_the_minimum_length(self):
        good = [1, 0, 1]
        fifty_six = frame_half_bits([1, 0] * 28) + frame_half_bits([1, 1] + good) + [1] * HIGH
        fifty_four = frame_half_bits([1, 0] * 27) + frame_half_bits([1, 1] + good) + [1] * HIGH
        assert [(list(f.bits), f.end) for f in m.decode_stream(fifty_six)] == [(good, "eop")]
        assert not any(f.start == 1 for f in m.decode_stream(fifty_four))       # no frame from the first transition, one half bit in
        assert [(list(f.bits), f.end) for f in m.decode_stream(fifty_four, min_preamble_bits=54)] == [(good, "eop")]
        starting_zero = frame_half_bits([0, 1] * 40) + frame_half_bits([0, 0] + good) + [1] * HIGH
        assert m.decode_stream(starting_zero) == []

    def test_the_hunt_resumes_at_the_transition_after_a_failed_preamble(self):
        # A link pulse: 100 ns high, then idle. Nothing decodes, nothing is left open.
        assert m.decode_stream([0] * 4 + [1] * 10 + [0] * 30) == []
        # A start-of-idle cell right after the SFD ends the frame; a stream
        # that stops inside a cell leaves the frame open.
        assert [(list(f.bits), f.end) for f in m.decode_stream(frame_half_bits(PREAMBLE_SFD) + [1, 1])] == [([], "eop")]
        frames = m.decode_stream(frame_half_bits(PREAMBLE_SFD + [1, 0, 1])[:-1])
        assert [(list(f.bits), f.end) for f in frames] == [([1, 0], "open")]
        with pytest.raises(ValueError):
            m.decode_stream([0, 1], min_preamble_bits=0)


def tx_runs(steps, pick):
    runs = []
    for index, step in enumerate(steps):
        if pick(step):
            if runs and index == runs[-1][1] + 1:
                runs[-1][1] = index
            else:
                runs.append([index, index])
    return runs


class TestTransmitter:
    """A small configuration: four cells per link pulse period, a cut-off of
    800 cycles (a frame of preamble and up to 16 payload bits stays whole)
    and a release of 30 cycles."""

    SMALL = m.Params(nlp_period_ns=400, link_fail_ns=10_000, jabber_cutoff_ns=8_000, jabber_release_ns=300,
                     nlp_detect_min_ns=50, nlp_detect_max_ns=200, nlp_quiet_ns=500)

    def test_idle_sends_a_pulse_every_four_cells_starting_one_period_after_reset(self):
        steps = m.transmit([(0, 0)] * 100, self.SMALL)
        assert len(steps) == 100
        assert tx_runs(steps, lambda s: s.en) == [[40, 49], [80, 89]]
        assert all(step == m.TxStep(1, 1, 0) for step in steps[40:50])
        assert all(step == m.IDLE for step in steps[:40] + steps[50:80])

    def test_a_frame_offered_off_the_grid_starts_at_the_next_boundary(self):
        drive = [(0, 0)] * 100
        for cycle in range(23, 100):
            drive[cycle] = (1, 0)
        steps = m.transmit(drive, self.SMALL)
        assert [steps[i].level for i in range(23, 30)] == [0] * 7              # not before the boundary at 30
        assert [steps[i].level for i in range(30, 40)] == [0] * 5 + [1] * 5     # preamble bit 0, a 1: low then high
        assert [steps[i].level for i in range(40, 50)] == [1] * 5 + [0] * 5     # preamble bit 1, a 0: high then low
        assert [steps[i].level for i in range(90, 100)] == [0] * 5 + [1] * 5    # preamble bit 6, a 1
        assert all(step.en == 1 for step in steps[30:])

    def test_the_frame_ends_with_250_ns_of_high_and_the_pulses_restart_a_period_later(self):
        drive = [(0, 0)] * 10 + [(1, 0)] * 660          # offered at cycle 10, a boundary, held through both payload bits
        drive[650] = (1, 1)                             # payload bits are sampled after the preamble: cycle 650 and 660
        drive[660] = (1, 0)
        drive += [(0, 0)] * 80
        steps = m.transmit(drive, self.SMALL)
        assert [steps[i].level for i in range(620, 630)] == [1] * 5 + [0] * 5   # bit 61, the last alternating 0
        assert [steps[i].level for i in range(630, 640)] == [0] * 5 + [1] * 5   # bit 62, the SFD's first 1
        assert [steps[i].level for i in range(650, 660)] == [0] * 5 + [1] * 5   # payload 1
        assert [steps[i].level for i in range(660, 670)] == [1] * 5 + [0] * 5   # payload 0
        assert all(steps[i] == m.TxStep(1, 1, 0) for i in range(670, 695))      # 250 ns of high
        assert steps[695] == m.IDLE
        assert tx_runs(steps, lambda s: s.en) == [[10, 694], [730, 739]]        # pulses restart at cell 69 + 4

    def test_jabber_cuts_a_frame_off_and_holds_the_flag_for_the_release_time(self):
        drive = [(0, 0)] * 10 + [(1, 0)] * 1000         # offered at cycle 10, held for 1000 cycles
        drive += [(0, 0)] * 200
        steps = m.transmit(drive, self.SMALL)
        assert tx_runs(steps, lambda s: s.jabber) == [[810, 1038]]   # 800 cycles after the start; 30 after the last request
        assert all(step == m.TxStep(0, 0, 1) for step in steps[810:1039])
        # On the line from its first cycle, at the low first half of the first preamble 1.
        assert steps[10] == m.TxStep(0, 1, 0) and steps[809].en == 1
        assert tx_runs(steps, lambda s: s.en)[1] == [1070, 1079]     # pulses resume one period after the release's cell 103

    def test_a_request_during_the_release_restarts_it(self):
        drive = [(0, 0)] * 10 + [(1, 0)] * 1000         # cut off at 810
        drive += [(0, 0)] * 20                          # 20 cycles of the 30-cycle release...
        drive += [(1, 0)] * 20                          # ...then a request, which is not sent
        drive += [(0, 0)] * 200
        steps = m.transmit(drive, self.SMALL)
        assert tx_runs(steps, lambda s: s.jabber) == [[810, 1078]]   # 30 cycles after cycle 1049, the last request
        assert not any(step.en for step in steps[810:1110])
        assert tx_runs(steps, lambda s: s.en)[1] == [1110, 1119]     # pulses resume at cell 107 + 4

    def test_a_whole_frame_goes_out_after_a_release(self):
        drive = [(0, 0)] * 10 + [(1, 0)] * 900          # cut off at 810, released at 939
        drive += [(0, 0)] * 40                          # the release completes at 939
        drive += [(1, 0)] * 180                         # offered at cycle 950: the preamble, then tx_valid drops
        drive += [(0, 0)] * 800
        steps = m.transmit(drive, self.SMALL)
        assert tx_runs(steps, lambda s: s.jabber) == [[810, 938]]
        assert all(step.en == 1 for step in steps[950:1615]) and steps[1615] == m.IDLE
        assert tx_runs(steps, lambda s: s.en)[1:3] == [[950, 1614], [1650, 1659]]
        with pytest.raises(ValueError):
            m.transmit([(2, 0)], self.SMALL)


class TestLink:
    def test_the_link_comes_up_at_the_seventh_pulse_and_falls_one_failure_time_later(self):
        p = m.Params(link_fail_ns=1_000)
        pulses = [100, 200, 300, 400, 500, 600, 700]
        assert m.link_timeline(pulses[:6], [], [], 1_500, p) == []
        assert m.link_timeline(pulses, [], [], 1_500, p) == [(700, 1), (701 + 100, 0)]

    def test_a_frame_brings_the_link_up_at_its_sfd_and_the_carrier_holds_it(self):
        p = m.Params(link_fail_ns=1_000)
        assert m.link_timeline([], [50], range(50, 400), 1_500, p) == [(50, 1), (500, 0)]

    def test_the_pulse_count_restarts_after_a_loss(self):
        p = m.Params(link_fail_ns=1_000)
        pulses = [10, 20, 30, 40, 50, 60, 70, 2_000, 2_100, 2_200, 2_300, 2_400, 2_500, 2_600]
        assert m.link_timeline(pulses, [], [], 3_000, p) == [(70, 1), (171, 0), (2_600, 1), (2_701, 0)]

    def test_the_carrier_holds_the_link_until_one_failure_time_after_it(self):
        p = m.Params(link_fail_ns=1_000)
        assert m.link_timeline([], [50], range(50, 801), 1_000, p) == [(50, 1), (901, 0)]


class TestModelIsPlain:
    def test_the_model_needs_nothing_beyond_the_standard_library(self):
        source = Path(m.__file__).read_text()
        imports = {line.strip() for line in source.splitlines() if line.startswith(("import ", "from "))}
        assert imports == {"from __future__ import annotations", "from dataclasses import dataclass", "from typing import NamedTuple"}
