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
headroom = _module("clk_mult_headroom", SIM_DIR / "clk-mult" / "headroom.py")
noise_check = _module("clk_mult_noise_check", SIM_DIR / "clk-mult" / "noise_check.py")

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
        "locked", "lock_hold", "pulse_ok_post", "slips0", "slips1", "f_err_ppm", "dt0_maxabs", "perr",
        "post_lost", "ringing", "spacing_complete", "gain_complete"}
    assert lock.checks["dt0_maxabs"]["max"] == 2e-9 and lock.checks["lock_hold"]["min"] == gen_tb.LOCK_HOLD == 5e-6
    assert jitter.checks["jit8_pp"]["max"] == 0.30e-9 and jitter.checks["locked"]["min"] == 1
    assert gen_tb.LOCK_TOL == 3.5e-9 and gen_tb.JIT_N == 2048 and "8e-9" in " ".join(jitter.analyses)
    for tb in (lock, jitter):
        assert tb.subckts == (VCO, PLL) and tb.netlist_provenance == "schematic"
        assert "scores no row" in tb.claim and "does not claim row 13" in tb.claim
    # the committed deck is the near-lock bench; the 0.9 V start gets its own, longer one
    assert gen_tb.TIMES.t_step == gen_tb.T_STEP and gen_tb.Times(gen_tb.T_STEP_SLOW).t_step > gen_tb.T_STEP
    assert gen_tb.TIMES.n_acq == int((gen_tb.T_STEP - gen_tb.T_RST) // gen_tb.T_CMP)
    assert [p[3] for p in gen_tb.LOCK_POINTS][:4] == ["tt_27c_3.30v", "ff_-40c_3.63v", "ss_125c_3.63v", "ss_-40c_2.97v"]
    assert [p[0] for p in gen_tb.LOCK_POINTS][4:] == ["res_ff", "res_ss", "mimcap_ff", "mimcap_ss"]


def test_the_r_zero_control_shorts_the_filter_resistor_and_nothing_else():
    design = campaign.rzero_design(PLL.read_bytes()).decode()
    assert design.count("VR vctl vz 0") == 1 and "XR vctl vz vss" not in design
    assert design.replace("VR vctl vz 0", "XR vctl vz vss ppolyf_u_3k r_width=2u r_length=16.1u m=1") == PLL.read_text()


def test_the_noise_amplitude_is_the_density_over_twice_the_sample_interval():
    # the committed deck drives what the staged TT nominal unit drives
    staged = dict((u[0], u[2]) for u in campaign.jitter_units())["jit_tt_27c_3.30v_r1"]
    committed = (SIM_DIR / "clk-mult-jitter" / "testbench" / "clk_mult_jitter.spice").read_text()
    assert committed == gen_tb.jitter_fragment(staged["vc0"], staged["na"], flicker=staged["flicker"])
    assert gen_tb.white_sigma(3.8866e-24) == pytest.approx(1.394e-7, rel=1e-3)
    points = {p[3] for p in gen_tb.JIT_POINTS}
    assert set(gen_tb.S_TH_LOCK) == set(gen_tb.S_FL_LOCK) == points
    units = campaign.jitter_units()
    # per point: the realizations; at tt also one floor, one fine, one floor at the fine tolerance and one free-running
    assert len(units) == sum(campaign.realizations(p) for p in points) + 4
    assert campaign.realizations("ff_-40c_3.63v") == 16 and campaign.realizations("tt_27c_3.30v") == 4
    for uid, point, opt in units:
        ref = point.corner_id
        if uid.startswith(("floor_", "floorfine_")):
            assert opt["na"] == 0 and opt["flicker"] == ()
        else:
            assert opt["na"] == gen_tb.white_sigma(gen_tb.S_TH_LOCK[ref])
            assert opt["flicker"] == gen_tb.flicker_weights(*gen_tb.S_FL_LOCK[ref])
    by_id = {uid: opt for uid, _, opt in units}
    tag = "tt_27c_3.30v"
    # the tolerance controls change one thing each against the nominal realization
    changed = {f"floor_{tag}": {"na", "flicker"}, f"fine_{tag}": {"reltol"},
               f"floorfine_{tag}": {"na", "flicker", "reltol"}}
    for control, expected in changed.items():
        differing = {k for k in by_id[f"jit_{tag}_r1"] if by_id[control][k] != by_id[f"jit_{tag}_r1"][k]}
        assert differing == expected
    assert by_id[f"fine_{tag}"]["tmax"] == by_id[f"jit_{tag}_r1"]["tmax"] == gen_tb.JIT_TMAX
    assert by_id[f"fine_{tag}"]["reltol"] < by_id[f"jit_{tag}_r1"]["reltol"] == gen_tb.RELTOL
    # the ss decks run at the tighter tolerance; every other point keeps its own, and the
    # only other decks there are the two TT tolerance controls
    assert campaign.JITTER_RELTOL == {"ss": gen_tb.RELTOL_FINE}
    tight = {uid for uid, _, opt in units if opt["reltol"] == gen_tb.RELTOL_FINE}
    assert tight == {uid for uid, _, _ in units if "_ss_" in uid} | {f"fine_{tag}", f"floorfine_{tag}"}
    assert all(u[2]["reltol"] == gen_tb.RELTOL for u in units if "_ff_" in u[0])
    # every lock unit carries its own step time; only the 0.9 V starts take the long one
    slow = {uid for uid, _, opt in campaign.lock_units() if opt["t_step"] == gen_tb.T_STEP_SLOW}
    assert slow == {"lock_floor_ss_-40c_2.97v", "rzero_floor_ss_-40c_2.97v"}
    assert campaign.UNITS_PER_JOB["lock"] <= 6 and campaign.JOB_TIMEOUT_S <= 3500


def test_the_confidence_interval_is_student_t_over_the_realizations():
    values = [100.0, 110.0, 90.0, 100.0]
    mean, half = campaign.t_interval(values)
    assert mean == 100 and half == pytest.approx(3.182 * math.sqrt(200 / 3) / 2)
    assert campaign.t_interval([5.0]) == (5.0, None)
    assert campaign.T975[campaign.REALIZATIONS - 2] == 3.182
    # sixteen realizations: fifteen degrees of freedom
    assert campaign.T975[campaign.realizations("ff_-40c_3.63v") - 2] == 2.131
    assert campaign.allocation_verdict([250, 260], 255, 20) == "wholly below"
    assert campaign.allocation_verdict([350, 360], 355, 20) == "wholly above"
    assert campaign.allocation_verdict([260, 320, 270, 310], 290, 50).startswith("straddles; about ")


def test_the_injected_densities_are_those_of_the_committed_noise_record():
    record = json.loads((SIM_DIR / "clk-mult-lock" / "records" / f"{gen_tb.NOISE_RECORD}.json").read_text())
    for _, _, _, ref, _ in gen_tb.JIT_POINTS:
        unit = record["units"][f"noise_{ref}"]
        m = unit["measurements"]
        assert unit["status"] == "ok" and m["locked"] == 1 and m["closure"] <= 1e-6
        assert gen_tb.S_TH_LOCK[ref] == pytest.approx(m["s_th_10m"], rel=5e-4, abs=0)
        assert gen_tb.S_FL_LOCK[ref] == pytest.approx((m["s_fl_1m"], m["s_fl_100m"]), rel=5e-4, abs=0)
        # the split is a split, the thermal part is flat and the flicker part a power law
        assert m["s_th_10m"] + m["s_fl_10m"] == pytest.approx(m["s_in_10m"], rel=1e-6, abs=0)
        assert m["s_th_1m"] == pytest.approx(m["s_th_10m"], rel=0.02, abs=0)
        assert m["s_th_100m"] == pytest.approx(m["s_th_10m"], rel=0.02, abs=0)
        alpha = gen_tb.flicker_alpha(*gen_tb.S_FL_LOCK[ref])
        assert gen_tb.S_FL_LOCK[ref][0] * 10 ** -alpha == pytest.approx(m["s_fl_10m"], rel=0.02, abs=0)
        # one filter per decade: the ripple of that spacing, largest at the band edges
        assert gen_tb.flicker_error(*gen_tb.S_FL_LOCK[ref]) < 0.11


def test_the_noise_group_stops_at_the_step_with_the_lock_benchs_stimulus():
    units = campaign.noise_units()
    assert [u[0] for u in units] == [f"noise_{p[3]}" for p in gen_tb.JIT_POINTS]
    lock = {uid: opt for uid, _, opt in campaign.lock_units()}
    for uid, _, opt in units:
        assert opt["vc_start"] == lock[uid.replace("noise_", "lock_")]["vc_start"]
    manifest = gen_tb.noise_cal_manifest()
    assert manifest["analyses"][0].startswith(f"tran 200p {gen_tb.T_STEP + 100e-9!r} 0 1e-10")
    assert set(manifest["measure"]) >= set(gen_tb.NOISE_CAL_NAMES) | {"locked", "vctl_avg", "vin_op"}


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
    monkeypatch.setattr(gen_tb, "TIMES", gen_tb.Times(160e-9))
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


@pytest.mark.parametrize("fault", [None, "drift", "phase", "missing_fb", "misplaced_fb", "wide", "stuck", "post_wide", "late_lock"])
def test_lock_qualifies_one_pre_step_interval_and_times_the_lock(tmp_path, fault):
    # Every time is placed from the committed step time (the numbers were first
    # written for a 30 us step). The sources begin 5.98 us before the step, so a
    # clean run holds L4 for just under 6 us and locks that long after the reset.
    step = gen_tb.TIMES.t_step
    d = step * 1e9 - 30_000
    # CLK0 and its divide-by-five feedback start 2.10 ns late in the drift
    # control. From 27.06 us they advance 0.8 ns/us until the step. In the
    # late_lock control the FB edge alone runs 1.1 ns later for the last 2 us.
    nominal = [t + d for t in range(24_020, 30_101, 8)]

    def clk_edge(t):
        advance = 0.0008 * max(0, min(t, 30_000 + d) - (27_060 + d)) if fault == "drift" else 0
        return t + (2.10 if fault in ("drift", "phase") else 1.0) - advance

    def clock(name, node, edges):
        return f"V{name} {node} 0 PWL(0 0 " + " ".join(
            f"{t-.05:.5f}n 0 {t+.05:.5f}n 3.3 {t+3.95:.5f}n 3.3 {t+4.05:.5f}n 0"
            for t in edges) + ")"

    fb = [clk_edge(t) + (1.1 if fault == "late_lock" and t >= 28_000 + d else 0)
          for t in nominal[::5] if fault != "missing_fb" or t != 29_980 + d]
    if fault == "misplaced_fb":
        # Two FB edges in one slot, none in the next, but still 64 in total.
        fb[fb.index(clk_edge(29_940 + d))] -= 30
    pulse = {"stuck": "1", "wide": f"pulse(0 1 {27_500 + d}n .1n .1n 5n {50_000 + d}n)",
             "post_wide": f"pulse(0 1 {30_500 + d}n .1n .1n 5n {50_000 + d}n)"}.get(fault, "0")
    sources = ["Vrail avdd 0 3.3", clock("ref", "xdut.refd", nominal[::5]), clock("fb", "xdut.fb", fb),
               clock("clk", "clk0", map(clk_edge, nominal)), f"Vg g 0 {pulse}"]
    # Execute the committed lock analysis up to the separate step-response measurements.
    analyses = testbench.load(SIM_DIR / "clk-mult-lock").analyses
    step_response = analyses.index("let pulse_ok_post = (g_post < 0.5)") + 1
    got = measure(tmp_path, sources, [f"tran 200p {42_000 + d}n {24_000 + d}n", *analyses[1:step_response]],
                  ["locked", "dt0_maxabs", "slips0", "f_err_ppm", "pulse_ok_post", "lock_time", "lock_hold"])
    assert got["locked"] == int(fault in (None, "post_wide"))
    assert got["pulse_ok_post"] == int(fault not in ("post_wide", "stuck"))
    assert got["slips0"] == {"missing_fb": 1, "misplaced_fb": 2}.get(fault, 0)
    assert got["f_err_ppm"] == pytest.approx(800 if fault == "drift" else 0, abs=1)
    assert (got["dt0_maxabs"] > gen_tb.PHASE_TOL) == (fault in ("phase", "late_lock"))
    # The lock time is the start of the final interval meeting L4, held to the step.
    # The acquisition slots end at the step; the first paired slot holds the first edge.
    acq0, cmp = gen_tb.TIMES.t_acq0, gen_tb.T_CMP
    assert step - acq0 == gen_tb.TIMES.n_acq * cmp
    first_slot_end = acq0 + math.floor((nominal[0] * 1e-9 - acq0) / cmp) * cmp
    if fault in (None, "post_wide"):
        assert got["lock_hold"] == pytest.approx(step - first_slot_end, abs=1e-9)
        assert got["lock_time"] == pytest.approx(first_slot_end - gen_tb.T_RST, abs=1e-9)
        assert got["lock_hold"] > gen_tb.LOCK_HOLD
    elif fault == "wide":
        assert got["lock_hold"] == pytest.approx(2.5e-6, abs=10e-9)
        assert got["lock_time"] == pytest.approx(step - 2.5e-6 - gen_tb.T_RST, abs=10e-9)
    elif fault == "late_lock":
        # the FB edge is 2.10 ns late for the last 2 us: every acquisition slot
        # from there is bad to the step itself, so nothing was held
        assert got["lock_hold"] == 0 and got["lock_time"] == gen_tb.UNAVAILABLE and got["locked"] == 0
    elif fault == "stuck":
        assert got["lock_hold"] == 0 and got["lock_time"] == gen_tb.UNAVAILABLE
    else:
        assert got["lock_hold"] < gen_tb.LOCK_HOLD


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
    # a short sustained interval is evidence of never having locked; an unreported one is not
    short_hold = dict(_unit("ok", "lock_hold"), measurements={"lock_hold": gen_tb.LOCK_HOLD / 2, "locked": 1})
    assert ["did not sustain L4 for 5 us before the step"] == campaign.control_evidence(short_hold["measurements"])
    assert campaign.campaign_passes("lock", {**ok, "units": {"lock_a": _unit(), "rzero_a": short_hold}})
    assert not campaign.control_evidence({"t_wide_last_rel": 1e-9}) and not campaign.control_evidence({})
    assert not campaign.control_evidence({"lock_hold": gen_tb.LOCK_HOLD, "locked": 1})


def test_the_staged_jitter_decks_carry_their_own_tolerance_and_the_local_path_resolves(tmp_path, monkeypatch):
    require_tools()
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    campaign.stage()
    tag = "tt_27c_3.30v"
    for uid, reltol in ((f"jit_{tag}_r1", gen_tb.RELTOL), (f"fine_{tag}", gen_tb.RELTOL_FINE),
                        (f"floor_{tag}", gen_tb.RELTOL), (f"floorfine_{tag}", gen_tb.RELTOL_FINE)):
        deck = (tmp_path / "stage" / "jitter" / f"{uid}.deck.spice").read_text()
        assert f".options reltol={reltol:g}" in deck and gen_tb.tran_line(gen_tb.JIT_TMAX) in deck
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
    # the step time of each lock deck is its own: the committed near-lock bench, or the long one for the 0.9 V start
    for uid, meta in index.items():
        if meta["group"] != "lock":
            continue
        deck = (stage / "lock" / f"{uid}.deck.spice").read_text()
        tm = gen_tb.Times(meta["options"]["t_step"])
        assert f"tran 200p {tm.t_stop!r} 0 1e-10" in deck and f"meas tran g_at_step FIND v(g) AT={tm.t_step!r}" in deck
        assert ".options reltol=0.001" in deck
    for group in ("lock", "jitter"):
        request = json.loads((stage / f"{group}.request.json").read_text())
        assert request["models"] == frozen["models"] == {"pdk": kit.variant, "pdk_expect": {"stamp_sha256": stamp}}
        assert request["options"]["require_pdk_match"]
        # every job is one wave of at most UNITS_PER_JOB decks, each with its own worker
        assert request["batch"]["max_units_per_job"] == request["options"]["max_workers"] == campaign.UNITS_PER_JOB[group]
        assert request["batch"]["job_timeout_s"] == campaign.JOB_TIMEOUT_S
        assert all(d["timeout_s"] == campaign.UNIT_TIMEOUT_S for d in request["decks"])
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
    monkeypatch.setattr(gen_tb, "jitter_stop", lambda _: 700e-9)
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


def test_tolerance_pair_replays_the_calibrated_noise_streams(tmp_path):
    """The nominal and the tighter-tolerance TT units draw the same streams: the
    seed, not the tolerance, sets the noise."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip("ngspice is not on PATH")
    tag = "tt_27c_3.30v"
    units = {uid: options for uid, _, options in campaign.jitter_units()}
    n = 2048
    streams = []
    for uid in (f"jit_{tag}_r1", f"fine_{tag}"):
        opt = units[uid]
        sources = gen_tb.noise_sources(opt["na"], opt["flicker"])
        options = gen_tb.jitter_manifest(opt["tmax"], opt["seed"], reltol=opt["reltol"])["options"]
        deck = tmp_path / "noise.spice"
        deck.write_text("\n".join(["* four loaded differential ports",
            *[f"R{k} ph{k} 0 1" for k in range(8)], *sources, *[f".options {s}" for s in options],
            ".control", f"tran 50p {(n + 1) * gen_tb.JIT_NT} 0 {opt['tmax']}", "linearize",
            "set wr_singlescale", "wrdata samples " + " ".join(f"v(ph{k},ph{k+4})" for k in range(4)),
            ".endc", ".end"]))
        subprocess_run(runner.NGSPICE, "-b", str(deck), cwd=tmp_path)
        lines = (tmp_path / "samples").read_text().splitlines()
        streams.append([[float(x)/2 for x in line.split()[1:]] for line in lines[3:3+2*n:2]])
    assert len(streams[0]) == len(streams[1]) == n
    assert max(abs(x-y) for a, b in zip(*streams) for x, y in zip(a, b)) < 1e-4 * units[f"fine_{tag}"]["na"]


def test_the_jitter_sources_inject_the_requested_density():
    """The deck's own source lines at TT: the spectrum at a flicker-dominated, a
    mixed and a thermal-dominated frequency (noise_check.py, all four points)."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip("ngspice is not on PATH")
    for _, want, got in noise_check.check("tt_27c_3.30v"):
        assert got == pytest.approx(want, rel=0.2, abs=0)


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
         "let vdsat = abs(@m.xpup.mpl[vdsat])", "let i_up = op1.i_up", "let i_dn = op1.i_dn",
         "let i_up_limit = i(Vcup)"],
        ["i_up", "i_dn", "vds", "vdsat", "i_up_limit"])
    # the current-steering pump delivers its drawn 1:16 copy (3.125 uA) at both halves
    assert got["i_up"] == pytest.approx(3.125e-6, rel=0.03)
    assert got["i_dn"] == pytest.approx(3.125e-6, rel=0.20)
    # and at VDD - 0.2 V the source mirror is still saturated: the M4 upper control limit holds
    assert got["vds"] > got["vdsat"]
    assert got["i_up_limit"] == pytest.approx(got["i_up"], rel=0.05)


