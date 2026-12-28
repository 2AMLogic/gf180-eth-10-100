"""PR #152 review: the gate-drive probes and the edge attribution of issue #144."""

import importlib.util
import json
import re
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"txld_{name}", SIM / "tx-line-driver" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


campaign = load("campaign")
gen = load("gen_benches")


def selected(expr: str, code: int) -> str:
    """Evaluate the chain ``{code100} < N ? v(a) : (...)`` for ``code``."""
    for limit, node in re.findall(r"\{code100\} < (\d+) \? v\(([^()]*)\)", expr):
        if code < int(limit):
            return node
    return re.search(r"v\((xdut\.xb100[pn]5\.g)\)", expr)[1]


@pytest.mark.parametrize("pol", ["p", "n"])
def test_bank_probe_follows_a_set_bit_at_every_code(pol):
    expr = gen.active_bank_source(pol)
    assert selected(expr, 0) == f"xdut.vg{pol}100"
    for code in range(1, 64):
        assert selected(expr, code) == f"xdut.xb100{pol}{code.bit_length() - 1}.g"


@pytest.mark.parametrize("experiment", ["tx-driver-mlt3", "bias-tx-mlt3"])
def test_committed_mlt3_benches_probe_the_selected_bank(experiment):
    bench = SIM / experiment / "testbench"
    analyses = json.loads((bench / "tb.json").read_text())["analyses"]
    bank = [a for a in analyses if re.match(r"meas tran drv_(on|off)_[pn]_gb_", a)]
    assert len(bank) == 8 and all("v(drvgb" in a for a in bank)
    fragment = next(bench.glob("*.spice")).read_text()
    for pol in ("p", "n"):
        assert gen.active_bank_source(pol) in fragment


def edges_after(times):
    return [{"t": t * 1e-9, "duration": 4e-9} for t in times]


def test_every_edge_is_matched_even_when_late():
    on, off = campaign.switch_times(100.0)
    assert (len(on), len(off)) == (12, 11)
    ons, offs, unmatched = campaign.match_edges(edges_after([t + 5.3 for t in on] + [t + 1.0 for t in off]), 100.0)
    assert (len(ons), len(offs), unmatched) == (12, 11, [])


def test_missing_and_duplicate_edges_are_reported():
    on, off = campaign.switch_times(100.0)
    times = [t + 1.0 for t in on[1:] + off] + [off[0] + 2.0]
    ons, offs, unmatched = campaign.match_edges(edges_after(times), 100.0)
    assert (len(ons), len(offs)) == (11, 11)
    assert len(unmatched) == 2
    assert f"sink-on at {on[0]:g} ns" in unmatched
