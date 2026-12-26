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
the request its unit was staged in and ``harness.batch.run_local`` (issue #81)
cuts that request to the one deck and runs it.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    monkeypatch.setenv(f"{config['name'].upper()}_PDK_PATH", str(root))
    spec = importlib.util.spec_from_file_location(f"{campaign_name}_campaign", SIM_DIR / campaign_name / "campaign.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for attr, tail in (("BUILD", ""), ("STAGE", "stage"), ("OUT", "fleet")):
        monkeypatch.setattr(module, attr, tmp_path / "build" / tail, raising=False)
    return module


def _stage(module, campaign_name: str):
    return module.stage(None) if campaign_name == "tx-line-driver" else module.stage()


def _staged(module):
    """``(request, [(unit id, deck text)])`` for every request ``stage`` wrote."""
    for path in sorted(module.BUILD.glob("*.request.json")):
        request = json.loads(path.read_text())
        yield request, [(unit["id"], (module.BUILD / unit["deck"]).read_text()) for unit in request["decks"]]


@pytest.mark.parametrize("campaign_name", CAMPAIGNS)
def test_staged_decks_include_only_pdk_files_and_staged_inputs(campaign_name, monkeypatch, tmp_path):
    module = _campaign(campaign_name, monkeypatch, tmp_path)
    _stage(module, campaign_name)
    decks = 0
    pdk_root = f"$PDK_ROOT/{module.PDK_REL}/"
    for request, units in _staged(module):
        assert request["backend"] == "batch" and request["models"]["pdk"] == module.PDK_REL
        for uid, deck in units:
            decks += 1
            targets = INCLUDE.findall(deck)
            assert any(t.startswith(pdk_root) for t in targets), uid
            for target in targets:
                in_pdk, staged = target.startswith(pdk_root), ("/" not in target and (module.STAGE / target).is_file())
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


def test_the_tx_record_reads_the_shared_fleet_summary(monkeypatch, tmp_path):
    module = _campaign("tx-line-driver", monkeypatch, tmp_path)
    report = {"status": "error", "mode": "decks", "unit_count": 45, "passed": 40, "errored": 5, "timed_out": 0,
              "environment": {"remote": {"shards": [{"job_id": "klt-sim-1", "state": "done"},
                                                    {"job_id": "klt-sim-2", "state": "failed",
                                                     "remote": {"error": "shared vCPU budget exceeded"}}]}}}
    assert module.grid_lines(module.fleet_summary(report), {}) == [
        "- **Fleet grid**: error: 45 submitted / 40 passed / 5 errored / 0 timed out; "
        "1 of 2 shards reported an error, 1 of them the shared vCPU budget",
        "- **Units tabulated below**: 0, of which 0 are single local debug points"]
