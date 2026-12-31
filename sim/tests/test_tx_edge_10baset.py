"""Hermetic tests for the row 15 edge and jitter bench (issue #133): the
grader of ``sim/measure/tx_waveform.py`` (``stream_edges``, the grid fit,
``measure_frame_timing`` / ``measure_pulse_timing`` and their grade), the
encoder stimulus of ``sim/tx-edge-10baset/stimulus.py`` and the campaign's
record. No PDK, no ngspice; the tests that run the encoder need Icarus and
skip, with the reason, without it.

Every grading test runs a passing synthetic waveform and a planted negative
control, and checks that the failure names what was planted.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import types
from pathlib import Path

import pytest

from _synthetic import render
from measure import tx_waveform as tw

SIM = Path(__file__).resolve().parents[1]
HOME = SIM / "tx-edge-10baset"
for entry in (HOME,):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import stimulus as st  # noqa: E402

_gb_spec = importlib.util.spec_from_file_location("tx_edge_gen_benches_test", HOME / "gen_benches.py")
gb = importlib.util.module_from_spec(_gb_spec)
_gb_spec.loader.exec_module(gb)

NS = 1e-9
A = 2.5
HB = 50 * NS
IVERILOG = shutil.which("iverilog") and shutil.which("vvp")


def needs_iverilog(test):
    """A test that runs the encoder in Icarus: marked ``iverilog``, the
    selection the CI job with Icarus runs (tools/run_cocotb_ci.py, where a
    skip is a failure), and skipped, with the reason, where Icarus is
    missing. The unit-test job has no Icarus and skips it."""
    test = pytest.mark.skipif(not IVERILOG, reason="needs Icarus (iverilog, vvp) to run the encoder")(test)
    return pytest.mark.iverilog(test)


# ---------------------------------------------------------------------------
# synthetic frames and pulses
# ---------------------------------------------------------------------------

def frame(levels, *, enter=500 * NS, ramp=10 * NS, idle_ramp=6 * NS, tail=1e-6, period=HB, delays=None):
    """``(t, v, schedule)`` of a two-level frame with idle at 0 V around it.

    ``levels`` are the half bits' (+1 / -1) at ``A`` volts; the frame is
    entered at ``enter`` by a ramp of ``idle_ramp`` centred on it, every
    change of level is a ramp of ``ramp`` centred on its half-bit boundary
    (``period`` apart, so the 50 % crossing is the boundary and the 10 %-90 %
    time ``0.8 * ramp``), the line is released ``idle_ramp`` centred on the
    end. ``delays`` maps a half-bit index to a delay of its boundary's ramp.
    The schedule is the stimulus's ``(launch time, kind)`` list."""
    delays = delays or {}
    bounds = [enter + k * period + delays.get(k, 0.0) for k in range(len(levels) + 1)]
    points = [(0.0, 0.0), (enter - idle_ramp / 2, 0.0), (enter + idle_ramp / 2, levels[0] * A)]
    for k in range(1, len(levels)):
        if levels[k] != levels[k - 1]:
            points += [(bounds[k] - ramp / 2, levels[k - 1] * A), (bounds[k] + ramp / 2, levels[k] * A)]
    points += [(bounds[-1] - idle_ramp / 2, levels[-1] * A), (bounds[-1] + idle_ramp / 2, 0.0), (bounds[-1] + tail, 0.0)]
    t, v = render(points, 0.5 * NS)
    # The schedule is the nominal grid: 50 ns half bits from the launch,
    # whatever clock the waveform was drawn on.
    nominal = [enter + k * HB for k in range(len(levels) + 1)]
    schedule = [(nominal[0], "enter")] + [(nominal[k], "data") for k in range(1, len(levels)) if levels[k] != levels[k - 1]]
    schedule.append((nominal[-1], "leave"))
    return t, v, schedule


def manchester(bits):
    out = []
    for bit in bits:
        out += [-1, 1] if bit else [1, -1]
    return out


PRBS = [((k * 7 + 3) % 11) < 5 for k in range(60)]   # a mixed pattern: 50 and 100 ns plateaus
LEVELS = manchester([1, 0] * 12 + [1, 1] + PRBS) + [1] * 5


def measure(t, v, schedule, limits=None, levels=None):
    return tw.measure_frame_timing(t, v, limits or tw.LimitsTiming.load(), schedule, levels=levels)


def grade(m, limits=None):
    return tw.grade_10baset_timing(m, limits or tw.LimitsTiming.load())


# ---------------------------------------------------------------------------
# the grader: edges of a stream with idle
# ---------------------------------------------------------------------------

