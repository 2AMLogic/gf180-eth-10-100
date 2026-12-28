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
    assert {k for k, v in lock.checks.items() if v} == {"locked", "slips0", "slips1", "t_lock", "f_err_ppm", "dt0_maxabs", "perr"}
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
    assert design.count("VR vctl vz 0") == 1 and "XR vctl vz vss" not in design
    assert design.replace("VR vctl vz 0", "XR vctl vz vss ppolyf_u_3k r_width=2u r_length=16.1u m=1") == PLL.read_text()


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


def test_the_detector_gain_includes_one_over_two_pi():
    bounds = loopmath.bounds(0.5e-6, 25e3, loopmath.C1, loopmath.C2)
    assert [round(bounds[k][0] / 1e3, 1) for k in ("low", "nominal", "high")] == [57.7, 86.2, 129.1]


def test_the_filter_seen_at_the_vco_control_pin_is_the_modelled_one(tmp_path):
    require_tools()
    kit = pdk.find_pdk(SIM_DIR)
    point = corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3)
    deck = tmp_path / "lf.spice"
    deck.write_text("\n".join([
        "* filter impedance", f'.include "{kit.design_include}"',
        *[f'.lib "{kit.model_lib}" {s}' for s in point.corner.sections], f'.include "{PLL}"',
        ".temp 27", "I1 0 vctl dc 0 ac 1", "Rdc vctl 0 1g", "Xlf vctl vz 0 pll_lf",
        ".control", "ac lin 1 359k 359k", "let re = real(v(vctl))", "let im = imag(v(vctl))",
        "print re im", ".endc", ".end"]) + "\n")
    got = printed(subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path))
    want = loopmath.impedance(2 * campaign.math.pi * 359e3, 25e3, loopmath.C1, loopmath.C2)
    assert abs(complex(got["re"], got["im"]) - want) < 0.05 * abs(want), (got, want)


def test_the_reference_has_fifty_percent_duty_on_every_cycle():
    body = gen_tb.ref_clock(200e-9, step_at=100e-9, step=1.5e-9)[4:-1].split()
    points = [(float(a), b) for a, b in zip(body[::2], body[1::2])]
    assert all(b[0] > a[0] for a, b in zip(points, points[1:]))
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if v0 != v1:  # every transition is one edge time long
            assert t1 - t0 == pytest.approx(gen_tb.T_EDGE)
    mids = [(a[0] + b[0]) / 2 for a, b in zip(points, points[1:]) if a[1] != b[1]]
    high = [f - r for r, f in zip(mids[::2], mids[1::2])]
    assert all(h == pytest.approx(10e-9, abs=1.6e-9) for h in high)
    assert sum(abs(h - 10e-9) < 1e-12 for h in high) >= len(high) - 1  # but the stepped cycle


def printed(output: str) -> dict:
    """``name = value`` lines of ngspice's ``print``."""
    return {n: float(v) for n, v in re.findall(r"^(\w+) = ([-+0-9.eE]+)\s*$", output, re.M)}


