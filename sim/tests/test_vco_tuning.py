"""The open-loop oscillator bench of DR-0002 (``sim/vco-tuning``): the committed
deck is what its generator writes, its limits are the record's, and its two
negative controls fail the check they exist to prove.

The simulator tests need ``ngspice``, the ``gf180mcuD`` PDK and the toolchain
``sim/toolchain.json`` pins; when any is absent they skip with the reason.
Each circuit run is one PVT point (``tt``, 27 C, 3.3 V) on this host, which is
the single-corner probe the dispatch rules allow; the 45-point grid runs on
the batch fleet. The scalar staircase and ideal-waveform tests need only
ngspice.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM_DIR / "vco-tuning"))
import gen_tb  # noqa: E402

from harness import cli, corners, pdk, runner, toolchain  # noqa: E402
from harness.pdk import PdkConfigError, PdkNotFound  # noqa: E402
from harness import testbench  # noqa: E402

EXPERIMENT = SIM_DIR / "vco-tuning"
FRAGMENT = EXPERIMENT / "testbench" / "vco_tuning.spice"
DESIGN = SIM_DIR.parent / "design" / "clock_multiplier" / "vco.spice"
simulator = pytest.mark.simulator
LIMITS = {"t_start": ("max", 100e-9), "margin_lo": ("min", 0.10), "margin_hi": ("min", 0.10),
          "perr_op": ("max", 100e-12), "n_rise": ("min", 6)}


def test_the_committed_bench_is_what_the_generator_writes(tmp_path):
    gen_tb.generate(tmp_path)
    for name in ("tb.json", "vco_tuning.spice"):
        assert (tmp_path / name).read_text() == (EXPERIMENT / "testbench" / name).read_text(), (
            f"{name} was edited by hand; re-run sim/vco-tuning/gen_tb.py")


def test_the_limits_are_the_records_and_name_measurements():
    tb = testbench.load(EXPERIMENT)
    assert {k for k, v in tb.checks.items() if v} == set(LIMITS)
    for name, (key, value) in LIMITS.items():
        assert tb.checks[name][key] == value, name
        assert name in tb.measure, name
    assert tb.corners == ("mos",)
    assert tb.temperatures_c == (-40.0, 27.0, 125.0) and tb.supply_tolerance == 0.1
    assert tb.netlist_provenance == "schematic"
    assert "scores no row" in tb.claim and "does not claim row 13" in tb.claim


def test_no_forced_start_in_the_bench_or_the_design():
    for path in (FRAGMENT, DESIGN):
        for line in path.read_text().splitlines():
            card = line.split("$")[0].split(";")[0].strip().lower()
            if not card or card.startswith("*"):
                continue
            assert not card.startswith(".ic"), f"{path}: {line}"
            assert not card.endswith("uic") and " uic" not in card, f"{path}: {line}"
    # Every source starts at zero: the quiet initial state the ramp lifts.
    for source in ("Vavdd", "Vctl"):
        line = next(l for l in FRAGMENT.read_text().splitlines() if l.startswith(source))
        assert re.match(rf"^{source}\s+\S+\s+0\s+PWL\(0 0 ", line), line


def test_the_ring_has_an_even_stage_count_and_one_swap():
    stages = re.findall(r"^Xs(\d) (\S+) (\S+) (\S+) (\S+) vdd vss vctl vco_delay_cell",
                        DESIGN.read_text(), re.M)
    assert [s[0] for s in stages] == ["0", "1", "2", "3"]
    driven = {out: (inp, inn) for _, inp, inn, outp, outn in stages for out in (outp, outn)}
    assert sorted(driven) == [f"ph{k}" for k in range(8)]
    # Stage k (k >= 1) takes stage k-1's outputs unswapped; stage 0 swaps them.
    assert driven["ph5"] == ("ph0", "ph4") and driven["ph4"] == ("ph3", "ph7")
    assert driven["ph2"] == ("ph5", "ph1") and driven["ph7"] == ("ph2", "ph6")


def staircase_check() -> tuple[str, int]:
    """The bench's ``n_rise`` control-block line and its number of steps."""
    analyses = testbench.load(EXPERIMENT).analyses
    steps = sum(1 for a in analyses if re.fullmatch(r"let f_\da = \d+/p8_\da", a))
    return next(a for a in analyses if a.startswith("let n_rise")), steps


def test_the_control_voltage_placement_assumes_a_rising_staircase_and_checks_it():
    """``s_bracket`` sums a 0-to-1 share per step pair, so it is a position in
    the staircase only when the frequency rises with VCTL at every step; the
    bench requires exactly that many rises."""
    expression, steps = staircase_check()
    assert steps >= 3
    for i in range(steps - 1):
        assert f"(f_{i + 1}a > f_{i}a ? 1 : 0)" in expression
    assert testbench.load(EXPERIMENT).checks["n_rise"]["min"] == steps - 1


def require_tools():
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    try:
        found = pdk.find_pdk()
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(f"the gf180mcuD PDK is not installed: {exc}")
    drifts = toolchain.check(found.version, runner.ngspice_version(), sys.version.split()[0])
    if drifts:
        pytest.skip("the pinned toolchain (sim/toolchain.json) is not satisfied: "
                    + "; ".join(str(d) for d in drifts))


def one_point_experiment(tmp_path: Path, design: Path = DESIGN, **variant) -> Path:
    """The generated bench at one temperature and supply, in ``tmp_path``."""
    directory = tmp_path / "vco-tuning" / "testbench"
    gen_tb.generate(directory, **variant)
    doc = json.loads((directory / "tb.json").read_text())
    doc["temperatures_c"] = [27]
    doc["supply_tolerance"] = 0.0
    doc["subckts"] = [str(design)]
    (directory / "tb.json").write_text(json.dumps(doc, indent=2) + "\n")
    return directory.parent


