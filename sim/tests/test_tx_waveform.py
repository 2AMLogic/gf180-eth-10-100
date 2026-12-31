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
from itertools import pairwise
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

    @pytest.mark.parametrize("limits_cls", [Limits, tw.Limits10, tw.LimitsTiming, tw.LimitsTrim])
    def test_load_reports_a_missing_or_invalid_file(self, tmp_path, limits_cls):
        path = tmp_path / "limits.json"
        with pytest.raises(WaveformError) as error:
            limits_cls.load(path)
        cause = error.value.__cause__
        assert isinstance(cause, FileNotFoundError)
        assert str(error.value) == f"{path}: cannot be read: {cause}"

        path.write_text("{")
        with pytest.raises(WaveformError) as error:
            limits_cls.load(path)
        cause = error.value.__cause__
        assert isinstance(cause, json.JSONDecodeError)
        assert str(error.value) == f"{path} is not valid JSON: {cause}"

        path.write_text("[]")
        with pytest.raises(WaveformError) as error:
            limits_cls.load(path)
        assert str(error.value) == f"{path}: limits must be a JSON object, got list"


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


def _manchester_nlp(halfbit, pulse=2.5, gap=4, tail=5, data=(2.5, -2.5, -2.5, 2.5, 2.5, -2.5, 2.5, -2.5, -2.5, 2.5)):
    """A 10BASE-TX trace on a 1 ns grid: ten Manchester half-bits at +/-2.5 V
    (100 ns plateaus among the 50 ns ones), an idle gap of ``gap`` half-bits
    at 0 V, one positive pulse of two half-bits at ``pulse`` V, then ``tail``
    half-bits of idle. Every change of level ramps over 0.4 half-bits, so a
    level is reached 20 ns into its half-bit and a 50 % crossing sits 10 ns
    after the half-bit boundary. The trace starts on its first level."""
    levels = [*data] + [0.0] * gap + [pulse] * 2 + [0.0] * tail
    t = [i * 1e-9 for i in range(int(len(levels) * halfbit / 1e-9) + 1)]
    return t, _two_level(t, levels, halfbit)


PULSE_T = (14 + 0.2) * 50e-9 + 50e-9  # the pulse's sample time: 10 data and 4 idle half-bits, 10 ns into its ramp, 50 ns


def test_an_ideal_manchester_and_nlp_trace_passes_and_scores_the_pulse_once():
    limits = tw.Limits10.load()
    t, v = _manchester_nlp(limits.halfbit_s)
    metrics = tw.measure_10baset(t, v, limits)
    # The first and last data half-bits are entered from and left to idle:
    # eight plateaus bounded by two transitions, the 100 ns ones counted twice.
    assert [round(h.level * 10) / 10 for h in metrics.halfbits] == [-2.5, -2.5, 2.5, 2.5, -2.5, 2.5, -2.5, -2.5]
    assert all(abs(abs(h.value) - 2.5) < 1e-9 for h in metrics.halfbits)
    # The pulse is one excursion from idle to idle: one sample, 50 ns into it,
    # and none of the data half-bits is taken for one.
    (pulse,) = metrics.pulses
    assert pulse.level == 2.5 and abs(pulse.value - 2.5) < 1e-9
    assert abs(pulse.t_enter - 710e-9) < 1e-12 and abs(pulse.duration - 100e-9) < 1e-12
    assert abs(pulse.t_sample - PULSE_T) < 1e-12
    verdict = tw.grade_10baset(metrics, limits)
    assert verdict.passed, verdict.failures


@pytest.mark.parametrize("pulse", [2.1, 3.0])
def test_an_out_of_window_nlp_fails_row_14_by_its_own_sample(pulse):
    limits = tw.Limits10.load()
    t, v = _manchester_nlp(limits.halfbit_s, pulse=pulse)
    verdict = tw.grade_waveform_10baset(t, v, limits)
    assert not verdict.passed
    # The pulse enters at the 50 % crossing of its own 20 ns ramp from idle
    # toward the top level of the trace, then is sampled 50 ns in.
    top = max(2.5, pulse)
    half = (top - 2.5) / 2 + 0.5 * (top - (top - 2.5) / 2)
    when = 14 * 50e-9 + 20e-9 * half / pulse + 50e-9
    assert verdict.failures == [
        f"row 14: pulse sample {pulse:.6g} V at t={when * 1e9:.4g} ns outside [2.2, 2.8] V"
    ]