@pytest.mark.parametrize("control", [1.2, 1.8, 3.0])
def test_the_idle_pump_dummy_node_sits_at_the_control_voltage(tmp_path, control):
    """Between pulses both pairs feed the dummy node, where the two mirrors
    differ by about 0.5 uA. Left to itself it runs to a rail, and every pulse
    then charges a pair's common source from the filter."""
    require_tools()
    kit = pdk.find_pdk(SIM_DIR)
    header = [f'.include "{kit.design_include}"', *[
        f'.lib "{kit.model_lib}" {s}' for s in corners.CORNERS["tt"].sections], f'.include "{PLL}"', ".temp 27"]
    got = measure(tmp_path, [*header, "Vdd vdd 0 3.3", "Iunit 0 nb 50u",
        "MBN nb nb 0 0 nfet_03v3 w=20u l=1u", "XB nb pb vdd 0 pll_bias",
        f"Vc out 0 {control}", "Xidle 0 0 nb pb out vdd 0 pll_cp"],
        ["op", "let dm = v(xidle.dm)"], ["dm"])
    assert got["dm"] == pytest.approx(control, abs=0.03)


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
    modified.write_text(modified.read_text().replace("w=80u", "w=50u", 1))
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
    assert result["head"] == head and result["models"] == models and len(result["units"]) == len(campaign.jitter_units())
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
    Keep the production qualification, replica alters, noise analysis and exports.
    Every time is placed from the committed step time; ``d`` shifts the numbers
    that were first written for a 30 us step."""
    tm = gen_tb.TIMES
    d = tm.t_step * 1e9 - 30_000
    slow = response in ("slow", "stopped")
    clk_period = 25 if slow else 8
    us = lambda ns: f"{(ns + d) / 1000:g}u"  # noqa: E731
    sources = [
        "Vavdd avdd 0 3.3", f"Vctl vctl 0 PWL(0 1.2 {us(26_000)} 1.2 {us(27_000)} 1.7 {tm.t_inj0} 1.7 {tm.t_inj1} 1.72)",
        "Bload avdd 0 I=1m*v(vctl)", "Bnb iref 0 V=v(vctl)/2", "Bpb xdut.pb 0 V=v(vctl)+0.4",
        "Bph ph0 0 V=v(vctl)+0.55", "Vnbcal nbcal 0 0", "Vpbcal pbcal 0 0",
        "Vcctl ctlc 0 1", "Vcal calp 0 1", "Vcup cup ctlc 0", "Vcdn cdn ctlc 0",
        "Bup 0 cup I=1u*(v(ctlc)+v(nbcal))", "Bdn cdn 0 I=1u*(v(calp)+v(pbcal))",
        "Ical 0 oc_p dc 0 ac 1", "Rn oc_p 0 1k", "Vn oc_n 0 0",
        "Vrc cr_a 0 0.25", f"Vcc1 cc1 0 PWL(0 0 {tm.t_c1 + 1.6e-6:g} 1)", f"Vcc2 cc2 0 PWL(0 0 {tm.t_c1 + 1.6e-6:g} 2)",
        # The last UP pulse straddles the step. The long DN pulse is entirely
        # post-step. Neither is the last *complete* pulse in the L4 interval.
        f"Vup xdut.up 0 PWL(0 0 {us(28_000)} 0 {us(28_000.1)} 3.3 {us(28_002.1)} 3.3 {us(28_002.2)} 0"
        f" {us(29_999)} 0 {us(29_999.1)} 3.3 {us(30_010)} 3.3 {us(30_010.1)} 0)",
        f"Vdn xdut.dn 0 PWL(0 0 {us(28_000)} 0 {us(28_000.1)} 3.3 {us(28_001.1)} 3.3 {us(28_001.2)} 0"
        f" {us(31_000)} 0 {us(31_000.1)} 3.3 {us(31_020)} 3.3 {us(31_020.1)} 0)",
        "Vg g 0 " + (f"pulse(0 1 {us(30_020)} .1n .1n 4n {us(60_000)})" if response == "monotonic" else "0"),
    ]
    for k in range(8):
        node = "nominal2" if response == "spacing" and k == 2 else f"clk{k}"
        delay = 24_004 + d + clk_period*k/8
        drive = "0" if response == "stopped" else f"pulse(0 3.3 {delay:g}n .1n .1n 3n {clk_period}n)"
        sources.append(f"Vc{k} {node} 0 {drive}")
    if response == "spacing":
        # Change partway through qualification, after its first complete cycle.
        sources += [f"Vlate2 late2 0 pulse(0 3.3 {24006.4 + d:g}n .1n .1n 3n 8n)",
                    f"Bc2 clk2 0 V=(time < {us(28_500)} ? v(nominal2) : v(late2))"]

    def clock(name, node, edges):
        return f"V{name} {node} 0 PWL(0 0 " + " ".join(
            f"{t-.05:.6f}n 0 {t+.05:.6f}n 3.3 {t+9.95:.6f}n 3.3 {t+10.05:.6f}n 0"
            for t in edges) + ")"

    ref = [t + d + (1.5 if t >= 30_000 else 0) for t in range(24_020, 48_610, 40)]
    sources.append(clock("ref", "xdut.refd", ref))
    if slow:
        sources.append("Vfb xdut.fb 0 " + ("0" if response == "stopped" else
                                            f"pulse(0 3.3 {24004 + d}n .1n .1n 10n 125n)"))
    else:
        fb = []
        for t in ref:
            offset = -1.9
            if t >= 30_000 + d:
                k = round((t - (30_021.5 + d))/40)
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
    monkeypatch.setattr(campaign.gen_tb, "lock_fragment", lambda _vc, r_zero, _tm: lock_probe(response if r_zero else "aligned"))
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
                     if line.split()[0] in ("Eup", "Edn", "Bup", "Bdn", "Cup", "Cdn", "Bgl")]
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
    assert campaign.status("lock") == 1
    printed_paths = capsys.readouterr().out
    for name in ("lock.klt-sim-abcd.status.log", "lock.klt-sim-abcd.status.json"):
        assert str(tmp_path / name) in printed_paths and (tmp_path / name).is_file()
    assert (tmp_path / "lock.json").read_text() == "an earlier transcript"
    with pytest.raises(SystemExit, match=r"not \['also'\]"):
        campaign.main(["attach", "lock", "also"])


def test_a_split_submit_attaches_through_its_shard_map(tmp_path, monkeypatch, capsys):
    """A submit that klt splits into jobs keeps every job id and the map; the
    attach and the status commands go through them, one job at a time."""
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "OUT", tmp_path / "fleet")
    monkeypatch.setattr(campaign, "STAGE", tmp_path / "stage")
    design = b"* design\n"
    frozen = {"dut_sha256": {}, "request_sha256": {}, "units_sha256": hashlib.sha256(b"{}\n").hexdigest()}
    for group, per_job in campaign.UNITS_PER_JOB.items():
        (tmp_path / "stage" / group).mkdir(parents=True)
        (tmp_path / "stage" / group / "pll.spice").write_bytes(design)
        request = {"decks": [{"id": f"{group}{k}", "deck": f"{group}/{group}{k}.spice", "timeout_s": 3400}
                             for k in range(per_job)], "options": {}, "models": {}}
        path = tmp_path / "stage" / f"{group}.request.json"
        path.write_text(json.dumps(request))
        frozen["request_sha256"][group] = campaign.batch.request_identity(path)
        frozen["dut_sha256"][group] = {"pll.spice": hashlib.sha256(design).hexdigest()}
    (tmp_path / "stage" / "units.json").write_text("{}\n")
    (tmp_path / "stage" / "frozen.json").write_text(json.dumps(frozen))
    seen = []

    def client(cmd, stdout, stderr, **_):
        seen.append(cmd)
        if "--submit-only" in cmd:
            attempt = Path(cmd[cmd.index("-o") + 1])
            stdout.write(json.dumps({"sharded": True, "manifest_path": str(attempt / "batch-shards.json"),
                                     "shards": [{"index": 0, "job_id": "klt-sim-000000000001", "unit_count": 6},
                                                {"index": 1, "job_id": "klt-sim-000000000002", "unit_count": 6},
                                                {"index": 2, "job_id": "klt-sim-000000000003", "unit_count": 6}]}))
            (attempt / "batch-shards.json").write_text("{}")
            return subprocess.CompletedProcess(cmd, 0)
        stderr.write(json.dumps({"error": {"code": "batch_boom", "message": "client says no"}}))
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(campaign.subprocess, "run", client)
    assert campaign.submit("lock") == 0
    receipt = campaign.read_submit("lock")
    jobs = ["klt-sim-000000000001", "klt-sim-000000000002", "klt-sim-000000000003"]
    assert campaign.receipt_jobs(receipt) == jobs and receipt["manifest"] == "submit-lock-" + receipt["attempt"][12:] + "/batch-shards.json"
    assert (tmp_path / receipt["manifest"]).is_file() and receipt["sharded"] is True
    assert campaign.attach("lock") == 1
    attach_cmd = seen[-1]
    assert attach_cmd[attach_cmd.index("--attach") + 1] == str(tmp_path / receipt["manifest"])
    assert attach_cmd[attach_cmd.index("--max-units-per-job") + 1] == str(campaign.UNITS_PER_JOB["lock"])
    assert "client says no" in capsys.readouterr().out
    assert campaign.attach("lock", partial=True) == 1 and "--collect-partial" in seen[-1]
    assert campaign.status("lock") == 1
    assert [c[c.index("--job-status") + 1] for c in seen[-3:]] == jobs
    for job in jobs:
        assert (tmp_path / f"lock.{job}.status.json").is_file()


def test_the_headroom_bench_bids_the_pump_copies_from_the_design_bias_up_to_the_m4_limit():
    """One held-on pair, wired as the lock deck's replicas and fed by the design's
    own bias entry, steps up the control range from its floor to VDD - 0.2 V, each
    operating point solved from the one before, and every export is a plateau or
    a saturation margin."""
    lines = headroom.fragment(3.3).splitlines()
    assert [line for line in gen_tb.circuit() if line.startswith(("Xpup ", "Xpdn "))] == [
        "Xpup calvdd 0 nbcal pbcal cup calvdd 0 pll_cp", "Xpdn 0 calvdd nbcal pbcal cdn calvdd 0 pll_cp"]
    assert "Xpup vdd 0 nb pb cup vdd 0 pll_cp" in lines and "Xpdn 0 vdd nb pb cdn vdd 0 pll_cp" in lines
    assert "Vctl ctl 0 0.9" in lines and "Vdd vdd 0 {vdd_val}" in lines
    assert "{vdd_val" not in "\n".join(line for line in lines if not line.startswith("Vdd "))
    assert "MBN nb nb 0 0 nfet_03v3 w=20u l=1u" in lines and "XB nb pb vdd 0 pll_bias" in lines
    spec = headroom.manifest(3.63)
    assert spec["analyses"][0] == "op" and len(spec["measure"]) == len(headroom.STEPS) * 11
    assert spec["analyses"].count("op") == len(headroom.STEPS) and "alter vctl dc = 3.43" in spec["analyses"]
    assert "let src_vds = abs(@m.xpup.mpl[vds])" in spec["analyses"] and "let i_dn5 = op6.i_dn" in spec["analyses"]
    assert [spec["analyses"].index(f"let {name}0 = op1.{name}") < spec["analyses"].index("let i_dn5 = op6.i_dn")
            for name in ("src_vds", "i_up")] == [True, True]
    assert headroom.controls(3.3) == [0.9, 1.2, 1.5, 1.8, 2.1, 3.1] and headroom.controls(3.63)[-1] == 3.43
    assert [p[3] for p in headroom.POINTS] == [p[3] for p in gen_tb.JIT_POINTS] and headroom.STEPS[-1] is None
    assert gen_tb.VC_LO == headroom.STEPS[0]
    assert headroom.PLATEAU_TOL == 0.10 and headroom.STEPS[headroom.REFERENCE_STEP] == 1.5


def test_a_transient_that_stops_after_the_step_keeps_the_readings_before_it(tmp_path, monkeypatch):
    """ngspice goes on exporting after a transient aborts. A lock deck that
    stopped inside the step response keeps its acquisition and pre-step L4
    readings, flagged as read before the abort; nothing after the step, and
    nothing at all for a jitter deck or a stop before the step."""
    kit = campaign_stage_paths(tmp_path, monkeypatch)
    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit, group="lock")
    index = json.loads((attempt / "units.json").read_text())
    monkeypatch.setattr(campaign, "SIM", tmp_path / "sim")
    worker = Path(fleet["outdir"])
    uid = "lock_tt_27c_3.30v"
    streams = worker / uid
    streams.mkdir(parents=True)
    complete = {"locked": 0, "lock_hold": 0.0, "dt0_mean": -8.1e-9, "dt0_maxabs": 8.15e-9, "f_err_ppm": 22.0,
                "vctl_avg": 1.775, "w_up": 2.7e-10, "w_dn": 8.4e-9, "i_up": 2.94e-6, "t_wide_last": 31.9e-6,
                "t_wide_last_rel": 31.85e-6, "e_pos": 8e-10, "t_settle": -1.0, "kvco": 0.0, "c1": 0.0}
    text = "".join(f"m_{name} = {value}\n" for name, value in complete.items())
    (streams / "stdout.bin").write_text(text)
    (streams / "stderr.bin").write_text(
        'doAnalyses: TRAN:  Timestep too small; time = 3.23618e-05, timestep = 1.25e-22: trouble with node "vpbcal#branch"\n'
        "tran simulation(s) aborted\n")
    fleet["units"].append({"id": uid, "status": "pass", "exit_code": 0})
    (attempt / "report.json").write_text(json.dumps(fleet))
    unit = campaign.unit_results("lock")["units"][uid]
    assert unit["status"] == "failed" and "transient aborted at 32.4 us; readings before the reference step kept" in unit["message"]
    # before the step: kept; after it: gone
    assert {"dt0_mean", "w_dn", "vctl_avg", "lock_hold", "i_up"} <= set(unit["measurements"])
    assert not {"e_pos", "t_settle", "kvco", "c1"} & set(unit["measurements"])
    assert [f["measurement"] for f in unit["failures"]] == ["locked", "lock_hold", "dt0_maxabs"]
    verdict = campaign.unit_verdict(unit)
    assert verdict.startswith("locked min=1 (got 0)") and verdict.endswith(
        "[transient stopped after the step: transient aborted at 32.4 us; readings before the reference step kept]")
    record = campaign.lock_record(campaign.unit_results("lock"))
    row = next(line for line in record.splitlines() if line.startswith(f"| {uid} |"))
    assert row.startswith(f"| {uid} | 1.684 | n/a | 0 | 31.85 | -8.1 / 8.15 | 1.775 |"), row
    assert not campaign.campaign_passes("lock", campaign.unit_results("lock"))
    # before the step: nothing is kept
    (streams / "stderr.bin").write_text("doAnalyses: TRAN:  Timestep too small; time = 1.0e-05, timestep = 1e-22\n")
    unit = campaign.unit_results("lock")["units"][uid]
    assert unit["status"] == "failed" and not unit["measurements"] and "|" not in campaign.unit_verdict(unit)
    assert "simulator diagnostic" in unit["message"]
    # a jitter deck keeps nothing unless the whole capture ran
    (streams / "stdout.bin").write_text("m_jit8_pp = 1e-11\nm_n_tj = 2048\n")
    (streams / "stderr.bin").write_text("doAnalyses: TRAN:  Timestep too small; time = 2.0e-05, timestep = 1e-22\n")
    jit = next(u for u in index if index[u]["group"] == "jitter")
    (worker / jit).mkdir(parents=True)
    (worker / jit / "stdout.bin").write_text((streams / "stdout.bin").read_text())
    (worker / jit / "stderr.bin").write_text((streams / "stderr.bin").read_text())
    fleet["units"].append({"id": jit, "status": "pass", "exit_code": 0})
    (attempt / "report.json").write_text(json.dumps(fleet))
    monkeypatch.setattr(campaign, "read_submit", lambda group: {**campaign.read_submit(group), "attempt": attempt.name}
                        if group == "lock" else {**campaign.read_submit(group), "attempt": attempt.name})
    units = {u["id"]: u for u in fleet["units"] if u["id"] == jit}
    assert campaign.aborted([(streams / "stderr.bin").read_text()]) == 2.0e-05
    assert campaign.aborted(["nothing here"]) is None
    assert campaign.complete_before(2.0e-05, {**index[jit]}) == () and campaign.complete_before(None, {**index[uid]}) == ()
    assert campaign.complete_before(3.0e-05, {**index[uid]}) == campaign.PRE_STEP
    assert campaign.complete_before(1.0e-05, {**index[uid]}) == ()


def test_the_jitter_record_names_each_reading_under_its_own_heading(tmp_path, monkeypatch):
    """A returned jitter unit's row carries its noise amplitude from its own
    options, so the peak-to-peak residual sits under its heading and not under
    the amplitude's; every row is as wide as the heading."""
    kit = campaign_stage_paths(tmp_path, monkeypatch)
    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit, group="jitter")
    index = json.loads((attempt / "units.json").read_text())
    monkeypatch.setattr(campaign, "SIM", tmp_path / "sim")
    worker = Path(fleet["outdir"])
    for uid, exported in {"jit_ff_-40c_3.63v_r1": {"n_tj": 2048, "jit8_pp": 3.5381846836e-10, "jit8_rms": 5.3604323815e-11,
                                                   "phase_max": 9.5506454981e-09},
                          "floor_tt_27c_3.30v": {"n_tj": 2048, "jit8_pp": 1.132e-11, "jit8_rms": 1.313e-11}}.items():
        streams = worker / uid
        streams.mkdir(parents=True)
        exported = {name: exported.get(name, 0) for name in index[uid]["grading"]["measure"]}
        (streams / "stdout.bin").write_text("".join(f"m_{n} = {v}\n" for n, v in exported.items()))
        (streams / "stderr.bin").write_text("")
        fleet["units"].append({"id": uid, "status": "pass", "exit_code": 0})
    (attempt / "report.json").write_text(json.dumps(fleet))
    record = campaign.jitter_record(campaign.unit_results("jitter"))
    rows = {}
    for line in record.splitlines():
        if line.startswith("| "):
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows[cells[0]] = cells
    heading = rows["unit"]
    assert len(heading) == 14 and heading[4:7] == ["thermal σ (A)", "window p-p (ps)", "rms (ps)"]
    assert all(len(cells) == 14 for uid, cells in rows.items() if uid.startswith(("jit_", "floor_")))
    nominal, floor = rows["jit_ff_-40c_3.63v_r1"], rows["floor_tt_27c_3.30v"]
    assert nominal[1:8] == ["131001", "0.001", "50", "9.953e-08", "353.8", "53.6", "0"]
    assert nominal[10:13] == ["9.551", "0", "0"]
    assert nominal[13] == "locked min=1 (got 0); jit8_pp max=3.000000e-10 (got 3.538185e-10)"
    assert floor[13] == "locked min=1 (got 0)"
    assert floor[4:7] == ["0", "11.32", "13.13"]
    assert rows["jit_ss_125c_3.63v_r1"][:13] == ["jit_ss_125c_3.63v_r1", *(["—"] * 12)]


