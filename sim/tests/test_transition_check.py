"""The reference-code transition walks, their bench and their record (issue #155). No simulator."""

import json
import sys
from importlib import import_module
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    recommit10_check = import_module("bias-gen.recommit10_check")
    imports.setitem(sys.modules, "recommit10_check", recommit10_check)
    tc = import_module("bias-gen.transition_check")

JOB = "klt-sim-0123456789ab"
RECORD = "20270101-092425-b0ed219-transitions.json"


def startup_fragment() -> str:
    return (SIM / tc.EXPERIMENT / "testbench" / tc.FRAGMENT).read_text()


def test_the_closed_walk_takes_every_ordered_pair_once():
    walk = tc.closed_walk()
    pairs = list(zip(walk, walk[1:]))
    assert walk[0] == walk[-1] == 0 and len(pairs) == 32 * 31
    assert set(pairs) == {(a, b) for a in range(32) for b in range(32) if a != b}


@pytest.mark.parametrize("code", [0, 4, 18, 28, 31])
def test_the_pairs_walk_commits_from_reset_then_takes_every_pair_once(code):
    steps = tc.pair_steps(code)
    moves = tc.transitions(steps)
    assert moves[0] == (0, code) and steps[-1].code == code
    assert sorted(moves[1:]) == sorted((a, b) for a in range(32) for b in range(32) if a != b)
    assert {(s.edge_s, s.delays_s) for s in steps} == {(1e-12, (0.0,) * 5)}
    assert tc.times_us(steps)[:3] == [200, 205, 210]


def test_opposing_bits_are_skewed_each_way_and_equal_bits_ripple():
    carry = {s.label: s for s in tc.variants(15, 16)}
    assert carry["1 ps edge"].delays_s == (0.0,) * 5 and carry["10 ns edge"].edge_s == 1e-8
    # 15 to 16: bit 4 rises and bits 0 to 3 fall
    assert carry["rising bits 10 ns late"].delays_s == (0.0, 0.0, 0.0, 0.0, 1e-8)
    assert carry["falling bits 100 ns late"].delays_s == (1e-7, 1e-7, 1e-7, 1e-7, 0.0)
    assert carry["rising bits 10 ns late"].last_edge_s == 1e-8
    up = {s.label: s for s in tc.variants(0, 31)}
    assert up["bit 0 first, bit 4 100 ns late"].delays_s == pytest.approx((0, 25e-9, 50e-9, 75e-9, 100e-9))
    assert up["bit 4 first, bit 0 1 ns late"].delays_s == pytest.approx((1e-9, 0.75e-9, 0.5e-9, 0.25e-9, 0))
    assert len(carry) == len(up) == 1 + len(tc.EDGES_S) + 2 * len(tc.SKEWS_S)
    assert all(s.code == 16 for s in carry.values())


def test_the_edges_walk_takes_each_varied_pair_both_ways_on_every_variant():
    steps = tc.edge_steps(18)
    moves = list(zip(tc.transitions(steps), steps))
    assert moves[0][0] == (0, 18)
    for a, b in tc.VARIED:
        for x, y in ((a, b), (b, a)):
            labels = [s.label for (p, q), s in moves if (p, q) == (x, y)]
            assert labels == [s.label for s in tc.variants(x, y)]
    # the steps between the varied pairs are plain commits
    linking = [(move, s) for move, s in moves if tuple(sorted(move)) not in tc.VARIED]
    assert [move for move, _ in linking] == [(0, 18), (18, 0), (0, 15), (15, 10), (10, 0)]
    assert all(s.label == "1 ps edge" and not s.varied for _, s in linking)
    assert sum(s.varied for s in steps) == len(steps) - len(linking) == 2 * 9 * len(tc.VARIED)
    # starting at a varied pair's first code adds no step to itself
    assert tc.transitions(tc.edge_steps(0))[1] == (0, 31)


def points_of(line: str) -> list[tuple[float, str]]:
    cells = line.replace("+", " ").replace("(", " ").replace(")", " ").split()[4:]
    return [(float(t.removesuffix("u")), v) for t, v in zip(cells[::2], cells[1::2])]


