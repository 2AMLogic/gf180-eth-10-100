"""The issue #55 campaign's record layer (``sim/rx-front-end/campaign.py``):
what the record says about a fleet launch, about an earlier launch kept
beside it, and the summary it counts from graded units. No fleet, no ngspice:
the unit trees are synthetic and shaped as ``collect`` writes them."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
CODES = ("00", "01", "10", "11")
NOMINAL = {"corner": "tt", "temp_c": 27.0, "vdd": 3.3}
#: The PDK stamp every synthetic request pins and every synthetic worker reports.
PIN = "51a3"
MODELS = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": PIN}}


@pytest.fixture
def campaign(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("rx_campaign_record", SIM_DIR / "rx-front-end" / "campaign.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for attr, tail in (("BUILD", ""), ("STAGE", "stage"), ("OUT", "fleet")):
        monkeypatch.setattr(module, attr, tmp_path / "build" / tail)
    module.BUILD.mkdir(parents=True)
    return module


def code(errors: int, zero: int | None = None, height_mv: float = 100.0, norm: float = 0.1, margin_v: float = -0.1) -> dict:
    """One boost code of a graded deck: ``errors`` wrong UIs, ``zero`` of them
    at the zero level and the rest at +1."""
    zero = errors if zero is None else zero
    return {"eye": {"height_mv": height_mv, "height_norm": norm, "margin_v": margin_v, "amplitude_v": 1.0, "eye_width_ns": 1.0},
            "sequence": {"errors": errors, "timing_margin_ns": 0.0,
                         "errors_by_level": {"1": errors - zero, "0": zero, "-1": 0}}}


def deck(len_m: float, errors: list[int], amp: float = 1.0, zero: int | None = None, margin_v: float = -0.1) -> dict:
    codes = {c: code(e, zero, height_mv=50.0 * (i + 1), norm=0.1 * (i + 1), margin_v=margin_v) for i, (c, e) in enumerate(zip(CODES, errors))}
    return {"group": "replay", "point": NOMINAL, "len_m": len_m, "amp": amp, "status": "pass (exit 0)", "measurements": {},
            "transient": {"latency_ns": 7.0 + 5.35 * len_m, "codes": codes,
                          "control": {"errors": 1018, "errors_by_phase": [1018] * 8, "code": "11"}, "window_ns": [0.0, 1.0]}}


def ac_point(boost10: float, boost11: float, boost11h: float) -> dict:
    return {"group": "ac", "point": NOMINAL, "status": "pass (exit 0)", "measurements": {},
            "ac": {"boost_db": {c: {"31m25mhz": b, "62m5mhz": b + 1} for c, b in (("01", 7.0), ("10", boost10), ("11", boost11))}} | {"boost11h": boost11h}}


def terminal(mode10: int, within: bool) -> dict:
    return {"group": "term", "point": NOMINAL, "mode10": mode10, "status": "pass (exit 0)", "measurements": {},
            "terminal": {"within_limits": within, "failures": [] if within else ["vbd_mep_min: -3.632 < -3.63"]}}


def launch(status: str, passed: int, errored: int, shards: list[dict]) -> str:
    return json.dumps({"status": status, "unit_count": 95, "passed": passed, "errored": errored, "timed_out": 0,
                       "environment": {"remote": {"shards": shards}}})


def test_an_earlier_launch_is_kept_under_one_attempt_number(campaign):
    for stem, ext in (("replay-report", ".json"), ("replay-stdout", ".json"), ("replay-transcript", ".log")):
        (campaign.BUILD / f"{stem}{ext}").write_text("first")
    assert campaign.rotate("replay") == 1
    for stem, ext in (("replay-report", ".json"), ("replay-stdout", ".json"), ("replay-transcript", ".log")):
        assert (campaign.BUILD / f"{stem}.attempt1{ext}").read_text() == "first" and not (campaign.BUILD / f"{stem}{ext}").exists()
        (campaign.BUILD / f"{stem}{ext}").write_text("second")
    assert campaign.rotate("replay") == 2
    assert (campaign.BUILD / "replay-report.attempt2.json").read_text() == "second"
    assert (campaign.BUILD / "replay-report.attempt1.json").read_text() == "first"
    assert campaign.earlier_launches("line") == []


REPORT = json.loads(launch("error", 2, 1, [{"job_id": "klt-sim-a", "state": "done"}]))


def job_report(units: list[dict]) -> dict:
    """:data:`REPORT` with the entries of ``units``, all run by its one job."""
    shard, = REPORT["environment"]["remote"]["shards"]
    return REPORT | {"units": units, "environment": {"remote": {"shards": [shard | {"unit_ids": [u["id"] for u in units]}]}}}


NO_CAPACITY = {"error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                         "message": "refused (capacity wait budget of 600s exhausted after 6 launch attempt(s))"}}
BAD_REQUEST = {"error": {"code": "invalid_request", "message": "bad"}}


def fleet_stub(campaign, monkeypatch, group: str, outcome, resume: bool) -> None:
    """``submit`` with ``klt sim`` replaced: ``outcome`` is the list of unit ids
    of the report it writes, or the error envelope it exits 1 with."""
    def run(cmd, **kwargs):
        if isinstance(outcome, list):
            units = [{"id": uid, "status": "pass", "exit_code": 0} for uid in outcome]
            Path(cmd[cmd.index("--report-out") + 1]).write_text(json.dumps(job_report(units)))
            return campaign.subprocess.CompletedProcess(cmd, 0, "{}")
        kwargs["stderr"].write("klt sim: waiting for capacity\n")
        return campaign.subprocess.CompletedProcess(cmd, 1, json.dumps(outcome))

    monkeypatch.setattr(campaign.subprocess, "run", run)
    campaign.submit(group, resume)


def write_request(campaign, group: str, netlist: str = "r1 a b 1") -> None:
    campaign.STAGE.mkdir(parents=True, exist_ok=True)
    (campaign.STAGE / "dut.spice").write_text(netlist)
    (campaign.STAGE / f"{group}0.spice").write_text(".include dut.spice\n")
    (campaign.BUILD / f"{group}.request.json").write_text(json.dumps({"models": MODELS, "decks": [{"id": f"{group}0", "deck": f"stage/{group}0.spice"}]}))


@pytest.mark.parametrize("launches, attempt, units", [
    ([(["line0"], False), (NO_CAPACITY, True)], 1, {"line0"}),
    ([(["line0"], False), (NO_CAPACITY, True), (["line0", "line100"], True), (NO_CAPACITY, True)], 3, {"line0", "line100"}),
    ([(NO_CAPACITY, False), (["line0"], True), (NO_CAPACITY, True), (NO_CAPACITY, True)], 2, {"line0"}),
])
def test_a_refused_resume_leaves_the_units_under_the_newest_report(campaign, monkeypatch, launches, attempt, units):
    write_request(campaign, "line")
    for outcome, resume in launches:
        fleet_stub(campaign, monkeypatch, "line", outcome, resume)
    _, by_id, graded = campaign.load_fleet("line")
    assert graded == attempt and set(by_id) == units
    since = campaign.later_refusals("line", graded)
    assert len(since) == len(launches) - attempt and {r["code"] for r in since} == {"batch_no_capacity"}
    assert len(campaign.earlier_launches("line", graded)) == attempt - 1


@pytest.mark.parametrize("outcome, resume, netlist", [
    (BAD_REQUEST, False, "r1 a b 1"),
    (NO_CAPACITY, False, "r1 a b 1"),
    (BAD_REQUEST, True, "r1 a b 1"),
    (NO_CAPACITY, True, "r1 a b 2"),
])
def test_only_a_capacity_refused_resume_of_the_same_request_inherits(campaign, monkeypatch, outcome, resume, netlist):
    write_request(campaign, "ac")
    fleet_stub(campaign, monkeypatch, "ac", ["ac0"], False)
    write_request(campaign, "ac", netlist)
    fleet_stub(campaign, monkeypatch, "ac", outcome, resume)
    assert campaign.load_fleet("ac") == ({}, {}, None)
    # A later capacity-refused resume cannot reach back past that launch either.
    fleet_stub(campaign, monkeypatch, "ac", NO_CAPACITY, True)
    assert campaign.load_fleet("ac") == ({}, {}, None)
    assert len(campaign.earlier_launches("ac")) == 2


@pytest.mark.parametrize("resume", (False, True))
def test_submit_passes_its_job_flags_replaces_the_transcript_and_prints_its_line(campaign, monkeypatch, capsys, resume):
    write_request(campaign, "ac")
    transcript = campaign.BUILD / "ac-transcript.log"
    transcript.write_text("stale\n")
    seen = []

    def run(cmd, **kwargs):
        seen.extend(cmd)
        kwargs["stderr"].write("refused\n")
        return campaign.batch.subprocess.CompletedProcess(cmd, 4, "")

    monkeypatch.setattr(campaign.batch.subprocess, "run", run)
    assert campaign.submit("ac", resume) == 4
    assert seen[3:7] == ["--backend", "batch", "--wait-for-capacity", "600"]
    assert seen[7:11] == ["--max-units-per-job", str(campaign.UNITS_PER_JOB.get("ac", 16)),
                          "--max-concurrent-jobs", str(campaign.MAX_CONCURRENT_JOBS.get("ac", 1))]
    assert ("--resume" in seen) is resume
    assert transcript.read_text() == "refused\n"
    assert capsys.readouterr().out == f"ac: klt sim exit 4; transcript {transcript}\n"


def test_staging_another_group_keeps_the_request_identity(campaign):
    write_request(campaign, "line")
    request = campaign.BUILD / "line.request.json"
    before = campaign.request_identity(request)
    (campaign.STAGE / "replay-only.spice").write_text("added later")
    assert campaign.request_identity(request) == before


def test_the_record_names_a_capacity_refused_shard_and_a_refused_launch(campaign):
    refused = {"job_id": "klt-sim-e", "state": "failed", "error": "launch failed: shared vCPU budget exceeded (image profile sim)"}
    (campaign.BUILD / "replay-report.attempt1.json").write_text(
        launch("error", 79, 16, [{"job_id": "klt-sim-a", "state": "collected"}, refused]))
    (campaign.BUILD / "replay-report.json").write_text(launch("pass", 95, 0, [{"job_id": "klt-sim-r", "state": "collected"}]))
    earlier, = campaign.earlier_launches("replay")
    line = campaign.fleet_line(earlier)
    assert line == ("error: 95 submitted / 79 passed / 16 errored / 0 timed out; 1 of 2 shard(s) reported an error, 1 of them a capacity refusal; "
                    "jobs klt-sim-a, klt-sim-e.")
    assert campaign.fleet_line(campaign.fleet_summary(json.loads((campaign.BUILD / "replay-report.json").read_text()))) == (
        "pass: 95 submitted / 95 passed / 0 errored / 0 timed out; 0 of 1 shard(s) reported an error, 0 of them a capacity refusal; jobs klt-sim-r.")
    assert campaign.fleet_line({"status": "refused", "code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                                "message": "x (capacity wait budget of 600s exhausted after 6 launch attempt(s))"}) == (
        "REFUSED -- `batch_no_capacity` (shared_vcpu_budget): every launch was refused (capacity wait budget of 600s exhausted after 6 launch attempt(s)); "
        "nothing ran on the fleet and the group's points are pending, not passed.")
    assert campaign.fleet_line(None) == "not submitted for this record."
    assert campaign.fleet_line({}) == "not submitted for this record."


def test_the_summary_and_the_fixed_setting_verdict_are_counted_from_the_units(campaign):
    results = {
        "ac_tt": ac_point(8.0, 10.0, 11.0), "ac_ss": ac_point(11.0, 12.0, 13.0),
        "r0m_a": deck(0, [0, 0, 40, 50]), "r0m_b": deck(0, [0, 60, 0, 70], zero=30),
        "r0m_lo": deck(0, [0, 70, 80, 90], amp=0.95), "r0m_hi": deck(0, [3, 70, 80, 90], amp=1.05),
        "r100m_a": deck(100, [300, 200, 250, 400], zero=150), "r100m_b": deck(100, [310, 210, 260, 410], zero=100, margin_v=0.01),
        "r50m": deck(50, [296, 302, 322, 460]),
        "term100": terminal(0, True), "term10_bad": terminal(1, False), "term10_ok": terminal(1, True),
    }
    summary = "\n".join(campaign.summary_section(results))
    assert "boost over the flat code at 31.25 MHz is 8 to 11 dB for code 10 and 10 to 12 dB for code 11" in summary
    assert "code 00 (flat) matches the launched sequence at 2 points, codes 01 / 10 / 11 at 1 / 1 / 0." in summary
    assert "code 00 makes 0 errors at 0.95 V and 3 at 1.05 V." in summary
    assert "codes 00 / 01 / 10 / 11 match the launched sequence at 0 / 0 / 0 / 0 points" in summary
    assert "the fewest errors are 200 of 2047 (code 01, deck r100m_a), and 43 % of the wrong UIs are zero-level UIs." in summary
    assert ("The largest eye between adjacent levels behind a boosted code is 200 mV (0.4 of the outer amplitude), "
            "while 4 of 8 code-points have a positive slicing margin at the +/- 450 mV thresholds (the tightest of those, 10 mV).") in summary
    assert "errors of codes 00 / 01 / 10 / 11 are 296 / 302 / 322 / 460." in summary
    assert "the bypassed equalizer (code 00) leaves 0.1 of the outer amplitude between adjacent levels against 0.2 and 0.3 for codes 01 and 10" in summary
    assert "7 of 7 decks with a transient have more errors from the swapped reference than from the same boost code with the right one." in summary
    assert "1.05 V peak MLT-3**: 1 of 1 points are inside the D10 limits." in summary
    assert "2.80 V peak Manchester**: 1 of 2 points are inside the D10 limits; the others fail on vbd_mep_min (see the table)." in summary
    assert campaign.summary_section({}) == ["## Summary", ""]
    verdict = "\n".join(campaign.one_fixed_setting(results))
    assert "**No.** At 0 m, the maximum is 2 of 2 zero-error points (`00`)." in verdict
    assert "but 43 % of the wrong UIs are zero-level UIs and 4 of 8 code-points keep every scored UI clear" in verdict
    assert "errors 00 | margin ns" not in verdict


def test_fixed_setting_report_names_different_winners_by_length(campaign):
    results = {
        "r0m": deck(0, [0, 10, 20, 30]),
        "r100m_a": deck(100, [300, 0, 250, 400]),
        "r100m_b": deck(100, [310, 210, 0, 410]),
    }
    verdict = "\n".join(campaign.one_fixed_setting(results))
    assert "**No.** At 0 m, the maximum is 1 of 1 zero-error points (`00`)." in verdict
    assert "At 100 m, the maximum is 1 of 2 zero-error points (`01`, `10`)." in verdict


def test_supply_counts_require_zero_errors_and_positive_margin_on_the_same_code(campaign):
    low = deck(100, [30, 0, 0, 40], margin_v=0.05) | {"point": NOMINAL | {"vdd": 2.97}}
    nominal = deck(100, [30, 0, 20, 40])
    nominal["transient"]["codes"]["10"]["eye"]["margin_v"] = 0.05
    results = {
        "low": low,
        "nominal": nominal,
        "high": deck(100, [30, 10, 20, 40], margin_v=0.05) | {"point": NOMINAL | {"vdd": 3.63}},
        "launch_endpoint": deck(100, [0, 0, 0, 0], amp=0.95, margin_v=0.05),
        "full": deck(100, [0, 0, 0, 0], margin_v=0.05) | {"group": "full", "full": True},
        "missing": {"group": "replay", "point": NOMINAL, "len_m": 100, "status": "missing"},
    }
    sequence = campaign.sequence_section(results)
    assert "| 2.97 V | 1 | 1 | 1 |" in sequence
    assert "| 3.30 V | 1 | 1 | 0 |" in sequence
    assert "| 3.63 V | 1 | 0 | 0 |" in sequence


def test_a_full_deck_stands_in_when_no_replay_deck_is_graded(campaign):
    full = deck(100, [310, 210, 260, 410]) | {"group": "line", "full": True}
    verdict = "\n".join(campaign.one_fixed_setting({"r0m": deck(0, [0, 40, 50, 60]), "full100m": full}))
    assert "| 00 | 1 of 1 | 0 of 1 | not run |" in verdict
    assert "At 100 m, the maximum is 0 of 1 zero-error points" in verdict
    assert "Not decidable from this record" in "\n".join(campaign.one_fixed_setting({}))


def test_an_error_count_says_where_the_wrong_uis_are(campaign):
    assert campaign.errors_cell(code(0)["sequence"]) == "0"
    assert campaign.errors_cell(code(312, zero=300)["sequence"]) == "312 (p 12, z 300, n 0)"
    assert campaign.fmt_ns(None) == "n/a" and campaign.fmt_ns(532.9999999) == "533"


def test_an_instance_cap_refusal_and_a_launcher_timeout_are_named_for_what_they_are(campaign):
    shard = {"job_id": "j1", "state": "failed", "error": "launch failed: 1 requested exceeds the cap (image profile sim: fleet instance cap reached)"}
    line = campaign.fleet_line({"status": "error", "submitted": 1, "passed": 0, "errored": 1, "timed_out": 0, "shards": [shard]})
    assert "1 of them a capacity refusal" in line
    line = campaign.fleet_line({"status": "refused", "code": None, "limit": None, "message": "launch timed out after 900.0s"})
    assert line.startswith("LAUNCH FAILED -- launch timed out after 900.0s") and "None" not in line and "pending, not passed" in line


def test_the_summary_names_the_tightest_positive_margin_and_the_closest_negative_one(campaign):
    decks = {"r100m_a": deck(100, [1, 1, 0, 1], margin_v=0.0908), "r100m_b": deck(100, [1, 1, 0, 1], margin_v=0.0508)}
    assert "(the tightest of those, 51 mV)" in "\n".join(campaign.summary_section(decks))
    decks = {"r100m_a": deck(100, [1, 1, 1, 1], margin_v=-0.2), "r100m_b": deck(100, [1, 1, 1, 1], margin_v=-0.03)}
    assert "(the closest, -30 mV)" in "\n".join(campaign.summary_section(decks))


def test_the_ac_table_states_both_pin_thresholds_in_millivolts(campaign):
    point = ac_point(8.0, 10.0, 11.0)
    codes = ("00", "01", "10", "11")
    point["ac"] |= {"gains_db": {c: {f: 1.0 for f in ("1mhz", "31m25mhz", "62m5mhz")} for c in codes},
                    "shortfall_db": {c: {f: 1.0 for f in ("31m25mhz", "62m5mhz")} for c in codes},
                    "thresholds": {"sp_in_v": 0.3083, "sn_in_v": -0.3083, "sp_eq_v": -0.4563, "sn_eq_v": 0.4563, "eq_out_cm_v": 1.94}}
    assert "| 308.3 / -308.3 | -456.3 / 456.3 |" in "\n".join(campaign.ac_section({"ac_tt": point}))
    summary = "\n".join(campaign.summary_section({"ac_tt": point}))
    assert "`sp` switches at -456.3 mV in v(eqp) - v(eqn) at DC" in summary
    assert "A positive margin smaller than the difference in magnitudes (6.3 mV)" in summary


def graded_tree(campaign, uid: str, group: str) -> Path | None:
    """The tree :func:`select_tree` picks for a unit no launch reports on."""
    return campaign.select_tree(uid, {"group": group, "outputs": []}, {}, {}, None)[0]


def stale_tree(campaign, uid: str, group: str) -> bool:
    """Whether selection met a tree that ran another staging of its deck."""
    return not all(campaign.select_tree(uid, {"group": group, "outputs": []}, {}, {}, None)[2]["candidates"].values())


def report_unit(uid: str, status: str = "pass") -> dict:
    return {"id": uid, "status": status, "exit_code": 0 if status == "pass" else 1}


@pytest.mark.parametrize("grid_is_current", [False, True])
def test_the_complete_candidate_is_graded_whatever_the_other_launch_says(campaign, grid_is_current, monkeypatch):
    """A stale tree the grid's report passed does not hide the nominal launch's
    current pass, nor does a current grid tree that failed."""
    staged(campaign, "u")
    home = tree(campaign, campaign.OUT / "nominal" / "u", "u", outputs={"eye.txt": b"nominal waveform"})
    tree(campaign, campaign.OUT / "replay" / "u", "u", netlist="r1 a b 1" if grid_is_current else "r1 a b 9")
    reports = {"replay": {"u": report_unit("u", "error" if grid_is_current else "pass")}, "nominal": {"u": report_unit("u")}}
    histories = {group: [campaign.Launch(job_report(list(by_id.values())), PIN)] for group, by_id in reports.items()}
    # The streams carry distinct measurements so the winning tree is observable.
    (home / "stdout.bin").write_bytes(b"m_m = 7\n")
    monkeypatch.setattr(campaign, "grade_transient", lambda meta, tree, waveform: waveform.decode())
    picked, run, grade = campaign.select_tree("u", {"group": "replay", "outputs": ["eye.txt"]}, reports, {}, None, histories=histories)
    assert (picked, run) == (home, reports["nominal"]["u"])
    assert grade.pop("receipt").sha256 == campaign.sha256_file(home / "unit.json")
    assert grade.pop("candidates") == {"replay": grid_is_current, "nominal": True}
    assert grade == {"measurements": {"m": 7}, "transient": "nominal waveform"}


def test_a_local_error_is_not_completed_by_a_stale_fleet_pass(campaign):
    staged(campaign, "u")
    tree(campaign, campaign.OUT / "ac" / "u", "u", netlist="r1 a b 9")
    home = tree(campaign, campaign.BUILD / "local-u" / "u", "u")
    (home.parent / "report.json").write_text(json.dumps({"units": [report_unit("u", "error")]}))
    picked, run, evidence = campaign.select_tree("u", {"group": "ac", "outputs": []}, {"ac": {"u": report_unit("u")}}, {}, None)
    assert (picked, run["status"]) == (home, "error") and "ungraded" in evidence


def test_another_unit_s_tree_is_not_graded(campaign):
    staged(campaign, "ac_tt")
    staged(campaign, "ac_ss")
    tree(campaign, campaign.OUT / "ac" / "ac_ss", "ac_tt")
    assert graded_tree(campaign, "ac_ss", "ac") is None


def test_a_source_changed_after_staging_ungrades_an_intact_build(campaign):
    """The record hashes the checked-out netlist, so a tree of the staged copy
    counts only while that copy is still what is checked out."""
    staged(campaign, "ac_tt")
    home = tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt")
    assert graded_tree(campaign, "ac_tt", "ac") == home
    (campaign.BUILD / "src" / "dut.spice").write_text("r1 a b 2")
    assert graded_tree(campaign, "ac_tt", "ac") is None and stale_tree(campaign, "ac_tt", "ac")


def line_pin(stop_ns: int, step_ns: int = 1, start_ns: int = 0) -> bytes:
    return "".join(f"{i}e-9 0.1\n" for i in range(start_ns, stop_ns + 1, step_ns)).encode()


@pytest.mark.parametrize("fault", ["failed", "short waveform"])
def test_a_line_waveform_is_lent_only_by_a_successful_run_as_recorded(campaign, fault):
    staged(campaign, "line0")
    home = tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": line_pin(32784)})
    assert len(campaign.line_waveform("line0").samples) == 32785
    if fault == "failed":
        record = json.loads((home / "unit.json").read_text())
        record["result"] |= {"status": "error", "exit_code": 1}
        (home / "unit.json").write_text(json.dumps(record))
    else:
        (home / "pin.txt").write_bytes(b"0e-09 0.0\n")
    assert campaign.line_waveform("line0") is None


def test_a_rerender_supersedes_without_touching_the_older_record(campaign, monkeypatch, tmp_path):
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    campaign.RECORDS.mkdir()
    dut = campaign.sha256_file(campaign.REPO / "design/netlist/eth_rx_fe.spice")[:16]
    old = {"git": {"commit": "a" * 40}, "note": "first.", "dut_sha256_16": dut, "fleets": {}, "units": {}}
    (campaign.RECORDS / "old.json").write_text(json.dumps(old))
    fleet = ("- **Fleet grid (line benches)**: pass.\n  - later launch, a resume: refused.\n"
             "  - latest launch, a resume: refused.\n  - earlier launch 1: refused.")
    (campaign.RECORDS / "old.md").write_text(fleet + "\n")
    assert campaign.rerender("old", "why.") == 0
    new, = (p for p in campaign.RECORDS.glob("*.md") if p.name != "old.md")
    text = new.read_text()
    assert fleet in text and "Supersedes old:" in text and "why. Its note: first." in text
    assert (campaign.RECORDS / "old.md").read_text() == fleet + "\n"
    (campaign.RECORDS / "old.json").write_text(json.dumps(old | {"dut_sha256_16": "0"}))
    with pytest.raises(SystemExit):
        campaign.rerender("old")


def staged(campaign, uid: str, netlist: str = "r1 a b 1") -> None:
    """A staged deck for ``uid`` that includes ``dut.spice``, copied from a
    source file of the same text, and requests that pin the PDK."""
    campaign.BUILD.mkdir(parents=True, exist_ok=True)
    for group in (*campaign.EXPERIMENTS, campaign.NOMINAL):
        request = campaign.BUILD / f"{group}.request.json"
        if not request.exists():
            request.write_text(json.dumps({"models": MODELS, "decks": []}))
    source = campaign.BUILD / "src" / "dut.spice"
    for path in (source, campaign.STAGE / "dut.spice"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(netlist)
    (campaign.STAGE / campaign.SOURCES).write_text(json.dumps({"dut.spice": campaign.repo_path(source)}))
    path = campaign.STAGE / campaign.INPUTS
    inputs = json.loads(path.read_text()) if path.exists() else {}
    inputs[uid] = {"measure": ["m"], "files": {}}
    path.write_text(json.dumps(inputs))
    analysis = f"  tran 1n {32784 if uid == 'line0' else 33319}n\n" if uid.startswith("line") else ""
    (campaign.STAGE / f"{uid}.spice").write_text(f".include dut.spice\n* {uid}\n{analysis}")


def launched(campaign, group: str) -> Path:
    """The identity of a group's launch, which pinned :data:`PIN`."""
    path = campaign.BUILD / f"{group}-launch.json"
    if not path.exists():
        path.write_text(json.dumps({"pdk_stamp": PIN}))
    return path