def headroom_run(tmp_path, monkeypatch, *, exit_code=0, drop=(), scale_dn=1.0, sign=1.0, report=True):
    """``headroom.run`` against a stand-in ``klt`` that returns flat plateaus."""
    kit, pins = pdk.find_pdk(SIM_DIR), toolchain.load_pins(SIM_DIR)
    monkeypatch.setattr(headroom.pdk_mod, "find_pdk", lambda sim: kit)
    monkeypatch.setattr(headroom.toolchain, "load_pins", lambda sim: pins)
    monkeypatch.setattr(headroom, "BUILD", tmp_path / "build")
    monkeypatch.setattr(headroom, "SIM", tmp_path / "sim")
    real_run = subprocess.run

    def klt(cmd, **kwargs):
        if cmd[0] != "klt":
            return real_run(cmd, **kwargs)
        out, report_path = Path(cmd[cmd.index("-o") + 1]), Path(cmd[cmd.index("--report-out") + 1])
        request = json.loads(Path(cmd[2]).read_text())
        stamp = request["models"]["pdk_expect"]["stamp_sha256"]
        if report:
            for deck in request["decks"]:
                if deck["id"] in drop:
                    continue
                values = {}
                for k in range(len(headroom.STEPS)):
                    values.update({f"{name}{k}": 0.5 for name, _ in headroom.READINGS})
                    values.update({f"src_vdsat{k}": 0.1, f"i_up{k}": sign * 3e-6, f"i_dn{k}": sign * 3e-6})
                if deck["id"].startswith("tt_"):
                    values[f"i_dn{len(headroom.STEPS) - 1}"] *= scale_dn
                (out / deck["id"]).mkdir(parents=True)
                (out / deck["id"] / "stdout.bin").write_text("".join(f"m_{n} = {v}\n" for n, v in values.items()))
                (out / deck["id"] / "stderr.bin").write_text("")
            report_path.write_text(json.dumps({
                "environment": {"remote": {"job_id": "klt-sim-0a", "worker_environment": {"pdk": {"stamp_sha256": stamp}}}},
                "units": [{"id": d["id"], "status": "pass", "exit_code": 0} for d in request["decks"]]}))
        return subprocess.CompletedProcess(cmd, exit_code, "", "")

    monkeypatch.setattr(headroom.subprocess, "run", klt)
    monkeypatch.setattr(headroom.campaign, "shard_drifts", lambda fleet, pins: [])
    monkeypatch.setattr(headroom.toolchain, "check", lambda *args: [])
    code = headroom.run()
    records = sorted((tmp_path / "sim").rglob("*-headroom.md"))
    return code, records[-1].read_text() if records else None


