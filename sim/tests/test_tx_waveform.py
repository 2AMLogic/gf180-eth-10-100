"""Hermetic tests for the differential transmit waveform grader
(``sim/measure/tx_waveform.py``): no PDK, no ngspice.

Every grading test runs a passing synthetic waveform and a planted negative
control, and checks that the failure names what was planted.
"""

from __future__ import annotations

import math

import pytest

from _synthetic import MLT3_LEVELS, exponential_edge, level_stream, render
from measure.tx_waveform import (
    DEFAULT_LIMITS_PATH,
    Limits,
    Verdict,
    WaveformError,
    differential,
    find_edges,
    grade_waveform,
    load_wrdata,
    measure,
    nominal_levels,
    vpp,
)

DT = 0.01e-9


def passing():
    limits = Limits(vpp_min=0.95, vpp_max=1.05, rise_min_s=3e-9, rise_max_s=5e-9,
                    fall_min_s=3e-9, fall_max_s=5e-9, status="test")
    t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, amplitude=0.5, tail=4e-9), DT)
    return limits, t, v


class TestWaveformInput:
    def test_wrdata_first_vector_and_a_later_column(self, tmp_path):
        path = tmp_path / "rx.dat"
        path.write_text(
            "0.0  -1.0   0.0  0.5\n"
            "1e-09 -0.5   1e-09 0.25\n"
            "\n"
            "2e-09 0.0    2e-09 0.0\n"
        )
        assert load_wrdata(path) == ([0.0, 1e-9, 2e-9], [-1.0, -0.5, 0.0])
        assert load_wrdata(path, column=2) == ([0.0, 1e-9, 2e-9], [0.5, 0.25, 0.0])

    @pytest.mark.parametrize(
        "text",
        [
            "0.0 -1.0\n1e-09\n",
            "0.0 -1.0\n1e-09 abc\n",
            "0.0 -1.0\n1e-09 nan\n",
            "0.0 -1.0\n1e-09 inf\n",
            "0.0 -1.0\n",
            "0.0 -1.0\n0.0 1.0\n",
            "0.0 -1.0\n5e-10 0.0\n4e-10 1.0\n",
        ],
    )
    def test_wrdata_refuses_a_trace_it_cannot_trust(self, tmp_path, text):
        path = tmp_path / "bad.dat"
        path.write_text(text)
        with pytest.raises(WaveformError):
            load_wrdata(path)

    def test_wrdata_missing_file_and_bad_column(self, tmp_path):
        with pytest.raises(WaveformError):
            load_wrdata(tmp_path / "absent.dat")
        (tmp_path / "x.dat").write_text("0 0\n1e-9 1\n")
        with pytest.raises(WaveformError):
            load_wrdata(tmp_path / "x.dat", column=0)

    def test_differential_subtracts_the_pair(self):
        assert differential([3.3, 0.0], [0.0, 3.3]) == [3.3, -3.3]
        with pytest.raises(WaveformError):
            differential([1.0], [1.0, 2.0])


