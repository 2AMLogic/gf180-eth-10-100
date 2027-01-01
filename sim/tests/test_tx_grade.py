"""The one TX output grader both campaigns import (``sim/measure/tx_grade.py``,
issue #102): no PDK, no ngspice.

``sim/tx-line-driver/campaign.py`` and ``sim/bias-gen/campaign.py`` grade a
unit's outputs -- its scalar measurements and, for the traffic benches, its
MDI trace -- with the same two functions, so a real-bias unit and its
ideal-bias twin are graded alike. The bias campaign reaches them by import,
never by loading the TX campaign's command script: it stages, grades and
collects from a scratch checkout with that script absent.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from _synthetic import MLT3_HOLDS, level_stream, render
from measure import tx_grade
from measure import tx_waveform as tw

SIM = Path(__file__).resolve().parents[1]
REPO = SIM.parent
DT = 0.01e-9
UI = 8e-9
#: Not copied to the scratch checkout: outputs, and the machine-local PDK
#: override, which would name files the synthetic kit does not hold.
SCRATCH_IGNORED = ("records", "corners", "_build", "_selftest", "__pycache__", "pdk.local.json")


def campaign(sim: Path, name: str):
    """A campaign module loaded from ``sim/<name>/campaign.py`` by path, the
    way a collector is run. Importing one sets ``GF180_PDK_PATH`` and extends
    ``sys.path``; both are put back as they were, so later tests see neither."""
    spec = importlib.util.spec_from_file_location(f"{name.replace('-', '_')}_campaign", sim / name / "campaign.py")
    module = importlib.util.module_from_spec(spec)
    path, environ = list(sys.path), dict(os.environ)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = path
        os.environ.clear()
        os.environ.update(environ)
    return module


def synthetic_pdk(monkeypatch, tmp_path) -> None:
    """A synthetic variant directory holding the two files ``sim/pdk.json`` names."""
    config = json.loads((SIM / "pdk.json").read_text())
    root = tmp_path / "pdk" / config["default_variant"]
    for rel in (config["model_lib"], config["design_include"]):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("* synthetic model library\n")
    monkeypatch.setenv(f"{config['name'].upper()}_PDK_PATH", str(root))


def wrdata(t, v) -> str:
    return "".join(f"{x:.15e}\t{y:.15e}\n" for x, y in zip(t, v, strict=True))


def mlt3_trace(amplitude=1.0, edge_total=5e-9, p_level=None) -> str:
    """An MLT-3 stream of ``amplitude``-volt peaks and ``edge_total``-second
    full ramps (4 ns between 10 % and 90 % at the default), ``p_level`` volts
    at +1 when the two polarities are to differ."""
    volts = {-1: -amplitude, 0: 0.0, 1: amplitude if p_level is None else p_level}
    return wrdata(*render(level_stream(MLT3_HOLDS, ui=UI, edge_total=edge_total, tail=4e-9, volts=volts), DT))


def two_level(t, levels, halfbit) -> list[float]:
    """``levels``, one per half-bit, with a 0.4-half-bit linear edge at every change."""
    out = []
    for when in t:
        k = min(int(when // halfbit), len(levels) - 1)
        previous = levels[max(k - 1, 0)]
        frac = min(max((when - k * halfbit) / (0.4 * halfbit), 0.0), 1.0)
        out.append(previous + frac * (levels[k] - previous))
    return out


def tenbaset_trace(amplitude=2.5, pulse=2.5, halfbit=50e-9) -> str:
    """Ten Manchester half-bits at +/-``amplitude`` V, four half-bits of idle,
    one positive link pulse of ``pulse`` V and five more idle half-bits."""
    levels = [amplitude, -amplitude, -amplitude, amplitude, amplitude, -amplitude, amplitude, -amplitude, -amplitude, amplitude]
    levels += [0.0] * 4 + [pulse] * 2 + [0.0] * 5
    t = [i * 1e-9 for i in range(int(len(levels) * halfbit / 1e-9) + 1)]
    return wrdata(t, two_level(t, levels, halfbit))


def scheduled_traces(bias: str, pulse: float) -> dict[str, str]:
    """Each traffic bench's schedule under ``bias``: the pattern starts 40 ns
    after TX enable, Manchester runs 64 half-bits and its link pulse follows."""
    start = (tx_grade.T_EN_NS + tx_grade.STARTUP_NS[bias] + 40) * 1e-9
    levels = [2.5, -2.5] * 32 + [0.0] * 9 + [pulse] * 2 + [0.0] * 10
    t = [i * 1e-9 for i in range(len(levels) * 50 + 1)]
    ten = wrdata([0.0] + [start + x for x in t[1:]], two_level(t, levels, 50e-9))
    symbols = [level for level, length in tx_grade.MLT3_RUNS for _ in range(length)]
    volts = {-1: -1.0, 0: 0.0, 1: 0.95 if pulse != 2.5 else 1.0}
    times, values = render(level_stream(symbols, ui=UI, edge_total=5e-9, tail=4e-9, volts=volts), DT)
    return {"10baset": ten, "mlt3": wrdata([start + x for x in times], values)}


def ladder(mode: str, a=0.6, b=0.0127) -> tuple[list[float], list[float]]:
    """One mode's 64-code ladder: peaks ``nominal * (a + b * code)`` and their negatives."""
    nominal = tw.LimitsTrim.load().nominal(mode)
    pos = [nominal * (a + b * c) for c in range(64)]
    return pos, [-x for x in pos]