class TestStreamEdges:
    def test_a_frame_is_enter_data_and_leave_edges(self):
        t, v, schedule = frame(LEVELS)
        bursts = tw.stream_edges(t, v, levels=[-A, A], min_idle=150 * NS)
        (burst,) = bursts
        kinds = [edge.kind for edge in burst]
        assert kinds[0] == "enter" and kinds[-1] == "leave"
        assert kinds.count("data") == sum(1 for a, b in zip(LEVELS, LEVELS[1:]) if a != b)
        enter, leave = burst[0], burst[-1]
        # The enter edge is idle to the negative level (the first preamble bit is a 1, low then high).
        assert enter.falling and enter.edge.v_from == 0.0 and enter.edge.v_to == -A
        assert enter.edge.t_mid == pytest.approx(500 * NS) and enter.duration == pytest.approx(0.8 * 6 * NS)
        assert leave.falling and leave.edge.t_mid == pytest.approx(schedule[-1][0])
        for edge, (when, kind) in zip(burst[1:-1], schedule[1:-1], strict=True):
            assert kind == "data" and edge.edge.t_mid == pytest.approx(when) and edge.duration == pytest.approx(8 * NS)
            assert edge.edge.v_from in (-A, A) and edge.edge.v_to == -edge.edge.v_from

    def test_rising_and_falling_speak_of_the_mdi_voltage(self):
        t, v, _ = frame(LEVELS)
        burst = tw.stream_edges(t, v, levels=[-A, A])[0]
        data = burst[1:-1]
        assert data[0].rising and data[0].edge.v_from == -A and data[0].edge.v_to == A
        assert data[1].falling

    def test_two_bursts_between_idles_are_told_apart(self):
        t, v, _ = frame([-1, 1, -1])
        t2, v2, _ = frame([-1, 1, -1], enter=2_500 * NS)
        both = tw.stream_edges(t + t2[1:], v + v2[1:], levels=[-A, A])
        assert [[e.kind for e in b][:2] for b in both] == [["enter", "data"], ["enter", "data"]]

    def test_a_burst_touching_a_trace_end_has_no_edge_on_that_side(self):
        t, v, _ = frame(LEVELS)
        cut = [x for x in t if x < 1_200 * NS]
        vc = v[:len(cut)]
        (burst,) = tw.stream_edges(cut, vc, levels=[-A, A])
        assert [e.kind for e in burst][0] == "enter" and [e.kind for e in burst][-1] == "data"

    def test_a_flat_idle_trace_has_no_burst(self):
        t = [k * 0.5 * NS for k in range(4000)]
        assert tw.stream_edges(t, [0.0] * len(t), levels=[-A, A]) == []

    def test_bad_levels_and_fractions_are_refused(self):
        t, v, _ = frame(LEVELS)
        with pytest.raises(tw.WaveformError, match="top above bottom"):
            tw.stream_edges(t, v, levels=[A, -A])
        with pytest.raises(tw.WaveformError, match="band"):
            tw.stream_edges(t, v, levels=[-A, A], band=0.0)
        with pytest.raises(tw.WaveformError, match="low_pct"):
            tw.stream_edges(t, v, levels=[-A, A], low_pct=0.9, high_pct=0.1)


# ---------------------------------------------------------------------------
# the grader: the grid fit and the jitter
# ---------------------------------------------------------------------------

class TestGridFit:
    def test_the_fit_removes_a_frequency_offset_and_keeps_the_jitter(self):
        # A 100 ppm clock: every half bit 50.005 ns, two crossings moved.
        delays = {5: 0.3 * NS, 17: -0.2 * NS}
        t, v, schedule = frame(LEVELS, period=HB * 1.0001, delays=delays)
        m = measure(t, v, schedule)
        assert m.fit is not None and m.fit.n == sum(1 for a, b in zip(LEVELS, LEVELS[1:]) if a != b)
        assert m.fit.period == pytest.approx(HB * 1.0001, abs=0.2e-3 * NS)
        assert m.fit.period_err_ppm == pytest.approx(100, abs=4)
        assert m.fit.jitter_pp == pytest.approx(0.5 * NS, abs=0.05 * NS)
        # With the period held at 50 ns the frequency offset stays: the
        # residuals ramp over the frame and the spread is far larger.
        assert m.centred.jitter_pp > 0.9 * NS
        assert m.centred.period == pytest.approx(HB) and m.centred.period_err_ppm == 0

    def test_a_line_through_two_points_needs_two_half_bits(self):
        with pytest.raises(tw.WaveformError, match="at least two"):
            tw.fit_grid([1.0], [0], HB)
        with pytest.raises(tw.WaveformError, match="as many times as indices"):
            tw.fit_grid([1.0, 2.0], [0], HB)
        with pytest.raises(tw.WaveformError, match="two half-bits"):
            tw.fit_grid([1.0, 2.0], [3, 3], HB)
        with pytest.raises(tw.WaveformError, match="at least one"):
            tw.centre_grid([], [], HB)

    def test_the_ideal_frame_has_no_jitter_and_no_offset(self):
        t, v, schedule = frame(LEVELS)
        m = measure(t, v, schedule)
        assert m.fit.jitter_pp < 1e-12 and m.centred.jitter_pp < 1e-12
        assert abs(m.fit.period_err_ppm) < 1e-6
        # The pattern's fixed delay is the ramps' 50 % points: none for a ramp centred on its boundary.
        assert m.fit.t0 == pytest.approx(500 * NS)


