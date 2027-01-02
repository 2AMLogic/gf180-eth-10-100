"""First emission after a commit: stimulus, sample points, screens and receipt coverage."""

import hashlib
import json
import sys
from importlib import import_module

import pytest

campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    for name in ("recommit10_check", "transition_check", "shunt_check", "commit_tx_check"):
        imports.setitem(sys.modules, name, import_module(f"bias-gen.{name}"))
    fe = import_module("bias-gen.first_emission_check")

POST = {"rtrim": 18, "code100": 30, "code10": 29}


def source(pattern):
    from harness import testbench
    return testbench.load(campaign.SIM / fe.ct.BENCH[fe.PATTERNS[pattern]][0] / "testbench").captured_netlist().decode()


def unit(kind="first", pattern="mlt3", wait=500.0):
    """A unit's plan entry, deck text and fragment, without composing the whole deck."""
    meta = {"kind": kind, "pattern": pattern, "mode": fe.PATTERNS[pattern], "wait_ns": wait, "from": fe.codes(kind, POST), "codes": POST,
            "timing": fe.schedule(pattern, wait), "before_a": 2e-3, "after_a": 2.4e-3, "fragment": "f.spice"}
    deck = "\n".join(['.include "f.spice"', ".param code100=30", ".param code10=29", *fe.analyses(pattern, wait)])
    return meta, deck, fe.fragment(source(pattern), kind, pattern, wait, POST)


def readings(meta, **over):
    """A passing set of scalars."""
    s, lobes = meta["timing"], fe.LOBES[meta["pattern"]]
    peak = 1.0 if meta["mode"] == "100" else 2.5
    m = dict(dis_max=1e-5, dis_min=-1e-5, armed_max=1e-7, armed_min=-1e-7, ref_pre=meta["before_a"], ref_at_en=meta["after_a"], ref_late=meta["after_a"],
             t_ready=4.5e-7, t_emit=(s["pattern"] + 4) * 1e-9, rest=1e-6, transient_end=s["end"] * 1e-9)
    for name, lobe in lobes.items():
        m.update({f"enter_{name}": (s["pattern"] + lobe.start + 5) * 1e-9, name: lobe.sign * peak})
    m.update(over)
    return {k: m[k] for k in fe.names(meta["pattern"])}


def text(m):
    return "".join(f"m_{k} = {v!r}\n" for k, v in m.items())


@pytest.mark.parametrize("pattern", fe.PATTERNS)
@pytest.mark.parametrize("kind", fe.KINDS)
def test_each_fragment_commits_requests_and_emits_as_described(kind, pattern):
    for wait in fe.WAITS_NS:
        meta, deck, frag = unit(kind, pattern, wait)
        fe.check_deck("u", meta, deck, frag)
        # Every line but the driven sources is the committed bench's.
        driven = ("Vrt", "Btb", "Vt1", "Vmode", "Ven", "Vpon", "Vnon")
        keep = lambda t: [l for l in t.splitlines() if not l.startswith(("*", *driven))]
        assert keep(frag) == keep(source(pattern))
        pins = {pin: fe.highs(fe.waveform(frag, pin)) for pin in ("pon", "non")}
        before = {pin: [p for p in v if p[0] < 100 + wait] for pin, v in pins.items()}
        assert before["non"][0] == (130, 230)  # a whole link pulse is requested while TX is disabled
        assert before["pon"] and max(b for v in before.values() for _, b in v) > 100 + wait - fe.REQUEST_END_NS - 51
        # the two inputs are never requested together
        every = sorted(p for v in pins.values() for p in v)
        assert all(b <= c for (_, b), (c, _) in zip(every, every[1:]))
    changed = sum((meta["from"][k] ^ POST[k]).bit_count() for k in POST)
    assert changed == {"first": sum(v.bit_count() for v in POST.values()), "recommit": 12 + 3, "skewed": 17}[kind]


def test_link_pattern_is_two_pulses_one_flp_position_apart():
    _, _, frag = unit("first", "link", 600.0)
    emitted = [p for p in fe.highs(fe.waveform(frag, "non")) if p[0] > 700]
    assert emitted == [(740, 840), (740 + 62500, 840 + 62500)]
    assert not [p for p in fe.highs(fe.waveform(frag, "pon")) if p[0] > 700]


