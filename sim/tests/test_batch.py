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


def test_submit_refuses_a_run_without_a_report_and_returns_one_with_klts_exit_code(tmp_path, monkeypatch):
    """The harness's ``submit`` keeps its own contract beside the campaigns'
    :func:`run_fleet`: a run that left no report is refused whatever ``klt``
    exited with, and a report comes back as a dictionary with the exit code."""
    request, report_path = tmp_path / "request.json", tmp_path / "report.json"
    outcome = {}

    def fake_run(command, **kwargs):
        if outcome["report"] is not None:
            report_path.write_text(outcome["report"])
        return SimpleNamespace(returncode=outcome["code"], stderr="klt: refused\n", stdout="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    for code in (0, 7):
        outcome.update(code=code, report=None)
        with pytest.raises(batch.BatchError) as refused:
            batch.submit(request, tmp_path / "out", 600)
        assert str(refused.value) == f"klt sim exited {code} without a report:\nklt: refused\n\n"
    outcome.update(code=7, report='{"units": [], "status": "error"}')
    assert batch.submit(request, tmp_path / "out", 600) == {"units": [], "status": "error", "_klt_exit": 7}


def _staged_request(tmp_path):
    """A two-unit deck-list request, as a campaign's ``stage`` writes it."""
    request = {"backend": "batch", "models": {"pdk": "gf180mcuD"},
               "decks": [{"id": "a", "deck": "stage/a.spice", "outputs": [], "timeout_s": 200},
                         {"id": "b", "deck": "stage/b.spice", "outputs": ["mdi.txt"], "timeout_s": 200}],
               "options": {"timeout_s": 200, "threads_per_worker": 1}, "batch": {"job_timeout_s": 3600}}
    path = tmp_path / "tx.request.json"
    path.write_text(json.dumps(request))
    return path, request


def test_run_local_runs_one_staged_unit_on_this_host_alone(tmp_path, monkeypatch, capsys):
    """``local <unit-id>``: the request is cut to that one deck with no batch
    section, ``klt`` runs it on the local backend with one worker, and the
    staged request is left as it was."""
    path, request = _staged_request(tmp_path)
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"units": [
            {"id": "b", "status": "pass", "exit_code": 0, "duration_s": 12.5, "diagnostics": [], "missing_outputs": []}]}))

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    assert batch.run_local(path, "b", pdk_root=Path("/pinned/pdk"), cwd=Path("/repo")) == 0
    assert seen["command"] == ["klt", "sim", str(tmp_path / "local-b.request.json"), "--backend", "local", "--format", "json",
                               "-o", str(tmp_path / "local-b"), "--report-out", str(tmp_path / "local-b" / "report.json")]
    assert seen["cwd"] == Path("/repo")
    assert seen["env"]["KLT_SIM_MAX_WORKERS"] == "1" and seen["env"]["PDK_ROOT"] == "/pinned/pdk"
    assert seen["env"]["PATH"] == os.environ["PATH"]
    assert json.loads((tmp_path / "local-b.request.json").read_text()) == {
        "backend": "local", "models": {"pdk": "gf180mcuD"}, "decks": [request["decks"][1]], "options": request["options"]}
    assert json.loads(path.read_text()) == request
    assert capsys.readouterr().out == "klt sim exit 0\nb pass 0 12.5 [] []\n"


def test_run_local_refuses_a_unit_the_request_does_not_name(tmp_path, monkeypatch):
    path, _ = _staged_request(tmp_path)

    def no_run(*args, **kwargs):
        raise AssertionError("klt must not run for a unit that was never staged")

    monkeypatch.setattr(batch.subprocess, "run", no_run)
    with pytest.raises(SystemExit) as refused:
        batch.run_local(path, "zzz")
    assert str(refused.value) == "no unit 'zzz'"
    assert not list(tmp_path.glob("local-*"))


def test_run_local_uses_the_deck_relative_to_the_staged_request(tmp_path, monkeypatch):
    staged, other = tmp_path / "campaign-a", tmp_path / "campaign-b"
    for directory, voltage in ((staged, 1), (other, 2)):
        (directory / "stage").mkdir(parents=True)
        (directory / "stage/b.spice").write_text(f"Vcheck node 0 {voltage}\n")
    path, _ = _staged_request(staged)

    def fake_run(command, *, cwd, **kwargs):
        local_request = cwd / command[2]
        (deck,) = json.loads(local_request.read_text())["decks"]
        assert (local_request.parent / deck["deck"]).read_text() == "Vcheck node 0 1\n"
        return SimpleNamespace(returncode=0, stdout='{"units": []}', stderr="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    assert batch.run_local(path.relative_to(tmp_path), "b", pdk_root=Path("/pinned/pdk"), cwd=other) == 0


def test_run_local_prints_klts_stderr_when_it_printed_no_report(tmp_path, monkeypatch, capsys):
    path, _ = _staged_request(tmp_path)
    monkeypatch.setattr(batch.subprocess, "run",
                        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="e" * 3000))
    assert batch.run_local(path, "a", pdk_root=Path("/pinned/pdk")) == 1
    assert capsys.readouterr().out == "klt sim exit 1\n" + "e" * 2000 + "\n"