@pytest.mark.parametrize("fault,reason", [
    ({}, None),
    ({"drop": ("tt_27c_3.30v",)}, "tt_27c_3.30v: no valid result"),
    ({"scale_dn": 0.5}, "M4 limit does not hold"),
    ({"sign": -1.0}, "wrong delivery polarity"),
    ({"exit_code": 3}, "klt sim exit 3"),
])
def test_headroom_status_and_exit_follow_the_readings(tmp_path, monkeypatch, fault, reason):
    require_tools()
    code, record = headroom_run(tmp_path, monkeypatch, **fault)
    if reason is None:
        assert code == 0 and "**Status**: pass" in record
    else:
        assert code == 1 and "**Status**: fail" in record and reason in record
        if "sign" in fault or "scale_dn" in fault:
            assert "**M4 limit does not hold**" in record


def test_a_headroom_run_without_a_report_records_nothing_from_an_earlier_one(tmp_path, monkeypatch):
    require_tools()
    assert headroom_run(tmp_path, monkeypatch)[0] == 0
    before = sorted((tmp_path / "sim").rglob("*"))
    assert headroom_run(tmp_path, monkeypatch, exit_code=1, report=False)[0] == 1
    assert headroom.collect() == 1
    assert sorted((tmp_path / "sim").rglob("*")) == before