def source_lines(steps) -> dict[int, list[tuple[float, str]]]:
    text = " ".join(tc.sources(steps))
    return {k: points_of(part) for k, part in enumerate(text.split("Vrt")[1:])}


def test_sources_hold_reset_then_place_each_bits_edge_at_its_delay():
    late = tc.Step(16, delays_s=(0.0, 0.0, 0.0, 0.0, 1e-8), label="rising bits 10 ns late")
    bits = source_lines([tc.Step(15), late, tc.Step(15, edge_s=1e-9)])
    hi = "{vdd_val}"
    # bits 0 to 3: up at the first commit, down at 205 us, up again over 1 ns at 210 us
    assert bits[0] == bits[3] == [(0, "0"), (200, "0"), (200.000001, hi), (205, hi), (205.000001, "0"), (210, "0"), (210.001, hi)]
    # bit 4: low through the commit, 10 ns late at 205 us, down over 1 ns at 210 us
    assert bits[4] == [(0, "0"), (205.01, "0"), (205.010001, hi), (210, hi), (210.001, "0")]
    assert tc.sources([tc.Step(0)]) == [line for k in range(5) for line in (f"Vrt{k} rt{k} 0 PWL(0 0", "+ )")]


def test_a_long_walk_is_written_on_continuation_lines():
    lines = tc.sources(tc.pair_steps(18))
    assert max(map(len, lines)) < 400 and sum(line.startswith("Vrt") for line in lines) == 5
    bits = source_lines(tc.pair_steps(18))
    for k, points in bits.items():
        times = [t for t, _ in points]
        assert times == sorted(times) and points[0] == (0, "0")


@pytest.mark.parametrize(("mode", "pin"), [("100", "Vm mode10 0 0"), ("10", "Vm mode10 0 PWL(0 0 10u {vdd_val})")])
def test_the_fragment_holds_the_mode_from_the_ramp_and_replaces_only_the_code_sources(mode, pin):
    text = startup_fragment()
    out = tc.fragment(text, mode, tc.edge_steps(18)).splitlines()
    assert pin in out and sum(line.startswith("Vm ") for line in out) == 1
    assert sum(line.startswith("Vrt") for line in out) == 5 and not any(line.startswith("* then recommits") for line in out)
    assert out[-len(tc.sources(tc.edge_steps(18))):] == tc.sources(tc.edge_steps(18))
    same = lambda lines: [x for x in lines if not x.startswith(("Vrt", "+ ", "Vm ", "* the reference code", "* then recommits", "* reference code 0"))]  # noqa: E731
    assert same(out) == same(text.splitlines())
    with pytest.raises(SystemExit, match="not as expected"):
        tc.fragment("\n".join(same(text.splitlines())), mode, tc.edge_steps(18))


def test_the_bench_times_every_step_and_writes_one_row_each():
    tb = campaign.tb_mod.load(SIM / tc.EXPERIMENT / "testbench")
    steps = tc.edge_steps(18)
    bench = tc.bench(tb, "10", steps)
    a = bench.analyses
    assert f"tran 0.1u {200 + 5 * len(steps)}u" in a and "let c = i(vi10)" in a
    assert "let c = i(vi100)" in tc.bench(tb, "100", steps).analyses
    last = len(steps) - 1
    at = 200 + 5 * last
    assert f"meas tran rf{last} find c at={at + 4.9:g}u" in a
    assert f"let o = (time lt {at}u) + (time ge {at}u)*(abs(c-rf{last})-0.01*rf{last})" in a
    assert f"meas tran rc{last} when o=0 cross=last from={at - 1}u to={at + 4.9:g}u" in a
    assert f"let settle_s[{last}] = tran1.rc{last}-{at}e-6" in a and f"let node_min_v[{last}] = tran1.lo{last}" in a
    assert f"let settle_s = vector({len(steps)})*0-9" in a
    # the table's first vector is its plot's scale, so wrdata names the other four
    assert a[a.index("setplot new"):][-5:] == ["set wr_singlescale", "set numdgt=5",
                                                "wrdata transitions.txt settled_a max_a min_a node_min_v", "set numdgt=10", "setplot tran1"]
    assert bench.measure["transient_end"] == "vecmax(tran1.time)" and bench.checks == {}
    assert set(bench.measure) == {*tc.SCALAR_NAMES, *tc.EXTREMA} and len(tc.EXTREMA) == 60