def test_skewed_commit_spreads_every_field_over_the_same_span():
    _, _, frag = unit("skewed", "mlt3")
    assert [fe.waveform(frag, f"rt{k}")[1][0] for k in range(5)] == [100, 125, 150, 175, 200]
    assert [fe.waveform(frag, f"t10_{k}")[1][0] for k in range(6)] == [100, 120, 140, 160, 180, 200]
    assert {p[2][0] - p[1][0] for p in (fe.waveform(frag, f"rt{k}") for k in range(5))} == {10}


def test_deck_check_refuses_a_changed_stimulus_or_measurement():
    meta, deck, frag = unit("skewed", "manchester", 600.0)
    line = lambda name: next(l for l in frag.splitlines() if l.startswith(f"V{name} "))
    for bad in (frag.replace(line("rt1"), fe.bit_source("rt1", 18, 18, 1, 5, "skewed")),  # the bit does not switch
                frag.replace(line("rt4"), line("rt4").replace("200n", "180n")),  # a shorter skew
                frag.replace(line("en"), line("en").replace("700n", "690n")),  # an earlier enable
                frag.replace(line("non"), "Vnon non 0 PWL(0 0 739.5n 0 740.5n {vdd_val} 789.5n {vdd_val} 790.5n 0)"),  # no request in the wait
                frag.replace("Vmode mode10 0 {vdd_val}", "Vmode mode10 0 0")):
        assert bad != frag
        with pytest.raises(ValueError):
            fe.check_deck("u", meta, deck, bad)
    for old, new in (("dis_max MAX v(mdi) FROM=20n TO=700n", "dis_max MAX v(mdi) FROM=20n TO=699n"),
                     ("ref_at_en FIND i(vi10) AT=700n", "ref_at_en FIND i(vi100) AT=700n"), ("enter_first_n + 25n", "enter_first_n + 20n")):
        assert deck.count(old) == 1
        with pytest.raises(ValueError, match="does not hold"):
            fe.check_deck("u", meta, deck.replace(old, new), frag)


def test_sample_points_are_the_committed_graders():
    from measure import tx_waveform
    limits = tx_waveform.Limits10.load()
    step = 0.1
    t = [k * step * 1e-9 for k in range(int(3000 / step))]

    def trace(edges):  # (time in ns, level reached), on 4 ns edges
        out, k, level = [], 0, 0.0
        for x in (y * 1e9 for y in t):
            while k < len(edges) and x >= edges[k][0] + 2:
                level, k = edges[k][1], k + 1
            out.append(level + (edges[k][1] - level) * (x - edges[k][0] + 2) / 4 if k < len(edges) and x > edges[k][0] - 2 else level)
        return out
    data = [(500 + 50 * k, 2.5 if k % 2 == 0 else -2.5) for k in range(8)] + [(900, 0.0), (2000, 2.5), (2100, 0.0)]
    found = tx_waveform.measure_10baset(t, trace(data), limits)
    first_n = found.halfbits[0]  # the half-bit from idle bounds no plateau there; the next is this bench's first_n
    assert round((first_n.t_sample - first_n.t_enter) * 1e9, 3) == fe.LOBES["manchester"]["first_n"].sample == fe.LOBES["manchester"]["first_p"].sample
    assert first_n.t_enter * 1e9 == pytest.approx(550, abs=0.01)  # the zero crossing
    pulse, = found.pulses
    assert round((pulse.t_sample - pulse.t_enter) * 1e9, 3) == fe.LOBES["link"]["pulse_1"].sample
    assert pulse.t_enter * 1e9 == pytest.approx(2000, abs=0.01)  # the 1.25 V crossing
    assert {l.sample for l in fe.LOBES["mlt3"].values()} == {fe.ct.SAMPLE_NS}