def tree(campaign, where: Path, uid: str, netlist: str = "r1 a b 1", record: bool = True,
         outputs: dict[str, bytes] | None = None) -> Path:
    """A unit tree with a stream and klt's ``unit.json`` of a successful run of
    exactly the staged deck of ``uid`` and ``dut.spice`` as ``netlist``. A tree
    of a fleet launch comes with that launch's identity, which pins the PDK."""
    if where.parent.parent == campaign.OUT:
        launched(campaign, where.parent.name)
    where.mkdir(parents=True)
    (where / "stdout.bin").write_bytes(b"m = 1\n")
    for name, data in (outputs or {}).items():
        (where / name).write_bytes(data)
    if record:
        key = {"deck": f"{uid}.spice", "deck_sha256": campaign.sha256_file(campaign.STAGE / f"{uid}.spice"),
               "inputs": {}, "includes": {"dut.spice": hashlib.sha256(netlist.encode()).hexdigest()}}
        (where / "unit.json").write_text(json.dumps({
            "record_version": 1, "key": key, "result": {"id": uid, "status": "pass", "exit_code": 0},
            "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": PIN},
            "output_sha256": {name: hashlib.sha256(data).hexdigest() for name, data in (outputs or {}).items()}}))
    return where


def test_a_tree_is_graded_only_when_it_ran_the_staged_deck(campaign):
    staged(campaign, "ac_tt")
    home = tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt")
    assert graded_tree(campaign, "ac_tt", "ac") == home and not stale_tree(campaign, "ac_tt", "ac")
    # Staging adds a deck beside it: the completed unit stays graded.
    staged(campaign, "ac_ss")
    assert graded_tree(campaign, "ac_tt", "ac") == home and graded_tree(campaign, "ac_ss", "ac") is None and not stale_tree(campaign, "ac_ss", "ac")
    # The netlist changes: the tree on disk ran other inputs.
    staged(campaign, "ac_ss", "r1 a b 2")
    assert graded_tree(campaign, "ac_tt", "ac") is None and stale_tree(campaign, "ac_tt", "ac")


