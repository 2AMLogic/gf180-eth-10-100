"""The closed-loop benches of DR-0005 (``sim/clk-mult``): the committed decks are
what their generator writes, the loop as sized stays inside DR-0002 M6's
bandwidth at both gain extremes of the oscillator record, every subcircuit
port of the hand-netlisted design is connected, and the cells behave.

The simulator tests need ``ngspice`` and the ``gf180mcuD`` PDK and skip, with
the reason, without them. Each circuit run is one point (tt, 27 C, 3.3 V) on
this host, which is the single-corner probe the dispatch rules allow; the
corner grids run on the batch fleet through ``sim/clk-mult/campaign.py``.
"""

from __future__ import annotations

import cmath
import hashlib
import json
import math
import re
import shutil
import subprocess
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
    assert set(lock.checks) == {
        "locked", "pulse_ok_post", "slips0", "slips1", "f_err_ppm", "dt0_maxabs", "perr",
        "post_lost", "ringing", "spacing_complete", "gain_complete"}
    assert lock.checks["dt0_maxabs"]["max"] == 2e-9
    assert jitter.checks["jit8_pp"]["max"] == 0.30e-9 and jitter.checks["locked"]["min"] == 1
    assert gen_tb.LOCK_TOL == 3.5e-9 and gen_tb.JIT_N == 2048 and "8e-9" in " ".join(jitter.analyses)
    for tb in (lock, jitter):
        assert tb.subckts == (VCO, PLL) and tb.netlist_provenance == "schematic"
        assert "scores no row" in tb.claim and "does not claim row 13" in tb.claim
    assert [p[3] for p in gen_tb.LOCK_POINTS][:4] == ["tt_27c_3.30v", "ff_-40c_3.63v", "ss_125c_3.63v", "ss_-40c_2.97v"]
    assert [p[0] for p in gen_tb.LOCK_POINTS][4:] == ["res_ff", "res_ss", "mimcap_ff", "mimcap_ss"]


def test_the_r_zero_control_shorts_the_filter_resistor_and_nothing_else():
    design = campaign.rzero_design(PLL.read_bytes()).decode()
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
                                             f"v({n})" for n in ("clk", "o5", "o2", "up", "dn", "iref", "pb", "ph")),
                                         ".endc", ".end"]) + "\n")
    done = subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path)
    assert "Error" not in done, done
    rows = [[float(x) for x in line.split()] for line in (tmp_path / "out.txt").read_text().splitlines()[1:]]
    names = ("time", "clk", "o5", "o2", "up", "dn", "iref", "pb", "ph")
    return {n: [r[i] for r in rows] for i, n in enumerate(names)}


def subprocess_run(*cmd, cwd):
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
        # reset first: with RST_N high at t = 0 the detector's latches start metastable
        "vrstn rst_n 0 PWL(0 0 2n 0 2.5n 3.3)", "xp ref fb rst_n up dn vdd 0 pll_pfd",
        "i1 0 iref 50u", "mbn iref iref 0 0 nfet_03v3 w=20u l=1u", "xb iref pb vdd 0 pll_bias",
        "vp pp 0 sin(2.5 0.2 125meg)", "vm pm 0 sin(2.5 -0.2 125meg)",
        "xph pp pm iref ph vdd 0 pll_phbuf",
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
    # phase buffer: OUT follows INP (pp peaks at 2 ns + 8k ns, troughs at 6 ns + 8k ns)
    for k in (2, 3, 4):
        assert at(w["time"], w["ph"], (2 + 8 * k) * 1e-9) > 2.5
        assert at(w["time"], w["ph"], (6 + 8 * k) * 1e-9) < 0.8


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
    lines = gen_tb.comparison_slots(160e-9, 8, "0")
    got = measure(tmp_path, ["Vref xdut.refd 0 pulse(0 3.3 19.9n 0.2n 0.2n 19.8n 40n)", fb],
                  ["tran 100p 700n", "let vh = 1.65", *gen_tb.sample_intervals(), *lines,
                   "let worst = vecmax(abs(dt0))"], ["slips0", "pairs0", "worst"])
    assert got["slips0"] == 0 and got["pairs0"] == 8
    assert got["worst"] < 0.1e-9


@pytest.mark.parametrize("t0", [100e-9, 101.3e-9, 104.7e-9, 107.9e-9])
def test_the_spacing_of_ideal_phases_is_zero_for_any_window_alignment(tmp_path, t0):
    sources = [f"V{k} clk{k} 0 pulse(0 3.3 {k + 1}n 0.1n 0.1n 3.9n 8n)" for k in range(8)]
    got = measure(tmp_path, sources,
                  ["tran 20p 140n", "let vh = 1.65", *gen_tb.sample_intervals(),
                   *gen_tb.rising_crossings("clk0", "clk_pre", gen_tb.time_window(t0, 140e-9)),
                   *gen_tb.spacing_lines()], ["perr", "spacing_complete"])
    assert got["spacing_complete"] == 1
    assert got["perr"] < 5e-12


def test_pulse_width_needs_both_edges_in_the_window(tmp_path, monkeypatch):
    monkeypatch.setattr(gen_tb, "T_STEP", 160e-9)
    # One pulse ends just inside the interval and the next ends just outside.
    sources = ["Vup xdut.up 0 PWL(0 0 119n 0 119.1n 3.3 121n 3.3 121.1n 0"
               " 159n 0 159.1n 3.3 161n 3.3 161.1n 0)"]
    got = measure(tmp_path, sources, ["tran 50p 180n", "let vh = 1.65", *gen_tb.sample_intervals(),
                                      *gen_tb.pulse_width_lines("up", 120e-9)], ["w_up"])
    assert got["w_up"] == gen_tb.UNAVAILABLE


def test_a_frequency_offset_is_not_graded_as_jitter(tmp_path):
    got = measure(tmp_path, ["V1 a 0 1", "R1 a 0 1k"],
                  ["tran 1n 2n", "let tj = 10e-6 + vector(2048)*8.0004e-9", *gen_tb.fitted_grid_lines(2048),
                   "let pp = vecmax(r)-vecmin(r)", "let off = (per-8e-9)*1e12"], ["pp", "off"])
    assert got["pp"] < 1e-12 and got["off"] == pytest.approx(0.4, rel=1e-3)


