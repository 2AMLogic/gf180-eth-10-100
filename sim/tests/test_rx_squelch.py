"""Hermetic checks of the 10BASE-T squelch bench (issue #66): the committed
benches are what the generator writes, the stimuli are the cases the
issue asks for, the grader's data check is the look-up it sweeps, a refused
fleet launch is named in the record, and a local debug unit goes through the
harness's shared runner (issue #95). No PDK, no simulator."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SIM = REPO / "sim"
BENCH = SIM / "rx-squelch"
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(BENCH))

import grade as grading  # noqa: E402
import stimuli as st  # noqa: E402


def _load(name: str, campaign_module=None):
    """The bench's ``campaign.py`` and ``record.py`` by path: another bench
    has a ``campaign.py`` that its test module registers as ``campaign``, and
    ``record.py`` imports its sibling under that name."""
    spec = importlib.util.spec_from_file_location(f"rx_squelch_{name}", BENCH / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    pinned = sys.modules.get("campaign")
    sys.modules["campaign"] = campaign_module or module
    try:
        spec.loader.exec_module(module)
    finally:
        if pinned is None:
            sys.modules.pop("campaign", None)
        else:
            sys.modules["campaign"] = pinned
    return module


campaign = _load("campaign")
record = _load("record", campaign)

# other campaigns have a gen_benches.py too: load this one under its own name
_spec = importlib.util.spec_from_file_location("rx_squelch_gen_benches", BENCH / "gen_benches.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def test_committed_benches_match_the_generator():
    for name, fragment, doc in (("rx-squelch-tran", gen.tran_fragment(), gen.tran_manifest()),
                                ("rx-squelch-mc", gen.mc_fragment(), gen.mc_manifest())):
        directory = REPO / "sim" / name / "testbench"
        assert (directory / doc["netlist"]).read_text() == fragment
        assert json.loads((directory / "tb.json").read_text()) == doc


def test_the_matrix_is_m45_then_the_two_resistor_corners():
    pts = campaign.points()
    assert len(pts) == 7 * 9
    assert [p.corner.name for p in pts[::9]] == ["tt", "ff", "ss", "fs", "sf", "res_ff", "res_ss"]
    ids = [p.corner_id for p in pts]
    assert ids[45] == "res_ff_-40c_2.97v" and ids[-1] == "res_ss_125c_3.63v"


def test_threshold_cases_bracket_the_spec_levels_at_both_polarities():
    seen = {(kind, amp, sign) for _, kind, amp, _, sign in st.CASES}
    for sign in (1, -1):
        assert ("sub", 0.300, sign) in seen
        assert ("data", 0.585, sign) in seen
    assert {s for s, _ in st.NOISE} == {1, -1}
    assert st.NOISE_WIDTH_NS == 25.0


def test_frame_is_preamble_sfd_and_payload_in_the_rtl_order():
    levels = st.frame_levels()
    assert len(levels) == 2 * (64 + 32)
    assert levels[:4] == [-1, 1, 1, -1]  # IEEE 802.3: a 1 is low then high
    assert st.PREAMBLE[-4:] == [1, 0, 1, 1]


def brute_force_data_check(highs, sign, level_at):
    """The data check as a lookup at every latency: the rule grade.py sweeps."""
    want = [int(level * sign > 0) for level in st.frame_levels()]
    best = None
    for latency in grading.LATENCY_NS:
        wrong = sum(level_at(st.START_NS + i * st.HALF_BIT_NS + st.HALF_BIT_NS / 2 + latency) != w
                    for i, w in enumerate(want))
        if best is None or wrong < best[0]:
            best = (wrong, [latency])
        elif wrong == best[0]:
            best[1].append(latency)
    return best[0], best[1][len(best[1]) // 2]


def test_data_check_is_the_look_up_at_every_latency():
    for highs in ([(1000, 1050), (1100, 1150), (1200, 1250)],
                  [(950, 1090), (1205, 1260)],
                  [(500, 10100)],
                  [(400, 475), (600, 610), (590, 660), (700, 720)]):  # the last: overlapping, out of order
        level_at = lambda t, highs=highs: int(any(a <= t < b for a, b in highs))  # noqa: E731
        for sign in (1, -1):
            assert grading.data_mismatches(highs, sign) == brute_force_data_check(highs, sign, level_at)
    ones = sum(level > 0 for level in st.frame_levels())
    assert grading.data_mismatches([], 1) == (ones, grading.LATENCY_NS[len(grading.LATENCY_NS) // 2])


UNIT = "mc_tt_27c_3.30v"
TRAN = "tran_tt_27c_3.30v"
JOB_A, JOB_B = "klt-sim-0000000000aa", "klt-sim-0000000000bb"


@pytest.fixture
def staged(tmp_path, monkeypatch):
    for attr, path in (("BUILD", tmp_path), ("STAGE", tmp_path / "stage"),
                       ("OUT", tmp_path / "fleet"), ("RECORDS", tmp_path / "records")):
        monkeypatch.setattr(campaign, attr, path)
    monkeypatch.setitem(sys.modules, "record", record)
    monkeypatch.setattr(grading, "build", lambda tmp: tmp / "unused.vvp")
    campaign.STAGE.mkdir()
    (campaign.STAGE / "eth_rx_squelch.spice").write_text('.include "models/threshold pins.inc"\n')
    (campaign.STAGE / "models").mkdir()
    (campaign.STAGE / "models/threshold pins.inc").write_text("* thresholds\n")
    (campaign.STAGE / "samples.csv").write_text("1,2,3\n")
    (campaign.STAGE / "point.spice").write_text(".include eth_rx_squelch.spice\n")
    request = tmp_path / "all.request.json"
    request.write_text(json.dumps({"backend": "batch",
                                   "decks": [{"id": UNIT, "deck": "stage/point.spice", "inputs": ["stage/samples.csv"]},
                                             {"id": TRAN, "deck": "stage/point.spice"}],
                                   "options": {"threads_per_worker": 1, "max_workers": 8, "require_pdk_match": True},
                                   "batch": {"job_timeout_s": 3500}}))
    return request


def run_with_klt(monkeypatch, args, respond):
    """Use the campaign entry point and run its normal stdout/stderr handling."""
    def run(cmd, *, stdout, stderr, **kwargs):
        assert cmd[:2] == ["klt", "sim"]
        code, payload, log = respond(cmd)
        stdout.write(json.dumps(payload))
        stderr.write(log)
        return campaign.subprocess.CompletedProcess(cmd, code)

    with monkeypatch.context() as patch:
        patch.setattr(campaign.subprocess, "run", run)
        return campaign.main(args)


def submit_job(monkeypatch, job, error=None):
    def respond(cmd):
        assert "--submit-only" in cmd and Path(cmd[2]).name == "all.request.json"
        log = f"klt sim: batch job {job} submitting to storage\n"
        if error is not None:
            return 1, {"error": error}, log
        return 0, {"status": "submitted", "job_id": job}, log

    return run_with_klt(monkeypatch, ["submit", "0"], respond)


def attach_job(monkeypatch, job, *, marker=1, code=0, state="done", report_job=None):
    def respond(cmd):
        assert cmd[cmd.index("--attach") + 1] == job
        dest = Path(cmd[cmd.index("-o") + 1])
        unit_dir = dest / UNIT
        unit_dir.mkdir()
        if marker is not None:
            (unit_dir / "stdout.bin").write_text(f"m_marker = {marker}\n")
        payload = {"outdir": str(dest), "status": "error" if code else "pass", "unit_count": 1,
                   "passed": 1, "timed_out": 0, "errored": 0,
                   "environment": {"remote": {"job_id": report_job or job, "state": state}},
                   "units": [{"id": UNIT, "status": "pass", "exit_code": 0, "stdout": f"{UNIT}/stdout.bin"}]}
        Path(cmd[cmd.index("--report-out") + 1]).write_text(json.dumps(payload))
        return code, payload, ""

    return run_with_klt(monkeypatch, ["attach"], respond)


def test_collect_uses_only_the_selected_job_and_completed_attach(staged, monkeypatch):
    assert submit_job(monkeypatch, JOB_A) == 0
    assert attach_job(monkeypatch, JOB_A) == 0
    first, _ = record.load_report(False)
    (campaign.BUILD / "report.json").write_text(json.dumps(first))  # old shared report
    assert submit_job(monkeypatch, JOB_B) == 0
    with pytest.raises(SystemExit, match=JOB_B):
        campaign.main(["collect"])

    # A transport error left both a report and unit files, but neither is collectable.
    assert attach_job(monkeypatch, JOB_B, code=1) == 1
    with pytest.raises(SystemExit, match=JOB_B):
        campaign.main(["collect"])
    with pytest.raises(SystemExit, match="does not belong"):
        attach_job(monkeypatch, JOB_B, report_job=JOB_A)

    assert attach_job(monkeypatch, JOB_B, marker=None) == 0
    with pytest.raises(SystemExit, match="Missing collected artifact"):
        campaign.main(["collect"])
    assert not campaign.RECORDS.exists()

    assert attach_job(monkeypatch, JOB_B, marker=2) == 0
    assert campaign.main(["collect"]) == 1  # one synthetic stream, no complete grid
    data = json.loads(next(campaign.RECORDS.glob("*.json")).read_text())
    assert data["fleet_job_id"] == JOB_B and data["units"][UNIT]["measurements"]["marker"] == 2
    md = next(campaign.RECORDS.glob("*.md")).read_text()
    assert JOB_B in md and JOB_A not in md

    published = campaign.OUT / JOB_B / "report.json"
    other = json.loads(published.read_text())
    other["outdir"] = first["outdir"]
    published.write_text(json.dumps(other))
    with pytest.raises(SystemExit, match="does not belong"):
        campaign.main(["collect"])


def test_older_submit_receipt_can_reattach(staged, monkeypatch):
    receipt = {"schema_version": 1, "status": "submitted", "job_id": JOB_A}
    (campaign.BUILD / "submit.json").write_text(json.dumps(receipt))
    assert campaign.request_for(receipt) == staged
    with pytest.raises(SystemExit, match=JOB_A):
        campaign.main(["collect"])
    assert attach_job(monkeypatch, JOB_A) == 0
    fleet, _ = record.load_report(False)
    assert fleet["environment"]["remote"]["job_id"] == JOB_A
    assert fleet["refused_launches"] == []


def test_error_verdicts_are_collectable_only_after_the_job_finishes(staged, monkeypatch):
    assert submit_job(monkeypatch, JOB_A) == 0
    assert attach_job(monkeypatch, JOB_A, code=4, state="failed") == 4
    assert record.load_report(False)[0]["status"] == "error"
    assert attach_job(monkeypatch, JOB_A, code=4, state="running") == 4
    with pytest.raises(SystemExit, match=JOB_A):
        campaign.main(["collect"])


def test_failed_submit_preserves_the_admitted_job_and_its_request(staged, monkeypatch):
    assert submit_job(monkeypatch, JOB_A) == 0
    original = staged.read_bytes()
    staged.write_text(staged.read_text().replace('"max_workers": 8', '"max_workers": 4'))
    (campaign.STAGE / "eth_rx_squelch.spice").write_text("* DUT B\n")
    error = {"message": "upload failed before provisioner was called"}
    assert submit_job(monkeypatch, JOB_B, error) == 1
    assert not (campaign.BUILD / "refused").exists()
    assert any(error["message"] in p.read_text() for p in campaign.BUILD.glob("submit-*/submit.json"))

    def status_response(cmd):
        request = Path(cmd[2])
        assert cmd[3:] == ["--job-status", JOB_A, "--format", "json"]
        assert request.name == "all.request.json" and request.read_bytes() == original
        assert (request.parent / "stage/eth_rx_squelch.spice").read_text() == '.include "models/threshold pins.inc"\n'
        return 0, {"job_id": JOB_A, "state": "running"}, ""

    assert run_with_klt(monkeypatch, ["status"], status_response) == 0
    assert attach_job(monkeypatch, JOB_A) == 0


@pytest.mark.parametrize("changed", ["all.request.json", "stage/point.spice", "stage/eth_rx_squelch.spice",
                                     "stage/models/threshold pins.inc", "stage/samples.csv"])
def test_only_earlier_refusals_of_identical_inputs_are_named(staged, monkeypatch, changed):
    error = {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
             "message": "no room (capacity wait budget of 1800s exhausted after 8 launch attempt(s))"}
    assert submit_job(monkeypatch, JOB_A, error) == 1
    path = campaign.BUILD / changed
    if path == staged:
        path.write_text(path.read_text().replace('"max_workers": 8', '"max_workers": 4'))
    else:
        path.write_text(path.read_text() + "* revised\n")
    assert submit_job(monkeypatch, JOB_B, error) == 1
    other = "klt-sim-033"
    assert submit_job(monkeypatch, other, {"code": "batch_concurrency_cap"}) == 1
    # Historical entries had no staged-input digest. Their request is unknown.
    (campaign.BUILD / "refused/klt-sim-00.json").write_text(json.dumps({"job_id": "klt-sim-00", **error}))
    (campaign.STAGE / "unused.spice").write_text("* outside the submitted deck closure\n")
    selected = "klt-sim-0000000000cc"
    assert submit_job(monkeypatch, selected) == 0
    assert attach_job(monkeypatch, selected) == 0
    assert submit_job(monkeypatch, "klt-sim-dd", error) == 1
    line = record.fleet_line(record.load_report(False)[0])
    assert f"jobs {selected}" in line and JOB_B in line and JOB_A not in line
    assert line.index(JOB_B) < line.index(other) and "(batch_concurrency_cap)" in line
    assert "klt-sim-00 at" not in line and "klt-sim-dd" not in line
    assert "shared_vcpu_budget" in line and "8 launch attempt(s)" in line


def test_the_launch_error_is_read_from_either_stream():
    envelope = json.dumps({"schema_version": 1, "error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                                                          "message": "full"}})
    error = {"code": "batch_no_capacity", "limit": "shared_vcpu_budget", "message": "full"}
    assert campaign.error_envelope(envelope, "") == error
    assert campaign.error_envelope("", "klt sim: waiting for capacity: refused\n" + envelope + "\n") == error
    assert campaign.error_envelope("", "klt: batch job klt-sim-0123456789ab submitting to s3://b/jobs/x\n") == {}


def stub_local_klt(monkeypatch, uid, code=0):
    """Answer ``campaign.py local``'s ``klt sim``; what the child was given."""
    seen = {}

    def run(cmd, **kwargs):
        seen.update(command=cmd, **kwargs)
        unit = {"id": uid, "status": "pass" if code == 0 else "fail", "exit_code": code, "duration_s": 1.5,
                "diagnostics": [], "missing_outputs": []}
        return campaign.subprocess.CompletedProcess(cmd, code, stdout=json.dumps({"units": [unit]}), stderr="")

    monkeypatch.setattr(campaign.subprocess, "run", run)
    return seen


