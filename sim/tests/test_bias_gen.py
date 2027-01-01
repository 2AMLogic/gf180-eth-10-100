"""The bias generator (issue #65): the committed netlist says what the design
intends, the benches are what their generator writes, and the campaign's own
arithmetic (decks, equilibrium count) is right. Hermetic: no PDK, no ngspice."""

from __future__ import annotations

import json
import re
import runpy
import sys
from dataclasses import replace
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
REPO = SIM.parent
NETLIST = REPO / "design/netlist/bias_gen.spice"

sys.path.insert(0, str(SIM))
sys.path.insert(0, str(REPO / "design"))
from harness import corners, testbench  # noqa: E402
from harness.corners import sabotage  # noqa: E402

load = runpy.run_path(str(SIM / "bias-gen" / "gen_benches.py"))["load"]
gen_benches = load("bias_gen_benches", SIM / "bias-gen" / "gen_benches.py")
campaign = load("bias_campaign", SIM / "bias-gen" / "campaign.py")
sys.path.insert(0, str(REPO / "design"))
gen = load("gen_bias_gen", REPO / "design" / "gen_bias_gen.py")


def instances() -> dict[str, list[str]]:
    text = NETLIST.read_text().replace("\n+", " ")
    return {w[0]: w[1:] for w in (line.split() for line in text.splitlines()) if w and w[0][0] in "XV"}


def test_the_reference_sees_only_a_mos_gate():
    touching = {name: words for name, words in instances().items() if "vref" in words}
    assert list(touching) == ["XMNb"]
    assert touching["XMNb"][1] == "vref" and touching["XMNb"][4] == "nfet_03v3", "gate terminal only"


def test_the_current_is_set_by_an_on_chip_poly_resistor():
    """The reference resistor is the base and five trim segments in series from vfb to vss (issue #155)."""
    top = instances()
    chain = ["vfb"]
    while chain[-1] != "vss":
        name = next(n for n, w in top.items() if n.startswith("XR") and "ppolyf_u" in w and w[1] == chain[-1])
        chain.append(top[name][0])
    assert chain == ["vfb", "rt4", "rt3", "rt2", "rt1", "rt0", "vss"]
    assert all(top[n][2] == "vss" for n in ("XRREF", "XRRT4", "XRRT3", "XRRT2", "XRRT1", "XRRT0")), "bulk at vss"
    assert instances()["XRREF"][3:] == ["ppolyf_u", "r_width=2u", "r_length=102u", "m=1"]


def test_the_reference_trim_shorts_each_segment_on_its_bit():
    """MNrt<k> shunts RRT<k>; a high rtrim<k> removes that segment, so the
    current rises with the code (design/gen_bias_gen.py, issue #155)."""
    text = NETLIST.read_text().replace("\n+", " ")
    top = instances()
    ports = re.search(r"^\.subckt bias_gen (.*)$", text, re.M)[1].split()
    assert ports == [*gen.PORTS] and ports[7:] == [f"rtrim{k}" for k in range(5)]
    assert set(gen.PORTS[:7]) == {"avdd", "vss", "vref", "mode10", "iref100", "iref10", "irx"}
    for k in range(5):
        r, m = top[f"XRRT{k}"], top[f"XMNrt{k}"]
        assert {r[0], r[1]} == {m[0], m[2]} and m[1] == f"rg{k}" and m[3] == "vss"
        # the gate is reached only through its series resistor
        assert top[f"XRG{k}"][:2] == [f"rg{k}", f"rtrim{k}"]
        # both terminals overshoot the 3.3 V rail on a fast edge: 6 V-area poly
        assert "ppolyf_u_1k_6p0" in top[f"XRG{k}"]
        assert m[4] == "nfet_06v0", "a rail-driven gate can see below-ground segment voltages"
    lengths = {k: float(next(w for w in top[f"XRRT{k}"] if w.startswith("r_length="))[len("r_length="):-1]) for k in range(5)}
    assert all(lengths[k] < lengths[k + 1] for k in range(4)) and lengths[0] < 3 < 30 < lengths[4] < 40


def test_the_reference_code_is_the_nearest_current_with_the_lower_code_on_a_tie():
    assert campaign.best_rtrim([2.3e-3, 2.39e-3, 2.41e-3, 2.5e-3]) == 1
    assert campaign.best_rtrim([2.3e-3, 2.38e-3, 2.42e-3]) == 1
    assert campaign.best_rtrim([]) == campaign.RTRIM_RESET == 0
    assert gen_benches.RT_BITS == campaign.RT_BITS == gen.RT_BITS == 5


def test_the_calibration_sweep_is_graded_from_the_27_c_3_30_v_op_unit():
    def unit(corner, sweep, temp=27.0, vdd=3.3, mono=True):
        return {"experiment": "bias-gen-op", "point": {"corner": corner, "temp_c": temp, "vdd": vdd},
                "rtrim_sweep": {"i100": sweep, "irx": [x / 48 for x in sweep], "monotonic": mono,
                                "code": campaign.best_rtrim(sweep), "i100_at_code": sweep[campaign.best_rtrim(sweep)]}}
    ff = [2.3e-3 + 0.05e-3 * c for c in range(32)]
    units = {"a": unit("ff", ff), "b": unit("ss", [1.5e-3 + 0.035e-3 * c for c in range(32)]),
             "c": unit("tt", ff, temp=-40.0), "d": unit("tt", ff[:16] + [ff[15]] * 16, mono=False)}
    assert campaign.rtrim_codes(units) == {"ff": 2, "ss": 26}
    units["e"] = {**unit("ff", ff, temp=-40.0), "status": "local"}  # a local unit of another point does not qualify either
    assert campaign.rtrim_codes(units) == {"ff": 2, "ss": 26}
    units["f"] = {**unit("ff", ff[1:]), "status": "local"}  # a local unit at 27 C / 3.30 V loses to the fleet's
    assert campaign.rtrim_codes(units)["ff"] == 2 and campaign.rtrim_codes({k: v for k, v in units.items() if k != "a"})["ff"] == 1


def test_reference_export_requires_all_nine_nominal_sweeps_on_the_pinned_models():
    inputs = {f"design/netlist/{name}": campaign.file_sha256(NETLIST.parent / name)
              for name in ("bias_gen.spice", "bandgap_top.inc.spice")}
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": "test-stamp"}}
    nominal = [p for p in campaign.points() if (p.temp_c, p.vdd) == (27, 3.3)]
    units = {p.corner.name: {"experiment": "bias-gen-op", "point": p.as_dict(),
                             "rtrim_sweep": {"code": 4, "monotonic": True}, "status": "pass",
                             "reference_inputs": inputs, "pdk_stamp": "test-stamp"} for p in nominal}
    codes = dict.fromkeys(units, 4)
    sections = {p.corner.name: list(p.corner.sections) for p in nominal}
    assert campaign.reference_calibration(units, models) == {
        "codes": codes, "sections": sections, "inputs": inputs, "models": models}
    typical = {**units["ff"]["point"], "corner_sections": sections["tt"]}
    assert campaign.reference_calibration({**units, "ff": {**units["ff"], "point": typical}}, models) == codes
    assert campaign.reference_calibration({**units, "ff": {**units["ff"], "status": "local"}}, models) == codes
    assert campaign.reference_calibration({**units, "ff": {**units["ff"], "pdk_stamp": "different"}}, models) == codes
    del units["ff"]
    with pytest.raises(SystemExit, match="calibration incomplete"):
        campaign.reference_calibration(units, models)


def test_a_non_monotonic_sweep_is_reported_and_selects_no_code():
    """The record must still be written for the run that finds the problem."""
    point = campaign.typ_point()
    good = [2.0e-3 + 0.025e-3 * c for c in range(32)]
    bad = good[:16] + [good[0]] + good[17:]

    def unit(corner, sweep, **extra):
        code = campaign.best_rtrim(sweep)
        return {"experiment": "bias-gen-op", "status": "ok", "measurements": {},
                "point": {"corner": corner, "corner_id": corner, "temp_c": point.temp_c, "vdd": point.vdd},
                "rtrim_sweep": {"i100": sweep, "irx": [x / 48 for x in sweep], "code": code, "i100_at_code": sweep[code],
                                "monotonic": all(a < b for a, b in zip(sweep, sweep[1:]))}, **extra}

    def row(lines, corner):
        return [c.strip() for c in next(x for x in lines if x.startswith(f"| {corner} |")).split("|")[1:-1]]

    lines = campaign.rtrim_lines([], {"a": unit("tt", bad), "b": unit("ff", good)})
    assert row(lines, "tt")[2:7] == ["NO", "n/a", "n/a", "n/a", "n/a"] and row(lines, "tt")[8] == "n/a"
    assert row(lines, "ff")[2:4] == ["yes", "16"]
    assert any("NOT all monotonic" in x for x in lines)
    alone = campaign.rtrim_lines([], {"a": unit("tt", bad)})
    assert any("NOT all monotonic; no case selects a code" in x for x in alone)

    units = {"fleet": unit("tt", bad), "debug": unit("tt", good, status="local")}
    for keys in (("fleet", "debug"), ("debug", "fleet")):
        ordered = {k: units[k] for k in keys}
        assert campaign.rtrim_codes(ordered) == {}
        assert row(campaign.rtrim_lines([], ordered), "tt")[2:4] == ["NO", "n/a"]

    held = unit("tt", good, params={"rtrim": 16}, measurements={"i100_m100": 2.4e-3})
    other = unit("tt", good, params={"rtrim": 17}, measurements={"i100_m100": 2.5e-3})
    lines = campaign.rtrim_lines([held, other], {"op": held})
    assert any("over 1 M81 points" in line for line in lines)

    # with no tt code the RX unit ran at the reset code: nothing is "provisioned"
    units = {f"bias-gen-op_{point.corner_id}": unit("tt", bad),
             f"bias-rx-ac_{point.corner_id}": {"experiment": "bias-rx-ac", "point": point.as_dict(),
                                              "params": {"rtrim": campaign.RTRIM_RESET}, "measurements": {"v_st": 0.445}}}
    lines = campaign.reset_lines(units)
    assert row(lines, "v_st")[1:] == ["0.445", "n/a"]
    assert row(lines, "irx from the op bench's sweep, uA")[1:] == ["41.67", "n/a"]