class TestFrameGrade:
    def test_an_ideal_frame_passes_and_reports_each_edge_class(self):
        t, v, schedule = frame(LEVELS)
        verdict = grade(measure(t, v, schedule))
        assert verdict.passed, verdict.failures
        m = verdict.metrics
        assert m.frame is not None and m.n_scheduled == len(schedule) - 2
        e = verdict.as_dict()["metrics"]["edges"]
        assert e["data"]["n"] == m.n_scheduled and e["data"]["rise_max_s"] == pytest.approx(8 * NS)
        assert e["enter"]["n_fall"] == 1 and e["enter"]["fall_max_s"] == pytest.approx(4.8 * NS)
        assert e["leave"]["n_fall"] == 1
        assert m.enter_skew == pytest.approx(0.0) and m.leave_skew == pytest.approx(0.0)
        assert max(abs(s) for s in m.skew) < 1e-12

    def test_a_six_nanosecond_shift_on_the_rising_edges_is_a_jitter_miss(self):
        """The record's control, at the grader: the rising crossings moved
        6 ns late, the falling ones untouched."""
        t, v, schedule = frame(LEVELS)
        base = measure(t, v, schedule)
        rising = [k for k in range(1, len(LEVELS)) if LEVELS[k] > LEVELS[k - 1]]
        t6, v6, _ = frame(LEVELS, delays={k: 6 * NS for k in rising})
        shifted = measure(t6, v6, schedule)
        verdict = grade(shifted)
        assert not verdict.passed
        assert [f for f in verdict.failures if "jitter" in f] and not [f for f in verdict.failures if "time" in f]
        assert shifted.fit.jitter_pp - base.fit.jitter_pp == pytest.approx(6 * NS, abs=0.05 * NS)
        # The fitted line splits the shift between the two edge types.
        assert shifted.fit.rise_mean - shifted.fit.fall_mean == pytest.approx(6 * NS, abs=0.05 * NS)
        assert shifted.fit.rise_mean > 0 > shifted.fit.fall_mean

    def test_a_slow_data_edge_fails_the_rise_bound_and_names_it(self):
        # A 32 ns linear ramp is 25.6 ns between 10 % and 90 %.
        t, v, schedule = frame(LEVELS, ramp=32 * NS)
        verdict = grade(measure(t, v, schedule))
        assert not verdict.passed
        assert verdict.failures and all(f.startswith("row 15: data rise time 25.6 ns") or f.startswith("row 15: data fall time 25.6 ns")
                                        for f in verdict.failures)

    def test_a_slow_idle_edge_fails_too(self):
        t, v, schedule = frame(LEVELS, idle_ramp=40 * NS)
        failures = grade(measure(t, v, schedule)).failures
        assert any(f.startswith("row 15: enter fall time 32 ns") for f in failures)
        assert any(f.startswith("row 15: leave fall time 32 ns") for f in failures)

    def test_a_trace_with_another_number_of_crossings_is_refused(self):
        t, v, schedule = frame(LEVELS)
        short = measure(t, v, schedule[:-2] + [schedule[-1]])
        assert short.fit is None
        failures = grade(short).failures
        assert failures == [f"row 15: {short.n_scheduled + 1} data crossing(s) in the trace, {short.n_scheduled} in the schedule"]

    def test_a_crossing_far_from_its_nominal_time_is_refused(self):
        t, v, schedule = frame(LEVELS, delays={3: 20 * NS})
        verdict = grade(measure(t, v, schedule))
        assert not verdict.passed
        assert any("is 20 ns from its nominal time" in f for f in verdict.failures)

    def test_a_frame_not_bounded_by_idle_on_both_sides_fails(self):
        t, v, schedule = frame(LEVELS)
        cut = [x for x in t if x < 1_400 * NS]
        verdict = grade(measure(cut, v[:len(cut)], schedule))
        assert not verdict.passed and any("not bounded by idle on both sides" in f for f in verdict.failures)
        idle = [0.0] * len(t)
        verdict = grade(measure(t, idle, schedule))
        assert not verdict.passed and any("no burst with data edges" in f for f in verdict.failures)

    def test_too_few_crossings_is_not_graded(self):
        t, v, schedule = frame([-1, 1, 1, 1, 1])
        failures = grade(measure(t, v, schedule)).failures
        assert any("only 1 data crossing(s), at least 2 expected" in f for f in failures)

    def test_a_schedule_off_the_half_bit_grid_is_refused(self):
        t, v, schedule = frame(LEVELS)
        with pytest.raises(tw.WaveformError, match="not on the half-bit grid"):
            measure(t, v, [(when + 7 * NS if kind == "data" else when, kind) for when, kind in schedule])


# ---------------------------------------------------------------------------
# the grader: link pulses
# ---------------------------------------------------------------------------

def pulses(n=2, *, ramp=8 * NS, idle_ramp=6 * NS, spacing=1_790 * NS):
    """A trace of ``n`` positive 100 ns link pulses from idle, the first at 500 ns."""
    points, t_end = [(0.0, 0.0)], 500 * NS
    for k in range(n):
        start = 500 * NS + k * spacing
        points += [(start - ramp / 2, 0.0), (start + ramp / 2, A),
                   (start + 100 * NS - idle_ramp / 2, A), (start + 100 * NS + idle_ramp / 2, 0.0)]
        t_end = start + 100 * NS + 1e-6
    points.append((t_end, 0.0))
    return render(points, 0.5 * NS)


class TestPulseGrade:
    def test_a_link_pulse_is_its_entry_its_width_and_its_two_edges(self):
        t, v = pulses(1)
        m = tw.measure_pulse_timing(t, v, tw.LimitsTiming.load(), levels=[-A, A])
        (pulse,) = m.pulses
        assert pulse.t_enter == pytest.approx(500 * NS) and pulse.t_leave == pytest.approx(600 * NS)
        assert pulse.width == pytest.approx(100 * NS)
        assert pulse.enter_s == pytest.approx(6.4 * NS) and pulse.leave_s == pytest.approx(4.8 * NS)
        assert pulse.peak == pytest.approx(A) and pulse.level == pytest.approx(A)
        assert [[e.kind for e in b] for b in m.bursts] == [["enter", "leave"]]

    def test_two_pulses_are_two_and_the_trace_passes_when_two_are_expected(self):
        t, v = pulses(2)
        limits = tw.LimitsTiming.from_dict({**json.loads(tw.DEFAULT_TIMING_LIMITS_PATH.read_text()), "min_pulses": 2})
        verdict = tw.grade_10baset_timing(tw.measure_pulse_timing(t, v, limits, levels=[-A, A]), limits)
        assert verdict.passed, verdict.failures
        assert [p.t_enter for p in verdict.metrics.pulses] == pytest.approx([500 * NS, 2290 * NS])

    def test_a_missing_pulse_fails_as_not_scored(self):
        t, v = pulses(1)
        limits = tw.LimitsTiming.from_dict({**json.loads(tw.DEFAULT_TIMING_LIMITS_PATH.read_text()), "min_pulses": 2})
        verdict = tw.grade_10baset_timing(tw.measure_pulse_timing(t, v, limits, levels=[-A, A]), limits)
        assert verdict.failures == ["row 15: only 1 link pulse(s) scored, at least 2 expected (missing, merged, or not bounded by idle)"]

    def test_a_pulse_with_a_slow_edge_fails_the_edge_bound(self):
        t, v = pulses(1, ramp=40 * NS)
        verdict = tw.grade_10baset_timing(tw.measure_pulse_timing(t, v, tw.LimitsTiming.load(), levels=[-A, A]), tw.LimitsTiming.load())
        # The ramp runs 480 to 520 ns; its 10 % point is 484 ns.
        assert verdict.failures == ["row 15: link pulse enter rise time 32 ns at t=484 ns outside [0 ns, 25 ns]"]

    def test_a_pulse_trace_has_no_frame_and_no_fit(self):
        t, v = pulses(2)
        m = tw.measure_pulse_timing(t, v, tw.LimitsTiming.load(), levels=[-A, A])
        assert m.frame is None and m.fit is None and m.n_scheduled == 0


