"""Hermetic checks of the 10BASE-T squelch bench (issue #66): the committed
benches are what the generator writes, and the stimuli are the cases the
issue asks for, the grader's data check is the look-up it sweeps, and a refused
fleet launch is named in the record. No PDK, no simulator."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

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


def fleet() -> dict:
    return {"status": "pass", "unit_count": 126, "passed": 126, "errored": 0, "timed_out": 0,
            "environment": {"remote": {"job_id": "klt-sim-0000000000cc"}}}


def test_a_launch_the_fleet_refused_is_named_after_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    assert "Earlier launches" not in record.fleet_line(fleet())
    (tmp_path / "refused").mkdir()
    for job, at in (("klt-sim-0000000000bb", "2026-12-26T08:20:00+00:00"),
                    ("klt-sim-0000000000aa", "2026-12-26T07:47:01+00:00")):
        (tmp_path / "refused" / f"{job}.json").write_text(json.dumps({
            "job_id": job, "refused_at": at, "code": "batch_no_capacity", "limit": "shared_vcpu_budget",
            "message": "no room (capacity wait budget of 1800s exhausted after 8 launch attempt(s))"}))
    assert [r["job_id"] for r in campaign.refused_launches()] == ["klt-sim-0000000000aa", "klt-sim-0000000000bb"]
    line = record.fleet_line(fleet())
    assert "jobs klt-sim-0000000000cc" in line
    assert line.endswith("klt-sim-0000000000aa at 2026-12-26T07:47:01+00:00 (batch_no_capacity, shared_vcpu_budget; "
                         "capacity wait budget of 1800s exhausted after 8 launch attempt(s); "
                         "klt-sim-0000000000bb at 2026-12-26T08:20:00+00:00 (batch_no_capacity, shared_vcpu_budget; "
                         "capacity wait budget of 1800s exhausted after 8 launch attempt(s)")


def test_the_launch_error_is_read_from_either_stream():
    envelope = json.dumps({"schema_version": 1, "error": {"code": "batch_no_capacity", "limit": "shared_vcpu_budget",
                                                          "message": "full"}})
    error = {"code": "batch_no_capacity", "limit": "shared_vcpu_budget", "message": "full"}
    assert campaign.error_envelope(envelope, "") == error
    assert campaign.error_envelope("", "klt sim: waiting for capacity: refused\n" + envelope + "\n") == error
    assert campaign.error_envelope("", "klt: batch job klt-sim-0123456789ab submitting to s3://b/jobs/x\n") == {}
