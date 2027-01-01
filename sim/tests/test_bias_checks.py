"""Deck edits and table helpers of the row 10 follow-up scripts (issue #155). No simulator."""

import datetime as dt
import json
import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
# Each CLI imports its sibling as "campaign". Scope that alias to loading
# these scripts so RX and TX tests can load their own campaigns in any order.
campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    eq_check = import_module("bias-gen.eq_check")
    recommit10_check = import_module("bias-gen.recommit10_check")
    row10_report = import_module("bias-gen.row10_report")
    imports.setitem(sys.modules, "recommit10_check", recommit10_check)
    imports.setitem(sys.modules, "row10_report", row10_report)
    signed = import_module("bias-gen.signed_vgd")


def bench(experiment: str, name: str) -> str:
    return (SIM / experiment / "testbench" / name).read_text()


def test_held_fragment_replaces_only_the_bandgap():
    text = bench("bias-gen-eq", eq_check.FRAGMENT)
    held = eq_check.held_fragment(text)
    assert "Vref vref 0 {vref_val}" in held and "bandgap_top\n" not in held
    assert held.replace("Vref vref 0 {vref_val}", eq_check.BANDGAP_LINE) == text
    with pytest.raises(SystemExit):
        eq_check.held_fragment(held)


def trace_rows():
    # One contiguous crossing at 0.5025 V, and opposite signs on either
    # side of five off-nominal samples between 1.000 and 1.030 V.
    return [f"{i / 200} {1 if 100 < i < 204 else -1} {i / 200} {0 if 200 < i < 206 else 1.2}"
            for i in range(401)]


def test_equilibrium_crossings_preserve_excluded_brackets():
    result = eq_check.sweep_evidence("\n".join(trace_rows()), 1.2)
    assert result["equilibria_v"] == pytest.approx([0.5025, 1.0175])
    assert result["equilibria_vref_nominal_v"] == pytest.approx([0.5025])
    assert result["vref_gap_brackets"] == [{"from_v": 1.0, "to_v": 1.03, "excluded_samples": 5}]


@pytest.mark.parametrize("row", ["0.5 nan 0.5 1.2", "0.5 1 0.5 inf", "0.51 1 0.5 1.2", "0.5 1 0.51 1.2", "0.5 1"])
def test_equilibrium_requires_finite_paired_vectors_on_the_full_grid(row):
    rows = trace_rows()
    rows[100] = row
    with pytest.raises(ValueError, match="finite wrdata vectors"):
        eq_check.sweep_evidence("\n".join(rows), 1.2)


def test_two_samples_cannot_establish_an_equilibrium():
    with pytest.raises(ValueError, match="401 sweep samples"):
        eq_check.sweep_evidence("0 -1 0 1.2\n2 1 2 1.2", 1.2)


def test_recommit_fragment_steps_every_bit_from_0_to_31_in_10baset():
    out = recommit10_check.fragment(bench("bias-gen-startup", recommit10_check.FRAGMENT))
    sources = [line for line in out.splitlines() if line.startswith("Vrt")]
    assert len(sources) == 5
    assert all(line.endswith("600.000001u 0 700u 0 700.000001u {vdd_val})") for line in sources)
    # mode10 stays high through the shortened transient
    assert "400.01u {vdd_val} 800u {vdd_val}" in out


def test_ranges_and_parked_bank_selection():
    assert row10_report.ranges([1, 2, 3, 7]) == "1-3, 7"
    m = {f"vgd10_{tag}_c0": -6.5 if tag == "100p" else -1.0 for tag in ("100p", "100n", "10p", "10n")}
    assert row10_report.vgd(m, "10", 0)["100p"] == -6.5


def followup_unit(tmp_path, monkeypatch, check, variant="bg", trace=None):
    monkeypatch.setattr(check, "BUILD", tmp_path)
    monkeypatch.setattr(check, "STAGE", tmp_path / "stage")
    point = campaign.typ_point()
    name = f"eq-{variant}" if check is eq_check else "recommit10"
    uid = f"{name}_{point.corner_id}"
    check.STAGE.mkdir(exist_ok=True)
    deck = check.STAGE / f"{uid}.spice"
    deck.write_text("\n".join([f".temp {point.temp_c!r}", f".param temp_c={point.temp_c!r}", f".param vdd_val={point.vdd!r}",
                               *(f'.lib "models" {section}' for section in point.corner.sections)]))
    digest = campaign.file_sha256(deck)
    meta = {"deck_sha256": digest, "point": point.as_dict(), "includes": {}}
    if check is eq_check:
        meta.update(variant=variant, vref_v=1.2, source_unit="source", source_equilibria_v=[])
        trace = trace or trace_rows()
    tree = tmp_path / "out" / uid
    found = deliver(tree, meta, "stamp", trace)
    return uid, meta, found, tree


JOB = "klt-sim-0123456789ab"


def deliver(tree, meta, stamp, trace=None):
    uid = tree.name
    tree.mkdir(parents=True)
    scalars = recommit10_check.SCALAR_NAMES + recommit10_check.EXTREMA
    (tree / "scalars.txt").write_text("".join(f"m_{k} = 1\n" for k in scalars))
    outputs = ["scalars.txt"]
    if trace is not None:
        (tree / "eq.txt").write_text("\n".join(trace))
        outputs.append("eq.txt")
    entry = {"id": uid, "deck_sha256": meta["deck_sha256"], "status": "pass", "exit_code": 0, "duration_s": 2,
             "outputs": outputs, "missing_outputs": []}
    key = {"deck_sha256": meta["deck_sha256"], "deck": f"{uid}.spice", "includes": meta["includes"], "outputs": sorted(outputs)}
    receipt = {"result": entry, "key": key, "output_sha256": {p.name: campaign.file_sha256(p) for p in tree.iterdir()}}
    (tree / "unit.json").write_text(json.dumps(receipt))
    worker = {"pdk": {"variant": "gf180mcuD", "stamp_sha256": stamp}}
    # klt adds the collecting worker's stamp to the receipt it downloads.
    receipt["worker_pdk"] = {"variant": "gf180mcuD", "stamp_sha256": stamp}
    (tree / "unit.json").write_text(json.dumps(receipt))
    return {"units": [entry], "environment": {"remote": {"job_id": JOB, "worker_environment": worker}}}


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize("split", [False, True])
def test_followup_requires_the_units_worker_variant_and_stamp(tmp_path, monkeypatch, check, split):
    uid, meta, found, _ = followup_unit(tmp_path, monkeypatch, check)
    env = found["environment"]
    worker = env["remote"]["worker_environment"]["pdk"]
    if split:
        env["remote"] = {"shards": [{"unit_ids": [uid], "job_id": JOB, "remote": env["remote"]},
                                    {"unit_ids": ["other"], "job_id": "klt-sim-ffffffffffff",
                                     "worker_environment": {"pdk": dict(worker)}}]}
    assert check.read_unit(uid, meta, found, "stamp")
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "another stamp")
    worker["variant"] = "gf180mcuC"  # Same SOURCES stamp, different process variant.
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")
    del worker["variant"]
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize(("field", "value"), [("id", "another-point"), ("deck_sha256", "another-deck"),
                                              ("timed_out", True), ("duration_s", 3)])