def test_a_zero_density_does_not_pass_a_density_comparison():
    """Densities are near 1e-24 A^2/Hz, far under pytest's default absolute
    tolerance, so every density comparison sets abs=0."""
    assert 0.0 != pytest.approx(gen_tb.S_TH_LOCK["tt_27c_3.30v"], rel=0.2, abs=0)


def test_the_noise_off_deck_has_no_live_noise_source(tmp_path):
    gen_tb.generate(tmp_path, na=0)
    deck = (tmp_path / "clk-mult-jitter" / "testbench" / "clk_mult_jitter.spice").read_text()
    assert "trrandom" not in deck


def test_the_generic_jitter_bench_runs_only_the_calibrated_point():
    tb = testbench.load(SIM_DIR / "clk-mult-jitter")
    points = corners.build_grid(corners.resolve_corners(tb.corners), tb.temperatures_c,
                                corners.supply_points(tb.nominal_supply_v, tb.supply_tolerance))
    assert [p.corner_id for p in points] == ["tt_27c_3.30v"]


def _record_json(experiment: str, identifier: str) -> dict:
    return json.loads((SIM_DIR / experiment / "records" / f"{identifier}.json").read_text())


def test_the_jitter_record_describes_the_submitted_calibration_not_the_current_one(monkeypatch):
    old = _record_json("clk-mult-jitter", "20261228-205751-c2b27dd")
    record = campaign.jitter_record(old, "old")
    assert "no separate flicker source" in record and gen_tb.NOISE_RECORD not in record
    assert "| tt_27c_3.30v | 3.674e-24 | no source | no source | 1.355e-07 |" in record
    new = _record_json("clk-mult-jitter", "20261229-045632-21a9cce")
    before = campaign.injected_table(new)
    monkeypatch.setattr(campaign.gen_tb, "S_TH_LOCK", {k: 1.0 for k in gen_tb.S_TH_LOCK})
    assert campaign.injected_table(new) == before


