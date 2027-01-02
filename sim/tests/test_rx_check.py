"""The loaded RX check at the reset and provisioned reference codes (issue #155). No simulator."""

import hashlib
import json
import shutil
import sys
from collections import Counter
from dataclasses import replace
from importlib import import_module
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    imports.setitem(sys.modules, "recommit10_check", import_module("bias-gen.recommit10_check"))
    rx = import_module("bias-gen.rx_check")

#: The fleet workers' gf180mcuD model stamp. `calibration` refuses any other against the source record.
STAMP = "4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67"
JOB = "klt-sim-0123456789ab"
PROVISIONED = {"tt": 18, "ff": 4, "ss": 27, "fs": 18, "sf": 18, "res_ff": 4, "res_ss": 28, "mimcap_ff": 18, "mimcap_ss": 18}


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    stage = tmp_path_factory.mktemp("stage")
    digest, refs = rx.r10.calibration(STAMP)
    return stage, rx.build(campaign.pinned_pdk(), digest, refs, stage)


def test_the_plan_is_every_m81_point_at_both_codes_and_the_four_controls(plan):
    stage, units = plan
    assert Counter(u["group"] for u in units.values()) == {
        "reset-dc": 81, "reset-ramp": 81, "reset-term-m0": 81, "reset-term-m1": 81, "prov-ramp": 81, "ideal-dc": 4, "ideal-ramp": 4}
    assert {u["point"]["corner"]: u["params"]["rtrim"] for u in units.values() if u["group"] == "prov-ramp"} == PROVISIONED
    assert all(u["params"]["rtrim"] == 0 for u in units.values() if u["group"].startswith("reset-"))
    assert sorted(uid.split("_", 1)[1] for uid in units if uid.startswith("ideal-dc_")) == sorted(rx.TIMED_OUT)
    # A point's units are adjacent, so no fleet job is made of the long committed sweeps alone.
    assert list(units)[:5] == [f"{g}_tt_-40c_2.97v" for g in ("reset-dc", "reset-ramp", "reset-term-m0", "reset-term-m1", "prov-ramp")]
    assert rx.timeout_of(units["reset-dc_ss_27c_3.30v"]) == 420 and rx.timeout_of(units["prov-ramp_ss_27c_3.30v"]) == 900
    for uid, meta in units.items():
        path = stage / f"{uid}.spice"
        assert campaign.file_sha256(path) == meta["deck_sha256"]
        assert all(campaign.file_sha256(stage / name) == sha for name, sha in meta["includes"].items())
        assert campaign.deck_issue(path.read_text(), meta["point"]) is None


def test_each_variant_is_the_committed_bench_with_only_its_stated_change(plan):
    stage, units = plan
    committed = (SIM / rx.AC / "testbench" / "bias_rx_ac.spice").read_text().splitlines()
    assert units["reset-ramp_tt_27c_3.30v"]["fragment"] == "bias_rx_ac.spice"
    assert "Vd vd 0 0 ac 1" in committed
    assert (stage / "bias_rx_ac.spice").read_text().splitlines() == committed

    def control(uid):
        return [line.strip() for line in (stage / f"{uid}.spice").read_text().split(".control")[1].splitlines()]

    sweep, ramped = control("reset-dc_tt_27c_3.30v"), control("reset-ramp_tt_27c_3.30v")
    assert "dc Vd -0.5 0.5 0.001" in sweep and not any(line.startswith(("optran", "tran ")) for line in sweep)
    assert ramped.count(rx.SETTLED_OPTRAN) == 2 and ramped.index(rx.SETTLED_OPTRAN) < ramped.index("op")
    assert "tran 20n 200u" in ramped and not any(line.startswith(("dc ", "meas dc")) for line in ramped)
    # Keep the source at zero through AC. Reload it after the transient, even on fallback.
    at = ramped.index("alter @vd[pwl] = [ 0 -0.5 200u 0.5 ]")
    assert ramped[ramped.index("op"):at] == sweep[sweep.index("op"):sweep.index("dc Vd -0.5 0.5 0.001")]
    assert ramped[at + 1] == "tran 20n 200u"
    end = ramped.index("reset")
    assert ramped[end - 1].startswith("meas tran eq_cm ") and ramped[end:end + 3] == ["reset", rx.SETTLED_OPTRAN, "op"]
    assert "let m_vd_before_ac = op1.v(vd)" in ramped and "let m_vd_final_op = v(vd)" in ramped
    assert "let m_eq_out_cm_v = (v(eqp00)+v(eqn00))/2" in ramped
    def measured(lines, kind):
        return [line.split()[2] for line in lines if line.startswith(f"meas {kind} ")]

    assert measured(ramped, "tran") == measured(sweep, "dc") and len(measured(sweep, "dc")) == 11
    assert units["reset-ramp_tt_27c_3.30v"]["scalars"] == [
        *units["reset-dc_tt_27c_3.30v"]["scalars"][:-5], "ramp_end", *rx.RAMP_INPUTS, *rx.REAL_EXTRA]
    assert "let m_th_sp_in_v = tran1.th_sp_in_v" in ramped and "let m_irx_a = @m.xd00.xmbn.m0[id]" in sweep
    term = control("reset-term-m1_ss_-40c_2.97v")
    assert term.count("optran 1 1 1 100n 500u 0") == 1 and "let m_transient_end = vecmax(time)" in term
    assert ".param mode10=1" in (stage / "reset-term-m1_ss_-40c_2.97v.spice").read_text()
    # The ideal-current controls keep the solver's defaults in both forms.
    assert not any(line.startswith("optran") for uid in ("ideal-dc_ss_27c_2.97v", "ideal-ramp_ss_27c_2.97v") for line in control(uid))
    assert units["ideal-ramp_ss_27c_2.97v"]["fragment"] == "bias_rx_ac_ideal.spice"
    assert "rtrim" not in units["ideal-dc_ss_27c_2.97v"]["params"]


def test_the_archived_terminal_units_are_checked_on_the_fragment_they_ran_and_new_ones_on_the_bench(plan):
    """Issue #224: the original launch drove the boost selects at 1 V. Its
    receipts name that fragment; a new plan stages the corrected one."""
    stage, units = plan
    uid, name = "reset-term-m0_tt_27c_3.63v", "bias_rx_term.spice"
    committed = (SIM / rx.TERM / "testbench" / name).read_bytes()
    assert (stage / name).read_bytes() == committed and b"Vb1 b1 0 {vdd_val*code_b1}" in committed
    ran = json.loads(RECORD.read_text())["units"][uid]["includes"][name]
    assert hashlib.sha256(rx.original_term(committed)).hexdigest() == ran != units[uid]["includes"][name]
    with pytest.raises(SystemExit, match="boost selects"):
        rx.original_term(rx.original_term(committed))


def test_a_deck_of_another_variant_or_code_is_refused(plan):
    stage, units = plan
    uid = "prov-ramp_ss_27c_3.30v"
    deck = (stage / f"{uid}.spice").read_text()
    rx.check_deck(uid, units[uid], deck)
    for old, new in ((".param rtrim=27", ".param rtrim=0"), ("optran 1 1 1 100n 500u 0", "optran 1 1 1 100n 10u 0"),
                     ("  tran 20n 200u", "  dc Vd -0.5 0.5 0.001"), ("bias_rx_ac.spice", "bias_rx_ac_ramp.spice"),
                     ("  reset\n", ""), (rx.ALTER_RAMP, "")):
        assert old in deck
        with pytest.raises(ValueError, match="variant, fragment and reference code"):
            rx.check_deck(uid, units[uid], deck.replace(old, new))
    with pytest.raises(ValueError, match="variant, fragment and reference code"):
        rx.check_deck(uid, units["reset-dc_ss_27c_3.30v"], deck)


def scalar_text(meta, **over):
    values = {name: 1e-3 * (k + 1) for k, name in enumerate(meta["scalars"])}
    values.update({"ramp_end": 200e-6, "transient_end": 16608e-9, "vd_before_ac": 0, "vd_final_op": 0,
                   "vd_min": -0.5, "vd_max": 0.5} | over)
    return "".join(f"m_{name} = {values[name]:.10e}\n" for name in meta["scalars"] if values[name] is not None)


