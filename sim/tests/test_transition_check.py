"""The reference-code transition walks, their bench and their record (issues #155 and #221)."""

import hashlib
import json
import math
import shutil
import subprocess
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


def test_ripple_labels_and_both_time_origins_follow_the_emitted_edges():
    steps = tc.edge_steps(18)
    bits = source_lines(steps)
    meta = {**meta_of("edges"), "point": {"corner_id": "test"}}
    # The bench subtracts the start of the segment. Set every raw time to 500 ns.
    results = tc.derive(meta, outputs(meta, [row(500e-9)] * len(steps)))
    lines = tc.edges_lines({"unit": {**meta, "results": results}}, "100")
    seen = set()
    for at, step, s in zip(tc.times_us(steps), steps, results["steps"], strict=True):
        if {s["from"], s["to"]} != {0, 28} or not s["varied"]:
            continue
        # Every source starts at (0, 0), followed by pairs of edge endpoints.
        starts = sorted((round((t - at) * 1000, 6), k) for k, points in bits.items()
                        for t, _ in points[1::2] if at <= t < at + tc.SEGMENT_US)
        (first, i), (middle, j), (last, k) = starts
        if last == first:
            continue
        assert [i, j, k] in ([2, 3, 4], [4, 3, 2]) and middle == (first + last) / 2
        skew = last - first
        assert step.first_edge_s == pytest.approx(first * 1e-9)
        assert step.last_edge_s == pytest.approx(last * 1e-9)
        seen.add((s["from"], i, skew))
        label = f"bit {i} first, bit {k} {skew:g} ns late"
        assert s["label"] == label and s["last_edge_s"] == pytest.approx(skew * 1e-9)
        assert s["settle_s"] == pytest.approx((500 - first) * 1e-9)
        prefix = f"| {tc.pair(s)} | {label} | {(500 - first) / 1000:.4f} (test) | {(500 - last) / 1000:.4f} |"
        assert any(line.startswith(prefix) for line in lines)
    assert seen == {(a, bit, ns) for a in (0, 28) for bit in (2, 4) for ns in (0.5, 5, 50)}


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
    assert not any("abs(c-rf" in line for line in a)
    assert f"let boundary = (2*(err[n] gt 0)-1)*0.01*rf{last}" in a
    assert f"let settle_s[{last}] = tran1.rc{last}-{at}e-6" in a and f"let node_min_v[{last}] = tran1.lo{last}" in a
    assert f"let settle_s = vector({len(steps)})*0-9" in a
    # the table's first vector is its plot's scale, so wrdata names the other four
    assert a[a.index("setplot new"):][-5:] == ["set wr_singlescale", "set numdgt=5",
                                                "wrdata transitions.txt settled_a max_a min_a node_min_v", "set numdgt=10", "setplot tran1"]
    assert bench.measure["transient_end"] == "vecmax(tran1.time)" and bench.checks == {}
    assert set(bench.measure) == {*tc.SCALAR_NAMES, *tc.EXTREMA} and len(tc.EXTREMA) == 60


@pytest.mark.simulator
@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not installed")
@pytest.mark.parametrize(("left", "right", "expected_ns"), [
    (1.02028, 0.99481, 491.4452),  # 31 -> 0 in the R1 walk, about 519 ns with absolute error
    (0.97972, 1.00519, 491.4452),
    (1.02000, 0.98000, 601.0840),  # crosses both boundaries, then returns from below
    (1.00000, 1.00000, 0.0),
])
def test_signed_entry_interpolates_the_last_outside_segment(tmp_path, left, right, expected_ns):
    # Explicit samples keep the solver from inserting extra points between the two errors.
    times = [199.9, 200, 200.451084, 200.551084, 200.651084, 204.9, 205]
    values = [1.5, 1, left, right, 1, 1, 1.5]
    lines = ["* walk timing", "R1 a 0 1k", ".control", "setplot new", "set numdgt=12", "let rf0 = 1",
             f"let time = vector({len(times)})", f"let c = vector({len(times)})",
             *(f"let time[{i}] = {t}u" for i, t in enumerate(times)),
             *(f"let c[{i}] = {v}" for i, v in enumerate(values)),
             *tc.signed_entry(0, 200, "204.9u"), "let ns = (rc0-200u)*1e9", "print ns > ns.txt", "quit", ".endc", ".end"]
    (tmp_path / "entry.spice").write_text("\n".join(lines) + "\n")
    subprocess.run(["ngspice", "-b", "entry.spice"], cwd=tmp_path, capture_output=True, check=True, timeout=10)
    assert float((tmp_path / "ns.txt").read_text().split()[-1]) == pytest.approx(expected_ns, abs=0.0001)