def test_followup_readers_require_the_receipt_of_the_completed_staged_unit(tmp_path, monkeypatch, check, field, value):
    uid, meta, found, tree = followup_unit(tmp_path, monkeypatch, check)
    assert check.read_unit(uid, meta, found, "stamp")
    receipt = campaign.read_json(tree / "unit.json")
    receipt["result"][field] = value
    (tree / "unit.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="staged deck|timed out|different executions"):
        check.read_unit(uid, meta, found, "stamp")


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize(("part", "field"), [("key", "outputs"), ("result", "outputs"), ("result", "missing_outputs"),
                                             ("report", "outputs"), ("report", "missing_outputs")])
def test_output_files_cannot_substitute_for_reported_completion(tmp_path, monkeypatch, check, part, field):
    uid, meta, found, tree = followup_unit(tmp_path, monkeypatch, check)
    receipt = campaign.read_json(tree / "unit.json")
    row = found["units"][0] if part == "report" else receipt[part]
    outputs = row["outputs"]
    row[field] = outputs[:-1] if field == "outputs" else outputs[-1:]
    (tree / "unit.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="outputs"):
        check.read_unit(uid, meta, found, "stamp")


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_only_new_results_use_the_current_workers_stamp(tmp_path, monkeypatch, check):
    uid, meta, found, _ = followup_unit(tmp_path, monkeypatch, check)
    env = found["environment"]
    row = found["units"][0]
    row["resumed"] = True
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")
    row["resumed"] = False
    env["resume"] = {"resumed_ids": [uid]}
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")
    env["resume"] = {"resumed_ids": ["cached"]}
    shard = {"unit_ids": ["ff"], "job_id": JOB, "remote": env["remote"]}
    env["remote"] = {"shards": [shard]}
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")
    shard["unit_ids"].append(uid)
    assert check.read_unit(uid, meta, found, "stamp")
    env["remote"]["shards"].append(shard)
    with pytest.raises(ValueError, match="worker PDK"):
        check.read_unit(uid, meta, found, "stamp")


def test_held_reference_must_hold_at_every_sample(tmp_path, monkeypatch):
    trace = [f"{i/200} {i-100.5} {i/200} {0 if i == 400 else 1.2}" for i in range(401)]
    uid, meta, found, _ = followup_unit(tmp_path, monkeypatch, eq_check, "held", trace)
    with pytest.raises(ValueError, match="held vref off nominal"):
        eq_check.read_unit(uid, meta, found, "stamp")


def test_stepping_diagnostics_require_both_streams(tmp_path, monkeypatch):
    uid, meta, found, tree = followup_unit(tmp_path, monkeypatch, eq_check)
    (tree / "stdout.bin").write_bytes(b"")
    assert eq_check.read_unit(uid, meta, found, "stamp")["stepping_failures"] is None
    (tree / "stderr.bin").write_bytes(b"stepping failed\n" * 258)
    assert eq_check.read_unit(uid, meta, found, "stamp")["stepping_failures"] == 258
    (tree / "stderr.bin").write_bytes(b"")
    assert eq_check.read_unit(uid, meta, found, "stamp")["stepping_failures"] == 0


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize("split", [False, True])
def test_counted_units_keep_the_receipt_and_outputs_of_their_job(tmp_path, monkeypatch, check, split):
    uid, meta, found, tree = followup_unit(tmp_path, monkeypatch, check)
    remote = found["environment"]["remote"]
    if split:
        found["environment"]["remote"] = {"shards": [{"unit_ids": [uid], "job_id": JOB, "remote": remote}]}
    execution = check.read_unit(uid, meta, found, "stamp")["execution"]
    assert execution["job_id"] == JOB
    assert execution["receipt"] == campaign.read_json(tree / "unit.json")
    assert {name: (tree / name).read_text() for name in check.OUTPUTS} == execution["outputs"]
    assert execution["collected_streams_sha256"] == {"stdout.bin": None, "stderr.bin": None}
    (tree / "stderr.bin").write_bytes(b"")
    streams = check.read_unit(uid, meta, found, "stamp")["execution"]["collected_streams_sha256"]
    assert streams == {"stdout.bin": None, "stderr.bin": campaign.hashlib.sha256(b"").hexdigest()}
    assert campaign.archived_execution_issue(uid, {**meta, "execution": execution}, "stamp", check.OUTPUTS) is None
    (remote if not split else found["environment"]["remote"]["shards"][0]).pop("job_id")
    with pytest.raises(ValueError, match="fleet job"):
        check.read_unit(uid, meta, found, "stamp")


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_an_output_that_is_not_text_is_not_counted(tmp_path, monkeypatch, check):
    uid, meta, found, tree = followup_unit(tmp_path, monkeypatch, check)
    (tree / "scalars.txt").write_bytes((tree / "scalars.txt").read_bytes() + b"\xff")
    receipt = campaign.read_json(tree / "unit.json")
    receipt["output_sha256"]["scalars.txt"] = campaign.file_sha256(tree / "scalars.txt")
    (tree / "unit.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="decode"):
        check.read_unit(uid, meta, found, "stamp")


def archived(tmp_path, monkeypatch, check):
    uid, meta, found, _ = followup_unit(tmp_path, monkeypatch, check)
    return uid, {**meta, **check.read_unit(uid, meta, found, "stamp")}


def edit(unit, path, value):
    *parents, last = path
    for key in parents:
        unit = unit[key]
    if value is None:
        del unit[last]
    else:
        unit[last] = value


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize(("path", "value", "why"), [
    (("execution", "outputs", "scalars.txt"), "m_rf = 2\n", "digest"),
    (("execution", "receipt", "output_sha256", "scalars.txt"), "0" * 64, "digest"),
    (("execution", "outputs", "extra.txt"), "", "same outputs"),
    (("execution", "receipt", "key", "outputs"), [], "same outputs"),
    (("deck_sha256",), "another-deck", "recorded deck"),
    (("execution", "receipt", "key", "deck_sha256"), "another-deck", "recorded deck"),
    (("execution", "receipt", "result", "deck_sha256"), "another-deck", "recorded deck"),
    (("execution", "receipt", "key", "deck"), "another.spice", "recorded deck"),
    (("includes",), {"bias_gen.spice": "another"}, "recorded includes"),
    (("execution", "receipt", "result", "id"), "recommit10_ss_27c_3.30v", "completed run of this unit"),
    (("execution", "receipt", "result", "status"), "error", "unit status"),
    (("execution", "receipt", "result", "exit_code"), 1, "exit code"),
    (("execution", "receipt", "result", "timed_out"), True, "timed out"),
    (("execution", "receipt", "result", "missing_outputs"), ["scalars.txt"], "completed run of this unit"),
    (("execution", "receipt", "worker_pdk", "stamp_sha256"), "another stamp", "model stamp"),
    (("execution", "receipt", "worker_pdk", "variant"), "gf180mcuC", "model stamp"),
    (("execution", "receipt", "worker_pdk"), None, "model stamp"),
    (("execution", "job_id"), "", "fleet job"),
    (("point", "vdd"), 3.63, "campaign point"),
    (("execution", "receipt"), None, "no usable archived receipt"),
    (("execution",), None, "no usable archived receipt"),
])
def test_an_archived_unit_is_bound_to_its_receipt(tmp_path, monkeypatch, check, path, value, why):
    uid, unit = archived(tmp_path, monkeypatch, check)
    assert campaign.archived_execution_issue(uid, unit, "stamp", check.OUTPUTS) is None
    edit(unit, path, value)
    assert why in campaign.archived_execution_issue(uid, unit, "stamp", check.OUTPUTS)


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_an_archived_unit_needs_the_records_stamp_and_its_own_name(tmp_path, monkeypatch, check):
    uid, unit = archived(tmp_path, monkeypatch, check)
    assert "model stamp" in campaign.archived_execution_issue(uid, unit, "another stamp", check.OUTPUTS)
    assert "model stamp" in campaign.archived_execution_issue(uid, unit, None, check.OUTPUTS)
    other = uid.replace("tt_27c_3.30v", "ss_27c_3.30v")
    assert campaign.archived_execution_issue(other, unit, "stamp", check.OUTPUTS)


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_attach_collects_a_named_job_and_never_overlays_a_run(tmp_path, monkeypatch, check):
    monkeypatch.setattr(check, "BUILD", tmp_path)
    calls = []
    monkeypatch.setattr(campaign.batch, "run_fleet", lambda request, cwd, **kw: calls.append((request, kw)) or (0, ""))
    assert check.attach(JOB) == 0
    (request, kw), = calls
    assert request.parent == tmp_path and request.name.endswith(".request.json")
    assert kw["job_flags"] == ("--max-units-per-job", str(check.MAX_UNITS), "--attach", JOB)
    assert "--resume" not in kw["job_flags"]
    assert (kw["outdir"], kw["report_path"]) == (tmp_path / "out", tmp_path / "report.json")
    for job in ("", "--resume", "sim/bias-gen/_build/batch-shards.json"):
        with pytest.raises(SystemExit, match="job id"):
            check.attach(job)
    for name in ("out", "report.json"):
        path = tmp_path / name
        path.mkdir()
        with pytest.raises(SystemExit, match="existing run"):
            check.attach(JOB)
        path.rmdir()
    assert len(calls) == 1


def followup_build(tmp_path, monkeypatch, check, variant="gf180mcuD"):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(check, "BUILD", tmp_path / check.BUILD.name)
    monkeypatch.setattr(check, "STAGE", check.BUILD / "stage")
    source = campaign.read_json(check.SOURCE)
    snapshot = source["extra_builds"][0]["worker_pdk"]["stamp_text"]
    pdk = campaign.pdk_mod.Pdk("gf180", tmp_path / variant, variant, "test", "models.lib", sources_snapshot=snapshot)
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda _: pdk)
    return source


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_followup_refuses_another_pdk_variant_before_replacing_the_stage(tmp_path, monkeypatch, check):
    followup_build(tmp_path, monkeypatch, check, "gf180mcuC")
    with pytest.raises(SystemExit, match="gf180mcuD"):
        check.stage()
    assert not check.STAGE.exists()


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
def test_followup_requires_a_request_pinned_to_d(tmp_path, monkeypatch, check):
    followup_build(tmp_path, monkeypatch, check)
    check.stage()
    path, = check.BUILD.glob("*.request.json")
    request = campaign.read_json(path)
    request["models"]["pdk"] = "gf180mcuC"
    path.write_text(json.dumps(request))
    with pytest.raises(SystemExit, match="gf180mcuD"):
        check.collect()
    assert not campaign.RECORDS.exists()


@pytest.mark.parametrize("job", ["main", "extra", "shard"])
def test_followup_rejects_a_bias_source_from_another_variant(tmp_path, job):
    source = campaign.read_json(eq_check.SOURCE)
    bias = source["extra_builds"][0]
    worker = {"main": source["jobs"]["bias"]["worker_pdk"], "extra": bias["worker_pdk"],
              "shard": bias["remote"]["shards"][1]["remote"]["worker_environment"]["pdk"]}[job]
    worker["variant"] = "gf180mcuC"
    source["units"] = {}
    path = tmp_path / eq_check.SOURCE.name
    path.write_text(json.dumps(source))
    with pytest.raises(SystemExit, match="bias worker"):
        campaign.followup_source(path, worker["stamp_sha256"])


FF = "ff_-40c_3.30v"
BG, HELD, SETTLED = f"eq-bg_{FF}", f"eq-held_{FF}", f"eq-settled_{FF}"


def equilibrium_pair(tmp_path, monkeypatch, *, held_vref=None):
    source = followup_build(tmp_path, monkeypatch, eq_check)
    eq_check.stage()
    units = campaign.read_json(eq_check.BUILD / "units.json")
    assert len(units) == 36
    op = source["units"][f"bias-gen-op_{FF}"]
    stamp = op["expected_stamp"]
    trace = (eq_check.SOURCE.parent / "20270101-040954-69e45d2-ff-vfb.txt").read_text().splitlines()
    found = deliver(eq_check.BUILD / "out" / BG, units[BG], stamp, trace)
    if held_vref is None:
        held_vref = op["measurements"]["vref_m100"]
    held_trace = [f"{i/200} {i-100.5} {i/200} {held_vref}" for i in range(401)]
    other = deliver(eq_check.BUILD / "out" / HELD, units[HELD], stamp, held_trace)
    found["units"].extend(other["units"])
    (eq_check.BUILD / "report.json").write_text(json.dumps(found))
    return units


def test_bad_held_trace_is_excluded_and_missing_logs_are_unknown(tmp_path, monkeypatch):
    equilibrium_pair(tmp_path, monkeypatch, held_vref=0)
    assert eq_check.collect() == 0
    md, = campaign.RECORDS.glob("*.md")
    text = md.read_text()
    assert "held vref off nominal at 401 samples" in text and "unknown / unknown" in text
    assert "With vref held: 0 of 0 verified points" in text
    units = campaign.read_json(md.with_suffix(".json"))["units"]
    assert units[HELD]["status"].startswith("rejected") and units[BG]["stepping_failures"] is None


def test_both_sweeps_use_the_verified_operating_point(tmp_path, monkeypatch):
    equilibrium_pair(tmp_path, monkeypatch)
    assert eq_check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    record = campaign.read_json(path)
    assert record["pdk_variant"] == "gf180mcuD"
    assert record["source_sha256"] == campaign.file_sha256(eq_check.SOURCE)
    for uid in (BG, HELD):
        unit = record["units"][uid]
        assert unit["status"] == "pass" and unit["op_unit"] == f"bias-gen-op_{FF}"
        assert unit["vref_v"] == 1.2033067083
        assert unit["source_sha256"] == record["source_sha256"]
    bg = record["units"][BG]
    assert len(bg["equilibria_vref_nominal_v"]) == 4 and len(bg["vref_off"]) == 84
    text = path.with_suffix(".md").read_text()
    assert "2 of 36 verified" in text
    assert f"- **Not verified**: {SETTLED}: rejected: ValueError: expected exactly one report entry for the unit" in text
    assert text.count("- **Not verified**: ") == 34
    assert eq_check.recheck(path) == []
    for uid, change in ((BG, lambda u: u["equilibria_vref_nominal_v"].pop()),
                        (HELD, lambda u: u.update(vref_v=u["vref_v"] + 0.02)),
                        (BG, lambda u: u["execution"]["outputs"].update({"eq.txt": u["execution"]["outputs"]["eq.txt"][1:]})),
                        (HELD, lambda u: u["execution"]["receipt"]["key"].update(deck_sha256="another-deck"))):
        damaged = json.loads(path.read_text())
        change(damaged["units"][uid])
        copy = tmp_path / "damaged.json"
        copy.write_text(json.dumps(damaged))
        problem, = eq_check.recheck(copy)
        assert problem.startswith(f"{uid}: ")


def test_settled_differs_from_bg_only_in_the_transient_op_window(tmp_path, monkeypatch):
    followup_build(tmp_path, monkeypatch, eq_check)
    eq_check.stage()
    units = campaign.read_json(eq_check.BUILD / "units.json")
    assert [uid.split("_")[0] for uid in units][:3] == ["eq-bg", "eq-held", "eq-settled"]
    bg, settled = ((eq_check.STAGE / f"{uid}.spice").read_text().splitlines() for uid in (BG, SETTLED))
    at = settled.index("  optran 1 1 1 100n 500u 0")
    assert settled[at + 1] == "  dc Vf 0 2.0 0.005" and settled[:at] + settled[at + 1:] == bg
    assert units[SETTLED]["includes"] == units[BG]["includes"] and units[SETTLED]["params"] == units[BG]["params"]
    for uid in (BG, HELD, SETTLED):
        eq_check.check_deck(uid, units[uid])
    # The window is part of what a unit is: neither deck can stand in for the other.
    for uid, other in ((BG, SETTLED), (SETTLED, BG), (HELD, SETTLED)):
        with pytest.raises(ValueError, match="deck does not match"):
            eq_check.check_deck(uid, {**units[uid], "variant": units[other]["variant"]})
    deck = eq_check.STAGE / f"{SETTLED}.spice"
    deck.write_text(deck.read_text().replace("100n 500u", "100n 10u"))
    with pytest.raises(ValueError, match="deck does not match"):
        eq_check.check_deck(SETTLED, units[SETTLED])


def converged_rows(off=()):
    # One crossing at 0.5025 V. A sample in `off` has the other sign and a vref away from 1.2 V.
    return [f"{i / 200} {(-1 if i > 100 else 1) * (-1 if i in off else 1)} {i / 200} {dict(off).get(i, 1.2) if off else 1.2}"
            for i in range(401)]


def test_converged_samples_are_those_within_the_solvers_voltage_test():
    tolerance = 1e-3 * 1.2 + 1e-6
    off = {150: 1.2 + 1.01 * tolerance, 151: 0.9, 300: 1.2 - 1.01 * tolerance, 320: 1.2 + 0.99 * tolerance}
    trace = "\n".join(f"{i / 200} {(-1 if i > 100 else 1) * (-1 if i in off else 1)} {i / 200} {off.get(i, 1.2)}" for i in range(401))
    found = eq_check.converged_evidence(trace, 1.2)
    assert found["vref_tolerance_v"] == pytest.approx(tolerance)
    assert found["excluded_vfb_v"] == pytest.approx([0.75, 0.755, 1.5])
    assert found["vref_residual_v"] == pytest.approx(0.99 * tolerance)
    # 320 stays in: within the solver's test, so its two sign changes are measured crossings.
    assert found["equilibria_v"] == pytest.approx([0.5025, 1.5975, 1.6025]) and found["gap_brackets"] == []
    assert "held_max_abs_di_a" not in found
    # The 10 mV rule of the earlier records counts 150 and 300 as nominal too.
    earlier = eq_check.sweep_evidence(trace, 1.2)
    assert earlier["equilibria_vref_nominal_v"] == pytest.approx([0.5025, 0.7475, 1.4975, 1.5025, 1.5975, 1.6025])
    assert earlier["vref_gap_brackets"] == [{"from_v": 0.75, "to_v": 0.76, "excluded_samples": 1}]
    held = "\n".join(f"{i / 200} {-1.5 if i > 100 else 1} {i / 200} 1.2" for i in range(401))
    against = eq_check.converged_evidence(trace, 1.2, held)
    assert against["held_max_abs_di_a"] == pytest.approx(2.5) and against["held_sign_differences"] == 1
    assert {k: v for k, v in against.items() if not k.startswith("held_")} == found


def test_a_sign_change_across_set_aside_samples_is_not_a_crossing():
    trace = "\n".join(f"{i / 200} {-1 if i > 100 else 1} {i / 200} {0.9 if 98 < i < 104 else 1.2}" for i in range(401))
    found = eq_check.converged_evidence(trace, 1.2)
    assert found["equilibria_v"] == [] and len(found["excluded_vfb_v"]) == 5
    assert found["gap_brackets"] == [{"from_v": 0.49, "to_v": 0.52, "excluded_samples": 5}]


def test_a_sweep_with_every_sample_set_aside_is_reported_as_such():
    away = "\n".join(f"{i / 200} {-1 if i > 100 else 1} {i / 200} 0.9" for i in range(401))
    found = eq_check.converged_evidence(away, 1.2, away)
    assert len(found["excluded_vfb_v"]) == 401 and found["equilibria_v"] == [] and found["gap_brackets"] == []
    assert found["vref_residual_v"] is None and found["held_max_abs_di_a"] is None and found["held_sign_differences"] == 0
    point = {"corner_id": "tt_27c_3.30v", "corner_sections": ["typical"], "temp_c": 27.0, "vdd": 3.3}
    units = {f"eq-{v}_tt_27c_3.30v": {"point": point, "variant": v, "status": "pass", "params": {}, "transient_ops": None,
                                       "equilibria_v": [], "converged": found} for v in eq_check.VARIANTS}
    text = "\n".join(eq_check.converged_lines(units))
    assert text.count("| tt_27c_3.30v | unknown | 401 | no sample left | 0 | 0 | no verified held sweep |  |") == 2
    assert "where both logs are available" in text and "no converged sample shows" not in text
    assert "Not established: whether the samples away from the operating point's vref are a solver artefact" in text


def test_solver_counts_need_both_logs():
    log = "Warning: source stepping failed\nNote: Transient op started\nNote: Transient op finished successfully\n"
    assert eq_check.solver_counts({"stdout.bin": "", "stderr.bin": log * 3}) == {"stepping_failures": 3, "transient_ops": 3}
    assert eq_check.solver_counts({"stdout.bin": log, "stderr.bin": ""}) == {"stepping_failures": 1, "transient_ops": 1}
    assert eq_check.solver_counts({"stdout.bin": None, "stderr.bin": log}) == {"stepping_failures": None, "transient_ops": None}
    # A transient op that started and did not finish substituted nothing.
    assert eq_check.solver_counts({"stdout.bin": "", "stderr.bin": "Note: Transient op started\n"})["transient_ops"] == 0


def equilibrium_triple(tmp_path, monkeypatch, *, bg_ops=86):
    """The archived ff trace as bg, with a held and a settled sweep that follow its converged samples."""
    source = followup_build(tmp_path, monkeypatch, eq_check)
    eq_check.stage()
    units = campaign.read_json(eq_check.BUILD / "units.json")
    op = source["units"][f"bias-gen-op_{FF}"]
    stamp, vref = op["expected_stamp"], op["measurements"]["vref_m100"]
    bg = (eq_check.SOURCE.parent / "20270101-040954-69e45d2-ff-vfb.txt").read_text().splitlines()
    rows = [line.split() for line in bg]
    kept = [abs(float(row[3]) - vref) <= 1e-3 * vref + 1e-6 for row in rows]
    assert kept.count(False) == 86
    # Every set-aside sample lies above the crossing, where the generator sinks current.
    current = [row[1] if ok else "-5e-05" for row, ok in zip(rows, kept)]
    ops = "Note: Transient op started\nNote: Transient op finished successfully\n"
    found = {"units": []}
    for uid, trace, log in ((BG, bg, ops * bg_ops), (HELD, [f"{row[0]} {i} {row[0]} {vref}" for row, i in zip(rows, current)], ops),
                            (SETTLED, [f"{row[0]} {i} {row[0]} {vref + 14e-6}" for row, i in zip(rows, current)], ops)):
        tree = eq_check.BUILD / "out" / uid
        delivered = deliver(tree, units[uid], stamp, trace)
        (tree / "stdout.bin").write_text("")
        (tree / "stderr.bin").write_text(log)
        found["units"].extend(delivered["units"])
        found["environment"] = delivered["environment"]
    (eq_check.BUILD / "report.json").write_text(json.dumps(found))


def test_substituted_samples_are_set_aside_and_the_rest_compared_with_held(tmp_path, monkeypatch):
    equilibrium_triple(tmp_path, monkeypatch)
    assert eq_check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    units = campaign.read_json(path)["units"]
    bg, held, settled = (units[uid] for uid in (BG, HELD, SETTLED))
    assert (bg["transient_ops"], held["transient_ops"], settled["transient_ops"]) == (86, 1, 1)
    assert len(bg["converged"]["excluded_vfb_v"]) == 86 and bg["converged"]["vref_residual_v"] < 15e-6
    # Under the 10 mV rule of the earlier records the same trace gives four crossings and one bracket.
    assert len(bg["equilibria_vref_nominal_v"]) == 4 and len(bg["vref_gap_brackets"]) == 1
    for unit in (bg, settled):
        assert unit["converged"]["equilibria_v"] == pytest.approx([1.20473], abs=1e-5) and unit["converged"]["gap_brackets"] == []
        assert unit["converged"]["held_max_abs_di_a"] == 0 and unit["converged"]["held_sign_differences"] == 0
    assert settled["converged"]["excluded_vfb_v"] == [] and "held_max_abs_di_a" not in held["converged"]
    assert bg["execution"]["streams"]["stderr.bin"].count("Transient op finished successfully") == 86
    text = path.with_suffix(".md").read_text()
    assert f"| {FF} | 86 | 86 | 14.13 | 1 | 0 | 0.00 | 0 |" in text and f"| {FF} | 1 | 0 | 14.00 | 1 | 0 | 0.00 | 0 |" in text
    assert f"| {FF} | 1 | 1 | 1.20473 |" in text
    assert ("- `bg`: 86 samples set aside, at 1 of 1 verified points, against 86 transient ops in those sweeps' logs. "
            "A sweep has exactly as many of each at 1 of 1 points, and no more samples set aside than transient ops at 1 of 1.") in text
    # A transient op that settled substitutes a sample that stays in.
    assert ("- `settled`: 0 samples set aside, at 0 of 1 verified points, against 1 transient ops in those sweeps' logs. "
            "A sweep has exactly as many of each at 0 of 1 points, and no more samples set aside than transient ops at 1 of 1.") in text
    assert "no converged sample shows the bandgap in another state" in text
    assert "Not established: whether the bandgap has a DC state other than the one these sweeps show." in text
    assert eq_check.recheck(path) == []
    for uid, change, why in (
            (BG, lambda u: u["converged"].update(equilibria_v=[]), "converged samples"),
            (BG, lambda u: u.update(transient_ops=85), "recorded counts"),
            (SETTLED, lambda u: u["execution"]["streams"].update({"stderr.bin": ""}), "solver log does not match"),
            (HELD, lambda u: u["execution"]["outputs"].update({"eq.txt": u["execution"]["outputs"]["eq.txt"].replace("-5e-05", "5e-05", 1)}), "digest")):
        damaged = json.loads(path.read_text())
        change(damaged["units"][uid])
        copy = tmp_path / "damaged.json"
        copy.write_text(json.dumps(damaged))
        assert any(problem.startswith(f"{uid}: ") and why in problem for problem in eq_check.recheck(copy))


def test_an_unmatched_sample_leaves_the_second_state_open(tmp_path, monkeypatch):
    equilibrium_triple(tmp_path, monkeypatch, bg_ops=85)
    assert eq_check.collect() == 0
    md, = campaign.RECORDS.glob("*.md")
    text = md.read_text()
    assert ("against 85 transient ops in those sweeps' logs. A sweep has exactly as many of each at 0 of 1 points, "
            "and no more samples set aside than transient ops at 0 of 1.") in text
    assert "no converged sample shows" not in text
    assert "Not established: whether the samples away from the operating point's vref are a solver artefact or a second bandgap operating state." in text


def test_capacitor_only_groups_need_every_other_section_and_setting_equal():
    def sweep(sections, temp=-40.0, vdd=3.3, rtrim=18):
        return {"point": {"corner_sections": sections, "temp_c": temp, "vdd": vdd}, "params": {"rtrim": rtrim}}
    tt, ff, ss = (sweep(["typical", "res_typical", f"mimcap_{x}"]) for x in ("typical", "ff", "ss"))
    others = [sweep(["typical", "res_ss", "mimcap_ff"]), sweep(["typical", "res_typical", "mimcap_ff"], temp=27.0),
              sweep(["typical", "res_typical", "mimcap_ff"], vdd=3.63), sweep(["typical", "res_typical", "mimcap_ff"], rtrim=4)]
    assert eq_check.capacitor_only_groups([tt, *others, ff, ss]) == [[tt, ff, ss]]
    assert eq_check.capacitor_only_groups([tt, *others]) == []


def test_equilibrium_collect_carries_a_note(tmp_path, monkeypatch):
    equilibrium_pair(tmp_path, monkeypatch)
    assert eq_check.collect("Collected again from the original job.") == 0
    md, = campaign.RECORDS.glob("*.md")
    assert "- **Note**: Collected again from the original job." in md.read_text()
    assert campaign.read_json(md.with_suffix(".json"))["note"] == "Collected again from the original job."


@pytest.mark.parametrize(("uid", "change"), [
    (BG, {"vref_v": 1.214}), (HELD, {"vref_v": 1.203}), (HELD, {"params": {"rtrim": 4, "vref_val": 1.203}}),
    (BG, {"op_unit": "bias-gen-op_ff_-40c_3.63v"}), (HELD, {"source_unit": "bias-gen-eq_ff_-40c_3.63v"}),
    (BG, {"source_sha256": "stale"}), (HELD, {"variant": "bg"}),
])
def test_equilibrium_excludes_drift_from_the_cited_point(tmp_path, monkeypatch, uid, change):
    units = equilibrium_pair(tmp_path, monkeypatch)
    units[uid].update(change)
    (eq_check.BUILD / "units.json").write_text(json.dumps(units))
    assert eq_check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    saved = campaign.read_json(path)["units"]
    assert saved[uid]["status"].startswith("rejected")
    assert saved[HELD if uid == BG else BG]["status"] == "pass"


def test_equilibrium_rechecks_the_source_record_at_collection(tmp_path, monkeypatch):
    equilibrium_pair(tmp_path, monkeypatch)
    source = campaign.read_json(eq_check.SOURCE)
    source["units"][f"bias-gen-op_{FF}"]["measurements"]["vref_m100"] += 0.001
    monkeypatch.setattr(eq_check, "SOURCE", tmp_path / eq_check.SOURCE.name)
    eq_check.SOURCE.write_text(json.dumps(source))
    assert eq_check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    saved = campaign.read_json(path)["units"]
    assert all(saved[uid]["status"].startswith("rejected") for uid in (BG, HELD))


def test_equilibrium_rechecks_deck_settings_and_included_loads(tmp_path, monkeypatch):
    units = equilibrium_pair(tmp_path, monkeypatch)
    deck = eq_check.STAGE / f"{HELD}.spice"
    deck.write_text(deck.read_text().replace(".param vref_val=1.2033067083", ".param vref_val=1.203"))
    units[BG]["includes"]["eth_rx_fe.spice"] = "different"
    (eq_check.BUILD / "units.json").write_text(json.dumps(units))
    assert eq_check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    saved = campaign.read_json(path)["units"]
    assert all("deck does not match" in saved[uid]["status"] for uid in (BG, HELD))


@pytest.mark.parametrize(("experiment", "change"), [
    ("bias-gen-op", {"status": "local"}), ("bias-gen-op", {"point": campaign.typ_point().as_dict()}),
    ("bias-gen-op", {"pdk_stamp": "other", "expected_stamp": "other"}),
    ("bias-gen-op", {"measurements": {"vref_m100": float("nan")}}),
    ("bias-gen-op", {"reference_inputs": {}}), ("bias-gen-op", {"bias_dc_inputs": {}}),
    ("bias-gen-eq", {"expected_stamp": None}), ("bias-gen-eq", {"bias_dc_inputs": {}}),
])
def test_equilibrium_requires_matching_verified_source_units(tmp_path, monkeypatch, experiment, change):
    source = followup_build(tmp_path, monkeypatch, eq_check)
    source["units"] = {k: v for k, v in source["units"].items() if k in (f"bias-gen-op_{FF}", f"bias-gen-eq_{FF}")}
    source["units"][f"{experiment}_{FF}"].update(change)
    monkeypatch.setattr(eq_check, "SOURCE", tmp_path / eq_check.SOURCE.name)
    eq_check.SOURCE.write_text(json.dumps(source))
    with pytest.raises(SystemExit, match=FF):
        eq_check.stage()


def test_recommit_uses_and_records_the_verified_calibration(tmp_path, monkeypatch):
    check = recommit10_check
    source = followup_build(tmp_path, monkeypatch, check)
    (tmp_path / "rcodes.json").write_text('{"tt":0}')
    check.stage()
    units = campaign.read_json(check.BUILD / "units.json")
    assert len(units) == 81
    for name, meta in units.items():
        op = source["units"][meta["source_unit"]]
        assert op["point"]["corner"] == meta["point"]["corner"]
        code = op["rtrim_sweep"]["code"]
        assert code == meta["params"]["rtrim"]
        assert f".param rtrim={code}" in (check.STAGE / f"{name}.spice").read_text().splitlines()

    uid = "recommit10_tt_27c_3.30v"
    assert units[uid]["params"]["rtrim"] == 18
    stamp = source["units"][units[uid]["source_unit"]]["expected_stamp"]
    found = deliver(check.BUILD / "out" / uid, units[uid], stamp)
    (check.BUILD / "report.json").write_text(json.dumps(found))
    units["recommit10_tt_27c_3.63v"]["params"]["rtrim"] = 0
    units["recommit10_tt_27c_2.97v"]["source_sha256"] = "stale"
    deck = check.STAGE / "recommit10_tt_125c_3.30v.spice"
    deck.write_text(deck.read_text().replace(".param rtrim=18", ".param rtrim=0"))
    (check.BUILD / "units.json").write_text(json.dumps(units))
    assert check.collect() == 0
    path, = campaign.RECORDS.glob("*.json")
    saved = campaign.read_json(path)
    assert saved["pdk_variant"] == "gf180mcuD"
    assert saved["source_record"] == check.SOURCE.name
    assert saved["source_sha256"] == campaign.file_sha256(check.SOURCE)
    assert saved["units"][uid]["status"] == "pass"
    for point in ("27c_3.63v", "27c_2.97v", "125c_3.30v"):
        assert "does not match the calibration" in saved["units"][f"recommit10_tt_{point}"]["status"]
    # The one counted point has its own row and each shunt's extrema. The rest are named with their cause.
    text = path.with_suffix(".md").read_text()
    assert "1 of 81 verified" in text and text.count("| tt_27c_3.30v | ") == 1 + recommit10_check.RT_BITS
    assert "| tt_27c_3.30v | 18 | " in text and "### MNrt4: signed minimum / maximum" in text
    assert text.count("\n- recommit10_") == 80 and "- recommit10_tt_27c_3.63v: rejected: ValueError" in text
    assert check.recheck(path) == []
    saved["units"][uid]["measurements"]["rc"] = 0.0007
    path.write_text(json.dumps(saved))
    assert check.recheck(path) == [f"{uid}: the archived scalars do not give the recorded measurements"]
    saved["units"][uid]["execution"]["outputs"]["scalars.txt"] = "m_rf = 1\n"
    path.write_text(json.dumps(saved))
    assert check.recheck(path) == [f"{uid}: an archived output does not match the receipt's digest"]


def test_recommit_margin_is_the_smallest_distance_from_a_d10_limit():
    m = {name: 0.0 for name in recommit10_check.EXTREMA}
    assert recommit10_check.margin(m)[0] == pytest.approx(0.3)  # vdb and vsb may go 0.3 V below the body
    m.update(rt3_vgd_min=-5.9, rt2_vsb_min=-0.25)
    assert recommit10_check.margin(m) == (pytest.approx(0.05), "rt2_vsb_min")
    m["rt4_vgs_max"] = 6.5
    assert recommit10_check.margin(m) == (pytest.approx(-0.5), "rt4_vgs_max")


def test_recommit_rejects_a_code_inconsistent_with_the_source_measurements(tmp_path, monkeypatch):
    check = recommit10_check
    source = campaign.read_json(check.SOURCE)
    source["units"] = {k: u for k, u in source["units"].items() if u.get("rtrim_sweep")}
    tt = source["units"]["bias-gen-op_tt_27c_3.30v"]
    tt["rtrim_sweep"]["code"] = 0
    monkeypatch.setattr(check, "SOURCE", tmp_path / check.SOURCE.name)
    check.SOURCE.write_text(json.dumps(source))
    with pytest.raises(SystemExit, match="no matching verified calibration for tt"):
        check.calibration(tt["expected_stamp"])


@pytest.mark.parametrize("suffix", ["-eq-vref-check", "-recommit10", ""])
def test_record_reservations_preserve_partial_and_concurrent_pairs(tmp_path, monkeypatch, suffix):
    class FixedDateTime(dt.datetime):
        @classmethod
        def now(cls, tz):
            return cls(2027, 1, 1, 12, tzinfo=tz)

    monkeypatch.setattr(dt, "datetime", FixedDateTime)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    campaign.RECORDS.mkdir()
    orphan = campaign.RECORDS / f"20270101-120000-abcdef0{suffix}.json"
    other = campaign.RECORDS / f"20270101-120001-abcdef0{suffix}.md"
    for path in (orphan, other):
        path.write_bytes(b"original")
    # Both writers reserve before either publishes.
    reservations = [campaign.reserve_record({"short": "abcdef0"}, suffix) for _ in range(2)]
    assert len({rid for rid, _, _ in reservations}) == 2
    for rid, bundle, md in reversed(reservations):
        campaign.publish_record(bundle, md, rid, {"record_id": rid})
    assert orphan.read_bytes() == other.read_bytes() == b"original"
    assert not orphan.with_suffix(".md").exists() and not other.with_suffix(".json").exists()
    for rid, bundle, md in reservations:
        assert md.read_text() == campaign.read_json(md.with_suffix(".json"))["record_id"] == rid
        assert not (bundle / campaign.report.INCOMPLETE_MARKER).exists()


SETTLED_RECORD = "20270101-072712-e3f2abf-eq-vref-check.json"


@pytest.mark.parametrize(("check", "name", "job", "count"), [
    (eq_check, "20270101-070416-ee5d7fb-eq-vref-check.json", "klt-sim-1139ecc26d4e", 24),
    (eq_check, SETTLED_RECORD, "klt-sim-ed7c34a4e686", 36),
    (recommit10_check, "20270101-070534-2d702f7-recommit10.json", "klt-sim-84e5876358ac", 81),
])
def test_committed_followup_records_recheck_from_their_receipts(tmp_path, check, name, job, count):
    path = campaign.RECORDS / name
    record = json.loads(path.read_text())
    units = record["units"]
    assert len(units) == count and all(unit["status"] == "pass" for unit in units.values())
    assert {unit["execution"]["job_id"] for unit in units.values()} == {job}
    assert record["pdk_variant"] == "gf180mcuD" and not record["git"]["dirty"]
    assert record["source_sha256"] == campaign.file_sha256(check.SOURCE)
    assert check.recheck(path) == []
    # One changed character of one archived output is found, at its unit.
    uid = sorted(units)[count // 2]
    outputs = units[uid]["execution"]["outputs"]
    outputs["scalars.txt"] = outputs["scalars.txt"].replace("1", "2", 1)
    (tmp_path / name).write_text(json.dumps(record))
    assert check.recheck(tmp_path / name) == [f"{uid}: an archived output does not match the receipt's digest"]


def test_committed_sweeps_have_one_equilibrium_once_substituted_samples_are_set_aside():
    units = json.loads((campaign.RECORDS / SETTLED_RECORD).read_text())["units"]
    by = {variant: [u for u in units.values() if u["variant"] == variant] for variant in eq_check.VARIANTS}
    assert [len(sweeps) for sweeps in by.values()] == [12, 12, 12]
    aside = {variant: [len(u["converged"]["excluded_vfb_v"]) for u in sweeps] for variant, sweeps in by.items()}
    # Every sample away from the operating point's vref is one of the log's substituted transient ops.
    assert aside["bg"] == [u["transient_ops"] for u in by["bg"]] and sum(aside["bg"]) == 101 and max(aside["bg"]) == 86
    assert sum(aside["settled"]) == sum(aside["held"]) == 0 and [u["transient_ops"] for u in by["settled"]] == [1] * 12
    for variant in ("bg", "settled"):
        for unit in by[variant]:
            found = unit["converged"]
            assert len(found["equilibria_v"]) == 1 and found["gap_brackets"] == [] and found["vref_residual_v"] < 25e-6
            assert found["held_sign_differences"] == 0 and found["held_max_abs_di_a"] < 25e-9
            held = units[f"eq-held_{unit['point']['corner_id']}"]
            assert held["equilibria_v"] == pytest.approx(found["equilibria_v"], abs=1e-6)
    assert all(len(u["equilibria_v"]) == 1 for u in by["held"] + by["settled"])
    # The rerun repeats the original job's traces byte for byte.
    first = json.loads((campaign.RECORDS / "20270101-070416-ee5d7fb-eq-vref-check.json").read_text())["units"]
    assert all(units[uid]["execution"]["receipt"]["output_sha256"] == unit["execution"]["receipt"]["output_sha256"]
               and units[uid]["deck_sha256"] == unit["deck_sha256"] for uid, unit in first.items())
    assert {u["execution"]["job_id"] for u in first.values()}.isdisjoint(u["execution"]["job_id"] for u in units.values())


RECORD = campaign.RECORDS / "20270101-033940-702f662.json"


@pytest.fixture(scope="module")
def archived_units():
    return json.loads(RECORD.read_text())["units"]


def test_archived_table_renders_without_a_host_pdk(tmp_path, archived_units):
    out = tmp_path / "points.md"
    subprocess.run([sys.executable, row10_report.__file__, RECORD, out], check=True,
                   env={**os.environ, "GF180_PDK_PATH": str(tmp_path / "absent")})
    table = out.read_text()
    assert "real 162 of 162 pass" in table and "ideal 162 of 162 pass" in table
    for point in campaign.points():
        pid = point.corner_id
        startup = archived_units[f"bias-gen-startup_{pid}"]
        code = archived_units[f"bias-tx-trim_{pid}"]["params"]["rtrim"]
        m = startup["measurements"]
        assert f"| {pid} | {code} | {1e3 * m['f100']:.4g} | {1e3 * m['f10']:.4g} |" in table


@pytest.mark.parametrize("change", [{"params": {"rtrim": 0}}, {"pdk_stamp": "different"}, {"reference_inputs": {}},
                                    {"point": campaign.points()[0].as_dict()}])
def test_an_unmatched_startup_never_supplies_current(archived_units, change):
    point = campaign.typ_point()
    name = f"bias-gen-startup_{point.corner_id}"
    units = {**archived_units, name: {**archived_units[name], **change}}
    values, issue = row10_report.held_reference(point.as_dict(), units, campaign.verified_references(units))
    assert values == ["18", "n/a", "n/a"] and issue


@pytest.mark.parametrize("damage", ["missing", "nan", "short", "unfinished"])
def test_partial_sweeps_keep_observed_negative_excursions(archived_units, monkeypatch, damage):
    point = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [point])
    units = {k: dict(v) for k, v in archived_units.items() if v["point"] == point.as_dict()}
    units[f"bias-tx-trim_{point.corner_id}"]["requested_stop_s"] = 33.1e-6
    trim = units[f"tx-driver-trim_{point.corner_id}"]
    trim["requested_stop_s"] = 26.1e-6
    m = trim["measurements"] = dict(trim["measurements"])
    # Include an unrelated positive minimum and equality at the negative limit.
    m.update(vgd10_100n_c63=-6.19, vgd10_100n_c62=6.5, vgd10_100n_c61=-6.0)
    if damage == "missing":
        del m["vgd100_10n_c0"]
    elif damage == "nan":
        m["vgd100_10n_c0"] = float("nan")
    elif damage == "short":
        m["transient_end"] *= 0.5
    else:
        trim["unfinished"] = "transient stopped"
    table = row10_report.text({"record_id": "test", "units": units})
    assert "1 of 2 sweeps are verified" in table
    assert "| ideal | tt_27c_3.30v | incomplete or unverified | none | 63 | -6.1900 |" in table


def test_vgd_uses_only_the_archived_stop_time(archived_units, monkeypatch):
    point = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [point])
    monkeypatch.setattr(campaign, "stop_time_s", lambda _: pytest.fail("used checkout bench"))
    units = {k: dict(v) for k, v in archived_units.items() if v["point"] == point.as_dict()}
    record = {"record_id": "test", "units": units, "git": {"commit": "a" * 40, "dirty": False}}
    real = units[f"bias-tx-trim_{point.corner_id}"]
    ideal = units[f"tx-driver-trim_{point.corner_id}"]
    ideal["requested_stop_s"] = 26.1e-6

    def pinned_bench(repo, commit, name):
        assert repo == campaign.REPO and commit == record["git"]["commit"]
        assert name == "sim/bias-tx-trim/testbench/tb.json"
        return b'{"analyses":["tran 1n 33100n 0 1n"]}'

    monkeypatch.setattr(campaign.report, "git_blob", pinned_bench)
    assert "2 of 2 sweeps are verified" in row10_report.text(record)
    monkeypatch.setattr(campaign.report, "git_blob", lambda *_: None)
    table = row10_report.text(record)
    assert "1 of 2 sweeps are verified" in table and "no archived stop time" in table
    real["requested_stop_s"] = 34.1e-6
    assert "1 of 2 sweeps are verified" in row10_report.text(record)
    real["requested_stop_s"] = 33.1e-6
    assert "2 of 2 sweeps are verified" in row10_report.text(record)


def test_absent_archived_stamp_is_reported(archived_units, monkeypatch):
    point = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [point])
    units = {k: {key: value for key, value in v.items() if key != "expected_stamp"}
             for k, v in archived_units.items() if v["point"] == point.as_dict()}
    table = row10_report.text({"record_id": "legacy", "units": units})
    assert "missing archived expected PDK stamp" in table and "real 0 of 0 pass" in table
    assert "0 of 2 sweeps are verified" in table


