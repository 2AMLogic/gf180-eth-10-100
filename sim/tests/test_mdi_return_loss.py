"""The MDI return-loss bench of issue #68 (spec row 16), biased by the generator
(issue #134): the committed bench is what its generator writes, it is labelled as
the interim schematic evidence it is, its bias comes from `bias_gen` and the
bandgap rather than ideal currents, and on the pinned toolchain one PVT point
reads the calibration and negative-control loads correctly.

The simulator test needs ``ngspice``, the ``gf180mcuD`` PDK and the toolchain
``sim/toolchain.json`` pins; when any is absent it skips with the reason.
It runs one PVT point (``tt``, 27 C, 3.3 V) with a shortened capacitance sweep.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from harness import pdk, runner, testbench, toolchain
from harness.corners import PvtPoint, resolve_corners
from harness.pdk import PdkConfigError, PdkNotFound

SIM_DIR = Path(__file__).resolve().parents[1]
EXPERIMENT = SIM_DIR / "mdi-return-loss"


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_mdi_rl", EXPERIMENT / "gen_tb.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_bench_is_what_the_generator_writes():
    for name, text in load_generator().outputs().items():
        assert (EXPERIMENT / "testbench" / name).read_text() == text, (
            f"{name} is stale or hand-edited; run sim/mdi-return-loss/gen_tb.py")


def test_the_bench_is_labelled_interim_and_keeps_its_controls():
    tb = testbench.load(EXPERIMENT)
    assert "scores no row" in tb.claim and "interim" in tb.claim
    assert tb.checks["tx_rl_min_db"]["min"] == tb.checks["rx_rl_min_db"]["min"] == 12.0
    assert tb.checks["cal_rl_min_db"]["min"] == 40.0
    assert (tb.checks["neg_rl_min_db"]["min"], tb.checks["neg_rl_max_db"]["max"]) == (9.3, 9.7)


def test_typical_reference_code_matches_the_recorded_calibration():
    record = SIM_DIR / "bias-gen/records/20261229-084701-0b8c5d8.json"
    sweep = json.loads(record.read_text())["units"]["bias-gen-op_tt_27c_3.30v"]["rtrim_sweep"]
    assert sweep["monotonic"] and load_generator().RTRIM_TT == sweep["code"]


def test_the_bias_comes_from_the_generator_and_the_bandgap():
    tb = testbench.load(EXPERIMENT)
    names = [path.name for path in tb.subckt_paths]
    assert {"bandgap_top.inc.spice", "bias_gen.spice", "tx_line_driver.spice", "eth_rx_fe.spice"} <= set(names)
    assert "wnflag=1" in tb.options
    fragment = tb.include_path.read_text()
    assert not any(line.startswith(("Iaref", "Ibref", "Iaib", "Ibib")) for line in fragment.splitlines())
    for net in "ab":
        assert f"X{net}bg {net}_bvdd vss {net}_vref bandgap_top" in fragment
        assert (f"X{net}bias {net}_bvdd vss {net}_vref mode10 {net}_iref100 {net}_iref10 "
                f"{net}_ibias {net}_rt0 {net}_rt1 {net}_rt2 {net}_rt3 {net}_rt4 bias_gen") in fragment
        assert f"V{net}rt4 {net}_rt4 0 {{vdd_val}}" in fragment and f"V{net}rt0 {net}_rt0 0 0" in fragment, "the tt reference code 18"
        assert f"+0.225'" in fragment and f"-0.225'" in fragment
    assert "0.06" not in fragment
    assert "vrefp/vrefn = equalizer CM +/- 0.225 V" in tb.evidence.extra["ideal_elements"]


@pytest.mark.simulator
def test_one_point_reads_the_control_loads(tmp_path):
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip("ngspice not found")
    try:
        found = pdk.find_pdk()
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(str(exc))
    drifts = toolchain.check(found.version, runner.ngspice_version(), "3.11",
                             toolchain.load_pins())
    if drifts:
        pytest.skip("toolchain drift: " + "; ".join(str(d) for d in drifts))
    tb = testbench.load(EXPERIMENT)
    top = load_generator().C_TOP_PF
    short = tuple(a.replace(f"const.cpf <= {top}", "const.cpf <= 1") for a in tb.analyses)
    assert short != tb.analyses
    point = PvtPoint(resolve_corners(["tt"])[0], 27.0, 3.3)
    result = runner.run_point(dataclasses.replace(tb, analyses=short), found, point, tmp_path)
    assert result.status == "ok", result.message
    values = result.measurements
    assert values["cal_rl_min_db"] >= 40.0
    assert values["neg_rl_min_db"] == pytest.approx(9.54, abs=0.02)
    assert values["neg_rl_max_db"] == pytest.approx(9.54, abs=0.02)
    assert values["tx_c_pass_count"] == values["rx_c_pass_count"] == 2
    # the bandgap started and both generators deliver their reference currents
    # (the two reference nodes sit at the consumers' diode voltages)
    assert 1.1 <= values["op_vref_v"] <= 1.3
    assert 1.0 <= values["op_iref100_v"] <= 2.0
    assert 0.5 <= values["op_ibias_v"] <= 1.2
    assert 2 * 2.4 < values["op_bias_i_ma"] < 2 * 3.5