def measure(tmp_path: Path, sources: list[str], analyses: list[str], names: list[str]) -> dict:
    """Run the generator's own measurement lines on ideal sources."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    deck = tmp_path / "m.spice"
    deck.write_text("\n".join(["* measurement probe", *sources, ".control", "set numdgt=12",
                               *analyses, f"print {' '.join(names)}", ".endc", ".end"]) + "\n")
    return printed(subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path))


def test_an_edge_missed_before_the_window_is_not_phase_error(tmp_path):
    # FB skips its second edge (a startup slip) and is aligned with REF after it
    fb = "Vfb xdut.fb 0 PWL(0 0 19.9n 0 20.1n 3.3 39.9n 3.3 40.1n 0 99.9n 0 " + " ".join(
        f"{t - 0.1}n 0 {t + 0.1}n 3.3 {t + 19.9}n 3.3 {t + 20.1}n 0" for t in range(100, 700, 40)) + ")"
    names, lines = gen_tb.phase_errors("0", 160e-9, 8)
    got = measure(tmp_path, ["Vref xdut.refd 0 pulse(0 3.3 19.9n 0.2n 0.2n 19.8n 40n)", fb],
                  ["tran 100p 700n", "let vh = 1.65", *lines], [*names, "slips0"])
    assert got["slips0"] == pytest.approx(0, abs=0.01)
    assert max(abs(got[n]) for n in names) < 0.1e-9


@pytest.mark.parametrize("t0", [100e-9, 101.3e-9, 104.7e-9, 107.9e-9])
def test_the_spacing_of_ideal_phases_is_zero_for_any_window_alignment(tmp_path, t0):
    sources = [f"V{k} clk{k} 0 pulse(0 3.3 {k + 1}n 0.1n 0.1n 3.9n 8n)" for k in range(8)]
    got = measure(tmp_path, sources,
                  ["tran 20p 140n", "let vh = 1.65", "let per = 8e-9", *gen_tb.spacing_lines(t0)], ["perr"])
    assert got["perr"] < 5e-12


def test_a_frequency_offset_is_not_graded_as_jitter(tmp_path):
    got = measure(tmp_path, ["V1 a 0 1", "R1 a 0 1k"],
                  ["tran 1n 2n", "let tj = 10e-6 + vector(2048)*8.0004e-9", *gen_tb.fitted_grid_lines(2048),
                   "let pp = vecmax(r)-vecmin(r)", "let off = (per-8e-9)*1e12"], ["pp", "off"])
    assert got["pp"] < 1e-12 and got["off"] == pytest.approx(0.4, rel=1e-3)


def test_a_settled_response_has_a_settling_count_and_a_stuck_pulse_is_not_locked(tmp_path):
    lines = gen_tb.settle_lines(["d0", "d1", "d2", "d3"], "n_ok", "t_settle")
    got = measure(tmp_path, ["Vg g 0 PWL(0 0 50n 0 51n 1)", "R1 g 0 1k"],
                  ["tran 1n 200n", "let dt0_mean = 0", "let d0 = 1.5e-9", "let d1 = 0", "let d2 = 0",
                   "let d3 = 0", *lines, *gen_tb.locked_lines(100e-9, 190e-9)], ["n_ok", "t_settle", "locked"])
    assert got["n_ok"] == 3 and got["t_settle"] == pytest.approx(40e-9) and got["locked"] == 0


def _unit(status="ok", *failed):
    return {"status": status, "failures": [{"measurement": m} for m in failed]}


def test_a_campaign_passes_only_on_evidence():
    ok = {"expected": ["lock_a", "rzero_a"], "units": {"lock_a": _unit(), "rzero_a": _unit("ok", "locked")}}
    assert campaign.campaign_passes("lock", ok)
    for group in ("lock", "jitter"):
        assert not campaign.campaign_passes(group, {"expected": [], "units": {}})
        assert not campaign.campaign_passes(group, {"expected": ["a"], "units": {}})
    for rzero in (_unit("failed"), _unit("ok", "perr"), _unit()):
        assert not campaign.campaign_passes("lock", {**ok, "units": {"lock_a": _unit(), "rzero_a": rzero}})


def test_the_staged_jitter_decks_carry_their_own_timestep_and_the_local_path_resolves(tmp_path, monkeypatch):
    require_tools()
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    campaign.stage()
    tag = "tt_27c_3.30v"
    for uid, tmax in ((f"jit_{tag}_r1", gen_tb.JIT_TMAX), (f"fine_{tag}", gen_tb.JIT_TMAX / 2)):
        assert gen_tb.tran_line(tmax) in (tmp_path / "stage" / "jitter" / f"{uid}.deck.spice").read_text()
    for group in ("lock", "jitter"):
        request = json.loads((tmp_path / "stage" / f"{group}.request.json").read_text())
        assert all((tmp_path / "stage" / d["deck"]).is_file() for d in request["decks"])


def test_collection_refuses_a_report_from_another_job(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    (tmp_path / "a").mkdir()
    (tmp_path / "lock.submit.json").write_text(json.dumps({"job_id": "klt-sim-aaaa", "attempt": "a"}))
    (tmp_path / "a" / "report.json").write_text(json.dumps({"environment": {"remote": {"job_id": "klt-sim-bbbb"}}}))
    with pytest.raises(SystemExit, match="not the submitted"):
        campaign.unit_results("lock")