def row(settle=1e-7, settled=2e-3, high=None, low=None, node=0.0) -> str:
    return " ".join(f"{x:.5e}" for x in (settle, settled, settled if high is None else high, settled if low is None else low, node))


def test_the_table_needs_one_complete_row_per_step():
    good = "\n".join([row(), row(2e-7, 3e-3, 3.1e-3, 1.9e-3, -0.05)]) + "\n"
    assert tc.table(good, 2)[1] == {"settle_s": 2e-7, "settled_a": 3e-3, "max_a": 3.1e-3, "min_a": 1.9e-3, "node_min_v": -0.05}
    for text, why in ((good, "2 table rows for 3 steps"), (good.replace("2.00000e-07", "-9.00000e+00"), "did not run"),
                      (good.replace("2.00000e-07", "nan"), "five finite values"), (good.replace(" 0.00000e+00", ""), "five finite values"),
                      (row(settled=-1e-3), "step 0 needs a positive settled_a")):
        with pytest.raises(ValueError, match=why):
            tc.table(text, 3 if "3 steps" in why else 2)


def outputs(meta, rows=None, **scalars) -> dict[str, str]:
    steps = tc.STEPS[meta["kind"]](meta["params"]["rtrim"])
    values = {n: 0.0 for n in tc.EXTREMA} | {"f0": 1.5e-3, "f0_early": 1.5e-3, "rtpre": 0.0,
                                               "transient_end": (200 + 5 * len(steps)) * 1e-6} | scalars
    # a current set by the code alone, settling faster the smaller the step
    level = lambda code: 1.5e-3 + 3e-5 * code  # noqa: E731
    rows = rows or [row(s.first_edge_s + 1e-9 * abs(b - a), level(b), max(level(a), level(b)), min(level(a), level(b)), -0.001 * abs(b - a))
                    for (a, b), s in zip(tc.transitions(steps), steps, strict=True)]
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
    ({"f0_early": -0.0015, "f0": -0.0015}, "f0_early must be positive"), ({"rt4_vdb_min": float("nan")}, "missing or not finite")])
def test_a_unit_needs_a_finished_walk_from_a_settled_reset(change, why):
    with pytest.raises(ValueError, match=why):
        tc.derive(meta_of("edges"), outputs(meta_of("edges"), **change))


def test_a_settled_value_that_depends_on_its_origin_shows_as_arrival_spread():
    meta = meta_of("edges")
    rows = outputs(meta)[tc.TABLE].splitlines()
    cells = rows[3].split()
    rows[3] = " ".join([cells[0], f"{1.001 * float(cells[1]):.5e}", *cells[2:]])
    assert tc.derive(meta, outputs(meta, rows))["arrival_spread"] == pytest.approx(1e-3, rel=1e-2)


def stage_sample(tmp_path, monkeypatch, ids):
    """Stage the same points as a small subset of the committed receipt archive."""
    # These fixtures deliver historical receipts. Stage the measurement those workers ran.
    monkeypatch.setattr(tc, "signed_entry", tc.absolute_entry)
    record = campaign.read_json(campaign.RECORDS / RECORD)
    record["units"] = {uid: record["units"][uid] for uid in ids}
    points = [p for p in campaign.points() if any(uid.endswith("_" + p.corner_id) for uid in ids)]
    monkeypatch.setattr(campaign, "points", lambda: points)
    build(tmp_path, monkeypatch)
    tc.stage()
    # Every PVT point has four planned units, even when only one is delivered.
    for uid in campaign.read_json(tc.BUILD / "units.json"):
        record["units"].setdefault(uid, {"status": "rejected: outside sample"})
    return record


