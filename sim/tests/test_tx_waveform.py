"""Hermetic tests for the differential transmit waveform grader
(``sim/measure/tx_waveform.py``): no PDK, no ngspice.

Every grading test runs a passing synthetic waveform and a planted negative
control, and checks that the failure names what was planted and the spec row
it violates.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import math
from pathlib import Path

import pytest

from _synthetic import MLT3_HOLDS, MLT3_LEVELS, exponential_edge, level_stream, render
from measure import tx_waveform as tw
from measure.tx_waveform import (
    DEFAULT_LIMITS_PATH,
    Limits,
    Verdict,
    WaveformError,
    differential,
    find_edges,
    find_holds,
    grade_waveform,
    load_wrdata,
    measure,
    nominal_levels,
    vpp,
)

DT = 0.01e-9
UI = 8e-9
ROWS = {"peak": 9, "symmetry": 11, "rise_fall": 12}

FULL = {
    "peak_v": {"min": 0.95, "max": 1.05},
    "vpp": {"min": 1.9, "max": 2.1},
    "symmetry_pct": {"min": 98, "max": 102},
    "rise_s": {"min": 3e-9, "max": 5e-9},
    "fall_s": {"min": 3e-9, "max": 5e-9},
    "edge_mismatch_s": {"max": 0.5e-9},
    "amplitude": {"ui_s": 8e-9, "hold_uis": 3},
    "edge": {"low_pct": 0.1, "high_pct": 0.9, "levels": 3, "band": 0.1},
    "rows": {"peak": 9, "symmetry": 11, "rise_fall": 12},
}


def limits(**overrides):
    """The row 9, 11 and 12 bounds, without the committed file's provenance."""
    fields = dict(
        peak_min_v=0.95, peak_max_v=1.05, symmetry_min_pct=98.0, symmetry_max_pct=102.0,
        rise_min_s=3e-9, rise_max_s=5e-9, fall_min_s=3e-9, fall_max_s=5e-9,
        mismatch_max_s=0.5e-9, ui_s=UI, rows=ROWS, status="test",
    )
    return Limits(**{**fields, **overrides})


def idle(edge_total=5e-9, **stream):
    """A 1.00 V peak MLT-3 stream with 4 ns edges (5 ns full ramps), both
    polarities held for three UIs twice each."""
    return render(level_stream(MLT3_HOLDS, ui=UI, edge_total=edge_total, tail=4e-9, **stream), DT)