def sweep(a=0.6, b=0.0127) -> dict[str, float]:
    """The 256 trim measurements of the ladder in both modes."""
    m = {}
    for mode in ("100", "10"):
        for sign, values in zip(("pos", "neg"), ladder(mode, a, b), strict=True):
            for code, value in enumerate(values):
                m[f"c{mode}_{code}_{sign}"] = value
    return m


def write_unit(where: Path, measurements: dict[str, float], mdi: str | None = None) -> Path:
    """A unit's fleet outputs: its scalar measurements and, for a traffic bench, its MDI trace."""
    where.mkdir(parents=True)
    (where / "scalars.txt").write_text("".join(f"m_{k} = {v!r}\n" for k, v in measurements.items()))
    if mdi is not None:
        (where / "mdi.txt").write_text(mdi)
    return where


def test_an_mlt3_unit_is_graded_into_rows_9_11_12_and_its_first_emission(tmp_path):
    m = {"mdi_dis_pos": 1e-3, "mdi_dis_neg": -2e-3}
    result = tx_grade.grade_unit("mlt3", write_unit(tmp_path / "mlt3", m, mlt3_trace()), m, bias=None)
    assert set(result) == {"measurements", "row9", "row11", "row12", "first_emission", "limits_status"}
    assert result["measurements"] == m
    assert {result[row]["passed"] for row in ("row9", "row11", "row12")} == {True}
    assert (result["row9"]["peak_pos"], result["row9"]["peak_neg"]) == pytest.approx((1.0, 1.0))
    assert result["row11"]["symmetry_pct"] == pytest.approx(100.0)
    assert 3e-9 <= result["row12"]["rise_min"] <= result["row12"]["rise_max"] <= 5e-9
    assert result["row12"]["fall_min"] == pytest.approx(result["row12"]["rise_min"])
    assert result["row12"]["mismatch"] == pytest.approx(0.0)
    first = result["row9"]["holds"][0]
    assert result["first_emission"] == {"t": first["t"], "peak": abs(first["v"]), "in_window": True}
    assert result["limits_status"] == tw.Limits.load().status == "proposed"