def deliver(record):
    """Present the sample's receipts and outputs to collect, with matching report entries."""
    rows, shards = [], []
    for uid, unit in record["units"].items():
        if unit["status"] != "pass":
            continue
        tree = tc.BUILD / "out" / uid
        tree.mkdir(parents=True)
        run = unit["execution"]
        receipt = run["receipt"]
        for name, text in run["outputs"].items():
            (tree / name).write_text(text)
        (tree / "unit.json").write_text(json.dumps(receipt))
        rows.append(receipt["result"])
        shards.append({"unit_ids": [uid], "job_id": run["job_id"], "remote": {"worker_environment": {"pdk": receipt["worker_pdk"]}}})
    found = {"units": rows, "environment": {"remote": {"shards": shards}}}
    (tc.BUILD / "report.json").write_text(json.dumps(found))
    return found


def test_a_counted_unit_is_the_receipts_run_and_rechecks_from_its_archive(tmp_path, monkeypatch):
    uid = "tr-edges-10_tt_27c_3.30v"
    record = stage_sample(tmp_path, monkeypatch, [uid])
    stamp = record["stamp_sha256"]
    found = deliver(record)
    expected = campaign.read_json(tc.BUILD / "units.json")
    meta = expected[uid]
    read = tc.read_unit(uid, meta, found, stamp, expected)
    assert read["execution"]["receipt"] == record["units"][uid]["execution"]["receipt"]
    assert read["execution"]["job_id"] == record["units"][uid]["execution"]["job_id"]
    assert set(read["execution"]["outputs"]) == set(tc.OUTPUTS)
    with pytest.raises(ValueError, match="worker PDK"):
        tc.read_unit(uid, meta, found, "another stamp", expected)
    path = tmp_path / "record.json"

    def problems(change):
        copy = json.loads(json.dumps(record))
        change(copy["units"][uid])
        path.write_text(json.dumps(copy))
        return tc.recheck(path)

    assert problems(lambda u: u["summary"]["slowest"].update(settle_s=1.0)) == [f"{uid}: the archived outputs do not give the recorded summary"]
    assert problems(lambda u: u["execution"]["outputs"].update({tc.TABLE: "0 0 0 0 0\n"})) == [f"{uid}: an archived output does not match the receipt's digest"]
    assert problems(lambda u: u["execution"]["receipt"]["key"].update(deck_sha256="another")) == [f"{uid}: the receipt is not of the recorded deck"]
    record["source_sha256"] = "another"
    path.write_text(json.dumps(record))
    assert tc.recheck(path) == ["the record does not match the calibration source"]
    # an altered table is not the run the receipt hashed
    (tc.BUILD / "out" / uid / tc.TABLE).write_text(row() + "\n")
    with pytest.raises(ValueError, match="recorded digest"):
        tc.read_unit(uid, meta, found, stamp, expected)


def check_rejections(tmp_path, record, reasons, good, unexpected=()):
    """Both readers must reject the same bad units and continue to the good one."""
    deliver(record)
    archive = tmp_path / "archive.json"
    archive.write_text(json.dumps(record))
    problems = tc.recheck(archive)
    assert len(problems) == len(reasons)
    for uid, why in reasons.items():
        assert any(p.startswith(uid + ":") and why in p for p in problems), problems
    assert tc.collect() == 0
    path, = campaign.RECORDS.glob("*-transitions.json")
    collected = campaign.read_json(path)
    units = collected["units"]
    assert collected.get("unexpected_units", []) == list(unexpected)
    assert [u for u, v in units.items() if v["status"] == "pass"] == [good]
    assert units[good]["summary"] == tc.summary(tc.derive(units[good], units[good]["execution"]["outputs"]))
    for uid, why in reasons.items():
        if uid in unexpected:
            assert uid not in units and uid in path.with_suffix(".md").read_text()
            continue
        status = units[uid]["status"]
        assert status.startswith("rejected:") and why in status
    assert tc.recheck(path) == []