def test_an_unlocked_window_does_not_enter_the_allocation_statistics():
    # all three fitted ff windows of this record failed lock
    record = campaign.jitter_record(_record_json("clk-mult-jitter", "20261228-152622-cf6f1d0"), "old")
    assert "| ff_-40c_3.63v | 0 | — | — | — | — | — | no locked realization |" in record
    assert "wholly above" not in record
    unit = {"status": "ok", "measurements": {"locked": 1, "jit8_pp": 4e-10}}
    assert campaign.qualified(unit)  # locked and over budget stays in
    assert not campaign.qualified({**unit, "measurements": {"locked": 0, "jit8_pp": 1e-10}})


@pytest.mark.parametrize("fault", ["missing_export", "abort_after_step"])
def test_an_incomplete_noise_run_is_still_recorded_as_a_failure(tmp_path, monkeypatch, fault):
    kit = campaign_stage_paths(tmp_path, monkeypatch)
    attempt, fleet = submit_to_test_worker(tmp_path, monkeypatch, kit, group="noise")
    index = json.loads((attempt / "units.json").read_text())
    monkeypatch.setattr(campaign, "SIM", tmp_path / "sim")
    uid = "noise_tt_27c_3.30v"
    streams = Path(fleet["outdir"]) / uid
    streams.mkdir(parents=True)
    names = [n for n in index[uid]["grading"]["measure"] if n != "s_fl_1m"]
    (streams / "stdout.bin").write_text("".join(f"m_{n} = 1\n" for n in names))
    stopped = f"doAnalyses: TRAN:  Timestep too small; time = {gen_tb.T_STEP + 1e-8!r}, timestep = 1e-22\n"
    (streams / "stderr.bin").write_text(stopped if fault == "abort_after_step" else "")
    fleet["units"].append({"id": uid, "status": "pass", "exit_code": 0})
    (attempt / "report.json").write_text(json.dumps(fleet))
    assert campaign.collect("noise") == 1
    [record] = (campaign.SIM / "clk-mult-lock" / "records").glob("*-noise.md")
    md = record.read_text()
    row = next(line for line in md.splitlines() if line.startswith(f"| {uid} |"))
    assert "**Status**: fail" in md and "n/a" in row and "simulation error" in row
    assert row.count("|") == 17 and record.with_suffix(".json").is_file()


