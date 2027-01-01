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
    return {"units": [entry], "environment": {"remote": {"worker_environment": worker}}}


@pytest.mark.parametrize("check", [eq_check, recommit10_check])
@pytest.mark.parametrize("split", [False, True])
def test_followup_requires_the_units_worker_variant_and_stamp(tmp_path, monkeypatch, check, split):
    uid, meta, found, _ = followup_unit(tmp_path, monkeypatch, check)
    env = found["environment"]
    worker = env["remote"]["worker_environment"]["pdk"]
    if split:
        env["remote"] = {"shards": [{"unit_ids": [uid], "remote": env["remote"]},
                                    {"unit_ids": ["other"], "worker_environment": {"pdk": dict(worker)}}]}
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
    shard = {"unit_ids": ["ff"], "remote": env["remote"]}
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
BG, HELD = f"eq-bg_{FF}", f"eq-held_{FF}"


def equilibrium_pair(tmp_path, monkeypatch, *, held_vref=None):
    source = followup_build(tmp_path, monkeypatch, eq_check)
    eq_check.stage()
    units = campaign.read_json(eq_check.BUILD / "units.json")
    assert len(units) == 24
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