def test_record_labels_typical_local_traffic_and_reads_reset_current_from_the_op_sweep():
    record = SIM / "bias-gen/records/20261229-084701-0b8c5d8.json"
    data = json.loads(record.read_text())
    units, codes = data["units"], data["codes"]
    references = campaign.traffic_reference_codes(units)

    traffic = campaign.traffic_lines(units, codes, references)
    typical = campaign.typical_lines(units, codes, references)
    reset = campaign.reset_lines(units)
    description = "amplitude code 32, parked code10 0, rtrim 18 (local debug, default amplitude, calibration unverified)"
    assert "| mlt3 | tt | row9 | 0 / 0 | none |" in traffic
    assert f"| mlt3 | tt_27c_3.30v | {description} |" in traffic
    assert f"| 100: measured setup | {description} | not run |" in typical
    assert "| 10: measured setup | not run | not run |" in typical
    assert "| quantity | reset code 0 | provisioned code 18 |" in reset
    assert "| irx from the op bench's sweep, uA | 37.66 | 49.80 |" in reset


#: What a fleet unit carries when it can be matched to its calibration.
VERIFIED = {"pdk_stamp": "test-stamp", "expected_stamp": "test-stamp", "reference_inputs": dict.fromkeys(campaign.REFERENCE_NETLISTS, "digest")}


def test_held_traffic_requires_a_measured_amplitude_pair_and_the_selected_reference():
    point = campaign.typ_point().as_dict()
    op = {"point": point, "experiment": "bias-gen-op", "status": "pass", **VERIFIED,
          "rtrim_sweep": {"monotonic": True, "code": 18}}
    trim = {"point": point, "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 18}, **VERIFIED,
            "trim": {"100": {"code": 32}, "10": {"code": 29}}}
    traffic = {"point": point, "experiment": "bias-tx-mlt3", "status": "pass", **VERIFIED,
               "params": {"code100": 32, "code10": 29, "rtrim": 18}, "measurements": {"ready": 1},
               "row9": {"passed": True, "failures": []}}
    units = {"op": op, f"bias-tx-trim_{point['corner_id']}": trim, "traffic": traffic}

    def counts():
        lines = campaign.traffic_lines(units, campaign.codes_of(units), campaign.traffic_reference_codes(units))
        return next(line for line in lines if line.startswith("| mlt3 | tt | row9 |"))

    assert counts() == "| mlt3 | tt | row9 | 1 / 1 | none |"
    traffic["status"] = "local"
    assert counts() == "| mlt3 | tt | row9 | 0 / 0 | none |"
    traffic["status"] = "pass"
    for key, wrong in (("code100", 31), ("code10", 0), ("rtrim", 0)):
        actual = traffic["params"][key]
        traffic["params"][key] = wrong
        assert counts() == "| mlt3 | tt | row9 | 0 / 0 | none |"
        traffic["params"][key] = actual

    # a board with no qualified code for the parked speed stays disabled: nothing counts
    codes = {"real": {"tt": {"100": 32, "10": None}}}
    assert not campaign.traffic_codes_match(traffic, "100", "real", codes, {"tt": {"code": 18, **VERIFIED}})

    trim["params"]["rtrim"] = 0
    assert counts() == "| mlt3 | tt | row9 | 0 / 0 | none |"


def test_row10_removal_is_claimed_only_when_the_real_bias_ff_and_ss_sweeps_ran_and_passed():
    at = sorted({(p.temp_c, p.vdd) for p in campaign.points()})
    sweep = {"monotonic": True, "code": 5, "i100_at_code": 2.4e-3}
    cal = {c: {"experiment": "bias-gen-op", "status": "pass", **VERIFIED,
               "point": {"corner": c, "corner_id": c, "temp_c": campaign.TYP[1], "vdd": campaign.TYP[2]},
               "rtrim_sweep": sweep} for c in ("ff", "ss")}

    def trim(corner, temp, vdd, ok=True, code=5):
        return {"experiment": campaign.TRIM_BENCHES["real"], "status": "pass", **VERIFIED,
                "point": {"corner": corner, "temp_c": temp, "vdd": vdd},
                "params": {"rtrim": code}, "trim": {m: {"passed": ok} for m in ("100", "10")}}

    def claim(rows):
        return campaign.removal_claim({**cal, **{str(i): r for i, r in enumerate(rows)}}, 1.03, True)

    whole = [trim(c, *p) for c in ("ff", "ss") for p in at]
    assert "misses are removed" in claim(whole)
    for short in ([], whole[:-1], whole[:-1] + [trim("ss", *at[-1], code=0)]):
        assert "pending" in claim(short) and "are removed" not in claim(short)
    assert "still miss at ss" in claim(whole[:-1] + [trim("ss", *at[-1], ok=False)])
    local = claim(whole[:-1] + [{**whole[-1], "status": "local"}])
    assert "pending" in local and "are removed" not in local
    assert "outside" in campaign.removal_claim({}, 1.2, True)
    # the bound is (0.6 + 63 x 0.016) / 1.4 = 1.14857, not its rounding to 1.15
    assert "outside" in campaign.removal_claim({}, 1.1495, True)
    assert "inside" in campaign.removal_claim({}, 1.1485, True)


def test_the_outputs_are_unit_ratios_of_the_master():
    top = instances()
    units = {name: int(next(w for w in words if w.startswith("m="))[2:]) for name, words in top.items()
             if name.startswith(("XMPm", "XMPc"))}
    assert units["XMPm"] == units["XMPc"] == 1
    for name, ratio, port in (("100", 48, "iref100"), ("10", 120, "iref10"), ("rx", 1, "irx")):
        assert units[f"XMPm{name}"] == units[f"XMPc{name}"] == ratio
        assert top[f"XMPc{name}"][0] == port
        assert top[f"XMPm{name}"][1] == "pbias"


def test_the_netlist_is_the_generated_sheet(monkeypatch):
    gen = load("gen_bias_gen", REPO / "design" / "gen_bias_gen.py")
    assert (REPO / "design" / "bias_gen.sch").read_text() == gen.top_sheet()
    sheet = {f"X{n}" for n in re.findall(r"\{name=(\w+)\n", gen.top_sheet()) if n != "VPRB"}
    assert sheet == {n for n in instances() if n.startswith("X")}


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen_benches.generate_all(tmp_path)
    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("testbench/*"))
    assert len(written) == 22
    for rel in written:
        committed = (SIM / rel).read_text()
        fresh = (tmp_path / rel).read_text()
        if rel.name == "tb.json":
            fresh = fresh.replace(str(tmp_path), str(SIM))
        assert fresh == committed, f"{rel} was edited by hand; re-run sim/bias-gen/gen_benches.py"


@pytest.mark.parametrize("bench", [*campaign.BIAS_BENCHES, "bias-tx-trim", "bias-rx-ac"])
def test_each_bench_loads_over_m81_with_the_real_generator(bench):
    tb = testbench.load(SIM / bench / "testbench")
    assert tb.corners == ("m81",) and "wnflag=1" in tb.options
    names = {p.name for p in tb.subckts}
    assert {"bias_gen.spice", "bandgap_top.inc.spice"} <= names


def test_calibration_file_cannot_select_reset_through_null_or_repeated_keys(tmp_path):
    path = tmp_path / "rcodes.json"
    for raw in ("null", '[]', '{"tt": 18, "tt": 0}'):
        path.write_text(raw)
        with pytest.raises(SystemExit, match="--rcodes"):
            campaign.read_rcodes(path)


def test_supplied_reference_map_must_cover_m81_with_five_bit_integers():
    rcodes = {p.corner.name: 0 for p in campaign.points()}
    invalid_maps = [{}, {"tt": 18}]
    invalid_maps.extend({**rcodes, "res_ff": c} for c in (-1, 32, True, 2.5, "5", None))
    for invalid in invalid_maps:
        with pytest.raises(SystemExit, match="--rcodes"):
            campaign.plan(None, invalid)
    assert campaign.plan(None, rcodes)


def test_the_grid_is_m81_and_every_unit_is_planned_once():
    plan = campaign.plan(None)
    assert len(campaign.points()) == 81
    assert len({uid for _, uid, *_ in plan}) == len(plan) == 81 * 4 + 81 * 2 + 81 * 2 + 108 + 8
    assert all(over["rtrim"] == 0 for g, uid, exp, point, over in plan if exp in (*campaign.BIAS_BENCHES, "bias-tx-trim", "bias-tx-mlt3", "bias-tx-10baset"))
    rcodes = {p.corner.name: 18 for p in campaign.points()}
    rcodes.update(ff=5, ss=26)
    plan = campaign.plan({"real": {"tt": {"100": 29, "10": 30}}}, rcodes)
    real = {(exp, point.corner.name): over for g, uid, exp, point, over in plan if g in ("bias", "trim", "traffic")}
    assert real[("bias-gen-op", "tt")]["rtrim"] == 18 and real[("bias-tx-trim", "ff")]["rtrim"] == 5
    assert real[("bias-tx-mlt3", "tt")] == {"code100": 29, "code10": 30, "rtrim": 18} and real[("tx-driver-trim", "tt")] == {}
    assert real[("bias-tx-mlt3", "ff")] == {"code100": 32, "code10": 0, "rtrim": 5}, "unprovisioned corners run the nominal TX code"
    reset = [over for g, uid, exp, point, over in plan if uid.endswith(("-reset_tt_27c_3.30v", "-reset-m0_tt_27c_3.30v", "-reset-m1_tt_27c_3.30v")) and g == "typ"]
    assert len(reset) == 3 and all(over["rtrim"] == 0 for over in reset)
    assert len({uid for _, uid, *_ in plan}) == len(plan) == 81 * 4 + 81 * 2 + 81 * 2 + 108 + 11
    rx = [(exp, point, over) for group, _, exp, point, over in plan if group == "rx"]
    assert len(rx) == 108 and {p.corner.name for _, p, _ in rx} == {"ff", "ss"}
    assert all(over.get("rtrim") == (None if exp.endswith("-ideal") else rcodes[p.corner.name]) for exp, p, over in rx)
    assert {over["mode10"] for exp, _, over in rx if exp == "bias-rx-term"} == {"0", "1"}