@pytest.mark.parametrize("extra", [["--corners", "ff"], ["--corners", "tt,ss"], ["--sabotage"]])
def test_the_cli_refuses_an_uncalibrated_jitter_selection_before_launch(monkeypatch, capsys, extra):
    def launched(*args, **kwargs):
        raise AssertionError("reached PDK resolution")
    monkeypatch.setattr(cli, "_resolve_pdk", launched)
    assert cli.main(["run", str(SIM_DIR / "clk-mult-jitter"), "--no-write", *extra]) == 2
    assert "calibrated only for corners tt" in capsys.readouterr().err


def test_the_cli_admits_the_calibrated_jitter_corner(monkeypatch):
    monkeypatch.setattr(cli, "_resolve_pdk", lambda: None)
    assert cli.main(["run", str(SIM_DIR / "clk-mult-jitter"), "--corners", "tt", "--no-write"]) == 1


def test_the_jitter_manifest_describes_the_sources_of_its_fragment(tmp_path):
    def text(na):
        gen_tb.generate(tmp_path, na=na)
        manifest = json.loads((tmp_path / "clk-mult-jitter" / "testbench" / "tb.json").read_text())
        return manifest["description"], manifest["evidence"]["extra"]["Noise"]

    description, noise = text(0)
    assert "no live noise source" in description and "no live noise source" in noise
    assert "thermal" not in description + noise and gen_tb.NOISE_RECORD not in noise
    description, noise = text(2e-7)
    assert "custom, uncalibrated amplitude (2e-07 A)" in description and "2e-07 A" in noise
    assert f"flicker densities from noise record {gen_tb.NOISE_RECORD}" in noise
    assert "white and flicker densities" in text(None)[1]