def test_signed_vgd_uses_same_side_for_every_cell_and_direct_fixed_extrema(archived_units):
    m = dict(archived_units["bias-tx-trim_tt_27c_3.30v"]["measurements"])
    m.update(vdb10n_min=0.25, vdb10n_max=5.0, vdb10p_min=-1, vgd10n_min=-5.5, vgd10n_max=0.9)
    for bit in range(6):
        m[f"cell10n{bit}_vdb_min"] = -bit * 0.01
        m[f"cell10n{bit}_vdb_max"] = 1.0 + bit * 0.1
    limits = signed.limits(m, "10n")
    assert limits.pop("Moff10n") == (-5.5, 0.9)
    for bit in range(6):
        assert limits.pop(f"B10n{bit}.Mbank") == pytest.approx((-5.0 - bit * 0.01, 0.75 + bit * 0.1))
    assert not limits
    assert signed.upper(0.850305) == "+0.8504"
    assert signed.upper(-0.850305) == "-0.8503"
    for bad in (None, float("inf"), -1):
        with pytest.raises(ValueError):
            signed.limits({**m, "cell10n2_vdb_max": bad}, "10n")


def test_signed_vgd_reports_device_bounds_and_each_high_code(archived_units):
    assert campaign.file_sha256(signed.SOURCE) == signed.SHA256
    data = {(bias, p.corner_id): archived_units[f"{exp}_{p.corner_id}"]["measurements"]
            for bias, exp in campaign.TRIM_BENCHES.items() for p in campaign.points()}
    table = signed.report(data, "digest", "stamp")
    assert "4536 device-sweeps" in table
    assert "+0.8538 (B10n4.Mbank, res_ss_-40c_2.97v)" in table
    assert "+0.8504 (B10n4.Mbank, mimcap_ff_-40c_2.97v)" in table
    assert "-5.5656 (100n, ff_125c_3.63v)" in table and "-5.5786 (100n, ff_125c_3.63v)" in table
    for bias in ("real", "ideal"):
        for temp in (-40, 27, 125):
            for code in range(60, 64):
                assert f"| {bias} | ff_{temp}c_3.63v | {code} |" in table
    key = "ideal", "ff_27c_3.63v"
    data[key] = {**data[key], "cell100n3_vdb_max": 9, "vgd10p_max": 6.01, "vgd10_100n_c62": -6.01}
    table = signed.report(data, "digest", "stamp")
    assert "ideal, ff_27c_3.63v, B100n3.Mbank, whole sweep, inconclusive bound" in table
    assert "ideal, ff_27c_3.63v, Moff10p, whole sweep, measured excursion" in table
    assert "ideal, ff_27c_3.63v, mode 10, code 62, 100n group minimum" in table


def test_signed_vgd_requires_a_complete_calibrated_deck(archived_units):
    point = campaign.typ_point()
    exp = "bias-tx-trim"
    unit = archived_units[f"{exp}_{point.corner_id}"]
    refs = campaign.verified_references(archived_units)
    tb = campaign.tb_mod.load(SIM / exp / "testbench")
    pdk = campaign.pinned_pdk()

    def check(**change):
        return signed.checked_sweep({**unit, **change}, exp, point, refs, tb, pdk)

    m = check()
    for change in ({"params": {"rtrim": 0}}, {"pdk_stamp": "other"}, {"status": "local"},
                   {"deck_sha256": "other"}, {"measurements": {**m, "transient_end": 1e-6}},
                   {"measurements": {**m, "vgd10_100p_c0": float("nan")}}):
        with pytest.raises(ValueError):
            check(**change)