def test_collect_and_recheck_bind_metadata_and_receipts_to_the_calibrated_walk(tmp_path, monkeypatch):
    a, b = "tr-edges-100_sf_125c_3.63v", "tr-edges-10_sf_125c_3.63v"
    kind, source = "tr-pairs-100_sf_125c_3.63v", "tr-pairs-10_sf_125c_3.63v"
    digest, code = "tr-edges-100_tt_27c_3.30v", "tr-edges-10_tt_27c_3.30v"
    walk, deck = "tr-pairs-100_tt_27c_3.30v", "tr-pairs-10_tt_27c_3.30v"
    original, renamed = "tr-edges-100_ss_27c_2.97v", "tr-other-100_ss_27c_2.97v"
    good = "tr-edges-10_ss_27c_2.97v"  # one of the 13 summaries whose slowest step changes
    reasons = {a: "mode", b: "mode", kind: "kind", source: "source_unit", digest: "source_sha256",
               code: "params", walk: "includes", deck: "deck_sha256"}
    record = stage_sample(tmp_path, monkeypatch, [*reasons, original, good])
    units = record["units"]
    units[a]["mode"], units[b]["mode"] = units[b]["mode"], units[a]["mode"]
    units[kind]["kind"] = "edges"
    units[source]["source_unit"] = units[digest]["source_unit"]  # same code, wrong process
    units[digest]["source_sha256"] = "0" * 64
    units[code]["params"]["rtrim"] += 1

    # Even a consistent receipt and staged file must be the expected walk and live current.
    name = "tr_pairs_100_c18.spice"
    path = tc.STAGE / name
    path.write_bytes((tc.STAGE / "tr_pairs_10_c18.spice").read_bytes())
    units[walk]["includes"][name] = campaign.file_sha256(path)
    units[walk]["execution"]["receipt"]["key"]["includes"][name] = campaign.file_sha256(path)
    path = tc.STAGE / f"{deck}.spice"
    path.write_text(path.read_text().replace("let c = i(vi10)", "let c = i(vi100)"))
    units[deck]["deck_sha256"] = campaign.file_sha256(path)
    for field in ("result", "key"):
        units[deck]["execution"]["receipt"][field]["deck_sha256"] = campaign.file_sha256(path)

    staged = campaign.read_json(tc.BUILD / "units.json")
    for uid, field in reasons.items():
        staged[uid][field] = units[uid][field]
    # A matching PVT suffix, result ID and deck basename alone cannot qualify a new ID.
    for mapping in (units, staged):
        mapping[renamed] = mapping.pop(original)
    receipt = units[renamed]["execution"]["receipt"]
    receipt["result"]["id"] = renamed
    receipt["key"]["deck"] = receipt["result"]["deck"] = f"{renamed}.spice"
    (tc.STAGE / f"{original}.spice").rename(tc.STAGE / f"{renamed}.spice")
    reasons[renamed] = "unexpected transition unit ID"
    reasons[original] = "missing"
    (tc.BUILD / "units.json").write_text(json.dumps(staged))
    check_rejections(tmp_path, record, reasons, good, [renamed])


def test_bad_denominators_are_rejected_per_unit_even_with_matching_output_digests(tmp_path, monkeypatch):
    early, settled, good = "tr-edges-100_tt_27c_3.30v", "tr-pairs-10_tt_27c_3.30v", "tr-edges-10_tt_27c_3.30v"
    record = stage_sample(tmp_path, monkeypatch, [early, settled, good])
    for uid, name in ((early, "scalars.txt"), (settled, tc.TABLE)):
        execution = record["units"][uid]["execution"]
        lines = execution["outputs"][name].splitlines()
        if uid == early:
            i = next(i for i, line in enumerate(lines) if line.startswith("m_f0_early ="))
            lines[i] = "m_f0_early = 0"
        else:
            cells = lines[3].split()
            cells[1] = "0"
            lines[3] = " ".join(cells)
        text = "\n".join(lines) + "\n"
        execution["outputs"][name] = text
        execution["receipt"]["output_sha256"][name] = hashlib.sha256(text.encode()).hexdigest()
    check_rejections(tmp_path, record, {early: "f0_early", settled: "step 3 needs a positive settled_a"}, good)