def row(settle=1e-7, settled=2e-3, high=None, low=None, node=0.0) -> str:
    return " ".join(f"{x:.5e}" for x in (settle, settled, settled if high is None else high, settled if low is None else low, node))


def test_the_table_needs_one_complete_row_per_step():
    good = "\n".join([row(), row(2e-7, 3e-3, 3.1e-3, 1.9e-3, -0.05)]) + "\n"
    assert tc.table(good, 2)[1] == {"settle_s": 2e-7, "settled_a": 3e-3, "max_a": 3.1e-3, "min_a": 1.9e-3, "node_min_v": -0.05}
    for text, why in ((good, "2 table rows for 3 steps"), (good.replace("2.00000e-07", "-9.00000e+00"), "did not run"),
                      (good.replace("2.00000e-07", "nan"), "five finite values"), (good.replace(" 0.00000e+00", ""), "five finite values")):
        with pytest.raises(ValueError, match=why):
            tc.table(text, 3 if "3 steps" in why else 2)


def outputs(meta, rows=None, **scalars) -> dict[str, str]:
    steps = tc.STEPS[meta["kind"]](meta["params"]["rtrim"])
    values = {n: 0.0 for n in tc.EXTREMA} | {"f0": 1.5e-3, "f0_early": 1.5e-3, "rtpre": 0.0,
                                               "transient_end": (200 + 5 * len(steps)) * 1e-6} | scalars
    # a current set by the code alone, settling faster the smaller the step
    level = lambda code: 1.5e-3 + 3e-5 * code  # noqa: E731
    rows = rows or [row(1e-9 * abs(b - a), level(b), max(level(a), level(b)), min(level(a), level(b)), -0.001 * abs(b - a))
                    for a, b in tc.transitions(steps)]
    return {"scalars.txt": "".join(f"m_{k} = {v!r}\n" for k, v in values.items()), tc.TABLE: "\n".join(rows) + "\n"}


def meta_of(kind="pairs", mode="100", code=18) -> dict:
    return {"kind": kind, "mode": mode, "params": {"rtrim": code}}


def test_a_unit_reports_its_first_commit_and_its_limiting_recommits():
    results = tc.derive(meta_of(), outputs(meta_of()))
    s = tc.summary(results)
    assert len(results["steps"]) == 993 and results["arrival_spread"] == pytest.approx(0, abs=1e-5)
    assert (s["first_commit"]["from"], s["first_commit"]["to"]) == (0, 18) and s["first_commit"]["settle_s"] == pytest.approx(18e-9)
    assert s["slowest"]["settle_s"] == pytest.approx(31e-9) and {s["slowest"]["from"], s["slowest"]["to"]} == {0, 31}
    assert s["node_min"]["node_min_v"] == pytest.approx(-0.031) and s["over"]["over"] == pytest.approx(0, abs=1e-5)
    assert s["d10_margin_v"] == pytest.approx(0.3) and s["d10_misses"] == []


def test_overshoot_is_beyond_both_the_start_and_the_settled_value():
    up = {"settled_a": 2e-3, "max_a": 2.1e-3, "min_a": 0.9e-3}
    assert tc.overshoot(up, 1e-3) == pytest.approx((0.05, 0.05))
    # a step down that stays between its ends overshoots neither way
    assert tc.overshoot({"settled_a": 1e-3, "max_a": 2e-3, "min_a": 1e-3}, 2e-3) == pytest.approx((0, 0))


@pytest.mark.parametrize(("change", "why"), [
    ({"transient_end": 5e-4}, "stopped short"), ({"f0_early": 1.4e-3}, "had not settled"), ({"rtpre": 3.3}, "had not settled"),
    ({"rt4_vdb_min": float("nan")}, "missing or not finite")])
