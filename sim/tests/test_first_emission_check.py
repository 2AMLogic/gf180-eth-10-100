"""First emission after a commit: stimulus, sample points, screens and receipt coverage."""

import hashlib
import json
import shutil
import subprocess
import sys
from importlib import import_module
from types import SimpleNamespace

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
    for name, (_, a, b) in fe.IDLE_EDGES.items():
        m.update({f"in_{name}": (s["pattern"] + a + 5) * 1e-9, f"out_{name}": (s["pattern"] + b + 5) * 1e-9})
    m.update(emit_own=m["t_emit"], emit_back=m["out_n1"] + 1e-9, emit_other=m["in_p1"] - 1e-9)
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
        gap = 100 + wait - max(b for v in before.values() for _, b in v)
        assert gap == ({500: 56, 600: 60}[wait] if pattern == "mlt3" else 70)
        # the two inputs are never requested together
        every = sorted(p for v in pins.values() for p in v)
        assert all(b <= c for (_, b), (c, _) in zip(every, every[1:]))
    changed = sum((meta["from"][k] ^ POST[k]).bit_count() for k in POST)
    assert changed == {"first": sum(v.bit_count() for v in POST.values()), "recommit": 12 + 3, "skewed": 17}[kind]


@pytest.mark.parametrize("wait", fe.WAITS_NS)
def test_idle_pins_follow_the_pcs_transmitter_including_short_runs(wait):
    import pcs_line_model as pcs

    meta, deck, frag = unit(wait=wait)
    start = meta["timing"]["pattern"]
    pins = {pin: fe.highs(fe.waveform(frag, pin)) for pin in ("pon", "non")}
    assert fe.IDLE_SEED == pcs.SCRAMBLER_RESET_STATE == 0x7ff
    tx = pcs.Transmitter(scrambler_state=fe.IDLE_SEED)
    tx.send_idle(12)
    levels = [step.level for step in tx.drain()]
    assert len(levels) == fe.IDLE_UI
    for i, level in enumerate(levels):
        mid = start + 8 * i + 4
        for pin, driven in (("pon", 1), ("non", -1)):
            assert any(a <= mid < b for a, b in pins[pin]) == (level == driven)
    # PCS +1 drives the TXP sink, so the first nonzero UI and the first qualifying hold are negative at the MDI.
    assert levels[0:2] == [1, 0]
    # Each nonzero run through the late holds is one counted visit to its level.
    runs, i = [], 0
    while i < len(levels):
        j = next((k for k in range(i, len(levels)) if levels[k] != levels[i]), len(levels))
        if levels[i]:
            runs.append((-levels[i], 8 * i, 8 * j))
        i = j
    assert list(fe.IDLE_EDGES.values()) == [r for r in runs if r[1] <= fe.LOBES["mlt3"]["late_p"].start]
    end = meta["timing"]["end"]
    for line in ("in_n1 WHEN v(mdi)=-0.5 FALL=1", "out_n1 WHEN v(mdi)=-0.5 RISE=1", "in_p6 WHEN v(mdi)=0.5 RISE=6", "out_p6 WHEN v(mdi)=0.5 FALL=6"):
        assert f"meas tran {line} FROM={start:g}n TO={end:g}n" in deck
    for sign, suffix in ((-1, "n"), (1, "p")):
        holds = [i * 8 for i in range(len(levels) - 2)
                 if (not i or levels[i - 1] != -sign) and levels[i:i + 3] == [-sign] * 3]
        first, late = (fe.LOBES["mlt3"][f"{which}_{suffix}"] for which in ("first", "late"))
        assert (first.start, late.start) == (holds[0], holds[-1])
        assert first.sign == late.sign == sign and first.sample == late.sample == 20
        assert first.level == late.level == sign * 0.5
    # A missing short UI does not alter the scheduled long runs, but breaks the pin sequence.
    bad = frag.replace(fe.pulses([(start, start + 8)]), "")
    with pytest.raises(ValueError, match="scrambled IDLE"):
        fe.check_deck("u", meta, deck, bad)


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
    assert fe.passes({**meta, "grade": good}) and good["settle_s"] == pytest.approx(350e-9) and good["enable_to_emit_s"] == pytest.approx(44e-9)
    after = meta["after_a"]
    cases = [("inhibited", {"dis_max": 0.011}), ("inhibited", {"dis_min": -0.011}), ("ready", {"ref_at_en": 1.011 * after}),
             # in the band at enable, but leaving it again afterwards
             ("ready", {"t_ready": (meta["timing"]["enable"] + 5) * 1e-9})]
    for name in fe.GRADED[pattern]:
        v = readings(meta)[name]
        cases += [("in_window", {name: -v}), ("in_window", {name: 0.8 * v}), ("in_window", {name: 1.2 * v})]
    for screen, over in cases:
        g = fe.grade(meta, fe.scalars(meta, text(readings(meta, **over))))
        assert [k for k in fe.screens(pattern) if not g[k]] == [screen], over


