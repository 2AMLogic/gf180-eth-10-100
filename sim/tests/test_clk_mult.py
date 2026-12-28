"""The closed-loop benches of DR-0004 (``sim/clk-mult``): the committed decks are
what their generator writes, the loop as sized stays inside DR-0002 M6's
bandwidth at both gain extremes of the oscillator record, every subcircuit
port of the hand-netlisted design is connected, and the cells behave.

The simulator tests need ``ngspice`` and the ``gf180mcuD`` PDK and skip, with
the reason, without them. Each circuit run is one point (tt, 27 C, 3.3 V) on
this host, which is the single-corner probe the dispatch rules allow; the
corner grids run on the batch fleet through ``sim/clk-mult/campaign.py``.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]


def _module(name: str, path: Path):
    """Load ``path`` under a private name: other suites import their own
    ``campaign`` module by that name."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

gen_tb = _module("clk_mult_gen_tb", SIM_DIR / "clk-mult" / "gen_tb.py")
loopmath = _module("clk_mult_loopmath", SIM_DIR / "clk-mult" / "loopmath.py")
campaign = _module("clk_mult_campaign", SIM_DIR / "clk-mult" / "campaign.py")

from harness import cli, corners, pdk, runner, toolchain, testbench  # noqa: E402
from harness.pdk import PdkConfigError, PdkNotFound  # noqa: E402

PLL = SIM_DIR.parent / "design" / "clock_multiplier" / "pll.spice"
VCO = SIM_DIR.parent / "design" / "clock_multiplier" / "vco.spice"
simulator = pytest.mark.simulator


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen_tb.generate(tmp_path)
    for slug in ("clk-mult-lock", "clk-mult-jitter"):
        for name in ("tb.json", f"{slug.replace('-', '_')}.spice"):
            assert (tmp_path / slug / "testbench" / name).read_text() == \
                (SIM_DIR / slug / "testbench" / name).read_text(), f"{name} was edited by hand"


def test_the_loop_as_sized_stays_inside_the_bandwidth_at_both_gain_extremes():
    r = loopmath.resistor(loopmath.ICP, loopmath.KVCO_NOM, loopmath.C1, 185e3, 1.0)
    assert r == pytest.approx(25e3, rel=0.05)
    bounds = loopmath.bounds(loopmath.ICP, 25e3, loopmath.C1, loopmath.C2)
    for name, (fc, zeta) in bounds.items():
        assert 200e3 <= fc <= 1e6, (name, fc)   # DR-0002 M6
    assert bounds["low"][1] >= 0.7 and bounds["nominal"][1] == pytest.approx(1.0, abs=0.05)
    assert bounds["high"][0] > bounds["nominal"][0] > bounds["low"][0]
    # without the resistor there is no zero: a double integrator with no damping
    fc0, zeta0, _ = loopmath.loop(loopmath.ICP, loopmath.KVCO_NOM, 0.0, loopmath.C1, loopmath.C2)
    assert zeta0 == 0 and fc0 < bounds["nominal"][0]


def test_every_subcircuit_port_is_connected_and_transmission_gates_are_wired():
    text = PLL.read_text()
    blocks = re.findall(r"^\.subckt (\S+)([^\n]*(?:\n\+[^\n]*)*)\n((?:(?!^\.ends)[^\n]*\n)*)", text, re.M)
    assert len(blocks) >= 12
    for name, ports, body in blocks:
        names = ports.replace("+", " ").split()
        for port in names:
            assert re.search(rf"\b{re.escape(port)}\b", body), f"{name}: port {port} is not connected"
    # d g s b: the enable is the gate, the two signal nodes are drain and source
    tg = re.search(r"\.subckt pll_tg.*?^\.ends", text, re.M | re.S)[0]
    assert "MN a en b vss nfet_03v3" in tg and "MP a enb b vdd pfet_03v3" in tg
    # the bias entry is a diode on IREF and the PMOS side is keyed to it
    assert "MBN iref iref vss vss" in text and "XB iref pb vdd vss pll_bias" in text
    assert ".subckt pll_bias nb pb vdd vss" in text and "MNB pb nb vss vss" in text
    # only 3.3 V devices and the two passive models of the filter
    devices = set(re.findall(r"\b(nfet_\w+|pfet_\w+|ppolyf_\w+|cap_mim_\w+)\b", text))
    assert devices <= {"nfet_03v3", "pfet_03v3", "ppolyf_u_3k", "cap_mim_2f0_m3m4_noshield"}
    # nothing in the design forces a start or names a simulator directive
    for line in text.splitlines():
        card = line.split("$")[0].strip().lower()
        assert not card.startswith((".ic", ".tran", ".op", ".meas", ".include", ".lib", ".control"))


def test_the_lock_bench_states_its_criterion_and_the_jitter_bench_its_limit():
    lock = testbench.load(SIM_DIR / "clk-mult-lock")
    jitter = testbench.load(SIM_DIR / "clk-mult-jitter")
    assert {k for k, v in lock.checks.items() if v} == {"t_lock", "f_err_ppm", "dt0_maxabs", "perr"}
    assert lock.checks["t_lock"]["max"] == gen_tb.T_STEP - 2e-6
    assert lock.checks["dt0_maxabs"]["max"] == 2e-9
    assert jitter.checks["jit8_pp"]["max"] == 0.30e-9 and jitter.checks["locked"]["min"] == 1
    assert gen_tb.LOCK_TOL == 3.5e-9 and gen_tb.JIT_N == 2048 and "8e-9" in " ".join(jitter.analyses)
    for tb in (lock, jitter):
        assert tb.subckts == (VCO, PLL) and tb.netlist_provenance == "schematic"
        assert "scores no row" in tb.claim and "does not claim row 13" in tb.claim
    assert [p[3] for p in gen_tb.LOCK_POINTS][:4] == ["tt_27c_3.30v", "ff_-40c_3.63v", "ss_125c_3.63v", "ss_-40c_2.97v"]
    assert [p[0] for p in gen_tb.LOCK_POINTS][4:] == ["res_ff", "res_ss", "mimcap_ff", "mimcap_ss"]


