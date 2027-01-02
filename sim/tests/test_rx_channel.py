"""The receive front end through the channel (issue #55): the committed benches
are what their generator writes and say what they are, the stimulus is the
golden model's scrambled MLT-3, and the grader finds the best phase, the eye
and a moved threshold on a waveform it can check by hand.

The simulator tests need ``ngspice``, the ``gf180mcuD`` PDK and the toolchain
``sim/toolchain.json`` pins; when any is absent they skip with the reason.
The one that runs uses a single PVT point on this host, the single-corner
probe the dispatch rules allow; the transient benches' 45-point grids go to
the batch fleet through ``sim/rx-front-end/campaign.py``.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import math
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
REPO = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))
sys.path.insert(0, str(SIM_DIR / "rx-front-end"))

from measure import rx_eye as eye  # noqa: E402
from measure import rx_pattern as pat  # noqa: E402

from harness import pdk, runner, testbench, toolchain  # noqa: E402
from harness.corners import PvtPoint, resolve_corners  # noqa: E402
from harness.pdk import PdkConfigError, PdkNotFound  # noqa: E402

EXPERIMENTS = ("rx-fe-ac-grid", "rx-fe-direct", "rx-fe-chan", "rx-fe-line-direct", "rx-fe-line-chan", "rx-fe-terminal")
FRAGMENTS = {"rx-fe-ac-grid": "rx_fe_dc_ac.spice", "rx-fe-direct": "rx_fe_direct.spice", "rx-fe-chan": "rx_fe_chan.spice",
             "rx-fe-line-direct": "rx_fe_line_direct.spice", "rx-fe-line-chan": "rx_fe_line_chan.spice",
             "rx-fe-terminal": "rx_fe_terminal.spice"}
simulator = pytest.mark.simulator


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_benches_rx", SIM_DIR / "rx-front-end" / "gen_benches.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen = load_generator()
    gen.generate_all(tmp_path)
    for experiment in EXPERIMENTS:
        committed = SIM_DIR / experiment / "testbench"
        for name in ("tb.json", FRAGMENTS[experiment]):
            assert (tmp_path / experiment / "testbench" / name).read_text() == (committed / name).read_text(), (
                f"{experiment}/{name} was edited by hand; re-run sim/rx-front-end/gen_benches.py")


def test_the_benches_are_labelled_as_schematic_evidence_with_their_ideal_elements():
    for experiment in EXPERIMENTS:
        tb = testbench.load(SIM_DIR / experiment)
        assert tb.netlist_provenance == "schematic" and "no spec row" in tb.claim and "not claimed" in tb.claim
        assert "row 17" in tb.claim
        assert tb.supply_tolerance == 0.1 and tb.temperatures_c == (-40.0, 27.0, 125.0) and tuple(tb.corners) == ("mos",)
        assert tb.evidence.record_kind == "characterization"
        assert tb.netlist.name == FRAGMENTS[experiment]
        text = tb.captured_netlist().decode()
        assert "scores no row" in text
        if experiment.startswith("rx-fe-line"):
            assert "eth_xfmr_ct" in text and "Cpin_p rxp vss 100f" in text and "eth_rx_fe" not in text
            assert [p.name for p in tb.subckt_paths][-1] in ("channel_cat5.spice", "thevenin_launch.spice")
            continue
        assert "IDEAL" in tb.evidence.extra["ideal_bias"]
        assert "IDEAL" in text and "bias generator" in text
        assert tb.subckt_paths[-1].name == "eth_rx_fe.spice", "the DUT is the last shared subcircuit"
    ac = testbench.load(SIM_DIR / "rx-fe-ac-grid")
    assert "tracking" in ac.evidence.extra["ideal_reference"] and "450 mV" in ac.evidence.extra["ideal_reference"]
    assert 2 * 0.225 == eye.VTH, "the benches' reference span is the grader's threshold"
    for experiment in ("rx-fe-direct", "rx-fe-chan", "rx-fe-terminal"):
        tb = testbench.load(SIM_DIR / experiment)
        assert "tracking" in tb.evidence.extra["ideal_reference"]
    for experiment in ("rx-fe-direct", "rx-fe-chan"):
        tb = testbench.load(SIM_DIR / experiment)
        assert "outputs" not in tb.params
        analyses = " ".join(tb.analyses)
        assert "set interp" in analyses and analyses.index("tran 1n") < analyses.index("wrdata eye.txt")
        assert "d00 = v(sp00) + 3*v(sn00)" in analyses and "vd00 = v(eqp00)-v(eqn00)" in analyses and "dx = v(spx)" in analyses
        text = tb.captured_netlist().decode()
        assert text.count(" eth_rx_fe\n") == 5, "four boost codes and the control instance"
        # The control's reference pair is swapped against the codes' pairs.
        assert "Brefp_x vrefp_x 0 V='0.5*(v(eqpx)+v(eqnx))-0.225'" in text
        assert "Brefp_11 vrefp_11 0 V='0.5*(v(eqp11)+v(eqn11))+0.225'" in text
        assert "Xch mdi rxl eth_tp_cat5 len_m={len_m}" in text if experiment == "rx-fe-chan" else "Xsrc rxl 0 in 0" in text


def test_the_terminal_bench_checks_the_d10_limits_of_both_stages():
    tb = testbench.load(SIM_DIR / "rx-fe-terminal")
    for name, limit in (("vgs_mfp_max", 6.0), ("vgb_mfp_max", 6.0), ("vds_mfp_max", 6.6), ("vgb_mep_max", 3.63), ("vds_mep_max", 3.63),
                        ("vgs_mfn_min", -6.0), ("vgd_men_min", -3.63)):
        assert tb.checks[name]["max" if limit > 0 else "min"] == limit, name
    for name in ("vbs_mfp_max", "vbd_mep_max"):
        assert tb.checks[name] == {"max": 0.3, "description": tb.checks[name]["description"]}
    assert tb.checks["vbd_mep_min"]["min"] == -3.63 and tb.checks["vbs_mfp_min"]["min"] == -6.6
    for name in tb.checks:
        assert name in tb.measure, name
    # Row 26's excursion record (issue #64): each equalizer drain's rise above AVDD,
    # its two durations, and the pair's diode currents.
    for tag in ("mep", "men"):
        assert tb.measure[f"over_{tag}_max_v"] == f"vecmax(v(eqp)-v(avdd))".replace("eqp", {"mep": "eqp", "men": "eqn"}[tag])
        assert tb.measure[f"over_{tag}_ns"] == f"vecmax(integ(v({ {'mep': 'eqp', 'men': 'eqn'}[tag] }) > v(avdd)))*1e9"
        assert tb.measure[f"over_{tag}_stress_ns"].startswith(f"vecmax(integ(v({ {'mep': 'eqp', 'men': 'eqn'}[tag] })-v(avdd) > ")
        for term, param in (("ijbd", "ibd"), ("ijbs", "ibs")):
            assert tb.measure[f"{term}_{tag}_min_a"] == f"vecmin(@m.xd00.xm{tag[1:]}.m0[{param}])", term
            assert tb.measure[f"{term}_{tag}_max_a"] == f"vecmax(@m.xd00.xm{tag[1:]}.m0[{param}])", term
    assert tb.evidence.extra["excursions"].startswith("row 26's duration and junction current")
    text = tb.captured_netlist().decode()
    assert "Bin in 0 V='(1-mode10)*v(n100)+mode10*v(n10)'" in text and "ap10={2.8}" in text and "ap100={1.05}" in text


def test_the_stimulus_is_the_golden_models_scrambled_mlt3_and_repeats_after_four_periods():
    sys.path.insert(0, str(REPO / "verification"))
    import pcs_line_model as line
    levels = pat.scrambled_mlt3(8 * pat.SCRAMBLER_PERIOD)
    transmitter = line.Transmitter()
    groups = 4 * pat.SCRAMBLER_PERIOD // 5
    transmitter.send_symbols(["I"] * groups)
    assert levels[:5 * groups] == [step.level for step in transmitter.drain()]
    scrambled, _ = line.scramble([1] * pat.SCRAMBLER_PERIOD, line.SCRAMBLER_RESET_STATE)
    assert sum(scrambled) == 1023, "an odd number of ones per period toggles NRZI"
    assert levels[:pat.SCRAMBLER_PERIOD] != levels[pat.SCRAMBLER_PERIOD:2 * pat.SCRAMBLER_PERIOD]
    assert levels[:4 * pat.SCRAMBLER_PERIOD] == levels[4 * pat.SCRAMBLER_PERIOD:], "the levels repeat after 8188 bits"
    assert set(levels) == {-1, 0, 1}
    points = pat.trapezoid(levels[:9], pat.UI_NS, pat.EDGE_NS, pat.T0_NS)
    assert points[0] == (0.0, 0) and all(a < b for (a, _), (b, _) in zip(points, points[1:]))
    # Every change of level is a ramp centred on the UI boundary.
    for k in range(1, 9):
        if levels[k] != levels[k - 1]:
            assert (pat.T0_NS + k * pat.UI_NS - pat.EDGE_NS / 2, levels[k - 1]) in points
            assert (pat.T0_NS + k * pat.UI_NS + pat.EDGE_NS / 2, levels[k]) in points
    manchester = pat.manchester_levels(1)
    assert manchester[:8] == [1, -1] * 4 and manchester[16:24] == [-1, 1] * 4 and manchester[32:36] == [-1, 1, 1, -1]
    assert manchester[-2:] == [1, -1] and len(manchester) == 64
    lines = pat.pwl("Vin", "in 0", points, "ap")
    assert lines[0].startswith("Vin in 0 PWL(0n 0 ") and lines[-1] == "+)" and all(l.startswith("+ ") for l in lines[1:-1])
    assert "{-1*ap}" in " ".join(lines)
    start, stop = pat.pattern_window()
    assert start == pat.T0_NS + pat.SCORED_BITS * pat.UI_NS - 24 and stop == pat.T0_NS + pat.LAUNCHED_BITS * pat.UI_NS + 16


def synthetic(levels: list[int], latency_ns: float, vdd: float, amplitude: float, ui_ns: float = 8.0, t0_ns: float = 16392.0):
    """A 1 ns ``wrdata`` record of the grader's nine vectors for ``levels``
    sliced by ideal comparators: the slicer input is the inverted level with
    a 1 ns linear edge around each UI boundary (after ``latency_ns``), the
    four codes share it, and the slicer outputs follow the thresholds with a
    1 ns delay; the control column ``dx`` is the same with the reference pair
    swapped. Times are in ns."""
    tstart, tstop = t0_ns - 24, t0_ns + len(levels) * ui_ns + latency_ns + 24
    times = [float(tstart + i) for i in range(int(tstop - tstart))]

    def level_at(t: float) -> float:
        k = math.floor((t - latency_ns - t0_ns) / ui_ns) + 1
        into = (t - latency_ns - t0_ns) - (k - 1) * ui_ns
        if k < 1 or k > len(levels):
            return 0.0
        previous = levels[k - 2] if k > 1 else 0
        if into < 1.0:
            return previous + (levels[k - 1] - previous) * into
        return float(levels[k - 1])

    vd = [-amplitude * level_at(t) for t in times]

    def slicers(swap: bool) -> list[float]:
        out = []
        for s in vd:
            sp, sn = (s < eye.VTH, s > -eye.VTH) if swap else (s < -eye.VTH, s > eye.VTH)
            out.append(vdd * sp + 3 * vdd * sn)
        return [out[0]] + out[:-1]

    columns = {f"d{tag}": slicers(False) for tag in ("00", "01", "10", "11")}
    columns["dx"] = slicers(True)
    columns.update({f"vd{tag}": vd for tag in ("00", "01", "10", "11")})
    return times, columns


def test_the_grader_finds_the_phase_the_eye_and_a_moved_threshold():
    levels = pat.scrambled_mlt3(pat.LAUNCHED_BITS)[pat.SCORED_BITS:]
    t0 = (pat.T0_NS + pat.SCORED_BITS * pat.UI_NS) * 1e-9
    times, columns = synthetic(levels, latency_ns=533.0, vdd=3.3, amplitude=0.8)
    result = eye.grade_unit([t * 1e-9 for t in times], {k: list(v) for k, v in columns.items()}, levels, 3.3, (515.0, 575.0), t0_s=t0)
    assert 531.0 <= result["latency_ns"] <= 536.0, result["latency_ns"]
    for code in ("00", "01", "10", "11"):
        assert result["codes"][code]["sequence"]["errors"] == 0
        assert result["codes"][code]["sequence"]["errors_by_phase"].count(0) >= 6, "the 1 ns edges leave most of the UI open"
        e = result["codes"][code]["eye"]
        assert 0.75 < e["height_v"] <= 0.8 + 1e-9 and abs(e["height_norm"] - e["height_v"] / e["amplitude_v"]) < 1e-12
        assert 4.0 <= e["eye_width_ns"] <= 7.0, "the 1 ns edges leave most of the UI open"
        assert 0.1 < e["margin_v"] <= eye.VTH + 1e-9 and e["slicing_width_ns"] >= 3.0, "the zero level sits VTH from the thresholds"
    zeros = levels.count(0)
    assert result["control"]["errors"] == zeros, "with the reference swapped both slicers fire on every zero level and only there"
    assert set(result["control"]["errors_by_phase"]) == {zeros}
    assert result["control"]["both_high"] == zeros
    # With the thresholds on the far side of the zero level the grader does not
    # invent a passing phase, and with the eye shut it reports a shut eye.
    times, columns = synthetic(levels, latency_ns=533.0, vdd=3.3, amplitude=0.1)
    shut = eye.grade_unit([t * 1e-9 for t in times], {k: list(v) for k, v in columns.items()}, levels, 3.3, (515.0, 575.0), t0_s=t0)
    assert all(0.09 < shut["codes"][c]["eye"]["height_v"] <= 0.1 and shut["codes"][c]["eye"]["margin_v"] < 0 for c in ("00", "11"))
    assert all(shut["codes"][c]["sequence"]["errors"] > 0.3 * len(levels) for c in ("00", "11"))


def test_the_wrdata_reader_and_the_decoder_refuse_what_they_cannot_grade(tmp_path):
    path = tmp_path / "eye.txt"
    path.write_text("0 0 0 0\n1e-09 1 1e-09 2\n2e-09 3 2e-09 4\n")
    times, columns = eye.load_wrdata(path, 2)
    assert times == [0.0, 1e-09, 2e-09] and columns == [[0.0, 1.0, 3.0], [0.0, 2.0, 4.0]]
    with pytest.raises(eye.WaveformError, match="not uniform"):
        path.write_text("0 0 0 0\n1e-09 1 1e-09 2\n3e-09 3 3e-09 4\n")
        eye.load_wrdata(path, 2)
    with pytest.raises(eye.WaveformError, match="needs 4"):
        path.write_text("0 0 0 0\n1e-09 1\n")
        eye.load_wrdata(path, 2)
    with pytest.raises(eye.WaveformError, match="its own time"):
        path.write_text("0 0 0 0\n1e-09 1 2e-09 2\n")
        eye.load_wrdata(path, 2)
    assert eye.decode(0.0, 3.3) == 0 and eye.decode(3.25, 3.3) == 1 and eye.decode(9.75, 3.3) == -1
    assert eye.decode(13.0, 3.3) is None and eye.decode(1.0, 3.3) == 0


def require_tools():
    if runner.shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    try:
        found = pdk.find_pdk()
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(f"the gf180mcuD PDK is not installed: {exc}")
    drifts = toolchain.check(found.version, runner.ngspice_version(), sys.version.split()[0])
    if drifts:
        pytest.skip("the pinned toolchain (sim/toolchain.json) is not satisfied: " + "; ".join(str(d) for d in drifts))
    return found


def test_the_terminal_bench_saves_every_device_current_it_reduces():
    """Without a save by name before the transient, ngspice keeps only the last
    point of a device current and its extrema are that point."""
    doc = json.loads((SIM_DIR / "rx-fe-terminal" / "testbench" / "tb.json").read_text())
    *before, transient = doc["analyses"]
    assert transient.startswith("tran ")
    saved = {name for line in before for name in line.split()[1:]}
    reduced = {name for expr in doc["measure"].values() for name in re.findall(r"@[\w.]+\[\w+\]", expr)}
    assert "all" in saved and len(reduced) == 8 and reduced <= saved
    assert {name for name in reduced if f"length({name})" in doc["measure"].values()} == reduced


@simulator
@pytest.mark.parametrize(("mode10", "launch"), ((1, 2.80), (0, 1.05)))
def test_the_terminal_bench_at_one_point_keeps_both_stages_inside_the_d10_limits(tmp_path, mode10, launch):
    gen = load_generator()
    gen.generate_all(tmp_path / "all")
    directory = tmp_path / "all" / "rx-fe-terminal" / "testbench"
    doc = json.loads((directory / "tb.json").read_text())
    doc["subckts"] = [str((SIM_DIR / "rx-fe-terminal" / "testbench" / entry).resolve()) for entry in doc["subckts"]]
    (directory / "tb.json").write_text(json.dumps(doc, indent=2) + "\n")
    tb = testbench.load(directory)
    testbench.freeze(tb, tmp_path / "frozen")
    found = require_tools()
    point = PvtPoint(resolve_corners(["tt"])[0], 27.0, 3.63)
    variant = dataclasses.replace(tb, params=dict(tb.params, mode10=str(mode10)))
    result = runner.run_point(variant, found, point, tmp_path / "run", num_threads=1)
    assert result.status == "ok", result.message
    m = result.measurements
    assert len(m) == len(tb.measure)
    # The pin reaches the spec's ideal peaks, 4.16 V at 1.05 V and 5.03 V at
    # 2.80 V: the 100 ohm source into the transformer's 99.8 ohm pair.
    assert abs(m["vpin_p_max"] - 3.63 - launch * 101.2 / 201.2) < 0.1, m["vpin_p_max"]
    assert abs(m["vgb_mfp_max"] - m["vpin_p_max"]) < 1e-6, "the followers' gates are the pins"
    for term in ("vgs", "vgd", "vgb", "vds"):
        assert abs(m[f"{term}_mfp_max"]) <= 6.0 and abs(m[f"{term}_mfp_min"]) <= 6.0
        assert abs(m[f"{term}_mep_max"]) <= 3.63 and abs(m[f"{term}_mep_min"]) <= 3.63
    outside = [name for name, spec in tb.checks.items()
               if ("max" in spec and m[name] > spec["max"]) or ("min" in spec and m[name] < spec["min"])]
    assert outside == [], outside
    # Every reduced device current holds the whole run, not its last point.
    assert m[gen.TIME_POINTS] > 1000 and {m[name] for name in gen.CURRENT_HISTORIES} == {m[gen.TIME_POINTS]}
    # The bleeds of issue #64 hold the cut-off output below the rail, so neither
    # equalizer drain rises above AVDD at all: the row 26 excursion is empty and
    # its junction currents are the reverse leakage of picoamperes.
    for tag in ("mep", "men"):
        assert m[f"over_{tag}_max_v"] < -0.02 and m[f"over_{tag}_ns"] == 0 and m[f"over_{tag}_stress_ns"] == 0, tag
        assert m[f"ijbd_{tag}_min_a"] < m[f"ijbd_{tag}_max_a"] and m[f"ijbs_{tag}_min_a"] < m[f"ijbs_{tag}_max_a"], tag
        assert m[f"ijbd_{tag}_max_a"] <= 0 < 1e-9 and m[f"ijbs_{tag}_max_a"] <= 0 < 1e-9, tag