@pytest.mark.parametrize("pattern", fe.PATTERNS)
def test_each_screen_fails_on_its_own_reading(pattern):
    meta, _, _ = unit("first", pattern)
    good = fe.grade(meta, fe.scalars(meta, text(readings(meta))))
    assert fe.passes({"grade": good}) and good["settle_s"] == pytest.approx(350e-9) and good["enable_to_emit_s"] == pytest.approx(44e-9)
    after = meta["after_a"]
    cases = [("inhibited", {"dis_max": 0.011}), ("inhibited", {"dis_min": -0.011}), ("ready", {"ref_at_en": 1.011 * after}),
             # in the band at enable, but leaving it again afterwards
             ("ready", {"t_ready": (meta["timing"]["enable"] + 5) * 1e-9})]
    for name in fe.GRADED[pattern]:
        v = readings(meta)[name]
        cases += [("in_window", {name: -v}), ("in_window", {name: 0.8 * v}), ("in_window", {name: 1.2 * v})]
    for screen, over in cases:
        g = fe.grade(meta, fe.scalars(meta, text(readings(meta, **over))))
        assert [k for k in ("inhibited", "ready", "in_window") if not g[k]] == [screen], over


@pytest.mark.parametrize("over,why", [
    ({"ref_pre": 2.03e-3}, "ref_pre"), ({"ref_late": 2.35e-3}, "ref_late"), ({"transient_end": 1e-9}, "short"), ({"t_emit": 5.9e-7}, "t_emit"),
    ({"enter_first_p": 7.0e-7}, "enter_first_p"), ({"first_n": float("nan")}, "not finite"),
])
def test_a_run_must_start_and_end_on_the_walks_currents(over, why):
    meta, _, _ = unit()
    with pytest.raises(ValueError, match=why):
        fe.scalars(meta, text(readings(meta, **over)))


def test_the_walk_arrives_at_the_provisioned_code_from_every_other_code():
    for mode, slowest in (("100", 421.0), ("10", 387.0)):
        t, code, uid = fe.arrivals(mode)
        assert 1e9 * t == pytest.approx(slowest, abs=0.05) and code == 0 and uid.endswith("ss_125c_2.97v")
    assert f"for 100 ns it remains {fe.SKEW_MAX_NS / 1e3:g} µs" in (campaign.RECORDS / fe.SKEW_RECORD).read_text()


def test_plan_collect_and_recheck_over_one_point(tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "BUILD", tmp_path)
    monkeypatch.setattr(fe, "RESTART_BUILD", tmp_path / "restarts")
    monkeypatch.setattr(campaign, "points", lambda: [campaign.typ_point()])
    fe.arrivals.cache_clear()
    restarted = "fe-recommit-mlt3-w600_tt_27c_3.30v"
    monkeypatch.setattr(fe, "RESTARTS", ())
    (tmp_path / "stage").mkdir()
    (tmp_path / "restarts/stage").mkdir(parents=True)
    stamp, before = fe.plan(campaign.pinned_pdk(), tmp_path / "stage")
    monkeypatch.setattr(fe, "RESTARTS", (restarted,))
    _, units = fe.plan(campaign.pinned_pdk(), tmp_path / "restarts/stage")
    assert [u for u in units if units[u] != before[u]] == [restarted]  # the restart changes no other deck
    assert len(units) == len(fe.KINDS) * len(fe.PATTERNS) * len(fe.WAITS_NS)
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}

    def returned(build, uid, meta, data, log=b""):
        assert campaign.file_sha256(build / "stage" / f"{uid}.spice") == meta["deck_sha256"]
        assert all(campaign.file_sha256(build / "stage" / n) == v for n, v in meta["includes"].items())
        tree = build / "out" / uid
        tree.mkdir(parents=True)
        (tree / "scalars.txt").write_text(data)
        (tree / "stderr.bin").write_bytes(log)
        result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": ["scalars.txt"], "deck_sha256": meta["deck_sha256"],
                  "missing_outputs": [], "duration_s": 1.0}
        key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": ["scalars.txt"]}
        (tree / "unit.json").write_text(json.dumps({"key": key, "result": result, "worker_pdk": pdk,
                                                    "output_sha256": {"scalars.txt": hashlib.sha256(data.encode()).hexdigest()}}))
        return result

    def launched(build, job, results):
        (build / "report.json").write_text(json.dumps({"units": results, "environment": {
            "remote": {"job_id": job, "worker_environment": {"pdk": pdk}}}}))
        (build / fe.REQUEST).write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk}}))
    unsettled = text(readings(before[restarted], ref_pre=6.6e-3))
    launched(tmp_path, "klt-sim-0123", [
        returned(tmp_path, uid, meta, unsettled if uid == restarted else text(readings(meta)), b"Note: Transient op started" if uid == restarted else b"")
        for uid, meta in before.items()])
    launched(tmp_path / "restarts", "klt-sim-4567", [returned(tmp_path / "restarts", restarted, units[restarted], text(readings(units[restarted])))])
    lost = next(iter(units))
    (tmp_path / "out" / lost / "scalars.txt").write_text("m_dis_max = 0\n")  # no longer what the receipt covers
    path = tmp_path / "record.md"
    monkeypatch.setattr(fe.report, "git_provenance", lambda repo: {"commit": "a" * 40})
    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270102-012345-aaaaaaa", None, path))
    monkeypatch.setattr(campaign, "publish_record", lambda bundle, md, markdown, record: (
        md.write_text(markdown), md.with_suffix(".json").write_text(json.dumps(record))))
    fe.collect()
    archive = path.with_suffix(".json")
    fe.recheck(archive)
    saved = json.loads(archive.read_text())
    assert [u for u, v in saved["units"].items() if "rejected" in v] == [lost]
    # the restarted unit counts from its second launch, and the first start stays on record
    assert saved["units"][restarted]["execution"]["job_id"] == "klt-sim-4567"
    assert saved["first_launch"][restarted] == {"job_id": "klt-sim-0123", "deck_sha256": before[restarted]["deck_sha256"], "ref_pre": 6.6e-3,
                                                "before_a": before[restarted]["before_a"], "transient_op": True}
    assert f"`{restarted}`: first launch klt-sim-0123 started at 6.600 mA" in path.read_text()
    assert f"{len(units) - 1} of {len(units)} planned" in path.read_text()
    # the lost unit holds its wait back, and only its wait
    assert "- **500 ns**: not supported." in path.read_text() and "- **600 ns**: every unit of all three commits" in path.read_text()
    assert "**Candidate: 600 ns from the first committed edge.**" in path.read_text()
    other = next(u for u in units if u != lost)
    for change in ({"measurements": {**saved["units"][other]["measurements"], "dis_max": 0.0}}, {"wait_ns": 1.0}, {"rejected": "x"}):
        tampered = json.loads(archive.read_text())
        tampered["units"][other].update(change)
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(tampered))
        bad.with_suffix(".md").write_text(path.read_text())
        with pytest.raises(ValueError):
            fe.recheck(bad)
    fe.arrivals.cache_clear()