def test_an_mlt3_fault_fails_the_row_that_names_it(tmp_path):
    m = {}
    diminished = tx_grade.grade_unit("mlt3", write_unit(tmp_path / "diminished", m, mlt3_trace(amplitude=0.9)), m, bias=None)
    assert [row for row in ("row9", "row11", "row12") if not diminished[row]["passed"]] == ["row9"]
    assert all(f.startswith("row 9:") for f in diminished["row9"]["failures"])
    assert diminished["first_emission"]["in_window"] is False
    asymmetric = tx_grade.grade_unit("mlt3", write_unit(tmp_path / "asymmetric", m, mlt3_trace(p_level=0.95)), m, bias=None)
    assert not asymmetric["row11"]["passed"] and asymmetric["row11"]["symmetry_pct"] == pytest.approx(95.0)
    assert asymmetric["row12"]["passed"]
    slow = tx_grade.grade_unit("mlt3", write_unit(tmp_path / "slow", m, mlt3_trace(edge_total=7.5e-9)), m, bias=None)
    assert [row for row in ("row9", "row11", "row12") if not slow[row]["passed"]] == ["row12"]
    assert (slow["row12"]["rise_min"], slow["row12"]["rise_max"]) == pytest.approx((6e-9, 6e-9))


def test_a_10baset_unit_is_graded_into_row_14_and_its_first_emission(tmp_path):
    m = {"mdi_dis_pos": 1e-3, "mdi_dis_neg": -2e-3}
    result = tx_grade.grade_unit("10baset", write_unit(tmp_path / "ok", m, tenbaset_trace()), m, bias=None)
    assert set(result) == {"measurements", "row14", "first_emission", "limits_status"}
    assert result["measurements"] == m
    row14 = result["row14"]
    assert row14["passed"] and row14["failures"] == []
    assert (row14["peak_pos"], row14["peak_neg"]) == pytest.approx((2.5, 2.5))
    assert row14["n_halfbits"] == 8 and row14["n_pulses"] == 1
    assert row14["pulse"] == "2.5 V" and [s["v"] for s in row14["pulse_samples"]] == pytest.approx([2.5])
    assert result["first_emission"]["peak"] == pytest.approx(2.5) and result["first_emission"]["in_window"] is True
    assert result["limits_status"] == tw.Limits10.load().status == "proposed"
    low = tx_grade.grade_unit("10baset", write_unit(tmp_path / "low", m, tenbaset_trace(pulse=2.1)), m, bias=None)
    assert not low["row14"]["passed"]
    assert [f.rsplit(" at t=", 1)[0] for f in low["row14"]["failures"]] == ["row 14: pulse sample 2.1 V"]


def test_first_emission_is_graded_from_the_bench_schedule_of_each_bias(tmp_path):
    """Both campaigns name only the bias: a weak first half-bit fails row 14."""
    halfbit = 50e-9
    levels = [0.0] * 104 + [1.8] + [-2.5, 2.5] * 31 + [-2.5] + [0.0] * 10 + [2.5] * 2 + [0.0] * 10
    t = [i * 1e-9 for i in range(int(len(levels) * halfbit / 1e-9) + 1)]
    m = {"ready10_min_error": 0.0, "ready10_max_error": 0.0, "ready10_late": 6e-3,
         "mdi_dis_pos": 1e-3, "mdi_dis_neg": -2e-3}
    unit = write_unit(tmp_path / "weak", m, wrdata([x + 40e-9 for x in t], two_level(t, levels, halfbit)))
    result = tx_grade.grade_unit("10baset", unit, m, bias="real")
    assert result["first_emission"] == {"t": pytest.approx(5.265e-6), "peak": pytest.approx(1.8), "in_window": False}
    assert any("boundary half-bit 1.8 V" in f for f in result["row14"]["failures"])
    unready = tx_grade.grade_unit("10baset", unit, {**m, "ready10_max_error": 0.2}, bias="real")
    assert any("reference not ready" in f for f in unready["row14"]["failures"])