def test_a_tree_without_klt_s_record_is_not_graded(campaign):
    staged(campaign, "ac_tt")
    tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt", record=False)
    assert graded_tree(campaign, "ac_tt", "ac") is None and stale_tree(campaign, "ac_tt", "ac")


def test_a_local_tree_is_graded_only_when_it_ran_the_staged_deck(campaign):
    staged(campaign, "ac_tt")
    home = tree(campaign, campaign.BUILD / "local-ac_tt" / "ac_tt", "ac_tt")
    assert graded_tree(campaign, "ac_tt", "ac") == home
    (campaign.STAGE / "ac_tt.spice").write_text(".include dut.spice\n* a changed bench\n")
    assert graded_tree(campaign, "ac_tt", "ac") is None and stale_tree(campaign, "ac_tt", "ac")


def test_collect_leaves_the_units_of_another_staging_missing(campaign, monkeypatch, tmp_path):
    """``collect`` on a host whose ``_build/`` ran another netlist writes the
    units as missing and says why, instead of grading them under the netlist
    now checked out."""
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    monkeypatch.setattr(campaign, "DUT", campaign.repo_path(campaign.BUILD / "src/dut.spice"))
    unit = {"group": "ac", "experiment": "rx-fe-ac-grid", "point": NOMINAL | {"corner_id": "tt_27c_3.30v"}, "params": {}, "outputs": []}
    (campaign.BUILD / "units.json").write_text(json.dumps({"ac_tt": unit}))
    write_request(campaign, "ac", "r1 a b 1")
    real_run = campaign.subprocess.run
    fleet_stub(campaign, monkeypatch, "ac", ["ac_tt"], False)
    monkeypatch.setattr(campaign.subprocess, "run", real_run)
    staged(campaign, "ac_tt")
    tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt")
    assert campaign.collect() == 0
    first = max(campaign.RECORDS.glob("*.md"), key=lambda p: p.name)
    assert json.loads(first.with_suffix(".json").read_text())["units"]["ac_tt"]["status"] == "pass (exit 0)"
    assert "- **Fleet grid (AC grid)**: error: 95 submitted / 2 passed / 1 errored / 0 timed out; 0 of 1 shard(s) reported an error, 0 of them a capacity refusal; jobs klt-sim-a." in first.read_text()
    # The netlist changes; the tree on disk ran the earlier one.
    staged(campaign, "ac_tt", "r1 a b 2")
    assert campaign.collect() == 0
    newest = max(campaign.RECORDS.glob("*.md"), key=lambda p: p.name)
    text = newest.read_text()
    assert "**Units graded**: 0 of 1" in text
    assert ("- **Fleet grid (AC grid)**: NOT GRADED -- the unit trees on disk ran another staging of the decks (the netlist or a bench changed since they ran), "
            "so nothing of this launch is graded and the group's points are pending, not passed. The launch itself: error: 95 submitted / 2 passed / 1 errored / 0 timed out;") in text
    assert "- Not graded from the trees on disk (ac: 1): those trees ran another staging of the decks" in text
    assert "- Not run (" not in text
    assert json.loads(newest.with_suffix(".json").read_text())["units"]["ac_tt"]["status"] == "missing"


def test_a_launch_that_ended_without_a_verdict_is_not_read_as_never_submitted(campaign):
    (campaign.BUILD / "term-transcript.log").write_text("klt sim: waiting for capacity: job j: launch refused [batch_no_capacity]\n")
    refused = campaign.launch_refusal("term")
    assert refused["status"] == "refused" and refused["code"] is None and refused["launch_attempts"] == 1
    line = campaign.fleet_line(refused)
    assert line.startswith("LAUNCH FAILED -- the launch ended without a verdict while waiting for capacity: no report came back") and "pending, not passed" in line
    assert campaign.capacity_refused_resume("term", "x") is False
    (campaign.BUILD / "term-transcript.log").write_text("klt sim: notice: something else\n")
    assert campaign.launch_refusal("term") is None and campaign.fleet_line(campaign.launch_refusal("term")) == "not submitted for this record."


def test_a_resume_stopped_while_waiting_for_capacity_keeps_the_earlier_report(campaign, monkeypatch):
    """Stopped before the fleet gave it a verdict: nothing of it is graded, and
    the units stay under the report of the launch it meant to complete."""
    write_request(campaign, "line")
    fleet_stub(campaign, monkeypatch, "line", ["line0"], False)
    fleet_stub(campaign, monkeypatch, "line", None, True)
    _, by_id, graded = campaign.load_fleet("line")
    assert graded == 1 and set(by_id) == {"line0"}
    since, = campaign.later_refusals("line", graded)
    assert since["code"] is None and since["message"] == campaign.NO_VERDICT


def graded_deck(len_m: float, full: bool = False) -> dict:
    """A graded deck with every quantity the replay check compares: eye height
    and width, slicing margin, sequence errors and timing margin per code."""
    codes = {c: {"eye": {"height_mv": 100.0 * (i + 1) + len_m, "eye_width_ns": 3.5 - 0.5 * i, "margin_v": -0.4 + 0.1 * i},
                 "sequence": {"errors": i, "timing_margin_ns": 4.0 - i, "errors_by_level": {"1": 0, "0": i, "-1": 0}}}
             for i, c in enumerate(CODES)}
    return {"group": "full" if full else "replay", "point": NOMINAL, "len_m": len_m, "amp": 1.0, "full": full, "status": "pass (exit 0)",
            "measurements": {"vpin_p_min": 2.78, "vpin_p_max": 3.82},
            "transient": {"latency_ns": 6.0 + 5.35 * len_m, "codes": codes, "control": {"errors": 1018, "errors_by_phase": [1018] * 8, "code": "11"}}}


