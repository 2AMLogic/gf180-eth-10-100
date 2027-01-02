"""First transmission after the reference-code commit: stimulus, schedule, screens and receipt coverage."""

import hashlib
import json
import re
import sys
from importlib import import_module

import pytest

campaign = import_module("bias-gen.campaign")
with pytest.MonkeyPatch.context() as imports:
    imports.setitem(sys.modules, "campaign", campaign)
    imports.setitem(sys.modules, "recommit10_check", import_module("bias-gen.recommit10_check"))
    imports.setitem(sys.modules, "transition_check", import_module("bias-gen.transition_check"))
    imports.setitem(sys.modules, "shunt_check", import_module("bias-gen.shunt_check"))
    ct = import_module("bias-gen.commit_tx_check")


def committed(mode):
    from harness import testbench
    return testbench.load(campaign.SIM / ct.BENCH[mode][0] / "testbench").captured_netlist().decode()


def pwl_times(line):
    return [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)n", line.split("PWL(")[1])]


@pytest.mark.parametrize("mode", ["100", "10"])
def test_schedule_shifts_the_committed_pattern_whole(mode):
    for wait in ct.WAITS_NS:
        s = ct.schedule(mode, wait)
        assert s["commit"] == 100 and s["enable"] == 100 + wait and s["pattern"] == s["enable"] + 40
        assert s["end"] - s["enable"] == ct.COMMITTED_END_NS[mode] - ct.COMMITTED_EN_NS
        source = committed(mode)
        for line in source.splitlines():
            if line.startswith(("Vpon pon 0 PWL(", "Vnon non 0 PWL(")):
                moved = pwl_times(ct.shift_ns(line, s["enable"] - ct.COMMITTED_EN_NS))
                before = pwl_times(line)
                assert len(moved) == len(before)
                assert all(abs((b - a) - (s["enable"] - ct.COMMITTED_EN_NS)) < 1e-9 for a, b in zip(before, moved))


@pytest.mark.parametrize("mode,kind", [("100", "first"), ("10", "first"), ("100", "recommit"), ("10", "recommit")])
def test_each_fragment_is_the_committed_bench_with_only_its_stated_change(mode, kind):
    pair = {"code100": 41, "code10": 30}
    text = ct.fragment(committed(mode), mode, kind, 650.0, 18, pair)
    lines = text.splitlines()
    bits = re.findall(r"(?m)^Vrt(\d) rt\d 0 PWL\(0 (\S+) 100n \S+ 100.001n (\S+)\)$", text)
    assert sorted(bits) == sorted((str(k), ct.level(ct.PRE[kind] >> k & 1), ct.level(18 >> k & 1)) for k in range(5))
    assert "Ven en 0 PWL(0 0 650n 0 651n {vdd_val})" in lines
    assert f"Vmode mode10 0 {('0' if mode == '100' else '{vdd_val}')}" in lines
    assert not any(l.startswith("* TX") or "speed_wait" in l for l in lines if l.startswith("*"))
    words = re.findall(r"(?m)^V(t(?:100|10)_\d) \S+ 0 PWL\(0 0 100n 0 100.001n (\S+)\)$", text)
    if kind == "first":
        assert sorted(words) == sorted((f"t{m}_{k}", ct.level(pair[f"code{m}"] >> k & 1)) for m in ("100", "10") for k in range(6))
        assert not any(l.startswith("Btb") for l in lines)
    else:
        assert not words and sum(l.startswith("Btb") for l in lines) == 12
    # The committed bench's speed change is gone: every other line is the committed bench's.
    kept = [l for l in committed(mode).splitlines() if not l.startswith("*")]
    assert [l for l in lines[1:] if not l.startswith(("Vrt", "Ven", "Vmode", "Vpon", "Vnon", "Btb", "Vt100_", "Vt10_"))] == [
        l for l in kept if not l.startswith(("Vrt", "Ven", "Vmode", "Vpon", "Vnon", "Btb"))]


def test_deck_check_refuses_another_code_wait_or_mode():
    pair = {"code100": 30, "code10": 30}
    for mode, kind, wait in (("100", "first", 1000.0), ("10", "recommit", 250.0)):
        t_en = 100 + wait
        text = ct.fragment(committed(mode), mode, kind, t_en, 18, pair)
        s = ct.schedule(mode, wait)
        meta = {"kind": kind, "mode": mode, "code": 18, "code100": 30, "code10": 30, "timing": s, "fragment": "f.spice"}
        deck = "\n".join(['.include "f.spice"', ".param code100=30", ".param code10=30", *ct.analyses(mode, wait)])
        ct.check_deck("u", meta, deck, text)
        with pytest.raises(ValueError):  # a reference bit ends at the wrong level
            ct.check_deck("u", meta, deck, text.replace(f"100.001n {ct.level(18 >> 1 & 1)})", "100.001n 0", 1))
        with pytest.raises(ValueError):  # another wait
            ct.check_deck("u", meta, deck, text.replace(f"Ven en 0 PWL(0 0 {t_en:g}n", "Ven en 0 PWL(0 0 1n"))
        with pytest.raises(ValueError):  # another mode
            ct.check_deck("u", meta, deck, text.replace("Vmode mode10 0", "Vmode mode10 0 PWL(0 0)", 1))
        with pytest.raises(ValueError):  # another code
            ct.check_deck("u", {**meta, "code": 17}, deck, text)
        with pytest.raises(ValueError):  # the deck measures elsewhere
            ct.check_deck("u", meta, deck.replace("meas tran first_p FIND v(mdi) AT=", "meas tran first_p FIND v(mdi) AT=1"), text)
        for probe in ("dis_pos", "dis_neg", "ref_at_en"):
            line = next(l for l in deck.splitlines() if l.startswith(f"meas tran {probe} "))
            with pytest.raises(ValueError):
                ct.check_deck("u", meta, deck.replace(line, line.replace(f"{t_en - 1:g}n", f"{t_en:g}n")), text)
        if mode == "100":
            with pytest.raises(ValueError):  # a lobe timed from another run's edge
                ct.check_deck("u", meta, deck.replace(f"FROM={s['pattern'] + 72:g}n", f"FROM={s['pattern'] + 128:g}n"), text)
            with pytest.raises(ValueError):  # a sample that is not 2.5 UI after the entry
                ct.check_deck("u", meta, deck.replace("enter_first_p + 20n", "enter_first_p + 15n"), text)
        if kind == "first":
            with pytest.raises(ValueError):  # an amplitude word left at its B source
                ct.check_deck("u", meta, deck, text.replace("Vt100_0 t100_0 0 PWL(", "Btb100_0 t100_0 0 PWL("))


def mlt3_runs():
    """Every driven run of the committed MLT-3 pattern: polarity, start and length in ns from the pattern."""
    source = ct.fragment(committed("100"), "100", "first", 350.0, 18, {"code100": 41, "code10": 30})
    runs = []
    for name, pol in (("Vpon pon", "n"), ("Vnon non", "p")):  # pon drives the negative MDI level
        t = pwl_times(next(l for l in source.splitlines() if l.startswith(name)))
        mids = [(a + b) / 2 - ct.schedule("100", 250.0)["pattern"] for a, b in zip(t[::2], t[1::2])]
        runs += [(pol, a, b - a) for a, b in zip(mids[::2], mids[1::2])]
    return sorted(runs, key=lambda r: r[1])


def test_each_mlt3_sample_follows_its_own_runs_entering_edge():
    runs = mlt3_runs()
    for name, (start, uis) in ct.RUNS.items():
        assert (name[-1], start, uis * ct.UI_NS) in [(p, pytest.approx(a), pytest.approx(d)) for p, a, d in runs]
        # first: the first run of at least three UI of its polarity; late: the last of the same length
        alike = [a for p, a, d in runs if p == name[-1] and (d > 2.5 * ct.UI_NS if name.startswith("first") else abs(d - uis * ct.UI_NS) < 1e-6)]
        assert start == pytest.approx(min(alike) if name.startswith("first") else max(alike))
        # no other run of that polarity can be entered inside the window that times this one
        assert [a for p, a, _ in runs if p == name[-1] and start <= a <= start + ct.ENTER_WINDOW_NS] == [pytest.approx(start)]
    assert ct.RUNS["first_p"][1] == ct.RUNS["late_p"][1] and ct.RUNS["first_n"][1] == ct.RUNS["late_n"][1]
    for wait in ct.WAITS_NS:
        lines, t_p = ct.analyses("100", wait), ct.schedule("100", wait)["pattern"]
        for name, (start, _) in ct.RUNS.items():
            level, edge = ("0.5", "RISE") if name[-1] == "p" else ("-0.5", "FALL")
            entry = lines.index(f"meas tran enter_{name} WHEN v(mdi)={level} {edge}=1 FROM={t_p + start:g}n TO={t_p + start + 12:g}n")
            assert lines[entry + 1:entry + 3] == [f"let at_{name} = enter_{name} + 20n", f"meas tran {name} FIND v(mdi) AT=$&at_{name}"]
        assert not any(re.search(r"meas tran (first|late|hold)_\S+ .*=\d", l) for l in lines)  # nothing at a fixed time


def test_sample_offset_is_the_committed_graders():
    from measure import tx_waveform
    t = [k * 0.1e-9 for k in range(1200)]

    def v(x):  # 0, +1 for three UI entered at 30 ns, 0, -1 for four UI entered at 70 ns, 0
        ramp = lambda at: min(max((x * 1e9 - at) / 4 + 0.5, 0), 1)
        return ramp(30) - ramp(54) - ramp(70) + ramp(102)
    found = tx_waveform.measure(t, [v(x) for x in t], levels=3).edges
    holds = tx_waveform.find_holds(t, [v(x) for x in t], found, ui=ct.UI_NS * 1e-9)
    assert [round((h.t_sample - h.t_enter) * 1e9, 6) for h in holds] == [ct.SAMPLE_NS] * 2
    assert [h.t_enter * 1e9 for h in holds] == pytest.approx([30, 70], abs=1e-3)  # the ±0.5 V crossings


def sample(mode="100", **over):
    s = ct.schedule(mode, 500.0)
    m = {n: 1.0 for n in ct.NAMES}
    m.update(dis_pos=1e-7, dis_neg=-1e-7, ref_pre=2e-3, ref_at_en=2.39e-3, ref_late=2.39e-3, ready_min=2.38e-3, ready_max=2.40e-3,
             t_ready=3e-7, t_emit_p=s["pattern"] * 1e-9 + 90e-9, t_emit_n=s["pattern"] * 1e-9 + 36e-9, transient_end=s["end"] * 1e-9)
    if mode == "100":
        m.update(first_p=1.01, first_n=-0.97, late_p=1.0, late_n=-1.0, hold_p_min=1.009, hold_p_max=1.012, hold_n_min=-0.975,
                 hold_n_max=-0.968, **{f"enter_{n}": (s["pattern"] + start + 5) * 1e-9 for n, (start, _) in ct.RUNS.items()})
    else:
        m.update(first_p=2.5, first_n=-2.4, late_p=2.5, late_n=-2.4, nlp_v=2.45, nlp_max=2.51)
    m.update(over)
    m.update(ready_error=abs(m["ref_at_en"] - m["ref_late"]) / abs(m["ref_late"]), ready_min_error=0.0, ready_max_error=0.0,
             first_p_error=0.0, first_n_error=0.0)
    return {"kind": "first", "mode": mode, "code": 18, "from": 0, "baseline_a": 2e-3, "timing": s}, m


def text(m):
    return "".join(f"m_{k} = {v!r}\n" for k, v in m.items())


def test_screens_read_inhibition_readiness_and_each_first_lobe():
    meta, raw = sample()
    m = ct.scalars(meta, text(raw))
    g = ct.grade(meta, m)
    assert g["inhibited"] and g["ready"] and g["first_in_window"]
    assert abs(g["commit_to_emit_s"] * 1e9 - (540 + 36)) < 1e-6 and abs(g["enable_to_emit_s"] * 1e9 - 76) < 1e-6
    assert g["lobes"]["first_n"]["margin"] == pytest.approx(0.02) and g["lobes"]["first_n"]["v"] == -0.97
    assert not ct.grade(meta, {**m, "dis_pos": 0.02})["inhibited"]
    assert not ct.grade(meta, {**m, "dis_neg": -0.02})["inhibited"]
    assert not ct.grade(meta, {**m, "ready_error": 0.011})["ready"]
    g = ct.grade(meta, {**m, "first_p": 1.06})
    assert not g["first_in_window"] and not g["lobes"]["first_p"]["in_window"] and g["lobes"]["first_n"]["in_window"]
    meta10, raw10 = sample("10")
    m10 = ct.scalars(meta10, text(raw10))
    assert ct.grade(meta10, m10)["first_in_window"]
    assert [n for n, l in ct.grade(meta10, {**m10, "nlp_v": 2.1})["lobes"].items() if not l["in_window"]] == ["nlp_v"]
    assert ct.grade(meta10, {**m10, "first_n": -2.1})["lobes"]["first_n"]["margin"] == pytest.approx(-0.1)


@pytest.mark.parametrize("mode,lobe", [(mode, name) for mode, names in ct.LOBES.items() for name in names])
def test_first_lobes_require_the_driven_polarity_even_if_both_emission_crossings_exist(mode, lobe):
    meta, raw = sample(mode)
    raw[lobe] *= -1
    g = ct.grade(meta, ct.scalars(meta, text(raw)))
    assert not g["first_in_window"]
    assert [n for n, result in g["lobes"].items() if not result["in_window"]] == [lobe]
    assert g["lobes"][lobe]["margin"] < 0


@pytest.mark.parametrize("field,value", [
    ("ref_pre", 1.9e-3), ("transient_end", 1e-9), ("ref_late", 0.0), ("t_emit_p", 90e-9), ("t_ready", 2e-6), ("enter_first_p", 7.3e-7), ("enter_late_n", 1e-7),
    ("first_p", float("nan")),
])
def test_scalars_need_a_finished_run_from_a_settled_start(field, value):
    meta, m = sample()
    assert ct.scalars(meta, text(m))["first_p"] == m["first_p"]
    del m[field]
    with pytest.raises(ValueError, match="missing"):
        ct.scalars(meta, text(m))
    m[field] = value
    with pytest.raises(ValueError):
        ct.scalars(meta, text(m))


def test_plan_covers_m81_both_modes_transitions_and_waits(tmp_path, monkeypatch):
    stamp, units = ct.plan(campaign.pinned_pdk())
    assert len(units) == 81 * 2 * 2 * len(ct.WAITS_NS)
    assert sum(u["point"]["vdd"] == 3.63 for u in units.values()) == 27 * 2 * 2 * len(ct.WAITS_NS)
    p = campaign.typ_point()
    monkeypatch.setattr(campaign, "points", lambda: [p])
    staged_stamp, staged = ct.plan(campaign.pinned_pdk(), tmp_path)
    assert staged_stamp == stamp and len(staged) == 2 * 2 * len(ct.WAITS_NS)
    for uid, meta in staged.items():
        assert meta == units[uid]
        path = tmp_path / f"{uid}.spice"
        assert campaign.file_sha256(path) == meta["deck_sha256"]
        assert all(campaign.file_sha256(tmp_path / name) == value for name, value in meta["includes"].items())
        deck = path.read_text()
        assert (ct.carried(uid, meta, stamp) is None) == (meta["mode"] == "100")  # only the unchanged decks carry forward
        assert ".options method=gear" in deck and ".options wnflag=1" in deck
        assert f'.include "{meta["fragment"]}"' in deck
        assert (f"  tran 10p {meta['timing']['end']:g}n 0 50p" in deck) == (meta["mode"] == "100")
        assert f"  meas tran ref_pre FIND i(vi{meta['mode']}) AT=99n" in deck
        # The extrema and the error sample stop one ns before the enable ramp.
        last = meta["timing"]["enable"] - 1
        assert f"  meas tran dis_pos MAX v(mdi) FROM=20n TO={last:g}n" in deck
        assert f"  meas tran dis_neg MIN v(mdi) FROM=20n TO={last:g}n" in deck
        assert f"  meas tran ref_at_en FIND i(vi{meta['mode']}) AT={last:g}n" in deck
        assert f"  meas tran t_emit_p WHEN v(mdi)=0.05 RISE=1 FROM={meta['timing']['enable']:g}n" in deck
        assert ("meas tran nlp_v" in deck) == (meta["mode"] == "10")
        fragment = (tmp_path / meta["fragment"]).read_text()
        assert fragment.startswith(f"* {ct.BENCH[meta['mode']][0]} with the three codes committed at 100 ns")
        # One fragment per transition, mode, wait and code set; the walk's baseline is the pre-commit code's.
        assert meta["baseline_a"] > 0 and meta["from"] == ct.PRE[meta["kind"]]
    assert len({u["fragment"] for u in staged.values()}) == len(staged)


def test_collect_counts_receipted_units_and_recheck_reproduces_the_record(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "BUILD", tmp_path)
    monkeypatch.setattr(ct, "STAGE", tmp_path / "stage")
    monkeypatch.setattr(campaign, "points", lambda: [campaign.typ_point()])
    monkeypatch.setattr(ct, "WAITS_NS", (500.0,))
    monkeypatch.setattr(ct, "KINDS", ("first",))
    ct.STAGE.mkdir()
    stamp, units = ct.plan(campaign.pinned_pdk(), ct.STAGE)
    assert len(units) == 2
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}
    reported, texts = [], {}
    for uid, meta in units.items():
        tree = tmp_path / "out" / uid
        tree.mkdir(parents=True)
        _, raw = sample(meta["mode"], ref_pre=meta["baseline_a"])
        data = text(raw)
        texts[uid] = data
        (tree / "scalars.txt").write_text(data)
        result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": ["scalars.txt"],
                  "deck_sha256": meta["deck_sha256"], "missing_outputs": [], "duration_s": 41.0}
        key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": ["scalars.txt"]}
        receipt = {"key": key, "result": result, "worker_pdk": pdk,
                   "output_sha256": {"scalars.txt": hashlib.sha256(data.encode()).hexdigest()}}
        (tree / "unit.json").write_text(json.dumps(receipt))
        reported.append(result)
    remote = {"job_id": "klt-sim-0123", "worker_environment": {"pdk": pdk}}
    (tmp_path / "report.json").write_text(json.dumps({"environment": {"remote": remote}, "units": reported}))
    (tmp_path / ct.REQUEST).write_text(json.dumps({"models": {"pdk": "gf180mcuD", "pdk_expect": pdk}}))
    monkeypatch.setattr(ct.report, "git_provenance", lambda repo: {"commit": "a" * 40})
    path = tmp_path / "test.md"

    def publish(bundle, md, markdown, record):
        md.write_text(markdown)
        md.with_suffix(".json").write_text(json.dumps(record))

    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270101-012345-aaaaaaa", None, path))
    monkeypatch.setattr(campaign, "publish_record", publish)
    ct.collect()
    assert "2 of 2 planned" in path.read_text() and "| first | 100BASE-TX | 500 | 1 | 1 | 1 | 1 | 1 |" in path.read_text()
    assert "| first | 10BASE-TX | 500 | 1 | 1 | 1 | 1 | 1 |" in path.read_text() and "## Failures\n\nNone." in path.read_text()
    # One point is no coverage: no wait is a candidate.
    assert "No wait verified at all 81 points of both transitions and both modes passed every screen." in path.read_text()
    assert "| first | 100BASE-TX | 500 | 1 | 1 | none |" in path.read_text().split("## Candidate wait")[1]
    archive = path.with_suffix(".json")
    saved = json.loads(archive.read_text())
    assert list(saved["units"]) == list(units) and all("execution" in u for u in saved["units"].values())
    ct.recheck(archive)
    report = path.read_text()
    assert "from 20 ns to 1 ns before enable" in report and "final 1 ns" in report
    assert "Reference 1 ns before enable, worst error" in report
    assert "20 ns after the MDI crosses ±0.5 V" in report
    assert "25 ns after the scheduled half-bit boundary" in report and "50 ns after the scheduled pulse start" in report
    assert "at the section 2.4 sample points" not in report and "at the spec section 2.4 sample points" not in report
    assert "All 2 verified units met the 10 mV inhibition limit" in report
    # A verified run can fail a screen. Its summary must agree with its readings.
    unit = next(iter(saved["units"].values()))
    unit["measurements"].update(dis_pos=0.020, ready_error=0.02)
    unit["grade"] = ct.grade(unit, unit["measurements"])
    failed = ct.results(saved["units"], stamp, saved["git"])
    assert "1 of 2 verified units exceeded the 10 mV inhibition limit" in failed and "20 mV" in failed
    assert "neither" not in failed and "reference 2.000 % off 1 ns before enable" in failed
    # A unit whose start was not the walk's settled current is rejected, with its cause kept.
    uid = next(u for u, m in units.items() if m["mode"] == "10")
    tampered = re.sub(r"m_ref_pre = [^\n]+", f"m_ref_pre = {0.9 * units[uid]['baseline_a']!r}", texts[uid])
    assert tampered != texts[uid]
    (tmp_path / "out" / uid / "scalars.txt").write_text(tampered)
    tree = tmp_path / "out" / uid
    receipt = json.loads((tree / "unit.json").read_text())
    receipt["output_sha256"]["scalars.txt"] = hashlib.sha256(tampered.encode()).hexdigest()
    (tree / "unit.json").write_text(json.dumps(receipt))
    ct.collect()
    assert "1 of 2 planned" in path.read_text() and "pre-commit current differs" in path.read_text()
    saved = json.loads(archive.read_text())
    assert saved["units"][uid]["rejected"].startswith("ValueError: pre-commit current")
    ct.recheck(archive)
    # The archive cannot carry a plan it did not run, nor outputs its receipt does not cover.
    saved["units"][uid] = {**units[uid], **saved["units"][next(u for u in units if units[u]["mode"] == "100")]["execution"],
                           "measurements": 0, "grade": 0}
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError):
        ct.recheck(archive)
    # Restore the rejected unit, then move it to another pre-commit code.
    saved["units"][uid] = {**units[uid], "rejected": "ValueError: pre-commit current differs"}
    saved["units"][uid]["from"] = 31
    archive.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="differs from plan"):
        ct.recheck(archive)