@pytest.mark.parametrize(("bench", "mode", "row", "expected_mode_source"), [
    ("mlt3", "100", "row9", "PWL(0 {vdd_val} {(5199-speed_wait_ns)*1e-9} {vdd_val} {(5200-speed_wait_ns)*1e-9} 0)"),
    ("10baset", "10", "row14", "PWL(0 0 {(5199-speed_wait_ns)*1e-9} 0 {(5200-speed_wait_ns)*1e-9} {vdd_val})"),
])
def test_held_speed_change_checks_first_emission_and_inhibit(tmp_path, bench, mode, row, expected_mode_source):
    folder = SIM / f"bias-tx-{bench}" / "testbench"
    assert json.loads((folder / "tb.json").read_text())["params"]["speed_wait_ns"] == 2100
    assert f"Vmode mode10 0 {expected_mode_source}" in (folder / f"bias_tx_{bench}.spice").read_text()
    measurements = {f"ready{mode}_min_error": 0, f"ready{mode}_max_error": 0, f"ready{mode}_late": 2e-3,
                    "mdi_dis_pos": 0.01, "mdi_dis_neg": -0.01}
    trace = scheduled_traces("real", 2.5)[bench]
    unit = write_unit(tmp_path / bench, measurements, trace)
    good = tx_grade.grade_unit(bench, unit, measurements, bias="real")
    assert good[row]["passed"], good[row]["failures"]
    assert good["first_emission"]["in_window"]
    premature = tx_grade.grade_unit(bench, unit, {**measurements, "mdi_dis_neg": -0.02}, bias="real")
    assert not premature[row]["passed"] and "TX inhibited" in premature[row]["failures"][-1]
    if bench == "mlt3":
        data = [tuple(map(float, line.split())) for line in trace.splitlines()]
        weak = wrdata([t for t, _ in data], [0.2 * v if 5.27e-6 <= t <= 5.307e-6 else v for t, v in data])
        (unit / "mdi.txt").write_text(weak)
        bad = tx_grade.grade_unit(bench, unit, measurements, bias="real")
        assert not bad[row]["passed"]
        assert bad["first_emission"] is None or not bad["first_emission"]["in_window"]


def test_a_trim_unit_is_graded_in_both_modes_with_the_provisioning_guard_band():
    graded = tx_grade.grade_trim(sweep())
    assert list(graded) == ["100", "10"]
    for verdict in graded.values():
        assert isinstance(verdict, tw.VerdictTrim)
        assert verdict.passed and verdict.monotonic and verdict.failures == []
        assert verdict.guard_frac == tx_grade.GUARD_FRAC == 0.4
        assert verdict.code == 31
        assert verdict.range_low_frac == pytest.approx(0.4) and verdict.largest_step_frac < 0.016
        assert verdict.limits_status == "proposed"


def test_a_non_monotonic_trim_code_fails_and_a_skewed_ladder_provisions_no_code():
    dipped = sweep()
    for mode in ("100", "10"):
        dipped[f"c{mode}_40_pos"] *= 0.9
    graded = tx_grade.grade_trim(dipped)
    assert [not v.passed and not v.monotonic for v in graded.values()] == [True, True]
    assert all(any(f.startswith("row 10: + peak not monotonic at code 40:") for f in v.failures) for v in graded.values())
    skewed = {k: (v * 1.5 if k.endswith("_neg") else v) for k, v in sweep().items()}
    assert [v.code for v in tx_grade.grade_trim(skewed).values()] == [None, None]


def test_both_campaigns_import_the_one_grader():
    """The trim and the traffic grading both collectors run is this module's,
    so a real-bias unit and its ideal-bias twin cannot be graded apart."""
    for name in ("tx-line-driver", "bias-gen"):
        module = campaign(SIM, name)
        assert module.grade_unit is tx_grade.grade_unit
        assert module.grade_trim is tx_grade.grade_trim
    assert campaign(SIM, "tx-line-driver").GUARD_FRAC == tx_grade.GUARD_FRAC == 0.4


def test_loading_a_campaign_leaves_the_environment_and_import_path_alone(monkeypatch):
    """A campaign left behind would point later PDK checks at its own default kit."""
    monkeypatch.delenv("GF180_PDK_PATH", raising=False)
    path = list(sys.path)
    for name in ("tx-line-driver", "bias-gen"):
        campaign(SIM, name)
    assert "GF180_PDK_PATH" not in os.environ
    assert sys.path == path