def test_the_replay_check_compares_every_quantity_of_the_full_deck(campaign):
    table = "\n".join(campaign.replay_section({"full0m_tt": graded_deck(0, full=True), "r0m_tt": graded_deck(0), "full100m_tt": graded_deck(100, full=True)}))
    assert "| code 00: eye mV / width ns / slicing mV / errors / timing ns |" in table
    full0 = "| 0 m | full (pass (exit 0)) | 6 | 2.78 / 3.82 | 100 / 3.5 / -400 / 0 / 4 | 200 / 3 / -300 / 1 / 3 | 300 / 2.5 / -200 / 2 / 2 | 400 / 2 / -100 / 3 / 1 | 1018 |"
    assert full0 in table
    assert full0.replace("| full (", "| replay (") in table
    assert "| 100 m | full (pass (exit 0)) | 541 | 2.78 / 3.82 | 200 / 3.5 / -400 / 0 / 4 | 300 / 3 / -300 / 1 / 3 | 400 / 2.5 / -200 / 2 / 2 | 500 / 2 / -100 / 3 / 1 | 1018 |" in table
    assert "| 100 m | replay (pass (exit 0))" not in table


def checkout(campaign, monkeypatch, root: Path) -> None:
    """Point the campaign at a checkout of its own, ``_build/`` inside it."""
    monkeypatch.setattr(campaign, "REPO", root)
    for attr, tail in (("BUILD", "_build"), ("STAGE", "_build/stage"), ("OUT", "_build/fleet")):
        monkeypatch.setattr(campaign, attr, root / tail)


def test_a_copied_build_is_checked_against_the_checkout_that_collects_it(campaign, monkeypatch, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    checkout(campaign, monkeypatch, first)
    staged(campaign, "ac_tt")
    tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt")
    shutil.copytree(first, second)
    (second / "_build" / "src" / "dut.spice").write_text("r1 a b 2")
    checkout(campaign, monkeypatch, second)
    assert graded_tree(campaign, "ac_tt", "ac") is None and stale_tree(campaign, "ac_tt", "ac")
    (second / "_build" / "src" / "dut.spice").write_text("r1 a b 1")
    assert graded_tree(campaign, "ac_tt", "ac") is not None


def set_inputs(campaign, uid: str, **entry) -> None:
    path = campaign.STAGE / campaign.INPUTS
    inputs = json.loads(path.read_text())
    inputs[uid] |= entry
    path.write_text(json.dumps(inputs))


def test_a_changed_manifest_ungrades_the_tree(campaign):
    staged(campaign, "ac_tt")
    manifest = campaign.BUILD / "src" / "tb.json"
    manifest.write_text("one")
    set_inputs(campaign, "ac_tt", files={campaign.repo_path(manifest): campaign.sha256_file(manifest)})
    tree(campaign, campaign.OUT / "ac" / "ac_tt", "ac_tt")
    assert graded_tree(campaign, "ac_tt", "ac") is not None
    manifest.write_text("two")
    assert graded_tree(campaign, "ac_tt", "ac") is None


def test_a_replay_does_not_outlive_its_line_stimulus(campaign):
    pin = line_pin(32784)
    staged(campaign, "line0")
    tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": pin})
    staged(campaign, "r0m")
    set_inputs(campaign, "r0m", line={"unit": "line0", "pin_sha256": hashlib.sha256(pin).hexdigest()})
    tree(campaign, campaign.OUT / "replay" / "r0m", "r0m")
    assert graded_tree(campaign, "r0m", "replay") is not None
    (campaign.STAGE / "line0.spice").write_text(".include dut.spice\n* a heavier pin load\n")
    assert graded_tree(campaign, "r0m", "replay") is None


@pytest.mark.parametrize("fleet_stream", [b"", b"m_m = 1\n", b"m_m = 1\nm_n = "])
def test_a_candidate_that_cannot_be_graded_yields_to_the_next(campaign, fleet_stream):
    staged(campaign, "u")
    set_inputs(campaign, "u", measure=["m", "n"])
    fleet = tree(campaign, campaign.OUT / "ac" / "u", "u")
    (fleet / "stdout.bin").write_bytes(fleet_stream)
    local = tree(campaign, campaign.BUILD / "local-u" / "u", "u")
    (local / "stdout.bin").write_bytes(b"m_m = 1\nm_n = 2\n")
    (local.parent / "report.json").write_text(json.dumps({"units": [report_unit("u")]}))
    meta = {"group": "ac", "outputs": []}
    reports = {"ac": {"u": report_unit("u")}}
    assert campaign.select_tree("u", meta, reports, {}, None)[0] == local
    # With nothing gradable the unit is reported, not fatal.
    (local / "stdout.bin").write_bytes(fleet_stream)
    picked, _, evidence = campaign.select_tree("u", meta, reports, {}, None)
    assert picked == fleet and "ungraded" in evidence


def test_restaging_retires_requests_and_a_stale_request_is_not_submitted(campaign):
    write_request(campaign, "line")
    (campaign.BUILD / "line-report.json").write_text("kept")
    (campaign.STAGE / "line0.spice").unlink()
    with pytest.raises(SystemExit, match="not staged"):
        campaign.submit("line", True)
    assert (campaign.BUILD / "line-report.json").read_text() == "kept"


@pytest.fixture
def ac_collection(campaign, monkeypatch, tmp_path):
    """A checkout with one gradable AC result and a local copy of its DUT."""
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    monkeypatch.setattr(campaign, "DUT", "build/src/dut.spice")
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    uid = "ac_tt_27c_3.30v"
    staged(campaign, uid)
    measures = campaign.tb_mod.load(SIM_DIR / "rx-fe-ac-grid/testbench").measure
    set_inputs(campaign, uid, measure=list(measures))
    meta = campaign.units()[uid]
    (campaign.BUILD / "units.json").write_text(json.dumps({uid: meta}))
    home = tree(campaign, campaign.BUILD / f"local-{uid}" / uid, uid)
    (home / "stdout.bin").write_text("".join(f"m_{m} = 1\n" for m in measures))
    (home.parent / "report.json").write_text(json.dumps({"units": [report_unit(uid)]}))
    return uid, home


def test_collect_pins_the_dut_through_publication(campaign, ac_collection, monkeypatch):
    uid, _ = ac_collection
    write = campaign.write_record

    def change_before_write(fleets, results, *args, **kwargs):
        assert "ac" in results[uid]
        (campaign.REPO / campaign.DUT).write_text("changed after grading")
        return write(fleets, results, *args, **kwargs)

    monkeypatch.setattr(campaign, "write_record", change_before_write)
    with pytest.raises(SystemExit, match="DUT changed"):
        campaign.collect()
    assert not list(campaign.RECORDS.glob("*"))


def test_receipt_dut_must_match_the_digest_pinned_before_grading(campaign, ac_collection, monkeypatch):
    uid, _ = ac_collection
    # The working DUT matches the receipt only while candidates are being graded.
    dut = campaign.REPO / campaign.DUT
    ran = dut.read_bytes()
    dut.write_bytes(b"the pinned DUT")
    select, write = campaign.select_tree, campaign.write_record

    def change_before_grading(*args, **kwargs):
        dut.write_bytes(ran)
        return select(*args, **kwargs)

    def restore_before_publication(*args, **kwargs):
        dut.write_bytes(b"the pinned DUT")
        return write(*args, **kwargs)

    monkeypatch.setattr(campaign, "select_tree", change_before_grading)
    monkeypatch.setattr(campaign, "write_record", restore_before_publication)
    assert campaign.collect() == 0
    record = json.loads(next(campaign.RECORDS.glob("*.json")).read_text())
    assert record["dut_sha256_16"] == campaign.sha256_file(dut)[:16]
    assert record["units"][uid]["tree"] == "another staging"
    assert "ac" not in record["units"][uid]


@pytest.mark.parametrize("flag", ["stdout_partial", "stderr_partial"])
@pytest.mark.parametrize("source", ["receipt", "report"])
def test_collect_skips_partial_streams_and_uses_a_complete_candidate(campaign, ac_collection, source, flag):
    uid, local = ac_collection
    fleet = campaign.OUT / "ac" / uid
    shutil.copytree(local, fleet)
    unit = report_unit(uid)
    if source == "receipt":
        receipt = json.loads((fleet / "unit.json").read_text())
        receipt["result"][flag] = True
        (fleet / "unit.json").write_text(json.dumps(receipt))
    else:
        unit[flag] = True
    (campaign.BUILD / "ac-report.json").write_text(json.dumps(job_report([unit])))
    assert campaign.collect() == 0
    row = json.loads(next(campaign.RECORDS.glob("*.json")).read_text())["units"][uid]
    assert row["where"] == campaign.repo_path(local) and "ac" in row

    # The same complete-looking stream alone cannot earn a grade.
    (local / "stdout.bin").unlink()
    assert campaign.collect() == 0
    row = json.loads(max(campaign.RECORDS.glob("*.json")).read_text())["units"][uid]
    assert flag in row["ungraded"] and "ac" not in row


def test_ungradable_lines_leave_empty_cells_and_other_units_graded(campaign, ac_collection):
    uid, _ = ac_collection
    units = campaign.units()
    line_ids = ["line0", "line50", "line100"]
    for line in line_ids:
        staged(campaign, line)
        measures = campaign.tb_mod.load(SIM_DIR / units[line]["experiment"] / "testbench").measure
        set_inputs(campaign, line, measure=list(measures))
        # A legitimate digest and every scalar with a truncated trace at 0 m.
        # The longer lines have complete traces and only the first MDI scalar.
        pin = line_pin(2 if line == "line0" else 33319)
        home = tree(campaign, campaign.OUT / "line" / line, line, outputs={"pin.txt": pin})
        stream = "".join(f"m_{m} = 1\n" for m in measures) if line == "line0" else "m_mdi_max = 1\n"
        (home / "stdout.bin").write_text(stream)
    (campaign.BUILD / "line-report.json").write_text(json.dumps(job_report([report_unit(i) for i in line_ids])))
    (campaign.BUILD / "units.json").write_text(json.dumps({i: units[i] for i in [uid, *line_ids]}))
    assert campaign.collect() == 0
    md = next(campaign.RECORDS.glob("*.md"))
    rows = json.loads(md.with_suffix(".json").read_text())["units"]
    assert "ac" in rows[uid] and "**Units graded**: 1 of 4" in md.read_text()
    for line in line_ids:
        reason = rows[line]["ungraded"]
        assert ("expected one pin sample per ns" if line == "line0" else "mdi_min") in reason
        if line != "line0":
            assert rows[line]["measurements"] == {"mdi_max": 1}
        assert f"| {units[line]['len_m']} m | {reason} | -- | -- | -- |" in md.read_text()
    assert campaign.line_waveform("line0") is None


@pytest.mark.parametrize("pin", [line_pin(32784, step_ns=2), line_pin(32785, start_ns=1)])
def test_wrong_pin_grid_yields_to_a_valid_local_trace(campaign, pin):
    uid = "line0"
    staged(campaign, uid)
    tree(campaign, campaign.OUT / "line" / uid, uid, outputs={"pin.txt": pin})
    assert campaign.line_waveform(uid) is None
    good = line_pin(32784)
    tree(campaign, campaign.BUILD / "local-line0" / uid, uid, outputs={"pin.txt": good})
    assert campaign.line_waveform(uid).sha256 == hashlib.sha256(good).hexdigest()


@pytest.mark.parametrize("log, message", [
    ("waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch\n", "NO_VERDICT"),
    ("waiting for capacity: 2 of 2 shards pending, 1 waiting on a launch\n", "UNCONFIRMED"),
    ("waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch\n"
     "klt sim: shards 2/2 launched, 0 launching, 0 pending, 0 collected\n", "UNKNOWN_OUTCOME"),
    ("waiting for capacity: job j: refused\nklt: batch job j state=running elapsed=64s\n", "UNKNOWN_OUTCOME"),
    ("shards 0/2 launched, 1 launching, 1 pending, 0 collected; launch rate unknown, ETA unknown\n"
     "klt sim: waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch (last refusal: batch_no_capacity)\n", "NO_VERDICT"),
    ("waiting for capacity: job j: refused\nklt sim: batch job j state=running elapsed=15s\n", "UNKNOWN_OUTCOME"),
    ("waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch\n"
     "klt sim: shards 0/2 launched, 1 launching, 1 pending, 0 collected\n", "UNCONFIRMED"),
    ("waiting for capacity: job j: refused\nklt sim: batch job j launched; re-attach with klt sim\n", "UNKNOWN_OUTCOME"),
])
def test_interrupted_resume_inherits_only_while_waiting(campaign, log, message):
    (campaign.BUILD / "replay-report.attempt1.json").write_text(json.dumps({"units": [report_unit("u")]}))
    (campaign.BUILD / "replay-launch.attempt1.json").write_text(json.dumps({"request_sha256": "x"}))
    (campaign.BUILD / "replay-transcript.log").write_text("klt sim: " + log)
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps({"resume": True, "request_sha256": "x"}))
    assert campaign.launch_refusal("replay")["message"] == getattr(campaign, message)
    _, units, attempt = campaign.load_fleet("replay")
    assert (set(units), attempt) == (({"u"}, 1) if message == "NO_VERDICT" else (set(), None))


