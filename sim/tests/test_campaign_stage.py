"""The campaigns' ``stage`` and ``local`` (``sim/tx-line-driver/campaign.py``,
``sim/rx-front-end/campaign.py`` and ``sim/bias-gen/campaign.py``) on a
synthetic PDK: no fleet, no ngspice.

``stage`` is where a composed deck is made fit for the fleet, through
``harness.batch.relocate`` (issue #61). The decks it writes are checked the
way the fleet sees them: every include is under ``$PDK_ROOT/<variant>`` or is
a file staged beside the deck, nothing absolute is left, and the request names
the variant the decks were rewritten for. A PDK of another variant, or a deck
naming a file that is neither, stops ``stage`` with a one-line refusal.

``local <unit-id>`` is the one run a shared host allows. Each campaign names
the request its unit was staged in -- bias-gen and rx-front-end look the
unit's group up in ``units.json`` through ``harness.batch.run_grouped_local``
(issue #117), tx-line-driver the phase in ``units-<phase>.json`` (issue #132)
-- and ``harness.batch.run_local`` (issue #81) cuts that request to the one
deck and runs it.

``submit`` of the two TX campaigns (``sim/tx-line-driver`` and
``sim/tx-edge-10baset``) goes through one executor, ``harness.batch.run_fleet``
(issue #140): the command and the capture of both streams are compared here
campaign by campaign, with ``klt sim`` stubbed. The line driver's ``submit``
is per phase and resumable, and keeps a launch record around that executor.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from harness.corners import sabotage

SIM_DIR = Path(__file__).resolve().parents[1]
CAMPAIGNS = ("tx-line-driver", "rx-front-end")
INCLUDE = re.compile(r'^\.(?:include|lib)\s+"([^"]+)"', re.MULTILINE)


def _campaign(campaign_name: str, monkeypatch, tmp_path, variant: str | None = None):
    """A campaign whose PDK is a synthetic variant directory holding the two
    files ``sim/pdk.json`` names, and whose build tree is under ``tmp_path``."""
    config = json.loads((SIM_DIR / "pdk.json").read_text())
    root = tmp_path / "pdk" / (variant or config["default_variant"])
    for rel in (config["model_lib"], config["design_include"]):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("* synthetic model library\n")
    (root / "SOURCES").write_text("open_pdks synthetic\n")
    monkeypatch.setenv(f"{config['name'].upper()}_PDK_PATH", str(root))
    spec = importlib.util.spec_from_file_location(f"{campaign_name}_campaign", SIM_DIR / campaign_name / "campaign.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for attr, tail in (("BUILD", ""), ("STAGE", "stage"), ("OUT", "fleet")):
        monkeypatch.setattr(module, attr, tmp_path / "build" / tail, raising=False)
    return module


def _rcodes():
    return {"tt": 18, "ff": 5, "ss": 27, "fs": 18, "sf": 18}


def _stage(module, campaign_name: str):
    return module.stage(None, rcodes=_rcodes()) if campaign_name == "tx-line-driver" else module.stage()


def _staged(module):
    """``(request, [(unit id, deck text, deck directory)])`` for every request ``stage`` wrote."""
    for path in sorted(module.BUILD.glob("*.request.json")):
        request = json.loads(path.read_text())
        yield request, [(unit["id"], (module.BUILD / unit["deck"]).read_text(), (module.BUILD / unit["deck"]).parent)
                        for unit in request["decks"]]


@pytest.mark.parametrize("campaign_name", CAMPAIGNS)
def test_staged_decks_include_only_pdk_files_and_staged_inputs(campaign_name, monkeypatch, tmp_path):
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    _stage(module, campaign_name)
    decks = 0
    pdk_root = f"$PDK_ROOT/{module.PDK_REL}/"
    for request, units in _staged(module):
        assert request["backend"] == "batch" and request["models"]["pdk"] == module.PDK_REL
        for uid, deck, deck_dir in units:
            decks += 1
            targets = INCLUDE.findall(deck)
            assert any(t.startswith(pdk_root) for t in targets), uid
            for target in targets:
                in_pdk, staged = target.startswith(pdk_root), ("/" not in target and deck_dir.joinpath(target).is_file())
                assert in_pdk or staged, (uid, target)
            assert not re.findall(r'"(/[^"]*)"', deck), uid
    assert decks


@pytest.mark.parametrize("campaign_name", CAMPAIGNS)
def test_stage_refuses_a_pdk_of_another_variant(campaign_name, monkeypatch, tmp_path):
    """The decks would name the variant that was found while the request kept
    naming the one this block is designed in."""
    module = _campaign(campaign_name, monkeypatch, tmp_path, variant="gf180mcuA")
    with pytest.raises(SystemExit) as refused:
        _stage(module, campaign_name)
    assert "gf180mcuA" in str(refused.value) and module.PDK_REL in str(refused.value)
    assert not list(module.BUILD.glob("*.request.json"))


@pytest.mark.parametrize("campaign_name", CAMPAIGNS)
def test_a_deck_naming_an_unstaged_file_stops_stage(campaign_name, monkeypatch, tmp_path):
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    compose = module.runner.compose_deck

    def with_a_stray_include(tb, pdk, point, **kwargs):
        return compose(tb, pdk, point, **kwargs) + '.include "/elsewhere/extra.spice"\n'

    monkeypatch.setattr(module.runner, "compose_deck", with_a_stray_include)
    with pytest.raises(SystemExit) as refused:
        _stage(module, campaign_name)
    assert re.fullmatch(r"[\w.-]+: [^\n]*/elsewhere/extra\.spice[^\n]*", str(refused.value))
    assert not list(module.BUILD.glob("*.request.json"))


def test_bias_gen_stage_loads_each_testbench_once_per_stage(monkeypatch, tmp_path):
    module = _campaign("bias-gen", monkeypatch, tmp_path)
    loaded = []
    load = module.tb_mod.load

    def counting_load(directory, *args, **kwargs):
        loaded.append(Path(directory).parent.name)
        return load(directory, *args, **kwargs)

    monkeypatch.setattr(module.tb_mod, "load", counting_load)
    for codes in (None, {"real": {"tt": {"100": 63, "10": 7}}, "ideal": {"tt": {"100": 1, "10": 40}}}):
        plan = module.plan(codes)
        loaded.clear()
        module.stage(codes)
        assert sorted(loaded) == sorted({exp for _, _, exp, _, _ in plan})
        units = json.loads((module.BUILD / "units.json").read_text())
        for _, uid, exp, _, over in plan:
            assert units[uid]["params"] == {**load(SIM_DIR / exp / "testbench").params, **over}, uid


def test_bias_traffic_collection_keeps_the_staged_wait_and_codes_after_archive_rejection(monkeypatch, tmp_path):
    module = _campaign("bias-gen", monkeypatch, tmp_path)
    archive = SIM_DIR / "bias-gen/records/20261231-082830-7f80942.json"
    stamp = json.loads(archive.read_text())["jobs"]["trim"]["worker_pdk"]["stamp_sha256"]
    models = {"pdk": "gf180mcuD", "pdk_expect": {"stamp_sha256": stamp}}
    monkeypatch.setattr(module.batch, "request_models", lambda _: models)

    def archived_blob(root, _, name):
        # The real archive predates the first-emission traffic fixtures.
        if name.startswith(("sim/bias-tx-mlt3/", "sim/bias-tx-10baset/")):
            return (root / name).read_bytes() + b"\n"
        return (root / name).read_bytes()

    monkeypatch.setattr(module.report, "git_blob", archived_blob)
    units, _ = module.merge_builds([], archive)
    uid = "bias-tx-mlt3_tt_27c_3.30v"
    assert units[uid]["status"].startswith("archived rejected:")
    assert units[uid]["params"] == {"code100": 32, "code10": 0, "rtrim": 18}
    module.stage(module.codes_of(units), module.reference_calibration(units, models))
    staged = json.loads((module.BUILD / "units.json").read_text())
    traffic = {k: u for k, u in staged.items() if u["group"] == "traffic"}
    assert len(traffic) == 162 and all(u["params"]["speed_wait_ns"] == 2100 for u in traffic.values())
    assert all(traffic[uid]["params"][key] == value for key, value in {"code100": 30, "code10": 30, "rtrim": 18}.items())

    local = module.BUILD / f"local-{uid}"
    local.mkdir()
    (local / "report.json").write_text(json.dumps({"units": [{"id": uid}]}))
    monkeypatch.setattr(module, "verified_scalars", lambda *_: "m_transient_end = 1e-4")
    monkeypatch.setattr(module, "unfinished", lambda *_: None)
    monkeypatch.setattr(module, "grade_unit", lambda *_, **__: {
        "first_emission": {"peak": 1.003026}, "row9": {"passed": True, "failures": []}})
    monkeypatch.setattr(module, "RECORDS", tmp_path / "records")
    assert module.collect(None, from_record=archive) == 0
    (saved_path,) = module.RECORDS.glob("*.json")
    collected = json.loads(saved_path.read_text())["units"]
    for key, unit in traffic.items():
        assert collected[key]["params"] == unit["params"]
        assert collected[key]["status"] == ("local" if key == uid else "missing")
        assert collected[key]["archive_rejections"] == units[key]["archive_rejections"]
    report = saved_path.with_suffix(".md").read_text()
    assert "| 10 → 100 | 2100 | 0 / 0 / 81 | n/a | tt_27c_3.30v: 1.00303 (pass) |" in report
    assert "| 100 → 10 | 2100 | 0 / 0 / 81 |" in report


def test_bias_gen_stage_refuses_a_malformed_manifest_on_first_use(monkeypatch, tmp_path):
    module = _campaign("bias-gen", monkeypatch, tmp_path)
    sim = tmp_path / "sim"
    (sim / "bias-gen-op" / "testbench").mkdir(parents=True)
    (sim / "pdk.json").write_text((SIM_DIR / "pdk.json").read_text())
    manifest = sim / "bias-gen-op" / "testbench" / "tb.json"
    manifest.write_text('{"netlist": }')
    monkeypatch.setattr(module, "SIM", sim)
    with pytest.raises(ValueError) as refused:
        module.stage(None)
    assert str(manifest.resolve()) in str(refused.value)
    assert not list(module.BUILD.glob("*.request.json"))


#: campaign -> (a unit id, the request it was staged in, another of its requests).
#: bias-gen and rx-front-end stage one request per group and name the unit's
#: group in ``units.json``; tx-line-driver stages one request for every unit.
LOCAL_CAMPAIGNS = (("bias-gen", "bias-gen-op_tt", "bias", "trim"),
                   ("rx-front-end", "ac_tt", "ac", "term"),
                   ("tx-line-driver", "mlt3_tt", "tx-line-driver", None))


def _staged_unit(module, uid: str, own: str, other: str | None) -> tuple[dict, dict]:
    """``own``'s request holding ``uid`` beside a decoy deck and, where the
    campaign has more than one request, ``other``'s holding the decoy alone.
    Returns ``own``'s request and ``uid``'s deck entry."""
    deck = {"id": uid, "deck": f"stage/{uid}.spice", "outputs": ["mdi.txt"], "timeout_s": 200}
    decoy = {"id": "decoy", "deck": "stage/decoy.spice", "outputs": [], "timeout_s": 200}
    request = {"backend": "batch", "models": {"pdk": "gf180mcuD"}, "decks": [decoy, deck],
               "options": {"timeout_s": 200, "threads_per_worker": 1}, "batch": {"job_timeout_s": 3600}}
    (module.BUILD / f"{own}.request.json").write_text(json.dumps(request))
    if other:
        (module.BUILD / f"{other}.request.json").write_text(json.dumps({**request, "decks": [decoy]}))
        (module.BUILD / "units.json").write_text(json.dumps({uid: {"group": own}}))
    return request, deck


@pytest.mark.parametrize("campaign_name, uid, own, other", LOCAL_CAMPAIGNS)
def test_local_runs_one_staged_unit_from_its_own_request(campaign_name, uid, own, other, monkeypatch, tmp_path):
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    module.BUILD.mkdir(parents=True)
    request, deck = _staged_unit(module, uid, own, other)
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"units": [{"id": uid, "status": "pass"}]}))

    monkeypatch.setattr(module.batch.subprocess, "run", fake_run)
    assert module.run_local(uid) == 0
    assert seen["command"][:4] == ["klt", "sim", str(module.BUILD / f"local-{uid}.request.json"), "--backend"]
    assert seen["command"][4:6] == ["local", "--format"] and seen["cwd"] == module.REPO
    assert seen["env"]["KLT_SIM_MAX_WORKERS"] == "1" and Path(seen["env"]["PDK_ROOT"]) == tmp_path / "pdk"
    assert json.loads((module.BUILD / f"local-{uid}.request.json").read_text()) == {
        "backend": "local", "models": {"pdk": "gf180mcuD"}, "options": request["options"], "decks": [deck]}
    assert json.loads((module.BUILD / f"{own}.request.json").read_text()) == request


def test_a_local_rx_point_drops_the_fleet_only_pdk_gate(monkeypatch, tmp_path):
    """klt refuses ``require_pdk_match`` on a local backend."""
    module = _campaign("rx-front-end", monkeypatch, tmp_path)
    module.BUILD.mkdir(parents=True)
    request, _ = _staged_unit(module, "ac_tt", "ac", None)
    request["options"]["require_pdk_match"] = True
    (module.BUILD / "ac.request.json").write_text(json.dumps(request))
    (module.BUILD / "units.json").write_text(json.dumps({"ac_tt": {"group": "ac"}}))
    monkeypatch.setattr(module.batch.subprocess, "run", lambda command, **kwargs: SimpleNamespace(
        returncode=0, stderr="", stdout=json.dumps({"units": [{"id": "ac_tt", "status": "pass"}]})))
    assert module.run_local("ac_tt") == 0
    assert "require_pdk_match" not in json.loads((module.BUILD / "local-ac_tt.request.json").read_text())["options"]


@pytest.mark.parametrize("campaign_name, own", [(campaign, own) for campaign, _, own, _ in LOCAL_CAMPAIGNS])
def test_local_refuses_a_unit_that_was_not_staged(campaign_name, own, monkeypatch, tmp_path):
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    monkeypatch.setenv("GF180_PDK_PATH", str(tmp_path / "missing-pdk"))
    module.BUILD.mkdir(parents=True)
    (module.BUILD / f"{own}.request.json").write_text(json.dumps({"decks": []}))
    (module.BUILD / "units.json").write_text("{}")

    def no_run(*args, **kwargs):
        raise AssertionError("klt must not run for a unit that was never staged")

    monkeypatch.setattr(module.batch.subprocess, "run", no_run)
    with pytest.raises(SystemExit) as refused:
        module.run_local("zzz")
    assert str(refused.value) == "no unit 'zzz'"


#: The TX campaigns' ``submit``: the job flags each adds to the shared command,
#: and where its run goes under the build tree (units, report, transcript,
#: stdout).  The line driver submits one phase at a time (issue #132).
TX_SUBMITS = (
    ("tx-line-driver", ["--max-units-per-job", "91", "--max-concurrent-jobs", "2"],
     ("fleet-trim", "fleet-report-trim.json", "transcript-trim.log", "stdout-trim.json"), "klt sim trim"),
    ("tx-edge-10baset", ["--max-units-per-job", "16", "--max-concurrent-jobs", "2"],
     ("fleet", "fleet-report.json", "fleet-transcript.log", "fleet-stdout.json"), "klt sim"))
#: (klt exit, klt stdout, klt stderr): a run that returned, and a launch the
#: fleet refused before writing a report.
OUTCOMES = ((0, '{"units": []}', "klt: launched\n"), (4, "", '{"message": "batch_no_capacity: full"}\n'))


def _klt_stub(module, monkeypatch, code, stdout, stderr, report=None):
    """Stub ``klt sim`` for the campaign's ``submit``; returns what it was given."""
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)
        kwargs["stderr"].write(stderr)
        if report is not None:
            Path(command[command.index("--report-out") + 1]).write_text(report)
        return SimpleNamespace(returncode=code, stdout=stdout)

    monkeypatch.setattr(module.batch.subprocess, "run", fake_run)
    return seen