def run_one_point(experiment: Path, tmp_path: Path, capsys) -> tuple[int, str]:
    rc = cli.main(["run", str(experiment), "--corners", "tt", "--no-write", "--num-threads", "1",
                   "--workdir", str(tmp_path / "scratch")])
    out, err = capsys.readouterr()
    return rc, out + "\n" + err


@simulator
def test_the_nominal_point_passes_every_check(tmp_path, capsys):
    require_tools()
    rc, text = run_one_point(one_point_experiment(tmp_path), tmp_path, capsys)
    assert rc == 0, text
    assert "1/1 points ok" in text and "FAIL" not in text, text


def got(text: str, measurement: str) -> float:
    match = re.search(rf"FAIL: {measurement} \w+=[^ ]+ \(got (\S+)\)", text)
    assert match, text
    return float(match.group(1))


@simulator
def test_one_stage_loaded_extra_fails_the_phase_spacing_check(tmp_path, capsys):
    require_tools()
    rc, text = run_one_point(one_point_experiment(tmp_path, extra_load=30e-15), tmp_path, capsys)
    assert rc == 1, text
    assert "1/1 points ok" in text, text
    assert got(text, "perr_op") > 150e-12, text


@simulator
def test_a_control_range_that_stops_short_fails_the_margin_check(tmp_path, capsys):
    require_tools()
    rc, text = run_one_point(one_point_experiment(tmp_path, stair_top=1.3), tmp_path, capsys)
    assert rc == 1, text
    assert "1/1 points ok" in text, text
    assert got(text, "margin_hi") <= 0.0, text


@simulator
def test_the_staircase_check_counts_a_step_that_does_not_rise(tmp_path):
    """``n_rise`` as ngspice evaluates it, on frequencies fed to it: the
    nominal staircase scores six rises; a falling or a flat step loses one.
    Needs ngspice only, no PDK."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    expression, steps = staircase_check()

    def n_rise(frequencies: list[float]) -> int:
        lets = "\n".join(f"let f_{i}a = {f!r}" for i, f in enumerate(frequencies))
        deck = tmp_path / "staircase.spice"
        deck.write_text("V1 1 0 1\nR1 1 0 1k\n.op\n.control\n"
                        f"{lets}\n{expression}\necho n_rise = $&n_rise\n.endc\n.end\n")
        done = subprocess.run([runner.NGSPICE, "-b", str(deck)],
                              capture_output=True, text=True, check=False)
        match = re.search(r"^n_rise = (\d+)$", done.stdout, re.M)
        assert match, done.stdout + done.stderr
        return int(match.group(1))

    rising = [20e6, 84e6, 143e6, 189e6, 238e6, 290e6, 329e6][:steps]
    assert n_rise(rising) == steps - 1
    assert n_rise(rising[:3] + [120e6] + rising[4:]) == steps - 2
    assert n_rise(rising[:3] + [rising[2]] + rising[4:]) == steps - 2


@simulator
@pytest.mark.parametrize(("first_step_mhz", "second_step_mhz", "missing"), [
    ((20, 18), (84, 82), None),
    ((3.0, 2.9), (84, 82), None),   # the slow cold corners' lowest step (ss / -40 C / 2.97 V)
    ((2.0, 1.9), (84, 82), "f_0a"),  # three periods no longer fit the lowest step's window
    ((20, 18), (1, 80), "f_1a"),    # nominal window has no settled PH0 crossing
    ((20, 18), (9.9, 80), "f_1a"),  # fourth crossing falls during the supply ramp
    ((20, 18), (84, 8), "ps_1"),    # reduced window starts a period measurement it cannot finish
])
def test_periods_must_fit_their_supply_window(tmp_path, first_step_mhz, second_step_mhz, missing):
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")

    # A PWL phase in turns drives eight ideal outputs through the real bench.
    # It starts at 20 ns and advances at a constant rate for each half-window.
    steps = [(20, 18), second_step_mhz, (140, 138), (190, 188), (240, 238), (290, 288), (330, 328)]
    steps[0] = first_step_mhz
    phase = 0.0
    time_s = 20e-9
    knots = ["0 0", "20n 0"]
    for pair, half in zip(steps, gen_tb.half_durations(len(steps)), strict=True):
        for mhz in pair:
            time_s += half
            phase += mhz * 1e6 * half
            knots.append(f"{time_s} {phase:g}")
    design = tmp_path / "ideal.spice"
    design.write_text("\n".join([
        ".subckt vco avdd vss ctl ph0 ph1 ph2 ph3 ph4 ph5 ph6 ph7",
        f"Vphase turns 0 PWL({' '.join(knots)})",
        *(f"B{k} ph{k} 0 V=sin(2*pi*(V(turns)-{k}/8+0.88))" for k in range(8)),
        ".ends vco", "",
    ]))
    bench = testbench.load(one_point_experiment(tmp_path, design))
    kit = pdk.Pdk(name="ideal", path=tmp_path, variant="ideal", source="test", model_lib_rel="unused")
    point = corners.PvtPoint(corners.Corner("ideal", ()), 27.0, 3.3)
    result = runner.run_point(bench, kit, point, tmp_path / "work", num_threads=1)
    if missing is not None:
        assert result.status == "failed", result.measurements
        assert missing in result.missing, result.message
        return
    assert result.status == "ok", result.message
    assert result.measurements["f_0a"] == pytest.approx(first_step_mhz[0] * 1e6, rel=1e-3)
    assert result.measurements["n_rise"] == 6
    assert result.measurements["f_1a"] == pytest.approx(84e6)