@pytest.mark.parametrize("step_ns, start_ns, stop_ns", [(8, 16368, 32784), (1, 16370, 32784), (1, 16369, 32783)])
def test_an_eye_trace_off_the_requested_grid_is_not_graded(campaign, step_ns, start_ns, stop_ns):
    staged(campaign, "u")
    (campaign.STAGE / "u.spice").write_text("  tran 1n 32784n 16368n\n")
    rows = "".join(" ".join(f"{t}e-9 0" for _ in range(9)) + "\n" for t in range(start_ns, stop_ns + 1, step_ns))
    with pytest.raises(campaign.eye.WaveformError, match="one eye sample per ns"):
        campaign.grade_transient({"point": NOMINAL, "len_m": 0}, campaign.OUT / "replay" / "u", rows.encode())


def test_a_damaged_report_is_named_and_credits_nothing(campaign):
    staged(campaign, "line0")
    tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": line_pin(32784)})
    assert campaign.line_waveform("line0") is not None
    for name in ("line-report.json", "line-report.attempt1.json"):
        (campaign.BUILD / name).write_text('{"units": [')
    assert campaign.load_fleet("line") == (campaign.UNREADABLE, {}, None)
    assert campaign.line_waveform("line0") is None
    assert campaign.earlier_launches("line") == [campaign.UNREADABLE]
    assert campaign.fleet_line(campaign.UNREADABLE).startswith("UNREADABLE REPORT")
    good = line_pin(32784)
    tree(campaign, campaign.BUILD / "local-line0" / "line0", "line0", outputs={"pin.txt": good})
    assert campaign.line_waveform("line0") is not None


def test_a_collection_survives_damaged_reports(campaign, ac_collection):
    for name in ("line-report.json", "line-report.attempt1.json"):
        (campaign.BUILD / name).write_text('{"units": [')
    assert campaign.collect() == 0
    record = next(campaign.RECORDS.glob("*.md")).read_text()
    assert record.count("UNREADABLE REPORT") == 2


@pytest.mark.parametrize("code", ["batch_no_capacity", "batch_concurrency_cap"])
def test_either_capacity_refusal_keeps_the_earlier_report(campaign, code):
    (campaign.BUILD / "replay-report.attempt1.json").write_text(json.dumps({"units": [report_unit("u")]}))
    (campaign.BUILD / "replay-launch.attempt1.json").write_text(json.dumps({"request_sha256": "x"}))
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps({"resume": True, "request_sha256": "x"}))
    (campaign.BUILD / "replay-stdout.json").write_text(json.dumps({"error": {"code": code}}))
    _, units, attempt = campaign.load_fleet("replay")
    assert (set(units), attempt) == ({"u"}, 1)


def test_a_launch_with_an_empty_transcript_is_not_read_as_never_submitted(campaign):
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps({"resume": False, "request_sha256": "x"}))
    (campaign.BUILD / "replay-transcript.log").write_text("")
    assert campaign.launch_refusal("replay")["message"] == campaign.UNRECORDED
    assert campaign.launch_refusal("line") is None


@pytest.mark.parametrize("start_ns", [16368, 16369])
def test_the_grid_ngspice_writes_from_tstart_is_accepted(campaign, start_ns):
    staged(campaign, "u")
    (campaign.STAGE / "u.spice").write_text("  tran 1n 32784n 16368n\n")
    campaign.check_grid("u", "eye", [t * 1e-9 for t in range(start_ns, 32785)])


@pytest.mark.parametrize("t_end, reason", [(16608e-9, None), (5.05e-9, "stopped at 5.05 ns"), (None, "no evidence")])
def test_a_terminal_run_is_graded_only_over_the_whole_transient(campaign, t_end, reason):
    """An interrupted ngspice analysis exits zero and prints every scalar."""
    staged(campaign, "u")
    (campaign.STAGE / "u.spice").write_text("  tran 0.5n 16608n\n")
    histories = {name: 9.0 for name in (campaign.gen.TIME_POINTS, *campaign.gen.CURRENT_HISTORIES)}
    measurements = {"m": 1.0} | histories | ({} if t_end is None else {campaign.END_TIME: t_end})
    args = ("u", {"group": "term"}, campaign.OUT / "term" / "u", measurements, {}, {})
    if reason is None:
        assert campaign.grade_tree(*args)["terminal"]["within_limits"]
    else:
        with pytest.raises(campaign.Ungradable, match=reason):
            campaign.grade_tree(*args)


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
@pytest.mark.parametrize("source", ["receipt", "report"])
def test_a_stream_that_contradicts_its_recorded_digest_is_not_graded(campaign, ac_collection, stream, source):
    uid, local = ac_collection
    fleet = campaign.OUT / "ac" / uid
    (local / "stderr.bin").write_bytes(b"")
    shutil.copytree(local, fleet)
    launched(campaign, "ac")
    unit = report_unit(uid)
    digest = {f"{stream}_sha256": campaign.sha256_file(fleet / f"{stream}.bin")}
    if source == "receipt":
        receipt = json.loads((fleet / "unit.json").read_text())
        receipt["result"] |= digest
        (fleet / "unit.json").write_text(json.dumps(receipt))
    else:
        unit |= digest
    (campaign.BUILD / "ac-report.json").write_text(json.dumps(job_report([unit])))

    def graded_row() -> dict:
        shutil.rmtree(campaign.RECORDS, ignore_errors=True)
        assert campaign.collect() == 0
        return json.loads(next(campaign.RECORDS.glob("*.json")).read_text())["units"][uid]

    assert graded_row()["where"] == campaign.repo_path(fleet)
    (fleet / f"{stream}.bin").write_bytes((fleet / f"{stream}.bin").read_bytes() + b"\n")
    assert graded_row()["where"] == campaign.repo_path(local)
    (local / "stdout.bin").unlink()
    row = graded_row()
    assert f"{stream}.bin does not match" in row["ungraded"] and "ac" not in row


@pytest.mark.parametrize("identity", [True, False])
def test_a_refused_resume_does_not_clear_a_damaged_line_report(campaign, identity):
    staged(campaign, "line0")
    tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": line_pin(32784)})
    (campaign.BUILD / "line-report.attempt1.json").write_text('{"units": [')
    if identity:
        (campaign.BUILD / "line-launch.attempt1.json").write_text(json.dumps({"request_sha256": "x"}))
    (campaign.BUILD / "line-launch.json").write_text(json.dumps({"resume": True, "request_sha256": "x"}))
    (campaign.BUILD / "line-stdout.json").write_text(json.dumps(NO_CAPACITY))
    assert campaign.load_fleet("line") == (campaign.UNREADABLE, {}, 1)
    assert campaign.line_waveform("line0") is None
    good = line_pin(32784)
    tree(campaign, campaign.BUILD / "local-line0" / "line0", "line0", outputs={"pin.txt": good})
    assert campaign.line_waveform("line0") is not None


def attach_stub(campaign, monkeypatch, states: dict[str, str], ran: dict[str, list[str]] | None = None,
                errors: dict[str, dict] | None = None):
    """``klt`` for ``attach``: ``states`` maps a job id to its fleet state, and
    a ``done`` job was submitted with ``ran[job]``, by default every deck of
    the request it is probed with. A job whose decks differ refuses the whole
    request on stderr, as klt does, and passes the one naming its decks; a job
    in ``errors`` is refused by klt with that error envelope."""
    def run(cmd, **kwargs):
        if "--job-status" in cmd:
            job = cmd[cmd.index("--job-status") + 1]
            return campaign.subprocess.CompletedProcess(cmd, 0, json.dumps({"job_id": job, "state": states[job], "terminal": states[job] == "done"}))
        job = cmd[cmd.index("--attach") + 1]
        declared = [d["id"] for d in json.loads(Path(cmd[2]).read_text())["decks"]]
        if (errors or {}).get(job):
            return campaign.subprocess.CompletedProcess(cmd, 1, "", json.dumps({"schema_version": 1, "error": errors[job]}))
        if declared != (ran or {}).get(job, declared):
            message = (f"batch job {job!r} ran decks {(ran or {})[job]} but this request declares {declared}: --attach needs the request "
                       "the job was submitted from (refused before the output directory was modified)")
            return campaign.subprocess.CompletedProcess(cmd, 1, "", json.dumps({"schema_version": 1, "error": {"code": "attach_request_mismatch", "message": message}}))
        units = [report_unit(uid) for uid in declared]
        report = {"status": "pass", "unit_count": len(units), "passed": len(units), "errored": 0, "timed_out": 0, "mode": "decks",
                  "units": units, "environment": {"remote": {"job_id": job, "state": "done", "instance_type": "m6i.4xlarge"}}}
        Path(cmd[cmd.index("--report-out") + 1]).write_text(json.dumps(report))
        return campaign.subprocess.CompletedProcess(cmd, 0, json.dumps(report), "")

    monkeypatch.setattr(campaign.subprocess, "run", run)


def attached_request(campaign, uids: tuple[str, ...]) -> None:
    """A staged request of three AC decks."""
    campaign.STAGE.mkdir(parents=True, exist_ok=True)
    for uid in uids:
        (campaign.STAGE / f"{uid}.spice").write_text(f"* {uid}\n")
    (campaign.BUILD / "ac.request.json").write_text(json.dumps({"models": MODELS, "decks": [{"id": uid, "deck": f"stage/{uid}.spice"} for uid in uids]}))


TWO_JOBS = ("klt-sim-a", "klt-sim-b")
TWO_SLICES = {"klt-sim-a": ["ac_a", "ac_b"], "klt-sim-b": ["ac_c"]}


def test_the_decks_a_job_ran_are_read_from_klt_s_own_refusal(campaign):
    assert campaign.ran_decks("batch job 'klt-sim-a' ran decks ['line50'] but this request declares ['line0']: --attach") == ["line50"]
    assert campaign.ran_decks("ran decks ['a', 'b'] but this request declares []") == ["a", "b"]
    assert campaign.ran_decks("ran decks [not a list] but this request declares []") is None
    assert campaign.ran_decks("no decks named") is None