@pytest.mark.parametrize("campaign_name, job_flags, paths, label", TX_SUBMITS)
@pytest.mark.parametrize("code, stdout, stderr", OUTCOMES)
def test_submit_runs_the_staged_request_on_the_fleet_and_keeps_klts_streams(
        campaign_name, job_flags, paths, label, code, stdout, stderr, monkeypatch, tmp_path, capsys):
    """Both TX campaigns share ``harness.batch.run_fleet``: the same command
    prefix, output flags and capture, run from the repo. A nonzero exit that
    left no report comes back as the code with the transcript of why."""
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    module.BUILD.mkdir(parents=True)
    outdir, report, transcript, stdout_name = (module.BUILD / name for name in paths)
    request = module.BUILD / "trim.request.json"
    request.write_text('{"decks": []}')
    seen = _klt_stub(module, monkeypatch, code, stdout, stderr)
    assert module.submit("trim" if campaign_name == "tx-line-driver" else request) == code
    assert seen["command"] == [
        "klt", "sim", str(request), "--backend", "batch", "--wait-for-capacity", "600",
        *job_flags, "--format", "json", "-o", str(outdir), "--report-out", str(report)]
    assert seen["cwd"] == module.REPO and seen["check"] is False
    assert not report.exists()
    assert transcript.read_text() == stderr
    assert stdout_name.read_text() == stdout
    assert capsys.readouterr().out == f"{label} exit {code}; transcript {transcript}\n"