def record_fleet_run(bias, group: str) -> None:
    """The launch record, report and receipts a run of ``group`` leaves for the
    units whose outputs are in place."""
    request = bias.BUILD / f"{group}.request.json"
    run = bias.BUILD / f"run-{group}"
    (bias.BUILD / f"launch-{group}.json").write_text(
        json.dumps({"request": request.name, "request_sha256": bias.batch.request_identity(request), "run": run.name}))
    staged = json.loads((bias.BUILD / "units.json").read_text())
    units = []
    for tree in (run / "out").iterdir():
        digest = bias.file_sha256(bias.BUILD / "stage" / f"{tree.name}.spice")
        unit = {"id": tree.name, "status": "pass", "exit_code": 0, "deck_sha256": digest,
                "outputs": bias.outputs_of(staged[tree.name]["experiment"]), "missing_outputs": []}
        (tree / "unit.json").write_text(json.dumps({
            "key": {"deck": f"{tree.name}.spice", "deck_sha256": digest, "includes": staged[tree.name]["includes"], "outputs": unit["outputs"]},
            "output_sha256": {p.name: bias.file_sha256(p) for p in tree.iterdir() if p.suffix == ".txt"}, "result": unit}))
        units.append(unit)
    stamp = json.loads(request.read_text())["models"]["pdk_expect"]["stamp_sha256"]  # as require_pdk_match holds it
    worker = {"worker_environment": {"pdk": {"stamp_sha256": stamp}}}
    (run / "report.json").write_text(json.dumps({"units": units, "environment": {"remote": worker}}))


