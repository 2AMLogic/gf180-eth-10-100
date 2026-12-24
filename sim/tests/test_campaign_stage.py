"""The campaigns' ``stage`` (``sim/tx-line-driver/campaign.py`` and
``sim/rx-front-end/campaign.py``) on a synthetic PDK: no fleet, no ngspice.

``stage`` is where a composed deck is made fit for the fleet, through
``harness.batch.relocate`` (issue #61). The decks it writes are checked the
way the fleet sees them: every include is under ``$PDK_ROOT/<variant>`` or is
a file staged beside the deck, nothing absolute is left, and the request names
the variant the decks were rewritten for. A PDK of another variant, or a deck
naming a file that is neither, stops ``stage`` with a one-line refusal.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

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
        monkeypatch.setattr(module, attr, tmp_path / "build" / tail)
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
