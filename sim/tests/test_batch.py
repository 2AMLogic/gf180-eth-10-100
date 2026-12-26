"""The batch executor (``harness/batch.py``) on synthetic fleet reports: no
fleet, network or PDK. The cases that matter are the negative ones -- a unit
the fleet did not verify must not become a measured point, and a record must
not claim pins the worker did not show."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness import batch, cli
from harness.corners import Corner, build_grid

PINS = {"pdk_version": "abc123", "ngspice_min_major": 46, "python_min": "3.11"}
GOOD_UNIT = {"status": "pass", "exit_code": 0, "timed_out": False}
STREAM = "m_f_op             =  1.250000e+08\n"


def _pdk(tmp_path):
    return batch.Pdk(name="gf180", path=tmp_path / "gf180mcuD", variant="gf180mcuD",
                     source="test", model_lib_rel="m.lib")


def _points():
    return build_grid([Corner("tt", ("typical",), "")], (27.0,), (3.3,))


def _collect(tmp_path, unit, stream=STREAM, **kwargs):
    (point,) = points = _points()
    out = tmp_path / "out" / point.corner_id
    out.mkdir(parents=True)
    if stream is not None:
        (out / "stdout.bin").write_text(stream)
    deck = tmp_path / "deck.spice"
    deck.write_text("* deck\n")
    units = {} if unit is None else {point.corner_id: unit}
    (result,) = batch.collect(
        SimpleNamespace(measure={"f_op": "f_op"}), points, {point.corner_id: str(deck)},
        units, tmp_path / "out", tmp_path / "bundle", **kwargs)
    return result


def test_a_verified_unit_with_its_measurements_is_ok(tmp_path):
    result = _collect(tmp_path, GOOD_UNIT)
    assert result.status == "ok" and result.measurements == {"f_op": 1.25e8}


@pytest.mark.parametrize("change", [
    {"status": "error"},
    {"status": "timeout", "timed_out": True},
    {"timed_out": True},
    {"exit_code": 1},
    {"exit_code": None},
    {"stdout_partial": True},
    {"stderr_partial": True},
])
def test_an_unverified_unit_is_never_graded_from_its_transcript(tmp_path, change):
    result = _collect(tmp_path, {**GOOD_UNIT, **change})
    assert result.status == "error" and result.message
    assert result.measurements == {} and result.missing == ["f_op"]


def test_a_point_without_a_unit_is_an_error_with_the_reports_reason(tmp_path):
    result = _collect(tmp_path, None, report_error="batch_no_capacity: full")
    assert result.status == "error" and result.measurements == {}
    assert "no unit" in result.message and "batch_no_capacity" in result.message


def test_a_verified_unit_without_its_measurements_fails(tmp_path):
    assert _collect(tmp_path, GOOD_UNIT, stream="").status == "failed"


def test_relocate_rewrites_pdk_and_frozen_includes_and_refuses_others(tmp_path):
    pdk = _pdk(tmp_path)
    deck = f'.include "{pdk.path}/a/design.ngspice"\n.include "/frozen/tb.spice"\n'
    text, inputs = batch.relocate(deck, pdk, {"/frozen/tb.spice": "tb.spice"})
    assert text == '.include "$PDK_ROOT/gf180mcuD/a/design.ngspice"\n.include "tb.spice"\n'
    assert inputs == ["tb.spice"]
    with pytest.raises(batch.BatchError):
        batch.relocate('.include "/elsewhere/x.spice"\n', pdk, {})


def test_the_request_states_a_job_bound_and_requires_the_pdk_match(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "compose_deck", lambda *a, **k: "* deck\n")
    decks = tmp_path / "decks"
    decks.mkdir()
    pdk = _pdk(tmp_path)
    pdk.path.mkdir()
    (pdk.path / "SOURCES").write_text("open_pdks abc123\n")
    request, paths = batch.build_request(None, pdk, _points(), decks, {}, 600, 1)
    assert request["batch"]["job_timeout_s"] <= 3600
    assert request["batch"]["job_ceiling_check"] == "enforce"
    assert request["options"]["require_pdk_match"] is True
    (unit,) = request["decks"]
    assert unit["timeout_s"] <= request["batch"]["job_timeout_s"]
    assert "inputs" not in unit and unit["id"] in paths


def test_klt_is_shown_the_harness_pdk_install_as_pdk_root(tmp_path, monkeypatch):
    """klt's local discovery uses the selected install and inherits the other environment."""
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, env=kwargs["env"])
        (tmp_path / "report.json").write_text('{"units": []}')
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    batch.submit(tmp_path / "request.json", tmp_path / "out", 600, pdk_root=Path("/pinned/pdk"))
    assert seen["env"]["PDK_ROOT"] == "/pinned/pdk"
    assert seen["env"]["PATH"] == os.environ["PATH"]
    assert "--wait-for-capacity" in seen["command"] and "600" in seen["command"]
    batch.submit(tmp_path / "request.json", tmp_path / "out", 600)
    assert seen["env"] is None