def test_run_local_drops_the_pdk_match_option_and_pins_omp_threads_only_when_asked(tmp_path, monkeypatch):
    """``require_pdk_match`` is a fleet option and ``OMP_NUM_THREADS`` is the
    caller's; both are left alone unless the campaign asks (issue #95)."""
    path, request = _staged_request(tmp_path)
    request["options"]["require_pdk_match"] = True
    path.write_text(json.dumps(request))
    monkeypatch.setenv("OMP_NUM_THREADS", "4")
    seen = {}
    monkeypatch.setattr(batch.subprocess, "run",
                        lambda command, **kwargs: seen.update(kwargs) or SimpleNamespace(returncode=0, stdout="{}", stderr=""))

    assert batch.run_local(path, "a", pdk_root=Path("/pinned/pdk")) == 0
    assert seen["env"]["OMP_NUM_THREADS"] == "4"
    assert json.loads((tmp_path / "local-a.request.json").read_text())["options"]["require_pdk_match"] is True

    assert batch.run_local(path, "a", pdk_root=Path("/pinned/pdk"), drop_pdk_match=True, omp_threads=1) == 0
    assert seen["env"]["OMP_NUM_THREADS"] == "1" and seen["env"]["KLT_SIM_MAX_WORKERS"] == "1"
    assert "require_pdk_match" not in json.loads((tmp_path / "local-a.request.json").read_text())["options"]
    assert json.loads(path.read_text()) == request


def _no_run(*args, **kwargs):
    raise AssertionError("klt must not run for a unit that was never staged")


def test_run_grouped_local_runs_the_unit_from_its_groups_request(tmp_path, monkeypatch):
    """A campaign that stages one request per group indexes each unit's group
    in ``units.json``; each unit is cut and run from its own group's request,
    which differs from the other group's copy of the same deck."""
    build = tmp_path / "build"
    build.mkdir()
    path, request = _staged_request(build)
    other = {"backend": "batch", "models": {"pdk": "gf180mcuD"},
             "decks": [{**request["decks"][0], "outputs": ["pin.txt"], "timeout_s": 300}]}
    (build / "trim.request.json").write_text(json.dumps(other))
    (build / "units.json").write_text(json.dumps({"a": {"group": "trim"}, "b": {"group": "tx"}}))
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"units": [{"id": "b", "status": "pass"}]}))

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    monkeypatch.setattr(batch, "find_pdk", lambda: _pdk(tmp_path))
    for uid, deck in (("b", request["decks"][1]), ("a", other["decks"][0])):
        seen.clear()
        assert batch.run_grouped_local(build, uid, cwd=Path("/repo")) == 0
        assert seen["command"][:4] == ["klt", "sim", str(build / f"local-{uid}.request.json"), "--backend"]
        assert seen["cwd"] == Path("/repo") and Path(seen["env"]["PDK_ROOT"]) == tmp_path
        assert json.loads((build / f"local-{uid}.request.json").read_text())["decks"] == [deck]
    assert json.loads(path.read_text()) == request and json.loads((build / "trim.request.json").read_text()) == other


def test_run_grouped_local_refuses_an_id_the_index_does_not_name(tmp_path, monkeypatch):
    build = tmp_path / "build"
    build.mkdir()
    (build / "units.json").write_text(json.dumps({"b": {"group": "tx"}}))
    monkeypatch.setattr(batch.subprocess, "run", _no_run)
    with pytest.raises(SystemExit) as refused:
        batch.run_grouped_local(build, "zzz")
    assert str(refused.value) == "no unit 'zzz'"
    assert not list(build.glob("local-*"))


def test_run_grouped_local_leaves_an_unstaged_groups_request_to_run_local(tmp_path, monkeypatch):
    """A campaign may index a unit before it has composed that unit's deck:
    the index names it, and its group's absent request is what refuses it."""
    build = tmp_path / "build"
    build.mkdir()
    (build / "units.json").write_text(json.dumps({"r0": {"group": "replay"}}))
    monkeypatch.setattr(batch.subprocess, "run", _no_run)
    with pytest.raises(SystemExit) as refused:
        batch.run_grouped_local(build, "r0")
    assert str(refused.value) == "no unit 'r0': replay.request.json has not been staged"
    assert not list(build.glob("local-*"))


def _run_fleet(path, build, **kwargs):
    return batch.run_fleet(path, Path("/repo"), outdir=build / "out", report_path=build / "report.json",
                           transcript=build / "transcript.log", stdout_path=build / "stdout.json", **kwargs)