def test_equilibria_counts_every_sign_change(tmp_path):
    f = tmp_path / "eq.txt"
    f.write_text(" 0.0 1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [1.5]
    f.write_text(" 0.0 -1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [0.5, 1.5]


def test_only_request_cuts_a_group_to_the_named_experiments(tmp_path):
    (tmp_path / "units.json").write_text(json.dumps({"bias-gen-op_tt": {"group": "bias", "experiment": "bias-gen-op"},
                                                     "bias-gen-dead_tt": {"group": "bias", "experiment": "bias-gen-dead"},
                                                     "bias-tx-trim_tt": {"group": "trim", "experiment": "bias-tx-trim"}}))
    (tmp_path / "bias.request.json").write_text(json.dumps({"backend": "batch", "options": {"max_workers": 8},
                                                            "decks": [{"id": "bias-gen-op_tt"}, {"id": "bias-gen-dead_tt"}]}))
    cut = json.loads(campaign.only_request("bias", ("bias-gen-op",), tmp_path).read_text())
    assert [d["id"] for d in cut["decks"]] == ["bias-gen-op_tt"] and cut["options"] == {"max_workers": 8}
    assert len(json.loads((tmp_path / "bias.request.json").read_text())["decks"]) == 2, "the staged request stays whole"
    for bad in (("bias-gen-op", "bias-gen-nope"), ("bias-gen-dead", "bias-tx-trim"), ("bias-tx-trim",)):
        with pytest.raises(SystemExit, match=f"no bias unit of {bad[-1]}"):
            campaign.only_request("bias", bad, tmp_path)
    for empty in ((), ("",), ("", ""), ("bias-gen-op", "")):
        with pytest.raises(SystemExit, match="none empty"):
            campaign.only_request("bias", empty, tmp_path)


@pytest.mark.parametrize("only", ["", ",", "bias-gen-dead,bias-tx-trim", "bias-gen-op,"])
def test_a_bad_selection_is_refused_before_anything_is_launched(tmp_path, monkeypatch, only):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", lambda *a, **k: pytest.fail("submitted"))
    monkeypatch.setattr(sys, "argv", ["campaign.py", "submit", "bias", "--only", only])
    with pytest.raises(SystemExit):
        campaign.main()


OP, DEAD = (f"bias-gen-{kind}_{campaign.typ_point().corner_id}" for kind in ("op", "dead"))


def staged_deck(uid: str, point) -> str:
    """The PVT lines of a composed deck."""
    libs = "".join(f'.lib "models.ngspice" {section}\n' for section in point.corner.sections)
    return f"* {uid}\n.param vdd_val={point.vdd!r}\n.param temp_c={point.temp_c!r}\n{libs}.temp {point.temp_c!r}\n"


def fake_stage(tmp_path, monkeypatch):
    """Two staged units of the bias group in a scratch checkout."""
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "REPO", tmp_path)
    (tmp_path / "stage").mkdir()
    (tmp_path / "dut.spice").write_text("* dut\n")
    (tmp_path / "stage" / "dut.spice").write_text("* dut\n")
    units, decks = {}, []
    point = campaign.typ_point()
    for exp in ("bias-gen-op", "bias-gen-dead"):
        uid = f"{exp}_{point.corner_id}"
        deck = tmp_path / "stage" / f"{uid}.spice"
        deck.write_text(staged_deck(uid, point))
        units[uid] = {"group": "bias", "experiment": exp, "point": point.as_dict(), "params": {},
                      "deck_sha256": campaign.file_sha256(deck), "inputs": {"dut.spice": campaign.file_sha256(tmp_path / "dut.spice")},
                      "includes": {"dut.spice": campaign.file_sha256(tmp_path / "dut.spice")}}
        decks.append({"id": uid, "deck": f"stage/{uid}.spice"})
    (tmp_path / "units.json").write_text(json.dumps(units))
    (tmp_path / "bias.request.json").write_text(json.dumps({"decks": decks}))


def fake_fleet(cmd, **_):
    """What ``klt sim`` leaves for the decks of the request it is given."""
    request = Path(cmd[2])
    out, report = Path(cmd[cmd.index("-o") + 1]), Path(cmd[cmd.index("--report-out") + 1])
    units = []
    for deck in json.loads(request.read_text())["decks"]:
        tree = out / deck["id"]
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "scalars.txt").write_text("m_i100_m100 = 2.4e-03\n")
        digest = campaign.file_sha256(request.parent / deck["deck"])
        unit = {"id": deck["id"], "status": "pass", "exit_code": 0, "deck_sha256": digest,
                "outputs": ["scalars.txt"], "missing_outputs": []}
        (tree / "unit.json").write_text(json.dumps({"key": {"deck": f"{deck['id']}.spice", "deck_sha256": digest, "outputs": unit["outputs"],
                                                            "includes": {"dut.spice": campaign.file_sha256(request.parent / "stage" / "dut.spice")}},
                                                    "output_sha256": {"scalars.txt": campaign.file_sha256(tree / "scalars.txt")},
                                                    "result": unit}))
        units.append(unit)
    report.write_text(json.dumps({"units": units}))
    return campaign.batch.subprocess.CompletedProcess(cmd, 0, "")


def measured() -> list[str]:
    return [uid for uid, u in campaign.load_units().items() if u["measurements"]]