def test_a_unit_needs_a_finished_walk_from_a_settled_reset(change, why):
    with pytest.raises(ValueError, match=why):
        tc.derive(meta_of("edges"), outputs(meta_of("edges"), **change))


def test_a_settled_value_that_depends_on_its_origin_shows_as_arrival_spread():
    meta = meta_of("edges")
    rows = outputs(meta)[tc.TABLE].splitlines()
    cells = rows[3].split()
    rows[3] = " ".join([cells[0], f"{1.001 * float(cells[1]):.5e}", *cells[2:]])
    assert tc.derive(meta, outputs(meta, rows))["arrival_spread"] == pytest.approx(1e-3, rel=1e-2)


def deliver(tmp_path, monkeypatch, kind="edges", mode="10"):
    monkeypatch.setattr(tc, "BUILD", tmp_path)
    monkeypatch.setattr(tc, "STAGE", tmp_path / "stage")
    point = campaign.typ_point()
    uid = tc.unit_id(kind, mode, point.corner_id)
    tc.STAGE.mkdir(exist_ok=True)
    deck = tc.STAGE / f"{uid}.spice"
    deck.write_text("\n".join([f".temp {point.temp_c!r}", f".param temp_c={point.temp_c!r}", f".param vdd_val={point.vdd!r}",
                               *(f'.lib "models" {section}' for section in point.corner.sections)]))
    meta = {**meta_of(kind, mode), "deck_sha256": campaign.file_sha256(deck), "point": point.as_dict(), "includes": {}}
    tree = tmp_path / "out" / uid
    tree.mkdir(parents=True)
    for name, text in outputs(meta).items():
        (tree / name).write_text(text)
    entry = {"id": uid, "deck_sha256": meta["deck_sha256"], "status": "pass", "exit_code": 0, "duration_s": 2,
             "outputs": list(tc.OUTPUTS), "missing_outputs": []}
    receipt = {"result": entry, "key": {"deck_sha256": meta["deck_sha256"], "deck": f"{uid}.spice", "includes": {}, "outputs": sorted(tc.OUTPUTS)},
               "output_sha256": {name: campaign.file_sha256(tree / name) for name in tc.OUTPUTS},
               "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": "stamp"}}
    (tree / "unit.json").write_text(json.dumps(receipt))
    worker = {"pdk": {"variant": "gf180mcuD", "stamp_sha256": "stamp"}}
    return uid, meta, {"units": [entry], "environment": {"remote": {"job_id": JOB, "worker_environment": worker}}}, tree


def test_a_counted_unit_is_the_receipts_run_and_rechecks_from_its_archive(tmp_path, monkeypatch):
    uid, meta, found, tree = deliver(tmp_path, monkeypatch)
    read = tc.read_unit(uid, meta, found, "stamp")
    assert read["execution"]["job_id"] == JOB and set(read["execution"]["outputs"]) == set(tc.OUTPUTS)
    with pytest.raises(ValueError, match="worker PDK"):
        tc.read_unit(uid, meta, found, "another stamp")
    unit = {**meta, "status": "pass", "summary": tc.summary(read["results"]), "execution": read["execution"]}
    path = tmp_path / "record.json"

    def problems(change=None):
        record = json.loads(json.dumps({"stamp_sha256": "stamp", "units": {uid: unit}}))
        if change:
            change(record["units"][uid])
        path.write_text(json.dumps(record))
        return tc.recheck(path)

    assert problems() == []
    assert problems(lambda u: u["summary"]["slowest"].update(settle_s=1.0)) == [f"{uid}: the archived outputs do not give the recorded summary"]
    assert problems(lambda u: u["execution"]["outputs"].update({tc.TABLE: "0 0 0 0 0\n"})) == [f"{uid}: an archived output does not match the receipt's digest"]
    assert problems(lambda u: u["execution"]["receipt"]["key"].update(deck_sha256="another")) == [f"{uid}: the receipt is not of the recorded deck"]
    # an altered table is not the run the receipt hashed
    (tree / tc.TABLE).write_text(row() + "\n")
    with pytest.raises(ValueError, match="recorded digest"):
        tc.read_unit(uid, meta, found, "stamp")