def test_batch_request_keeps_the_stamp_checked_before_the_active_pdk_changes(tmp_path, monkeypatch):
    active = tmp_path / "gf180mcuD"
    for install, revision in [("A", "abc123"), ("B", "def456")]:
        root = tmp_path / install
        model_dir = root / "libs.tech" / "ngspice"
        model_dir.mkdir(parents=True)
        (model_dir / "sm141064.ngspice").touch()
        (root / "SOURCES").write_bytes(f"open_pdks {revision}  \r\nmodels {install}\t\r\n".encode())
    active.symlink_to(tmp_path / "A")
    monkeypatch.setenv("GF180_PDK_PATH", str(active))
    monkeypatch.setattr(cli, "ngspice_version", lambda: "ngspice-46")
    monkeypatch.setattr(cli.toolchain_mod, "load_pins", lambda _: PINS)
    preflight = cli._toolchain_preflight

    def switch_after_preflight(pdk, allow_drift):
        result = preflight(pdk, allow_drift)
        assert result[1]["conforms"]
        active.unlink()
        active.symlink_to(tmp_path / "B")
        return result

    monkeypatch.setattr(cli, "_toolchain_preflight", switch_after_preflight)
    submitted = []

    def capture(request_path, outdir, capacity_wait_s, pdk_root):
        assert pdk_root == active.parent
        request = json.loads(request_path.read_text())
        deck = request_path.parent / request["decks"][0]["deck"]
        assert "gf180mcuD@abc123" in deck.read_text()
        submitted.append(request)
        return {"units": []}

    monkeypatch.setattr(batch, "submit", capture)
    # No worker units come back from the capture, so the disposable run fails.
    assert cli.main(["run", str(cli.SIM_DIR / "vco-tuning"), "--backend", "batch", "--corners", "tt",
                     "--no-write", "--workdir", str(tmp_path / "run")]) == 1
    (request,) = submitted
    digest_a = hashlib.sha256(b"open_pdks abc123\nmodels A").hexdigest()
    assert request["models"] == {"pdk": active.name, "pdk_expect": {"stamp_sha256": digest_a}}
    assert request["options"]["require_pdk_match"] is True


@pytest.mark.parametrize("contents", [None, b"  \r\n"])
def test_batch_preflight_refuses_an_unavailable_stamp(tmp_path, monkeypatch, capsys, contents):
    pdk = _pdk(tmp_path)
    pdk.path.mkdir()
    if contents is not None:
        (pdk.path / "SOURCES").write_bytes(contents)
    monkeypatch.setattr(cli, "_resolve_pdk", lambda: pdk)
    workdir = tmp_path / "scratch"
    assert cli.main(["run", str(cli.SIM_DIR / "vco-tuning"), "--backend", "batch",
                     "--allow-toolchain-drift", "--no-write", "--workdir", str(workdir)]) == 3
    assert "SOURCES" in capsys.readouterr().err
    assert not workdir.exists()


def _report(engine="46", stamp="open_pdks abc123"):
    worker = {"pdk": {"variant": "gf180mcuD", "root": "/opt/pdk", "stamp_text": stamp,
                      "stamp_scheme": "sources-sha256", "stamp_sha256": "f" * 64}}
    return {"environment": {"engine_version": engine, "remote": {"worker_environment": worker}}}


def test_the_record_environment_is_the_workers(tmp_path):
    results = [_collect(tmp_path, GOOD_UNIT)]
    results, ngspice, worker_pdk, summary = batch.fleet_environment(
        _report(), _pdk(tmp_path), results, PINS, False)
    assert ngspice == "ngspice-46" and summary["conforms"]
    assert worker_pdk.provenance()["version"] == "abc123"
    assert worker_pdk.provenance()["path"] == "/opt/pdk/gf180mcuD"
    assert results[0].status == "ok"


@pytest.mark.parametrize("report", [
    _report(engine=None), _report(engine="45"), _report(stamp="open_pdks other"),
    {"environment": {}},
])
def test_unknown_or_drifted_workers_do_not_satisfy_the_pins(tmp_path, report):
    results = [_collect(tmp_path, GOOD_UNIT)]
    demoted, _, _, summary = batch.fleet_environment(report, _pdk(tmp_path), results, PINS, False)
    assert not summary["conforms"]
    assert demoted[0].status == "error" and demoted[0].measurements == {}
    kept, _, _, summary = batch.fleet_environment(report, _pdk(tmp_path), results, PINS, True)
    assert not summary["conforms"] and summary["drift_allowed"] and kept[0].status == "ok"