@pytest.mark.parametrize("fault", [None, "drift", "phase", "missing_fb", "misplaced_fb", "wide", "stuck", "post_wide"])
def test_lock_qualifies_one_pre_step_interval(tmp_path, fault):
    # CLK0 and its divide-by-five feedback start 2.10 ns late in the drift
    # control. From 27.06 us they advance 0.8 ns/us until the 30 us step.
    # The earlier frequency probe would see 0 ppm while phase later passes.
    nominal = range(24_020, 30_101, 8)

    def clk_edge(t):
        advance = 0.0008 * max(0, min(t, 30_000) - 27_060) if fault == "drift" else 0
        return t + (2.10 if fault in ("drift", "phase") else 1.0) - advance

    def clock(name, node, edges):
        return f"V{name} {node} 0 PWL(0 0 " + " ".join(
            f"{t-.05:.5f}n 0 {t+.05:.5f}n 3.3 {t+3.95:.5f}n 3.3 {t+4.05:.5f}n 0"
            for t in edges) + ")"

    fb = [clk_edge(t) for t in nominal[::5] if fault != "missing_fb" or t != 29_980]
    if fault == "misplaced_fb":
        # Two FB edges in one slot, none in the next, but still 64 in total.
        fb[fb.index(clk_edge(29_940))] -= 30
    pulse = {"stuck": "1", "wide": "pulse(0 1 27.5u .1n .1n 5n 50u)",
             "post_wide": "pulse(0 1 30.5u .1n .1n 5n 50u)"}.get(fault, "0")
    sources = ["Vrail avdd 0 3.3", clock("ref", "xdut.refd", nominal[::5]), clock("fb", "xdut.fb", fb),
               clock("clk", "clk0", map(clk_edge, nominal)), f"Vg g 0 {pulse}"]
    # Execute the committed lock analysis up to the separate step-response measurements.
    analyses = testbench.load(SIM_DIR / "clk-mult-lock").analyses
    step_response = analyses.index("let pulse_ok_post = (g_post < 0.5)") + 1
    got = measure(tmp_path, sources, ["tran 200p 42u 24u", *analyses[1:step_response]],
                  ["locked", "dt0_maxabs", "slips0", "f_err_ppm", "pulse_ok_post"])
    assert got["locked"] == int(fault in (None, "post_wide"))
    assert got["pulse_ok_post"] == int(fault not in ("post_wide", "stuck"))
    assert got["slips0"] == {"missing_fb": 1, "misplaced_fb": 2}.get(fault, 0)
    assert got["f_err_ppm"] == pytest.approx(800 if fault == "drift" else 0, abs=1)
    assert (got["dt0_maxabs"] > gen_tb.PHASE_TOL) == (fault == "phase")


def _unit(status="ok", *failed):
    return {"status": status, "measurements": {}, "failures": [{"measurement": m} for m in failed]}


def test_a_campaign_passes_only_on_evidence():
    measured_unlock = dict(_unit("ok", "locked"), measurements={"locked": 0})
    ok = {"expected": ["lock_a", "rzero_a"], "units": {"lock_a": _unit(), "rzero_a": measured_unlock}}
    assert campaign.campaign_passes("lock", ok)
    for group in ("lock", "jitter"):
        assert not campaign.campaign_passes(group, {"expected": [], "units": {}})
        assert not campaign.campaign_passes(group, {"expected": ["a"], "units": {}})
    for rzero in (_unit("failed"), _unit("ok", "perr"), _unit("ok", "slips1", "pulse_ok_post"),
                  _unit("ok", "locked"), dict(_unit("ok", "ringing"), measurements={"ringing": float("inf")}), _unit()):
        assert not campaign.campaign_passes("lock", {**ok, "units": {"lock_a": _unit(), "rzero_a": rzero}})


def test_the_staged_jitter_decks_carry_their_own_timestep_and_the_local_path_resolves(tmp_path, monkeypatch):
    require_tools()
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    campaign.stage()
    tag = "tt_27c_3.30v"
    for uid, tmax in ((f"jit_{tag}_r1", gen_tb.JIT_TMAX), (f"fine_{tag}", gen_tb.JIT_TMAX / 2)):
        assert gen_tb.tran_line(tmax) in (tmp_path / "stage" / "jitter" / f"{uid}.deck.spice").read_text()
    stage = tmp_path / "stage"
    index = json.loads((stage / "units.json").read_text())
    frozen = json.loads((stage / "frozen.json").read_text())
    kit = campaign.batch.pin_pdk_sources(pdk.find_pdk(SIM_DIR))
    stamp = hashlib.sha256(kit.sources_snapshot.encode()).hexdigest()
    assert frozen["pdk_revision"] == kit.version
    assert frozen["toolchain_pins"] == toolchain.load_pins(SIM_DIR)
    assert index[f"jit_{tag}_r1"]["options"]["seed"] == index[f"fine_{tag}"]["options"]["seed"]
    for uid in (f"jit_{tag}_r1", f"fine_{tag}"):
        assert f".options seed={index[uid]['options']['seed']}" in (stage / "jitter" / f"{uid}.deck.spice").read_text()
    for prefix in ("lock", "rzero"):
        start = f"{prefix}_floor_ss_-40c_2.97v"
        assert index[start]["options"]["vc_start"] == 0.9
        assert "2e-08 0.9" in (stage / "lock" / f"{start}.spice").read_text()
        assert index[f"{prefix}_ss_-40c_2.97v"]["options"]["vc_start"] > 1.8
    for group in ("lock", "jitter"):
        request = json.loads((stage / f"{group}.request.json").read_text())
        assert request["models"] == frozen["models"] == {"pdk": kit.variant, "pdk_expect": {"stamp_sha256": stamp}}
        assert request["options"]["require_pdk_match"]
        assert all((stage / d["deck"]).is_file() for d in request["decks"])
        designs = {"vco.spice": VCO.read_bytes(), "pll.spice": PLL.read_bytes()}
        if group == "lock":
            designs["pll_rzero.spice"] = campaign.rzero_design(PLL.read_bytes())
        for name, data in designs.items():
            assert (stage / group / name).read_bytes() == data
            assert frozen["dut_sha256"][group][name] == hashlib.sha256(data).hexdigest()
    free = stage / "jitter" / f"free_{tag}.deck.spice"
    assert gen_tb.tran_line(gen_tb.JIT_TMAX, free=True) in free.read_text()
    assert "Vcl ctl 0 5\n" in free.with_name(f"free_{tag}.spice").read_text()
    assert ".include \"pll_rzero.spice\"" in (stage / "lock" / f"rzero_{tag}.deck.spice").read_text()
    assert ".include \"pll.spice\"" in (stage / "lock" / f"lock_{tag}.deck.spice").read_text()

    (stage / "lock" / "pll_rzero.spice").write_bytes(PLL.read_bytes())
    monkeypatch.setattr(campaign, "klt", lambda *_: pytest.fail("modified request was submitted"))
    with pytest.raises(SystemExit, match="do not match their snapshot"):
        campaign.submit("lock")