class TestMeasurements:
    def test_vpp_and_nominal_levels(self):
        assert vpp([-1.0, 0.0, 1.0]) == 2.0
        assert nominal_levels([-1.0, 0.5, 1.0], 3) == [-1.0, 0.0, 1.0]
        assert nominal_levels([0.0, 1.0], 2) == [0.0, 1.0]
        with pytest.raises(WaveformError):
            nominal_levels([0.0, 1.0], 1)

    def test_linear_edges_measure_exactly_point_eight_of_their_total(self):
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, tail=4e-9), DT)
        metrics = measure(t, v)
        transitions = list(zip(MLT3_LEVELS, MLT3_LEVELS[1:], strict=False))
        assert metrics.n_edges == sum(a != b for a, b in transitions)
        assert metrics.rises and metrics.falls
        for duration in metrics.rises + metrics.falls:
            assert duration == pytest.approx(4e-9, abs=1e-12)
        assert metrics.vpp == pytest.approx(2.0)

    def test_edge_times_follow_the_stream(self):
        t, v = render(level_stream([-1, 1], ui=8e-9, edge_total=5e-9, tail=4e-9), DT)
        (edge,) = find_edges(t, v, levels=2)
        assert (edge.v_from, edge.v_to) == (-1.0, 1.0)
        assert edge.rising and not edge.falling
        assert edge.t_low == pytest.approx(3.5e-9, abs=1e-12)
        assert edge.t_high == pytest.approx(7.5e-9, abs=1e-12)
        assert edge.t_start == pytest.approx(3.5e-9, abs=DT)
        assert edge.t_end == pytest.approx(7.5e-9, abs=DT)

    def test_exponential_edge_measures_ln_nine_tau(self):
        tau = 2e-9
        t, v = exponential_edge(tau, -0.5, 0.5, 2e-9, 30e-9, 0.002e-9)
        (edge,) = find_edges(t, v, levels=2)
        assert edge.duration == pytest.approx(math.log(9) * tau, rel=2e-3)

    def test_ringing_back_into_the_same_level_is_not_an_edge(self):
        breakpoints = [(0.0, -1.0), (8e-9, -1.0), (13e-9, 1.0), (16e-9, 1.0),
                       (16.5e-9, 0.6), (17e-9, 1.0), (24e-9, 1.0)]
        t, v = render(breakpoints, DT)
        edges = find_edges(t, v, levels=2)
        assert len(edges) == 1
        assert edges[0].duration == pytest.approx(4e-9, abs=1e-12)

    def test_flat_waveform_has_no_edges(self):
        t, v = render([(0.0, 0.5), (10e-9, 0.5)], DT)
        assert find_edges(t, v) == []
        assert measure(t, v).vpp == 0.0

    @pytest.mark.parametrize("polarity", [1, -1])
    @pytest.mark.parametrize("first_edge", [(0.15, 0.5, 1.0), (0.0, 0.5, 0.85)],
                             ids=["missing-low", "missing-high"])
    def test_unbracketed_crossing_is_not_borrowed_from_a_later_edge(self, polarity, first_edge):
        # The first edge reaches the 20% level bands but misses one threshold.
        v = [polarity * x for x in (*first_edge, 0.0, 1.0)]
        with pytest.raises(WaveformError, match="no crossing"):
            find_edges(range(len(v)), v, levels=2, band=0.2)

    def test_a_truncated_last_edge_is_not_counted(self):
        whole = level_stream([-1, 1, -1], ui=8e-9, edge_total=5e-9, tail=4e-9)
        cut = whole[:4] + [(14e-9, 0.5)]
        assert measure(*render(whole, DT), levels=2).n_edges == 2
        assert measure(*render(cut, DT), levels=2).n_edges == 1

    def test_custom_window_and_rejected_settings(self):
        t, v = render(level_stream([-1, 1], ui=8e-9, edge_total=5e-9), DT)
        (edge,) = find_edges(t, v, levels=2, low_pct=0.2, high_pct=0.8)
        assert edge.duration == pytest.approx(3e-9, abs=1e-12)
        with pytest.raises(WaveformError):
            find_edges(t, v, low_pct=0.9, high_pct=0.1)
        with pytest.raises(WaveformError):
            find_edges(t, v, band=0.0)
        with pytest.raises(WaveformError):
            find_edges(t, v, levels=1)
        with pytest.raises(WaveformError):
            measure([0.0], [0.0])
        with pytest.raises(WaveformError):
            measure([0.0, 1.0, 1.0], [0.0, 1.0, 2.0])


class TestLimits:
    def test_the_committed_file_loads_and_declares_itself_draft(self):
        limits = Limits.load()
        assert Limits.load(DEFAULT_LIMITS_PATH) == limits
        assert limits.status == "draft"
        assert "issue #1" in limits.source
        assert (limits.vpp_min, limits.vpp_max) == (0.95, 1.05)
        assert (limits.rise_min_s, limits.rise_max_s) == (3e-9, 5e-9)
        assert (limits.fall_min_s, limits.fall_max_s) == (3e-9, 5e-9)
        assert (limits.low_pct, limits.high_pct, limits.levels) == (0.1, 0.9, 3)
        assert limits.min_edges == 1

    @pytest.mark.parametrize(
        "doc",
        [
            {},
            {"vpp": {"min": 0.95}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}},
            {"vpp": {"min": 1.05, "max": 0.95}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}},
            {"vpp": {"min": True, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}},
            {"vpp": [0.95, 1.05], "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}},
            {"vpp": {"min": 0.95, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {"low_pct": 0.9, "high_pct": 0.9}},
            {"vpp": {"min": 0.95, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9},
             "edge": {"low_pct": 0.1, "high_pct": 0.9, "levels": 1, "band": 0.1}},
            {"vpp": {"min": 0.95, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9},
             "edge": {"low_pct": 0.1, "high_pct": 0.9, "band": 0.0}, "min_edges": -1},
            {"vpp": {"min": 0.95, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}, "status": "  "},
            {"vpp": {"min": 0.95, "max": 1.05}, "rise_s": {"min": 3e-9, "max": 5e-9},
             "fall_s": {"min": 3e-9, "max": 5e-9}, "edge": {}, "source": 7},
        ],
    )
    def test_every_malformed_limits_document_is_refused(self, doc):
        with pytest.raises(WaveformError):
            Limits.from_dict(doc)

    def test_load_reports_a_missing_or_invalid_file(self, tmp_path):
        with pytest.raises(WaveformError):
            Limits.load(tmp_path / "absent.json")
        (tmp_path / "broken.json").write_text("{")
        with pytest.raises(WaveformError):
            Limits.load(tmp_path / "broken.json")
        (tmp_path / "array.json").write_text("[]")
        with pytest.raises(WaveformError):
            Limits.load(tmp_path / "array.json")


