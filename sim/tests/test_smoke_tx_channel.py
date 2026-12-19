"""Simulator-backed acceptance of the smoke experiment
(``sim/smoke-tx-channel``): the committed deck runs cleanly on the pinned
PDK and ngspice, the harness's own corner-switching control passes on it and
fails when a planted PDK-free deck has nothing for a corner to move, and the
waveform grader reads a real ngspice dump.

These tests need ``ngspice`` on ``PATH``, the ``gf180mcuD`` PDK and the
toolchain ``sim/toolchain.json`` pins; when any is absent or drifted they
skip with the reason, so a PDK-free unit-test run stays green. Deselect them with ``-m "not simulator"``.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from harness import cli, corners, pdk, runner, testbench, toolchain
from harness.pdk import PdkConfigError, PdkNotFound
from measure.tx_waveform import load_wrdata, measure

SIM_DIR = Path(__file__).resolve().parents[1]
EXPERIMENT = SIM_DIR / "smoke-tx-channel"
CHANNEL = SIM_DIR / "common" / "channel_100basetx.spice"
RUN_FLAGS = ["--jobs", "2", "--num-threads", "1"]
LEG_B_PREFIXES = ("Vsup", "Vin", "XN", "XP", "Cblk", "Xch_b")
LEG_B_MEASURES = ("mdi_b_top", "isup_peak_b")

pytestmark = pytest.mark.simulator


def require_tools():
    """The pinned toolchain, or a skip naming what is missing or drifted."""
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    try:
        found = pdk.find_pdk()
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(f"the gf180mcuD PDK is not installed: {exc}")
    drifts = toolchain.check(found.version, runner.ngspice_version(), sys.version.split()[0])
    if drifts:
        pytest.skip("the pinned toolchain (sim/toolchain.json) is not satisfied: "
                    + "; ".join(str(drift) for drift in drifts))
    return found


def reduced_experiment(tmp_path: Path, drop_leg_b: bool = False) -> Path:
    """A copy of the experiment at one temperature and one supply (so a
    control run costs four points, not 72), optionally without leg B."""
    directory = tmp_path / "reduced" / "smoke-tx-channel" / "testbench"
    directory.mkdir(parents=True)
    for name in ("tb.json", "smoke_tx_channel.spice"):
        shutil.copy(EXPERIMENT / "testbench" / name, directory / name)
    doc = json.loads((directory / "tb.json").read_text())
    doc["temperatures_c"] = [27]
    doc["supply_tolerance"] = 0.0
    doc["subckts"] = [str(CHANNEL)]
    if drop_leg_b:
        fragment = (directory / "smoke_tx_channel.spice").read_text()
        kept = [line for line in fragment.splitlines() if not line.startswith(LEG_B_PREFIXES)]
        (directory / "smoke_tx_channel.spice").write_text("\n".join(kept) + "\n")
        doc["analyses"] = [a for a in doc["analyses"] if "mdi_b" not in a and "vsup" not in a]
        doc["measure"] = {k: v for k, v in doc["measure"].items() if k not in LEG_B_MEASURES}
        doc["checks"] = {k: v for k, v in doc["checks"].items() if k not in LEG_B_MEASURES}
    (directory / "tb.json").write_text(json.dumps(doc, indent=2) + "\n")
    return directory.parent


def test_pinned_pdk_has_the_design_include_and_every_corner_section():
    found = require_tools()
    assert found.variant == "gf180mcuD"
    assert found.design_include == found.path / "libs.tech" / "ngspice" / "design.ngspice"
    assert found.design_include.is_file() and found.model_lib.is_file()
    sections = found.lib_sections()
    missing = {s for c in corners.CORNERS.values() for s in c.sections} - sections
    assert not missing, sorted(missing)
    assert {"typical", "ff", "ss", "fs", "sf"} <= sections


def test_run_of_the_committed_deck_passes_at_every_temperature_and_supply(tmp_path, capsys):
    require_tools()
    experiment = tmp_path / EXPERIMENT.name
    shutil.copytree(EXPERIMENT / "testbench", experiment / "testbench")
    (tmp_path / "common").mkdir()
    shutil.copy(CHANNEL, tmp_path / "common")
    prior_bundle = experiment / "corners" / "previous"
    prior_bundle.mkdir(parents=True)
    prior_record = experiment / "records" / "previous.md"
    prior_record.parent.mkdir()
    prior_record.write_text("previous result\n")

    rc = cli.main(["run", str(experiment), "--corners", "tt", "--no-write",
                   "--workdir", str(tmp_path / "scratch"), *RUN_FLAGS])
    out, err = capsys.readouterr()
    assert rc == 0, err
    assert "9/9 points ok" in out
    assert "FAIL" not in err and "ERROR" not in err
    assert "nothing recorded" in out
    assert list(experiment.glob("corners/**/*")) == [prior_bundle]
    assert list(experiment.glob("records/**/*")) == [prior_record]
    assert prior_record.read_text() == "previous result\n"


def test_a_failed_check_fails_the_run_and_names_the_measurement(tmp_path, capsys):
    require_tools()
    directory = reduced_experiment(tmp_path)
    doc = json.loads((directory / "testbench" / "tb.json").read_text())
    doc["checks"]["delay_a"]["max"] = 4.0e-7
    (directory / "testbench" / "tb.json").write_text(json.dumps(doc, indent=2) + "\n")
    rc = cli.main(["run", str(directory), "--corners", "tt", "--no-write",
                   "--workdir", str(tmp_path / "scratch"), *RUN_FLAGS])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "1/1 points ok" in out
    assert re.search(r"FAIL: delay_a max=4\.000000e-07 \(got 5\.211", err), err


def test_selftest_shows_corner_switching_takes_effect(tmp_path, capsys):
    require_tools()
    directory = reduced_experiment(tmp_path)
    rc = cli.main(["selftest", str(directory), "--corners", "tt,ff",
                   "--workdir", str(tmp_path / "scratch"), *RUN_FLAGS])
    out, err = capsys.readouterr()
    assert rc == 0, err
    assert "ok: corner switching demonstrably changes the simulated result" in out


def test_selftest_fails_when_nothing_in_the_deck_depends_on_the_corner(tmp_path, capsys):
    require_tools()
    directory = reduced_experiment(tmp_path, drop_leg_b=True)
    fragment = (directory / "testbench" / "smoke_tx_channel.spice").read_text()
    devices = [line for line in fragment.splitlines() if not line.startswith("*") and "nfet_03v3" in line]
    assert devices == [] and "Xch_a" in fragment
    rc = cli.main(["selftest", str(directory), "--corners", "tt,ff",
                   "--workdir", str(tmp_path / "scratch"), *RUN_FLAGS])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "FAIL: process corner had no measurable effect even without sabotage" in err


def test_the_waveform_grader_reads_a_real_ngspice_dump(tmp_path):
    require_tools()
    tb = testbench.load(EXPERIMENT)
    tb.analyses = tb.analyses + ("wrdata mdi_a.dat v(mdi_a)", "wrdata rx_a.dat v(rx_a)")
    point = corners.PvtPoint(corners.CORNERS["tt"], 27.0, 3.3)
    result = runner.run_point(tb, pdk.find_pdk(), point, tmp_path / "point", num_threads=1)
    assert result.status == "ok", result.message
    assert result.measurements["delay_a"] == pytest.approx(521.1e-9, abs=0.2e-9)

    t, v = load_wrdata(tmp_path / "point" / "mdi_a.dat")
    assert len(t) > 20000 and t[0] == 0.0 and t[-1] == pytest.approx(4e-6)
    near = measure(t, v, levels=2)
    assert near.vpp == pytest.approx(2.19, abs=0.03)
    assert [(e.t_low, e.duration) for e in near.edges] == [
        (pytest.approx(20.05e-9, abs=0.02e-9), pytest.approx(0.93e-9, abs=0.05e-9)),
        (pytest.approx(61.05e-9, abs=0.02e-9), pytest.approx(0.93e-9, abs=0.05e-9)),
    ]
    assert near.edges[0].rising and near.edges[1].falling

    settled = measure(t, v, levels=2, ui=8e-9)
    (pulse,) = settled.holds
    assert (pulse.level, pulse.t_sample, pulse.value) == (
        pytest.approx(2.07, abs=0.03),
        pytest.approx(near.edges[0].t_mid + 20e-9, abs=1e-12),
        pytest.approx(1.94, abs=0.03),
    )
    assert (settled.peak_pos, settled.peak_neg, settled.symmetry_pct) == (pulse.value, None, None)

    t, v = load_wrdata(tmp_path / "point" / "rx_a.dat")
    # Measure the arriving pulse from its baseline to its peak. The later
    # undershoot puts 10% of the full trace's range below the starting voltage.
    peak = v.index(max(v))
    (far_rise,) = measure(t[:peak + 1], v[:peak + 1], levels=2).edges
    assert far_rise.rising
    assert far_rise.t_high - near.edges[0].t_high == pytest.approx(530e-9, abs=15e-9)
    assert far_rise.duration > 10 * near.edges[0].duration