UNMEASURED = [
    "row 9: +1 peak not measured: no +1 level held for at least 3 UI (24 ns) between two edges",
    "row 9: -1 peak not measured: no -1 level held for at least 3 UI (24 ns) between two edges",
    "row 11: symmetry not measured: needs a +1 and a -1 peak",
]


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
        assert edge.t_mid == pytest.approx(5.5e-9, abs=1e-12)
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

    def test_each_polarity_is_sampled_at_the_midpoint_of_its_third_ui(self):
        metrics = measure(*idle(), ui=UI)
        assert [(h.level, h.t_sample, h.value) for h in metrics.holds] == [
            (-1.0, pytest.approx(25.5e-9, abs=1e-12), -1.0),
            (1.0, pytest.approx(57.5e-9, abs=1e-12), 1.0),
            (1.0, pytest.approx(105.5e-9, abs=1e-12), 1.0),
            (-1.0, pytest.approx(137.5e-9, abs=1e-12), -1.0),
        ]
        assert all(h.duration == pytest.approx(3 * UI, abs=1e-12) for h in metrics.holds)
        assert metrics.peak_pos == pytest.approx(1.0)
        assert metrics.peak_neg == pytest.approx(1.0)
        assert metrics.symmetry_pct == pytest.approx(100.0)
        assert metrics.edge_mismatch == pytest.approx(0.0, abs=1e-12)

    @pytest.mark.parametrize("dt", [1e-9, 0.7e-9])
    def test_a_hold_is_sampled_without_a_sample_at_the_midpoint(self, dt):
        t, v = render(level_stream(MLT3_HOLDS, ui=UI, edge_total=5e-9, tail=4e-9), dt)
        assert not any(abs(x - 25.5e-9) < 1e-15 for x in t)
        assert [h.value for h in measure(t, v, ui=UI).holds] == [-1.0, 1.0, 1.0, -1.0]

    def test_the_levels_are_measured_separately_and_as_a_ratio(self):
        metrics = measure(*idle(volts={-1: -1.0, 0: 0.0, 1: 1.03}), ui=UI)
        assert metrics.peak_pos == pytest.approx(1.03)
        assert metrics.peak_neg == pytest.approx(1.0)
        assert metrics.symmetry_pct == pytest.approx(103.0)

    def test_short_holds_and_the_trace_ends_are_not_sampled(self):
        """-1 is settled from t=0 and +1 stays to the end of the trace: neither
        has an edge on both sides to show how long it was held."""
        stream = level_stream([-1, 0, 1, 0, -1, 0, 1, 1, 1], ui=UI, edge_total=5e-9, tail=40e-9)
        metrics = measure(*render(stream, DT), ui=UI)
        assert metrics.n_edges == 6
        assert metrics.holds == []
        assert (metrics.peak_pos, metrics.peak_neg, metrics.symmetry_pct) == (None, None, None)
        assert measure(*idle()).holds == []

    def test_the_edge_mismatch_spans_rises_and_falls(self):
        metrics = measure(*idle(ramps={"rise": 5e-9, "fall": 5.75e-9}), ui=UI)
        assert metrics.rises == pytest.approx([4e-9] * 7)
        assert metrics.falls == pytest.approx([4.6e-9] * 7)
        assert metrics.edge_mismatch == pytest.approx(0.6e-9, abs=1e-12)

    def test_edge_mismatch_is_undefined_without_an_edge(self):
        assert measure(*render([(0.0, 0.0), (10e-9, 0.0)], DT)).edge_mismatch is None

    def test_hold_settings_are_checked(self):
        stream = level_stream([-1, 1, 1, 1, -1, -1, -1], ui=UI, edge_total=5e-9, tail=4e-9)
        t, v = render(stream, DT)
        edges = find_edges(t, v, levels=2)
        assert [h.value for h in find_holds(t, v, edges, ui=UI)] == [1.0]
        assert find_holds(t, v, edges[:1], ui=UI) == []
        with pytest.raises(WaveformError):
            find_holds(t, v, edges, ui=0.0)
        with pytest.raises(WaveformError):
            find_holds(t, v, edges, ui=UI, hold_uis=1)