def test_the_density_report_does_not_follow_the_collectors_synthesis(monkeypatch):
    old = _record_json("clk-mult-jitter", "20261228-205751-c2b27dd")
    new = _record_json("clk-mult-jitter", "20261229-045632-21a9cce")
    before = campaign.injected_table(old), campaign.injected_table(new)
    monkeypatch.setattr(campaign.gen_tb, "JIT_NT", 2 * gen_tb.JIT_NT)
    monkeypatch.setattr(campaign.gen_tb, "FL_CORNERS", tuple(2 * f for f in gen_tb.FL_CORNERS))
    assert (campaign.injected_table(old), campaign.injected_table(new)) == before
    unknown = "\n".join(campaign.injected_table({**new, "head": "0" * 40}))
    assert "| tt_27c_3.30v | not recorded | not recorded | not recorded |" in unknown
    legacy = campaign.jitter_record(old, "old")
    assert "thermal (white)" not in legacy and "thermal σ" not in legacy and "thermal sigma" not in legacy
    assert "white (total 10 MHz density, flicker included)" in legacy and "white σ (A)" in legacy


def test_the_intervals_use_the_submitted_realizations_not_the_collectors_plan(monkeypatch):
    new = _record_json("clk-mult-jitter", "20261229-045632-21a9cce")
    before = campaign.jitter_record(new, "new")
    monkeypatch.setattr(campaign, "POINT_REALIZATIONS", {})
    assert campaign.jitter_record(new, "new") == before
    assert len(campaign.locked_values(new, "ff_-40c_3.63v", "jit8_pp")) == 16