def test_rejected_unit_with_a_grade_cannot_pass_recheck_or_complete_a_wait(tmp_path, monkeypatch):
    # A full M81 group with matching first-record decks and receipts.
    monkeypatch.setattr(ct, "MODES", {"10": "10BASE-TX"})
    monkeypatch.setattr(ct, "WAITS_NS", (500.0,))
    monkeypatch.setattr(ct, "KINDS", ("first",))
    stamp, plan = ct.plan(campaign.pinned_pdk())
    units = {uid: {**meta, **ct.carried(uid, meta, stamp)} for uid, meta in plan.items()}
    git = {"commit": "a" * 40}
    record = {**ct.metadata(stamp), "record_id": "20270101-012345-aaaaaaa", "git": git, "units": units}
    archive = tmp_path / "report.json"

    def save():
        archive.write_text(json.dumps(record))
        markdown = ct.results(units, stamp, git)
        archive.with_suffix(".md").write_text(markdown)
        return markdown

    assert "pass every screen is **500 ns**" in save()
    ct.recheck(archive)
    uid = "ct-first-10-w500_tt_27c_3.30v"
    unit = units[uid]
    del unit["execution"], unit["carried_from"]
    unit["rejected"] = "no receipt"
    markdown = save()  # matching Markdown must not excuse the stale measurements and grade
    with pytest.raises(ValueError, match="ambiguous status"):
        ct.recheck(archive)
    assert "80 of 81 planned fleet units verified" in markdown
    assert "| first | 10BASE-TX | 500 | 81 | 80 | 80 | 80 | 80 |" in markdown
    assert "| first | 10BASE-TX | 500 | 80 | 80 | none |" in markdown
    assert "No wait verified" in markdown and "80 units whose decks" in markdown
    del unit["measurements"], unit["grade"]
    assert save() == markdown
    ct.recheck(archive)
    unit["carried_from"] = ct.CARRIED.name
    save()
    with pytest.raises(ValueError, match="ambiguous status"):
        ct.recheck(archive)