def test_scalars_need_a_finished_run_and_allow_only_an_unswitched_threshold(plan):
    _, units = plan
    ramp, term = units["reset-ramp_ss_-40c_2.97v"], units["reset-term-m0_ss_-40c_2.97v"]
    m = rx.scalars(ramp, scalar_text(ramp))
    assert list(m) == ramp["scalars"] and m["ramp_end"] == 200e-6
    # A slicer that never switches leaves its threshold unmeasured, and the unit still counts.
    m = rx.scalars(ramp, scalar_text(ramp, th_sn_in_v=None, eq_at_th_sn_v=None))
    assert m["th_sn_in_v"] is None and m["eq_at_th_sn_v"] is None and m["th_sp_in_v"] is not None
    with pytest.raises(ValueError, match="1 of .* missing or not finite \\(irx_a\\)"):
        rx.scalars(ramp, scalar_text(ramp, irx_a=None))
    with pytest.raises(ValueError, match="ramp stopped short"):
        rx.scalars(ramp, scalar_text(ramp, ramp_end=150e-6))
    for name in ("vd_before_ac", "vd_final_op"):
        with pytest.raises(ValueError, match="nonzero differential input"):
            rx.scalars(ramp, scalar_text(ramp, **{name: -0.5}))
    with pytest.raises(ValueError, match="ramp did not span"):
        rx.scalars(ramp, scalar_text(ramp, vd_max=0))
    with pytest.raises(ValueError, match="transient stopped short"):
        rx.scalars(term, scalar_text(term, transient_end=16e-6))
    assert rx.scalars(term, scalar_text(term))["transient_end"] == 16608e-9


def test_solver_counts_read_both_streams_or_say_unknown():
    log = ("Note: Starting dynamic gmin stepping\nWarning: Dynamic gmin stepping failed\nNote: Starting true gmin stepping\n"
           "Warning: True gmin stepping failed\nNote: Starting source stepping\nWarning: source stepping failed\n"
           "Note: Transient op started\nNote: Transient op finished successfully\n")
    assert rx.solver_counts({"stdout.bin": log, "stderr.bin": ""}) == {"stepping_failures": 3, "transient_ops": 1}
    assert rx.solver_counts({"stdout.bin": "Note: Dynamic gmin stepping completed\n", "stderr.bin": log + log})["transient_ops"] == 2
    assert rx.solver_counts({"stdout.bin": log, "stderr.bin": None}) == {"stepping_failures": None, "transient_ops": None}
    assert rx.solver_counts({}) == {"stepping_failures": None, "transient_ops": None}


def fleet(tmp_path, units, texts, logs, skip=()):
    """A collected fleet tree for ``units``: receipts, outputs, logs and the report."""
    pdk = {"variant": "gf180mcuD", "stamp_sha256": STAMP}
    rows = []
    for uid, meta in units.items():
        if uid in skip:
            rows.append({"id": uid, "status": "timeout", "exit_code": None, "timed_out": True, "outputs": ["scalars.txt"],
                         "deck_sha256": meta["deck_sha256"], "missing_outputs": ["scalars.txt"]})
            continue
        result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": ["scalars.txt"], "deck_sha256": meta["deck_sha256"],
                  "missing_outputs": [], "duration_s": 30.0}
        key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": ["scalars.txt"]}
        tree = tmp_path / "out" / uid
        tree.mkdir(parents=True)
        (tree / "scalars.txt").write_text(texts[uid])
        (tree / "stdout.bin").write_text(logs.get(uid, "Note: Dynamic gmin stepping completed\n"))
        (tree / "stderr.bin").write_text("")
        (tree / "unit.json").write_text(json.dumps({"key": key, "result": result, "worker_pdk": pdk, "output_sha256": {
            "scalars.txt": hashlib.sha256(texts[uid].encode()).hexdigest()}}))
        rows.append(result)
    remote = {"job_id": JOB, "worker_environment": {"pdk": pdk}}
    (tmp_path / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": rows}))
    if not (tmp_path / rx.REQUEST).exists():
        (tmp_path / rx.REQUEST).write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk}}))


@pytest.mark.parametrize("worker", [None, {"variant": "gf180mcuC", "stamp_sha256": STAMP}])
def test_receipt_must_match_even_with_a_correct_report(plan, tmp_path, monkeypatch, worker):
    stage, units = plan
    uid = "prov-ramp_ss_27c_2.97v"
    meta = units[uid]
    monkeypatch.setattr(rx, "BUILD", tmp_path)
    monkeypatch.setattr(rx, "STAGE", tmp_path / "stage")
    shutil.copytree(stage, rx.STAGE)
    fleet(tmp_path, {uid: meta}, {uid: scalar_text(meta)}, {})
    found = json.loads((tmp_path / "report.json").read_text())
    assert rx.read_unit(uid, meta, found, STAMP)["transient_ops"] == 0
    path = tmp_path / "out" / uid / "unit.json"
    receipt = json.loads(path.read_text())
    if worker is None:
        del receipt["worker_pdk"]
    else:
        receipt["worker_pdk"] = worker
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="receipt's worker"):
        rx.read_unit(uid, meta, found, STAMP)