def test_fifty_nanosecond_half_bits_are_never_link_pulses():
    """Record 20261224-121841-dd37eae scored 19 "pulses" of about 0.03 V, each
    a 50 ns data half-bit sampled 50 ns in, on the next transition."""
    limits = tw.Limits10.load()
    t = [i * 1e-9 for i in range(2000)]
    data = _two_level(t, [2.5, -2.5] * 20, limits.halfbit_s)
    metrics = tw.measure_10baset(t, data, limits)
    assert metrics.pulses == [] and len(metrics.halfbits) == 38
    assert all(abs(abs(h.value) - 2.5) < 1e-9 for h in metrics.halfbits)
    # A 100 ns positive plateau inside the data is not one either.
    data = _two_level(t, [2.5, -2.5, -2.5, 2.5, 2.5, -2.5, 2.5, 2.5, 0.0, 0.0], limits.halfbit_s)
    assert tw.measure_10baset(t, data, limits).pulses == []


def test_a_pulse_behind_a_gap_shorter_than_an_idle_is_not_scored():
    limits = tw.Limits10.load()
    assert limits.idle_s == 150e-9
    # A 100 ns gap is not idle: the last data plateau and the pulse are one
    # transmission, which has no leaving transition, and the NLP the bench
    # meant to send is not scored at all.
    t, v = _manchester_nlp(limits.halfbit_s, gap=2)
    metrics = tw.measure_10baset(t, v, limits)
    assert metrics.pulses == [] and len(metrics.halfbits) == 8
    assert all(abs(abs(h.value) - 2.5) < 1e-9 for h in metrics.halfbits)
    # A 150 ns gap is the idle width, but its in-band part is shorter once the
    # ramps are left out; a 200 ns gap is the first that is idle.
    t, v = _manchester_nlp(limits.halfbit_s, gap=3)
    assert tw.measure_10baset(t, v, limits).pulses == []
    t, v = _manchester_nlp(limits.halfbit_s, gap=4)
    assert len(tw.measure_10baset(t, v, limits).pulses) == 1


def test_a_pulse_cut_by_the_trace_end_or_outside_half_again_is_not_scored():
    limits = tw.Limits10.load()
    t, v = _manchester_nlp(limits.halfbit_s, tail=0)
    assert tw.measure_10baset(t, v, limits).pulses == []
    # One 30 ns excursion: outside 0.5x to 1.5x of the 100 ns nominal width.
    t = [i * 0.5e-9 for i in range(2000)]
    v = [0.0] * 1300 + [2.5] * 60 + [0.0] * 640
    assert tw.measure_10baset(t, v, limits).pulses == []
    # A 400 ns excursion is not a pulse either.
    v = [0.0] * 600 + [2.5] * 800 + [0.0] * 600
    assert tw.measure_10baset(t, v, limits).pulses == []


def test_grade_10baset_fails_a_trace_without_its_expected_pulse():
    limits = tw.Limits10.load()
    assert limits.min_pulses == 1
    t, v = _manchester_nlp(limits.halfbit_s, tail=0)
    verdict = tw.grade_waveform_10baset(t, v, limits)
    assert not verdict.passed
    assert verdict.failures == ["row 14: only 0 link pulse(s) scored, at least 1 expected "
                                "(missing, merged into the data, or outside half again of the nominal width)"]
    t = [i * 1e-9 for i in range(2000)]
    flat = [0.0] * len(t)
    verdict = tw.grade_waveform_10baset(t, flat, limits)
    assert not verdict.passed and "only 0 half-bit sample(s)" in verdict.failures[0]
    assert "only 0 link pulse(s)" in verdict.failures[1]
    assert "no + plateau was scored" in verdict.failures[2]


def test_a_lone_pulse_trace_does_not_crash_the_two_level_finder():
    """A trace with no data has the idle as its bottom level, so no idle and no
    pulse can be told from it: the grade fails on what is missing instead of
    raising."""
    limits = tw.Limits10.load()
    t = [i * 1e-9 for i in range(1000)]
    v = [0.0] * 400 + [2.5] * 100 + [0.0] * 500
    verdict = tw.grade_waveform_10baset(t, v, limits)
    assert verdict.metrics.pulses == []
    assert not verdict.passed and "only 0 link pulse(s)" in verdict.failures[1]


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


def _campaign(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parent.parent / "tx-line-driver" / "campaign.py"
    spec = importlib.util.spec_from_file_location("tx_campaign", path)
    campaign = importlib.util.module_from_spec(spec)
    monkeypatch.setenv("GF180_PDK_PATH", str(tmp_path))  # never read: no PDK here
    spec.loader.exec_module(campaign)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path)
    return campaign