# ---------------------------------------------------------------------------
# the grader: the limits file
# ---------------------------------------------------------------------------

def test_the_committed_limits_restate_row_15():
    limits = tw.LimitsTiming.load()
    assert limits.row == 15 and limits.status == "proposed"
    assert limits.rise_max_s == 25e-9 and limits.fall_max_s == 25e-9 and limits.jitter_max_s == 5e-9
    assert limits.halfbit_s == 50e-9 and limits.pulse_s == 100e-9 and limits.min_pulses == 0
    assert limits.idle_s == 150e-9 and limits.skew_s == 12.5e-9
    assert limits.low_pct == 0.1 and limits.high_pct == 0.9 and limits.band == 0.1


def test_limits_timing_rejects_bad_files(tmp_path):
    good = json.loads(tw.DEFAULT_TIMING_LIMITS_PATH.read_text())
    for bad, message in (
        ({**good, "jitter_s": -1e-9}, "jitter_s"),
        ({**good, "jitter_s": "5e-9"}, "jitter_s"),
        ({**good, "rise_s": -1e-9}, "rise_s"),
        ({**good, "min_crossings": 1}, "min_crossings"),
        ({**good, "min_pulses": -1}, "min_pulses"),
        ({**good, "row": 0}, "row"),
        ({**good, "status": " "}, "status"),
        ({**good, "max_skew_s": -1}, "max_skew_s"),
        ({**good, "edge": {"low_pct": 0.9, "high_pct": 0.1, "band": 0.1}}, "low_pct"),
        ({**good, "edge": {"low_pct": 0.1, "high_pct": 0.9, "band": 0.0}}, "band"),
        ({k: v for k, v in good.items() if k != "halfbit_s"}, "halfbit_s"),
    ):
        with pytest.raises(tw.WaveformError, match=message):
            tw.LimitsTiming.from_dict(bad)
    with pytest.raises(tw.WaveformError, match="JSON object"):
        tw.LimitsTiming.from_dict([])
    with pytest.raises(tw.WaveformError, match="cannot be read"):
        tw.LimitsTiming.load(tmp_path / "none.json")
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(tw.WaveformError, match="not valid JSON"):
        tw.LimitsTiming.load(tmp_path / "bad.json")
    # The idle and the skew defaults follow the file where it sets them.
    custom = tw.LimitsTiming.from_dict({**good, "min_idle_s": 300e-9, "max_skew_s": 5e-9})
    assert custom.idle_s == 300e-9 and custom.skew_s == 5e-9


# ---------------------------------------------------------------------------
# the stimulus: the committed fragments are the encoder's output
# ---------------------------------------------------------------------------

FRAGMENTS = {name: SIM / f"tx-edge-{name}" / "testbench" / f"tx_edge_{name}.spice" for name in (*st.PATTERNS, "link")}


def _flip_polarity(text: str) -> str:
    lines = text.splitlines()
    pon = next(line for line in lines if line.startswith("Vpon "))
    non = next(line for line in lines if line.startswith("Vnon "))
    return "\n".join(non.replace("Vnon non", "Vpon pon") if line.startswith("Vpon ") else
                     pon.replace("Vpon pon", "Vnon non") if line.startswith("Vnon ") else line for line in lines) + "\n"


def _reverse_order(text: str) -> str:
    """The other Manchester order, a 1 as + then -: the encoder's stream with every data half bit flipped."""
    steps = st.parse_fragment(text)
    steps = [(t, 1 - level, en) for t, level, en in steps]
    pon, non = st.sources(steps)
    lines = [st.pwl("Vpon", "pon", pon) if line.startswith("Vpon ") else st.pwl("Vnon", "non", non) if line.startswith("Vnon ") else line
             for line in text.splitlines()]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("pattern", st.PATTERNS)