@pytest.fixture
def pinned_pdk(monkeypatch):
    """The campaign names the PDK install for the shared runner."""
    pdk = campaign.pdk_mod.Pdk(name="gf180", path=Path("/pinned/pdk/gf180mcuD"), variant="gf180mcuD",
                               source="test", model_lib_rel="m.lib")
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda sim: pdk)
    return pdk


@pytest.mark.parametrize("uid", [TRAN, UNIT])
def test_local_runs_one_staged_unit_through_the_shared_runner(staged, pinned_pdk, monkeypatch, capsys, uid):
    """``local <unit-id>`` is ``harness.batch.run_local`` on the staged request:
    its one deck on the local backend without the fleet-only options, one worker
    and one OpenMP thread, reported where ``collect --local`` reads; the staged
    request is as it was and KLT's exit code is the command's."""
    entry = [d for d in json.loads(staged.read_text())["decks"] if d["id"] == uid]
    original = staged.read_bytes()
    seen = stub_local_klt(monkeypatch, uid)
    assert campaign.main(["local", uid]) == 0
    out = campaign.BUILD / f"local-{uid}"
    assert seen["command"] == ["klt", "sim", str(campaign.BUILD / f"local-{uid}.request.json"), "--backend", "local",
                               "--format", "json", "-o", str(out), "--report-out", str(out / "report.json")]
    assert seen["cwd"] == campaign.REPO
    assert seen["env"]["KLT_SIM_MAX_WORKERS"] == "1" and seen["env"]["OMP_NUM_THREADS"] == "1"
    assert seen["env"]["PDK_ROOT"] == str(pinned_pdk.path.parent)
    assert json.loads((campaign.BUILD / f"local-{uid}.request.json").read_text()) == {
        "backend": "local", "decks": entry, "options": {"threads_per_worker": 1, "max_workers": 8}}
    assert staged.read_bytes() == original
    assert capsys.readouterr().out == f"klt sim exit 0\n{uid} pass 0 1.5 [] []\n"

    stub_local_klt(monkeypatch, uid, code=3)
    assert campaign.main(["local", uid]) == 3


def test_local_refuses_a_unit_that_was_not_staged(staged, pinned_pdk, monkeypatch):
    def no_run(*args, **kwargs):
        raise AssertionError("klt must not run for a unit that was never staged")

    monkeypatch.setattr(campaign.subprocess, "run", no_run)
    with pytest.raises(SystemExit, match="no unit 'zzz'"):
        campaign.main(["local", "zzz"])
    assert not list(campaign.BUILD.glob("local-*"))
