"""The rtrim driver timing rule (#221): stimuli inside the rule, strict readers and receipt-bound records."""

import functools
import hashlib
import itertools
import json
import re
import sys
from importlib import import_module

import pytest

campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    for name in ("recommit10_check", "transition_check", "shunt_check", "commit_tx_check"):
        imports.setitem(sys.modules, name, import_module(f"bias-gen.{name}"))
    rr = import_module("bias-gen.release_rule")


@functools.cache
def full_plan(group):
    """Composing every deck takes most of this file's time, so the grid and record tests share one plan."""
    return rr.PLAN[group](campaign.pinned_pdk(), None)


@pytest.mark.parametrize("code", rr.CODES)
def test_every_release_is_legal_and_every_order_is_covered(code):
    bits = [k for k in range(5) if code >> k & 1]
    shapes = rr.shapes(code)
    for shape in shapes.values():
        assert list(shape) == bits and min(at for at, _, _ in shape.values()) == 0
        for at, a, b in shape.values():
            assert at <= rr.SKEW_PS and rr.FAST_PS <= a + b <= rr.SLOW_PS
            assert min(a, b) >= rr.FAST_PS / 2  # neither half is steeper than the 10 ns ramp
            assert rr.START_PS + at + a + b < rr.STOP_PS
    fast = [[at for at, _, _ in s.values()] for s in shapes.values() if all(a == b == 5000 for _, a, b in s.values())]
    for order in itertools.permutations(range(len(bits))):
        assert any([starts[i] for i in order] == sorted(set(starts)) for starts in fast)
    assert [0] * len(bits) in fast
    assert len(shapes) == (12 if code == 24 else 28) and len({str(s) for s in shapes.values()}) == len(shapes)


@pytest.mark.parametrize("code", rr.CODES)
def test_the_scan_is_legal_repeatable_and_off_the_lattice(code):
    scan = rr.scan_shapes(code)
    assert scan == rr.scan_shapes(code) and len(scan) == (4 if code == 24 else 12) + rr.SCAN_RANDOM
    for shape in scan.values():
        assert list(shape) == [k for k in range(5) if code >> k & 1]
        for at, a, b in shape.values():
            assert 0 <= at <= rr.SKEW_PS and rr.FAST_PS <= a + b <= rr.SLOW_PS and min(a, b) >= rr.FAST_PS / 2
    assert len({str(s) for s in scan.values()}) == len(scan)
    assert not {str(s) for s in scan.values()} & {str(s) for s in rr.shapes(code).values()}


@pytest.mark.parametrize("group,count", [("release", 27 * 2 * 4 * 2), ("scan", 27 * 2 * 4), ("walk", 81 * 2 * 3), ("emit", 81 * 2 * 2 * 3 * 2)])
def test_plan_covers_its_grid(group, count, tmp_path, monkeypatch):
    point = next(p for p in campaign.points() if p.corner_id == "ss_125c_3.63v")
    _, units, _ = full_plan(group)
    assert len(units) == count
    if group in ("release", "scan"):
        assert {u["point"]["vdd"] for u in units.values()} == {3.63}
        assert len({(u["point"]["corner_id"], u["mode"], u["from"]) for u in units.values()}) == 216
    monkeypatch.setattr(campaign, "points", lambda: [point])
    _, staged, blobs = rr.PLAN[group](campaign.pinned_pdk(), tmp_path)
    for uid, meta in staged.items():
        assert meta == units[uid]
        deck = (tmp_path / f"{uid}.spice").read_text()
        assert hashlib.sha256(deck.encode()).hexdigest() == meta["deck_sha256"]
        mine = [name for name in meta["includes"] if name.startswith("rule_")]
        assert len(mine) == 1 and f'"{mine[0]}"' in deck
        assert {name: hashlib.sha256(blobs[name]).hexdigest() for name in meta["includes"]} == meta["includes"]
        if group in ("release", "scan"):
            assert f".options reltol={meta['reltol']}" in deck and f"foreach step {'40p 10p' if group == 'release' else '40p'}\n" in deck
            assert ("optran 0 0 0 100n 200u 0" in deck) == (meta["reltol"] == "1e-5")
            text = blobs[mine[0]].decode()
            for k in range(5):
                want = f"PWL(0 {{vdd_val}} {{at{k}}} {{vdd_val}} {{at{k}+a{k}}} {{vdd_val/2}} {{at{k}+a{k}+b{k}}} 0)" if meta["from"] >> k & 1 else "0"
                assert f"Vrt{k} rt{k} 0 {want}\n" in text