def test_the_committed_frame_is_the_golden_model_in_ieee_order(pattern):
    """The half bits the deck drives are the golden model's for the payload:
    a 1 is low then high, the preamble alternating from 1, the SFD's two ones,
    the start-of-idle's five highs; a polarity swap or the other order is not."""
    text = FRAGMENTS[pattern].read_text()
    assert st.problems(text, pattern) == []
    levels = st.frame_halfbits(st.parse_fragment(text))
    bits = st.payload(pattern)
    assert len(bits) == 1024 and len(levels) == 64 * 2 + 2048 + 5
    assert levels == st.halfbits(bits)
    assert levels[:4] == [0, 1, 1, 0]        # the first preamble bit is a 1: low then high
    assert levels[124:128] == [0, 1, 0, 1]   # the SFD's 1, 1
    assert levels[-5:] == [1] * 5            # the start-of-idle
    assert st.problems(_flip_polarity(text), pattern) and st.problems(_reverse_order(text), pattern)
    # The two selects are complementary while enabled and both low at idle;
    # the positive MDI level is the non side.
    pon, non = st.sources(st.parse_fragment(text))
    assert all(not (p == 1 and n == 1) for p, n in _together(pon, non)) and non[0][1] == 1 and pon[0][1] == 1


def _together(pon, non):
    """``(pon, non)`` per change time, both sources sampled at the same instants."""
    times = sorted({t for t, _ in pon} | {t for t, _ in non})
    p = n = 0
    out = []
    for when in times:
        p = dict(pon).get(when, p)
        n = dict(non).get(when, n)
        out.append((p, n))
    return out


def test_the_payloads_are_the_rows_four_patterns_of_1024_bits():
    assert [len(st.payload(p)) for p in st.PATTERNS] == [1024] * 4
    assert set(st.payload("zero")) == {0} and set(st.payload("one")) == {1}
    assert st.payload("alt") == [k % 2 for k in range(1024)]
    prbs = st.payload("prbs")
    assert 0.4 < sum(prbs) / 1024 < 0.6 and prbs == st.payload("prbs")
    with pytest.raises(ValueError):
        st.payload("nope")


def test_the_link_fragment_drives_a_fast_then_a_normal_link_pulse_of_100_ns():
    text = FRAGMENTS["link"].read_text()
    assert st.problems(text, "link") == []
    steps = st.parse_fragment(text)
    assert [(t, level, en) for t, level, en in steps] == [(500, 1, 1), (600, 0, 0), (2290, 1, 1), (2390, 0, 0)]
    assert st.problems(_flip_polarity(text), "link")


def test_the_edges_of_a_frame_are_its_enter_its_data_crossings_and_its_leave():
    steps = st.parse_fragment(FRAGMENTS["prbs"].read_text())
    edges = st.edges(steps)
    assert edges[0] == (500, "enter") and edges[-1] == (109_550, "leave")
    data = [t for t, kind in edges if kind == "data"]
    assert all((t - 500) % 50 == 0 for t in data) and data[0] == 550
    assert sum(1 for t, k in edges if k == "data") == len(steps) - 2


def test_pwl_times_are_written_exactly_above_100_us():
    line = st.pwl("Vnon", "non", [(110_230.0, 1), (110_280.0, 0)])
    assert "110229.5n 0 110230.5n {vdd_val} 110279.5n {vdd_val} 110280.5n 0" in line


def test_sources_delay_the_rising_edges_only():
    steps = [(500, 0, 1), (550, 1, 1), (600, 0, 1), (650, 1, 1), (700, 0, 0)]
    pon, non = st.sources(steps, rise_delay_ns=6.0)
    assert pon == [(500.0, 1), (556.0, 0), (600.0, 1), (656.0, 0)]
    assert non == [(556.0, 1), (600.0, 0), (656.0, 1), (700.0, 0)]   # the release (+A to idle) is a fall: not delayed
    # A frame ending on a 0 releases from the negative level: a rising MDI edge, delayed.
    pon, non = st.sources([(500, 0, 1), (550, 1, 1), (600, 0, 1), (650, 0, 0)], rise_delay_ns=6.0)
    assert pon[-1] == (656.0, 0) and non[-1] == (600.0, 0)


def test_frame_halfbits_refuses_a_stream_not_on_half_bits():
    with pytest.raises(ValueError, match="half-bit boundary"):
        st.frame_halfbits([(500, 0, 1), (555, 1, 1), (600, 0, 0)])
    with pytest.raises(ValueError, match="never enables"):
        st.frame_halfbits([])


@needs_iverilog
@pytest.mark.parametrize("pattern", st.PATTERNS)
def test_the_rtl_encodes_the_payload_as_the_committed_fragment_drives_it(tmp_path, pattern):
    """The RTL's own output, run now, is what the committed PWL holds and
    what the golden model says; the committed fragment parses back to it."""
    steps = st.encode_frame(st.payload(pattern), tmp_path)
    assert st.frame_halfbits(steps) == st.halfbits(st.payload(pattern))
    # The bench shifts the frame to start at gen_benches.T_START.
    shift = int(gb.T_START) - steps[0][0]
    assert st.parse_fragment(FRAGMENTS[pattern].read_text()) == [(t + shift, level, en) for t, level, en in steps]
    assert steps[0][1:] == (0, 1) and steps[1][1:] == (1, 1)   # enabled at the negative level, then the first 1's high half


@needs_iverilog
def test_the_rtls_send_a_fast_and_a_normal_link_pulse_of_100_ns(tmp_path):
    steps = st.encode_link(tmp_path)
    assert [(t, level, en) for t, level, en in steps] == [(240, 1, 1), (340, 0, 0), (2030, 1, 1), (2130, 0, 0)]
    shift = int(gb.T_START) - steps[0][0]
    assert st.parse_fragment(FRAGMENTS["link"].read_text()) == [(t + shift, level, en) for t, level, en in steps]


