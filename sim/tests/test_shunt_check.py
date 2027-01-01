"""Direct shunt-release plan, raw transient validation and receipt coverage."""

import hashlib
import json
import sys
from importlib import import_module

import pytest

campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    imports.setitem(sys.modules, "recommit10_check", import_module("bias-gen.recommit10_check"))
    imports.setitem(sys.modules, "transition_check", import_module("bias-gen.transition_check"))
    sh = import_module("bias-gen.shunt_check")


def test_shunt_releases_use_actual_falling_bits():
    for code in sh.CODES:
        for edge, delays in sh.releases(code).values():
            assert set(delays) == {bit for bit in range(5) if code >> bit & 1}
            assert min(delays.values()) == 0 and max(delays.values()) + edge <= 10001
    assert sh.releases(24)["bit4_first"] == (1, {3: 10000, 4: 0})
    assert sh.releases(28)["pair_last"] == (1, {2: 0, 3: 10000, 4: 10000})
    assert sh.releases(25)["uneven_first"] == (1, {0: 10000, 3: 500, 4: 0})
    assert sh.releases(26)["uneven_last"] == (1, {1: 0, 3: 9500, 4: 10000})


def test_plan_covers_m81_both_modes_and_tolerances(tmp_path, monkeypatch):
    # Use the original circuit to check the plan. Later circuit revisions must
    # supply a new baseline before they can reuse the archive.
    stamp, units = sh.plan(campaign.pinned_pdk())
    assert len(units) == 81 * 2 * 4 * 2
    assert sum(u["point"]["vdd"] == 3.63 for u in units.values()) == 27 * 2 * 4 * 2
    p = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [p])
    staged_stamp, staged = sh.plan(campaign.pinned_pdk(), tmp_path)
    assert staged_stamp == stamp and len(staged) == 16
    for uid, meta in staged.items():
        assert meta == units[uid]
        path = tmp_path / f"{uid}.spice"
        assert campaign.file_sha256(path) == meta["deck_sha256"]
        assert all(campaign.file_sha256(tmp_path / name) == value for name, value in meta["includes"].items())
        deck = path.read_text()
        assert f".options reltol={meta['reltol']}" in deck
        assert "foreach step 40p 10p" in deck and "tran 40p 40000p 0 $step" in deck
        assert deck.index("reset") < deck.index("save ") < deck.index("tran ")
        for bit in range(5):
            for j in ("d", "s"):
                assert f"@m.xb.xmnrt{bit}.m0[ib{j}]" in deck.split("save ")[1].splitlines()[0]
        fragment = (tmp_path / f"release_{meta['mode']}_{meta['from']}.spice").read_text()
        assert ("Vm mode10 0 {vdd_val}" if meta["mode"] == "10" else "Vm mode10 0 0") in fragment
        assert "Vrt3 rt3 0 PWL(" in fragment and "Vbvdd bvdd 0 {vdd_val}" in fragment


def sample():
    meta = {"mode": "100", "point": campaign.typ_point().as_dict(), "from": 28, "baseline_a": 0.0028}
    lines = []
    for edge, delays in sh.releases(28).values():
        for ps in sh.STEPS_PS:
            m = dict.fromkeys(sh.measurements("100"), 0.0)
            m.update(tmax_s=ps * 1e-12, pre_a=meta["baseline_a"], rt3_vdb_min=-0.31,
                     rt3_vdb_below_s=1e-9, rt3_ibd_max=55e-9)
            for k, delay in delays.items():
                m[f"rt{k}_area"] = (sh.START_PS + delay + edge / 2) * 1e-12 * meta["point"]["vdd"]
            lines.append([sh.STOP_PS * 1e-12, *m.values()])
    return meta, lines


def raw(lines):
    return "".join(" ".join(map(str, line)) + "\n" for line in lines)


@pytest.mark.parametrize("field,value", [
    ("end_s", 31e-9), ("tmax_s", 1e-9), ("pre_a", 1e-12), ("rt3_area", 0),
    ("rt2_ibs_samples", -125), ("rt4_vgs_max", float("nan")), ("rt3_ibd_max", -1.0),
    ("rt3_vdb_below_s", 0), ("rt3_vsb_below_s", 1e-9), ("rt4_end", -0.32),
])
def test_rejects_incomplete_or_inconsistent_transients(field, value):
    meta, lines = sample()
    rows = sh.parse(meta, raw(lines))
    assert rows["pair_last", 10]["rt3_ibd_max"] == 55e-9
    lines[11][["end_s", *sh.measurements("100")].index(field)] = value
    with pytest.raises(ValueError):
        sh.parse(meta, raw(lines))
    with pytest.raises(ValueError):
        sh.parse(meta, raw(lines[:-1]))


