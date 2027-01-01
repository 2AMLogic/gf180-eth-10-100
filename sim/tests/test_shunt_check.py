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
        assert deck.index("reset") < deck.index("save ") < deck.index("  tran ")
        # Only the tighter tolerance starts from the longer transient operating point, set after each reset.
        start = "foreach step 40p 10p\n  optran 0 0 0 100n 500u 0\n  save "
        assert deck.count("optran") == deck.count(start) == (meta["reltol"] == "1e-5")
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


def test_summary_counts_only_releases_with_all_four_settings():
    meta, lines = sample()
    point, stamp = meta["point"]["corner_id"], "test"
    at = ["end_s", *sh.measurements("100")].index
    for line in lines[:2]:  # fast: the lowest everywhere.
        line[at("rt3_vdb_min")] = -0.315
    for line in lines[8:10]:  # pair_last: the highest current. The tighter tolerance will move MNrt3 D inside.
        line[at("rt3_ibd_max")] = 60e-9
    units = {}
    for mode, tol in (("100", "1e-3"), ("100", "1e-5"), ("10", "1e-3"), ("10", "1e-5")):
        rows = [list(line) for line in lines]
        if tol == "1e-5":
            for row in rows[8:10]:
                row[at("rt3_vdb_min")], row[at("rt3_vdb_below_s")] = -0.29, 0.0
        if mode == "10":
            for row in rows[:2]:
                row[at("rt3_vdb_min")] = -0.3145
        text = raw(rows)
        uid = f"shunt-{mode}-28-{tol}_{point}"
        result = {"status": "pass", "exit_code": 0, "id": uid, "deck_sha256": tol, "missing_outputs": [],
                  "outputs": [sh.TABLE], "duration_s": 40.0 if mode == "100" else 52.4}
        key = {"deck": f"{uid}.spice", "includes": {}, "deck_sha256": tol, "outputs": [sh.TABLE]}
        receipt = {"key": key, "result": result, "output_sha256": {sh.TABLE: hashlib.sha256(text.encode()).hexdigest()},
                   "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": stamp}}
        run = {"job_id": "klt-sim-12" if mode == "100" else "klt-sim-34", "receipt": receipt, "outputs": {sh.TABLE: text}}
        units[uid] = {**meta, "mode": mode, "reltol": tol, "deck_sha256": tol, "includes": {}, "execution": run}
    both = sh.summary({"record_id": "rid", "stamp_sha256": stamp, "units": units})
    assert ("Largest difference between the two modes in one junction's lowest voltage, same point, release and shape: "
            "0.5 mV over 70 junctions.") in both
    units[f"shunt-10-28-1e-5_{point}"] = {**meta, "mode": "10", "reltol": "1e-5", "rejected": "missing"}
    text = sh.summary({"record_id": "rid", "stamp_sha256": stamp, "units": units})
    assert "between the two modes" not in text
    assert text.startswith("## Generated tables for `rid-shunts`")
    # The 10BASE-T unit has one tolerance, so it adds transients and no comparison.
    assert "| 3.30 | 4 | 3 | 7 | 6 / 1 / 63 |" in text and "| 3.63 | 0 | 0 | 0 | 0 / 0 / 0 |" in text
    assert "Fleet jobs with verified units: 2. Verified transients: 42. A unit took 40 to 52 s on its worker." in text
    assert "| pair_last | — | — | 0 / 1 / 1 | -0.3100 | — | — |" in text
    assert "| fast | — | — | 1 / 0 / 1 | -0.3150 | — | — |" in text and "| bit3_first | — | — | — | — | — | — |" in text
    assert ("| 28→0 | pair_last | 1 ps edges, bit 2 at 0, bit 3 at 10, bit 4 at 10 ns | 0 / 1 / 1 | 0 / 0 / 0 "
            f"| -0.3100 | {point}, 100BASE-TX, MNrt3 D | 60.00 | 1000 |") in text
    assert "| 28→0 | 10ns | 10 ns edges, bit 2 at 0, bit 3 at 0, bit 4 at 0 ns | 1 / 0 / 1 | 0 / 0 / 0 |" in text
    assert "| 24→0 | fast | 1 ps edges, bit 3 at 0, bit 4 at 0 ns | — | — | — | — | — | — |" in text
    assert f"| {point} | 6 / 1 / 7 | -0.3150 | 100BASE-TX, 28→0, fast, MNrt3 D | 60.00 | 1000 |" in text
    assert f"| 27 | 1 / 0 / 1 | 6 / 1 / 63 | -0.3150 | {point}, 100BASE-TX, 28→0, fast, MNrt3 D | 60.00 | 1000 |" in text
    # The archived walk flags 25 points per mode on 28→0, none of them this 3.30 V point.
    assert "| 28→0 | 100BASE-TX | 25 | -0.3203 | 0 / 0 / 0 / 25 | 1 | -0.3150 |" in text
    assert "| 24→0 | 10BASE-T | 13 | -0.3075 | 0 / 0 / 0 / 13 | 0 | — |" in text
    assert f"| MNrt3 D | 6 / 1 / 0 | -0.3150 | {point}, 100BASE-TX, 28→0, fast | 60.00 | 1000 |" in text
    assert "| MNrt4 S | 0 / 0 / 7 | 0.0000 | — | 0.00 | 0 |" in text
    assert "| -0.3150 / 0.0000 | 0.0000 / 0.0000 | 0.00 / 60.00 | 0.00 / 0.00 |" in text
    assert "| Screen | -6 / 6 | -6 / 6 | -6 / 6 | -6.6 / 6.6 | -0.3 / 6.6 | -0.3 / 6.6 | — | — |" in text
    assert "| All compared junctions | 70 | minimum (mV) | 20 | 20 | 0 |" in text
    assert "| Near the screen | 7 | time below (ps) | 1000 | 1000 | 0 |" in text
    assert "on both sides of the screen among the four settings: 1. Uncertain after widening: 1." in text
    for unit in units.values():
        unit.pop("execution", None)
        unit["rejected"] = "missing"
    with pytest.raises(ValueError, match="all four"):
        sh.summary({"record_id": "rid", "stamp_sha256": stamp, "units": units})