@needs_iverilog
def test_encoder_tb_refuses_a_bad_mode_or_payload(tmp_path):
    vvp = st.build(tmp_path)
    with pytest.raises(Exception):
        st.run(vvp, "mode=nope", cycles=5)
    (tmp_path / "short.txt").write_text("1\n")
    cycles = st.frame_cycles(2)   # enough for a whole frame of the unread payload
    for name in ("nonexistent", "short.txt"):
        with pytest.raises(RuntimeError, match=rf"payload bit \d not loaded from \+payload=.*{name}"):
            st.run(vvp, "mode=frame", f"payload={tmp_path / name}", "bits=2", cycles=cycles)


@needs_iverilog
def test_the_encoder_reads_a_payload_from_a_path_longer_than_128_bytes(tmp_path):
    directory = tmp_path / ("p" * 100) / ("q" * 100)
    bits = [1, 0, 1, 1]
    steps = st.encode_frame(bits, directory)
    assert len(str(directory / "payload.txt").encode()) > 128
    assert st.frame_halfbits(steps) == st.halfbits(bits)


# ---------------------------------------------------------------------------
# the benches and the campaign
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bench", ["tx-edge-zero", "tx-edge-one", "tx-edge-alt", "tx-edge-prbs", "tx-edge-link"])
def test_benches_define_mdi_before_measuring_it(bench):
    """ngspice exits 0 when ``meas`` names an undefined vector, so a bench that
    forgets the ``let`` yields no measurements and still "passes"."""
    path = SIM / bench / "testbench" / "tb.json"
    analyses = json.loads(path.read_text())["analyses"]
    uses = [i for i, line in enumerate(analyses) if "v(mdi)" in line]
    defines = [i for i, line in enumerate(analyses) if line.startswith("let mdi =")]
    assert uses and defines and defines[0] < uses[0]
    assert analyses[-1] == "wrdata mdi.txt mdi"


def test_every_bench_runs_whole_frames_with_the_step_it_names():
    for bench, experiment in (("zero", "tx-edge-zero"), ("one", "tx-edge-one"), ("alt", "tx-edge-alt"), ("prbs", "tx-edge-prbs")):
        tran = json.loads((SIM / experiment / "testbench" / "tb.json").read_text())["analyses"][0].split()
        assert tran[0] == "tran" and tran[3] == "0" and tran[1] == tran[4] == "0.5n"
        assert float(tran[2].rstrip("n")) == 110_550     # 500 + 109 050 + 1 000: the whole frame and 1 us of idle
    tran = json.loads((SIM / "tx-edge-link" / "testbench" / "tb.json").read_text())["analyses"][0].split()
    assert float(tran[2].rstrip("n")) == 3_390


def _campaign(monkeypatch, tmp_path):
    path = HOME / "campaign.py"
    spec = importlib.util.spec_from_file_location("tx_edge_campaign", path)
    campaign = importlib.util.module_from_spec(spec)
    monkeypatch.setenv("GF180_PDK_PATH", str(tmp_path))  # never read: no PDK here
    spec.loader.exec_module(campaign)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path)
    monkeypatch.setattr(campaign, "BUILD", tmp_path / "build")
    monkeypatch.setattr(campaign, "STAGE", campaign.BUILD / "stage")
    monkeypatch.setattr(campaign, "OUT", campaign.BUILD / "fleet")
    return campaign