def test_emit_moves_only_the_reference_edges():
    from harness import testbench
    ct = rr.ct
    pair = {"code100": 41, "code10": 30}
    for mode, kind, stimulus in itertools.product(ct.MODES, ct.KINDS, rr.EMIT_STIMULI):
        source = testbench.load(campaign.SIM / ct.BENCH[mode][0] / "testbench").captured_netlist().decode()
        before = ct.fragment(source, mode, kind, 600.0, 18, pair).splitlines()
        after = rr.emit_fragment(source, mode, kind, 600.0, 18, pair, stimulus).splitlines()
        assert len(before) == len(after)
        moved = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
        assert len(moved) == 5
        ends = []
        for old, new in moved:
            k = int(re.match(r"Vrt(\d) ", new)[1])
            t0, t1 = (float(x) for x in re.findall(r" ([\d.]+)n ", new))
            assert t0 == 100 + rr.STIMULI[stimulus][1][k] / 1000 and t1 - t0 == 20
            assert re.findall(r"\{vdd_val\}|(?<=n )0", old) == re.findall(r"\{vdd_val\}|(?<=n )0", new)
            ends.append(t1)
        assert max(ends) == 130


def test_walk_times_from_the_commit_and_takes_every_pair():
    for stimulus, (edge, delays) in rr.STIMULI.items():
        assert rr.FAST_PS <= edge <= rr.SLOW_PS and 0 <= min(delays) and max(delays) <= rr.SKEW_PS
        steps = rr.walk_steps(18, stimulus)
        assert len(steps) == 993 and len(set(rr.tc.transitions(steps)[1:])) == 992
        # Code 18 raises bit 1 on the first commit, its own delay after 200 us.
        text = " ".join(rr.tc.sources(steps))
        start = 200 + delays[1] * 1e-6
        assert f"{start:.6f}u 0 {start + edge * 1e-6:.6f}u {{vdd_val}}" in text.split("Vrt1 ")[1].split("Vrt2 ")[0]


def sample(code=28, group="release"):
    meta = {"mode": "100", "point": {"vdd": 3.63, "corner_id": "ss_125c_3.63v"}, "from": code, "baseline_a": 0.0028}
    lines = []
    for shape in rr.SHAPES[group](code).values():
        for ps in rr.STEPS_PS if group == "release" else rr.SCAN_STEPS_PS:
            m = dict.fromkeys(rr.measured("100"), 0.0)
            m.update(tmax_s=ps * 1e-12, pre_a=meta["baseline_a"], rt3_vdb_min=-0.2, rt3_ibd_max=3e-9)
            for k in range(5):
                at, a, b = shape.get(k, (-rr.START_PS, 0, 0))
                m[f"rt{k}_area"] = (rr.START_PS + at + 0.75 * a + 0.25 * b) * 1e-12 * 3.63
            lines.append([rr.STOP_PS * 1e-12, *m.values()])
    return meta, lines


def raw(lines):
    return {rr.TABLE: "".join(" ".join(map(str, line)) + "\n" for line in lines)}


def test_release_reader_names_each_transient_and_derives_the_sources():
    meta, lines = sample()
    rows = rr.read_release(meta, raw(lines))
    assert list(rows) == [(name, ps) for name in rr.shapes(28) for ps in rr.STEPS_PS]
    assert all(m["rt4_vsb_min"] == -0.2 and m["rt0_vsb_min"] == 0 for m in rows.values())


def test_scan_reader_and_tables():
    meta, lines = sample(group="scan")
    rows = rr.read_scan(meta, raw(lines))
    assert list(rows) == [(name, 40) for name in rr.scan_shapes(28)]
    with pytest.raises(ValueError):
        rr.read_release(meta, raw(lines))
    text = "\n".join(rr.scan_text({"u": {**meta, "reltol": "1e-3"}}, {"u": rows}))
    assert "| All releases | 44 | 0 / 0 / 440 | -0.2000 |" in text and "| Random | 32 |" in text
    assert "| start 0/6/6 | 0 + 5 + 5 | 6 + 5 + 5 | 6 + 5 + 5 | 1 | 0 | -0.2000 |" in text