@pytest.mark.parametrize("pattern", fe.PATTERNS)
def test_first_emission_must_belong_to_the_first_driven_edge(pattern):
    meta, _, _ = unit(pattern=pattern)
    s = meta["timing"]
    for fault in ({"armed_max": 0.5, "t_emit": (s["enable"] + 5) * 1e-9},
                  {"armed_max": fe.EMIT_V}, {"armed_min": -fe.EMIT_V},
                  {"t_emit": (s["pattern"] - 0.1) * 1e-9},  # last ns beyond the extrema window
                  {"t_emit": (s["pattern"] + 6) * 1e-9}):  # after the measured first half-step
        if pattern == "mlt3" and "t_emit" in fault:
            fault = {**fault, "emit_own": fault["t_emit"]}
        g = fe.grade(meta, fe.scalars(meta, text(readings(meta, **fault))))
        assert g["in_window"] and not g["on_time"] and not fe.passes({**meta, "grade": g})


def test_the_first_idle_excursion_keeps_its_sign_through_its_own_half_step():
    meta, _, _ = unit(wait=600.0)
    for fault in ({"emit_other": 741.075e-9, "t_emit": 741.075e-9},  # +50 mV first, then the requested negative level
                  {"emit_back": 744.5e-9}):  # the first negative excursion ends before -0.5 V; a second one reaches it
        g = fe.grade(meta, fe.scalars(meta, text(readings(meta, **fault))))
        assert [k for k in fe.screens("mlt3") if not g[k]] == ["on_time"], fault


def test_every_idle_crossing_must_belong_to_its_scheduled_edge():
    meta, _, _ = unit(wait=600.0)
    for name, (_, a, b) in fe.IDLE_EDGES.items():
        for fault in ({f"in_{name}": (740 + a - 0.1) * 1e-9}, {f"in_{name}": (740 + a + 12.1) * 1e-9},
                      {f"out_{name}": (740 + b - 0.1) * 1e-9}, {f"out_{name}": (740 + b + 12.1) * 1e-9}):
            assert not fe.held(meta, readings(meta, **fault)), fault
        if b - a == 24:  # both edges in their windows, but too short to sample under section 2.4
            assert not fe.held(meta, readings(meta, **{f"in_{name}": (740 + a + 9) * 1e-9, f"out_{name}": (740 + b + 4) * 1e-9}))
    assert fe.held(meta, readings(meta))


def synthetic(tmp_path, points, wait=600.0):
    """Grade an MDI waveform with this bench's own measurement lines in ngspice."""
    meta, _, _ = unit(wait=wait)
    pwl = " ".join(f"{t:g}n {v:g}" for t, v in [(0, 0), *points])
    deck = "\n".join(["* synthetic MDI", f"Vp mdi_p 0 PWL({pwl})", "Vm mdi_m 0 0", "Rp mdi_p 0 1k", "Rm mdi_m 0 1k",
                      "I100 0 live PWL(0 2e-3 100n 2e-3 400n 2.4e-3)", "Vi100 live 0 0", ".control", "set numdgt=10",
                      *fe.analyses("mlt3", wait), "let transient_end = vecmax(time)",
                      *(f"let m_{n} = {n}\nprint m_{n} >> scalars.txt" for n in fe.names("mlt3")), "quit 0", ".endc", ".end"])
    (tmp_path / "deck.spice").write_text(deck)
    (tmp_path / "scalars.txt").unlink(missing_ok=True)
    subprocess.run(["ngspice", "-b", "deck.spice"], cwd=tmp_path, check=True, capture_output=True, timeout=120)
    m = fe.scalars(meta, (tmp_path / "scalars.txt").read_text())
    return meta, m, fe.grade(meta, m)


def idle_trace(level=1.0, cut=None, start=745.0):
    """±1 V IDLE at the MDI, 4 ns edges whose half-steps trail the inputs by 5 ns. ``cut`` replaces one scheduled run."""
    points = []
    for sign, a, b in fe.IDLE_RUNS:
        for x, y in (cut or {}).get(a, [(start + a, start + b)]):
            points += [(x - 2, 0), (x + 2, sign * level), (y - 2, sign * level), (y + 2, 0)]
    return points