def test_halved_step_halves_tstep_and_tmax_and_nothing_else(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    out = campaign.halved_step(["tran 0.5n 110550n 0 0.5n", "let mdi = v(mdi_p) - v(mdi_m)", "wrdata mdi.txt mdi"])
    assert out == ["tran 0.25n 110550n 0 0.25n", "let mdi = v(mdi_p) - v(mdi_m)", "wrdata mdi.txt mdi"]


def test_the_plan_covers_five_points_five_benches_the_control_and_the_half_step(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    units = campaign.plan()
    assert len(units) == 28 and len({u for u, *_ in units}) == 28
    assert [u for u, b, _, x in units if b == "link" and not x] == [f"edge_link_{campaign.point(p).corner_id}" for p in campaign.POINTS]
    assert [p.as_dict()["corner"] for u, b, p, x in units if not x][:5] == ["tt", "ff", "ss", "fs", "sf"]
    extras = {u: x for u, _, _, x in units if x}
    assert set(extras) == {"edge_prbs_tt_27c_3.30v_dt", "edge_link_tt_27c_3.30v_dt", "edge_prbs_tt_27c_3.30v_rise6"}
    assert extras["edge_prbs_tt_27c_3.30v_rise6"] == {"fault": "rise6", "baseline": "edge_prbs_tt_27c_3.30v"}
    points = {(p.corner.name, p.temp_c, p.vdd) for _, _, p, _ in units}
    assert points == {("tt", 27.0, 3.3), ("ff", -40.0, 3.63), ("ss", 125.0, 2.97), ("fs", 27.0, 3.3), ("sf", 27.0, 3.3)}
    assert campaign.CODES == {"tt": 30, "ff": 29, "fs": 30, "sf": 30, "ss": 31}
    # The codes are those of a trim record taken on the DUT the screen drives.
    assert campaign.trim_applies()


def test_trim_codes_carry_over_only_the_6v_resistor_rename(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    netlist = campaign.DUT.read_text()
    # Rb's terminals go above the rail: it must stay the 6.0 V-area resistor.
    assert [line.split()[4] for line in netlist.splitlines() if line.startswith("XRb ")] == ["ppolyf_u_1k_6p0"]
    changed = tmp_path / campaign.DUT.name
    changed.write_text(netlist.replace("r_length=4u", "r_length=5u"))
    monkeypatch.setattr(campaign, "DUT", changed)
    assert not campaign.trim_applies()


def test_stage_refuses_a_fragment_that_is_not_the_encoders_output(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda sim: types.SimpleNamespace(variant="gf180mcuD"))
    monkeypatch.setattr(campaign.gb, "pattern", lambda name: ([(500, 1, 1), (600, 0, 0)], [], 700.0))
    with pytest.raises(SystemExit, match="not the encoder's output"):
        campaign.stage()


@pytest.fixture
def link_campaign(monkeypatch, tmp_path):
    """Stage just the fs link-pulse deck without requiring a PDK or an RTL simulator."""
    c = _campaign(monkeypatch, tmp_path)
    pdk = c.pdk_mod.Pdk("gf180", tmp_path / "gf180mcuD", "gf180mcuD", "test", "models.lib")
    monkeypatch.setattr(c.pdk_mod, "find_pdk", lambda _: pdk)
    pt = c.point(("fs", 27.0, 3.3))
    unit = c.uid("link", pt)
    monkeypatch.setattr(c, "plan", lambda: [(unit, "link", pt, {})])
    monkeypatch.setattr(c.gb, "pattern", lambda bench: (st.parse_fragment(FRAGMENTS[bench].read_text()), [], 0))
    return c, unit


def completed_link(c, unit, source, *, keep_s=None):
    """Write the klt report and receipt for the files currently staged."""
    req = json.loads(c.stage().read_text())["decks"][0]
    deck = c.BUILD / req["deck"]
    files = ("transformer_ct.spice", "ref_network.spice", "tx_line_driver.spice", "tx_edge_link.spice")
    includes = {name: c.sha256_file(c.STAGE / name) for name in files}
    tree = (c.OUT if source == "fleet" else c.BUILD / f"local-{unit}") / unit
    tree.mkdir(parents=True, exist_ok=True)
    times, values = pulses(2)
    (tree / "mdi.txt").write_text("".join(f"{t} {v}\n" for t, v in zip(times, values, strict=True)
                                          if keep_s is None or t <= keep_s))
    (tree / c.batch.SCALARS).write_text("m_mdi_dis_pos = 0.001\n")
    result = {"id": unit, "status": "pass", "exit_code": 0, "timed_out": False, "deck_sha256": c.sha256_file(deck)}
    receipt = {"key": {"deck": deck.name, "deck_sha256": result["deck_sha256"], "includes": includes, "outputs": req["outputs"]},
               "result": result, "output_sha256": {name: c.sha256_file(tree / name) for name in req["outputs"]}}
    (tree / "unit.json").write_text(json.dumps(receipt))
    report = c.BUILD / "fleet-report.json" if source == "fleet" else tree.parent / "report.json"
    report.write_text(json.dumps({"units": [result]}))
    return tree


@pytest.mark.parametrize("source", ["local", "fleet"])
def test_row15_cannot_relabel_a_retained_trace_after_restaging(link_campaign, monkeypatch, source):
    c, unit = link_campaign
    monkeypatch.setitem(c.CODES, "fs", 40)
    completed_link(c, unit, source)
    limits = tw.LimitsTiming.load()
    good = c.load_units(limits)[unit]
    assert good["row15"]["passed"] and good["params"]["code10"] == 40
    assert good["includes"][c.DUT.name] == c.sha256_file(c.DUT)
    assert good["measurements"] == {"mdi_dis_pos": 0.001}

    monkeypatch.setitem(c.CODES, "fs", 30)
    c.stage()  # same ID, fragment and DUT; only the deck's code has changed
    stale = c.load_units(limits)[unit]
    assert stale["status"] == "ungraded" and "staged deck" in stale["ungraded"]
    assert "row15" not in stale and "measurements" not in stale

    c.collect()
    record = json.loads(next(c.RECORDS.glob("*.json")).read_text())
    assert record["status"] == "incomplete"
    assert record["units"][unit] == stale


def test_a_retained_fleet_trace_cannot_hide_a_current_local_debug_run(link_campaign, monkeypatch):
    c, unit = link_campaign
    monkeypatch.setitem(c.CODES, "fs", 40)
    completed_link(c, unit, "fleet")
    monkeypatch.setitem(c.CODES, "fs", 30)
    local = completed_link(c, unit, "local")
    res = c.load_units(tw.LimitsTiming.load())[unit]
    assert res["status"] == "local (pass)" and res["params"]["code10"] == 30
    assert res["row15"]["passed"] and (c.REPO / res["where"]).resolve() == local


@pytest.mark.parametrize("source", ["local", "fleet"])
def test_row15_leaves_a_successful_but_short_transient_ungraded(link_campaign, source):
    c, unit = link_campaign
    # Report, receipt and digests all say success; the trace holds one of the
    # two scheduled pulses.
    completed_link(c, unit, source, keep_s=1_000 * NS)
    res = c.load_units(tw.LimitsTiming.load())[unit]
    assert res["status"] == "ungraded" and "stopped at" in res["ungraded"] and "3390" in res["ungraded"]
    assert "row15" not in res
    c.collect()
    assert json.loads(next(c.RECORDS.glob("*.json")).read_text())["status"] == "incomplete"


@pytest.mark.parametrize("change", ["waveform", "dut", "report", "receipt"])
def test_row15_requires_executed_inputs_completion_and_output(link_campaign, change):
    c, unit = link_campaign
    tree = completed_link(c, unit, "fleet")
    if change == "waveform":
        with (tree / "mdi.txt").open("a") as stream:
            stream.write("\n")  # same numerical samples, different bytes
    elif change == "dut":
        with (c.STAGE / c.DUT.name).open("a") as stream:
            stream.write("* different DUT under the same include name\n")
    elif change == "report":
        (c.BUILD / "fleet-report.json").write_text(json.dumps({"units": [{"id": unit, "status": "error"}]}))
    else:
        (tree / "unit.json").unlink()
    res = c.load_units(tw.LimitsTiming.load())[unit]
    assert res["status"] == "ungraded" and "row15" not in res and "measurements" not in res


@needs_iverilog
def test_the_committed_fragments_are_what_the_encoders_output_is_now(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    for bench, experiment in campaign.gb.BENCHES.items():
        tb = campaign.tb_mod.load(campaign.SIM / experiment / "testbench")
        assert campaign.st.parse_fragment(tb.netlist.read_text()) == campaign.gb.pattern(bench)[0], bench


@needs_iverilog
def test_the_committed_benches_are_what_the_generator_writes(monkeypatch, tmp_path):
    """The five committed fragments and manifests are what
    sim/tx-edge-10baset/gen_benches.py writes -- its main(), run now into a
    scratch tree -- so none was edited by hand, and none was left behind by
    a change to the generator or to sim/tx-line-driver/gen_benches.py, whose
    sink probes the manifests carry (issue #160)."""
    monkeypatch.setattr(gb, "SIM", tmp_path)
    gb.main()
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("testbench/*"))
    assert written == sorted(f"tx-edge-{name}/testbench/{f}" for name in (*st.PATTERNS, "link") for f in ("tb.json", f"tx_edge_{name}.spice"))
    for rel in written:
        assert (tmp_path / rel).read_text() == (SIM / rel).read_text(), f"{rel} is not what sim/tx-edge-10baset/gen_benches.py writes; re-run it"


def test_the_manifest_checks_every_sink_terminal_it_measures():
    """The sinks' measurements and their D10 checks are the two halves of one
    probe per device (issue #157): both polarities, p before n, twelve
    terminals each, every one of them with its check."""
    tb = gb.manifest("zero", "a frame", 1000.0)
    sink = re.compile(r"v(?:g[sdb]|d[sb]|sb)10([pn])_(?:max|min)$")
    sinks = [k for k in tb["measure"] if sink.match(k)]
    assert len(sinks) == 24
    assert [sink.match(k)[1] for k in sinks] == ["p"] * 12 + ["n"] * 12
    assert all(k in tb["checks"] for k in sinks)


def _graded(levels, **kwargs):
    t, v, schedule = frame(levels, **kwargs)
    return grade(measure(t, v, schedule)).as_dict()


def test_campaign_record_tabulates_frames_pulses_the_control_and_the_half_step(monkeypatch, tmp_path):
    campaign = _campaign(monkeypatch, tmp_path)
    limits = tw.LimitsTiming.load()
    units = {}
    for pattern in st.PATTERNS:
        for spec in campaign.POINTS:
            pt = campaign.point(spec)
            units[campaign.uid(pattern, pt)] = {"bench": pattern, "experiment": f"tx-edge-{pattern}", "point": pt.as_dict(),
                                                "params": {"code100": 0, "code10": campaign.CODES[spec[0]]}, "status": "pass",
                                                "measurements": {"mdi_dis_pos": 1e-9, "mdi_dis_neg": -1e-9}, "row15": _graded(LEVELS)}
    base = campaign.point(campaign.CONTROL_POINT)
    t, v = pulses(2)
    link = tw.grade_10baset_timing(tw.measure_pulse_timing(t, v, limits, levels=[-A, A]), limits).as_dict()
    units[campaign.uid("link", base)] = {"bench": "link", "experiment": "tx-edge-link", "point": base.as_dict(),
                                         "params": {"code100": 0, "code10": campaign.CODES["tt"]}, "status": "pass", "measurements": {}, "row15": link}
    rising = [k for k in range(1, len(LEVELS)) if LEVELS[k] > LEVELS[k - 1]]
    units[f"{campaign.uid('prbs', base)}_rise6"] = {**units[campaign.uid("prbs", base)], "fault": "rise6", "baseline": campaign.uid("prbs", base),
                                                     "row15": _graded(LEVELS, delays={k: 6 * NS for k in rising})}
    units[f"{campaign.uid('prbs', base)}_dt"] = {**units[campaign.uid("prbs", base)], "dt": True, "baseline": campaign.uid("prbs", base)}
    units[f"{campaign.uid('link', base)}_dt"] = {**units[campaign.uid("link", base)], "dt": True, "baseline": campaign.uid("link", base)}
    fleet = {"status": "pass", "unit_count": 28, "passed": 28, "errored": 0, "timed_out": 0,
             "environment": {"engine_version": "47", "remote": {"shards": [{"job_id": "klt-sim-x", "state": "passed"}]}}}
    text = campaign.write_record(fleet, units, "why").read_text()
    assert "28 submitted / 28 passed / 0 errored / 0 timed out; 0 of 1 shard(s)" in text
    assert "| pseudorandom | ss | 125 C | 2.97 V | 31 | 1024 |" in text
    assert text.count("| pass |") == 20    # the twenty frame units; the link pulses are tabulated, not verdicted
    assert "| FLP |" in text and "| NLP |" in text
    assert "| rising edges +6 ns |" in text and "a difference of 6.0" in text and "reports the shifted unit as a jitter miss" in text
    assert "reported quantities compared" in text and "within tolerance" in text
    assert "not submitted" in campaign.write_record({}, units, None).read_text()
    # A unit that did not come back is named, not dropped.
    text = campaign.write_record({}, {"edge_zero_tt_27c_3.30v": {"status": "missing", "point": base.as_dict(), "params": {}}}, None).read_text()
    assert "0 of 28 graded" in text and "not graded (missing)" in text
    assert "Nothing compared" in text and "| unshifted | -- |" in text