def test_run_fleet_submits_with_the_campaigns_job_flags_and_keeps_klts_streams(tmp_path, monkeypatch, capsys):
    """``run_fleet`` owns the command prefix, the output flags and the capture;
    the campaign adds its job flags and names the paths, and gets back ``klt``'s
    exit code and what it said on stderr."""
    build = tmp_path / "build"
    build.mkdir()
    path, _ = _staged_request(build)
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)
        kwargs["stderr"].write("klt: launched\n")
        return SimpleNamespace(returncode=0, stdout='{"units": []}')

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    assert _run_fleet(path, build, job_flags=("--max-units-per-job", "16", "--resume")) == (0, "klt: launched\n")
    assert seen["command"] == [
        "klt", "sim", str(path), "--backend", "batch", "--wait-for-capacity", "600",
        "--max-units-per-job", "16", "--resume",
        "--format", "json", "-o", str(build / "out"), "--report-out", str(build / "report.json")]
    assert seen["cwd"] == Path("/repo") and seen["check"] is False and seen["text"] is True
    assert (build / "transcript.log").read_text() == "klt: launched\n"
    assert (build / "stdout.json").read_text() == '{"units": []}'
    assert capsys.readouterr().out == f"klt sim exit 0; transcript {build / 'transcript.log'}\n"
    seen.clear()
    _run_fleet(path, build, label="trim")
    assert seen["command"][6:10] == ["600", "--format", "json", "-o"]
    assert capsys.readouterr().out == f"klt sim trim exit 0; transcript {build / 'transcript.log'}\n"


@pytest.mark.parametrize("append, kept", ((False, ""), (True, "stale\n")))
def test_run_fleet_returns_only_this_runs_stderr_with_a_nonzero_exit(append, kept, tmp_path, monkeypatch):
    """A launch the fleet refused writes no report: the code comes back with
    why, nothing is raised, and the previous transcript is replaced or extended."""
    build = tmp_path / "build"
    build.mkdir()
    path, _ = _staged_request(build)
    (build / "transcript.log").write_text("stale\n")

    def fake_run(command, **kwargs):
        kwargs["stderr"].write("batch_no_capacity: full\n")
        return SimpleNamespace(returncode=4, stdout="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    assert _run_fleet(path, build, append=append) == (4, "batch_no_capacity: full\n")
    assert not (build / "report.json").exists()
    assert (build / "transcript.log").read_text() == kept + "batch_no_capacity: full\n"
    assert (build / "stdout.json").read_text() == ""


def test_run_fleet_keeps_undecodable_stderr_bytes_and_can_leave_the_console_line_to_the_campaign(
    tmp_path, monkeypatch, capsys
):
    build = tmp_path / "build"
    build.mkdir()
    path, _ = _staged_request(build)

    def fake_run(command, **kwargs):
        os.write(kwargs["stderr"].fileno(), b"bad \xff byte\n")
        return SimpleNamespace(returncode=4, stdout="")

    monkeypatch.setattr(batch.subprocess, "run", fake_run)
    assert _run_fleet(path, build, announce=False) == (4, "bad \ufffd byte\n")
    assert (build / "transcript.log").read_bytes() == b"bad \xff byte\n"
    assert capsys.readouterr().out == ""


def test_fleet_summary_keeps_the_portable_part_of_a_report():
    assert batch.fleet_summary(None) is None and batch.fleet_summary({}) is None
    launch_failed = {"job_id": "klt-sim-5ed2f9c0c950", "state": "failed", "error": "launch timed out after 900.0s"}
    refused = {"job_id": "klt-sim-3ddeef50cda4", "state": "failed",
               "remote": {"error": "shared vCPU budget exceeded", "instance_type": "c7i.4xlarge"}}
    done = {"job_id": "klt-sim-58b2460bbe94", "state": "done", "remote": {"instance_type": "c7i.4xlarge"}}
    fleet = {"status": "error", "mode": "decks", "unit_count": 95, "passed": 79, "errored": 16, "timed_out": 0,
             "units": [{"id": "r0m_tt"}], "environment": {"remote": {"shards": [launch_failed, refused, done]}}}
    assert batch.fleet_summary(fleet) == {
        "status": "error", "submitted": 95, "passed": 79, "errored": 16, "timed_out": 0, "mode": "decks",
        "shards": [{"job_id": "klt-sim-5ed2f9c0c950", "state": "failed", "error": "launch timed out after 900.0s",
                    "instance_type": None},
                   {"job_id": "klt-sim-3ddeef50cda4", "state": "failed", "error": "shared vCPU budget exceeded",
                    "instance_type": "c7i.4xlarge"},
                   {"job_id": "klt-sim-58b2460bbe94", "state": "done", "error": None, "instance_type": "c7i.4xlarge"}]}


def test_a_report_without_a_shard_list_is_its_own_shard():
    fleet = {"status": "pass", "unit_count": 1, "passed": 1, "environment": {"remote": {"job_id": "klt-sim-1", "error": "x"}}}
    assert batch.fleet_summary(fleet)["shards"] == [
        {"job_id": "klt-sim-1", "state": None, "error": "x", "instance_type": None}]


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


def test_the_launch_error_is_read_from_either_stream():
    envelope = json.dumps({"schema_version": 1, "error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                                                          "message": "full"}})
    error = {"code": "batch_no_capacity", "limit": "shared_vcpu_budget", "message": "full"}
    assert batch.error_envelope(envelope, "") == error
    assert batch.error_envelope("", "klt sim: waiting for capacity: refused\n" + envelope + "\n") == error
    assert batch.error_envelope("", "klt: batch job klt-sim-0123456789ab submitting to s3://b/jobs/x\n") == {}