def build(tmp_path, monkeypatch):
    monkeypatch.setattr(campaign, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "RECORDS", tmp_path / "records")
    monkeypatch.setattr(tc, "BUILD", tmp_path / "transitions")
    monkeypatch.setattr(tc, "STAGE", tmp_path / "transitions" / "stage")
    source = campaign.read_json(recommit10_check.SOURCE)
    snapshot = source["extra_builds"][0]["worker_pdk"]["stamp_text"]
    config = campaign.read_json(SIM / "pdk.json")
    pdk = campaign.pdk_mod.Pdk("gf180", tmp_path / "gf180mcuD", "gf180mcuD", "test",
                               config["model_lib"], config["design_include"], sources_snapshot=snapshot)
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


def test_deleting_the_slowest_unit_cannot_shrink_the_grid(tmp_path, monkeypatch):
    missing = "tr-pairs-100_ss_125c_2.97v"
    good = "tr-pairs-100_ss_27c_2.97v"
    record = stage_sample(tmp_path, monkeypatch, [missing, good])
    deliver(record)  # even a matching receipt cannot replace an absent plan entry
    assert record["units"][missing]["summary"]["slowest"]["settle_s"] == pytest.approx(0.4810e-6)
    path = tc.BUILD / "units.json"
    staged = campaign.read_json(path)
    del staged[missing]
    path.write_text(json.dumps(staged))
    assert tc.collect() == 0
    archive, = campaign.RECORDS.glob("*-transitions.json")
    text = archive.with_suffix(".md").read_text()
    assert "1 of 8 verified" in text and "Incomplete grid" in text and "0.4705 (" in text
    assert f"- {missing}: rejected: missing from units.json" in text
    units = campaign.read_json(archive)["units"]
    assert set(units) == set(record["units"])
    assert units[missing]["point"]["corner_id"] == "ss_125c_2.97v"
    assert tc.recheck(archive) == []  # every omission has a reason

    del record["units"][missing]
    edited = tmp_path / "edited.json"
    edited.write_text(json.dumps(record))
    assert tc.recheck(edited) == [f"{missing}: missing planned unit"]
    record["units"][missing] = {}
    edited.write_text(json.dumps(record))
    assert tc.recheck(edited) == [f"{missing}: expected pass or an explicit rejection reason"]