def test_negative_control_faults_change_the_sinks_or_the_one_bit(tmp_path, monkeypatch):
    """The controls plant their fault in the committed netlist or fragment by
    name; a netlist they no longer recognise is refused, never half-faulted."""
    campaign = _campaign(monkeypatch, tmp_path)
    sim = Path(__file__).resolve().parent.parent
    dut = (sim.parent / "design" / "netlist" / "tx_line_driver.spice").read_text().replace("\n+", " ")
    faulted = campaign.faulted_dut(dut, 0.95)
    changed = [l for l, f in zip(dut.splitlines(), faulted.splitlines(), strict=True) if l != f]
    assert len(changed) == 7 and all(l.split()[0].startswith(("XMoff100p", "XB100p")) for l in changed)
    assert " m=34.2" in faulted and "cnt=30.4" in faulted and "cnt=0.95" in faulted
    assert "XMoff100p txp vgp100 vss vss nfet_06v0" in faulted and any(l.startswith("XMoff100p ") and l.endswith(" m=34.2") for l in faulted.splitlines())
    assert any(l.startswith("XMoff100n ") and l.endswith(" m=36") for l in faulted.splitlines())
    assert "XB100n5 vgn100 t100_5 avdd txn vss txdrv_bit w=50u l=2u pw=100u pm=4 cnt=32" in faulted
    with pytest.raises(SystemExit):
        campaign.faulted_dut(dut.replace(" m=36", " m=35"), 0.95)
    fragment = (sim / "tx-driver-trim" / "testbench" / "tx_driver_trim.spice").read_text()
    stuck = campaign.faulted_fragment("trim", "stuck_bit_100_5", fragment)
    assert [f for l, f in zip(fragment.splitlines(), stuck.splitlines(), strict=True) if l != f] == [
        "Btb100_5 t100_5 0 V='{vdd_val}'"
    ]
    with pytest.raises(SystemExit):
        campaign.faulted_fragment("trim", "stuck_bit_100_9", fragment)


def test_control_table_grades_each_fault_against_its_baseline(tmp_path, monkeypatch):
    campaign = _campaign(monkeypatch, tmp_path)
    point = {"corner": "tt", "temp_c": 27.0, "vdd": 3.3}
    trim_pass = {"passed": True, "monotonic": True, "range_low_frac": 0.53, "range_high_frac": 0.46, "failures": []}
    trim_fail = {"passed": False, "monotonic": False, "range_low_frac": 0.0, "range_high_frac": 0.1,
                 "failures": ["row 10: + peak not monotonic at code 32: 1.4 V after 1.5 V"]}
    units = {
        "mlt3_tt_27c_3.30v": {"point": point, "status": "local (pass)", "measurements": {},
                              "row11": {"passed": True, "symmetry_pct": 100.6, "failures": []}},
        "mlt3_tt_27c_3.30v_p95": {"point": point, "status": "local (pass)", "measurements": {}, "fault": "p_current_0.95",
                                  "baseline": "mlt3_tt_27c_3.30v",
                                  "row11": {"passed": False, "symmetry_pct": 95.0, "failures": ["row 11: symmetry 95 % outside [98, 102] %"]}},
        "trim_tt_27c_3.30v": {"point": point, "status": "local (pass)", "measurements": {}, "trim": {"100": trim_pass}},
        "trim_tt_27c_3.30v_stuck5": {"point": point, "status": "local (pass)", "measurements": {}, "fault": "stuck_bit_100_5",
                                     "baseline": "trim_tt_27c_3.30v", "trim": {"100": trim_fail}},
        "mlt3_ff_125c_3.63v_p95": {"point": point, "status": "missing", "measurements": {}, "fault": "p_current_0.95",
                                   "baseline": "mlt3_ff_125c_3.63v"},
    }
    lines = campaign.control_lines(units)
    assert lines[0].startswith("| mlt3_tt_27c_3.30v_p95 | every 100-mode p sink at 0.95x its current | row 11 (symmetry 98-102 %) | "
                              "pass, 100.6 % | FAIL, 95 % | yes: row 11: symmetry 95 % outside [98, 102] % |")
    assert lines[1].startswith("| trim_tt_27c_3.30v_stuck5 | 100-mode trim bit 5 held at 1 | row 10 monotonicity alone | "
                              "pass, range 53.0 % / 46.0 %, monotonic yes | FAIL, range 0.0 % / 10.0 %, monotonic NO | yes: row 10: + peak not monotonic")
    assert "| not graded (baseline missing) |" in lines[2]
    # A baseline that does not pass, or a fault that is not caught, is said so.
    units["mlt3_tt_27c_3.30v"]["row11"]["passed"] = False
    assert "NO: the baseline does not pass" in campaign.control_lines(units)[0]
    units["mlt3_tt_27c_3.30v"]["row11"]["passed"] = True
    units["mlt3_tt_27c_3.30v_p95"]["row11"].update(passed=True, failures=[])
    assert "NO: the fault is not caught: none |" in campaign.control_lines(units)[0]
    # The stuck bit is graded on monotonicity alone: a baseline short on range
    # still counts, a non-monotonic one does not.
    trim_pass["passed"] = False
    assert "| yes: row 10: + peak not monotonic" in campaign.control_lines(units)[1]
    trim_pass["monotonic"] = False
    assert "NO: the baseline does not pass" in campaign.control_lines(units)[1]