def test_trace_checks_copied_includes_before_launch(plan, tmp_path, monkeypatch):
    stage, units = plan
    uid = "reset-dc_tt_27c_3.30v"
    monkeypatch.setattr(rx, "BUILD", tmp_path)
    monkeypatch.setattr(rx, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(rx.report, "git_provenance", lambda repo: {})
    monkeypatch.setattr(campaign, "followup_stamp", lambda path: STAMP)
    monkeypatch.setattr(rx, "expected_units", lambda stamp: (None, units, None))
    monkeypatch.setattr(rx.subprocess, "run", lambda *a, **kw: pytest.fail("launched ngspice"))
    (tmp_path / "units.json").write_text(json.dumps({uid: units[uid]}))
    rx.STAGE.mkdir()
    for name in (f"{uid}.spice", *units[uid]["includes"]):
        shutil.copy(stage / name, rx.STAGE / name)
    (rx.STAGE / "bias_rx_ac.spice").write_text("* changed after staging\n")
    with pytest.raises(SystemExit, match="include bias_rx_ac.spice"):
        rx.trace(uid)


def test_local_probe_reads_the_zero_input_op_and_ac_only(plan):
    stage, _ = plan
    deck = rx.probe_deck((stage / "prov-ramp_ss_27c_2.97v.spice").read_text())
    assert deck.count("  op\n") == 1 and rx.SETTLED_OPTRAN in deck
    assert "alter " not in deck and "tran1." not in deck and "  tran " not in deck
    assert deck.index("  op\n") < deck.index("print m_vd_before_ac") < deck.index("  ac lin ") < deck.index("print m_gain11_62m5mhz_db")
    assert deck.index("print m_i_tail_eq") < deck.index("  ac lin ")


def test_collect_counts_receipted_units_and_recheck_reproduces_the_record(tmp_path, monkeypatch):
    monkeypatch.setattr(rx, "BUILD", tmp_path)
    monkeypatch.setattr(rx, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(campaign, "points", lambda: [campaign.typ_point()])
    (tmp_path / "stage").mkdir()
    digest, refs = rx.r10.calibration(STAMP)
    units = rx.build(campaign.pinned_pdk(), digest, refs, tmp_path / "stage")
    assert list(units) == [f"{g}_tt_27c_3.30v" for g in rx.GROUPS[:5] + rx.GROUPS[5:]]
    (tmp_path / "units.json").write_text(json.dumps(units))
    real = {"irx_a": 40e-6, "i_tail_fol": 80e-6, "i_tail_eq": 164e-6, "i_tail_slicer": 80e-6, "v_fp": 1.8, "v_st": 0.4,
            "v_slicer_ns": 0.9, "vdsat_fol": 0.12, "vdsat_eq": 0.12, "vdsat_slicer": 0.12, "th_sp_in_v": 0.32, "th_sn_in_v": -0.32}
    texts = {uid: scalar_text(meta, **{k: v for k, v in real.items() if k in meta["scalars"]}) for uid, meta in units.items()}
    prov = "prov-ramp_tt_27c_3.30v"
    texts[prov] = scalar_text(units[prov], **(real | {"irx_a": 50e-6, "i_tail_eq": 110e-6, "v_st": 0.04}))
    texts["reset-dc_tt_27c_3.30v"] = scalar_text(units["reset-dc_tt_27c_3.30v"], **(real | {"th_sn_in_v": -0.4954}))
    swapped = "Warning: source stepping failed\nNote: Transient op started\nNote: Transient op finished successfully\n"
    fleet(tmp_path, units, texts, {"reset-dc_tt_27c_3.30v": 3 * swapped, "reset-term-m1_tt_27c_3.30v": swapped},
          skip=("ideal-ramp_tt_27c_3.30v",))
    monkeypatch.setattr(rx.report, "git_provenance", lambda repo: {"commit": "a" * 40, "short": "a" * 7, "dirty": False})
    path = tmp_path / "20270101-012345-aaaaaaa-rx-reset.md"
    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270101-012345-aaaaaaa", None, path))

    def publish(bundle, md, text, record):
        md.write_text(text)
        md.with_suffix(".json").write_text(json.dumps(record, default=str))

    monkeypatch.setattr(campaign, "publish_record", publish)
    assert rx.collect("a note") == 0
    text, archive = path.read_text(), path.with_suffix(".json")
    assert "**Units**: 6 of 7 verified" in text and "- **Note**: a note" in text and f"**Fleet jobs**: {JOB}." in text
    assert "| reset-dc | committed `bias-rx-ac`, code 0 | 1 | 1 | 0 | 1 | 0 |" in text
    assert "| reset-term-m1 | `bias-rx-term`, 10BASE-T, code 0 | 1 | 1 | 0 | 1 | 0 |" in text
    assert "| ideal-ramp | ideal-current ramp bench | 1 | 0 | 0 | 0 | 1 |" in text
    assert "500 us transient operating point (count, stepping failures): reset-term-m1_tt_27c_3.30v (1, 1)." in text
    # The committed sweep with substituted samples is shown beside the ramp and kept out of the comparison.
    assert "| sp threshold | real bias at code 0 | 0 | n/a | n/a |" in text
    assert "| tt_27c_3.30v | 3 | 3 | 0.32 / -0.4954 | 0.32 / -0.32 |" in text
    assert "| irx, µA | 40 (tt_27c_3.30v) | 40 | 40 (tt_27c_3.30v) |" in text
    # Each real-bias DC/AC unit carries the op bench's DC irx at its own point and code.
    source = json.loads(rx.r10.SOURCE.read_text())["units"]["bias-gen-op_tt_27c_3.30v"]["rtrim_sweep"]["irx"]
    kept = json.loads(path.with_suffix(".json").read_text())["units"]
    assert kept[prov]["irx_op_a"] == source[18] and kept["reset-ramp_tt_27c_3.30v"]["irx_op_a"] == source[0]
    assert "irx_op_a" not in kept["ideal-dc_tt_27c_3.30v"] and "irx_op_a" not in kept["reset-term-m0_tt_27c_3.30v"]
    assert f"| prov-ramp | all from DC stepping | 1 | {abs(50e-6 / source[18] - 1) * 1e6:.3g} | tt_27c_3.30v |" in text
    assert "| reset-ramp | at least one from a 500 us transient run | 0 | n/a | n/a |" in text
    assert "| equalizer tail / irx | 4.1 (tt_27c_3.30v) | 4.1 | 4.1 (tt_27c_3.30v) |" in text
    # Only the provisioned equalizer tail sits below its saturation voltage.
    rows = text.split("## Tail devices out of saturation")[1].split("\n## ")[0]
    assert rows.count("| tt_27c_3.30v |") == 1 and "| tt_27c_3.30v | 18 | equalizer | 0.04 | 0.12 | 110 | 2.2 |" in rows
    assert "### Reset code 0: 0 of 1 points" in rows and "### Provisioned code: 1 of 1 points\n\nBy supply: 1 at 3.30 V." in rows
    assert "| 27 | 7 | 1 | 2 |" in text
    assert "| tt_27c_3.30v | ideal current, ramp | not verified |" in text
    assert "- ideal-ramp_tt_27c_3.30v: rejected: ValueError:" in text
    saved = json.loads(archive.read_text())
    assert saved["units"][prov]["execution"]["job_id"] == JOB and "stdout.bin" in saved["units"][prov]["execution"]["streams"]
    assert rx.recheck(archive) == []

    def problems(change):
        again = json.loads(archive.read_text())
        change(again)
        other = tmp_path / "changed-rx-reset.json"
        other.write_text(json.dumps(again))
        other.with_suffix(".md").write_text(text)
        return rx.recheck(other)

    def moved(record):
        record["units"][prov]["measurements"]["irx_a"] = 49e-6

    def quieter(record):
        record["units"]["reset-dc_tt_27c_3.30v"]["transient_ops"] = 0

    def another_code(record):
        record["units"][prov]["params"]["rtrim"] = 0

    def another_log(record):
        record["units"][prov]["execution"]["streams"]["stdout.bin"] = swapped

    def another_current(record):
        record["units"][prov]["irx_op_a"] = 50e-6

    def counted(record):
        record["units"]["ideal-ramp_tt_27c_3.30v"].update(status="pass")

    assert problems(moved) == [f"{prov}: the archived scalars do not give the recorded measurements"]
    assert problems(quieter) == ["reset-dc_tt_27c_3.30v: the archived solver log does not give the recorded counts"]
    assert problems(another_code) == [f"{prov}: the recorded deck, includes or parameters are not the plan's"]
    assert problems(another_log) == [f"{prov}: an archived solver log does not match its collected digest"]
    for stream in campaign.STREAMS:
        assert "no solver log" in problems(lambda r, key=stream: r["units"][prov]["execution"]["streams"].pop(key))[0]
        assert "no usable archived receipt" in problems(
            lambda r, key=stream: r["units"][prov]["execution"]["collected_streams_sha256"].pop(key))[0]
    assert problems(another_current) == [f"{prov}: the op bench's irx is not the source record's"]
    assert problems(counted)[0].startswith("ideal-ramp_tt_27c_3.30v: no usable archived receipt")
    assert problems(lambda record: record.update(note="another note")) == ["the Markdown is not what the record's units give"]
    assert problems(lambda record: record["units"].pop(prov)) == ["the record's plan is not this check's"]
    # A unit that did not finish says so, with what its partial log held, and stays uncounted.
    tree = tmp_path / "out" / "ideal-ramp_tt_27c_3.30v"
    tree.mkdir()
    (tree / "stdout.bin").write_text(2 * swapped)
    (tree / "stderr.bin").write_text("")
    rx.collect("a note")
    assert "(collected partial log: 2 transient operating points, 2 stepping failures)" in path.read_text()
    assert "**Units**: 6 of 7 verified" in path.read_text()
    # A staged deck that is not the plan's cannot be counted, whatever its receipt says.
    deck = tmp_path / "stage" / f"{prov}.spice"
    deck.write_text(deck.read_text().replace(".param rtrim=18", ".param rtrim=17"))
    rx.collect()
    assert "**Units**: 5 of 7 verified" in path.read_text() and f"- {prov}: rejected: ValueError:" in path.read_text()


RECORD = SIM / "bias-gen" / "records" / "20270101-173554-f5c5fe0-rx-reset.json"
CAMPAIGN = SIM / "bias-gen" / "records" / "20270101-033940-702f662.json"
TRACE = SIM / "bias-gen" / "records" / "20270101-182605-1efbfda-rx-sweep-trace.json"
CORRECTION = RECORD.with_name("20270101-192421-f2a22f4-rx-zero-input.json")


def traced(substituted=(-0.4, 0.3), flipped=(-0.4,), final_op_fallback=True, drop_value_after=None, value_of=None):
    """A log and a written sweep of 11 samples: `sp` rises past +0.25 V, `sn` falls past -0.25 V, gain -1.4."""
    xs = [round(-0.5 + 0.1 * i, 1) for i in range(11)]
    fallback = ("Note: Starting dynamic gmin stepping\nWarning: Dynamic gmin stepping failed\nNote: Starting true gmin stepping\n"
                "Warning: True gmin stepping failed\nNote: Starting source stepping\nWarning: source stepping failed\n"
                "Note: Transient op started\nNote: Transient op finished successfully\n")
    rows, body = [], ""
    for x in xs:
        sp, sn, deq = (3.3 if x > 0.25 else 0.0), (3.3 if x < -0.25 else 0.0), -1.4 * x
        if x in substituted:
            deq += 0.06
            body += fallback
        if x in flipped:
            sn = 3.3 - sn
        rows.append(f" {x:.10e}  {sp:.10e}  {x:.10e}  {sn:.10e}  {x:.10e}  {deq:.10e} ")
        if x != drop_value_after:
            body += f" Reference value : {(value_of or {}).get(x, x): .5e}"
    log = ("Doing analysis at TEMP = 27.000000 and TNOM = 27.000000\n\n Reference value :  0.00000e+00\nNo. of Data Rows : 1\n"
           "Doing analysis at TEMP = 27.000000 and TNOM = 27.000000\n\n" + body + "\nNo. of Data Rows : 11\n"
           "th_sp_in_v          =  2.50000e-01\nDoing analysis at TEMP = 27.000000 and TNOM = 27.000000\n\n"
           + (fallback if final_op_fallback else "") + " Reference value :  0.00000e+00\nNo. of Data Rows : 1\nm_th_sp_in_v = 2.5e-01\n")
    return log, "\n".join(rows) + "\n"


def test_a_sweep_trace_ties_each_transient_op_to_its_sample_and_reads_the_sweep_without_it():
    trace = rx.sweep_trace(*traced(), 1.65)
    # The fallback of the operating point after the sweep is not a sweep sample's.
    assert (trace["samples"], trace["stepping_failures"], trace["substituted"], trace["flipped"]) == (11, 6, [-0.4, 0.3], [-0.4])
    every, solved = trace["readings"]["all"], trace["readings"]["dc_solved"]
    assert (every["sn_falls"], every["sp_rises"], solved["sn_falls"], solved["sp_rises"]) == (2, 1, 1, 1)
    assert every["th_sn_in_v"] == pytest.approx(-0.45) and solved["th_sn_in_v"] == pytest.approx(-0.25)
    assert every["th_sp_in_v"] == pytest.approx(0.25) and solved["th_sp_in_v"] == pytest.approx(0.30)
    assert every["eq_gain_dc"] == pytest.approx(-1.3) and solved["eq_gain_dc"] == pytest.approx(-1.4)
    clean = rx.sweep_trace(*traced(substituted=(), flipped=(), final_op_fallback=False), 1.65)
    assert clean["substituted"] == clean["flipped"] == [] and clean["readings"]["all"] == clean["readings"]["dc_solved"]
    # A substituted sample that keeps its neighbours' side is not counted as flipped; one at an end has no two neighbours.
    assert rx.sweep_trace(*traced(flipped=()), 1.65)["flipped"] == []
    ends = rx.sweep_trace(*traced(substituted=(-0.5, 0.3), flipped=(-0.5,)), 1.65)
    assert (ends["substituted_at_an_end"], ends["flipped"]) == (1, [])
    for broken, why in ((traced(drop_value_after=-0.4, substituted=(-0.4, -0.3)), "two transient"),
                        (traced(value_of={-0.4: -0.45}), "not tied to one sweep sample"),
                        (traced(drop_value_after=0.5, substituted=(0.5,)), "not tied to one sweep sample"),
                        (("no analysis here\n", traced()[1]), "not one swept analysis"),
                        ((traced()[0], ""), "not one swept analysis")):
        with pytest.raises(ValueError, match=why):
            rx.sweep_trace(*broken, 1.65)


def test_a_trace_record_is_refused_when_its_texts_do_not_give_its_readings():
    log, sweep = traced()
    trace = rx.sweep_trace(log, sweep, 1.65)
    found = {name: trace["readings"]["all"][name] for name in rx.TRACE_READINGS}
    record = {"record_id": "20270101-000000-abcdef0", "git": {"short": "abcdef0", "dirty": False}, "unit_id": "reset-dc_tt_27c_3.30v",
              "unit": {"deck_sha256": "d" * 64}, "ngspice": "ngspice-47", "duration_s": 12.0, "scalars": found, "trace": trace,
              "scalars_text": "".join(f"m_{name} = {value!r}\n" for name, value in found.items()), "log": log, "sweep": sweep,
              "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "sweep_sha256": hashlib.sha256(sweep.encode()).hexdigest()}
    assert rx.trace_issues(record) == []
    text = rx.trace_results(record)
    assert "not a fleet execution" in text and "replaced 2 samples" in text and "| `sn` threshold, V | -0.45000 | -0.25000 | -0.45000 |" in text
    moved = dict(record, scalars=dict(found, th_sn_in_v=-0.25), scalars_text=record["scalars_text"].replace(repr(found["th_sn_in_v"]), "-0.25"))
    assert rx.trace_issues(moved) == ["th_sn_in_v: every sample of the written sweep does not give the deck's scalar"]
    assert rx.trace_issues(dict(record, sweep=traced(flipped=())[1]))[0] == "the archived log and sweep do not give the recorded trace"
    assert rx.trace_issues(dict(record, log=log + " ")) == ["log_sha256 is not the archived text's"]
    assert rx.trace_issues({"log": log})[0].startswith("KeyError")


@pytest.fixture(scope="module")
def archive():
    units = json.loads(RECORD.read_text())["units"]
    return {group: {u["point"]["corner_id"]: u for u in units.values() if u["group"] == group and u["status"] == "pass"}
            for group in rx.GROUPS} | {"units": units}


def test_the_fleet_record_rechecks_and_counts_what_the_summary_says(archive):
    assert rx.recheck(RECORD) == []
    units, summary = archive["units"], RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    assert len(units) == 413 and sum(u["status"] == "pass" for u in units.values()) == 395
    assert "413 units planned, 395 verified" in summary and "(332 of 332)" in summary
    assert {group: len(archive[group]) for group in rx.GROUPS} == {
        "reset-dc": 63, "reset-ramp": 81, "reset-term-m0": 81, "reset-term-m1": 81, "prov-ramp": 81, "ideal-dc": 4, "ideal-ramp": 4}
    for group in rx.GROUPS:
        took = [u["execution"]["receipt"]["result"]["duration_s"] for u in archive[group].values()]
        assert f"| {len(took)} | {min(took):.1f} to {max(took):.1f} |" in summary
    # Every unit that did not verify is the committed sweep at 27 C, stopped at its bound.
    lost = [u for u in units.values() if u["status"] != "pass"]
    assert {(u["group"], u["point"]["temp_c"]) for u in lost} == {("reset-dc", 27.0)} and len(lost) == 18
    assert all("did not complete within 420s" in u["status"] and "collected partial log" in u["status"] for u in lost)
    assert Counter(u["point"]["corner"] for u in lost) == {
        "tt": 3, "ss": 3, "res_ss": 3, "mimcap_ff": 3, "mimcap_ss": 3, "res_ff": 2, "fs": 1}
    # So is every unit that needed a transient operating point.
    started = {uid: u for uid, u in units.items() if u["status"] == "pass" and u["transient_ops"]}
    assert {u["point"]["temp_c"] for u in started.values()} == {27.0}
    assert Counter(u["group"] for u in started.values()) == {
        "reset-ramp": 8, "prov-ramp": 3, "reset-term-m0": 3, "reset-term-m1": 3, "reset-dc": 1}
    assert "17 verified ramp and terminal units did" in summary and "The 11 ramp units among them" in summary
    jobs = {u["execution"]["job_id"] for u in units.values() if u["status"] == "pass"}
    assert len(jobs) == 11 and "ran as 11 fleet jobs on ngspice 47" in summary
    assert {u["execution"]["receipt"]["key"]["engine_version"] for u in units.values() if u["status"] == "pass"} == {"47"}


def test_the_ramp_matches_the_clean_sweeps_and_the_op_bench(archive):
    summary = RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    ramp, sweep = archive["reset-ramp"], archive["reset-dc"]
    pairs = [(sweep[p]["measurements"], ramp[p]["measurements"]) for p in sweep if not sweep[p]["transient_ops"] and not ramp[p]["transient_ops"]]
    worst = max(abs(a[key] - b[key]) for a, b in pairs for key in ("th_sp_in_v", "th_sn_in_v"))
    assert len(pairs) == 62 and f"{1e3 * worst:.3f} mV" == "0.327 mV" and "At the 62 points" in summary and "0.327 mV" in summary
    ideal = max(abs(archive["ideal-dc"][p]["measurements"][key] - archive["ideal-ramp"][p]["measurements"][key])
                for p in rx.TIMED_OUT for key in ("th_sp_in_v", "th_sn_in_v"))
    assert f"{1e3 * ideal:.3f} mV" == "0.177 mV" and "0.177 mV" in summary
    clean = max(abs(a["th_sp_in_v"] + a["th_sn_in_v"]) for a, _ in pairs)
    lopsided = max(abs(u["measurements"]["th_sp_in_v"] + u["measurements"]["th_sn_in_v"]) for g in ("reset-ramp", "prov-ramp") for u in archive[g].values())
    assert f"{1e6 * clean:.1f} µV" == "2.1 µV" and f"{1e3 * lopsided:.2f} mV" == "0.65 mV" and "2.1 µV" in summary and "0.65 mV" in summary
    # The one verified sweep with substituted samples reads a lopsided pair.
    swapped = [u for u in sweep.values() if u["transient_ops"]]
    assert [(u["point"]["corner_id"], u["transient_ops"]) for u in swapped] == [("res_ff_27c_3.63v", 29)]
    m, r = swapped[0]["measurements"], ramp["res_ff_27c_3.63v"]["measurements"]
    assert [f"{v:+.4f}" for v in (m["th_sp_in_v"], m["th_sn_in_v"], r["th_sp_in_v"], r["th_sn_in_v"])] == ["+0.3206", "-0.3235", "+0.3207", "-0.3205"]
    assert "It reads +0.3206 V and\n  −0.3235 V. The ramp reads +0.3207 V and −0.3205 V there." in summary
    # irx against the op bench's DC sweep, by how the deck started.
    off = {kind: max(abs(u["measurements"]["irx_a"] / u["irx_op_a"] - 1) for g in ("reset-ramp", "prov-ramp") for u in archive[g].values()
                     if bool(u["transient_ops"]) == kind) for kind in (False, True)}
    assert f"{1e6 * off[False]:.2f}" == "0.13" and f"{1e6 * off[True]:.1f}" == "17.4"
    assert "within 17.4 ppm" in summary and "are within 0.13 ppm" in summary
    assert all(u["irx_op_a"] for g in ("reset-ramp", "prov-ramp", "reset-dc") for u in archive[g].values())


def test_the_original_summary_tables_are_the_original_archived_measurements(archive):
    # Preserve historical replay. The corrected ranges and control gap are tested separately below.
    summary = RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    reset, prov = archive["reset-ramp"], archive["prov-ramp"]

    def span(group, key, scale=1.0):
        values = [scale * u["measurements"][key] for u in group.values()]
        return f"{min(values):.4g}", f"{max(values):.4g}"

    assert span(reset, "irx_a", 1e6) == ("31.02", "47.33") and span(prov, "irx_a", 1e6) == ("49.18", "50.52")
    assert "`irx` is 31.02 to 47.33 µA\n  there against 49.18 to 50.52 µA provisioned" in summary
    for key, scale, low, high in (("i_tail_fol", 1e6, "63.93", "99.26"), ("i_tail_eq", 1e6, "104.6", "194.9"),
                                  ("i_tail_slicer", 1e6, "61.67", "95.95"), ("eq_out_cm_v", 1, "1.887", "2.912"),
                                  ("gain00_1mhz_db", 1, "2.305", "3.732"), ("gain11_62m5mhz_db", 1, "12.79", "15.63"),
                                  ("th_sp_in_v", 1, "0.3086", "0.3497"), ("th_sn_in_v", 1, "-0.3495", "-0.3083")):
        assert span(reset, key, scale) == (low, high)
        assert f" {low.replace('-', '−')} (" in summary.replace("+", "") and f" {high.replace('-', '−')} (" in summary.replace("+", "")
    assert span(prov, "eq_out_cm_v") == ("1.508", "2.487") and "1.508 to 2.487 V provisioned and 1.887 to 2.912 V at code 0" in summary
    # Both slicers switch at every point at both codes.
    assert all(u["measurements"][key] is not None for g in (reset, prov) for u in g.values() for key in ("th_sp_in_v", "th_sn_in_v"))
    ratio = sorted(reset[p]["measurements"]["irx_a"] / prov[p]["measurements"]["irx_a"] for p in reset)
    assert (f"{ratio[0]:.3f}", f"{ratio[-1]:.3f}") == ("0.619", "0.947") and "0.619 to 0.947" in summary
    nominal = {c: f"{1e6 * reset[f'{c}_27c_3.30v']['measurements']['irx_a']:.2f}" for c in ("ss", "tt", "ff")}
    assert nominal == {"ss": "31.53", "tt": "37.66", "ff": "46.99"}
    assert "31.53 µA\n  at `ss`, 37.66 µA at `tt` and 46.99 µA at `ff`" in summary
    for mode, low, typ, high in (("0", "2.426", "2.756", "3.087"), ("1", "1.540", "1.870", "2.203")):
        pins = [u["measurements"]["rxp_min"] for u in archive[f"reset-term-m{mode}"].values()]
        assert (f"{min(pins):.3f}", f"{archive[f'reset-term-m{mode}']['tt_27c_3.30v']['measurements']['rxp_min']:.3f}", f"{max(pins):.3f}") == (low, typ, high)
        assert f"lowest RXP pin, V | {low} | {typ} | {high} |" in summary
        assert min(u["measurements"]["st_min"] for u in archive[f"reset-term-m{mode}"].values()) > 0
    assert "| 100BASE-TX: equalizer tail node minimum, V | 0.0633 (`ss` / −40 °C / 2.97 V) | 0.3704 | 0.9190 (" in summary
    assert "| 10BASE-T: equalizer tail node minimum, V | 0.0689 (`ss` / −40 °C / 2.97 V) | 0.3771 | 0.6791 (" in summary
    assert f"{archive['reset-term-m0']['ss_-40c_2.97v']['measurements']['st_min']:.4f}" == "0.0633"
    assert f"{archive['reset-term-m1']['ss_-40c_2.97v']['measurements']['st_min']:.4f}" == "0.0689"
    # The four points that timed out in the campaign: provisioned ramp beside the committed ideal-current sweep.
    names = {"ss_27c_2.97v": "`ss` / 27 °C / 2.97 V", "ss_27c_3.30v": "`ss` / 27 °C / 3.30 V",
             "ss_27c_3.63v": "`ss` / 27 °C / 3.63 V", "tt_27c_3.30v": "`tt` / 27 °C / 3.30 V"}
    def signed(v):
        return f"{v:+.4f}".replace("-", "−")

    for pvt, name in names.items():
        u, m = prov[pvt], prov[pvt]["measurements"]
        tails = " / ".join(f"{1e6 * m[k]:.4g}" if 1e6 * m[k] >= 100 else f"{1e6 * m[k]:.2f}" for k in ("i_tail_fol", "i_tail_eq", "i_tail_slicer"))
        assert (f"| {name} | code {u['params']['rtrim']} | {1e6 * m['irx_a']:.2f} | {tails} | {m['v_st']:.4f} | {m['eq_out_cm_v']:.3f} | "
                f"{m['gain11_62m5mhz_db']:.2f} | {signed(m['th_sp_in_v'])} / {signed(m['th_sn_in_v'])} |") in summary
        i = archive["ideal-dc"][pvt]["measurements"]
        assert (f"| | ideal current | — | — | {i['v_st']:.4f} | {i['eq_out_cm_v']:.3f} | {i['gain11_62m5mhz_db']:.2f} | "
                f"{signed(i['th_sp_in_v'])} / {signed(i['th_sn_in_v'])} |").replace("| -", "| −") in summary
    low, ideal = prov["ss_27c_2.97v"]["measurements"], archive["ideal-dc"]["ss_27c_2.97v"]["measurements"]
    assert f"{ideal['gain11_62m5mhz_db'] - low['gain11_62m5mhz_db']:.2f} dB below the control" == "1.93 dB below the control"
    assert f"{1e3 * (low['th_sp_in_v'] - ideal['th_sp_in_v']):.1f} mV further out" == "18.4 mV further out"
    assert "1.93 dB below the control\nand the thresholds are 18.4 mV further out" in summary and f"{4.1 * 1e6 * low['irx_a']:.0f}" == "203"


def test_the_equalizer_tail_is_headroom_limited_where_the_summary_says(archive):
    summary = RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    reset, prov = archive["reset-ramp"], archive["prov-ramp"]

    def out(group):
        return {p: u for p, u in group.items() if u["measurements"]["v_st"] < u["measurements"]["vdsat_eq"]}

    assert Counter(u["point"]["vdd"] for u in out(prov).values()) == {2.97: 18, 3.3: 3}
    assert Counter(u["point"]["corner"] for u in out(prov).values()) == {"ss": 6, "tt": 3, "sf": 3, "res_ss": 3, "mimcap_ff": 3, "mimcap_ss": 3}
    assert sorted(out(reset)) == ["sf_-40c_2.97v", "sf_27c_2.97v", "ss_-40c_2.97v", "ss_27c_2.97v"]
    assert "21 of the 81 provisioned\n  points and at 4 of the 81 at code 0" in summary
    assert "18 of the 27 points at\n2.97 V, 3 of the 27 at 3.30 V and none at 3.63 V" in summary
    def share(u):
        return u["measurements"]["i_tail_eq"] / u["measurements"]["irx_a"]

    low = sorted(share(u) for u in out(prov).values())
    held = sorted(share(u) for p, u in prov.items() if p not in out(prov))
    assert (f"{low[0]:.2f}", f"{low[-1]:.2f}", len(held), f"{held[0]:.2f}", f"{held[-1]:.2f}") == ("2.12", "3.86", 60, "3.76", "4.14")
    assert "runs from 2.12 to 3.86" in summary and "3.76 to 4.14 × `irx` at\nthe 60 provisioned points in saturation" in summary
    # Only the equalizer tail leaves saturation, at either code.
    for group in (reset, prov):
        assert all(u["measurements"]["v_fp"] > u["measurements"]["vdsat_fol"] and u["measurements"]["v_slicer_ns"] > u["measurements"]["vdsat_slicer"]
                   for u in group.values())
    assert f"{min(u['measurements']['v_slicer_ns'] - u['measurements']['vdsat_slicer'] for u in prov.values()):.3f}" == "0.128"
    assert f"{min(u['measurements']['v_fp'] - u['measurements']['vdsat_fol'] for u in prov.values()):.3f}" == "1.094"
    # ss / -40 C / 2.97 V: the reference moves and the equalizer tail does not.
    a, b = reset["ss_-40c_2.97v"]["measurements"], prov["ss_-40c_2.97v"]["measurements"]
    assert min(prov, key=lambda p: prov[p]["measurements"]["i_tail_eq"]) == "ss_-40c_2.97v" and prov["ss_-40c_2.97v"]["params"]["rtrim"] == 27
    assert (f"{1e6 * a['irx_a']:.2f}", f"{1e6 * b['irx_a']:.2f}", f"{100 * (b['irx_a'] / a['irx_a'] - 1):.1f}") == ("31.19", "49.18", "57.7")
    assert (f"{1e6 * a['i_tail_eq']:.2f}", f"{1e6 * b['i_tail_eq']:.2f}", f"{100 * (b['i_tail_eq'] / a['i_tail_eq'] - 1):.2f}") == ("104.65", "104.39", "-0.25")
    assert "rises 57.7 % (31.19 to 49.18 µA) and the equalizer tail current changes by\n  −0.25 % (104.65 to 104.39 µA)" in summary
    stack = (b["vgs_fol"], b["v_fp"], b["vgs_eq"], b["v_esp"], b["v_esp"] - b["v_st"], b["v_st"], b["vdsat_eq"])
    assert [f"{v:.3f}" for v in stack] == ["1.560", "1.410", "1.042", "0.368", "0.329", "0.039", "0.109"]
    assert f"{1e3 * (b['vdsat_eq'] - b['v_st']):.0f} mV below" == "71 mV below" and "71 mV below" in summary
    assert f"{(b['v_esp'] - b['v_st']) * 4.1 * b['irx_a'] / b['i_tail_eq']:.2f}" == "0.64" and f"{4.1 * 1e6 * b['irx_a']:.0f}" == "202"
    assert "the\nfull 202 µA would need about 0.64 V across the source resistors" in summary
    typ = prov["tt_27c_3.30v"]["measurements"]
    assert (f"{1e3 * b['gm_eq']:.3f}", f"{1e3 * typ['gm_eq']:.3f}", f"{b['gain11_62m5mhz_db']:.2f}", f"{typ['gain11_62m5mhz_db']:.2f}") == (
        "0.883", "1.231", "14.23", "15.06")
    assert (f"{b['th_sp_in_v']:.3f}", f"{typ['th_sp_in_v']:.3f}") == ("0.333", "0.315")
    assert "63.9 to 100.2 µA and 61.7 to\n  97.1 µA" in summary
    assert [f"{1e6 * v:.1f}" for v in (a["i_tail_fol"], b["i_tail_fol"], a["i_tail_slicer"], b["i_tail_slicer"])] == ["63.9", "100.2", "61.7", "97.1"]


def test_the_summary_reads_the_campaign_record_as_it_stands(archive):
    summary = RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    campaign_units = json.loads(CAMPAIGN.read_text())["units"]
    timed_out = {uid for uid, unit in campaign_units.items() if uid.startswith("bias-rx-ac_") and "timed out" in unit["status"]}
    assert timed_out == {f"bias-rx-ac_{pvt}" for pvt in rx.TIMED_OUT}
    # The code 0 DC/AC unit at tt: two sweep-derived readings differ from the ramp, and nothing else does.
    old, new = campaign_units["bias-rx-ac-reset_tt_27c_3.30v"]["measurements"], archive["reset-ramp"]["tt_27c_3.30v"]["measurements"]
    shared = [k for k in old if k in new]
    moved = {k for k in shared if abs(old[k] - new[k]) > 1e-3 * max(abs(old[k]), abs(new[k])) and abs(old[k] - new[k]) > 1e-6}
    assert len(shared) == 94 and moved == {"th_sn_in_v", "eq_at_th_sn_v", "eq_gain_dc"}
    rest = [k for k in shared if k not in moved]
    assert len(rest) == 91 and all(abs(old[k] - new[k]) < (3e-7 if k in ("sp_low_v", "sn_low_v") else 5e-4 * abs(new[k])) for k in rest)
    assert "The other 91 scalars" in summary and "within 0.05 %" in summary and "within 0.3 µV" in summary
    assert (f"{old['eq_at_th_sn_v']:.3f}", f"{new['eq_at_th_sn_v']:.3f}") == ("0.663", "0.460") and "from 0.663 V there to 0.460 V here" in summary
    assert (f"{old['th_sp_in_v']:+.4f}", f"{old['th_sn_in_v']:+.4f}", f"{new['th_sp_in_v']:+.4f}", f"{new['th_sn_in_v']:+.4f}") == (
        "+0.3228", "-0.4954", "+0.3229", "-0.3226")
    assert (f"{old['eq_gain_dc']:.3f}", f"{new['eq_gain_dc']:.3f}") == ("-1.314", "-1.425")
    assert "+0.3228 V and −0.4954 V" in summary and "+0.3229 V and −0.3226 V" in summary and "−1.314" in summary and "−1.425" in summary
    stopped = archive["units"]["reset-dc_tt_27c_3.30v"]["status"]
    assert "timed out" in stopped and "collected partial log: 57 transient operating points" in stopped
    # Provisioned terminal benches of the campaign: the pin minimum is the launch's.
    pairs = [(u, archive[f"reset-term-m{u['params']['mode10']}"][u["point"]["corner_id"]]) for u in campaign_units.values()
             if u["experiment"] == "bias-rx-term" and u.get("measurements") and u["params"].get("rtrim")]
    assert len(pairs) == 38 and {u["point"]["corner"] for u, _ in pairs} == {"ff", "ss", "tt"}
    assert max(abs(u["measurements"]["rxp_min"] - mine["measurements"]["rxp_min"]) for u, mine in pairs) < 1.6e-3
    # The provisioned and ideal-current units at ss / -40 C / 2.97 V that the risk paragraph quotes.
    ideal = campaign_units["bias-rx-ac-ideal_ss_-40c_2.97v"]["measurements"]
    assert (f"{ideal['gain11_62m5mhz_db']:.2f}", f"{ideal['v_st']:.3f}") == ("16.08", "-0.297") and "16.08 dB, with its tail node at −0.297 V" in summary
    m0, m1 = (campaign_units[f"bias-rx-term-m{mode}_ss_-40c_2.97v"] for mode in ("0", "1"))
    assert m0["params"]["rtrim"] == m1["params"]["rtrim"] == 27 and m0["status"] == m1["status"] == "pass"
    spans = [f"{1e3 * m['measurements'][k]:.1f}" for m in (m0, m1) for k in ("st_min", "st_max")]
    assert spans == ["20.7", "74.0", "17.1", "84.0"] and "20.7 to 74.0 mV" in summary and "17.1 to 84.0 mV" in summary


def test_the_sweep_trace_reproduces_and_gives_the_campaign_readings_the_summary_supersedes(archive):
    record, summary = json.loads(TRACE.read_text()), RECORD.with_name(RECORD.stem + "-summary.md").read_text()
    assert rx.trace_issues(record) == [] and rx.trace_results(record) == TRACE.with_suffix(".md").read_text()
    # One clean-tree run of the deck the fleet was sent for that unit, which the fleet record lists as timed out.
    mine = archive["units"]["reset-dc_tt_27c_3.30v"]
    assert record["unit_id"] == "reset-dc_tt_27c_3.30v" and not record["git"]["dirty"] and "timed out" in mine["status"]
    assert all(record["unit"][key] == mine[key] for key in ("deck_sha256", "includes", "params", "point", "experiment"))
    assert TRACE.name in summary and "It is not a fleet execution and it counts no unit" in summary
    assert f"{record['duration_s']:.0f}" == "1509" and "It ran for 1509 s on a shared host" in summary
    # Over every sample it reads what the campaign record holds for the same bench, point and code.
    old = json.loads(CAMPAIGN.read_text())["units"]["bias-rx-ac-reset_tt_27c_3.30v"]["measurements"]
    assert {name: record["scalars"][name] for name in rx.TRACE_READINGS} == {name: old[name] for name in rx.TRACE_READINGS}
    trace = record["trace"]
    every, solved = trace["readings"]["all"], trace["readings"]["dc_solved"]
    counts = (trace["samples"], len(trace["substituted"]), len(trace["flipped"]), trace["substituted_at_an_end"])
    assert counts == (1001, 173, 39, 0) and trace["level_v"] == 1.65
    assert "replaced 173 of the 1001 samples" in summary and "39 of them read a slicer output" in summary and "Over the 828 samples" in summary
    assert (every["sp_rises"], every["sn_falls"], solved["sp_rises"], solved["sn_falls"]) == (14, 10, 1, 1)
    assert (f"{every['th_sn_in_v']:+.4f}", f"{solved['th_sp_in_v']:+.4f}", f"{solved['th_sn_in_v']:+.4f}") == ("-0.4954", "+0.3228", "-0.3228")
    assert (f"{every['eq_gain_dc']:.3f}", f"{solved['eq_gain_dc']:.3f}") == ("-1.314", "-1.425")
    assert "at +0.3228 V and −0.3228 V, and the gain is −1.425 V/V" in summary
    # The first flipped sample, and the two the gain is read from.
    rows = {round(float(line.split()[0]), 6): [float(x) for x in line.split()] for line in record["sweep"].splitlines()}
    gone = set(trace["substituted"])
    assert trace["flipped"][0] == -0.495 and -0.496 not in gone and {0.3, -0.3} <= gone
    assert (f"{rows[-0.495][3]:.3f}", f"{rows[-0.496][3]:.3f}") == ("0.789", "3.173") and "reads 0.789 V" in summary and "reads 3.173 V" in summary
    for x in (0.3, -0.3):
        below, above = max(v for v in rows if v < x and v not in gone), min(v for v in rows if v > x and v not in gone)
        line = rows[below][5] + (rows[above][5] - rows[below][5]) * (x - below) / (above - below)
        assert f"{1e3 * abs(rows[x][5] - line):.0f}" == "33"
    assert "Each is 33 mV off the line through its neighbours" in summary


def test_ramps_only_collect_and_recheck_never_substitute_an_old_ramp(tmp_path, monkeypatch, archive):
    monkeypatch.setattr(rx, "BUILD", tmp_path)
    monkeypatch.setattr(rx, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    snapshot = campaign.read_json(rx.r10.SOURCE)["extra_builds"][0]["worker_pdk"]["stamp_text"]
    pdk = replace(campaign.pinned_pdk(), sources_snapshot=snapshot)
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda _: pdk)
    rx.stage(ramps_only=True)
    ramps = campaign.read_json(tmp_path / "units.json")
    request = campaign.read_json(tmp_path / rx.REQUEST)
    assert rx.batch.request_identity(tmp_path / rx.REQUEST) == campaign.read_json(CORRECTION)["fleet_request_sha256"]
    assert len(ramps) == len(request["decks"]) == 166
    assert {d["id"] for d in request["decks"]} == {uid for uid, u in archive["units"].items() if u["variant"] == "ramp"}

    bad = "prov-ramp_ss_27c_2.97v"
    texts = {uid: scalar_text(meta) for uid, meta in ramps.items()}
    texts[bad] = scalar_text(ramps[bad], vd_before_ac=-0.5)
    fleet(tmp_path, ramps, texts, {bad: "Note: Transient op started\n"})
    assert rx.collect() == 0
    path, = campaign.RECORDS.glob("*-rx-reset.json")
    record = campaign.read_json(path)
    assert record["carried_sha256"] == campaign.file_sha256(RECORD)
    assert record["units"].keys() == ramps.keys()
    assert "nonzero differential input" in record["units"][bad]["status"]
    # Carry 247 unchanged units, including 18 timeouts, and count only 165 new ramps.
    text = path.with_suffix(".md").read_text()
    assert "**Units**: 394 of 413 verified" in text
    # The carried terminal units are named as 1 V drive, in the head and in their own rows (issue #224).
    assert "**The 162 carried terminal units are historical**" in text and "at 1 V, not AVDD (issue #224)" in text
    assert sum("high boost selects at 1 V (historical)" in line for line in text.splitlines() if line.startswith("| reset-term-m")) == 2
    assert text.count("high boost selects at 1 V (historical)") == 2
    assert rx.recheck(path) == []

    record["units"][bad] = archive["units"][bad]
    path.write_text(json.dumps(record))
    assert rx.recheck(path) == [f"{bad}: the recorded deck, includes or parameters are not the plan's"]


def test_partial_ramp_replacement_cannot_carry_an_old_ramp(plan):
    _, expected = plan
    prior = json.loads(RECORD.read_text())
    ramps = {uid: u for uid, u in expected.items() if u["variant"] == "ramp"}
    record = {"carried_sha256": campaign.file_sha256(RECORD), "units": ramps,
              "pdk_variant": campaign.PDK_VARIANT, "stamp_sha256": STAMP}
    complete = rx.complete_record(record, expected)["units"]
    assert len(ramps) == 166 and complete.keys() == expected.keys()
    for uid in expected:
        assert complete[uid] == (ramps[uid] if uid in ramps else prior["units"][uid])
    with pytest.raises(ValueError, match="do not cover the plan"):
        rx.complete_record({**record, "units": dict(list(ramps.items())[1:])}, expected)
    with pytest.raises(ValueError, match="do not cover the plan"):
        rx.complete_record({**record, "stamp_sha256": "a" * 64}, expected)
    with pytest.raises(ValueError, match="carried fleet record has changed"):
        rx.complete_record({**record, "carried_sha256": "0" * 64}, expected)


def test_local_diagnostics_cover_the_fallbacks_and_match_the_corrected_decks(plan, archive):
    stage, units = plan
    record = json.loads(CORRECTION.read_text())
    assert record["kind"] == "local diagnostics only" and record["environment"]["engine_host"] == "local"
    assert record["source_sha256"] == campaign.file_sha256(RECORD)
    assert record["models"] == {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": STAMP}}
    assert (record["fleet_planned"], record["fleet_verified"]) == (166, 0)
    flagged = {uid: u for uid, u in archive["units"].items() if u["variant"] == "ramp" and u["transient_ops"]}
    assert record["units"].keys() == flagged.keys() and len(flagged) == 11
    assert sum(abs(u["measurements"]["v_fp"] - u["measurements"]["v_fn"]) > 0.39 for u in flagged.values()) == 10
    text = CORRECTION.with_suffix(".md").read_text()
    for uid, diagnostic in record["units"].items():
        full = uid == "prov-ramp_ss_27c_2.97v"
        assert diagnostic["command"] == ("local" if full else "probe")
        deck = (stage / f"{uid}.spice").read_text()
        if not full:
            deck = rx.probe_deck(deck)
        receipt = diagnostic["receipt"]
        key, result = receipt["key"], receipt["result"]
        assert result == diagnostic["report"] and result["id"] == uid and result["engine_version"] == "47"
        assert campaign.batch.unit_verdict(result) == ("ok", "")
        assert result["deck_sha256"] == key["deck_sha256"] == hashlib.sha256(deck.encode()).hexdigest()
        assert key["includes"] == units[uid]["includes"]
        raw = diagnostic["outputs"]["scalars.txt"]
        assert hashlib.sha256(raw.encode()).hexdigest() == receipt["output_sha256"]["scalars.txt"]
        for stream in campaign.STREAMS:
            assert hashlib.sha256(diagnostic["streams"][stream].encode()).hexdigest() == diagnostic["collected_streams_sha256"][stream]
        m = rx.runner.parse_measurements(raw)
        assert m["vd_before_ac"] == 0 and abs(m["v_fp"] - m["v_fn"]) < 1e-6
        if full:
            # A real ngspice 47 run with fallback at both ops, AC and the transient start.
            assert rx.solver_counts(diagnostic["streams"])["transient_ops"] == 4
            assert rx.scalars(units[uid], raw) == m
            assert (m["vd_final_op"], m["vd_min"], m["vd_max"]) == (0, -0.5, 0.5)
            assert m["eq_out_cm_v"] == pytest.approx(1.979145, abs=1e-6)
            ideal = archive["ideal-dc"]["ss_27c_2.97v"]["measurements"]
            gap = ideal["gain11_62m5mhz_db"] - m["gain11_62m5mhz_db"]
            assert f"{gap:.2f} dB" == "1.58 dB" and "1.58 dB" in text
        else:
            assert "vd_final_op" not in m and "ramp_end" not in m
        old = flagged[uid]["measurements"]
        assert (f"| `{uid}` | {old['v_fp']-old['v_fn']:.3f} | {1e6*m['irx_a']:.2f} | "
                f"{1e6*m['i_tail_fol']:.2f} / {1e6*m['i_tail_eq']:.2f} / {1e6*m['i_tail_slicer']:.2f} | "
                f"{m['v_st']:.4f} / {m['vdsat_eq']:.4f} | {m['eq_out_cm_v']:.4f} | "
                f"{m['gain00_1mhz_db']:.2f} / {m['gain11_62m5mhz_db']:.2f} |") in text


def test_corrected_fleet_ranges_exclude_every_ramp_with_fallback(archive):
    text = CORRECTION.with_suffix(".md").read_text()
    reset, prov = ({p: u["measurements"] for p, u in archive[group].items() if rx.clean(u)}
                   for group in ("reset-ramp", "prov-ramp"))
    assert (len(reset), len(prov)) == (73, 78)
    for label, scale, read in rx.AC_ROWS:
        if "threshold" in label or "DC gain" in label:
            continue  # transient-derived results are independent of the withdrawn OP/AC readings
        spans = []
        for group in (reset, prov):
            values = [scale * read(m) for m in group.values()]
            spans.append(f"{min(values):.4g} to {max(values):.4g}")
        assert f"| {label} | {spans[0]} | {spans[1]} |" in text
    assert [sum(m["v_st"] < m["vdsat_eq"] for m in group.values()) for group in (reset, prov)] == [3, 19]
    common = reset.keys() & prov.keys()
    assert len(common) == 73
    drop = max(reset[p]["eq_out_cm_v"] - prov[p]["eq_out_cm_v"] for p in common)
    rise = max(prov[p]["gain11_62m5mhz_db"] - reset[p]["gain11_62m5mhz_db"] for p in common)
    assert f"{drop:.3f} V" in text and f"{rise:.3f} dB" in text
    index = (SIM / "spec-coverage.md").read_text()
    row = next(line for line in index.splitlines() if line.startswith("| 17 |"))
    assert CORRECTION.with_suffix(".md").name in row
    assert "both terminal modes over M81 only at reset" in row


REPLACEMENT = RECORD.with_name("20270101-211737-742af76-rx-reset.json")


def test_the_replacement_ramps_ran_on_the_fleet_and_recheck():
    assert rx.recheck(REPLACEMENT) == []
    record = json.loads(REPLACEMENT.read_text())
    units = record["units"]
    ramps = {uid: u for uid, u in units.items() if u["group"] in ("reset-ramp", "prov-ramp", "ideal-ramp")}
    assert len(units) == 166 and set(units) == set(ramps)
    # Every replacement ramp is a completed fleet execution of the corrected deck with a zero input at both operating points.
    assert all(u["status"] == "pass" and u["execution"]["job_id"].startswith("klt-sim-") for u in ramps.values())
    assert all(u["measurements"]["vd_before_ac"] == 0 and u["measurements"]["vd_final_op"] == 0 for u in ramps.values())
    assert all(u["measurements"]["vd_min"] == -0.5 and u["measurements"]["vd_max"] == 0.5 for u in ramps.values())
    # The sweeps and terminal units are the original launch's, carried by the original archive's digest.
    assert record["carried_sha256"] == hashlib.sha256(RECORD.read_bytes()).hexdigest()
    summary = REPLACEMENT.with_suffix(".md").read_text()
    assert "carried terminal units are historical" not in summary, "published before the label; kept as it stands"
    assert "395 of 413 verified" in summary and "This record supersedes the ramp results of" in summary
    # Where DC stepping fails the corrected deck starts from the settled 500 us transient; the eleven cases of the
    # zero-input correction are among them, now on the fleet.
    fallback = {uid for uid, u in ramps.items() if u["group"] != "ideal-ramp" and u["transient_ops"] > 0}
    assert len(fallback) == 11 and all(u["point"]["temp_c"] == 27.0 for u in (ramps[uid] for uid in fallback))
    assert {"reset-ramp_ss_27c_2.97v", "reset-ramp_res_ff_27c_3.63v", "prov-ramp_ss_27c_3.63v"} <= fallback
    ss = ramps["prov-ramp_ss_27c_2.97v"]["measurements"]
    assert 49.6e-6 < ss["irx_a"] < 49.7e-6 and 117e-6 < ss["i_tail_eq"] < 118e-6 and abs(ss["eq_out_cm_v"] - 1.979) < 0.001