RECORD = ct.CARRIED
RESTATED = campaign.RECORDS / "20270102-053740-a4fae9d-commit-tx-restated.json"


def test_the_restatement_corrects_the_timestamps_and_preserves_the_polarity_table():
    saved = json.loads(RESTATED.read_text())
    assert saved["corrects_sha256"] == ct.CARRIED_SHA256 and saved["git"]["dirty"] is False
    assert saved["corrects"] == RECORD.name and saved["supersedes"] == ct.FIRST_RESTATEMENT.name
    text = RESTATED.with_suffix(".md").read_text()
    assert ct.restated(saved["git"]) == text
    assert "from 20 ns to 1 ns before enable" in text and "final 1 ns of inhibition unchecked" in text
    assert "| 250 | 350 | 349 | -0.6682 to 0.5002 | 10.084 % | 288 of 324 | 288 of 324 |" in text
    assert "| 500 | 600 | 599 | -0.6682 to 0.5002 | 0.135 % | 324 of 324 | 324 of 324 |" in text
    assert "| 1000 | 1100 | 1099 | -0.6682 to 0.5002 | 0.001 % | 324 of 324 | 324 of 324 |" in text
    assert text.split("## Lobes as read")[1].split("## What stands")[0] == (
        ct.FIRST_RESTATEMENT.read_text().split("## Lobes as read")[1].split("## What stands")[0])
    rows = {tuple(c.strip() for c in l.split("|")[1:4]): [c.strip() for c in l.split("|")[9:11]] for l in text.splitlines() if "BASE-TX | " in l}
    assert rows["first", "100BASE-TX", "250"] == ["1.488 %", "2.515 %"]
    assert rows["first", "100BASE-TX", "500"] == ["0.045 %", "0.400 %"]
    assert rows["recommit", "100BASE-TX", "250"] == ["0.102 %", "0.684 %"]


