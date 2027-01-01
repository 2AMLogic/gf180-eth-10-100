"""The loaded RX check at the reset and provisioned reference codes (issue #155). No simulator."""

import hashlib
import json
import sys
from collections import Counter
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
    ramp = (stage / "bias_rx_ac_ramp.spice").read_text().splitlines()
    changed = [(a, b) for a, b in zip(committed, ramp, strict=True) if a != b]
    assert changed == [("Vd vd 0 0 ac 1", "Vd vd 0 dc 0 ac 1 pwl(0 -0.5 200u 0.5)")]
    assert (stage / "bias_rx_ac.spice").read_text().splitlines() == committed

    def control(uid):
        return [line.strip() for line in (stage / f"{uid}.spice").read_text().split(".control")[1].splitlines()]

    sweep, ramped = control("reset-dc_tt_27c_3.30v"), control("reset-ramp_tt_27c_3.30v")
    assert "dc Vd -0.5 0.5 0.001" in sweep and not any(line.startswith(("optran", "tran ")) for line in sweep)
    assert ramped.count("optran 1 1 1 100n 500u 0") == 1 and ramped.index("optran 1 1 1 100n 500u 0") < ramped.index("op")
    assert "tran 20n 200u" in ramped and not any(line.startswith(("dc ", "meas dc")) for line in ramped)
    # Everything up to the sweep, and what each deck measures, is the same.
    assert ramped[ramped.index("op"):ramped.index("tran 20n 200u")] == sweep[sweep.index("op"):sweep.index("dc Vd -0.5 0.5 0.001")]
    measured = lambda lines, kind: [line.split()[2] for line in lines if line.startswith(f"meas {kind} ")]  # noqa: E731
    assert measured(ramped, "tran") == measured(sweep, "dc") and len(measured(sweep, "dc")) == 11
    assert units["reset-ramp_tt_27c_3.30v"]["scalars"] == [*units["reset-dc_tt_27c_3.30v"]["scalars"][:-5], "ramp_end", *rx.REAL_EXTRA]
    assert "let m_th_sp_in_v = tran1.th_sp_in_v" in ramped and "let m_irx_a = @m.xd00.xmbn.m0[id]" in sweep
    term = control("reset-term-m1_ss_-40c_2.97v")
    assert term.count("optran 1 1 1 100n 500u 0") == 1 and "let m_transient_end = vecmax(time)" in term
    assert ".param mode10=1" in (stage / "reset-term-m1_ss_-40c_2.97v.spice").read_text()
    # The ideal-current controls keep the solver's defaults in both forms.
    assert not any(line.startswith("optran") for uid in ("ideal-dc_ss_27c_2.97v", "ideal-ramp_ss_27c_2.97v") for line in control(uid))
    assert units["ideal-ramp_ss_27c_2.97v"]["fragment"] == "bias_rx_ac_ideal_ramp.spice"
    assert "rtrim" not in units["ideal-dc_ss_27c_2.97v"]["params"]


def test_a_deck_of_another_variant_or_code_is_refused(plan):
    stage, units = plan
    uid = "prov-ramp_ss_27c_3.30v"
    deck = (stage / f"{uid}.spice").read_text()
    rx.check_deck(uid, units[uid], deck)
    for old, new in ((".param rtrim=27", ".param rtrim=0"), ("optran 1 1 1 100n 500u 0", "optran 1 1 1 100n 10u 0"),
                     ("  tran 20n 200u", "  dc Vd -0.5 0.5 0.001"), ("bias_rx_ac_ramp.spice", "bias_rx_ac.spice")):
        assert old in deck
        with pytest.raises(ValueError, match="variant, fragment and reference code"):
            rx.check_deck(uid, units[uid], deck.replace(old, new))
    with pytest.raises(ValueError, match="variant, fragment and reference code"):
        rx.check_deck(uid, units["reset-dc_ss_27c_3.30v"], deck)


def scalar_text(meta, **over):
    values = {name: 1e-3 * (k + 1) for k, name in enumerate(meta["scalars"])}
    values.update({"ramp_end": 200e-6, "transient_end": 16608e-9} | over)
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
    (tmp_path / rx.REQUEST).write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk}}))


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