def test_a_second_selection_does_not_collect_the_first_ones_outputs(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == [OP]
    with pytest.raises(SystemExit, match="refusing --resume"):
        campaign.submit("bias", True, ("bias-gen-dead",))
    campaign.submit("bias", False, ("bias-gen-dead",))
    assert measured() == [DEAD]


def test_overlapping_launches_keep_their_own_outputs(tmp_path, monkeypatch):
    """The first launch starts first and finishes last: the latest one is still what is read."""
    fake_stage(tmp_path, monkeypatch)

    def overlapped(cmd, **kw):
        monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
        campaign.submit("bias", False, ("bias-gen-dead",))
        return fake_fleet(cmd, **kw)

    monkeypatch.setattr(campaign.batch.subprocess, "run", overlapped)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == [DEAD]


def test_a_report_naming_an_unselected_unit_is_not_read(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    path = run_dir(tmp_path) / "report.json"
    report = json.loads(path.read_text())
    report["units"].append({"id": DEAD})
    path.write_text(json.dumps(report))
    assert measured() == []


def test_a_resume_reads_and_writes_the_launch_it_resumes(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    first = run_dir(tmp_path)
    campaign.submit("bias", True, ("bias-gen-op",))
    assert run_dir(tmp_path) == first and measured() == [OP]


@pytest.mark.parametrize("code", (0, 4))
def test_submit_passes_its_job_flags_appends_the_transcript_and_names_the_run(tmp_path, monkeypatch, capsys, code):
    """A refused launch leaves no report; the line and the exit code still come back."""
    fake_stage(tmp_path, monkeypatch)
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        kwargs["stderr"].write(f"launch {len(commands)}\n")
        return campaign.batch.subprocess.CompletedProcess(cmd, code, "out")

    monkeypatch.setattr(campaign.batch.subprocess, "run", run)
    assert campaign.submit("bias", False, ("bias-gen-op",)) == code
    folder = run_dir(tmp_path)
    assert capsys.readouterr().out == f"klt sim bias (bias-gen-op) exit {code}; {folder}\n"
    assert campaign.submit("bias", True, ("bias-gen-op",)) == code
    flags = ["--backend", "batch", "--wait-for-capacity", "600", "--max-units-per-job", "54", "--max-concurrent-jobs", "6"]
    assert commands[0][3:11] == commands[1][3:11] == flags
    assert "--resume" not in commands[0] and "--resume" in commands[1]
    assert (folder / "transcript.log").read_text() == "launch 1\nlaunch 2\n"
    assert (folder / "stdout.json").read_text() == "out"


def test_a_netlist_swapped_in_the_stage_is_not_accepted_under_the_checkouts_hash(tmp_path, monkeypatch):
    fake_stage(tmp_path, monkeypatch)
    (tmp_path / "stage" / "dut.spice").write_text("* a different dut\n")
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == []


@pytest.mark.parametrize("wrong", ["sections", "temperature", "supply", "point"])
def test_a_build_simulated_off_its_named_point_cannot_replace_a_measurement(tmp_path, monkeypatch, wrong):
    """The harness's sabotage control keeps the point's name and selects the typical sections."""
    fake_stage(tmp_path, monkeypatch)
    units = json.loads((tmp_path / "units.json").read_text())
    ff = next(p for p in campaign.points() if (p.corner.name, p.temp_c, p.vdd) == ("ff", *campaign.TYP[1:]))
    uid = f"bias-gen-op_{ff.corner_id}"
    ran = {"sections": replace(ff, corner=sabotage([ff.corner])[0]), "temperature": replace(ff, temp_c=125.0),
           "supply": replace(ff, vdd=3.63), "point": replace(ff, corner=sabotage([ff.corner])[0])}[wrong]
    deck = tmp_path / "stage" / f"{uid}.spice"
    deck.write_text(staged_deck(uid, ran))
    filed = ran if wrong == "point" else ff  # "point": the build's own metadata records what it ran
    units = {uid: {**units[OP], "point": filed.as_dict(), "deck_sha256": campaign.file_sha256(deck)}}
    (tmp_path / "units.json").write_text(json.dumps(units))
    (tmp_path / "bias.request.json").write_text(json.dumps({"decks": [{"id": uid, "deck": f"stage/{uid}.spice"}]}))
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False)
    loaded = campaign.load_units()
    assert not loaded[uid]["measurements"] and "rejected" in loaded[uid]["status"]
    genuine = {uid: {"measurements": {"i100_m100": 2.4e-3}, "status": "pass"}}
    kept = dict(genuine)
    campaign.merge_units(kept, loaded)
    assert kept == genuine


def run_dir(tmp_path) -> Path:
    return tmp_path / json.loads((tmp_path / "launch-bias.json").read_text())["run"]


@pytest.mark.parametrize("change", [f"stage/{OP}.spice", "stage/dut.spice", "dut.spice",
                                    f"RUN/out/{OP}/scalars.txt", f"RUN/out/{OP}/unit.json"])
def test_a_unit_that_no_longer_matches_what_was_submitted_is_not_read(tmp_path, monkeypatch, change):
    fake_stage(tmp_path, monkeypatch)
    monkeypatch.setattr(campaign.batch.subprocess, "run", fake_fleet)
    campaign.submit("bias", False, ("bias-gen-op",))
    assert measured() == [OP]
    (tmp_path / change.replace("RUN", run_dir(tmp_path).name)).write_text("m_i100_m100 = 9.0e-03\n")
    assert measured() == []


def test_the_request_does_not_ask_for_a_fleet_runner_option_the_image_predates():
    """Each deck pins its own num_threads; ``threads_per_worker`` is refused before launch."""
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": "abc"}}
    request = campaign.group_request("bias", [{"id": "u"}], models)
    assert request["decks"] == [{"id": "u"}] and request["options"] == {"timeout_s": 380, "max_workers": 8, "require_pdk_match": True}
    assert request["models"] == models
    assert "threads_per_worker" not in request["options"]


def test_the_resistor_seen_by_the_loop_is_the_output_ratio_over_its_current():
    assert campaign.output_ratio("iref100") == 48 and campaign.output_ratio("iref10") == 120
    m = {"i100_m100": 2.4e-3, "vfb_m100": 1.2, "i10_m10": 0.0}
    assert campaign.rref_ohm(m, "100") == pytest.approx(24e3)
    assert campaign.rref_ohm(m, "10") is None, "an output that is off shows no resistor"
    assert campaign.rref_ohm({"i10_m10": 6e-3, "vfb_m10": 1.2}, "10") == pytest.approx(24e3)


def test_the_sheet_resistance_is_read_from_the_named_library_section(tmp_path, monkeypatch):
    lib = tmp_path / "sm.ngspice"
    lib.write_text(".lib res_typical\n.param rsh_ppolyf_u=350\n.endl res_typical\n"
                   ".lib res_ss\n.param rsh_ppolyf_u=420\n.endl res_ss\n.lib res_ff\n.param rsh_ppolyf_u=280\n.endl res_ff\n")

    class FakePdk:
        model_lib = lib

    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: FakePdk())
    assert [campaign.sheet_resistance(s) for s in ("res_ff", "res_typical", "res_ss")] == [280.0, 350.0, 420.0]
    assert campaign.sheet_resistance("mimcap_ff") is None


def op_unit(corner, i100, vfb=1.2, vref=1.2, temp=27.0, vdd=3.3):
    m = {"i100_m100": i100, "vfb_m100": vfb, "vref_m100": vref, "dcg_m100": 67.0,
         "i10_m10": 2.5 * i100, "vfb_m10": vfb, "vref_m10": vref, "dcg_m10": 67.0, "irx_m100": i100 / 48}
    return {"group": "bias", "experiment": "bias-gen-op", "point": {"corner": corner, "corner_id": f"{corner}_x", "temp_c": temp, "vdd": vdd},
            "measurements": m, "status": "pass"}


def test_partial_and_failed_points_are_marked_and_attribute_nothing(monkeypatch):
    monkeypatch.setattr(campaign, "library_matches", lambda _: False)
    cold = op_unit("ss", 1.986e-3, temp=-40.0, vdd=2.97)
    text = "\n".join(campaign.resistor_lines([cold]))
    assert "| ss | n/a | n/a |" in text, "no value is labelled 27 C / 3.30 V that was not measured there"
    assert "No attribution of the row 10 misses is drawn" in text and "not a ladder sizing" not in text
    assert "`rsh_ppolyf_u` n/a / n/a / n/a" in text and "matches the worker stamp" in text
    only100 = {**cold, "measurements": {k: v for k, v in cold["measurements"].items() if k.endswith("_m100")}}
    assert "iref10 not compared" in "\n".join(campaign.resistor_lines([only100]))
    dead = op_unit("ss", 0.0)
    assert "no ratio" in "\n".join(campaign.resistor_lines([dead]))
    units = {f"u{n}": {**u, "params": {}} for n, u in enumerate((only100, dead))}
    git = {"commit": "0" * 40, "dirty": False, "branch": "b"}
    assert "Output currents" in campaign.record_text("id", units, [], {}, git, None)


def test_the_worker_stamp_is_read_from_one_job_or_from_every_shard():
    env = lambda stamp: {"worker_environment": {"pdk": {"stamp_sha256": stamp}}}
    report = lambda remote: {"environment": {"remote": remote}}
    split = lambda *stamps: report({"shards": [{"remote": env(s)} for s in stamps]})
    assert campaign.worker_pdk(report(env("a"))) == campaign.worker_pdk(split("a", "a")) == {"stamp_sha256": "a"}
    assert campaign.worker_pdk(split("a", "b")) is campaign.worker_pdk(split("a", None)) is campaign.worker_pdk({}) is None


def test_the_library_is_quoted_only_when_it_matches_the_workers_stamp(monkeypatch):
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: None)
    monkeypatch.setattr(campaign.batch, "request_models", lambda _: {"pdk_expect": {"stamp_sha256": "host"}})
    assert campaign.library_matches([{"status": "pass", "pdk_stamp": "host"}, {"status": "local"}])
    assert not campaign.library_matches([{"status": "pass", "pdk_stamp": "other"}])
    assert not campaign.library_matches([{"status": "pass", "pdk_stamp": None}])


CURRENTS = {"tt": 2.4e-3, "fs": 2.42e-3, "sf": 2.4e-3, "ff": 3.0e-3, "ss": 2.0e-3, "res_ff": 3.0e-3, "res_ss": 2.0e-3}


def full_grid(vfb=lambda i: 1.2) -> list[dict]:
    return [op_unit(c, i, vfb=vfb(i), vref=vfb(i), temp=t, vdd=v) for c, i in CURRENTS.items()
            for t in (-40.0, 27.0, 125.0) for v in (2.97, 3.3, 3.63)]


def test_the_row_10_diagnosis_needs_the_resistor_to_carry_the_spread_in_both_modes():
    full = full_grid()
    assert "not a ladder sizing" in campaign.attribution(full)
    reference = campaign.attribution(full_grid(vfb=lambda i: i * 24e3 / 48))  # RREF 24 kohm everywhere
    assert "reference voltage moves" in reference and "not a ladder sizing" not in reference
    no_ff_ss = [u for u in full if u["point"]["corner"] not in ("ff", "ss")]
    only100 = [{**u, "measurements": {k: v for k, v in u["measurements"].items() if k.endswith("_m100")}} for u in full]
    for partial in (no_ff_ss, only100, full[:-1]):
        assert "not all complete" in campaign.attribution(partial)


@pytest.mark.parametrize("with_op, said", [(True, "1 of 1 graded points"), (False, "0 of 0 graded points")])
def test_a_dead_start_without_an_operating_point_is_ungraded(monkeypatch, with_op, said):
    monkeypatch.setattr(campaign, "library_matches", lambda _: False)
    op = {**op_unit("tt", 2.4e-3), "params": {"rtrim": 18}, "pdk_stamp": "worker", "expected_stamp": "worker",
          "bias_dc_inputs": dict.fromkeys(campaign.BIAS_DC_NETLISTS, "digest")}
    dead = {**op, "experiment": "bias-gen-dead", "measurements": {"f100": 2.4e-3}}
    units = {"d": dead, **({"o": op} if with_op else {})}
    text = campaign.record_text("id", units, [], {}, {"commit": "0" * 40, "dirty": False, "branch": "b"}, None)
    assert said in text and "Not: " not in text
    assert ("no matching operating-point reference): 1 of 1" in text) is not with_op


@pytest.mark.parametrize("mismatch", [None, "model", "load", "code"])
def test_recovery_uses_the_matching_code_of_a_separately_staged_op_sweep(monkeypatch, mismatch):
    monkeypatch.setattr(campaign, "library_matches", lambda _: False)
    held = 2.391955e-3
    op = {**op_unit("tt", 1.807445e-3), "params": {"rtrim": 0}, "pdk_stamp": "worker", "expected_stamp": "worker",
          "bias_dc_inputs": dict.fromkeys(campaign.BIAS_DC_NETLISTS, "digest")}
    op["measurements"].update(r100_18=held, rrx_18=held / 48)
    dead = {**op, "experiment": "bias-gen-dead", "params": {"rtrim": 18}, "measurements": {"f100": held}}
    startup = {**dead, "experiment": "bias-gen-startup", "measurements": {"f100": held, "frx": held / 48, "f10": held * 2.5}}
    if mismatch == "model":
        op["pdk_stamp"] = "another worker"
    elif mismatch == "load":
        op["bias_dc_inputs"] = {**op["bias_dc_inputs"], campaign.BIAS_DC_NETLISTS[-1]: "different load"}
    elif mismatch == "code":
        op["measurements"].pop("r100_18")
    text = campaign.record_text("id", {"op": op, "dead": dead, "start": startup}, [], {},
                                {"commit": "0" * 40, "dirty": False, "branch": "b"}, None)
    assert ("1 of 1 graded points reach" in text) == (mismatch is None)
    assert ("0 of 0 graded points reach" in text) == (mismatch is not None)
    assert f"iref100: {int(mismatch is None)} of 1 measured points compared" in text
    assert f"irx: {int(mismatch in (None, 'code'))} of 1 measured points compared" in text
    assert "iref10: 0 of 1 measured points compared" in text