@pytest.mark.simulator
@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not installed")
def test_synthetic_waveforms_reach_the_screens_through_ngspice(tmp_path):
    failed = lambda g: [k for k in fe.screens("mlt3") if not g[k]]
    _, m, g = synthetic(tmp_path, idle_trace())
    assert failed(g) == [] and m["first_p"] == pytest.approx(1) and m["first_n"] == pytest.approx(-1)
    # The first positive hold breaks up, yet the level has returned by the sample at 1003 ns.
    split = {240.0: [(983, 991), (999, 1007)]}
    _, m, g = synthetic(tmp_path, [(t, 0.93 if v > 0 and t > 1090 else v) for t, v in idle_trace(cut=split)])
    assert m["first_p"] == pytest.approx(1, abs=0.01) and m["late_p"] == pytest.approx(0.93, abs=0.01)
    assert failed(g) == ["held"]
    # A positive visit precedes the requested negative launch.
    _, m, g = synthetic(tmp_path, [(741, 0), (742.5, 1), (744, 0), (746, -1), *idle_trace()[2:]])
    assert m["t_emit"] == pytest.approx(741.075e-9, abs=1e-12) and "on_time" in failed(g)
    # A late level that crosses its half-step and is back at zero when sampled.
    _, m, g = synthetic(tmp_path, idle_trace(cut={352.0: [(1095, 1107)]}))
    assert m["late_p"] == 0 and failed(g) == ["held"]


@pytest.mark.parametrize("over,why", [
    ({"ref_pre": 2.03e-3}, "ref_pre"), ({"ref_late": 2.35e-3}, "ref_late"), ({"transient_end": 1e-9}, "short"), ({"t_emit": 5.9e-7}, "t_emit"),
    ({"enter_first_p": 7.0e-7}, "enter_first_p"), ({"in_p3": float("nan")}, "not finite"), ({"first_n": float("nan")}, "not finite"),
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


def fleet_stub(tmp_path, monkeypatch, jobs, submitted, rows, pdk, stamps=()):
    """``klt`` for ``attach``: each of ``jobs`` ran its decks, and any other job is terminal without a report."""
    def status(cmd, **kw):
        job = cmd[cmd.index("--job-status") + 1]
        ran = jobs.get(job, submitted[:3])
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"unit_count": len(ran), "shard_index": submitted.index(ran[0]) // fe.MAX_UNITS}), "")

    def run_fleet(request, cwd, *, outdir, report_path, job_flags, **kw):
        assert request == tmp_path / fe.REQUEST and "--resume" not in job_flags
        job = job_flags[job_flags.index("--attach") + 1]
        ran = [b for a, b in zip(job_flags, job_flags[1:]) if a == "--attach-deck"]
        if job not in jobs:
            return 1, "failed"
        assert ran == jobs[job]
        for uid in ran:
            shutil.copytree(tmp_path / "fleet" / uid, outdir / uid)
        worker = {**pdk, "stamp_sha256": dict(stamps).get(job, pdk["stamp_sha256"])}
        report_path.write_text(json.dumps({"units": [u for u in rows if u["id"] in ran], "environment": {
            "remote": {"job_id": job, "worker_environment": {"pdk": worker}}}}))
        return 0, ""

    monkeypatch.setattr(fe, "subprocess", SimpleNamespace(run=status))
    monkeypatch.setattr(fe.batch, "run_fleet", run_fleet)


def test_attach_checks_its_jobs_before_it_moves_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "BUILD", tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / fe.REQUEST).write_text(json.dumps({"decks": [{"id": "a"}, {"id": "b"}]}))
    for jobs in ([], ["--resume"], ["batch-shards.json"], ["klt-sim-1", "klt-sim-1"]):
        with pytest.raises(SystemExit, match="job id"):
            fe.attach(jobs)
    for said in ("", '{"error": {}}', '{"unit_count": 1, "shard_index": 0}', '{"unit_count": 2, "shard_index": 1}'):
        monkeypatch.setattr(fe, "subprocess", SimpleNamespace(run=lambda cmd, said=said, **kw: subprocess.CompletedProcess(cmd, 1, said, "why")))
        with pytest.raises(SystemExit, match="klt-sim-1"):
            fe.attach(["klt-sim-1"])
    assert (tmp_path / "out").is_dir() and not (tmp_path / "attempt1").exists()


def test_submit_keeps_an_earlier_launch_and_never_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(fe, "BUILD", tmp_path)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "batch-shards.json").write_text("map")
    calls = []
    monkeypatch.setattr(fe.batch, "run_fleet", lambda request, cwd, **kw: calls.append(kw["job_flags"]) or (0, ""))
    assert fe.submit() == 0
    assert (tmp_path / "attempt1" / "out" / "batch-shards.json").read_text() == "map" and not (tmp_path / "out").exists()
    assert "--resume" not in calls[0]
    done = subprocess.run([sys.executable, fe.__file__, "submit", "--resume"], capture_output=True, text=True)
    assert done.returncode == 1 and "attach <job-id>..." in done.stderr