def test_uncertainty_accounts_for_spread_even_without_straddling():
    assert sh.compare([-0.3] * 4) == "inside"
    assert sh.compare([-0.3116, -0.3115, -0.3114, -0.3115]) == "miss"
    assert sh.compare([-0.293, -0.292, -0.291, -0.292]) == "inside"
    assert sh.compare([-0.3001, -0.2999, -0.2998, -0.2998]) == "uncertain"
    assert sh.compare([-0.3001, -0.3015, -0.301, -0.3005]) == "uncertain"


def test_checks_receipts_and_never_counts_an_incomplete_comparison():
    meta, lines = sample()
    point = meta["point"]["corner_id"]
    stamp = "test"
    units = {}
    for tol in sh.TOLS:
        uid = f"shunt-100-28-{tol}_{point}"
        result = {"status": "pass", "exit_code": 0, "id": uid, "deck_sha256": tol,
                  "missing_outputs": [], "outputs": [sh.TABLE]}
        key = {"deck": f"{uid}.spice", "includes": {}, "deck_sha256": tol, "outputs": [sh.TABLE]}
        receipt = {"key": key, "result": result, "output_sha256": {sh.TABLE: hashlib.sha256(raw(lines).encode()).hexdigest()},
                   "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": stamp}}
        run = {"job_id": "klt-sim-1234", "receipt": receipt, "outputs": {sh.TABLE: raw(lines)}}
        units[uid] = {**meta, "reltol": tol, "deck_sha256": tol, "includes": {}, "execution": run}
    summary = sh.results(units, stamp)
    assert "7 misses" in summary and "| rt3_vdb | miss |" in summary
    with pytest.raises(ValueError, match="stamp"):
        sh.results(units, "different")
    run["outputs"][sh.TABLE] += "\n"
    with pytest.raises(ValueError, match="digest"):
        sh.results(units, stamp)
    units[uid] = {"rejected": "missing"}
    assert "0 inside, 0 misses, 0 uncertain" in sh.results(units, stamp)


def test_collect_rebuilds_plan_and_recheck_binds_the_archived_result(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "points", lambda: [campaign.typ_point()])
    monkeypatch.setattr(sh, "CODES", (28,))
    monkeypatch.setattr(sh.tc, "MODES", {"100": ""})
    stage = tmp_path / "stage"
    stage.mkdir()
    stamp, units = sh.plan(campaign.pinned_pdk(), stage)
    uid, meta = next(iter(units.items()))
    _, lines = sample()
    for line in lines:
        line[2] = meta["baseline_a"]
    data = raw(lines)
    tree = tmp_path / "out" / uid
    tree.mkdir(parents=True)
    (tree / sh.TABLE).write_text(data)
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}
    result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": [sh.TABLE],
              "deck_sha256": meta["deck_sha256"], "missing_outputs": []}
    key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": [sh.TABLE]}
    receipt = {"key": key, "result": result, "worker_pdk": pdk,
               "output_sha256": {sh.TABLE: hashlib.sha256(data.encode()).hexdigest()}}
    (tree / "unit.json").write_text(json.dumps(receipt))
    remote = {"job_id": "klt-sim-0123", "worker_environment": {"pdk": pdk}}
    (tmp_path / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": [result]}))
    (tmp_path / sh.REQUEST).write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk}}))
    monkeypatch.setattr(sh.report, "git_provenance", lambda repo: {"commit": "a" * 40})
    path = tmp_path / "test.md"
    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270101-012345-aaaaaaa", None, path))

    def publish(bundle, md, text, record):
        md.write_text(text)
        md.with_suffix(".json").write_text(json.dumps(record))

    monkeypatch.setattr(campaign, "publish_record", publish)
    sh.collect()
    assert "1 of 2 planned" in path.read_text() and "rt3_vdb reached -0.31 V" in path.read_text()
    archive = path.with_suffix(".json")
    sh.recheck(archive)
    saved = json.loads(archive.read_text())
    saved["units"][uid]["from"] = 26
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="differs from plan"):
        sh.recheck(archive)
    # A consistent staged deck, receipt and report cannot substitute a wrong deck.
    deck = stage / f"{uid}.spice"
    deck.write_text(deck.read_text().replace("reltol=1e-3", "reltol=0.1"))
    result["deck_sha256"] = key["deck_sha256"] = campaign.file_sha256(deck)
    (tree / "unit.json").write_text(json.dumps(receipt))
    (tmp_path / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": [result]}))
    sh.collect()
    assert "0 of 2 planned" in path.read_text()