def test_only_exact_dc_reference_compares_startup_in_mode_10():
    dc = {**op_unit("tt", 2.4e-3), "params": {"rtrim": 18}, "pdk_stamp": "worker", "expected_stamp": "worker",
          "bias_dc_inputs": dict.fromkeys(campaign.BIAS_DC_NETLISTS, "digest")}
    startup = {**dc, "measurements": {"f10": 6e-3}}
    samples = {"f10": ("i10_m10", None)}
    assert campaign.final_current_errors(startup, [dc], samples) == {"f10": pytest.approx(0)}
    assert campaign.final_current_errors(startup, [{**dc, "params": {"rtrim": 17}}], samples) == {}


def test_the_record_attributes_the_current_spread_to_the_resistor_sections(monkeypatch):
    monkeypatch.setattr(campaign, "library_matches", lambda _: True)
    monkeypatch.setattr(campaign, "sheet_resistance", lambda s: {"res_ff": 280.0, "res_typical": 350.0, "res_ss": 420.0}.get(s))

    class FakePdk:
        model_lib = Path("sm141064.ngspice")

    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda *_: FakePdk())
    units = [op_unit("tt", 2.4e-3), op_unit("fs", 2.4e-3 * 1.01), op_unit("ff", 3.0e-3), op_unit("ss", 2.0e-3),
             op_unit("res_ff", 3.0e-3), op_unit("res_ss", 2.0e-3)]
    text = "\n".join(campaign.resistor_lines(units))
    assert "| tt | 2.4 | 6 | 24 / 24 | 24 / 24 | 0 | 67 |" in text
    assert "| ff | 3 | 7.5 | 19.2 / 19.2 | 19.2 / 19.2 |" in text
    assert "MOS alone (tt, fs, sf): 2 points, 1.01x; resistor alone (res_ff, tt, res_ss): 3 points, 1.5x; both (ff, tt, ss): 3 points, 1.5x" in text
    assert "RREF at 27 C / 3.30 V reads 19.2 / 24 / 28.8 kohm at ff / tt / ss and 19.2 / 28.8 kohm at res_ff / res_ss" in text
    assert "`i100` spans 2 mA (res_ss_x) to 3 mA (res_ff_x) over 6 points: 1.5x." in text
    assert "`rsh_ppolyf_u` 280 / 350 / 420 ohm/sq" in text
    assert campaign.resistor_lines([{"measurements": {}, "point": {"corner": "tt"}}]) == []


def test_real_tx_readiness_shifts_stimuli_and_samples_but_not_code_period():
    tb = testbench.load(SIM / "bias-tx-trim" / "testbench")
    fragment = tb.netlist.read_text()
    assert "Ven en 0 PWL(0 0 5200n 0 5201n" in fragment
    assert "Vmode mode10 0 PWL(0 0 18100n 0 18101n" in fragment
    assert "time-5200n)/200n" in fragment and "time-20200n)/200n" in fragment
    assert "meas tran c100_63_pos FIND v(mdi) AT=17950n" in tb.analyses
    assert "meas tran c10_63_pos FIND v(mdi) AT=32950n" in tb.analyses
    assert "meas tran ready100_min MIN i(vi100) FROM=4700n TO=5199n" in tb.analyses
    assert "meas tran ready10_min MIN i(vi10) FROM=19700n TO=20199n" in tb.analyses
    assert tb.checks["ready10_min_error"]["max"] == 0.01
    manchester = testbench.load(SIM / "bias-tx-10baset" / "testbench")
    assert any("meas tran pdp_iref FIND v(iref10)" in x for x in manchester.analyses)
    assert not any("xmnsr100.m0[id]" in x for x in manchester.analyses)


def test_local_and_unheld_row10_sweeps_are_shown_apart_from_the_counts():
    point = campaign.typ_point().as_dict()
    verdict = {"passed": True, "failures": [], "range_low_frac": 0.44, "range_high_frac": 0.45,
               "largest_step_frac": 0.015, "monotonic": True}
    op = {"point": point, "experiment": "bias-gen-op", "status": "pass", **VERIFIED, "rtrim_sweep": {"monotonic": True, "code": 18}}
    trim = {"point": point, "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 18}, **VERIFIED,
            "trim": {"100": verdict, "10": verdict}}
    for change, counted in (({}, 1), ({"status": "local"}, 0), ({"params": {"rtrim": 0}}, 0)):
        units = {"op": op, "trim": {**trim, **change}}
        lines = campaign.row10_lines(lambda exp: [u for u in units.values() if u["experiment"] == exp], units)
        assert any(x.startswith(f"| tt | 100 | {counted} / {counted} |") for x in lines)
        assert any(x.startswith("| real | tt_27c_3.30v |") for x in lines) is not bool(counted)


def test_an_incomplete_sweep_is_reported_without_stopping_the_other_units(tmp_path, monkeypatch):
    data = json.loads((SIM / "bias-gen/records/20261229-084701-0b8c5d8.json").read_text())["units"]
    uid, unit = next((k, u) for k, u in data.items() if u["experiment"] == "bias-gen-op" and u["measurements"])
    whole = unit["measurements"]
    partial = {k: v for k, v in whole.items() if k != "rrx_11"}
    nan = {**whole, "r100_3": float("nan")}
    meta = {k: unit[k] for k in ("group", "experiment", "point", "params")}
    (tmp_path / "units.json").write_text(json.dumps({name: {**meta, "inputs": {}, "includes": {}} for name in ("cut", "nan", "whole")}))
    scalars = {"cut": partial, "nan": nan, "whole": whole}
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "current_launch",
                        lambda group: ({"units": [{"id": name} for name in scalars]}, tmp_path))
    monkeypatch.setattr(campaign, "verified_scalars", lambda name, *_: name)
    monkeypatch.setattr(campaign.runner, "parse_measurements", lambda name: scalars[name])
    units = campaign.load_units()
    assert "rtrim_sweep" in units["whole"]
    for name in ("cut", "nan"):
        assert "rtrim_sweep" not in units[name] and "1 of 64" in units[name]["rtrim_sweep_error"]
    assert any("Incomplete reference sweep, cut:" in x for x in campaign.rtrim_lines([], units))


def test_an_ideal_twin_with_no_qualifying_code_still_stages_every_experiment():
    planned = campaign.plan({"ideal": {"tt": {"100": None, "10": 29}}})
    assert len(planned) == len(campaign.plan(None))
    over = {exp: params for group, _, exp, _, params in planned if group == "typ" and exp.startswith("tx-driver")}
    assert over["tx-driver-mlt3"] == {"code100": campaign.DEFAULT_AMPLITUDE_CODE, "code10": 0}
    assert over["tx-driver-10baset"] == {"code100": 0, "code10": 29}


def test_the_row_26_screen_reads_the_parked_sinks():
    """The archived crossing: at ff / 27 C / 3.63 V a parked 100BASE-TX sink passes the ceiling at 10BASE-T code 63."""
    record = SIM / "tx-line-driver/records/20261228-114001-a9447a7-row26-bank-sinks.json"
    unit = json.loads(record.read_text())["local_units"]["trim_real_ff_27c_3.63v"]
    units = {"u": {"point": unit["point"], "measurements": unit["per_code_vgd_min"],
                   "experiment": campaign.TRIM_BENCHES["real"], "trim": {}}}
    row = next(x for x in campaign.terminal_lines(units) if x.startswith("| ff | real |"))
    assert "| -6.0194 |" in row and "10: none" not in row


def test_every_bench_that_reads_rtrim_declares_it():
    """The standard runner takes parameters from the manifest alone; campaign staging would hide a missing one."""
    for spice in SIM.glob("bias*/testbench/*.spice"):
        text = spice.read_text()
        if "{vdd_val*(floor(rtrim" in text or "{rtrim}" in text:
            assert "rtrim" in json.loads((spice.parent / "tb.json").read_text())["params"], spice.name
    op = json.loads((SIM / "bias-gen-op/testbench/tb.json").read_text())
    assert not any("{rtrim}" in a for a in op["analyses"]), "a control-language vector, not the deck parameter"


@pytest.mark.parametrize("bias", ["real", "ideal"])
def test_both_traffic_benches_stage_the_committed_amplitude_pair(bias):
    codes = {bias: {"tt": {"100": 30, "10": 31}}}
    words = {exp: (p["code100"], p["code10"]) for _, _, exp, point, p in campaign.plan(codes)
             if exp == campaign.TRAFFIC["mlt3"][bias] or exp == campaign.TRAFFIC["10baset"][bias]
             if point.corner.name == "tt" and "code100" in p and (point.temp_c, point.vdd) == campaign.TYP[1:]}
    assert set(words.values()) == {(30, 31)} and len(words) == 2


def test_the_row_26_screen_and_the_reason_survive_an_ungraded_sweep(tmp_path, monkeypatch):
    record = json.loads((SIM / "bias-gen/records/20261229-084701-0b8c5d8.json").read_text())["units"]
    uid, unit = next((k, u) for k, u in record.items()
                     if u["experiment"] == "bias-tx-trim" and u["point"]["corner"] == "fs" and u["measurements"])
    meta = {k: unit[k] for k in ("group", "experiment", "point", "params")}
    (tmp_path / "units.json").write_text(json.dumps({uid: {**meta, "inputs": {}, "includes": {}}}))
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "current_launch", lambda group: ({"units": [{"id": uid}]}, tmp_path))
    monkeypatch.setattr(campaign, "verified_scalars", lambda *_: "")
    monkeypatch.setattr(campaign.runner, "parse_measurements",
                        lambda _: {**unit["measurements"], "ready100_max_error": 0.02})
    units = campaign.load_units()
    assert "trim" not in units[uid] and "ready100_max_error=0.02" in units[uid]["trim_error"]
    lines = campaign.row10_lines(lambda exp: [u for u in units.values() if u["experiment"] == exp], units)
    assert any("not graded" in x and "not ready" in x for x in lines)
    row = next(x for x in campaign.terminal_lines(units) if x.startswith("| fs | real |"))
    assert "calibration unverified" in row and "not run" not in row