def test_fresh_stage_collect_and_recheck_over_one_point(tmp_path, monkeypatch):
    point = next(p for p in campaign.points() if p.corner_id == "ss_-40c_3.63v")
    monkeypatch.setattr(fe, "BUILD", tmp_path)
    monkeypatch.setattr(campaign, "points", lambda: [point])
    monkeypatch.setattr(campaign, "staging_pdk", campaign.pinned_pdk)
    stamp, units = fe.plan(campaign.pinned_pdk())
    monkeypatch.setattr(fe.batch, "request_models", lambda p: {"pdk": p.variant, "pdk_expect": {"stamp_sha256": stamp}})
    fe.arrivals.cache_clear()
    fe.stage()
    request = json.loads((tmp_path / fe.REQUEST).read_text())
    assert len(units) == 18
    submitted = [d["id"] for d in request["decks"]]
    assert len(submitted) == 6
    assert set(submitted) == {uid for uid, u in units.items() if u["pattern"] == "mlt3"}
    assert set(fe.RESTARTS) <= set(submitted)
    pdk = {"variant": "gf180mcuD", "stamp_sha256": stamp}

    def returned(uid):
        meta = units[uid]
        deck = tmp_path / "stage" / f"{uid}.spice"
        assert (fe.RESTART_LINE in deck.read_text()) == (uid in fe.RESTARTS)
        assert campaign.file_sha256(deck) == meta["deck_sha256"]
        assert all(campaign.file_sha256(tmp_path / "stage" / n) == v for n, v in meta["includes"].items())
        tree = tmp_path / "out" / uid
        tree.mkdir(parents=True)
        data = text(readings(meta))
        (tree / "scalars.txt").write_text(data)
        result = {"id": uid, "status": "pass", "exit_code": 0, "outputs": ["scalars.txt"], "deck_sha256": meta["deck_sha256"],
                  "missing_outputs": [], "duration_s": 1.0}
        key = {"deck": f"{uid}.spice", "deck_sha256": meta["deck_sha256"], "includes": meta["includes"], "outputs": ["scalars.txt"]}
        (tree / "unit.json").write_text(json.dumps({"key": key, "result": result, "worker_pdk": pdk,
                                                    "output_sha256": {"scalars.txt": hashlib.sha256(data.encode()).hexdigest()}}))
        return result

    report = {"units": [returned(uid) for uid in submitted], "environment": {
        "remote": {"job_id": "klt-sim-0123", "worker_environment": {"pdk": pdk}}}}
    (tmp_path / "report.json").write_text(json.dumps(report))
    path = tmp_path / "record.md"
    monkeypatch.setattr(fe.report, "git_provenance", lambda repo: {"commit": "a" * 40})
    monkeypatch.setattr(campaign, "reserve_record", lambda *args: ("20270102-012345-aaaaaaa", None, path))
    monkeypatch.setattr(campaign, "publish_record", lambda bundle, md, markdown, record: (
        md.write_text(markdown), md.with_suffix(".json").write_text(json.dumps(record))))
    archive = path.with_suffix(".json")
    fe.collect(archive_only=True)
    fe.recheck(archive)
    correction = json.loads(archive.read_text())
    assert correction["pending"] == sorted(submitted)
    assert "12 of 18 planned" in path.read_text() and "**No candidate.**" in path.read_text()
    for change in ({"idle_seed": 1}, {"pending": []}, {"plan_sha256": "0" * 64}):
        archive.write_text(json.dumps({**correction, **change}))
        with pytest.raises(ValueError, match="plan"):
            fe.recheck(archive)
    fe.collect()
    fe.recheck(archive)
    saved = json.loads(archive.read_text())
    assert all(fe.passes(v) for v in saved["units"].values())
    assert "first_launch" not in saved
    for uid in fe.RESTARTS:
        assert saved["units"][uid]["execution"]["job_id"] == "klt-sim-0123"
    assert all(saved["units"][uid]["carried_from"] == fe.CARRIED.name for uid in units.keys() - set(submitted))
    assert saved["idle_seed"] == 0x7ff and saved["idle_ui"] == 60
    # An interrupted launch: one job was collected, one was not. Both are attached into a fresh tree.
    monkeypatch.setattr(fe, "MAX_UNITS", 3)
    (tmp_path / "out" / "batch-shards.json").write_text("{}")
    (tmp_path / "report.json").write_text(json.dumps({**report, "units": report["units"][:3]}))
    (tmp_path / "fleet").mkdir()
    for uid in submitted:
        shutil.copytree(tmp_path / "out" / uid, tmp_path / "fleet" / uid)
    jobs = {"klt-sim-b": submitted[3:], "klt-sim-a": submitted[:3]}
    fleet_stub(tmp_path, monkeypatch, jobs, submitted, report["units"], pdk)
    assert fe.attach(list(jobs)) == 0
    assert (tmp_path / "attempt1" / "out" / "batch-shards.json").is_file() and not (tmp_path / "out" / "batch-shards.json").exists()
    assert json.loads((tmp_path / "attempt1" / "report.json").read_text())["units"] == report["units"][:3]
    fe.collect()
    fe.recheck(archive)
    saved = json.loads(archive.read_text())
    assert all(fe.passes(v) for v in saved["units"].values())
    assert {uid: saved["units"][uid]["execution"]["job_id"] for uid in submitted} == {uid: job for job, ran in jobs.items() for uid in ran}
    assert "New fleet jobs were klt-sim-a, klt-sim-b." in path.read_text()
    # A job that returns no report, a receipt of another deck and another worker model set each cost only their own units.
    receipt = tmp_path / "fleet" / submitted[0] / "unit.json"
    good = receipt.read_text()
    receipt.write_text(good.replace(units[submitted[0]]["deck_sha256"], "0" * 64))
    assert fe.attach([*jobs, "klt-sim-dead"]) == 1
    assert (tmp_path / "attempt2" / "attached" / "klt-sim-a.json").is_file()
    fe.collect()
    rejected = {u: v["rejected"] for u, v in json.loads(archive.read_text())["units"].items() if "rejected" in v}
    assert list(rejected) == [submitted[0]] and "not of the staged deck" in rejected[submitted[0]]
    receipt.write_text(good)
    fleet_stub(tmp_path, monkeypatch, jobs, submitted, report["units"], pdk, stamps={"klt-sim-a": "another"})
    assert fe.attach(list(jobs)) == 0
    fe.collect()
    assert {u for u, v in json.loads(archive.read_text())["units"].items() if "worker PDK" in v.get("rejected", "")} == set(submitted[:3])
    assert fe.attach(["klt-sim-a"]) == 0
    fleet_stub(tmp_path, monkeypatch, jobs, submitted, report["units"], pdk)
    assert fe.attach(["klt-sim-b"]) == 0
    fe.collect()
    fe.recheck(archive)
    assert {u for u, v in json.loads(archive.read_text())["units"].items() if "rejected" in v} == set(submitted[:3])
    assert fe.attach(list(jobs)) == 0
    # A corrupt receipt cannot be replaced by an old execution of a different stimulus.
    lost = submitted[0]
    (tmp_path / "out" / lost / "scalars.txt").write_text("m_dis_max = 0\n")
    fe.collect()
    fe.recheck(archive)
    saved = json.loads(archive.read_text())
    assert [u for u, v in saved["units"].items() if "rejected" in v] == [lost]
    assert f"{len(units) - 1} of {len(units)} planned" in path.read_text()
    # the lost unit holds its wait back, and only its wait
    assert "At **500 ns**, 8 of 9 planned units pass" in path.read_text()
    assert "At **600 ns**, 9 of 9 planned units pass" in path.read_text()
    assert "**The candidate wait is 600 ns from the first committed edge.**" in path.read_text()
    # A sample that reads exactly zero has no ratio. The failure is published and replays.
    faults = {submitted[0]: {"late_p": 0.0, "out_p7": 1107e-9}, submitted[1]: {"first_n": 0.0}}
    for uid, over in faults.items():
        data = text(readings(units[uid], **over))
        (tmp_path / "out" / uid / "scalars.txt").write_text(data)
        receipt = tmp_path / "out" / uid / "unit.json"
        receipt.write_text(json.dumps({**json.loads(receipt.read_text()), "output_sha256": {"scalars.txt": hashlib.sha256(data.encode()).hexdigest()}}))
    fe.collect()
    fe.recheck(archive)
    saved = json.loads(archive.read_text())
    assert not [u for u, v in saved["units"].items() if "rejected" in v]
    assert "undefined (1 of 1 read zero)" in path.read_text()
    assert f"- `{submitted[0]}`: held not met" in path.read_text() and f"- `{submitted[1]}`: in_window not met" in path.read_text()
    assert "**No candidate.**" in path.read_text()
    other = next(u for u in units if u not in submitted)
    for change in ({"measurements": {**saved["units"][other]["measurements"], "dis_max": 0.0}},
                   {"wait_ns": 1.0}, {"rejected": "x"}, {"carried_from": "another.json"}):
        tampered = json.loads(archive.read_text())
        tampered["units"][other].update(change)
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(tampered))
        bad.with_suffix(".md").write_text(path.read_text())
        with pytest.raises(ValueError):
            fe.recheck(bad)
    fe.arrivals.cache_clear()


