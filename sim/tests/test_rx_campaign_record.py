"""The issue #55 campaign's record layer (``sim/rx-front-end/campaign.py``):
what the record says about a fleet launch, about an earlier launch kept
beside it, and the summary it counts from graded units. No fleet, no ngspice:
the unit trees are synthetic and shaped as ``collect`` writes them."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
CODES = ("00", "01", "10", "11")
NOMINAL = {"corner": "tt", "temp_c": 27.0, "vdd": 3.3}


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
    return {"eye": {"height_mv": height_mv, "height_norm": norm, "margin_v": margin_v},
            "sequence": {"errors": errors, "timing_margin_ns": 0.0,
                         "errors_by_level": {"1": errors - zero, "0": zero, "-1": 0}}}


def deck(len_m: float, errors: list[int], amp: float = 1.0, zero: int | None = None, margin_v: float = -0.1) -> dict:
    codes = {c: code(e, zero, height_mv=50.0 * (i + 1), norm=0.1 * (i + 1), margin_v=margin_v) for i, (c, e) in enumerate(zip(CODES, errors))}
    return {"group": "replay", "point": NOMINAL, "len_m": len_m, "amp": amp, "status": "pass (exit 0)", "measurements": {},
            "transient": {"latency_ns": 7.0 + 5.35 * len_m, "codes": codes,
                          "control": {"errors": 1018, "errors_by_phase": [1018] * 8}, "window_ns": [0.0, 1.0]}}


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
NO_CAPACITY = {"error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                         "message": "refused (capacity wait budget of 600s exhausted after 6 launch attempt(s))"}}
BAD_REQUEST = {"error": {"code": "invalid_request", "message": "bad"}}


def fleet_stub(campaign, monkeypatch, group: str, outcome, resume: bool) -> None:
    """``submit`` with ``klt sim`` replaced: ``outcome`` is the list of unit ids
    of the report it writes, or the error envelope it exits 1 with."""
    def run(cmd, **kwargs):
        if isinstance(outcome, list):
            units = [{"id": uid, "status": "pass", "exit_code": 0} for uid in outcome]
            Path(cmd[cmd.index("--report-out") + 1]).write_text(json.dumps(REPORT | {"units": units}))
            return campaign.subprocess.CompletedProcess(cmd, 0, "{}")
        kwargs["stderr"].write("klt sim: waiting for capacity\n")
        return campaign.subprocess.CompletedProcess(cmd, 1, json.dumps(outcome))

    monkeypatch.setattr(campaign.subprocess, "run", run)
    campaign.submit(group, resume)


def write_request(campaign, group: str, netlist: str = "r1 a b 1") -> None:
    campaign.STAGE.mkdir(parents=True, exist_ok=True)
    (campaign.STAGE / "dut.spice").write_text(netlist)
    (campaign.STAGE / f"{group}0.spice").write_text(".include dut.spice\n")
    (campaign.BUILD / f"{group}.request.json").write_text(json.dumps({"decks": [{"id": f"{group}0", "deck": f"stage/{group}0.spice"}]}))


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
    assert "7 of 7 decks with a transient have more errors from the swapped reference than from code 11 with the right one." in summary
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


def test_a_unit_is_graded_only_from_the_launch_whose_status_it_carries(campaign):
    for launch_name in ("replay", "nominal"):
        (campaign.OUT / launch_name / "u").mkdir(parents=True)
        (campaign.OUT / launch_name / "u" / "stdout.bin").write_bytes(b"")
    assert campaign.unit_dir("u", "replay", "nominal") == campaign.OUT / "nominal" / "u"
    assert campaign.unit_dir("u", "replay", "replay") == campaign.OUT / "replay" / "u"
    (campaign.OUT / "nominal" / "u" / "stdout.bin").unlink()
    assert campaign.unit_dir("u", "replay", "nominal") is None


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