def test_the_r_zero_control_shorts_the_filter_resistor_and_nothing_else():
    design = campaign.rzero_design().decode()
    assert design.count("VR out in 0") == 1 and "XR out in vss" not in design
    assert design.replace("VR out in 0", "XR out in vss ppolyf_u_3k r_width=2u r_length=16.1u m=1") == PLL.read_text()


def test_the_noise_amplitude_is_the_density_over_twice_the_sample_interval():
    s1 = 3.8866e-24
    na = campaign.math.sqrt(s1 / (2 * gen_tb.JIT_NT))
    assert na == pytest.approx(1.394e-7, rel=1e-3)
    assert set(campaign.S_IN_ESTIMATE) == {p[3] for p in gen_tb.JIT_POINTS}
    units = campaign.jitter_units()
    assert len(units) == 4 * campaign.REALIZATIONS + 3   # one floor, one fine and one free-running, all at tt
    assert all(u[2]["na"] > 0 for u in units if u[0].startswith("jit_"))
    assert all(u[2]["na"] == 0 for u in units if u[0].startswith("floor_"))


def require_tools():
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    try:
        found = pdk.find_pdk(SIM_DIR)
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(f"the gf180mcuD PDK is not installed: {exc}")
    drifts = toolchain.check(found.version, runner.ngspice_version(), sys.version.split()[0])
    if drifts:
        pytest.skip("the pinned toolchain (sim/toolchain.json) is not satisfied: " + "; ".join(map(str, drifts)))


def cells_deck(tmp_path: Path, body: str) -> str:
    """One deck on the pinned models with the design's cells, run in batch."""
    kit = pdk.find_pdk(SIM_DIR)
    point = corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3)
    header = [
        f".include \"{kit.design_include}\"",
        *[f'.lib "{kit.model_lib}" {s}' for s in point.corner.sections],
        f".include \"{PLL}\"", ".temp 27", ".options method=gear",
    ]
    deck = tmp_path / "cells.spice"
    deck.write_text("\n".join(header + [body, ".control", "tran 50p 240n",
                                         "set numdgt=8", "set wr_singlescale",
                                         "wrdata out.txt " + " ".join(
                                             f"v({n})" for n in ("clk", "o5", "o2", "up", "dn", "iref", "pb")),
                                         ".endc", ".end"]) + "\n")
    done = subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path)
    assert "Error" not in done, done
    rows = [[float(x) for x in line.split()] for line in (tmp_path / "out.txt").read_text().splitlines()[1:]]
    names = ("time", "clk", "o5", "o2", "up", "dn", "iref", "pb")
    return {n: [r[i] for r in rows] for i, n in enumerate(names)}


def subprocess_run(*cmd, cwd):
    import subprocess
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=cwd).stdout


def crossings(times, values, level=1.65):
    """Times of the rising crossings of ``values`` against ``level``."""
    return [tb for va, vb, tb in zip(values, values[1:], times[1:]) if va < level <= vb]


def at(times, values, t):
    return values[min(range(len(times)), key=lambda i: abs(times[i] - t))]


@simulator
def test_the_dividers_detector_and_bias_entry_behave(tmp_path):
    require_tools()
    w = cells_deck(tmp_path, "\n".join([
        "vdd vdd 0 3.3", "vclk clk 0 pulse(0 3.3 5n 0.5n 0.5n 3.5n 8n)",
        "vrst rst 0 PWL(0 3.3 2n 3.3 2.5n 0)", "xd clk rst o5 vdd 0 pll_div5",
        "xd2 clk rst o2 vdd 0 pll_div2",
        "vfb fb 0 pulse(0 3.3 7n 0.2n 0.2n 19n 40n)", "vref ref 0 pulse(0 3.3 27n 0.2n 0.2n 19n 40n)",
        "vrstn rst_n 0 3.3", "xp ref fb rst_n up dn vdd 0 pll_pfd",
        "i1 0 iref 50u", "mbn iref iref 0 0 nfet_03v3 w=20u l=1u", "xb iref pb vdd 0 pll_bias",
    ]))
    r5 = crossings(w["time"], w["o5"])
    r2 = crossings(w["time"], w["o2"])
    assert len(r5) >= 4 and all(pytest.approx(40e-9, rel=2e-2) == b - a for a, b in zip(r5, r5[1:]))
    assert all(pytest.approx(16e-9, rel=2e-2) == b - a for a, b in zip(r2, r2[1:]))
    # PFD: DN on the FB edge, UP on the REF edge, both cleared within 0.5 ns of the second
    assert crossings(w["time"], w["dn"])[0] == pytest.approx(7e-9, abs=0.5e-9)
    assert crossings(w["time"], w["up"])[0] == pytest.approx(27e-9, abs=0.5e-9)
    assert at(w["time"], w["up"], 28e-9) < 0.5 and at(w["time"], w["dn"], 28e-9) < 0.5
    assert at(w["time"], w["dn"], 20e-9) > 2.5
    # bias entry: IREF one diode drop up, the PMOS mirror node a diode drop below the rail
    assert 0.7 < w["iref"][-1] < 1.0 and 2.0 < w["pb"][-1] < 2.6