def test_collect_adds_the_first_launch_and_recheck_binds_both(tmp_path, monkeypatch):
    monkeypatch.setattr(sh, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "points", lambda: [campaign.typ_point()])
    monkeypatch.setattr(sh, "CODES", (28,))
    monkeypatch.setattr(sh.tc, "MODES", {"100": ""})
    stage = tmp_path / "stage"
    stage.mkdir()
    stamp, units = sh.plan(campaign.pinned_pdk(), stage)
    (base, first_meta), (uid, meta) = units.items()
    assert (first_meta["reltol"], meta["reltol"]) == sh.TOLS
    # The first launch had the same default-tolerance deck and another one at the tighter tolerance.
    _, original = sh.plan(campaign.pinned_pdk(), start={})
    assert original[base] == first_meta and original[uid]["deck_sha256"] != meta["deck_sha256"]
    _, lines = sample()
    for line in lines:
        line[2] = meta["baseline_a"]
    data = raw(lines)
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}

    def receipt_of(name, unit):
        result = {"id": name, "status": "pass", "exit_code": 0, "outputs": [sh.TABLE],
                  "deck_sha256": unit["deck_sha256"], "missing_outputs": [], "duration_s": 41.0}
        key = {"deck": f"{name}.spice", "deck_sha256": unit["deck_sha256"], "includes": unit["includes"], "outputs": [sh.TABLE]}
        return {"key": key, "result": result, "worker_pdk": pdk,
                "output_sha256": {sh.TABLE: hashlib.sha256(data.encode()).hexdigest()}}

    earlier = {"job_id": "klt-sim-4567", "receipt": receipt_of(base, first_meta), "outputs": {sh.TABLE: data}}
    first = {"units": {base: {**first_meta, "execution": earlier}, uid: {**original[uid], "rejected": "ValueError: no DC start"}}}
    monkeypatch.setattr(sh, "first_launch", lambda: first)
    tree = tmp_path / "out" / uid
    tree.mkdir(parents=True)
    (tree / sh.TABLE).write_text(data)
    receipt = receipt_of(uid, meta)
    result, key = receipt["result"], receipt["key"]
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
    text = path.read_text()
    assert "2 of 2 planned" in text and "7 misses" in text and "optran 0 0 0 100n 500u 0" in text
    archive = path.with_suffix(".json")
    saved = json.loads(archive.read_text())
    assert list(saved["units"]) == [uid] and saved["first_launch"] == {"record": sh.FIRST.stem, "sha256": sh.FIRST_SHA256}
    sh.recheck(archive)
    summary = sh.summary(saved)
    assert "| 3.30 | 2 | 2 | 7 | 7 / 0 / 63 |" in summary
    assert "It rejected 1 of 1, counted below" in summary and "ValueError: no DC start (1)" in summary
    assert "| 27 | 0 of 0 | 1 of 1 | 0 of 0 |" in summary and "No unit verified from both starts." in summary
    # Where the first launch also ran the tighter tolerance from DC, the two starts are compared.
    shifted = [list(line) for line in lines]
    columns = ["end_s", *sh.measurements("100")]
    shifted[3][columns.index("rt3_vdb_min")] += 2e-6
    shifted[5][columns.index("rt2_ibs_max")] += 3e-9
    shifted[0][columns.index("pre_a")] *= 1 + 5e-6
    moved = raw(shifted)
    from_dc = receipt_of(uid, original[uid])
    from_dc["output_sha256"][sh.TABLE] = hashlib.sha256(moved.encode()).hexdigest()
    first["units"][uid] = {**original[uid], "execution": {"job_id": "klt-sim-4567", "receipt": from_dc, "outputs": {sh.TABLE: moved}}}
    summary = sh.summary(saved)
    assert "It rejected 0 of 1, counted below" in summary and "Both starts verified at 1 units, 14 transients." in summary
    assert "| Quantity | All | DC start within 10 ppm |" in summary
    assert "| Starting live current from DC against the walk's settled current (ppm) | 5 |" in summary
    assert "| Junction minimum between the starts, any drain or source (µV) | 2 |" in summary
    assert "| Peak model diode current between the starts (nA) | 3 |" in summary
    assert "| Time below the screen between the starts (ps) | 0 |" in summary and "between the two starts: 0." in summary
    # The second launch's archive cannot carry or replace a unit of the first.
    saved["units"][base] = first["units"][base]
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="did not run"):
        sh.recheck(archive)
    del saved["units"][base]
    saved["units"][uid]["from"] = 26
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="differs from plan"):
        sh.recheck(archive)
    # A changed first unit no longer matches the plan either.
    first["units"][base] = {**first_meta, "deck_sha256": "0" * 64, "execution": earlier}
    saved["units"][uid]["from"] = 28
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="differs from plan"):
        sh.recheck(archive)
    first["units"][base] = {**first_meta, "execution": earlier}
    sh.recheck(archive)
    # A consistent staged deck, receipt and report cannot substitute a wrong deck.
    deck = stage / f"{uid}.spice"
    deck.write_text(deck.read_text().replace("reltol=1e-5", "reltol=0.1"))
    result["deck_sha256"] = key["deck_sha256"] = campaign.file_sha256(deck)
    (tree / "unit.json").write_text(json.dumps(receipt))
    (tmp_path / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": [result]}))
    sh.collect()
    assert "1 of 2 planned" in path.read_text()


def test_first_launch_archive_rechecks_and_lost_only_tighter_tolerance_units():
    sh.recheck(sh.FIRST)
    units = sh.first_launch()["units"]
    refused = {uid: unit["rejected"] for uid, unit in units.items() if "rejected" in unit}
    assert len(units) == 81 * 2 * 4 * 2 and len(refused) == 179
    assert all("-1e-5_" in uid and "DC pre-step current differs" in why for uid, why in refused.items())
    assert {units[uid]["point"]["temp_c"] for uid in refused} == {27.0, 125.0}
    # Every default-tolerance unit is there for the second launch to compare against.
    carried = sh.with_first({})
    assert len(carried) == 648 and all(unit["reltol"] == "1e-3" and "execution" in unit for unit in carried.values())


def test_second_launch_completes_the_comparison_and_its_summary_is_generated():
    path = campaign.RECORDS / "20270101-153748-ba509f6-shunts.json"
    sh.recheck(path)
    record = campaign.read_json(path)
    assert record["first_launch"] == {"record": sh.FIRST.stem, "sha256": sh.FIRST_SHA256}
    units = record["units"]
    assert len(units) == 81 * 2 * 4 and all(unit["reltol"] == "1e-5" and "execution" in unit for unit in units.values())
    rows, found = sh.comparisons(sh.with_first(units), record["stamp_sha256"])
    # 26 release shapes over the four codes, two modes, 81 points, ten junctions each, four settings each.
    assert len(found) == 26 * 2 * 81 * 10 and len(rows) == 26 * 2 * 81 * 4
    assert {entry["vdd"] for entry in found if entry["verdict"] != "inside"} == {3.63}
    missed = {entry["point"] for entry in found if entry["verdict"] == "miss"}
    lowest = min(found, key=lambda entry: min(entry["volts"]))
    assert len(missed) == 21 and lowest["case"] == ("ss_125c_3.63v", "100", 28, "uneven_last")
    assert not any(entry["verdict"] != "inside" for entry in found if entry["shape"] in ("10ns", "pair_first", "uneven_first"))
    assert not any(entry["verdict"] != "inside" for entry in found if entry["release"] == "24→0")
    text = (campaign.RECORDS / "20270101-153748-ba509f6-shunts-summary.md").read_text()
    assert text.endswith(sh.summary(record))
    said = " ".join(text.split())
    assert f"below −0.30 V at {len(missed)} of the 27 points at 3.63 V" in said
    assert f"The lowest is −{-min(lowest['volts']):.4f} V." in said
    peak = max(max(entry["amps"]) for entry in found)
    below = max(max(entry["secs"]) for entry in found)
    assert f"current is {1e9 * peak:.2f} nA and the longest time below the screen {1e9 * below:.3f} ns" in said
    assert "| 3.63 | 432 | 432 | 1404 | 752 / 24 / 13264 |" in text and "| 3.30 | 432 | 432 | 1404 | 0 / 0 / 14040 |" in text
    assert "Both starts verified at 469 units, 6102 transients." in text
    assert "| Junction minimum between the starts, any drain or source (µV) | 5724 | 0.4237 |" in text


def test_local_debug_archive_currents_durations_and_classifications():
    archive = json.loads((campaign.RECORDS / "20270101-123635-f9dee39-shunt-debug.json").read_text())
    assert archive["kind"] == "local debug only"
    assert archive["source_sha256"] == sh.tc.SLOT_TIMED_SHA256
    assert archive["columns"] == ["end_s", *sh.measurements("100")]
    settings = {}
    for uid, unit in archive["units"].items():
        receipt = unit["receipt"]
        key, result = receipt["key"], receipt["result"]
        assert campaign.batch.unit_verdict(result) == ("ok", "")
        assert uid == result["id"] == unit["report"]["id"]
        assert key["deck_sha256"] == result["deck_sha256"] == unit["report"]["deck_sha256"] == unit["deck_sha256"]
        assert key["includes"] == unit["includes"]
        raw_table = unit["outputs"][sh.TABLE]
        assert hashlib.sha256(raw_table.encode()).hexdigest() == receipt["output_sha256"][sh.TABLE]
        assert unit["from"] == 28 and unit["point"]["vdd"] == 3.63
        for (shape, ps), m in sh.parse(unit, raw_table).items():
            case = unit["point"]["corner"], unit["mode"], shape
            settings.setdefault(case, {})[unit["reltol"], ps] = m
    assert len(settings) == 28
    misses = set()
    for case, group in settings.items():
        assert len(group) == 4
        for k in sh.BITS:
            for j in ("d", "s"):
                verdict = sh.compare([m[f"rt{k}_v{j}b_min"] for m in group.values()])
                assert verdict != "uncertain"
                if verdict == "miss":
                    misses.add((*case, k, j))
    assert misses == {("sf", mode, shape, k, j) for mode in ("100", "10")
                      for shape in ("fast", "1ns", "pair_last", "uneven_last")
                      for k, j in ((2, "d"), (3, "d"), (3, "s"), (4, "d"), (4, "s"))}
    worst = settings["sf", "100", "pair_last"]["1e-3", 40]
    assert worst["rt4_ibs_max"] * 1e9 == pytest.approx(56.9303, abs=0.0001)
    assert worst["rt4_vsb_below_s"] * 1e12 == pytest.approx(1331.89, abs=0.01)