def test_replay_uses_the_recorded_revision_but_collection_checks_live_inputs(tmp_path, monkeypatch):
    uid = "tr-edges-100_tt_-40c_3.63v"
    sample = stage_sample(tmp_path, monkeypatch, [uid])
    deliver(sample)
    tc.collect()
    archive, = campaign.RECORDS.glob("*-transitions.json")
    record = campaign.read_json(archive)
    assert record["units"][uid]["status"] == "pass"
    assert tc.recheck(archive) == []

    # Model a different revision, even with its short SHA and record ID changed
    # consistently. All other inputs (including the calibration) still exist.
    other = "a" * 40
    original_blob = tc.report.git_blob

    def pinned(root, commit, name):
        if commit == other:
            data = (root / name).read_bytes()
            return data + b"\n* older bias circuit\n" if name == "design/netlist/bias_gen.spice" else data
        return original_blob(root, commit, name)

    monkeypatch.setattr(tc.report, "git_blob", pinned)
    record["git"].update(commit=other, short=other[:7])
    record["record_id"] = record["record_id"][:-7] + other[:7]
    edited = tmp_path / "edited.json"
    edited.write_text(json.dumps(record))
    assert "does not match the calibration" in tc.recheck(edited)[0]
    monkeypatch.setattr(tc.report, "git_blob", lambda *_: None)
    assert "unavailable" in tc.recheck(edited)[0]
    # The original fleet archive also works in a shallow checkout.
    edited.write_text(json.dumps(sample))
    assert tc.recheck(edited) == []
    fake = {**sample["git"], "commit": sample["git"]["short"] + "0" * 33}
    with pytest.raises(ValueError, match="does not match the revision"):
        tc.recorded_plan({**sample, "git": fake})
    monkeypatch.setattr(tc.report, "git_blob", original_blob)

    # A later change to a load invalidates collection of the old staged deck.
    # Neither the new archive nor the original one should read the changed file.
    original_read = Path.read_bytes
    tx = campaign.REPO / "design/netlist/tx_line_driver.spice"

    def changed(path):
        data = original_read(path)
        return data + b"\n* load edited\n" if path.resolve() == tx else data

    monkeypatch.setattr(Path, "read_bytes", changed)
    assert tc.recheck(archive) == tc.recheck(edited) == []
    tc.collect()
    latest, = set(campaign.RECORDS.glob("*-transitions.json")) - {archive}
    assert "includes differs" in campaign.read_json(latest)["units"][uid]["status"]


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


def test_solver_note_uses_the_fleet_minima_on_the_simultaneous_release():
    units = campaign.read_json(campaign.RECORDS / RECORD)["units"]
    note = (campaign.RECORDS / RECORD.replace(".json", "-sensitivity.md")).read_text()
    for point in ("tt_-40c", "sf_125c"):
        uid = f"tr-edges-100_{point}_3.63v"
        unit = units[uid]
        results = tc.derive(unit, unit["execution"]["outputs"])
        steps = results["steps"]
        release = steps[60]  # 500 us, row 61 in the sensitivity note
        assert (release["from"], release["to"], release["label"]) == (28, 0, "1 ps edge")
        assert release["node_min_v"] == min(s["node_min_v"] for s in steps)
        vdb = results["extrema"]["rt3_vdb_min"]
        assert release["node_min_v"] == pytest.approx(vdb, abs=5e-7)
        assert f"| `{uid}` | −{abs(vdb):.7f} |" in note


def test_skew_correction_reproduces_the_rows_and_summary_from_the_archived_tables():
    archive = campaign.read_json(campaign.RECORDS / RECORD)
    correction = (campaign.RECORDS / RECORD.replace(".json", "-corrected.md")).read_text()
    edges = {u: v for u, v in archive["units"].items() if v["kind"] == "edges"}
    changed = []
    for uid, unit in edges.items():
        unit["results"] = tc.derive(unit, unit["execution"]["outputs"])
        slow = tc.summary(unit["results"])["slowest"]
        if slow != unit["summary"]["slowest"]:
            changed.append(f"| `{uid}` | {tc.pair(slow)} | {slow['label']} | {tc.us(slow['settle_s'])} |")
    assert len(changed) == 13 and "\n".join(changed) in correction
    for mode in tc.MODES:
        rows = [line for line in tc.edges_lines(edges, mode) if line.startswith(("| 0 to 28 | bit", "| 28 to 0 | bit"))]
        assert len(rows) == 12 and "\n".join(rows) in correction
    for ns in (0.5, 1, 5, 10, 50, 100):
        group = [(v["mode"], s) for v in edges.values() for s in v["results"]["steps"]
                 if s["varied"] and math.isclose(s["last_edge_s"], ns * 1e-9)]
        assert len(group) == 2 * 81 * 2 * (2 if ns in (0.5, 5, 50) else 6)
        tx, ten = (tc.us(max(s["settle_s"] for m, s in group if m == mode)) for mode in ("100", "10"))
        over, under = (100 * max(s[k] for _, s in group) for k in ("over", "under"))
        assert f"| {ns} ns | {tx} | {ten} | {over:.2f} / {under:.2f} |" in correction