@pytest.mark.parametrize("field,value", [
    ("end_s", 30e-9), ("tmax_s", 1e-9), ("pre_a", 0.0028 * 1.001), ("rt3_area", 0), ("rt0_area", 1e-9), ("rt2_ibs_samples", -1),
    ("rt4_vgs_max", float("nan")), ("rt3_ibd_max", -1.0), ("rt3_vdb_below_s", 1e-9), ("rt3_vdb_min", -0.31), ("rt4_end", -0.32),
])
def test_release_reader_refuses_a_bad_transient(field, value):
    meta, lines = sample()
    lines[20][rr.columns("100").index(field)] = value
    with pytest.raises(ValueError):
        rr.read_release(meta, raw(lines))
    with pytest.raises(ValueError, match="transients"):
        rr.read_release(meta, raw(lines[:-1]))


def test_collect_needs_the_receipt_and_recheck_refuses_an_edited_record(tmp_path, monkeypatch):
    point = next(p for p in campaign.points() if p.corner_id == "ss_125c_3.63v")
    monkeypatch.setattr(campaign, "points", lambda: [point])
    monkeypatch.setattr(rr, "BUILD", tmp_path)
    monkeypatch.setattr(rr, "CODES", (28,))
    monkeypatch.setattr(rr.sc.tc, "MODES", {"100": ""})
    here = tmp_path / "release"
    (here / "stage").mkdir(parents=True)
    stamp, units, blobs = rr.release_plan(campaign.pinned_pdk(), here / "stage")
    for name, data in blobs.items():
        (here / "stage" / name).write_bytes(data)
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}
    (here / "rule.request.json").write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk},
                                                        "decks": [{"id": uid} for uid in units]}))
    part, reported = rr.part_dir("release", "0"), []
    for uid, meta in units.items():
        _, lines = sample()
        for line in lines:
            line[rr.columns("100").index("pre_a")] = meta["baseline_a"]
        data = raw(lines)[rr.TABLE]
        tree = part / "out" / uid
        tree.mkdir(parents=True)
        (tree / rr.TABLE).write_text(data)
        result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": [rr.TABLE], "deck_sha256": meta["deck_sha256"],
                  "missing_outputs": [], "duration_s": 41.0}
        key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": [rr.TABLE]}
        (tree / "unit.json").write_text(json.dumps({"key": key, "result": result, "worker_pdk": pdk,
                                                    "output_sha256": {rr.TABLE: hashlib.sha256(data.encode()).hexdigest()}}))
        reported.append(result)
    remote = {"job_id": "klt-sim-0123", "worker_environment": {"pdk": pdk}}
    (part / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": reported}))
    monkeypatch.setattr(rr.report, "git_provenance", lambda repo: {"commit": "a" * 40})
    path = tmp_path / "20270102-012345-aaaaaaa-rule-release.md"
    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270102-012345-aaaaaaa", None, path))

    def publish(bundle, md, text, record):
        md.write_text(text)
        md.with_suffix(".json").write_text(json.dumps(record))

    monkeypatch.setattr(campaign, "publish_record", publish)
    rr.collect("release", "One job was lost.")
    archive = path.with_suffix(".json")
    assert "2 of 2 planned fleet units verified, 0 rejected" in path.read_text()
    assert "| All releases | 28 | 0 / 0 / 280 | -0.2000 |" in path.read_text()
    assert "\nOne job was lost.\n" in path.read_text()
    rr.recheck(archive)
    saved = json.loads(archive.read_text())
    for edit in (lambda u: u.update(baseline_a=1.0), lambda u: u["execution"]["outputs"].update({rr.TABLE: "0\n"}),
                 lambda u: u.update(rejected="also")):
        broken = json.loads(json.dumps(saved))
        edit(broken["units"][uid])
        archive.write_text(json.dumps(broken))
        with pytest.raises(ValueError):
            rr.recheck(archive)
    # An output the receipt does not cover is a rejection, and its releases lose their comparison.
    (part / "out" / uid / rr.TABLE).write_text("0\n")
    rr.collect("release")
    assert "1 of 2 planned fleet units verified, 1 rejected" in path.read_text()
    assert "No release has all four solver settings." in path.read_text()