class TestGrading:
    def test_a_conforming_waveform_passes_and_carries_the_limits_status(self):
        limits, t, v = passing()
        verdict = grade_waveform(t, v, limits)
        assert isinstance(verdict, Verdict)
        assert verdict.passed and verdict.failures == []
        assert verdict.limits_status == "test"
        assert verdict.as_dict()["metrics"]["vpp"] == pytest.approx(1.0)
        assert len(verdict.metrics.rises) == 4 and len(verdict.metrics.falls) == 4

    def test_the_committed_draft_limits_grade_a_one_volt_stream(self):
        limits = Limits.load()
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, amplitude=0.5), DT)
        verdict = grade_waveform(t, v, limits)
        assert verdict.passed, verdict.failures
        assert verdict.limits_status == "draft"

    def test_planted_small_swing_fails_naming_vpp(self):
        limits, t, v = passing()
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, amplitude=0.45), DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert len(verdict.failures) == 1
        assert verdict.failures[0].startswith("vpp 0.9 V outside [0.95, 1.05] V")

    def test_planted_large_swing_fails_naming_vpp(self):
        limits, t, v = passing()
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, amplitude=0.6), DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert any(f.startswith("vpp 1.2 V outside") for f in verdict.failures)

    def test_planted_slow_edges_fail_every_rise_and_fall(self):
        limits, t, v = passing()
        t, v = render(level_stream(MLT3_LEVELS, ui=12e-9, edge_total=8e-9, amplitude=0.5), DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert len(verdict.failures) == verdict.metrics.n_edges == 8
        assert all("outside [3 ns, 5 ns]" in f for f in verdict.failures)
        assert sum(f.startswith("rise time 6.4 ns") for f in verdict.failures) == 4
        assert sum(f.startswith("fall time 6.4 ns") for f in verdict.failures) == 4

    def test_planted_fast_edges_fail_the_minimum(self):
        limits, t, v = passing()
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=2e-9, amplitude=0.5), DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert all(f.startswith(("rise time 1.6 ns", "fall time 1.6 ns")) for f in verdict.failures)

    @pytest.mark.parametrize("dt_ns", [4, 0.25], ids=["one-segment", "with-midpoints"])
    def test_short_edges_fail_at_both_sample_densities(self, dt_ns):
        # Each 0.5 ns transition has a 0.4 ns 10–90% duration. The plateau
        # after it must never contribute to the measured rise or fall time.
        points = [(0, -0.5), (0.5, 0), (4.05, 0), (4.55, 0.5), (8.1, 0.5),
                  (8.6, 0), (12.15, 0), (12.65, -0.5), (16.2, -0.5)]
        t_ns, v = render(points, dt_ns)
        verdict = grade_waveform([t * 1e-9 for t in t_ns], v, Limits.load())
        assert verdict.metrics.rises == pytest.approx([0.4e-9] * 2, abs=1e-15)
        assert verdict.metrics.falls == pytest.approx([0.4e-9] * 2, abs=1e-15)
        assert not verdict.passed and len(verdict.failures) == 4

    def test_planted_slow_fall_only_fails_the_falls(self):
        limits, _, _ = passing()
        limits = Limits(**{**limits.__dict__, "levels": 2})
        breakpoints = [(0.0, -0.5), (8e-9, -0.5), (13e-9, 0.5), (24e-9, 0.5), (32e-9, -0.5), (40e-9, -0.5)]
        t, v = render(breakpoints, DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert len(verdict.failures) == 1
        assert verdict.failures[0].startswith("fall time 6.4 ns at t=24.8 ns outside [3 ns, 5 ns]")
        assert verdict.metrics.rises == [pytest.approx(4e-9, abs=1e-12)]

    def test_flat_waveform_fails_with_no_edges(self):
        limits, t, v = passing()
        t, v = render([(0.0, 0.0), (20e-9, 0.0)], DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert verdict.failures[0] == "only 0 edge(s) found, at least 1 expected (flat or truncated waveform)"
        assert any(f.startswith("vpp 0 V outside") for f in verdict.failures)

    def test_truncated_trace_fails_the_edge_count(self):
        limits, _, _ = passing()
        limits = Limits(**{**limits.__dict__, "min_edges": 2, "levels": 2})
        whole = level_stream([-1, 1, -1], ui=8e-9, edge_total=5e-9, amplitude=0.5, tail=4e-9)
        t, v = render(whole[:4] + [(14e-9, 0.25)], DT)
        verdict = grade_waveform(t, v, limits)
        assert not verdict.passed
        assert verdict.failures == ["only 1 edge(s) found, at least 2 expected (flat or truncated waveform)"]

    def test_grade_of_a_waveform_file(self, tmp_path):
        limits, t, v = passing()
        path = tmp_path / "mdi.dat"
        path.write_text("".join(f"{ti:.12g} {vi:.12g}\n" for ti, vi in zip(t, v, strict=True)))
        loaded_t, loaded_v = load_wrdata(path)
        assert grade_waveform(loaded_t, loaded_v, limits).passed

    def test_verdict_without_limits_reports_unspecified_status(self):
        assert Verdict(passed=True).limits_status == "unspecified"