@pytest.mark.parametrize("value", [0.0, -1e-15, float("nan")])
def test_a_failed_held_current_is_named_and_no_spread_is_drawn(value):
    point = {"corner": "tt", "corner_id": "tt_x", "temp_c": campaign.TYP[1], "vdd": campaign.TYP[2]}
    sweep = [2.0e-3 + 2.5e-5 * c for c in range(32)]
    cal = {"experiment": "bias-gen-op", "status": "pass", "point": point, "measurements": {"i100_m100": sweep[16]},
           "params": {"rtrim": 16},
           "rtrim_sweep": {"i100": sweep, "irx": [x / 48 for x in sweep], "monotonic": True, "code": 16, "i100_at_code": sweep[16]}}
    bad = {**cal, "point": {**point, "corner_id": "tt_bad", "temp_c": -40.0}, "measurements": {"i100_m100": value}}
    bad.pop("rtrim_sweep")
    text = "\n".join(campaign.rtrim_lines([cal, bad], {"op": cal}))
    assert "not a positive finite current at tt_bad" in text
    assert "iref100 spans" not in text and "1.149x" not in text


def test_the_start_up_bench_holds_reset_through_the_ramp_then_commits():
    deck = (SIM / "bias-gen-startup/testbench/bias_gen_startup.spice").read_text()
    bits = [x for x in deck.splitlines() if x.startswith("Vrt")]
    assert len(bits) == 5 and all("PWL(0 0 200u 0 200.000001u {vdd_val*(floor(rtrim" in x for x in bits)
    assert campaign.COMMIT_S == 200e-6


def test_startup_measures_both_signed_extrema_for_every_shunt():
    tb = testbench.load(SIM / "bias-gen-startup/testbench")
    # the gate behind its series resistor, not the driven port
    assert "let rt4_vgd = v(xb.rg4)-v(xb.rt4)" in tb.analyses
    assert "let rt4_vgs = v(xb.rg4)-v(xb.rt3)" in tb.analyses
    assert "let rt0_vsb = (0*time)-(0*time)" in tb.analyses
    assert tb.measure["transient_end"] == "vecmax(time)"
    for bit in range(5):
        for term in ("vgs", "vgd", "vgb", "vds", "vdb", "vsb"):
            for op in ("min", "max"):
                probe = f"rt{bit}_{term}"
                key = f"{probe}_{op}"
                assert f"meas tran {key} {op} {probe}" in tb.analyses
                assert tb.measure[key] == f"tran1.{key}"
    assert tb.checks["rt4_vgd_max"] == {"min": -6.0, "max": 6.0}
    assert tb.checks["rt0_vdb_min"] == {"min": -0.3, "max": 6.6}


def test_shunt_record_reports_voltage_misses_and_does_not_grade_short_transients():
    tb = testbench.load(SIM / "bias-gen-startup/testbench")
    measurements = dict.fromkeys(tb.checks, 0.0)
    measurements.update(transient_end=1.2e-3, rt4_vgd_max=6.0002, rt2_vdb_min=-0.301)
    unit = {"point": {"corner_id": "tt_high"}, "params": {"rtrim": 18},
            "status": "local", "measurements": measurements}
    lines = campaign.shunt_lines([unit])
    assert any("local debug" in line and "**FAIL**" in line and "`rt4_vgd_max` = +6.0002000 V" in line
               and "`rt2_vdb_min` = -0.3010000 V" in line for line in lines)

    measurements.update(rt4_vgd_max=3.630681, rt2_vdb_min=-0.001)
    assert "Complete voltage screens: 1. Within limits: 0 fleet, 1 local debug." in campaign.shunt_lines([unit])
    measurements["transient_end"] = 401e-6
    lines = campaign.shunt_lines([unit])
    assert any("ungraded, transient stopped" in line for line in lines)
    assert not any(line.startswith("| MNrt") for line in lines)


def test_a_sweep_off_the_selected_reference_supplies_no_code_and_no_count():
    point = campaign.typ_point()
    op = {"point": point.as_dict(), "experiment": "bias-gen-op", "status": "pass", **VERIFIED,
          "rtrim_sweep": {"monotonic": True, "code": 18}}
    meas = {f"c{m}_30_{s}": v for m, v in (("100", 1.0), ("10", 2.5)) for s in ("pos", "neg")}
    trim = {"point": point.as_dict(), "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 18}, **VERIFIED,
            "trim": {m: {"code": 30} for m in ("100", "10")}, "measurements": meas}
    units = {"op": op, f"bias-tx-trim_{point.corner_id}": trim}

    def results():
        rows = campaign.calibrated(units, campaign.codes_of(units))
        return [r["real"]["result"] for r in rows if (r["corner"], r["temp_c"], r["vdd"]) == campaign.TYP]

    assert results() == ["pass", "pass"]
    trim["params"]["rtrim"] = 0  # staged at reset while the selected reference is 18
    assert not campaign.codes_of(units).get("real") and results() == ["not run", "not run"]
    codes = {"real": {"tt": {"100": 30, "10": 30}}}
    rows = campaign.calibrated(units, codes)
    assert {r["real"]["result"] for r in rows} == {"diagnostic", "not run"}
    del units["op"]  # no reference calibration at all
    assert not campaign.codes_of(units).get("real")


@pytest.mark.parametrize("missing", ["100", "10"])
def test_a_board_without_both_codes_has_no_provisioned_peak_pass(missing):
    point = campaign.typ_point()
    op = {"point": point.as_dict(), "experiment": "bias-gen-op", "status": "pass", **VERIFIED,
          "rtrim_sweep": {"monotonic": True, "code": 18}}
    meas = {f"c{m}_30_{s}": v for m, v in (("100", 1.0), ("10", 2.5)) for s in ("pos", "neg")}
    trim = {"point": point.as_dict(), "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 18}, **VERIFIED,
            "trim": {m: {"code": None if m == missing else 30} for m in ("100", "10")}, "measurements": meas}
    units = {"op": op, f"bias-tx-trim_{point.corner_id}": trim}
    rows = {r["mode"]: r["real"] for r in campaign.calibrated(units, campaign.codes_of(units))
            if (r["corner"], r["temp_c"], r["vdd"]) == campaign.TYP}
    other = rows["10" if missing == "100" else "100"]
    assert rows[missing]["result"] == "FAIL"
    assert other["result"] == "diagnostic" and "provisioning failed" in other["why"] and "pos" in other


def test_every_start_up_recommit_has_its_own_excursion_screen():
    deck = (SIM / "bias-gen-startup/testbench/tb.json").read_text()
    end_of_run = max(end for *_, end in campaign.RECOMMITS)
    assert f"tran 0.1u {end_of_run}u" in deck
    for k, (at, _, mode, end) in enumerate(campaign.RECOMMITS):
        live = {"100": "a", "10": "c"}[mode]
        for name, op, x in (("rp", "max", live), ("rn", "min", live), ("vp", "max", "v(xb.vfb)")):
            assert f"meas tran {name}{k} {op} {x} from={at}u to={end - 1}u" in deck


def test_the_start_up_bench_recommits_up_and_down_in_both_modes():
    for mode in ("100", "10"):
        codes = [code for _, code, m, _ in campaign.RECOMMITS if m == mode]
        assert {(a, b) for a, b in zip(codes, codes[1:])} >= ({(31, 0)} if mode == "10" else {(31, 0), (0, 31)})
    # 10BASE-T is entered at the code committed from reset, so its first recommit is the upward one
    assert [c for _, c, m, _ in campaign.RECOMMITS if m == "10"] == [31, 0]


@pytest.mark.parametrize("bias", ["real", "ideal"])
@pytest.mark.parametrize("end", [32.96e-6, 26.0e-6, float("nan"), None])
def test_an_unfinished_trim_run_grades_nothing_and_clears_no_voltage(tmp_path, monkeypatch, bias, end):
    """Every scalar can be there while the run stopped inside the last VGD window."""
    record = json.loads((SIM / "bias-gen/records/20261229-084701-0b8c5d8.json").read_text())["units"]
    exp = campaign.TRIM_BENCHES[bias]
    uid, unit = next((k, u) for k, u in record.items()
                     if u["experiment"] == exp and u["point"]["corner"] == "fs" and u["measurements"])
    if end is not None and end >= campaign.stop_time_s(exp):
        pytest.skip("past this bench's requested end")
    meas = {**unit["measurements"], "vgd10_100p_c63": -6.1}
    meas.pop("transient_end")
    if end is not None:
        meas["transient_end"] = end
    meta = {k: unit[k] for k in ("group", "experiment", "point", "params")}
    (tmp_path / "units.json").write_text(json.dumps({uid: {**meta, "inputs": {}, "includes": {}}}))
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "current_launch", lambda group: ({"units": [{"id": uid}]}, tmp_path))
    monkeypatch.setattr(campaign, "verified_scalars", lambda *_: "")
    monkeypatch.setattr(campaign.runner, "parse_measurements", lambda _: meas)
    units = campaign.load_units()
    assert "trim" not in units[uid] and "requested end" in units[uid]["trim_error"]
    assert not campaign.codes_of(units)
    lines = campaign.terminal_lines(units)
    assert any(x.startswith(f"| fs | {bias} | incomplete |") for x in lines)
    assert any("Beyond the 6 V gate ceiling" in x and "sink 100p" in x for x in lines)