def test_attach_collects_each_job_with_the_decks_it_ran_and_merges_the_jobs(campaign, monkeypatch):
    attached_request(campaign, ("ac_a", "ac_b", "ac_c"))
    attach_stub(campaign, monkeypatch, {"klt-sim-a": "done", "klt-sim-b": "done", "klt-sim-c": "pending"}, TWO_SLICES)
    assert campaign.attach("ac", [*TWO_JOBS, "klt-sim-c"]) == 1
    fleet, by_id, attempt = campaign.load_fleet("ac")
    assert attempt is None and list(by_id) == ["ac_a", "ac_b", "ac_c"]
    summary = campaign.fleet_summary(fleet)
    assert (summary["status"], summary["submitted"], summary["passed"], summary["errored"]) == ("pass", 3, 3, 0)
    assert [s["job_id"] for s in summary["shards"]] == list(TWO_JOBS) and all(s["state"] == "done" for s in summary["shards"])
    assert [(s["job_id"], s["unit_ids"]) for s in fleet["environment"]["remote"]["shards"]] == [("klt-sim-a", ["ac_a", "ac_b"]), ("klt-sim-b", ["ac_c"])]
    assert fleet["environment"]["remote"]["attached"] == list(TWO_JOBS)
    assert campaign.attached_jobs("ac") == list(TWO_JOBS)
    assert campaign.launch_identity("ac")["request_sha256"] == campaign.request_identity(campaign.BUILD / "ac.request.json")
    # Each shard was attached with a request naming exactly the decks klt said it ran.
    for job, uids in TWO_SLICES.items():
        assert [d["id"] for d in json.loads((campaign.BUILD / f"ac.{job}.request.json").read_text())["decks"]] == uids
    assert "attach klt-sim-c: skipped, pending" in (campaign.BUILD / "ac-transcript.log").read_text()
    assert campaign.attach("ac", ["klt-sim-c"]) == 1 and campaign.attached_jobs("ac") == list(TWO_JOBS)


@pytest.mark.parametrize("states, errors", [({"klt-sim-a": "pending", "klt-sim-b": "running"}, None),
                                            ({"klt-sim-a": "done"}, {"klt-sim-a": {"code": "batch_unknown_job", "message": "no job.json"}})])
def test_nothing_is_written_as_a_launch_unless_a_job_came_back(campaign, monkeypatch, states, errors):
    write_request(campaign, "ac")
    attach_stub(campaign, monkeypatch, states, errors=errors)
    assert campaign.attach("ac", list(states)) == 1
    assert campaign.load_fleet("ac") == ({}, {}, None) and campaign.launch_identity("ac") == {}
    assert campaign.fleet_line(campaign.launch_refusal("ac")) == "not submitted for this record."
    assert not any((campaign.BUILD / name).exists() for name in ("ac-transcript.log", "ac-report.json"))


def test_a_later_attach_adds_its_jobs_to_the_earlier_one(campaign, monkeypatch):
    attached_request(campaign, ("ac_a", "ac_b", "ac_c"))
    attach_stub(campaign, monkeypatch, {"klt-sim-a": "done", "klt-sim-b": "done"}, TWO_SLICES)
    assert campaign.attach("ac", ["klt-sim-a"]) == 0 and campaign.attach("ac", ["klt-sim-b"]) == 0
    _, by_id, attempt = campaign.load_fleet("ac")
    assert attempt is None and set(by_id) == {"ac_a", "ac_b", "ac_c"} and campaign.attached_jobs("ac") == list(TWO_JOBS)
    earlier, = campaign.earlier_launches("ac")
    assert [s["job_id"] for s in earlier["shards"]] == ["klt-sim-a"] and earlier["passed"] == 2


def attached_collection(campaign, monkeypatch, tmp_path) -> str:
    """A checkout whose three AC units were attached from two fleet jobs."""
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    monkeypatch.setattr(campaign, "DUT", "build/src/dut.spice")
    real_run = campaign.subprocess.run
    measures = list(campaign.tb_mod.load(SIM_DIR / "rx-fe-ac-grid/testbench").measure)
    attached_request(campaign, ("ac_a", "ac_b", "ac_c"))
    units = {}
    for uid in ("ac_a", "ac_b", "ac_c"):
        staged(campaign, uid)
        set_inputs(campaign, uid, measure=measures)
        home = tree(campaign, campaign.OUT / "ac" / uid, uid)
        (home / "stdout.bin").write_text("".join(f"m_{m} = 1\n" for m in measures))
        units[uid] = {"group": "ac", "experiment": "rx-fe-ac-grid", "point": NOMINAL | {"corner_id": uid}, "params": {}, "outputs": []}
    (campaign.BUILD / "units.json").write_text(json.dumps(units))
    launched(campaign, "ac").unlink()  # the attach below is the first launch
    attach_stub(campaign, monkeypatch, {"klt-sim-a": "done", "klt-sim-b": "done"}, TWO_SLICES)
    assert campaign.attach("ac", list(TWO_JOBS)) == 0
    monkeypatch.setattr(campaign.subprocess, "run", real_run)


def newest(campaign) -> Path:
    return max(campaign.RECORDS.glob("*.md"), key=lambda p: p.name)


def test_the_record_grades_attached_trees_on_their_receipts_and_says_nothing_was_launched(campaign, monkeypatch, tmp_path):
    attached_collection(campaign, monkeypatch, tmp_path)
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    assert "**Units graded**: 3 of 3" in text
    assert ("- **Fleet grid (AC grid)**: pass: 3 submitted / 3 passed / 0 errored / 0 timed out; 0 of 2 shard(s) reported an error, 0 of them a capacity refusal; jobs klt-sim-a, klt-sim-b.\n"
            "  - no launch: the trees are those of the fleet's finished jobs klt-sim-a, klt-sim-b, collected with `klt sim --attach`; "
            "each is graded on its own receipt, outputs and its job's report.") in text
    assert json.loads(newest(campaign).with_suffix(".json").read_text())["units"]["ac_b"]["where"] == "build/fleet/ac/ac_b"
    # Re-rendered, the line is carried as the older record states it.
    campaign.rerender(newest(campaign).stem)
    assert text.split("- **Units graded**")[0].count("no launch:") == 1 and "no launch: the trees are those" in newest(campaign).read_text()


def test_a_refusal_written_as_the_report_is_still_a_refusal(campaign):
    """klt writes its error envelope to the report path as well: the launch is
    named as refused, and a resume so refused keeps the earlier report."""
    envelope = json.dumps({"schema_version": 1, "error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                                                          "message": "no room (capacity wait budget of 600s exhausted after 2 launch attempt(s))"}})
    write_request(campaign, "replay")
    identity = {"resume": False, "request_sha256": campaign.request_identity(campaign.BUILD / "replay.request.json")}
    (campaign.BUILD / "replay-report.attempt1.json").write_text(launch("error", 47, 48, []))
    (campaign.BUILD / "replay-launch.attempt1.json").write_text(json.dumps(identity))
    (campaign.BUILD / "replay-report.json").write_text(envelope)
    (campaign.BUILD / "replay-transcript.log").write_text("klt sim: waiting for capacity\n" + envelope)
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps(identity | {"resume": True}))
    assert campaign.launch_refusal("replay")["code"] == "batch_no_capacity"
    fleet, _, attempt = campaign.load_fleet("replay")
    assert (fleet["passed"], attempt) == (47, 1)
    campaign.rotate("replay")
    _, refused = campaign.earlier_launches("replay")
    assert campaign.fleet_line(refused).startswith("REFUSED -- `batch_no_capacity` (shared_vcpu_budget)")
    # A launch klt gave up confirming may have run: the record must not say it did not.
    unknown = campaign.fleet_line({"status": "refused", "code": "batch_launch_unknown", "message": "timed out. Job klt-sim-8a084ab3f2d3 may still start."})
    assert unknown.startswith("OUTCOME UNKNOWN") and "klt-sim-8a084ab3f2d3" in unknown and "nothing ran" not in unknown


def set_worker(receipt: Path, stamp: str | None, variant: str = "gf180mcuD") -> None:
    receipt.write_text(json.dumps(json.loads(receipt.read_text()) | {"worker_pdk": stamp and {"variant": variant, "stamp_sha256": stamp}}))


def test_the_record_ties_every_unit_to_its_job_receipt_and_worker(campaign, monkeypatch, tmp_path):
    """Issue #224: each expected unit's completion, and for one that ran the
    job, the deck, the receipt and the worker's PDK stamp against the pin. A
    worker on another PDK is named and its unit is not graded."""
    attached_collection(campaign, monkeypatch, tmp_path)
    set_worker(campaign.OUT / "ac" / "ac_b" / "unit.json", "0bad")
    shutil.rmtree(campaign.OUT / "ac" / "ac_c")
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    units = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]
    shards = campaign.read_report(campaign.BUILD / "ac-report.json")["environment"]["remote"]["shards"]
    why = f"worker PDK stamp 0bad is not the one the launch pinned ({PIN})"
    for uid, completion in (("ac_a", "graded"), ("ac_b", f"not graded: {why}")):
        kept = units[uid]["provenance"]
        (job,) = [sh["job_id"] for sh in shards if uid in sh["unit_ids"]]
        assert kept["job_id"] == job
        assert kept["deck_sha256"] == campaign.sha256_file(campaign.STAGE / f"{uid}.spice")
        assert kept["receipt_sha256"] == campaign.sha256_file(campaign.OUT / "ac" / uid / "unit.json")
        assert f"| {uid} | ac | pass (exit 0); {completion} | {job} | {kept['deck_sha256'][:16]} | {kept['receipt_sha256'][:16]} |" in text
    assert "**Units graded**: 1 of 3" in text and f"- ac_b: {why}" in text
    assert "ac" not in units["ac_b"] and units["ac_b"]["measurements"], "kept as a diagnostic only"
    assert "| ac_c | ac | missing; not run | -- | -- | -- |" in text
    assert f"(1 units): gf180mcuD, SOURCES stamp sha256 {PIN}; the stamp the request pinned." in text
    assert f"(1 units): gf180mcuD, SOURCES stamp sha256 0bad; the request pinned {PIN}, so none of them is graded." in text


def test_a_worker_on_another_pdk_variant_is_not_graded(campaign, monkeypatch, tmp_path):
    """The installed variants share one SOURCES stamp, so it cannot tell them apart."""
    attached_collection(campaign, monkeypatch, tmp_path)
    set_worker(campaign.OUT / "ac" / "ac_b" / "unit.json", PIN, "gf180mcuC")
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    row = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]["ac_b"]
    assert "ac" not in row and row["ungraded"] == "worker PDK variant gf180mcuC is not gf180mcuD"
    assert "**Units graded**: 2 of 3" in text
    assert f"(1 units): gf180mcuC, SOURCES stamp sha256 {PIN}; the request pinned gf180mcuD, so none of them is graded." in text


def test_a_request_for_another_variant_pins_nothing(campaign):
    write_request(campaign, "ac")
    path = campaign.BUILD / "ac.request.json"
    assert campaign.pinned_pdk("ac") == PIN
    path.write_text(path.read_text().replace("gf180mcuD", "gf180mcuC"))
    assert campaign.pinned_pdk("ac") is None


def test_a_damaged_launch_file_does_not_take_the_pin_of_today_s_request(campaign, monkeypatch, tmp_path):
    attached_collection(campaign, monkeypatch, tmp_path)
    for uid in ("ac_a", "ac_b", "ac_c"):
        set_worker(campaign.OUT / "ac" / uid / "unit.json", "0bad")
    request = campaign.BUILD / "ac.request.json"
    request.write_text(request.read_text().replace(PIN, "0bad"))
    (campaign.BUILD / "ac-launch.json").write_text('{"resume": fal')
    assert (campaign.pinned_pdk("ac"), campaign.launch_pin("ac")) == ("0bad", None)
    assert campaign.collect() == 0
    assert "**Units graded**: 0 of 3" in newest(campaign).read_text()
    # A launch that recorded this very request, before pins were recorded, has its pin.
    (campaign.BUILD / "ac-launch.json").write_text(json.dumps({"request_sha256": campaign.request_identity(request)}))
    assert campaign.launch_pin("ac") == "0bad"