def test_tx_line_driver_submit_keeps_its_launch_record_and_resume_guard(monkeypatch, tmp_path):
    """The transcript is appended across launches and only this launch's error
    is recorded; a report is bound to the launch that wrote it; ``--resume`` is
    passed through, and refused once the staged request has changed."""
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    module.BUILD.mkdir(parents=True)
    request = module.BUILD / "trim.request.json"
    request.write_text('{"decks": []}')
    identity = module.batch.request_identity(request)
    launch = module.BUILD / "launch-trim.json"

    _klt_stub(module, monkeypatch, 4, "", '{"message": "full"}\n')
    assert module.submit("trim") == 4
    assert json.loads(launch.read_text()) == {"request_sha256": identity, "exit_code": 4, "error": "full"}

    _klt_stub(module, monkeypatch, 3, "", "klt: died\n")
    assert module.submit("trim") == 3
    assert json.loads(launch.read_text()) == {"request_sha256": identity, "exit_code": 3}
    assert (module.BUILD / "transcript-trim.log").read_text() == '{"message": "full"}\nklt: died\n'

    seen = _klt_stub(module, monkeypatch, 0, "", "", report='{"units": []}')
    assert module.submit("trim", resume=True) == 0
    assert "--resume" in seen["command"]
    assert json.loads(launch.read_text())["report_sha256"] == module.sha256_file(module.BUILD / "fleet-report-trim.json")

    request.write_text('{"decks": [], "changed": true}')
    seen = _klt_stub(module, monkeypatch, 0, "", "")
    with pytest.raises(SystemExit, match="Refusing resume"):
        module.submit("trim", resume=True)
    assert not seen