def test_an_excursion_in_an_incomplete_sweep_stays_visible_and_the_ceiling_is_inclusive():
    point = {"corner": "ff", "corner_id": "ff_x", "temp_c": 27.0, "vdd": 3.63}
    meas = {f"vgd{m}_{tag}_c{c}": -5.0 for m in ("100", "10") for tag in campaign.SINK_TAGS for c in range(64)}
    meas["vgd10_100p_c63"] = -6.019402
    del meas["vgd100_100p_c0"]
    unit = {"point": point, "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 5}, "measurements": meas}
    lines = campaign.terminal_lines({"u": unit})
    assert any(x.startswith("| ff | real | incomplete |") for x in lines)
    assert any("Beyond the 6 V gate ceiling" in x and "-6.019402 V at code 63" in x and "sink 100p" in x for x in lines)
    meas.update({"vgd100_100p_c0": -5.0, "vgd10_100p_c63": -6.0})
    row = next(x for x in campaign.terminal_lines({"u": unit}) if x.startswith("| ff | real |"))
    assert "100: none, 10: none" in row


def test_ideal_bias_row10_misses_are_listed():
    point = campaign.typ_point().as_dict()
    verdict = {"passed": False, "failures": ["largest step 2.00 % > 1.6 %"], "monotonic": True,
               "range_low_frac": 0.44, "range_high_frac": 0.44, "largest_step_frac": 0.02}
    unit = {"point": point, "experiment": campaign.TRIM_BENCHES["ideal"], "status": "pass",
            "pdk_stamp": "test-stamp", "expected_stamp": "test-stamp",
            "trim": {m: verdict for m in ("100", "10")}}
    lines = campaign.row10_lines(lambda exp: [unit] if exp == unit["experiment"] else [], {"u": unit})
    row = next(x for x in lines if x.startswith("| tt | 100 |"))
    assert "27 C / 3.3 V (largest step 2.00 % > 1.6 %)" in row and "| not run |" in row


@pytest.mark.parametrize("side, change", [
    ("op", {"pdk_stamp": None}), ("op", {"status": "local"}), ("op", {"reference_inputs": {}}),
    ("run", {"pdk_stamp": None}), ("run", {"pdk_stamp": "another-stamp"}),
    ("run", {"reference_inputs": dict.fromkeys(campaign.REFERENCE_NETLISTS, "other")}),
])
def test_an_unverified_calibration_leaves_every_real_bias_measurement_diagnostic(side, change):
    """Matching integers are not enough: row 10, the code export and held traffic all need provenance."""
    point = campaign.typ_point().as_dict()
    verdict = {"passed": True, "failures": [], "code": 30}
    op = {"point": point, "experiment": "bias-gen-op", "status": "pass", **VERIFIED,
          "rtrim_sweep": {"monotonic": True, "code": 18}}
    meas = {f"c{m}_30_{s}": v for m, v in (("100", 1.0), ("10", 2.5)) for s in ("pos", "neg")}
    trim = {"point": point, "experiment": "bias-tx-trim", "status": "pass", "params": {"rtrim": 18}, **VERIFIED,
            "trim": {"100": verdict, "10": verdict}, "measurements": meas}
    traffic = {"point": point, "experiment": "bias-tx-mlt3", "status": "pass", **VERIFIED,
               "params": {"code100": 30, "code10": 30, "rtrim": 18}, "measurements": {"ready": 1},
               "row9": {"passed": True, "failures": []}}
    codes = {"real": {"tt": {"100": 30, "10": 30}}}
    for unit in ((op,) if side == "op" else (trim, traffic)):
        unit.update(change)
    units = {"op": op, f"bias-tx-trim_{point['corner_id']}": trim, "traffic": traffic}

    references = campaign.verified_references(units)
    assert not campaign.counts_for_row10(trim, references)
    assert not campaign.codes_of(units)
    lines = campaign.traffic_lines(units, codes, campaign.traffic_reference_codes(units))
    assert "| mlt3 | tt | row9 | 0 / 0 | none |" in lines
    assert {r["real"]["result"] for r in campaign.calibrated(units, codes)} == {"diagnostic", "not run"}


def test_the_record_writes_its_trim_ranges_from_verified_units():
    """The range table is a separate reader of the calibration; it must take the same form."""
    point = campaign.typ_point().as_dict()
    verdict = {"passed": True, "failures": [], "monotonic": True, "code": 30, "range_low_frac": 0.44,
               "range_high_frac": 0.45, "largest_step_frac": 0.015}
    units = {"op": {"point": point, "experiment": "bias-gen-op", "group": "bias", "status": "pass", "measurements": {},
                    "rtrim_sweep": {"monotonic": True, "code": 18, "i100": [2.4e-3] * 32, "irx": [5e-5] * 32,
                                    "i100_at_code": 2.4e-3}, **VERIFIED},
             "trim": {"point": point, "experiment": "bias-tx-trim", "group": "trim", "status": "pass", "measurements": {},
                      "params": {"rtrim": 18}, "trim": {"100": verdict, "10": verdict}, **VERIFIED}}
    text = campaign.record_text("id", units, [], {}, {"short": "abc", "commit": "abc", "branch": "b", "dirty": False}, None)
    assert "| tt | 100 | 44.0 / 45.0 |" in text


def test_a_lost_shard_does_not_unstamp_the_units_of_the_others():
    ran = {"worker_environment": {"pdk": {"variant": "gf180mcuD", "stamp_sha256": "a"}}}
    report = {"environment": {"remote": {"shards": [{"unit_ids": ["u"], "remote": ran},
                                                    {"unit_ids": ["lost"], "remote": {}}]}}}
    assert campaign.unit_stamp(report, "u") == "a"
    assert campaign.unit_stamp(report, "lost") is None


def test_separate_builds_keep_the_plan_and_export_the_merged_calibration(tmp_path, monkeypatch):
    main, cal, rx = (tmp_path / name for name in ("main", "cal", "rx"))
    for build in (main, cal, rx):
        build.mkdir()
    monkeypatch.setattr(campaign, "BUILD", main)
    monkeypatch.setattr(campaign, "STAGE", main / "stage")
    monkeypatch.setattr(campaign, "current_launch", lambda group: ({}, tmp_path))
    observed = {"measurements": {"f100": 2.4e-3}, "status": "pass"}
    pending = {"measurements": {}, "status": "missing"}
    rejected = {**pending, "status": "fleet rejected: shard failed"}
    builds = {main: {"rx_ff": observed}, cal: {}, rx: {"rx_ff": rejected, "rx_ss": rejected}}
    for point in campaign.points():
        corner = point.corner.name
        if (point.temp_c, point.vdd) != campaign.TYP[1:]:
            continue
        fields = {"point": point.as_dict(), "status": "pass", "measurements": {"present": 1}, **VERIFIED}
        op = {**fields, "experiment": "bias-gen-op", "rtrim_sweep": {"monotonic": True, "code": 18}}
        builds[cal][f"bias-gen-op_{point.corner_id}"] = op
        trim = {**fields, "experiment": "bias-tx-trim", "params": {"rtrim": 18},
                "trim": {"100": {"code": 30}, "10": {"code": 30}}}
        builds[main][f"bias-tx-trim_{point.corner_id}"] = trim
    monkeypatch.setattr(campaign, "load_units", lambda: builds[campaign.BUILD])
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": VERIFIED["pdk_stamp"]}}
    (main / "bias.request.json").write_text(json.dumps({"models": models}))

    units, _ = campaign.merge_builds([cal, rx])
    assert units["rx_ff"] == observed
    assert units["rx_ss"] == rejected
    assert (campaign.BUILD, campaign.STAGE) == (main, main / "stage")
    del builds[main]["rx_ff"]
    builds[rx]["rx_ss"] = pending
    assert campaign.merge_builds([rx])[0]["rx_ss"] == pending

    for command in ("codes", "rcodes"):
        monkeypatch.setattr(sys, "argv", ["campaign.py", command, "--also", str(cal)])
        assert campaign.main() == 0
    codes = json.loads((main / "codes.json").read_text())
    rcodes = json.loads((main / "rcodes.json").read_text())
    traffic = [(point, params) for group, _, _, point, params in campaign.plan(codes, rcodes) if group == "traffic"]
    assert len(traffic) == 162
    assert all(params == {"code100": 30, "code10": 30, "rtrim": 18} for _, params in traffic)


def test_the_archived_split_campaign_restages_30_30_18_at_nominal(tmp_path, monkeypatch):
    original = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    # The record predates the shunt gate resistors. Relabel its bias netlist
    # digest to stand for an archive on the current DUT.
    archived = json.loads(original.read_text())["units"][f"bias-gen-op_{campaign.typ_point().corner_id}"][
        "reference_inputs"]["design/netlist/bias_gen.spice"]
    assert archived.startswith("04669181")
    archive = tmp_path / original.name
    archive.write_text(original.read_text().replace(
        archived, campaign.file_sha256(campaign.REPO / "design/netlist/bias_gen.spice")))

    stage_archive_models(tmp_path, archive)

    def archived_blob(repo_root, commit, name):
        assert commit == "7f809429baa848fc52227bbd4edff2290f8b8a1d"
        return (repo_root / name).read_bytes()

    # CI's shallow checkout need not contain the archive's commit.
    monkeypatch.setattr(campaign.report, "git_blob", archived_blob)
    units, _ = campaign.merge_builds([], archive)
    assert campaign.codes_of(units)["real"]["tt"] == {"100": 30, "10": 30}
    assert campaign.rtrim_codes(units)["tt"] == 18
    op = units[f"bias-gen-op_{campaign.typ_point().corner_id}"]
    assert set(op["bias_dc_inputs"]) == set(campaign.BIAS_DC_NETLISTS)
    assert op["params"]["rtrim"] == 0

    plan = {uid: {"group": group, "experiment": exp, "point": point.as_dict(),
                  "params": {**params, **({"speed_wait_ns": 2100} if group == "traffic" else {})},
                  "measurements": {}, "status": "missing"}
            for group, uid, exp, point, params in campaign.plan(None, campaign.rtrim_codes(units))
            if group in ("rx", "traffic")}
    campaign.merge_units(units, plan)
    expected_missing = [uid for uid in plan if units[uid]["group"] == "rx" and not units[uid]["measurements"]]
    assert len(expected_missing) == 21 and all(units[uid]["point"]["corner"] == "ss" for uid in expected_missing)
    text = campaign.record_text("id", units, [], campaign.codes_of(units),
                                {"commit": "0" * 40, "dirty": False, "branch": "b"}, None)
    assert "rx: 87 of 108 returned measurements" in text
    assert "| 10 → 100 | 2100 | 0 / 0 / 81 |" in text
    assert "| 100 → 10 | 2100 | 0 / 0 / 81 |" in text


def stage_archive_models(build: Path, archive: Path, stamp: str | None = None) -> None:
    """The campaign's expected PDK stamp: the archive's own unless given (CI has no PDK)."""
    stamp = stamp or json.loads(archive.read_text())["jobs"]["trim"]["worker_pdk"]["stamp_sha256"]
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": stamp}}
    (build / "bias.request.json").write_text(json.dumps({"models": models}))


def archived_counts(units: dict) -> dict[str, int]:
    references = campaign.verified_references(units)
    return {bias: sum(len(u["trim"]) for u in units.values()
                      if u["experiment"] == exp and "trim" in u and campaign.counts_for_row10(u, references))
            for bias, exp in campaign.TRIM_BENCHES.items()}


def test_a_changed_trim_fixture_drops_its_calibration_and_keeps_the_reference_sweep(tmp_path, monkeypatch):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    fixture = "sim/bias-tx-trim/testbench/bias_tx_trim.spice"
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    stage_archive_models(tmp_path, archive)
    # The archive's commit held another load than this checkout does.
    monkeypatch.setattr(campaign.report, "git_blob",
                        lambda root, _, name: (root / name).read_bytes() + (b"Xload 101\n" if name == fixture else b""))
    units, _ = campaign.merge_builds([], archive)
    assert "real" not in campaign.codes_of(units)
    assert campaign.codes_of(units)["ideal"]["tt"]
    assert campaign.rtrim_codes(units)["tt"] == 18 and len(campaign.verified_references(units)) == 9
    assert archived_counts(units) == {"real": 0, "ideal": 162}
    stale = units[f"bias-tx-trim_{campaign.typ_point().corner_id}"]
    assert stale["measurements"] == {} and fixture in stale["status"]


def test_a_changed_trim_limit_regrades_the_saved_sweeps(tmp_path, monkeypatch):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    record = json.loads(archive.read_text())
    uid = f"bias-tx-trim_{campaign.typ_point().corner_id}"
    record["units"][uid]["trim"]["100"]["code"] = 0  # not what the saved scalars grade to
    altered = tmp_path / "record.json"
    altered.write_text(json.dumps(record))
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    stage_archive_models(tmp_path, archive)
    monkeypatch.setattr(campaign.report, "git_blob", lambda root, _, name: (root / name).read_bytes())
    assert campaign.merge_builds([], altered)[0][uid]["trim"]["100"]["code"] == 0
    monkeypatch.setattr(campaign.report, "git_blob",
                        lambda root, _, name: (root / name).read_bytes() + (b" " if name == "sim/limits/tx_trim.json" else b""))
    units, _ = campaign.merge_builds([], altered)
    assert units[uid]["trim"]["100"]["code"] == 30
    assert archived_counts(units) == {"real": 162, "ideal": 162}


def test_archive_replay_rejects_only_the_corner_whose_sections_changed(tmp_path, monkeypatch):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    grid = campaign.points()
    monkeypatch.setattr(campaign, "points", lambda: [corners.PvtPoint(corners.sabotage([p.corner])[0], p.temp_c, p.vdd)
                        if p.corner.name == "ff" else p for p in grid])
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign.report, "git_blob", lambda root, _, name: (root / name).read_bytes())
    stage_archive_models(tmp_path, archive)

    units, _ = campaign.merge_builds([], archive)
    for uid, unit in units.items():
        if unit["point"]["corner"] == "ff":
            assert not unit["measurements"], uid
            assert "process sections" in unit["status"]
    assert archived_counts(units) == {"real": 144, "ideal": 144}
    assert set(campaign.rtrim_codes(units)) == {p.corner.name for p in grid} - {"ff"}
    assert all("ff" not in codes and len(codes) == 8 for codes in campaign.codes_of(units).values())
    with pytest.raises(SystemExit, match="calibration incomplete: 8"):
        campaign.reference_calibration(units, campaign.campaign_models())