def test_the_bias_campaign_stages_and_collects_with_the_tx_campaign_script_absent(tmp_path, monkeypatch):
    """The bias campaign used to load the TX campaign's command script by path
    to reach its grader, so its help, staging and collection all needed it."""
    scratch = tmp_path / "scratch"
    for rel in ("sim", "design"):
        shutil.copytree(REPO / rel, scratch / rel, ignore=shutil.ignore_patterns(*SCRATCH_IGNORED))
    (scratch / "sim" / "tx-line-driver" / "campaign.py").unlink()
    script = scratch / "sim" / "bias-gen" / "campaign.py"
    helped = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, check=False)
    assert helped.returncode == 0, helped.stderr
    assert "collect" in helped.stdout
    synthetic_pdk(monkeypatch, tmp_path)
    (Path(os.environ["GF180_PDK_PATH"]) / "SOURCES").write_text("open_pdks synthetic\n")
    bias = campaign(scratch / "sim", "bias-gen")
    bias.stage(None)
    units = json.loads((bias.BUILD / "units.json").read_text())
    assert len(units) == 81 * 4 + 81 * 2 + 81 * 2 + 108 + 8
    point = bias.typ_point()
    trims = {"bias-tx-trim": sweep(), "tx-driver-trim": sweep(0.6, 0.0140)}
    ready = {f"ready{mode}_{name}": value for mode in ("100", "10")
             for name, value in (("min_error", 0.0), ("max_error", 0.0), ("late", 2e-3))}
    trims["bias-tx-trim"] |= ready
    for experiment, measurements in trims.items():
        write_unit(bias.BUILD / "run-trim" / "out" / f"{experiment}_{point.corner_id}",
                   {**measurements, "transient_end": bias.stop_time_s(experiment)})
    real, ideal = scheduled_traces("real", 2.1), scheduled_traces("ideal", 2.5)
    traffic = {"bias-tx-mlt3": real["mlt3"], "tx-driver-mlt3": ideal["mlt3"],
               "bias-tx-10baset": real["10baset"], "tx-driver-10baset": ideal["10baset"]}
    for experiment, trace in traffic.items():
        run = "run-traffic" if experiment.startswith("bias-") else "run-typ"
        stop = bias.stop_time_s(experiment)
        last_t, last_v = map(float, trace.splitlines()[-1].split())
        assert last_t <= stop
        if last_t < stop:  # idle to the requested end
            trace += wrdata([stop], [last_v])
        write_unit(bias.BUILD / run / "out" / f"{experiment}_{point.corner_id}",
                   {"mdi_dis_pos": 1e-3, "mdi_dis_neg": -2e-3, "transient_end": stop, **ready}, trace)
    # the reference calibration: the sweep selects the staged code (0), without which no real-bias sweep counts
    op = {f"{name}_{c}": 2.4e-3 + 1e-5 * c for name in ("r100", "rrx") for c in range(32)}
    write_unit(bias.BUILD / "run-bias" / "out" / f"bias-gen-op_{point.corner_id}", op)
    for group in ("bias", "trim", "typ", "traffic"):
        record_fleet_run(bias, group)
    graded = bias.load_units()
    limits = tw.LimitsTrim.load()
    expected = {mode: tw.grade_trim(tw.TrimSweep(mode, *ladder(mode)), limits, guard_frac=0.4).as_dict()
                for mode in ("100", "10")}
    assert expected["100"]["passed"] and expected["100"]["code"] == 31
    assert graded[f"bias-tx-trim_{point.corner_id}"]["trim"] == expected
    assert {v["code"] for v in graded[f"tx-driver-trim_{point.corner_id}"]["trim"].values()} == {29}
    assert [graded[f"{e}_{point.corner_id}"]["row11"]["passed"] for e in ("bias-tx-mlt3", "tx-driver-mlt3")] == [False, True]
    assert [graded[f"{e}_{point.corner_id}"]["row14"]["passed"] for e in ("bias-tx-10baset", "tx-driver-10baset")] == [False, True]
    assert graded[f"bias-gen-op_{point.corner_id}"]["rtrim_sweep"]["code"] == 0
    assert bias.collect("graded with the TX campaign script absent") == 0

    # a run cut short of its requested end is recorded against its unit and not counted
    uid = f"bias-tx-10baset_{point.corner_id}"
    tree = bias.BUILD / "run-traffic" / "out" / uid
    whole = (tree / "mdi.txt").read_text().splitlines(keepends=True)
    scalars = (tree / "scalars.txt").read_text()
    stop = bias.stop_time_s("bias-tx-10baset")
    for cut, end, why in ((9.1e-6, 9.1e-6, "transient stopped"), (6.0e-6, 6.0e-6, "transient stopped"),
                          (9.1e-6, stop, "MDI waveform stopped"), (6.0e-6, stop, "MDI waveform stopped")):
        (tree / "mdi.txt").write_text("".join(x for x in whole if float(x.split()[0]) <= cut))
        (tree / "scalars.txt").write_text(scalars.replace(f"m_transient_end = {stop!r}", f"m_transient_end = {end!r}"))
        record_fleet_run(bias, "traffic")
        cut_units = bias.load_units()
        assert why in cut_units[uid]["traffic_error"] and "row14" not in cut_units[uid]
        assert "row11" in cut_units[f"bias-tx-mlt3_{point.corner_id}"]
        codes = bias.codes_of(cut_units)
        lines = bias.traffic_lines(cut_units, codes, bias.traffic_reference_codes(cut_units))
        assert "| 10baset | tt | row14 | 0 / 0 | none |" in lines
        assert any(x.startswith(f"- Traffic unit not graded, {bias.cid(cut_units[uid])} ") for x in lines)
    (record,) = bias.RECORDS.glob("*.json")
    assert json.loads(record.read_text())["codes"] == {"real": {point.corner.name: {"100": 31, "10": 31}},
                                                       "ideal": {point.corner.name: {"100": 29, "10": 29}}}
    markdown = record.with_suffix(".md").read_text()
    assert f"| {point.corner.name} | 100 | 31 | 29 | 1 / 1 | 1 / 1 |" in markdown
    assert "graded with the TX campaign script absent" in markdown