def test_rx_local_refuses_a_replay_unit_before_line_waveforms_exist(monkeypatch, tmp_path):
    module = _campaign("rx-front-end", monkeypatch, tmp_path)
    uid = "r0m_tt_27c_3.30v"
    module.stage()
    assert json.loads((module.BUILD / "units.json").read_text())[uid]["group"] == "replay"
    assert not (module.BUILD / "replay.request.json").exists()

    with pytest.raises(SystemExit) as refused:
        module.run_local(uid)
    assert str(refused.value) == f"no unit {uid!r}: replay.request.json has not been staged"
    assert not list(module.BUILD.glob("local-*"))


def test_rx_replay_decks_are_staged_from_line_trees_that_ran_the_staged_benches(monkeypatch, tmp_path):
    """``stage`` reads the line waveforms only once the line decks are staged,
    and only from a tree that ran the deck staged for it: after the line
    benches ran, a second ``stage`` writes the replay decks; a line tree of
    another staging lends none, and a length without one is left out."""
    module = _campaign("rx-front-end", monkeypatch, tmp_path)
    module.stage()
    assert not (module.BUILD / "replay.request.json").exists()
    request = json.loads((module.BUILD / "line.request.json").read_text())
    assert request["options"]["require_pdk_match"] is True and request["models"]["pdk"] == "gf180mcuD"

    def line_tree(len_m: int, *, ran: str | None = None, local: bool = False,
                  voltage: float = 0.001, stop_ns: int | None = None) -> Path:
        """A line bench's tree with a pin waveform; ``ran`` is the deck text it
        ran, the staged one unless given."""
        uid = f"line{len_m}"
        tree = (module.BUILD / f"local-{uid}" if local else module.OUT / "line") / uid
        tree.mkdir(parents=True, exist_ok=True)
        (tree / "stdout.bin").write_bytes(b"")
        if stop_ns is None:
            stop_ns = 33319 if len_m else 32784
        (tree / "pin.txt").write_text("".join(f"{i}e-9 {voltage}\n" for i in range(stop_ns + 1)))
        deck = (module.STAGE / f"{uid}.spice").read_text() if ran is None else ran
        includes = {target: hashlib.sha256((module.STAGE / target).read_bytes()).hexdigest()
                    for target in INCLUDE.findall(deck) if not target.startswith("$PDK_ROOT")}
        key = {"deck": f"{uid}.spice", "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(), "inputs": {}, "includes": includes}
        result = {"id": uid, "status": "pass", "exit_code": 0}
        recorded = {"pin.txt": hashlib.sha256((tree / "pin.txt").read_bytes()).hexdigest()}
        (tree / "unit.json").write_text(json.dumps({"record_version": 1, "key": key, "result": result, "output_sha256": recorded,
                                                  "worker_pdk": {"variant": "gf180mcuD", "stamp_sha256": pin}}))

        return tree

    # The fleet trees are of a launch that pinned the PDK the workers report.
    pin = module.pinned_pdk("line")
    assert pin
    (module.BUILD / "line-launch.json").write_text(json.dumps({"resume": False, "request_sha256": "x", "pdk_stamp": pin}))
    local = line_tree(0, local=True)
    line_tree(50, stop_ns=2)
    line_tree(100, ran="* a deck of another staging\n")
    # A higher-priority, equally valid line result arrives during composition.
    write_replay = module.gen.write_replay

    def fleet_arrives(directory, samples, length, amplitude):
        if not (module.OUT / "line/line0").exists():
            line_tree(0, voltage=-0.001)
        return write_replay(directory, samples, length, amplitude)

    monkeypatch.setattr(module.gen, "write_replay", fleet_arrives)
    requests = module.stage()
    inputs = json.loads((module.STAGE / module.INPUTS).read_text())
    expected = module.sha256_file(local / "pin.txt")
    assert {entry["line"]["pin_sha256"] for entry in inputs.values() if "line" in entry} == {expected}
    fragment = module.tb_mod.load(module.replay_dir(0, 1.0)).netlist
    assert "Vpin rxp rxn PWL(0n 0.001 1n 0.001" in fragment.read_text()
    assert [d["id"] for d in json.loads(requests["replay"].read_text())["decks"] if not d["id"].startswith("r0m_")] == []
    assert len(json.loads(requests["nominal"].read_text())["decks"]) == 3
    line_tree(100)
    requests = module.stage()
    decks = [d["id"] for d in json.loads(requests["replay"].read_text())["decks"]]
    assert len(decks) == 94 and not [uid for uid in decks if uid.startswith("r50m_")]
    assert len(json.loads(requests["nominal"].read_text())["decks"]) == 6
    line_tree(50)
    assert len(json.loads(module.stage()["replay"].read_text())["decks"]) == 95


def test_the_tx_record_reads_the_shared_fleet_summary(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    report = {"status": "error", "mode": "decks", "unit_count": 45, "passed": 40, "errored": 5, "timed_out": 0,
              "environment": {"remote": {"shards": [{"job_id": "klt-sim-1", "state": "done"},
                                                    {"job_id": "klt-sim-2", "state": "failed",
                                                     "remote": {"error": "shared vCPU budget exceeded"}}]}}}
    assert module.grid_lines({"trim+trim_real": report, "mlt3": {}}, {}) == [
        "- **Fleet grid (trim+trim_real)**: error: 45 submitted / 40 passed / 5 errored / 0 timed out; "
        "1 of 2 shards reported an error, 1 of them the fleet's capacity; jobs klt-sim-1, klt-sim-2",
        "- **Fleet grid (mlt3)**: not submitted; pending, not passed",
        "- **Units tabulated below**: 0, of which 0 are single local debug points"]


def test_rx_stage_hashes_the_bytes_it_composed_from(monkeypatch, tmp_path):
    """A manifest changed right after it was loaded is recorded as the one the
    deck was composed from, so the change ungrades what runs that deck."""
    module = _campaign("rx-front-end", monkeypatch, tmp_path)
    manifest = module.SIM / module.EXPERIMENTS["ac"] / "testbench" / "tb.json"
    original = manifest.read_bytes()
    load, read_bytes = module.tb_mod.load, Path.read_bytes
    changed = []

    def load_then_change(directory):
        loaded = load(directory)
        if loaded.directory == manifest.parent:
            changed.append(True)
        return loaded

    monkeypatch.setattr(module.tb_mod, "load", load_then_change)
    monkeypatch.setattr(Path, "read_bytes", lambda self: b"changed" if changed and self == manifest else read_bytes(self))
    module.stage()
    inputs = json.loads((module.STAGE / module.INPUTS).read_text())["ac_tt_27c_3.30v"]["files"]
    assert inputs[module.repo_path(manifest)] == hashlib.sha256(original).hexdigest()


def test_tx_results_require_matching_successful_complete_receipts(monkeypatch, tmp_path):
    """A failed retry or a partial stdout cannot qualify a code or count toward coverage."""
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    phase = "trim"
    request = module.stage(None, [phase])
    uid = "trim_tt_27c_3.30v"
    units = json.loads((module.BUILD / f"units-{phase}.json").read_text())
    meta = units[uid]
    inputs = json.loads((module.BUILD / f"inputs-{phase}.json").read_text())[phase]
    values = {key: 0.0 for key in inputs["measure"]}
    values["transient_end"] = inputs["stop_s"]
    for mode, nominal in (("100", 1.0), ("10", 2.5)):
        for c in range(64):
            for pol, sign in (("pos", 1), ("neg", -1)):
                values[f"c{mode}_{c}_{pol}"] = sign * nominal * (0.55 + 0.0145 * c)
    tree = module.BUILD / f"fleet-{phase}" / uid
    tree.mkdir(parents=True)
    receipt = {"record_version": 1, "key": {"deck": f"{uid}.spice",
                "deck_sha256": meta["deck_sha256"], "includes": meta["includes"]}}
    good = {"id": uid, "status": "pass", "exit_code": 0, "timed_out": False,
            "missing_outputs": [], "deck_sha256": meta["deck_sha256"]}
    report_path = module.BUILD / f"fleet-report-{phase}.json"

    def write(result, measurements=values, *, key=receipt["key"]):
        for stream in ("stdout.bin", module.SCALARS):
            (tree / stream).write_text("".join(f"m_{name} = {value:.15g}\n" for name, value in measurements.items()))
        hashes = {module.SCALARS: module.sha256_file(tree / module.SCALARS)}
        (tree / "unit.json").write_text(json.dumps({**receipt, "key": key, "result": result, "output_sha256": hashes}))
        report_path.write_text(json.dumps({"units": [result]}))
        (module.BUILD / f"launch-{phase}.json").write_text(json.dumps({
            "request_sha256": module.batch.request_identity(request),
            "report_sha256": module.sha256_file(report_path),
        }))
        return module.load_units()[0]

    valid = write(good)
    assert valid[uid]["graded"] and valid[uid]["row26"]["passed"]
    assert module.codes_of(valid)["ideal"]["tt"] == {"100": 31, "10": 31}
    for bad in ({"status": "error"}, {"exit_code": 1}, {"timed_out": True},
                {"missing_outputs": ["something"]}, {"deck_sha256": "other"}, {"stdout_partial": True}):
        rejected = write({**good, **bad})
        assert not rejected[uid]["graded"] and "trim" not in rejected[uid]
        assert not module.codes_of(rejected)["ideal"]
    missing = dict(values)
    missing.pop("vgs100p_min")
    assert not write(good, missing)[uid]["graded"]
    short = dict(values, transient_end=inputs["stop_s"] / 2)
    assert not write(good, short)[uid]["graded"]
    assert not write(good, key={**receipt["key"], "includes": {}})[uid]["graded"]

    # Another point's scalar stream is not the one the receipt hashed.
    write(good)
    (tree / module.SCALARS).write_text((tree / module.SCALARS).read_text() + "m_c100_0_pos = 0.1\n")
    assert not module.load_units()[0][uid]["graded"]
    assert f"print m_vgs100p_min >> {module.SCALARS}" in (module.BUILD / f"stage-{phase}" / f"{uid}.spice").read_text()

    # Restaging the same unit ID with changed deck contents cannot lend the old
    # output a code, even if the report and receipt still claim success.
    write(good)
    deck = module.BUILD / f"stage-{phase}" / f"{uid}.spice"
    deck.write_text(deck.read_text() + "\n* changed deck\n")
    assert not module.load_units()[0][uid]["graded"]


def test_real_tx_requires_a_complete_reference_map_before_replacing_a_phase(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    benches = ["trim_real", "mlt3_real", "10baset_real", "trim"]
    phase = module.phase_name(benches)
    codes = {**_rcodes(), "sf": 0, "fs": 31}
    module.stage(None, benches, codes)
    units, _ = module.load_units()
    assert {u["bench"] for u in units.values()} == set(benches)
    for uid, u in units.items():
        deck = (module.BUILD / f"stage-{phase}" / f"{uid}.spice").read_text()
        if u["bias"] == "real":
            code = codes[u["point"]["corner"]]
            assert u["params"]["rtrim"] == code
            assert f".param rtrim={code}" in deck.splitlines()
        else:
            assert "rtrim" not in u["params"] and ".param rtrim=" not in deck
    monkeypatch.setattr(module, "RECORDS", tmp_path / "records")
    record = module.write_record({}, units, None)
    assert "ff = 5; fs = 31; sf = 0; ss = 27; tt = 18" in record.read_text()
    assert "untrimmed" not in record.read_text()
    assert json.loads(record.with_suffix(".json").read_text())["units"]["trim_real_tt_27c_3.30v"]["params"]["rtrim"] == 18
    trim = units["trim_real_tt_27c_3.30v"]
    traffic = units["mlt3_real_tt_27c_3.30v"]
    trim["graded"] = traffic["graded"] = True
    trim["reference_pdk_stamp"] = traffic["reference_pdk_stamp"] = "test-stamp"
    module.check_references(units)
    traffic["params"]["rtrim"] = 19
    with pytest.raises(SystemExit, match="conflicting reference codes for tt"):
        module.check_references(units)
    for invalid in (None, {}, {"tt": 18}, {**codes, "tt": True}, {**codes, "ss": 32}):
        with pytest.raises(SystemExit, match="--rcodes"):
            module.stage(None, benches, invalid)
    assert (module.BUILD / f"stage-{phase}" / "trim_real_tt_27c_3.30v.spice").exists()


def test_tx_only_counts_real_sweeps_with_matching_calibration_and_worker_models(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    records = SIM_DIR / "bias-gen" / "records"
    thin = json.loads((records / "20261229-084701-0b8c5d8.json").read_text())
    revised = json.loads((records / "20261231-061100-6c4e556-held-code-partial.json").read_text())
    old_codes = {corner: thin["units"][f"bias-gen-op_{corner}_27c_3.30v"]["rtrim_sweep"]["code"] for corner in _rcodes()}
    assert old_codes["ff"] == 5
    recorded = {uid.replace("bias-tx-trim_", "trim_real_"): value["grade"]
                for uid, value in revised["trim"].items() if uid.startswith("bias-tx-trim_ff_")}
    assert len(recorded) == 4
    monkeypatch.setattr(module, "matching_result", lambda *args: None)
    monkeypatch.setattr(module, "grade_candidate", lambda meta, inputs, tree: {"trim": recorded[tree.name]})
    models = module.batch.request_models(module.pdk_mod.find_pdk(SIM_DIR))
    stamp = models["pdk_expect"]["stamp_sha256"]
    netlist = "design/netlist/bias_gen.spice"
    inputs = {name: module.sha256_file(module.REPO / name)
              for name in (netlist, "design/netlist/bandgap_top.inc.spice")}
    # Both records use these bias DUTs. A model-matching old calibration still
    # cannot qualify the four code-5 sweeps on the revised DUT.
    old_inputs = {**inputs, netlist: "0cc15c83534d167bd23fca2c0d3e391695e4cf55d72b94989065796c2bc8a689"}
    sections = {p.corner.name: list(p.corner.sections) for p in module.points()}
    stale = {"codes": old_codes, "sections": sections, "inputs": old_inputs, "models": models}
    current = {"codes": {**old_codes, "ff": 4}, "sections": sections, "inputs": inputs, "models": models}
    report_path = module.BUILD / "fleet-report-trim_real.json"

    def load(calibration, worker_stamp):
        request = module.stage(None, ["trim_real"], calibration)
        report_path.write_text(json.dumps({"units": [{"id": uid, "status": "pass"} for uid in recorded],
                                            "environment": {"remote": {"worker_environment": {
                                                "pdk": {"stamp_sha256": worker_stamp}}}}}))
        (module.BUILD / "launch-trim_real.json").write_text(json.dumps({
            "request_sha256": module.batch.request_identity(request),
            "report_sha256": module.sha256_file(report_path),
        }))
        units, _ = module.load_units()
        return [units[uid] for uid in recorded]

    assert all(unit["graded"] and not module.eligible(unit) and "lack calibration provenance" in unit["reference_issue"]
               for unit in load(old_codes, stamp))
    assert all(unit["graded"] and not module.eligible(unit) and "different bias" in unit["reference_issue"]
               for unit in load(stale, stamp))
    wrong_models = {**current, "models": {**models, "pdk_expect": {"stamp_sha256": "stale-models"}}}
    assert all(unit["graded"] and not module.eligible(unit) and "different or unverified PDK" in unit["reference_issue"]
               for unit in load(wrong_models, stamp))
    assert all(unit["graded"] and not module.eligible(unit) and "did not attest" in unit["reference_issue"]
               for unit in load(current, "worker-model-drift"))
    assert all(module.eligible(unit) and unit["params"]["rtrim"] == 4 for unit in load(current, stamp))
    # The harness's negative control: typical sections under the same case names.
    points = module.points()
    typical = {c.name: c for c in sabotage([p.corner for p in points])}
    monkeypatch.setattr(module, "points",
                        lambda: [dataclasses.replace(p, corner=typical[p.corner.name]) for p in points])
    assert all(unit["graded"] and not module.eligible(unit) and "process sections differ" in unit["reference_issue"]
               for unit in load(current, stamp))


def test_tx_missing_code_pair_never_stages_enabled_traffic(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    path = module.stage({"ideal": {"tt": {"100": 30, "10": None}}}, ["mlt3", "10baset_real"], _rcodes())
    assert json.loads(path.read_text())["decks"] == []
    assert all(meta["unprovisioned"] for meta in json.loads((module.BUILD / "units-mlt3+10baset_real.json").read_text()).values())


def test_tx_signed_limits_and_missing_terminals(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    tb = module.tb_mod.load(SIM_DIR / "tx-driver-mlt3/testbench")
    checks = tb.checks
    assert checks["pcsp_vgs_min"]["min"] == -3.63
    assert checks["pas100n_vdb_min"]["min"] == -0.3
    assert checks["mpmode_vdb_max"]["max"] == 0.3
    assert checks["pas100n_vgb_max"]["max"] == 6.0
    selected = {key: checks[key] for key in ("pcsp_vgs_min", "pas100n_vdb_min", "mpmode_vdb_max")}
    valid = {"pcsp_vgs_min": -1.8, "pas100n_vdb_min": -0.1, "mpmode_vdb_max": 0.1}
    assert not module.check_failures(selected, valid)
    assert set(module.check_failures(selected, {**valid, "pas100n_vdb_min": -0.31})) == {"pas100n_vdb_min"}
    assert set(module.check_failures(selected, {"pcsp_vgs_min": -1.8})) == {"pas100n_vdb_min", "mpmode_vdb_max"}


def test_tx_miss_sizes_and_equal_code_mean_step(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    assert module.amplitude_misses("row 9", [{"v": 0.905224, "t": 1e-6}], 0.95, 1.05, "hold")[0][-1] == "44.8 mV under"
    assert module.amplitude_misses("row 14", [{"v": -2.9, "t": 1e-6}], 2.2, 2.8, "link pulse")[0][-1] == "100 mV over"
    assert module.mean_step({"c100_63_pos": 1.6, "c100_0_pos": 0.5,
                             "c100_63_neg": -1.7, "c100_0_neg": -0.5}, "100", 1.0) == pytest.approx(2.3 / 126)


def test_tx_unsettled_reference_cannot_provision_even_with_all_trim_samples(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    module.stage(None, ["trim_real"], _rcodes())
    uid = "trim_real_fs_27c_3.30v"
    meta = json.loads((module.BUILD / "units-trim_real.json").read_text())[uid]
    inputs = json.loads((module.BUILD / "inputs-trim_real.json").read_text())["trim_real"]
    measurements = {key: 0.0 for key in inputs["measure"]}
    measurements["transient_end"] = inputs["stop_s"]
    for mode in ("100", "10"):
        measurements[f"ready{mode}_late"] = 0.002
        measurements[f"ready{mode}_min"] = 0.002
        measurements[f"ready{mode}_max"] = 0.002
    measurements["ready100_min_error"] = 0.25
    tree = tmp_path / "sim-result"
    tree.mkdir()
    (tree / module.SCALARS).write_text("".join(f"m_{k} = {v:.15g}\n" for k, v in measurements.items()))
    with pytest.raises(module.Ungradable, match="reference not ready"):
        module.grade_candidate(meta, inputs, tree)


def _sweep(vdd: float, unit_a: float, over: dict[tuple[str, int], float] | None = None) -> dict[str, float]:
    """Per-code measurements of a trim sweep: every sink's VGD at ``code`` is
    minus the floating end, VDD + (36 + code) x ``unit_a`` x 12.5 ohm, less a
    0.1 V switching overshoot, with the 100-mode sweep at 2/5 of the 10-mode
    current, unless ``over`` replaces a (mode, code) value.  The MDI sample is
    24.99 ohm x the current."""
    m = {"transient_end": 1.0}
    tags = _tx_module().SINK_TAGS
    for mode, scale in (("100", 1.0), ("10", 2.5)):
        for code in range(64):
            current = (36 + code) * scale * unit_a
            vgd = (over or {}).get((mode, code), -(vdd + current * 12.5 + 0.1))
            for tag in tags:
                m[f"vgd{mode}_{tag}_c{code}"] = vgd
            m[f"vpk{mode}_c{code}"] = -vgd
            m[f"vly{mode}_c{code}"] = vdd - current * 12.5
            m[f"c{mode}_{code}_pos"] = current * 24.99
            m[f"c{mode}_{code}_neg"] = -current * 24.99
    return m


def _tx_module():
    """The tx-line-driver campaign, loaded without a PDK or build tree."""
    spec = importlib.util.spec_from_file_location("tx_campaign_codes", SIM_DIR / "tx-line-driver" / "campaign.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tx_code_attribution_finds_the_code_of_an_excursion():
    module = _tx_module()
    # Ideal unit current 0.6 mA: the floating end at code 63 is 3.63 + 99 x 2.5 x 0.6 mA x 12.5 ohm = 5.49 V.
    ideal = {"graded": True, "measurements": _sweep(3.63, 0.6e-3), "bench": "trim", "point": {"corner": "ff", "temp_c": 27.0, "vdd": 3.63}}
    # Real generator at ff: 1.27x the unit current, 5.98 V at code 63, past the ceiling from code 60.
    real = {"graded": True, "measurements": _sweep(3.63, 0.761e-3), "bench": "trim_real", "point": {"corner": "ff", "temp_c": 27.0, "vdd": 3.63}}
    assert module.worst_vgd(real, "10", 63) == pytest.approx(-(3.63 + 99 * 2.5 * 0.761e-3 * 12.5 + 0.1))
    assert module.first_code_under(real, "10", module.GATE_CEILING_V) == 60
    assert module.first_code_under(real, "100", module.GATE_CEILING_V) is None
    assert module.first_code_under(ideal, "10", module.GATE_CEILING_V) is None
    assert module.worst_vgd({**ideal, "measurements": {k: v for k, v in ideal["measurements"].items() if not k.startswith("vgd10_10n")}}, "10", 63) is None
    cell = module.code_cell(real, "10", 16, 3.63)
    assert cell.split(" | ")[0] == "16"
    assert cell.split(" | ")[3] == "60"
    assert float(cell.split(" | ")[4].removesuffix(" V")) == pytest.approx(3.63 + 99 * 2.5 * 0.761e-3 * 12.5 + 0.1, rel=1e-3)
    assert float(cell.split(" | ")[5].removesuffix(" V")) == pytest.approx(3.63 + 99 * 2.5 * 0.761e-3 * 24.99 / 2, rel=1e-3)
    assert cell.split(" | ")[1] == "-4.967 V" and cell.split(" | ")[2] == "-6.084 V"
    assert module.code_cell({"graded": False}, "10", 16, 3.63).startswith("-- |")
    units = {"trim_ff_27c_3.63v": ideal, "trim_real_ff_27c_3.63v": real}
    codes = {"ideal": {"ff": {"100": 28, "10": 29}}, "real": {"ff": {"100": 16, "10": 16}}}
    lines = module.code_attribution_lines(units, codes)
    row = next(line for line in lines if line.startswith("| ff | 27 C | 3.63 V | 10 |"))
    assert row.split(" | ")[4:10] == ["29", "-4.949 V", "-5.586 V", "none", "5.586 V", "5.486 V"]
    assert row.split(" | ")[10:16] == ["16", "-4.967 V", "-6.084 V", "60", "6.084 V", "5.983 V |"]
    summary = [line for line in lines if line.startswith("- real, 10 mode")]
    assert len(summary) == 1 and "the ceiling is passed at 1 of 1 points, from code 60 (trim_real_ff_27c_3.63v); at those first codes the worst VGD is -6.013 V" in summary[0]
    assert "at code 63 the worst VGD is -6.084 V" in summary[0]
    assert "at the held code of each corner the worst VGD is -4.967 V (trim_real_ff_27c_3.63v), 1033 mV inside the ceiling" in summary[0]
    assert any(line.startswith("- ideal, 100 mode") and "no complete per-code sweep" in line for line in lines) is False
    assert any(line.startswith("- ideal, 100 mode, 1 points: no point passes the ceiling at any code") for line in lines)


@pytest.mark.parametrize("experiment", ["tx-driver-trim", "bias-tx-trim"])
def test_trim_benches_probe_every_sink_per_code(experiment):
    """The committed trim benches carry the per-code VGD of all four sinks
    and the pin's peak and valley per code and mode, on the four VGD nodes the
    fragment brings out (issue #142); the traffic benches do not."""
    tb = json.loads((SIM_DIR / experiment / "testbench" / "tb.json").read_text())
    names = set(tb["measure"])
    for mode in ("100", "10"):
        for code in range(64):
            for tag in ("100p", "100n", "10p", "10n"):
                assert f"vgd{mode}_{tag}_c{code}" in names
            assert {f"vpk{mode}_c{code}", f"vly{mode}_c{code}"} <= names
    fragment = (SIM_DIR / experiment / "testbench" / tb["netlist"]).read_text()
    # Each node is the minimum over the fixed sink and the six bank sinks of
    # that output, read from the DUT so a new sink cannot go unprobed.
    dut = (SIM_DIR.parent / "design" / "netlist" / "tx_line_driver.spice").read_text()
    sinks = {(f"{mode}{pol}", f"xdut.{inst.lower()}.g", pin)
             for inst, mode, pol, pin in re.findall(r"^(XB(100|10)([pn])\d) \S+ \S+ avdd (tx[pn]) vss txdrv_bit", dut, re.M)}
    sinks |= {(f"{mode}{pol}", f"xdut.{gate}", pin)
              for mode, pol, pin, gate in re.findall(r"^XMoff(100|10)([pn]) (tx[pn]) (\S+) ", dut, re.M)}
    assert len(sinks) == 4 * 7
    for tag in ("100p", "100n", "10p", "10n"):
        source = re.search(rf"^Bvgd{tag} vgd{tag} 0 V='(.*)'$", fragment, re.M)[1]
        probed = re.findall(r"v\(([\w.]+)\)-v\((tx[pn])\)", source)
        assert sorted(probed) == sorted((gate, pin) for t, gate, pin in sinks if t == tag)
    for card in tb["analyses"]:
        if card.startswith("meas tran vgd10_100p_c63 "):
            assert card.endswith("FROM=32800n TO=33000n") if experiment == "bias-tx-trim" else card.endswith("FROM=25800n TO=26000n")
    traffic = json.loads((SIM_DIR / experiment.replace("trim", "mlt3") / "testbench" / "tb.json").read_text())
    assert not any(re.fullmatch(r"(?:vgd.+|vpk|vly|c\d+)_c\d+", name) for name in traffic["measure"])