def resumed_report(job: str, ran: list[str], kept: list[str]) -> dict:
    """A ``--resume`` report as klt's ``_apply_resume`` folds it: the kept
    units stand beside those ``job`` ran, and only the resume block and their
    flag say so. The one job is not split, so it lists no units of its own."""
    units = [report_unit(uid) | {"resumed": uid in kept} for uid in sorted(ran + kept)]
    return {"status": "pass", "unit_count": len(units), "passed": len(units), "errored": 0, "timed_out": 0, "mode": "decks", "units": units,
            "environment": {"remote": {"job_id": job, "state": "done"}, "resume": {"resumed_units": len(kept), "resumed_ids": kept}}}


@pytest.mark.parametrize("fault", [None, "no earlier report", "damaged earlier report", "another run"])
def test_a_resumed_unit_is_credited_to_the_job_that_ran_it(campaign, monkeypatch, tmp_path, fault):
    attached_collection(campaign, monkeypatch, tmp_path)
    campaign.rotate("ac")
    launched(campaign, "ac")
    earlier = campaign.BUILD / "ac-report.attempt1.json"
    if fault == "no earlier report":
        earlier.unlink()
    elif fault == "damaged earlier report":
        earlier.write_text('{"units": [')
    elif fault == "another run":
        report = json.loads(earlier.read_text())
        for unit in report["units"]:
            unit["exit_code"] = 3
        earlier.write_text(json.dumps(report))
    (campaign.BUILD / "ac-report.json").write_text(json.dumps(resumed_report("klt-sim-c", ["ac_a", "ac_c"], ["ac_b"])))
    assert campaign.collect() == 0
    units = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]
    assert [units[uid]["provenance"]["job_id"] for uid in ("ac_a", "ac_c")] == ["klt-sim-c"] * 2
    assert units["ac_b"]["provenance"]["job_id"] == (None if fault else "klt-sim-a")
    assert ("ac" in units["ac_b"]) == (fault is None)
    if fault:
        assert "fleet job that ran it cannot be established" in units["ac_b"]["ungraded"]


def edit_json(path: Path, change) -> None:
    content = json.loads(path.read_text())
    change(content)
    path.write_text(json.dumps(content))


#: What the launch that ran a unit may have recorded against it, and why a
#: resume that kept the unit's tree cannot clear it.
ORIGINAL_FAULTS = {
    "partial": "stdout_partial: completion not verified, as reported by the launch that ran it",
    "digest": "stdout.bin does not match its recorded digest",
    "no pin": "is not the one the launch pinned (none)",
    "another pin": "is not the one the launch pinned (0bad)",
}


def spoil_original(campaign, group: str, uid: str, fault: str) -> None:
    """Record ``fault`` against ``uid`` in the group's first launch alone."""
    def row(content):
        unit, = (u for u in content["units"] if u["id"] == uid)
        unit.update({"stdout_partial": True} if fault == "partial" else {"stdout_sha256": "f" * 64})

    if "pin" in fault:
        (campaign.BUILD / f"{group}-launch.attempt1.json").write_text(json.dumps({} if fault == "no pin" else {"pdk_stamp": "0bad"}))
    else:
        edit_json(campaign.BUILD / f"{group}-report.attempt1.json", row)


@pytest.mark.parametrize("resumes", [1, 2])
@pytest.mark.parametrize("fault", ORIGINAL_FAULTS)
def test_a_resume_does_not_clear_what_the_launch_that_ran_the_unit_said(campaign, monkeypatch, tmp_path, fault, resumes):
    attached_collection(campaign, monkeypatch, tmp_path)
    for k in range(resumes):
        campaign.rotate("ac")
        launched(campaign, "ac")
        (campaign.BUILD / "ac-report.json").write_text(json.dumps(resumed_report(f"klt-sim-c{k}", ["ac_a", "ac_c"], ["ac_b"])))
    spoil_original(campaign, "ac", "ac_b", fault)
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    row = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]["ac_b"]
    assert "**Units graded**: 2 of 3" in text and "ac" not in row and ORIGINAL_FAULTS[fault] in row["ungraded"]
    assert row["provenance"]["job_id"] == "klt-sim-a"
    assert row["provenance"]["pinned_pdk_stamp"] == {"no pin": None, "another pin": "0bad"}.get(fault, PIN)


@pytest.mark.parametrize("fault", [None, *ORIGINAL_FAULTS, "no earlier report"])
@pytest.mark.parametrize("latest", ["resume", "refused"])
def test_a_line_stimulus_is_held_to_the_launch_that_ran_it(campaign, latest, fault):
    """Neither a resume that kept the tree nor a refused launch after it makes
    a rejected line waveform usable for the replay."""
    staged(campaign, "line0")
    tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": line_pin(32784)})
    (campaign.BUILD / "line-report.json").write_text(json.dumps(job_report([report_unit("line0")])))
    campaign.rotate("line")
    launched(campaign, "line")
    if latest == "resume":
        (campaign.BUILD / "line-report.json").write_text(json.dumps(resumed_report("klt-sim-c", ["line50"], ["line0"])))
    else:
        (campaign.BUILD / "line-stdout.json").write_text(json.dumps(NO_CAPACITY))
    if fault == "no earlier report":
        (campaign.BUILD / "line-report.attempt1.json").unlink()
    elif fault:
        spoil_original(campaign, "line", "line0", fault)
    # With no report that lists it at all, the receipt alone lends the waveform.
    usable = fault is None or (fault, latest) == ("no earlier report", "refused")
    assert (campaign.line_waveform("line0") is not None) == usable


@pytest.mark.parametrize("job", [None, "", " ", "klt-sim-z", "klt-sim-b"])
def test_a_unit_s_job_must_be_one_whose_shard_lists_it(campaign, monkeypatch, tmp_path, job):
    attached_collection(campaign, monkeypatch, tmp_path)

    def credit(content):
        content["units"][0]["job_id"] = job

    edit_json(campaign.BUILD / "ac-report.json", credit)
    assert campaign.collect() == 0
    units = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]
    assert "ac" not in units["ac_a"] and "cannot be established" in units["ac_a"]["ungraded"] and units["ac_a"]["provenance"]["job_id"] is None
    assert "ac" in units["ac_b"] and "ac" in units["ac_c"]


MISSING_OUTPUTS = {"error": {"code": "batch_outputs_missing", "message": "job klt-sim-b finished but its outputs could not be read"}}


@pytest.mark.parametrize("order", [TWO_JOBS, TWO_JOBS[::-1]])
def test_an_attach_keeps_the_other_jobs_when_one_left_only_an_error_report(campaign, monkeypatch, order):
    """klt writes its error envelope to ``--report-out`` when a finished job's
    outputs are missing. It is not a deck report."""
    attached_request(campaign, ("ac_a", "ac_b", "ac_c"))
    attach_stub(campaign, monkeypatch, dict.fromkeys(TWO_JOBS, "done"), TWO_SLICES)
    run = campaign.subprocess.run

    def outputs_missing(cmd, **kwargs):
        if "--attach" in cmd and cmd[cmd.index("--attach") + 1] == "klt-sim-b":
            Path(cmd[cmd.index("--report-out") + 1]).write_text(json.dumps(MISSING_OUTPUTS))
            return campaign.subprocess.CompletedProcess(cmd, 1, "", "")
        return run(cmd, **kwargs)

    monkeypatch.setattr(campaign.subprocess, "run", outputs_missing)
    assert campaign.attach("ac", list(order)) == 1
    _, by_id, _ = campaign.load_fleet("ac")
    assert set(by_id) == {"ac_a", "ac_b"} and campaign.attached_jobs("ac") == ["klt-sim-a"]
    assert "attach klt-sim-b: klt sim exit 1, no report (batch_outputs_missing)" in (campaign.BUILD / "ac-transcript.log").read_text()


@pytest.mark.parametrize("error, log, nothing_ran", [
    (NO_CAPACITY, "klt sim: waiting for capacity\n", True),
    (NO_CAPACITY, "klt sim: shards 1/2 launched, 0 launching, 1 pending, 0 collected\n", False),
    (MISSING_OUTPUTS, "klt sim: batch job klt-sim-b: done\n", False),
    (MISSING_OUTPUTS, "", False),
    (BAD_REQUEST, "", False),
])
def test_only_a_confirmed_capacity_refusal_says_that_nothing_ran(campaign, error, log, nothing_ran):
    write_request(campaign, "ac")
    (campaign.BUILD / "ac-launch.json").write_text(json.dumps({"resume": False, "request_sha256": "x"}))
    (campaign.BUILD / "ac-report.json").write_text(json.dumps(error))
    (campaign.BUILD / "ac-transcript.log").write_text(log)
    assert campaign.load_fleet("ac") == ({}, {}, None)
    line = campaign.fleet_line(campaign.launch_refusal("ac"))
    assert error["error"]["code"] in line and "pending, not passed" in line
    assert ("nothing ran on the fleet" in line, "every launch was refused" in line) == (nothing_ran, nothing_ran)
    if not nothing_ran:
        assert line.startswith("LAUNCH FAILED") and error["error"]["message"] in line


def test_a_unit_two_attached_jobs_ran_is_the_later_job_s(campaign, monkeypatch, tmp_path):
    attached_collection(campaign, monkeypatch, tmp_path)
    real_run = campaign.subprocess.run
    slices = TWO_SLICES | {"klt-sim-c": ["ac_b", "ac_c"]}

    def jobs() -> list[str]:
        assert campaign.collect() == 0
        units = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]
        assert all("ac" in unit for unit in units.values())
        return [units[uid]["provenance"]["job_id"] for uid in ("ac_a", "ac_b", "ac_c")]

    for attached, expected in (("klt-sim-c", ["klt-sim-a", "klt-sim-c", "klt-sim-c"]),
                               ("klt-sim-a", ["klt-sim-a", "klt-sim-a", "klt-sim-c"]),
                               ("klt-sim-b", ["klt-sim-a", "klt-sim-a", "klt-sim-b"])):
        attach_stub(campaign, monkeypatch, dict.fromkeys(slices, "done"), slices)
        assert campaign.attach("ac", [attached]) == 0
        monkeypatch.setattr(campaign.subprocess, "run", real_run)
        shutil.rmtree(campaign.RECORDS, ignore_errors=True)
        assert jobs() == expected


@pytest.mark.parametrize("stamp, variant", [("0bad", "gf180mcuD"), (None, "gf180mcuD"), (PIN, "gf180mcuC")])
def test_a_line_stimulus_comes_only_from_the_pinned_pdk(campaign, stamp, variant):
    staged(campaign, "line0")
    home = tree(campaign, campaign.OUT / "line" / "line0", "line0", outputs={"pin.txt": line_pin(32784)})
    assert campaign.line_waveform("line0") is not None
    set_worker(home / "unit.json", stamp, variant)
    assert campaign.line_waveform("line0") is None


def test_a_unit_is_held_to_the_pin_of_its_own_launch(campaign, monkeypatch):
    """The launch records its pin; the request staged later does not replace it,
    and a launch of another request without a recorded pin has none."""
    write_request(campaign, "ac")
    fleet_stub(campaign, monkeypatch, "ac", ["ac0"], False)
    request = campaign.BUILD / "ac.request.json"
    request.write_text(request.read_text().replace(PIN, "0new"))
    assert (campaign.pinned_pdk("ac"), campaign.launch_pin("ac")) == ("0new", PIN)
    identity = campaign.launch_identity("ac")
    del identity["pdk_stamp"]
    (campaign.BUILD / "ac-launch.json").write_text(json.dumps(identity))
    assert campaign.launch_pin("ac") is None
    with pytest.raises(campaign.Ungradable, match="launch pinned"):
        campaign.check_worker_pdk({"worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": PIN}}, None)