class TestLimits:
    def test_the_committed_file_restates_proposed_rows_9_11_and_12(self):
        limits = Limits.load()
        assert Limits.load(DEFAULT_LIMITS_PATH) == limits
        assert limits.status == "proposed"
        assert "spec/target-spec.md" in limits.source
        for row in ("row 9", "row 11", "row 12", "not ratified"):
            assert row in limits.source
        assert limits.rows == ROWS
        assert (limits.peak_min_v, limits.peak_max_v) == (0.95, 1.05)
        assert (limits.symmetry_min_pct, limits.symmetry_max_pct) == (98, 102)
        assert (limits.rise_min_s, limits.rise_max_s) == (3e-9, 5e-9)
        assert (limits.fall_min_s, limits.fall_max_s) == (3e-9, 5e-9)
        assert limits.mismatch_max_s == 0.5e-9
        assert (limits.ui_s, limits.hold_uis) == (8e-9, 3)
        assert (limits.low_pct, limits.high_pct, limits.levels) == (0.1, 0.9, 3)
        assert limits.min_edges == 1

    def test_nothing_under_sim_cites_the_readme_draft_table(self):
        sim = DEFAULT_LIMITS_PATH.parent.parent
        culprits = [
            str(path.relative_to(sim))
            for path in sorted(sim.rglob("*"))
            if path.suffix in {".py", ".json", ".md", ".spice"}
            and "Target specification (DR" + "AFT" in path.read_text()
        ]
        assert culprits == []

    def test_a_complete_document_loads(self):
        limits = Limits.from_dict(copy.deepcopy(FULL))
        assert limits.rows == ROWS and (limits.ui_s, limits.hold_uis) == (8e-9, 3)
        assert (limits.peak_min_v, limits.mismatch_max_s) == (0.95, 0.5e-9)
        assert Limits.from_dict({**FULL, "amplitude": {"ui_s": 8e-9}}).hold_uis == 3

    @pytest.mark.parametrize(
        "field, bad",
        [
            ((), {}),
            (("peak_v",), {"min": 0.95}),
            (("peak_v",), [0.95, 1.05]),
            (("peak_v",), {"min": 1.05, "max": 0.95}),
            (("peak_v", "min"), True),
            (("vpp",), {"min": 1.0, "max": 2.1}),
            (("vpp",), {"max": 2.1}),
            (("symmetry_pct",), 98),
            (("symmetry_pct",), {"min": 102, "max": 98}),
            (("rise_s",), {"min": 3e-9}),
            (("fall_s", "max"), "5e-9"),
            (("edge_mismatch_s",), 0.5e-9),
            (("edge_mismatch_s",), {"min": 0.0}),
            (("edge_mismatch_s",), {"max": -1.0}),
            (("edge_mismatch_s", "max"), float("nan")),
            (("amplitude", "ui_s"), 0),
            (("amplitude", "ui_s"), "8e-9"),
            (("amplitude", "hold_uis"), 1),
            (("amplitude", "hold_uis"), 2.5),
            (("amplitude", "hold_uis"), True),
            (("edge",), []),
            (("edge", "high_pct"), 0.1),
            (("edge", "levels"), 1),
            (("edge", "band"), 0.0),
            (("rows",), {"peak": 9}),
            (("rows", "symmetry"), "11"),
            (("rows",), {"peak": 0, "symmetry": 11, "rise_fall": 12}),
            (("min_edges",), -1),
            (("status",), "  "),
            (("source",), 7),
        ],
    )
    def test_every_malformed_limits_document_is_refused(self, field, bad):
        doc = copy.deepcopy(FULL)
        if not field:
            doc = bad
        else:
            target = doc
            for key in field[:-1]:
                target = target[key]
            target[field[-1]] = bad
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
        verdict = grade_waveform(*idle(), limits())
        assert isinstance(verdict, Verdict)
        assert verdict.passed and verdict.failures == []
        assert verdict.limits_status == "test"
        metrics = verdict.metrics
        assert metrics.vpp == pytest.approx(2.0)
        assert len(metrics.rises) == 7 and len(metrics.falls) == 7
        assert verdict.as_dict() == {
            "passed": True,
            "failures": [],
            "limits_status": "test",
            "metrics": {
                "vpp": pytest.approx(2.0),
                "samples": metrics.samples,
                "t_start": 0.0,
                "t_end": pytest.approx(180e-9),
                "rises": pytest.approx([4e-9] * 7),
                "falls": pytest.approx([4e-9] * 7),
                "edge_mismatch": pytest.approx(0.0, abs=1e-12),
                "levels": [-1.0, 0.0, 1.0],
                "holds": [
                    {"level": -1.0, "t_sample": pytest.approx(25.5e-9), "value": -1.0},
                    {"level": 1.0, "t_sample": pytest.approx(57.5e-9), "value": 1.0},
                    {"level": 1.0, "t_sample": pytest.approx(105.5e-9), "value": 1.0},
                    {"level": -1.0, "t_sample": pytest.approx(137.5e-9), "value": -1.0},
                ],
                "peak_pos": pytest.approx(1.0),
                "peak_neg": pytest.approx(1.0),
                "symmetry_pct": pytest.approx(100.0),
            },
        }

    def test_the_committed_proposed_limits_pass_a_one_volt_peak_stream(self):
        verdict = grade_waveform(*idle(), Limits.load())
        assert verdict.passed, verdict.failures
        assert verdict.limits_status == "proposed"
        assert verdict.as_dict()["limits_status"] == "proposed"

    def test_planted_half_volt_peak_fails_row_9_for_every_sample(self):
        verdict = grade_waveform(*idle(amplitude=0.5), limits())
        assert len(verdict.failures) == len(verdict.metrics.holds) == 4
        assert all(
            f.startswith(("row 9: +1 peak 0.5 V at t=", "row 9: -1 peak 0.5 V at t="))
            and f.endswith("outside [0.95, 1.05] V")
            for f in verdict.failures
        )

    def test_planted_large_peak_fails_row_9(self):
        verdict = grade_waveform(*idle(amplitude=1.1), limits())
        assert len(verdict.failures) == 4
        assert all(f.startswith("row 9: ") and "peak 1.1 V at t=" in f for f in verdict.failures)

    def test_planted_asymmetric_levels_fail_row_11_only(self):
        verdict = grade_waveform(*idle(volts={-1: -1.0, 0: 0.0, 1: 1.03}), limits())
        assert verdict.failures == [
            "row 11: symmetry 103 % (+1 peak 1.03 V over -1 peak 1 V) outside [98, 102] %"
        ]

    def test_planted_short_edge_fails_row_12_edge_by_edge(self):
        verdict = grade_waveform(*idle(ramps={(0, 1): 3.125e-9}), limits())
        assert [f.startswith("row 12: rise time 2.5 ns at t=") for f in verdict.failures] == [
            True, True, True, False,
        ]
        assert all(f.endswith("outside [3 ns, 5 ns]") for f in verdict.failures[:3])
        assert verdict.failures[3] == (
            "row 12: rise/fall mismatch 1.5 ns (max 4 ns, min 2.5 ns) outside [0 ns, 0.5 ns]"
        )

    def test_planted_rise_fall_mismatch_fails_row_12_once(self):
        verdict = grade_waveform(*idle(ramps={"rise": 5e-9, "fall": 5.75e-9}), limits())
        assert len(verdict.metrics.rises) == len(verdict.metrics.falls) == 7
        assert verdict.failures == [
            "row 12: rise/fall mismatch 0.6 ns (max 4.6 ns, min 4 ns) outside [0 ns, 0.5 ns]"
        ]

    def test_planted_slow_edges_fail_every_rise_and_fall(self):
        t, v = render(level_stream(MLT3_HOLDS, ui=UI, edge_total=7e-9, tail=4e-9), DT)
        verdict = grade_waveform(t, v, limits())
        assert len(verdict.failures) == verdict.metrics.n_edges == 14
        assert all(
            f.startswith("row 12: ") and f.endswith("outside [3 ns, 5 ns]")
            for f in verdict.failures
        )
        assert sum("rise time 5.6 ns" in f for f in verdict.failures) == 7
        assert sum("fall time 5.6 ns" in f for f in verdict.failures) == 7

    def test_planted_fast_edges_fail_the_minimum(self):
        verdict = grade_waveform(*idle(edge_total=2e-9), limits())
        assert len(verdict.failures) == 14
        assert all(
            f.startswith(("row 12: rise time 1.6 ns", "row 12: fall time 1.6 ns"))
            for f in verdict.failures
        )

    @pytest.mark.parametrize("dt_ns", [4, 0.25], ids=["one-segment", "with-midpoints"])
    def test_short_edges_fail_at_both_sample_densities(self, dt_ns):
        # Each 0.5 ns transition has a 0.4 ns 10–90% duration. The plateau
        # after it must never contribute to the measured rise or fall time.
        points = [(0, -0.5), (0.5, 0), (4.05, 0), (4.55, 0.5), (8.1, 0.5),
                  (8.6, 0), (12.15, 0), (12.65, -0.5), (16.2, -0.5)]
        t_ns, v = render(points, dt_ns)
        verdict = grade_waveform([t * 1e-9 for t in t_ns], v, limits())
        assert verdict.metrics.rises == pytest.approx([0.4e-9] * 2, abs=1e-15)
        assert verdict.metrics.falls == pytest.approx([0.4e-9] * 2, abs=1e-15)
        edges = [f for f in verdict.failures if "rise time" in f or "fall time" in f]
        assert len(edges) == 4 and all(f.startswith("row 12: ") for f in edges)

    def test_planted_slow_falls_fail_every_fall_and_the_mismatch(self):
        verdict = grade_waveform(*idle(ramps={"fall": 7.5e-9}), limits())
        falls = [f for f in verdict.failures if "fall time" in f]
        assert len(falls) == 7
        assert all(f.startswith("row 12: fall time 6 ns at t=") for f in falls)
        assert not any("rise time" in f for f in verdict.failures)
        assert (
            "row 12: rise/fall mismatch 2 ns (max 6 ns, min 4 ns) outside [0 ns, 0.5 ns]"
            in verdict.failures
        )

    def test_a_two_level_stream_of_plus_and_minus_one_volt_passes(self):
        stream = level_stream(
            [-1, -1, -1, 1, 1, 1, -1, -1, -1, 1, 1, 1, -1], ui=UI, edge_total=5e-9
        )
        verdict = grade_waveform(*render(stream, DT), limits(levels=2))
        assert verdict.passed, verdict.failures
        assert [h.value for h in verdict.metrics.holds] == [1.0, -1.0, 1.0]
        assert verdict.metrics.symmetry_pct == pytest.approx(100.0)

    def test_a_polarity_without_a_three_ui_hold_fails_as_not_measured(self):
        t, v = render(level_stream(MLT3_LEVELS, ui=8e-9, edge_total=5e-9, tail=4e-9), DT)
        verdict = grade_waveform(t, v, limits())
        assert verdict.failures == UNMEASURED

    def test_flat_waveform_fails_with_no_edges(self):
        t, v = render([(0.0, 0.0), (20e-9, 0.0)], DT)
        verdict = grade_waveform(t, v, limits())
        assert verdict.failures == [
            "only 0 edge(s) found, at least 1 expected (flat or truncated waveform)",
            *UNMEASURED,
        ]

    def test_truncated_trace_fails_the_edge_count(self):
        whole = level_stream([-1, 1, -1], ui=8e-9, edge_total=5e-9, tail=4e-9)
        t, v = render(whole[:4] + [(14e-9, 0.25)], DT)
        verdict = grade_waveform(t, v, limits(min_edges=2, levels=2))
        assert verdict.failures == [
            "only 1 edge(s) found, at least 2 expected (flat or truncated waveform)",
            *UNMEASURED,
        ]

    def test_grade_of_a_waveform_file(self, tmp_path):
        t, v = idle()
        path = tmp_path / "mdi.dat"
        path.write_text("".join(f"{ti:.12g} {vi:.12g}\n" for ti, vi in zip(t, v, strict=True)))
        assert grade_waveform(*load_wrdata(path), limits()).passed

    def test_verdict_without_limits_reports_unspecified_status(self):
        assert Verdict(passed=True).limits_status == "unspecified"