def test_collection_refuses_a_report_from_another_job(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    (tmp_path / "a").mkdir()
    (tmp_path / "lock.submit.json").write_text(json.dumps({"job_id": "klt-sim-aaaa", "attempt": "a"}))
    (tmp_path / "a" / "report.json").write_text(json.dumps({"environment": {"remote": {"job_id": "klt-sim-bbbb"}}}))
    with pytest.raises(SystemExit, match="not the submitted"):
        campaign.unit_results("lock")


@pytest.mark.parametrize(("offset_ns", "period_ns", "skip_fb", "locked"), [
    (1.5, 8, False, 1),
    (2.6, 8, False, 0),
    (0, 8.008, False, 0),
    (0, 8, True, 0),
])
def test_jitter_qualifies_the_actual_scored_crossings(tmp_path, monkeypatch, offset_ns, period_ns, skip_fb, locked):
    monkeypatch.setattr(gen_tb, "JIT_T_W0", 100e-9)
    monkeypatch.setattr(gen_tb, "JIT_N", 64)
    monkeypatch.setattr(gen_tb, "JIT_TSTOP", 700e-9)
    tb = gen_tb.jitter_manifest()

    # One REF edge precedes the first scored CLK edge by 1 ns. Its FB partner
    # can be inside the window. A brief wide pulse *before* that CLK edge is OK.
    edges = [t + offset_ns for t in range(20, 700, 40) if not (skip_fb and t == 420)]
    fb = "Vfb xdut.fb 0 PWL(0 0 " + " ".join(
        f"{t:g}n 0 {t+.2:g}n 3.3 {t+20:g}n 3.3 {t+20.2:g}n 0" for t in edges) + ")"
    sources = ["Vrail avdd 0 3.3", "Vctl vctl 0 1.7",
               "Vg g 0 PWL(0 0 100.1n 0 100.2n 1 100.4n 1 100.5n 0)",
               "Vr xdut.refd 0 pulse(0 3.3 20n .2n .2n 19.8n 40n)", fb,
               f"Vc clk0 0 pulse(0 3.3 5n .2n .2n 3.8n {period_ns}n)"]
    got = measure(tmp_path, sources, tb["analyses"], list(tb["measure"]))
    assert got.keys() >= tb["measure"].keys()
    assert got["locked"] == locked and got["jit8_pp"] < 1e-12
    if skip_fb:
        assert got["slips"] >= 1
    else:
        assert got["phase_max"] == pytest.approx(offset_ns * 1e-9, abs=1e-12)
        assert got["f_err_ppm"] == pytest.approx((period_ns / 8 - 1) * 1e6, abs=1)
    assert got["vctl_avg"] == pytest.approx(1.7)


def test_timestep_pair_replays_the_calibrated_differential_noise(tmp_path):
    """Measure the injected spectrum near 10 MHz and compare both timestep streams."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip("ngspice is not on PATH")
    tag = "tt_27c_3.30v"
    units = {uid: options for uid, _, options in campaign.jitter_units()}
    n = 32768
    streams = []
    for uid in (f"jit_{tag}_r1", f"fine_{tag}"):
        opt = units[uid]
        # Each side has 1 ohm to ground. A differential drive sees 2 ohms.
        spice = gen_tb.jitter_fragment(opt["vc0"], opt["na"])
        sources = [line for line in spice.splitlines() if re.match(r"^In\d+ ", line)]
        assert len(sources) == 4
        options = gen_tb.jitter_manifest(opt["tmax"], opt["seed"])["options"]
        deck = tmp_path / "noise.spice"
        deck.write_text("\n".join(["* four loaded differential ports",
            *[f"R{k} ph{k} 0 1" for k in range(8)], *sources, *[f".options {s}" for s in options],
            ".control", f"tran 50p {(n + 1) * gen_tb.JIT_NT} 0 {opt['tmax']}", "linearize",
            "set wr_singlescale", "wrdata samples " + " ".join(f"v(ph{k},ph{k+4})" for k in range(4)),
            ".endc", ".end"]))
        subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path)
        # Take the middle of each 100 ps hold, clear of the step discontinuity.
        lines = (tmp_path / "samples").read_text().splitlines()
        streams.append([[float(x)/2 for x in line.split()[1:]] for line in lines[3:3+2*n:2]])
    assert len(streams[0]) == len(streams[1]) == n
    assert max(abs(x-y) for a, b in zip(*streams) for x, y in zip(a, b)) < 1e-5 * opt["na"]

    # Non-overlapping 1024-sample periodograms at 9.766 MHz: 32 segments for
    # each of 4 independent cells. The target is the one-sided A^2/Hz estimate.
    length = 1024
    twiddles = [cmath.exp(-2j*math.pi*k/length) for k in range(length)]
    spectra = []
    for channel in zip(*streams[0]):
        for i in range(0, n, length):
            coefficient = sum(v*w for v, w in zip(channel[i:i+length], twiddles))
            spectra.append(2 * gen_tb.JIT_NT / length * abs(coefficient)**2)
    assert sum(spectra)/len(spectra) == pytest.approx(campaign.S_IN_ESTIMATE[tag], rel=0.25)


def test_pump_plateaus_and_source_compliance_at_tt(tmp_path):
    require_tools()
    kit = pdk.find_pdk(SIM_DIR)
    header = [f'.include "{kit.design_include}"', *[
        f'.lib "{kit.model_lib}" {s}' for s in corners.CORNERS["tt"].sections], f'.include "{PLL}"', ".temp 27"]
    # Use the production replicas and measured-current expressions; drive their
    # mirror gates from the design's own 50 µA bias entry.
    replicas = [line for line in gen_tb.circuit() if line.startswith(("Xpup ", "Xpdn ", "Vcup ", "Vcdn "))]
    plateau = [s for s in gen_tb.lock_manifest()["analyses"] if s.startswith(("let i_up = i(", "let i_dn = -i("))]
    assert len(replicas) == 4 and len(plateau) == 2
    got = measure(tmp_path, [*header, "Vdd calvdd 0 3.3", "Iunit 0 nbcal 50u",
        "Mbn nbcal nbcal 0 0 nfet_03v3 w=20u l=1u", "XB nbcal pbcal calvdd 0 pll_bias",
        "Vc ctlc 0 1.7", *replicas],
        ["op", *plateau, "alter vc dc=3.1", "op", "let vds = abs(@m.xpup.mpl[vds])",
         "let vdsat = abs(@m.xpup.mpl[vdsat])", "let i_up = op1.i_up", "let i_dn = op1.i_dn"],
        ["i_up", "i_dn", "vds", "vdsat"])
    assert got["i_up"] == pytest.approx(2.94e-6, rel=0.03)
    assert got["i_dn"] == pytest.approx(3.45e-6, rel=0.03)
    assert 0 < got["vds"] < got["vdsat"]


def test_report_separates_censored_missing_and_errored_measurements():
    legacy = json.loads((SIM_DIR / "clk-mult-lock/records/20261228-034021-41588ec.json").read_text())
    uid, control = "lock_tt_27c_3.30v", "rzero_tt_27c_3.30v"
    m = dict(t_wide_last=-1, t_wide_last_rel=-1, n_ok=0, t_settle=-1, settle_window=gen_tb.N_POST*gen_tb.T_CMP, kvco=160e6, c1=68e-12, c2=6.8e-12, r_lf=25e3,
             i_up=2.94e-6, i_dn=3.45e-6)
    rows = {uid: dict(_unit(), options={"vc_start": 1.7}, measurements=m), control: legacy["units"][control]}
    results = dict(legacy, head="41588ec", expected=[uid, control, "lock_absent"], units=rows)
    record = campaign.lock_record(results)
    assert f"| {uid} | 1.7 | n/a |" in record
    assert "did not settle within 5.12 µs" in record
    assert "simulation error" in record and "failed lock check" not in record and "missing" in record
    for name in ("i_up", "i_dn"):
        fc, zeta, _ = loopmath.loop(m[name], m["kvco"], m["r_lf"], m["c1"], m["c2"])
        assert f"{fc/1e3:.3g}, {zeta:.3g}" in record

    jitter = campaign.jitter_record(dict(results, expected=["jit_tt_27c_3.30v_r1"], units={}))
    assert "missing" in jitter and "in lock" not in jitter and "41588ec" in jitter.splitlines()[0]


def test_staging_rejects_a_drifted_pdk_before_writing(tmp_path, monkeypatch):
    kit = pdk.Pdk("gf180", tmp_path, "gf180mcuD", "test", "models.lib")
    (tmp_path / "SOURCES").write_text(f"open_pdks {'0'*40}\n")
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda _: kit)
    monkeypatch.setattr(campaign.runner, "ngspice_version", lambda: "ngspice-47")
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    with pytest.raises(SystemExit, match="toolchain drift"):
        campaign.stage()
    assert not campaign.STAGE.exists()


def campaign_stage_paths(tmp_path, monkeypatch):
    """Stage with fake model paths. Requests are composed but never simulated."""
    version = toolchain.load_pins(SIM_DIR)["pdk_version"]
    kit_path = tmp_path / "gf180mcuD"
    kit_path.mkdir()
    (kit_path / "SOURCES").write_text(f"open_pdks {version}\n")
    kit = pdk.Pdk("gf180", kit_path, "gf180mcuD", "test", "models.lib")
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda _: kit)
    monkeypatch.setattr(campaign.runner, "ngspice_version", lambda: "ngspice-47")
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    return kit


def test_staging_refuses_uncommitted_dut_bytes(tmp_path, monkeypatch):
    campaign_stage_paths(tmp_path, monkeypatch)
    repo = tmp_path / "checkout"
    sim = repo / "sim"
    shutil.copytree(SIM_DIR / "clk-mult-lock" / "testbench", sim / "clk-mult-lock" / "testbench")
    shutil.copyfile(SIM_DIR / "toolchain.json", sim / "toolchain.json")
    design = repo / "design" / "clock_multiplier"
    design.mkdir(parents=True)
    for source in (PLL, VCO):
        shutil.copyfile(source, design / source.name)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                    "commit", "--no-gpg-sign", "-qm", "Pin the DUT"], cwd=repo, check=True)
    modified = design / PLL.name
    modified.write_text(modified.read_text().replace("w=25u", "w=50u", 1))
    assert modified.read_bytes() != PLL.read_bytes()
    monkeypatch.setattr(campaign, "REPO", repo)
    monkeypatch.setattr(campaign, "SIM", sim)
    with pytest.raises(SystemExit, match=r"pll\.spice: its bytes differ from the pinned commit"):
        campaign.stage()
    assert not campaign.STAGE.exists()


def test_importing_campaign_preserves_pdk_root_selection(tmp_path, monkeypatch):
    monkeypatch.delenv("GF180_PDK_PATH", raising=False)
    monkeypatch.delenv("PDK", raising=False)
    monkeypatch.setenv("PDK_ROOT", str(tmp_path))
    variant = tmp_path / "gf180mcuD"
    model = variant / "libs.tech/ngspice/sm141064.ngspice"
    model.parent.mkdir(parents=True)
    model.touch()
    imported = _module("clk_mult_campaign_pdk_root", SIM_DIR / "clk-mult" / "campaign.py")
    assert imported.pdk_mod.find_pdk(SIM_DIR).path == variant


def test_calibration_and_injection_have_the_same_differential_transimpedance(tmp_path):
    require_tools()
    kit = pdk.find_pdk(SIM_DIR)
    cal = [s for s in gen_tb.circuit() if s.startswith(("Vcalvdd ", "Vcal ", "Vcctl ", "Xcal ", "Ical "))]
    drive_port = gen_tb.noise_sources(1)[0].split(" trrandom")[0]
    got = measure(tmp_path, [
        f'.include "{kit.design_include}"',
        *[f'.lib "{kit.model_lib}" {s}' for s in corners.CORNERS["tt"].sections],
        f'.include "{VCO}"', ".temp 27", ".param vdd_val=3.3", *cal,
        "Xdriven calp calp ph0 ph4 calvdd 0 ctlc vco_delay_cell", f"{drive_port} dc 0 ac 1",
    ], ["noise v(oc_p,oc_n) ical dec 1 10meg 100meg", "setplot noise1",
        "let s_input = inoise_spectrum[0]^2", "let s_device = onoise_spectrum[0]^2",
        "ac lin 1 10meg 10meg", "let s_injected = mag(v(ph0,ph4))^2 * noise1.s_input",
        "let s_device = noise1.s_device"], ["s_injected", "s_device"])
    assert got["s_device"] > 0
    assert got["s_injected"] == pytest.approx(got["s_device"], rel=1e-5, abs=0)


def submit_to_test_worker(tmp_path, monkeypatch, kit, group="jitter"):
    """Stage and freeze the request as usual, with a local receipt and report."""
    campaign.stage()
    job = "klt-sim-abcd"

    def admit(_cmd, stem):
        stem.with_suffix(".json").write_text(json.dumps({"job_id": job}))
        return 0

    monkeypatch.setattr(campaign, "klt", admit)
    assert campaign.submit(group) == 0
    attempt = tmp_path / campaign.read_submit(group)["attempt"]
    frozen = json.loads((attempt / "frozen.json").read_text())
    stamp = frozen["models"]["pdk_expect"]["stamp_sha256"]
    pdk_stamp = {"stamp_sha256": stamp, "stamp_text": f"open_pdks {kit.version}"}
    environment = {"engine_version": "47", "remote": {"job_id": job, "worker_environment": {"pdk": pdk_stamp}}}
    return attempt, {"environment": environment, "units": [], "outdir": str(tmp_path / "worker")}


def test_collection_uses_submitted_inputs_and_checks_the_worker_toolchain(tmp_path, monkeypatch):
    kit = campaign_stage_paths(tmp_path, monkeypatch)
    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit)
    frozen = json.loads((attempt / "frozen.json").read_text())
    index = json.loads((attempt / "units.json").read_text())
    head, models = frozen["head"], frozen["models"]
    stamp = models["pdk_expect"]["stamp_sha256"]
    environment = fleet["environment"]
    pdk_stamp = environment["remote"]["worker_environment"]["pdk"]
    worker_dir = Path(fleet["outdir"])
    monkeypatch.setattr(campaign, "SIM", tmp_path / "sim")
    # Collection uses the copied stage and pins even if the working inputs are removed.
    shutil.rmtree(campaign.STAGE)
    for uid, meta in index.items():
        if meta["group"] != "jitter":
            continue
        stream = worker_dir / uid / "stdout.bin"
        stream.parent.mkdir(parents=True)
        values = {"locked": 1, "n_tj": gen_tb.JIT_N}
        stream.write_text("".join(f"m_{name} = {values.get(name, 0)}\n" for name in meta["grading"]["measure"]))
        stream.with_name("stderr.bin").write_text("")
        fleet["units"].append({"id": uid, "status": "pass", "exit_code": 0})
    report_path = attempt / "report.json"
    report_path.write_text(json.dumps(fleet))
    assert campaign.collect("jitter") == 0
    records = campaign.SIM / "clk-mult-jitter" / "records"
    [record] = records.glob(f"*-{head[:7]}.md")
    md = record.read_text()
    assert record.stem in md.splitlines()[0] and head in md and stamp in md and str(gen_tb.JIT_SEED) in md
    assert "free-running" in md
    result = json.loads(record.with_suffix(".json").read_text())
    assert result["head"] == head and result["models"] == models and len(result["units"]) == 7
    assert result["toolchain_pins"] == frozen["toolchain_pins"]
    assert result["dut_sha256"] == frozen["dut_sha256"]["jitter"]
    assert all(digest in md for digest in result["dut_sha256"].values())

    # ngspice exits 0 after a failed `alter`: every value is there, none is evidence
    uid = next(u for u in result["units"] if not u.startswith("free_"))
    stderr = worker_dir / uid / "stderr.bin"
    for name in ("stderr.bin", "stdout.bin"):
        stream = stderr.with_name(name)
        clean = stream.read_text()
        stream.write_text(clean + "Error: no such device or model name vmissing\n")
        rejected = campaign.unit_results("jitter")
        assert rejected["units"][uid]["status"] == "failed" and not rejected["units"][uid]["measurements"]
        assert "vmissing" in rejected["units"][uid]["message"]
        assert not campaign.campaign_passes("jitter", rejected)
        stream.write_text(clean)
    stdout = stderr.with_name("stdout.bin")
    complete = stdout.read_text()
    # A frozen request from before the sentinel change still exports an unlock
    # when the optional meas WHEN failed. The same RHS error alone is fatal.
    stdout.write_text("".join(f"m_{n} = 0\n" for n in index[uid]["grading"]["measure"] if n != "t_wide_last"))
    rhs_error = 'Error: RHS "t_wide_last" invalid\n'
    absent = "Error: measure  t_wide_last  when(WHEN) : out of interval\n" + rhs_error
    stderr.write_text(absent)
    assert campaign.unit_results("jitter")["units"][uid]["status"] == "ok"
    stderr.write_text(rhs_error)
    assert campaign.unit_results("jitter")["units"][uid]["status"] == "failed"
    stderr.write_text(absent)
    stdout.write_text(complete)
    assert campaign.unit_results("jitter")["units"][uid]["status"] == "failed"
    stderr.unlink()
    assert "stream is missing" in campaign.unit_results("jitter")["units"][uid]["message"]
    stderr.write_text("")

    def assert_unverified(reason):
        report_path.write_text(json.dumps(fleet))
        result = campaign.unit_results("jitter")
        assert all(unit["status"] == "unverified" and reason in unit["message"] and not unit["measurements"]
                   for unit in result["units"].values())
        assert not campaign.campaign_passes("jitter", result)

    environment["engine_version"] = "45"
    assert_unverified("older than the validated engine")
    del environment["engine_version"]
    assert_unverified("could not parse an ngspice version")
    environment["engine_version"] = "47"
    pdk_stamp["stamp_sha256"] = "b"*64
    assert_unverified("worker PDK stamp")
    pdk_stamp["stamp_sha256"] = stamp
    frozen_path = attempt / "frozen.json"
    frozen_path.write_text(json.dumps({key: value for key, value in frozen.items() if key != "toolchain_pins"}))
    assert_unverified("submission did not record a simulator pin")
    frozen_path.write_text(json.dumps(frozen))
    (attempt / "jitter" / "pll.spice").write_text("* modified staged DUT\n")
    assert_unverified("submitted DUT and request inputs")


def run_staged_unit(tmp_path, kit, attempt, fleet, group, uid):
    staged = attempt / group / f"{uid}.deck.spice"
    deck = tmp_path / "worker.spice"
    deck.write_text(staged.read_text().replace("$PDK_ROOT", str(kit.path.parent)))
    done = subprocess.run([runner.NGSPICE, "-b", str(deck)], cwd=staged.parent, capture_output=True)
    assert done.returncode == 0, done.stderr
    streams = Path(fleet["outdir"]) / uid
    streams.mkdir(parents=True)
    (streams / "stdout.bin").write_bytes(done.stdout)
    (streams / "stderr.bin").write_bytes(done.stderr)
    fleet["units"].append({"id": uid, "status": "pass", "exit_code": done.returncode})
    (attempt / "report.json").write_text(json.dumps(fleet))
    return campaign.unit_results(group), runner.parse_measurements(done.stdout.decode())


def ideal_kit(tmp_path, monkeypatch):
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    kit = campaign_stage_paths(tmp_path, monkeypatch)
    kit.model_lib.write_text("".join(f".lib {s}\n.endl {s}\n" for s in corners.CORNERS["tt"].sections))
    return kit


def lock_probe(response):
    """Known pre-step biases, eight buffered phases and a programmable step response.
    Keep the production qualification, replica alters, noise analysis and exports."""
    slow = response in ("slow", "stopped")
    clk_period = 25 if slow else 8
    sources = [
        "Vavdd avdd 0 3.3", "Vctl vctl 0 PWL(0 1.2 26u 1.2 27u 1.7 44u 1.7 46u 1.72)",
        "Bload avdd 0 I=1m*v(vctl)", "Bnb iref 0 V=v(vctl)/2", "Bpb xdut.pb 0 V=v(vctl)+0.4",
        "Bph ph0 0 V=v(vctl)+0.55", "Vnbcal nbcal 0 0", "Vpbcal pbcal 0 0",
        "Vcctl ctlc 0 1", "Vcal calp 0 1", "Vcup cup ctlc 0", "Vcdn cdn ctlc 0",
        "Bup 0 cup I=1u*(v(ctlc)+v(nbcal))", "Bdn cdn 0 I=1u*(v(calp)+v(pbcal))",
        "Ical 0 oc_p dc 0 ac 1", "Rn oc_p 0 1k", "Vn oc_n 0 0",
        "Vrc cr_a 0 0.25", "Vcc1 cc1 0 PWL(0 0 50u 1)", "Vcc2 cc2 0 PWL(0 0 50u 2)",
        # The last UP pulse straddles the step. The long DN pulse is entirely
        # post-step. Neither is the last *complete* pulse in the L4 interval.
        "Vup xdut.up 0 PWL(0 0 28u 0 28.0001u 3.3 28.0021u 3.3 28.0022u 0"
        " 29.999u 0 29.9991u 3.3 30.010u 3.3 30.0101u 0)",
        "Vdn xdut.dn 0 PWL(0 0 28u 0 28.0001u 3.3 28.0011u 3.3 28.0012u 0"
        " 31u 0 31.0001u 3.3 31.020u 3.3 31.0201u 0)",
        "Vg g 0 " + ("pulse(0 1 30.02u .1n .1n 4n 60u)" if response == "monotonic" else "0"),
    ]
    for k in range(8):
        node = "nominal2" if response == "spacing" and k == 2 else f"clk{k}"
        delay = 24_004 + clk_period*k/8
        drive = "0" if response == "stopped" else f"pulse(0 3.3 {delay}n .1n .1n 3n {clk_period}n)"
        sources.append(f"Vc{k} {node} 0 {drive}")
    if response == "spacing":
        # Change partway through qualification, after its first complete cycle.
        sources += ["Vlate2 late2 0 pulse(0 3.3 24006.4n .1n .1n 3n 8n)",
                    "Bc2 clk2 0 V=(time < 28.5u ? v(nominal2) : v(late2))"]

    def clock(name, node, edges):
        return f"V{name} {node} 0 PWL(0 0 " + " ".join(
            f"{t-.05:.6f}n 0 {t+.05:.6f}n 3.3 {t+9.95:.6f}n 3.3 {t+10.05:.6f}n 0"
            for t in edges) + ")"

    ref = [t + (1.5 if t >= 30_000 else 0) for t in range(24_020, 48_610, 40)]
    sources.append(clock("ref", "xdut.refd", ref))
    if slow:
        sources.append("Vfb xdut.fb 0 " + ("0" if response == "stopped" else
                                           "pulse(0 3.3 24004n .1n .1n 10n 125n)"))
    else:
        fb = []
        for t in ref:
            offset = -1.9
            if t >= 30_000:
                k = round((t - 30_021.5)/40)
                if response == "monotonic":
                    offset -= 1.4 * max(0, 1 - k/18)
                elif response == "lost" or (response == "recovers_late" and k < gen_tb.N_POST):
                    offset -= 1.4
                elif response == "ringing":
                    offset -= 1.4 * math.cos(2*math.pi*k/48)
            fb.append(t + offset)
        sources.append(clock("fb", "xdut.fb", fb))
    return "\n".join(sources) + "\n"


@pytest.mark.parametrize("response", ["spacing", "monotonic", "ringing", "lost", "recovers_late", "slow", "stopped"])
def test_composed_lock_measurements_and_control_verdict(tmp_path, monkeypatch, response):
    kit = ideal_kit(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.gen_tb, "lock_fragment", lambda _vc, r_zero: lock_probe(response if r_zero else "aligned"))
    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit, group="lock")
    positive, control = "lock_tt_27c_3.30v", "rzero_tt_27c_3.30v"
    if response == "monotonic":
        results, _ = run_staged_unit(tmp_path, kit, attempt, fleet, "lock", positive)
        unit = results["units"][positive]
        assert unit["status"] == "ok", unit["message"]
        assert not unit["failures"]
    results, exported = run_staged_unit(tmp_path, kit, attempt, fleet, "lock", control)
    unit = results["units"][control]
    assert unit["status"] == "ok", unit["message"]
    assert exported.keys() == gen_tb.lock_manifest()["measure"].keys()
    results["expected"] = list(results["units"])  # just the TT probes run here
    passed = campaign.campaign_passes("lock", results)
    m = unit["measurements"]
    assert m["vctl_avg"] == pytest.approx(1.7) and abs(m["vctl_pp"]) < 1e-10
    assert m["i_dd"] == pytest.approx(1.7e-3)
    assert (m["i_up"], m["i_dn"]) == pytest.approx((2.55e-6, 4.35e-6))
    assert (m["w_up"], m["w_dn"]) == pytest.approx((2.1e-9, 1.1e-9), abs=1e-12)
    if response == "spacing":
        assert m["locked"] == 1 and m["perr"] == pytest.approx(400e-12, abs=1e-12)
        assert [f["measurement"] for f in unit["failures"]] == ["perr"]
        assert not passed
    elif response == "monotonic":
        assert m["locked"] == 1 and m["pairs1"] == 128
        assert m["e_first"] == pytest.approx(-1.4e-9, abs=1e-12)
        assert m["n_ok"] == 110 and m["t_settle"] == pytest.approx(0.72e-6)
        assert [f["measurement"] for f in unit["failures"]] == ["pulse_ok_post"]
        assert not passed and "negative control failed" in campaign.lock_record(results)
    elif response == "recovers_late":
        assert m["locked"] == 1 and m["n_ok"] == 0 and m["t_settle"] == -1
        assert m["post_lost"] == 0 and m["ringing"] == 0 and not passed
    elif response in ("lost", "ringing"):
        reason = "post_lost" if response == "lost" else "ringing"
        assert m["locked"] == 1 and m["n_ok"] == 0 and m["t_settle"] == -1
        assert [f["measurement"] for f in unit["failures"]] == [reason]
        assert passed
    else:
        assert passed and m["locked"] == 0 and m["post_lost"] == 1
        assert m["pairs1"] < 128 and m["slips1"] > 0
        assert m["gain_complete"] == 0 and "kvco" in unit["unavailable"] and "kvco" not in m
        assert {"e_first", "e_pos", "e_neg", "n_ok", "t_settle", "ringing"}.isdisjoint(m)
        assert "incomplete step response" in campaign.lock_record(results)
        if response == "slow":
            assert m["slips0"] == 44 and m["t_mean"] == pytest.approx(25e-9)
        else:
            assert m["pairs1"] == 0 and {"t_mean", "dt0_mean", "perr"}.isdisjoint(m)


@pytest.mark.parametrize(("period_ns", "failed_alter"), [(8, False), (8, True), (1000/120, False), (1000/120, True)])
def test_composed_jitter_deck_retains_a_measured_unlock(tmp_path, monkeypatch, period_ns, failed_alter):
    kit = ideal_kit(tmp_path, monkeypatch)
    sources = ["Vrail avdd 0 3.3", "Vctl vctl 0 1.7", "Vg g 0 1",
               "Vref xdut.refd 0 pulse(0 3.3 20n .1n .1n 19n 40n)",
               "Vfb xdut.fb 0 pulse(0 3.3 20n .1n .1n 19n 40n)",
               f"Vclk clk0 0 pulse(0 3.3 4n .1n .1n 3.9n {period_ns}n)"]
    monkeypatch.setattr(campaign.gen_tb, "jitter_fragment", lambda *a, **kw: "\n".join(sources) + "\n")
    if failed_alter:
        def manifest_with_error(*args, **kwargs):
            manifest = gen_tb.jitter_manifest(*args, **kwargs)
            manifest["analyses"].append("alter vmissing dc = 1")
            return manifest
        monkeypatch.setattr(campaign.gen_tb, "jitter_manifest", manifest_with_error)

    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit)
    uid = "jit_tt_27c_3.30v_r1"
    results, exported = run_staged_unit(tmp_path, kit, attempt, fleet, "jitter", uid)
    assert exported.keys() == gen_tb.jitter_manifest()["measure"].keys()
    assert exported["locked"] == 0 and exported["t_wide_last"] == -1
    unit = results["units"][uid]
    if failed_alter:
        assert unit["status"] == "failed" and "vmissing" in unit["message"]
        assert not unit["measurements"] and not unit["failures"]
    else:
        assert unit["status"] == "ok", unit["message"]
        m = unit["measurements"]
        failed = {f["measurement"] for f in unit["failures"]}
        if period_ns == 8:
            assert m == exported and m["n_tj"] == 2048 and failed == {"locked"}
        else:
            assert m == {"locked": 0, "n_tj": 2002, "t_wide_last": -1}
            assert failed == {"locked", "n_tj"}
            assert "incomplete jitter window (2002/2048 crossings)" in campaign.jitter_record(results)


@pytest.mark.parametrize("free", [False, True])
def test_incomplete_clock_window_has_no_jitter_result(tmp_path, monkeypatch, free):
    monkeypatch.setattr(gen_tb, "JIT_N", 16)
    monkeypatch.setattr(gen_tb, "JIT_T_W0", 100e-9)
    monkeypatch.setattr(gen_tb, "jitter_stop", lambda _: 180e-9)
    tb = gen_tb.jitter_manifest(free=free)
    sources = ["Vrail avdd 0 3.3", "Vg g 0 PWL(0 1 50n 1 50.2n 0)",
               "Vc clk0 0 pulse(0 3.3 5n .1n .1n 3.9n 8n)"]
    got = measure(tmp_path, sources, tb["analyses"], list(tb["measure"]))
    assert got.keys() == tb["measure"].keys()
    assert got["jit8_pp"] == gen_tb.UNAVAILABLE and got["n_tj"] < tb["checks"]["n_tj"]["min"]
    if not free:
        assert got["locked"] == 0


@simulator
@pytest.mark.parametrize("frequency", [115.27e6, 100e6])
def test_free_running_capture_contains_a_full_fitted_grid(tmp_path, frequency):
    tb = gen_tb.jitter_manifest(free=True)
    period = 1 / frequency
    sources = ["Vrail avdd 0 3.3", "Vctl vctl 0 1.7",
               f"Vc clk0 0 pulse(0 3.3 5n .1n .1n 3.9n {period})"]
    got = measure(tmp_path, sources, tb["analyses"], list(tb["measure"]))
    assert set(tb["checks"]) == {"n_tj"} and got.keys() == tb["measure"].keys()
    assert got["n_tj"] == 2048
    assert got["per_fit_ps"] == pytest.approx((period - gen_tb.T_CLK) * 1e12)
    assert got["jit8_pp"] < 1e-12


@simulator
def test_free_running_control_holds_both_filter_nodes_at_the_start_bias(tmp_path):
    require_tools()
    _, point, options = next(unit for unit in campaign.jitter_units() if unit[2].get("free"))
    kit = pdk.find_pdk(SIM_DIR)
    vc = options["vc0"]
    circuit = gen_tb.jitter_fragment(vc, options["na"], free=True)
    measurements = [f"meas tran {node}_{tag} AVG v({node}) FROM={start}n TO={stop}n"
                    for node in ("vctl", "vz") for tag, start, stop in (("early", 200, 300), ("late", 800, 900))]
    got = measure(tmp_path, [f'.include "{kit.design_include}"',
                  *[f'.lib "{kit.model_lib}" {s}' for s in point.corner.sections],
                  f'.include "{VCO}"', f'.include "{PLL}"', ".temp 27", ".param vdd_val=3.3",
                  ".options method=gear seed=131001", circuit],
                  ["set num_threads=1", "tran 100p 1u 0 50p", *measurements],
                  ["vctl_early", "vctl_late", "vz_early", "vz_late"])
    assert [got[key] for key in ("vctl_early", "vctl_late", "vz_early", "vz_late")] == pytest.approx([vc] * 4, abs=1e-4)


def test_early_pulse_narrowing_is_not_reported_as_acquisition(tmp_path):
    """UP pulses of 2.87 ns (2.60 ns phase error) are under the discriminator's
    width, so it goes quiet at reset release, long before L4 is met."""
    lock = testbench.load(SIM_DIR / "clk-mult-lock")
    discriminator = [line for line in gen_tb.circuit()
                     if line.split()[0] in ("Eup", "Edn", "Tup", "Tdn", "Rdup", "Rddn", "Bgl")]
    analyses = [*gen_tb.sample_intervals(), *gen_tb.last_wide_pulse_lines(),
                next(line for line in lock.analyses if line.startswith("let t_wide_last_rel ="))]
    got = measure(tmp_path, [
        "Vrst rst_n 0 PWL(0 0 50n 0 50.5n 3.3)",
        "Vup xdut.up 0 pulse(0 3.3 100n 10p 10p 2.86n 40n)",
        "Vdn xdut.dn 0 0", ".param vdd_val=3.3", *discriminator],
        ["tran 100p 2u 0 100p", *analyses], ["t_wide_last_rel"])
    assert 0 < got["t_wide_last_rel"] < 1e-9
    assert not {"t_wide_last", "t_wide_last_rel"} & set(lock.checks)
    assert not campaign.control_evidence(got)
    assert not any(name.startswith("t_lock") for name in [*lock.measure, *lock.checks])


def test_failed_control_commands_are_diagnosed_although_ngspice_exits_zero(tmp_path):
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    deck = tmp_path / "d.spice"
    deck.write_text("\n".join([
        "* diagnostics probe", "Vg g 0 1", "R1 g 0 1k", ".control", "tran 1n 10n",
        "meas tran t_wide_last WHEN v(g)=0.5 FALL=last TD=0", "let t_wide_last_rel = t_wide_last-5e-08",
        "alter vmissing dc = 1", ".endc", ".end"]) + "\n")
    done = subprocess.run([runner.NGSPICE, "-b", str(deck)], capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0
    streams = [done.stdout, done.stderr]
    assert any("vmissing" in line for line in campaign.diagnostics(streams, missing_pulse_end=True))
    assert len(campaign.diagnostics(streams, missing_pulse_end=True)) == 1
    assert len(campaign.diagnostics(streams, missing_pulse_end=False)) == 3


def test_attach_surfaces_the_client_error_and_status_names_the_files_it_wrote(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "OUT", tmp_path / "fleet")
    (tmp_path / "lock.submit.json").write_text(json.dumps({"job_id": "klt-sim-abcd", "attempt": "a"}))
    (tmp_path / "lock.json").write_text("an earlier transcript")

    def client(cmd, stdout, stderr, **_):
        assert "--collect-partial" not in cmd
        stderr.write(json.dumps({"error": {"code": "batch_boom", "message": "client says no"}}))
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(campaign.subprocess, "run", client)
    assert campaign.main(["attach", "lock"]) == 1
    assert "batch_boom: client says no" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="status"):
        campaign.main(["attach", "lock", "--partial"])
    assert campaign.status("lock") == 1
    printed_paths = capsys.readouterr().out
    for name in ("lock.status.log", "lock.status.json"):
        assert str(tmp_path / name) in printed_paths and (tmp_path / name).is_file()
    assert (tmp_path / "lock.json").read_text() == "an earlier transcript"