def test_the_record_names_the_receipt_the_unit_was_graded_on(campaign, monkeypatch, tmp_path):
    """A receipt replaced after selection cannot lend the grade its identity."""
    attached_collection(campaign, monkeypatch, tmp_path)
    path = campaign.OUT / "ac" / "ac_a" / "unit.json"
    graded, deck_digest = campaign.sha256_file(path), json.loads(path.read_text())["key"]["deck_sha256"]
    select = campaign.select_tree

    def replace_after_selection(uid, *args, **kwargs):
        picked = select(uid, *args, **kwargs)
        if uid == "ac_a":
            other = json.loads(path.read_text())
            other["key"]["deck_sha256"] = "f" * 64
            other["result"] |= {"status": "error", "exit_code": 1}
            path.write_text(json.dumps(other))
        return picked

    monkeypatch.setattr(campaign, "select_tree", replace_after_selection)
    assert campaign.collect() == 0
    unit = json.loads(newest(campaign).with_suffix(".json").read_text())["units"]["ac_a"]
    assert "ac" in unit and (unit["provenance"]["receipt_sha256"], unit["provenance"]["deck_sha256"]) == (graded, deck_digest)


def test_the_fleet_summary_describes_the_receipts_that_were_graded(campaign, monkeypatch, tmp_path):
    """Receipts replaced after selection cannot turn a graded launch into one
    of another staging."""
    attached_collection(campaign, monkeypatch, tmp_path)
    select = campaign.select_tree

    def replace_after_selection(uid, *args, **kwargs):
        picked = select(uid, *args, **kwargs)
        path = campaign.OUT / "ac" / uid / "unit.json"
        other = json.loads(path.read_text())
        other["key"]["deck_sha256"] = "f" * 64
        path.write_text(json.dumps(other))
        return picked

    monkeypatch.setattr(campaign, "select_tree", replace_after_selection)
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    assert "**Units graded**: 3 of 3" in text and "NOT GRADED" not in text


@pytest.mark.parametrize("tail", ["", "klt sim: notice: one more line\n"])
def test_an_unknown_launch_after_other_json_in_the_transcript_is_read(campaign, tail):
    """Progress objects before the envelope do not hide it, nor does a line after it."""
    (campaign.BUILD / "replay-report.attempt1.json").write_text(json.dumps({"units": [report_unit("u")]}))
    (campaign.BUILD / "replay-launch.attempt1.json").write_text(json.dumps({"request_sha256": "x"}))
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps({"resume": True, "request_sha256": "x"}))
    envelope = json.dumps({"error": {"code": "batch_launch_unknown", "message": "Job klt-sim-8a08 may still start."}}, indent=1)
    (campaign.BUILD / "replay-transcript.log").write_text(
        "progress {}\nklt sim: waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch\n" + envelope + "\n" + tail)
    assert campaign.launch_refusal("replay")["code"] == (None if tail else "batch_launch_unknown")
    assert campaign.load_fleet("replay") == ({}, {}, None)


@pytest.mark.parametrize("where", ["report", "stdout", "transcript"])
def test_an_unknown_launch_never_authorizes_reuse(campaign, where):
    """klt may leave its error in the report file alone. It is read before an
    interrupted wait is inferred, and outranks a refusal beside it."""
    (campaign.BUILD / "replay-report.attempt1.json").write_text(json.dumps({"units": [report_unit("u")]}))
    (campaign.BUILD / "replay-launch.attempt1.json").write_text(json.dumps({"request_sha256": "x"}))
    (campaign.BUILD / "replay-launch.json").write_text(json.dumps({"resume": True, "request_sha256": "x"}))
    log = "klt sim: waiting for capacity: 2 of 2 shards pending, 2 waiting on a launch\n"
    unknown = json.dumps({"error": {"code": "batch_launch_unknown", "message": "Job klt-sim-8a08 may still start."}})
    files = {"report": "replay-report.json", "stdout": "replay-stdout.json"}
    (campaign.BUILD / "replay-transcript.log").write_text(log + (unknown if where == "transcript" else ""))
    if where in files:
        (campaign.BUILD / files[where]).write_text(unknown)
    for other in {"report", "stdout"} - {where}:
        assert campaign.launch_refusal("replay")["code"] == "batch_launch_unknown"
        assert campaign.load_fleet("replay") == ({}, {}, None)
        (campaign.BUILD / files[other]).write_text(json.dumps(NO_CAPACITY))
    assert campaign.launch_refusal("replay")["code"] == "batch_launch_unknown"
    assert campaign.load_fleet("replay") == ({}, {}, None)


def test_a_device_current_without_its_history_is_not_graded(campaign):
    """ngspice keeps the last point alone of a device current it was not told
    to save: the extrema it prints are then that one point."""
    names = list(campaign.gen.CURRENT_HISTORIES)
    whole = {campaign.gen.TIME_POINTS: 45421.0, **{name: 45421.0 for name in names}}
    campaign.check_histories(whole)
    for broken in ({names[-1]: 1.0}, {names[0]: None}):
        with pytest.raises(campaign.Ungradable, match="do not cover the 45421 time points"):
            campaign.check_histories(whole | broken)
    with pytest.raises(campaign.Ungradable):
        campaign.check_histories({})


def test_the_control_is_compared_with_the_code_its_deck_gives_it(campaign):
    """The 0 m full deck runs its control at 00, the others at 11."""
    for uid, bits in (("full0m_tt", "00"), ("r0m_tt", "11"), ("x", "10")):
        campaign.STAGE.mkdir(parents=True, exist_ok=True)
        (campaign.STAGE / f"{uid}.spice").write_text(f".param sab_b1={bits[0]}\n.param sab_b0={bits[1]}\n")
        assert campaign.staged_control_code(uid) == bits
    full, replay = deck(0, [0, 168, 399, 402]) | {"group": "full", "full": True}, deck(0, [0, 168, 399, 402])
    full["transient"]["control"] |= {"errors": 300, "code": "00"}
    replay["transient"]["control"]["errors"] = 300
    results = {"full0m_tt": full, "r0m_tt": replay}
    table = campaign.control_section(results)
    assert any("(full deck) | 00 | 300 | 0 |" in row and row.endswith("| fails as required |") for row in table)
    assert any("| 3.3 V | 11 | 300 | 402 |" in row and "uninformative" in row for row in table)
    assert "1 of 2 decks with a transient have more errors" in "\n".join(campaign.summary_section(results))


def test_every_table_row_has_the_cells_its_header_names(campaign):
    devices = {tag: {term: [-1.0, 0.1] for term in ("vgs", "vgd", "vgb", "vds", "vbs", "vbd")} for tag in ("mfp", "mfn", "mep", "men")}
    excursion = {tag: {"over_v": -0.05, "over_ns": 0.0, "stress_ns": 0.0, "ijbd_a": [-6e-12, -4e-12], "ijbs_a": [-4e-12, -3e-12]} for tag in ("mep", "men")}
    results = {"r0m": deck(0, [0, 1, 2, 3]), "full0m_tt": deck(0, [0, 1, 2, 3]) | {"group": "full", "full": True}}
    for mode in (0, 1):
        results[f"term{mode}"] = terminal(mode, True)
        results[f"term{mode}"]["terminal"] |= {"devices": devices, "pin_p_v": [1.0, 2.0], "pin_n_v": [1.0, 2.0], "excursion": excursion}
    lines = campaign.terminal_section(results) + campaign.control_section(results)
    tables = [line for line in lines if line.startswith("|")]
    assert sum("| within limits |" in line for line in tables) == 2
    width = None
    for before, line in zip(["", *lines], lines):
        if line.startswith("|"):
            width = width if before.startswith("|") else line.count("|")
            assert line.count("|") == width, line


def test_the_margin_table_names_a_code_only_with_zero_errors_and_a_positive_margin(campaign):
    good, no_margin = deck(100, [3, 0, 0, 5]), deck(100, [0, 1, 1, 1], margin_v=-0.02)
    good["transient"]["codes"]["00"]["eye"]["margin_v"] = 0.05  # margin without a clean sequence
    good["transient"]["codes"]["10"]["eye"]["margin_v"] = 0.05
    good["transient"]["codes"]["10"]["sequence"] |= {"uis": 2047, "phase_ns": 3.0}
    good["transient"]["codes"]["01"]["sequence"] |= {"uis": 2047, "phase_ns": 7.9999999999}
    lines = campaign.margin_section({"good": good, "no_margin": no_margin, "missing": {"group": "replay", "status": "missing"}})
    rows = {line.split(" | ")[0][2:]: line for line in lines if line.startswith(("| good", "| no_margin", "| missing"))}
    assert set(rows) == {"good", "no_margin"}
    assert "0 / 2047 @ 0; -100.0 @" in rows["good"], "a phase a rounding error below the UI is phase 0"
    assert "0 / 2047 @ 3; 50.0 @" in rows["good"] and rows["good"].endswith("| 10 |") and rows["no_margin"].endswith("| none |")


def test_a_refused_resume_after_an_attach_keeps_its_units_under_it(campaign, monkeypatch, tmp_path):
    attached_collection(campaign, monkeypatch, tmp_path)
    real_run = campaign.subprocess.run
    fleet_stub(campaign, monkeypatch, "ac", NO_CAPACITY, True)
    _, by_id, attempt = campaign.load_fleet("ac")
    assert attempt == 1 and set(by_id) == {"ac_a", "ac_b", "ac_c"}
    since, = campaign.later_refusals("ac", attempt)
    assert since["code"] == "batch_no_capacity"
    monkeypatch.setattr(campaign.subprocess, "run", real_run)
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    assert "**Units graded**: 3 of 3" in text
    assert ("  - no launch: the trees are those of the fleet's finished jobs klt-sim-a, klt-sim-b, collected with `klt sim --attach`; "
            "each is graded on its own receipt, outputs and its job's report.\n"
            "  - latest launch, a resume: REFUSED -- `batch_no_capacity` (shared_vcpu_budget): every launch was refused "
            "(capacity wait budget of 600s exhausted after 6 launch attempt(s)); nothing ran on the fleet and the group's points are pending, not passed. "
            "Its units are graded under the launch above, the one it meant to complete.") in text


def test_an_attach_that_a_resume_completed_is_an_earlier_attach(campaign, monkeypatch, tmp_path):
    attached_collection(campaign, monkeypatch, tmp_path)
    real_run = campaign.subprocess.run
    fleet_stub(campaign, monkeypatch, "ac", ["ac_a", "ac_b", "ac_c"], True)
    monkeypatch.setattr(campaign.subprocess, "run", real_run)
    assert campaign.collect() == 0
    text = newest(campaign).read_text()
    assert ("- **Fleet grid (AC grid)**: error: 95 submitted / 2 passed / 1 errored / 0 timed out; 0 of 1 shard(s) reported an error, 0 of them a capacity refusal; jobs klt-sim-a.\n"
            "  - earlier attach 1: pass: 3 submitted / 3 passed / 0 errored / 0 timed out; 0 of 2 shard(s) reported an error, 0 of them a capacity refusal; "
            "jobs klt-sim-a, klt-sim-b. The launch above kept its finished units and re-ran what it lost.") in text
    assert "no launch:" not in text and "**Units graded**: 3 of 3" in text