def build(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(tc, "BUILD", tmp_path / "transitions")
    monkeypatch.setattr(tc, "STAGE", tmp_path / "transitions" / "stage")
    source = campaign.read_json(recommit10_check.SOURCE)
    snapshot = source["extra_builds"][0]["worker_pdk"]["stamp_text"]
    pdk = campaign.pdk_mod.Pdk("gf180", tmp_path / "gf180mcuD", "gf180mcuD", "test", "models.lib", sources_snapshot=snapshot)
    monkeypatch.setattr(campaign.pdk_mod, "find_pdk", lambda _: pdk)
    return source


def test_stage_writes_both_walks_in_both_modes_at_the_calibrated_code(tmp_path, monkeypatch):
    source = build(tmp_path, monkeypatch)
    tc.stage()
    units = campaign.read_json(tc.BUILD / "units.json")
    request = campaign.read_json(tc.BUILD / tc.REQUEST)
    assert len(units) == len(request["decks"]) == 324
    assert {(u["kind"], u["mode"]) for u in units.values()} == {(k, m) for k in tc.KINDS for m in tc.MODES}
    # long and short decks alternate, so a fleet shard of any size holds both
    assert [units[d["id"]]["kind"] for d in request["decks"]][:4] == ["pairs", "edges", "pairs", "edges"]
    assert all(d["outputs"] == tc.OUTPUTS for d in request["decks"]) and request["options"]["require_pdk_match"] is True
    refs = campaign.verified_references(source["units"])
    for uid, unit in units.items():
        code = refs[unit["point"]["corner"]]["code"]
        mine = f"tr_{unit['kind']}_{unit['mode']}_c{code}.spice"
        assert unit["params"] == {"rtrim": code} and mine in unit["includes"] and tc.FRAGMENT not in unit["includes"]
        assert unit["deck_sha256"] == campaign.file_sha256(tc.STAGE / f"{uid}.spice")
    deck = (tc.STAGE / "tr-pairs-10_ss_125c_2.97v.spice").read_text()
    assert '.include "tr_pairs_10_c27.spice"' in deck and ".param rtrim=27" in deck and "print m_transient_end >> scalars.txt" in deck
    walk = (tc.STAGE / "tr_pairs_10_c27.spice").read_text()
    assert walk == tc.fragment(startup_fragment(), "10", tc.pair_steps(27))
    assert not (tc.STAGE / tc.FRAGMENT).exists()


def test_collect_counts_only_delivered_units_and_the_record_rechecks(tmp_path, monkeypatch):
    source = build(tmp_path, monkeypatch)
    tc.stage()
    units = campaign.read_json(tc.BUILD / "units.json")
    stamp = source["units"]["bias-gen-op_tt_27c_3.30v"]["expected_stamp"]
    rows, ids = [], []
    for uid in ("tr-pairs-10_tt_27c_3.30v", "tr-edges-10_tt_27c_3.30v", "tr-pairs-100_ss_125c_2.97v"):
        tree = tc.BUILD / "out" / uid
        tree.mkdir(parents=True)
        for name, text in outputs(units[uid]).items():
            (tree / name).write_text(text)
        entry = {"id": uid, "deck_sha256": units[uid]["deck_sha256"], "status": "pass", "exit_code": 0, "duration_s": 2,
                 "outputs": list(tc.OUTPUTS), "missing_outputs": []}
        (tree / "unit.json").write_text(json.dumps({
            "result": entry, "key": {"deck_sha256": units[uid]["deck_sha256"], "deck": f"{uid}.spice",
                                     "includes": units[uid]["includes"], "outputs": sorted(tc.OUTPUTS)},
            "output_sha256": {name: campaign.file_sha256(tree / name) for name in tc.OUTPUTS},
            "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": stamp}}))
        rows.append(entry)
        ids.append(uid)
    worker = {"pdk": {"variant": "gf180mcuD", "stamp_sha256": stamp}}
    (tc.BUILD / "report.json").write_text(json.dumps(
        {"units": rows, "environment": {"remote": {"shards": [{"unit_ids": ids, "job_id": JOB, "remote": {"worker_environment": worker}}]}}}))
    assert tc.collect("a note") == 0
    path, = campaign.RECORDS.glob("*-transitions.json")
    record = campaign.read_json(path)
    assert [u for u, v in record["units"].items() if v["status"] == "pass"] == ids
    assert all("results" not in v for v in record["units"].values())
    assert record["units"]["tr-edges-100_tt_27c_3.30v"]["status"].startswith("rejected: ValueError: expected exactly one report entry")
    text = path.with_suffix(".md").read_text()
    assert "- **Units**: 3 of 324 verified" in text and f"- **Fleet jobs**: {JOB}." in text and "- **Note**: a note" in text
    assert "1 of 81 points verified, 992 recommits and 1 first commits timed." in text
    assert "| every recommit (992 pairs) | 992 | 0.0310 (" in text
    assert "| 15 to 16 | rising bits 10 ns late |" in text and "## Not verified" in text
    assert "- Lowest by supply: 3.30 V, -0.0310 V (" in text and "- By transition:" not in text
    assert tc.recheck(path) == []