def test_the_first_m81_record_rereads_and_smallest_passing_wait_is_500_ns():
    record = json.loads(RECORD.read_text())
    units = ct.first_record_readings(record["stamp_sha256"])
    assert len(units) == 81 * 2 * 2 * 3 and all("execution" in u for u in units.values())
    assert all(u["execution"]["job_id"].startswith("klt-sim-") for u in units.values())
    assert all(u["grade"]["inhibited"] and u["grade"]["first_in_window"] for u in units.values())
    # The independent last-entry test at enable agrees with the sample taken 1 ns earlier for every unit.
    assert all((u["measurements"]["t_ready"] <= u["timing"]["enable"] * 1e-9) == u["grade"]["ready"] for u in units.values())
    for wait, failing in ((250.0, 36), (500.0, 0), (1000.0, 0)):
        not_ready = [u for u in units.values() if u["wait_ns"] == wait and not u["grade"]["ready"]]
        assert len(not_ready) == failing
        if wait == 250.0:
            assert {u["point"]["corner"] for u in not_ready if u["kind"] == "first"} == {"ss", "res_ss"}
            assert {u["point"]["corner"] for u in not_ready if u["kind"] == "recommit"} == {"ff", "res_ff"}
            assert max(u["measurements"]["ready_error"] for u in not_ready) == pytest.approx(0.10083867311)
    assert all(u["measurements"]["ready_error"] <= 0.00135 for u in units.values() if u["wait_ns"] == 500.0)
    text = RECORD.with_suffix(".md").read_text()
    assert "972 of 972 planned fleet units verified" in text
    assert "pass every screen is **500 ns**." in text and "## Rejected units\n\nNone." in text
    # Every lobe has the expected sign. The least margin at 250 ns is under 1 mV.
    worst = min((l["margin"], uid) for uid, u in units.items() for l in u["grade"]["lobes"].values())
    assert worst[1] == "ct-first-100-w250_ss_125c_2.97v" and worst[0] == pytest.approx(0.0008809)


def test_the_coverage_index_cites_the_first_emission_only_for_what_it_read():
    index = (campaign.SIM / "spec-coverage.md").read_text()
    rows = {int(m[1]): m[0] for m in re.finditer(r"(?m)^\| (\d+) \|.*$", index)}
    original, restated = (f"bias-gen/records/{path.stem}.md" for path in (RECORD, RESTATED))
    for n in (9, 10, 14):
        assert original in rows[n] and restated in rows[n] and "as read" in rows[n]
        assert "20 ns to 1 ns before enable" in rows[n] and "section 2.4" in rows[n]
        assert "within 1 % at enable" not in rows[n] and "inhibited through every commit" not in rows[n]
    dr = (campaign.REPO / "spec/decision-records/DR-0006-tx-current-reference-trim.md").read_text()
    assert restated in dr and "reference error was sampled 1 ns before enable" in dr
    # The check grades no symmetry.
    assert original not in rows[11] and restated not in rows[11]
