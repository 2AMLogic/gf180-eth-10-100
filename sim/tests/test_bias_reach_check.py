"""The 100 m sequence check on the loaded bias (issue #222). No simulator."""

import copy
import importlib.util
import json
import re
from collections import Counter
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bias_reach_check", SIM / "rx-front-end" / "bias_reach_check.py")
reach = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reach)

(RECORD,) = (SIM / "rx-front-end" / "records").glob("*-bias-reach.json")
WORST = "ss_-40c_2.97v"


@pytest.fixture(scope="module")
def record():
    return json.loads(RECORD.read_text())


@pytest.fixture(scope="module")
def staged(record, tmp_path_factory):
    stage = tmp_path_factory.mktemp("stage")
    _, refs = reach.r10.calibration(record["stamp_sha256"])
    wave = reach.parse_wave(reach.pin_bytes(record["line"]))
    return stage, reach.build(reach.c.pinned_pdk(), refs, wave, None, stage)


def test_the_plan_pairs_21_points_at_three_launches(staged):
    _, units = staged
    assert Counter(u["arm"] for u in units.values()) == {"loaded": 63, "ideal": 64, "fulltail": 21, "gate1v": 22, "splittail": 21}
    points = {arm: {(u["point"]["corner_id"], u["amp"]) for u in units.values() if u["arm"] == arm} for arm in reach.ARMS}
    assert points["ideal"] - points["loaded"] == {(reach.TYP_ID, 1.0)}
    assert {cid for cid, _ in points["loaded"]} == set(reach.loaded_points())
    codes = {u["point"]["corner"]: u["params"]["rtrim"] for u in units.values() if u["arm"] == "loaded"}
    assert codes == {"tt": 18, "ss": 27, "sf": 18, "res_ss": 28, "mimcap_ff": 18, "mimcap_ss": 18}


def _fragment(stage, arm, amp="1p00"):
    return (stage / f"rx_fe_reach_{arm}_{amp}.spice").read_text().splitlines()


def test_the_bias_cases_differ_only_in_what_feeds_ibias(staged):
    stage, units = staged
    bias = re.compile(r"Iib_|Xbias_|Xbg |Vbvdd |Vm |Vrt\d_|Vl100_|\* ")
    for amp in ("0p95", "1p00", "1p05"):
        loaded, ideal = ([line for line in _fragment(stage, arm, amp) if not bias.match(line)] for arm in ("loaded", "ideal"))
        assert loaded == ideal
    lines = _fragment(stage, "loaded")
    assert sum(line.startswith("Xbias_") for line in lines) == 5 and not any(line.startswith("Iib_") for line in lines)
    assert sum(line.startswith("Iib_") and line.endswith(" 50u") for line in _fragment(stage, "ideal")) == 5
    decks = [(stage / f"{arm}_{WORST}_a1p00.spice").read_text() for arm in ("loaded", "ideal")]
    options = [re.findall(r"(?m)^\.options .*$|^  tran .*$|^\.temp .*$|^\.lib .*$", deck) for deck in decks]
    assert options[0] == options[1] and ".param rtrim=27" in decks[0].splitlines()


def test_selected_boost_gates_are_at_the_supply_except_in_gate1v(staged):
    stage, _ = staged
    assert {"Vb1_01 b1_01 0 0", "Vb0_01 b0_01 0 {vdd_val}", "Vb1_11 b1_11 0 {vdd_val}"} <= set(_fragment(stage, "loaded"))
    assert {"Vb1_01 b1_01 0 0", "Vb0_01 b0_01 0 1", "Vb1_11 b1_11 0 1"} <= set(_fragment(stage, "gate1v"))


def test_the_dut_variants_change_only_the_tail_device():
    netlist = (reach.REPO / "design" / "netlist" / reach.DUT).read_text()
    for arm, added in (("fulltail", 1), ("splittail", 4)):
        before, after = netlist.splitlines(), reach.variant_netlist(arm, netlist).splitlines()
        at = next(i for i, line in enumerate(before) if line.startswith("XMTEQ "))
        assert after[:at] == before[:at] and after[at + added:] == before[at + 2:]
    with pytest.raises(SystemExit, match="tail device"):
        reach.variant_netlist("fulltail", netlist.replace("XMTEQ ", "XMTX "))


def test_the_margin_splits_into_zero_and_outer_levels():
    levels = [0, 1, 0, -1]
    times = [i * 1e-9 for i in range(33)]
    column = [v for v in (0.1, -0.6, -0.5, 0.7) for _ in range(8)] + [0.7]
    assert reach.margin_by_level(times, column, levels, 4e-9, 0.0) == {"zero": -50.0, "outer": 150.0}
    assert reach.passes({"errors": 0, "slicing_margin_mv": 0.1})
    assert not reach.passes({"errors": 1, "slicing_margin_mv": 9.0}) and not reach.passes({"errors": 0, "slicing_margin_mv": 0.0})


def test_the_committed_record_rechecks():
    assert reach.recheck(RECORD) == []


@pytest.mark.parametrize("edit, message", [
    (lambda u: u.update(deck_sha256="0" * 64), "not of the recorded deck"),
    (lambda u: u["measurements"].update(irx_op=5e-5), "do not give the recorded measurements"),
    (lambda u: u["execution"]["receipt"]["output_sha256"].pop("eye.txt"), "does not list the scalars and the waveform"),
    (lambda u: u["execution"]["outputs"].update({"scalars.txt": "x"}), "does not match the receipt"),
    (lambda u: u["execution"]["receipt"]["worker_pdk"].update(stamp_sha256="0" * 64), "recorded model stamp"),
])
def test_a_tampered_unit_is_named(record, edit, message):
    uid = next(u for u, v in record["units"].items() if v["arm"] == "loaded" and v["status"] == "pass")
    unit = copy.deepcopy(record["units"][uid])
    assert reach.unit_issue(uid, unit, record["stamp_sha256"]) is None
    edit(unit)
    assert message in reach.unit_issue(uid, unit, record["stamp_sha256"])


def test_a_changed_pin_waveform_is_refused(record):
    source = copy.deepcopy(record["line"])
    source["receipt"]["output_sha256"]["pin.txt"] = "0" * 64
    assert reach.line_issue(source, record["stamp_sha256"]) == "the pin waveform does not match the receipt"


def test_an_ungraded_unit_is_listed_apart_and_never_counted(record):
    changed = copy.deepcopy(record)
    uid = f"loaded_{WORST}_a1p00"
    changed["units"][uid] = {**changed["units"][uid], "status": "rejected: ValueError: lost"}
    text = reach.markdown(changed)
    assert f"- {uid}: rejected: ValueError: lost" in text and "| 1.00 | 20 of 21 |" in text