def test_a_step_that_only_moves_to_a_varied_pair_is_not_one_of_its_variants():
    # at code 28 the walk leaves the first commit by 28 to 0, the pair it later varies
    meta = {**meta_of("edges", "10", 28), "point": {"corner_id": "res_ss_27c_3.30v"}}
    results = tc.derive(meta, outputs(meta))
    assert [(s["from"], s["to"], s["varied"]) for s in results["steps"][:3]] == [(0, 28, False), (28, 0, False), (0, 31, True)]
    text = "\n".join(tc.edges_lines({"unit": {**meta, "results": results}}, "10"))
    assert text.count("| 28 to 0 |") == text.count("| 0 to 28 |") == 9 and "| 28 to 0 | 1 ps edge |" in text


def test_pairs_are_split_by_whether_bits_move_both_ways():
    pairs = [(a, b) for a in range(32) for b in range(32) if a != b]
    assert sum(tc.opposing(a, b) for a, b in pairs) == 570
    assert tc.opposing(15, 16) and tc.opposing(10, 21) and not tc.opposing(0, 31) and not tc.opposing(18, 19)


def test_the_committed_record_rechecks_from_its_receipts(tmp_path):
    path = campaign.RECORDS / RECORD
    record = json.loads(path.read_text())
    units = record["units"]
    assert len(units) == 324 and all(unit["status"] == "pass" for unit in units.values())
    assert len({unit["execution"]["job_id"] for unit in units.values()}) == 12
    assert record["pdk_variant"] == "gf180mcuD" and not record["git"]["dirty"]
    assert record["source_sha256"] == campaign.file_sha256(recommit10_check.SOURCE)
    assert tc.recheck(path) == []
    # One changed character of one archived table is found, at its unit.
    uid = sorted(units)[len(units) // 2]
    outputs = units[uid]["execution"]["outputs"]
    outputs[tc.TABLE] = outputs[tc.TABLE].replace("1", "2", 1)
    (tmp_path / RECORD).write_text(json.dumps(record))
    assert tc.recheck(tmp_path / RECORD) == [f"{uid}: an archived output does not match the receipt's digest"]


def test_the_committed_records_rows_are_the_steps_of_the_walk_that_ran():
    # A row is read as the step the generator puts at its place. The receipt hashes the
    # walk each unit ran, so the generator must still write that walk, byte for byte.
    units = json.loads((campaign.RECORDS / RECORD).read_text())["units"]
    walks = {}
    for unit in units.values():
        name, = (n for n in unit["includes"] if n.startswith("tr_"))
        key = (unit["kind"], unit["mode"], unit["params"]["rtrim"])
        assert name == f"tr_{key[0]}_{key[1]}_c{key[2]}.spice"
        walks.setdefault(key, set()).add(unit["includes"][name])
    assert len(walks) == 16
    for (kind, mode, code), digests in walks.items():
        text = tc.fragment(startup_fragment(), mode, tc.STEPS[kind](code))
        assert digests == {campaign.hashlib.sha256(text.encode()).hexdigest()}