def test_a_zero_second_link_pulse_is_reported_as_an_amplitude_failure():
    meta, _, _ = unit(pattern="link")
    m = fe.scalars(meta, text(readings(meta, pulse_2=0.0)))
    g = fe.grade(meta, m)
    assert [k for k in fe.screens("link") if not g[k]] == ["in_window"]
    assert fe.apart([(m["pulse_1"], m["pulse_2"]), (2.5, 2.5)]) == "undefined (1 of 2 read zero)"
    assert fe.apart([(2.5, 2.5), (2.5, 2.0)]) == "25.000 %"


RECORD = campaign.RECORDS / "20270102-080505-ad7b18b-first-emission.json"


def test_original_two_launch_history_is_preserved():
    fe.recheck(RECORD)
    record = json.loads(RECORD.read_text())
    units = record["units"]
    assert len(units) == 81 * 18 and record["git"]["dirty"] is False
    peaks = [abs(u["measurements"][name]) for u in units.values() if u["mode"] == "100" for name in ("first_p", "first_n")]
    assert (min(peaks), max(peaks)) == pytest.approx((0.9785, 1.0198), abs=5e-5)
    grades = [u["grade"] for u in units.values()]
    assert max(g["settle_s"] for g in grades) == pytest.approx(445.1e-9, abs=0.05e-9)
    assert max(max(u["measurements"]["dis_max"], -u["measurements"]["dis_min"]) for u in units.values()) < 15e-6
    least = {m: min(x for u in units.values() if u["mode"] == m for x in u["grade"]["margins"].values()) for m in ("100", "10")}
    assert least == {"100": pytest.approx(0.0285, abs=5e-5), "10": pytest.approx(0.2108, abs=5e-5)}
    # two units were rejected once for their start, not for a screen, and run again from a settled one
    assert set(record["first_launch"]) == set(fe.RESTARTS)
    assert all(f["transient_op"] and abs(f["ref_pre"] / f["before_a"] - 1) > 1 for f in record["first_launch"].values())
    assert all(f["deck_sha256"] != units[uid]["deck_sha256"] for uid, f in record["first_launch"].items())


def test_first_restatement_is_preserved():
    path = campaign.RECORDS / "20270102-101155-d9dd170-first-emission-restated.json"
    record = json.loads(path.read_text())
    assert not record["git"]["dirty"]
    assert record["carried_sha256"] == campaign.file_sha256(RECORD)
    assert record["pending"] == sorted(fe.unit_id(k, "mlt3", w, p.corner_id)
                                       for k in fe.KINDS for w in fe.WAITS_NS for p in campaign.points())
    fe.recheck(path)
    report = path.with_suffix(".md").read_text()
    assert "972 of 1458 planned" in report and "**No candidate.**" in report
    assert "486 units pending" in report and "0.9785–1.0198 V" in report


def test_the_corrected_plan_still_matches_every_10base_t_execution():
    stamp, expected = fe.plan(campaign.pinned_pdk())
    units, data = fe.restated(stamp, expected)
    assert data["pending"] == sorted(uid for uid, u in expected.items() if u["pattern"] == "mlt3") and len(data["pending"]) == 486
    kept = [u for u in units.values() if "pending" not in u]
    assert len(kept) == 972 and all(map(fe.passes, kept))
    assert min(x for u in kept for x in u["grade"]["margins"].values()) == pytest.approx(0.2108, abs=5e-5)