RECORD = campaign.RECORDS / "20270102-080505-ad7b18b-first-emission.json"


def test_the_record_rereads_and_supports_its_candidate_wait():
    record = json.loads(RECORD.read_text())
    units = record["units"]
    assert len(units) == 81 * 18 and record["git"]["dirty"] is False
    for uid, u in units.items():
        assert fe.reread(uid, u, record["stamp_sha256"]) == {k: u[k] for k in ("measurements", "grade", "execution")}
        assert fe.passes(u)
    grades = [u["grade"] for u in units.values()]
    assert max(g["settle_s"] for g in grades) == pytest.approx(445.1e-9, abs=0.05e-9)
    assert max(max(u["measurements"]["dis_max"], -u["measurements"]["dis_min"]) for u in units.values()) < 15e-6
    least = {m: min(x for u in units.values() if u["mode"] == m for x in u["grade"]["margins"].values()) for m in ("100", "10")}
    assert least == {"100": pytest.approx(0.0285, abs=5e-5), "10": pytest.approx(0.2108, abs=5e-5)}
    # two units were rejected once for their start, not for a screen, and run again from a settled one
    assert set(record["first_launch"]) == set(fe.RESTARTS)
    assert all(f["transient_op"] and abs(f["ref_pre"] / f["before_a"] - 1) > 1 for f in record["first_launch"].values())
    text = RECORD.with_suffix(".md").read_text()
    assert fe.results(units, record["stamp_sha256"], record["git"], record["first_launch"]) == text
    assert "**Candidate: 600 ns from the first committed edge.**" in text
    index = (campaign.SIM / "spec-coverage.md").read_text()
    dr = (campaign.REPO / "spec/decision-records/DR-0006-tx-current-reference-trim.md").read_text()
    assert all(RECORD.stem in line for line in index.splitlines() if line.startswith(("| 9 |", "| 10 |", "| 14 |"))) and RECORD.stem in dr