# ---------------------------------------------------------------------------
# 10BASE-TX half-bit and link-pulse sampling (row 14) and the trim sweep (row 10)
# ---------------------------------------------------------------------------

def _two_level(t, levels, halfbit):
    """A two-level waveform, one entry of ``levels`` per half-bit (the last one
    held to the end), with a 0.4-half-bit linear edge at every change."""
    out = []
    for when in t:
        k = min(int(when // halfbit), len(levels) - 1)
        prev = levels[max(k - 1, 0)]
        frac = min(max((when - k * halfbit) / (0.4 * halfbit), 0.0), 1.0)
        out.append(prev + frac * (levels[k] - prev))
    return out


def test_halfbit_samples_score_every_plateau_including_short_ones():
    halfbit = 50e-9
    # + for one half-bit, - for two (a 100 ns plateau), + for one: 1, -1, -1, +1,
    # between a lead-in and a tail that have no entering / leaving transition
    t = [i * 0.1e-9 for i in range(int(300e-9 / 0.1e-9) + 1)]
    v = _two_level(t, [-1.0, 1.0, -1.0, -1.0, 1.0, -1.0], halfbit)
    edges = tw.find_edges(t, v, levels=2)
    samples = tw.halfbit_samples(t, v, edges, halfbit=halfbit)
    assert [round(s.level) for s in samples] == [1, -1, -1, 1]
    assert all(abs(s.value) > 0.999 for s in samples)
    assert abs(samples[1].t_sample - samples[0].t_sample - halfbit) < 1e-12
    assert abs(samples[2].t_sample - samples[1].t_sample - halfbit) < 1e-12


def test_pulse_samples_find_a_100ns_pulse_and_skip_long_plateaus():
    pulse = 100e-9
    t = [i * 0.5e-9 for i in range(int(600e-9 / 0.5e-9) + 1)]
    v = _two_level(t, [0.0] + [1.0] * 4 + [0.0], pulse)  # a 400 ns plateau: not a pulse
    edges = tw.find_edges(t, v, levels=2)
    assert tw.pulse_samples(t, v, edges, width=pulse, at=50e-9) == []
    t = [i * 0.5e-9 for i in range(int(600e-9 / 0.5e-9) + 1)]
    v = _two_level(t, [0.0] * 2 + [1.0] * 1 + [0.0] * 3, pulse)
    edges = tw.find_edges(t, v, levels=2)
    (sample,) = tw.pulse_samples(t, v, edges, width=pulse, at=50e-9)
    # 50 ns after the entering edge's 50 % point (200 ns + half of its 40 ns ramp)
    assert round(sample.level) == 1 and abs(sample.t_sample - 270e-9) < 1e-12


def test_grade_10baset_fails_a_short_or_low_pulse():
    limits = tw.Limits10.load()
    halfbit = limits.halfbit_s
    t = [i * 1e-9 for i in range(2000)]
    good = _two_level(t, [2.5, -2.5, -2.5, 2.5, 2.5, -2.5], halfbit)
    assert tw.grade_waveform_10baset(t, good, limits).passed
    low = _two_level(t, [2.5, -2.5, -2.5, 2.1, 2.5, -2.5], halfbit)
    verdict = tw.grade_waveform_10baset(t, low, limits)
    assert not verdict.passed and verdict.failures[0].startswith("row 14:")
    flat = [0.0] * len(t)
    assert not tw.grade_waveform_10baset(t, flat, limits).passed


def test_limits10_and_trim_reject_bad_files(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"peak_v": {"min": 2.8, "max": 2.2}}')
    with pytest.raises(tw.WaveformError):
        tw.Limits10.load(path)
    path.write_text('{"modes": {"100": {"nominal_v": 1.0, "window_v": {"min": 1.05, "max": 0.95}}}}')
    with pytest.raises(tw.WaveformError):
        tw.LimitsTrim.load(path)


def _sweep(a=0.6, b=0.0127, flip_at=None, scale_neg=1.0):
    pos = [a + b * c for c in range(64)]
    neg = [-(a + b * c) * scale_neg for c in range(64)]
    if flip_at is not None:
        neg[flip_at] *= 1.05
    return tw.TrimSweep("100", pos, neg)


def test_grade_trim_passes_an_ideal_ladder_and_names_its_code():
    limits = tw.LimitsTrim.load()
    verdict = tw.grade_trim(_sweep(), limits)
    assert verdict.passed and verdict.monotonic
    assert abs(verdict.range_low_frac - 0.40) < 1e-12 and verdict.largest_step_frac < 0.016
    # 0.6 + 0.0127 c: code 31 gives 0.9937 V, inside the guard-banded window
    assert verdict.code == 31 and verdict.guard_frac == 0.4


def test_grade_trim_catches_a_non_monotonic_code_and_a_big_step():
    limits = tw.LimitsTrim.load()
    verdict = tw.grade_trim(_sweep(flip_at=40), limits)
    assert not verdict.passed and not verdict.monotonic
    assert any("not monotonic at code 41" in f for f in verdict.failures)
    assert any("largest step" in f for f in verdict.failures)


def test_grade_trim_catches_a_narrow_range():
    limits = tw.LimitsTrim.load()
    narrow = tw.TrimSweep("10", [1.5 + 0.01 * c for c in range(64)], [-1.5 - 0.01 * c for c in range(64)])
    verdict = tw.grade_trim(narrow, limits)
    assert not verdict.passed
    assert any("correction range above nominal" in f for f in verdict.failures)
    assert verdict.code is None or 0 <= verdict.code < 64


def test_trim_sweep_needs_64_finite_codes():
    with pytest.raises(tw.WaveformError):
        tw.TrimSweep("100", [1.0] * 63, [1.0] * 64)
    with pytest.raises(tw.WaveformError):
        tw.TrimSweep("100", [float("nan")] * 64, [1.0] * 64)
    with pytest.raises(tw.WaveformError):
        tw.LimitsTrim.load().nominal("unknown")


def test_campaign_record_tabulates_a_trim_unit_and_keeps_counts_apart(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parent.parent / "tx-line-driver" / "campaign.py"
    spec = importlib.util.spec_from_file_location("tx_campaign", path)
    campaign = importlib.util.module_from_spec(spec)
    monkeypatch.setenv("GF180_PDK_PATH", str(tmp_path))  # never read: no PDK here
    spec.loader.exec_module(campaign)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path)
    verdict = tw.grade_trim(_sweep(flip_at=40), tw.LimitsTrim.load()).as_dict()
    units = {"trim_tt_27c_3.30v": {"point": {"corner": "tt", "temp_c": 27.0, "vdd": 3.3},
                                   "status": "local (passed)", "measurements": {}, "trim": {"100": verdict}}}
    fleet = {"status": "error", "unit_count": 135, "passed": 0, "errored": 135, "timed_out": 0,
             "environment": {"remote": {"shards": [{"job_id": "j", "state": "failed",
                                                    "remote": {"error": "shared vCPU budget exceeded"}}]}}}
    text = campaign.write_record(fleet, units, None, "why").read_text()
    assert "135 submitted / 0 passed / 135 errored / 0 timed out" in text
    assert "of which 1 are single local debug points" in text
    assert "| tt | 27 C | 3.3 V | 100 | NO |" in text
    assert "- trim_tt_27c_3.30v: row 10 mode 100:" in text
    assert "not submitted" in campaign.write_record({}, units, None).read_text()


@pytest.mark.parametrize("bench", ["tx-driver-mlt3", "tx-driver-10baset", "tx-driver-trim"])
def test_driver_benches_define_mdi_before_measuring_it(bench):
    """ngspice exits 0 when ``meas`` names an undefined vector, so a bench that
    forgets the ``let`` yields no measurements and still "passes"."""
    path = Path(__file__).resolve().parent.parent / bench / "testbench" / "tb.json"
    analyses = json.loads(path.read_text())["analyses"]
    uses = [i for i, line in enumerate(analyses) if "v(mdi)" in line]
    defines = [i for i, line in enumerate(analyses) if line.startswith("let mdi =")]
    assert uses and defines and defines[0] < uses[0]