@pytest.mark.parametrize(("key", "value"), [("temp_c", -40.0), ("vdd", 2.97)])
def test_archive_replay_rejects_an_operating_point_under_the_wrong_unit_id(tmp_path, monkeypatch, key, value):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    record = json.loads(archive.read_text())
    uid = "tx-driver-trim_ff_27c_3.30v"
    record["units"][uid]["point"][key] = value
    altered = tmp_path / "record.json"
    altered.write_text(json.dumps(record))
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign.report, "git_blob", lambda root, _, name: (root / name).read_bytes())
    stage_archive_models(tmp_path, archive)
    units, _ = campaign.merge_builds([], altered)
    assert not units[uid]["measurements"] and "temperature or supply" in units[uid]["status"]
    assert archived_counts(units) == {"real": 162, "ideal": 160}


def test_collect_preserves_an_exact_limit_crossing_and_withholds_a_rounded_regrade(tmp_path, monkeypatch):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    record = json.loads(archive.read_text())
    uid = "bias-tx-trim_tt_27c_3.30v"
    unit = record["units"][uid]
    m = {**unit["measurements"], "c100_33_pos": 1.055, "c100_34_pos": 1.071004}
    rounded = {name: float(f"{value:.5g}") for name, value in m.items()}
    assert campaign.grade_trim(rounded)["100"].passed

    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "collected")
    monkeypatch.setattr(campaign.report, "git_provenance", lambda _: {**record["git"], "short": "7f80942"})
    stage_archive_models(tmp_path, archive)
    stage = {k: unit[k] for k in ("group", "experiment", "point", "params")}
    (tmp_path / "units.json").write_text(json.dumps({uid: {**stage, "inputs": {}}}))
    local = tmp_path / f"local-{uid}"
    local.mkdir()
    (local / "report.json").write_text(json.dumps({"units": [{"id": uid}]}))
    monkeypatch.setattr(campaign, "verified_scalars", lambda *_: "\n".join(f"m_{k} = {v}" for k, v in m.items()))

    assert campaign.collect(None) == 0
    (saved_path,) = campaign.RECORDS.glob("*.json")
    saved = json.loads(saved_path.read_text())
    assert saved["units"][uid]["measurements"] == m
    assert saved["units"][uid]["requested_stop_s"] == campaign.stop_time_s(unit["experiment"])
    legacy = tmp_path / "legacy.json"
    unit["measurements"] = rounded  # Old records kept the original grade, with rounded scalars.
    legacy.write_text(json.dumps(record))
    monkeypatch.setattr(campaign.report, "git_blob",
                        lambda root, _, name: (root / name).read_bytes() + (b" " if name == "sim/limits/tx_trim.json" else b""))
    replayed = campaign.units_from_record(saved_path)[uid]
    assert not replayed["trim"]["100"]["passed"]
    assert replayed["trim"]["100"]["largest_step_frac"] == pytest.approx(0.016004)
    units = campaign.units_from_record(legacy)
    assert set(units[uid]["trim"]) == {"10"}
    assert units[uid]["trim"]["10"]["passed"]
    assert units[uid]["trim_precision_errors"] == {"100": "largest step"}
    for u in units.values():
        u["expected_stamp"] = unit["pdk_stamp"]
    assert campaign.codes_of(units)["real"]["tt"] == {"10": 30}
    assert archived_counts(units) == {"real": 161, "ideal": 162}
    text = campaign.record_text("id", units, [], {}, record["git"], None)
    assert "archived scalar precision cannot establish largest step" in text


@pytest.mark.parametrize("stamp", [None, "another-model-set"])
def test_one_unit_off_the_campaign_model_set_is_a_diagnostic(tmp_path, monkeypatch, stamp):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    record = json.loads(archive.read_text())
    uid = next(k for k, u in record["units"].items() if u["experiment"] == "tx-driver-trim"
               and (u["point"]["corner"], u["point"]["temp_c"], u["point"]["vdd"]) == ("ff", 27, 3.3))
    record["units"][uid]["pdk_stamp"] = stamp
    altered = tmp_path / "record.json"
    altered.write_text(json.dumps(record))
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    stage_archive_models(tmp_path, archive)
    monkeypatch.setattr(campaign.report, "git_blob", lambda root, _, name: (root / name).read_bytes())
    units, _ = campaign.merge_builds([], altered)
    assert "ff" not in campaign.codes_of(units)["ideal"]
    assert archived_counts(units) == {"real": 162, "ideal": 160}
    assert units[uid]["measurements"] and "trim" in units[uid]


def test_a_campaign_on_other_models_counts_nothing_from_a_record(tmp_path, monkeypatch):
    archive = SIM / "bias-gen/records/20261231-082830-7f80942.json"
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    stage_archive_models(tmp_path, archive, "another-model-set")
    monkeypatch.setattr(campaign.report, "git_blob", lambda root, _, name: (root / name).read_bytes())
    units, _ = campaign.merge_builds([], archive)
    assert campaign.codes_of(units) == {}
    assert archived_counts(units) == {"real": 0, "ideal": 0}


@pytest.mark.parametrize("blob", [None, b"changed since the archive"])
def test_reuse_refuses_an_unavailable_or_changed_archived_input(tmp_path, monkeypatch, blob):
    record = tmp_path / "record.json"
    record.write_text(json.dumps({"units": {"u": {}}, "git": {"commit": "a" * 40, "dirty": False}}))
    monkeypatch.setattr(campaign.report, "git_blob", lambda *_: blob)
    with pytest.raises(SystemExit, match="unavailable or has changed"):
        campaign.units_from_record(record)


def test_git_blob_returns_exact_bytes_or_none(tmp_path):
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false"]
    run = campaign.batch.subprocess.run
    run([*git, "init", "-q"], check=True)
    (tmp_path / "f").write_bytes(b"  body\n\n")
    run([*git, "add", "f"], check=True)
    run([*git, "commit", "-qm", "f"], check=True)
    assert campaign.report.git_blob(tmp_path, "HEAD", "f") == b"  body\n\n"
    assert campaign.report.git_blob(tmp_path, "HEAD", "absent") is None