def test_10baset_bench_stimulus_sends_one_positive_nlp_after_an_idle():
    """The bench's own PWL sources, taken as an ideal +/-2.5 V driver: the line
    is released after the data and the grader scores the one link pulse."""
    bench = Path(__file__).resolve().parent.parent / "tx-driver-10baset" / "testbench"
    fragment = (bench / "tx_driver_10baset.spice").read_text()
    sources = {}
    for line in fragment.splitlines():
        if line.startswith(("Vpon ", "Vnon ")):
            tokens = line[line.index("PWL(") + 4:line.rindex(")")].split()
            sources[line.split()[0]] = [(float(x.rstrip("n")) * 1e-9, 0.0 if y == "0" else 1.0)
                                        for x, y in zip(tokens[::2], tokens[1::2], strict=True)]

    def at(points, when):
        for (t0, y0), (t1, y1) in pairwise(points):
            if t0 <= when <= t1 and t1 > t0:
                return y0 + (y1 - y0) * (when - t0) / (t1 - t0)
        return points[-1][1]

    analyses = json.loads((bench / "tb.json").read_text())["analyses"]
    tran = next(a for a in analyses if a.startswith("tran ")).split()
    end = float(tran[2].rstrip("n")) * 1e-9
    t = [k * 0.5e-9 for k in range(int(end / 0.5e-9) + 1)]
    # ``non`` drives the MDI positive, ``pon`` negative.
    v = [2.5 * (at(sources["Vnon"], x) - at(sources["Vpon"], x)) for x in t]
    metrics = tw.measure_10baset(t, v, tw.Limits10.load())
    assert len(metrics.pulses) == 1
    assert metrics.pulses[0].value == pytest.approx(2.5)
    assert tw.grade_10baset(metrics, tw.Limits10.load()).passed


def test_campaign_record_tabulates_a_trim_unit_and_keeps_counts_apart(tmp_path, monkeypatch):
    campaign = _campaign(monkeypatch, tmp_path)
    sweep = _sweep(flip_at=40)
    verdict = tw.grade_trim(sweep, tw.LimitsTrim.load()).as_dict()
    measurements = {f"c{mode}_{code}_{pol}": value * scale
                    for mode, scale in (("100", 1), ("10", 2.5))
                    for pol, samples in (("pos", sweep.v_pos), ("neg", sweep.v_neg))
                    for code, value in enumerate(samples)}
    units = {"trim_tt_27c_3.30v": {"bench": "trim", "bias": "ideal", "point": {"corner": "tt", "temp_c": 27.0, "vdd": 3.3},
                                   "status": "local (passed)", "graded": True, "measurements": measurements, "trim": {"100": verdict}, "row26": {"passed": True, "failures": {}}, "check_failures": {}}}
    fleet = {"status": "error", "unit_count": 135, "passed": 0, "errored": 135, "timed_out": 0,
             "environment": {"remote": {"shards": [{"job_id": "j", "state": "failed",
                                                    "remote": {"error": "shared vCPU budget exceeded"}}]}}}
    units["trim_tt_27c_3.30v_stuck5"] = {**units["trim_tt_27c_3.30v"], "fault": "stuck_bit_100_5", "baseline": "trim_tt_27c_3.30v"}
    text = campaign.write_record({"trim+trim_real": fleet}, units, {"ideal": {}, "real": {}}, "why").read_text()
    assert "135 submitted / 0 passed / 135 errored / 0 timed out" in text
    assert "of which 2 are single local debug points" in text
    assert "| tt | 27 C | 3.3 V | 100 | NO |" in text
    assert "- trim_tt_27c_3.30v: row 10 mode 100:" in text
    # The faulted unit sits in the controls table, not the grid's.
    assert text.count("| tt | 27 C | 3.3 V | 100 | NO |") == 1
    assert "| trim_tt_27c_3.30v_stuck5 | 100-mode trim bit 5 held at 1 |" in text
    assert "Complete qualified fleet points, of 45: mlt3 0, 10baset 0, trim 0" in text
    assert "Complete qualified local diagnostic points: mlt3 0, 10baset 0, trim 1" in text
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records-no-fleet")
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
