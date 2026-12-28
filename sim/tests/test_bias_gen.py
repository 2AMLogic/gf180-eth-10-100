"""The bias generator (issue #65): the committed netlist says what the design
intends, the benches are what their generator writes, and the campaign's own
arithmetic (decks, equilibrium count) is right. Hermetic: no PDK, no ngspice."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
REPO = SIM.parent
NETLIST = REPO / "design/netlist/bias_gen.spice"

sys.path.insert(0, str(SIM))
sys.path.insert(0, str(REPO / "design"))
from harness import testbench  # noqa: E402


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen_benches = load("bias_gen_benches", SIM / "bias-gen" / "gen_benches.py")
campaign = load("bias_campaign", SIM / "bias-gen" / "campaign.py")


def instances() -> dict[str, list[str]]:
    text = NETLIST.read_text().replace("\n+", " ")
    return {w[0]: w[1:] for w in (line.split() for line in text.splitlines()) if w and w[0][0] in "XV"}


def test_the_reference_sees_only_a_mos_gate():
    touching = {name: words for name, words in instances().items() if "vref" in words}
    assert list(touching) == ["XMNb"]
    assert touching["XMNb"][1] == "vref" and touching["XMNb"][4] == "nfet_03v3", "gate terminal only"


def test_the_current_is_set_by_an_on_chip_poly_resistor():
    r = instances()["XRREF"]
    assert set(r[:2]) == {"vfb", "vss"} and "ppolyf_u" in r


def test_the_outputs_are_unit_ratios_of_the_master():
    top = instances()
    units = {name: int(next(w for w in words if w.startswith("m="))[2:]) for name, words in top.items()
             if name.startswith(("XMPm", "XMPc"))}
    assert units["XMPm"] == units["XMPc"] == 1
    for name, ratio, port in (("100", 48, "iref100"), ("10", 120, "iref10"), ("rx", 1, "irx")):
        assert units[f"XMPm{name}"] == units[f"XMPc{name}"] == ratio
        assert top[f"XMPc{name}"][0] == port
        assert top[f"XMPm{name}"][1] == "pbias"


def test_the_netlist_is_the_generated_sheet(monkeypatch):
    gen = load("gen_bias_gen", REPO / "design" / "gen_bias_gen.py")
    assert (REPO / "design" / "bias_gen.sch").read_text() == gen.top_sheet()
    sheet = {f"X{n}" for n in re.findall(r"\{name=(\w+)\n", gen.top_sheet()) if n != "VPRB"}
    assert sheet == {n for n in instances() if n.startswith("X")}


def test_the_committed_benches_are_what_the_generator_writes(tmp_path):
    gen_benches.generate_all(tmp_path)
    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("testbench/*"))
    assert len(written) == 22
    for rel in written:
        committed = (SIM / rel).read_text()
        fresh = (tmp_path / rel).read_text()
        if rel.name == "tb.json":
            fresh = fresh.replace(str(tmp_path), str(SIM))
        assert fresh == committed, f"{rel} was edited by hand; re-run sim/bias-gen/gen_benches.py"


@pytest.mark.parametrize("bench", [*campaign.BIAS_BENCHES, "bias-tx-trim", "bias-rx-ac"])
def test_each_bench_loads_over_m81_with_the_real_generator(bench):
    tb = testbench.load(SIM / bench / "testbench")
    assert tb.corners == ("m81",) and "wnflag=1" in tb.options
    names = {p.name for p in tb.subckts}
    assert {"bias_gen.spice", "bandgap_top.inc.spice"} <= names


def test_the_grid_is_m81_and_every_unit_is_planned_once():
    plan = campaign.plan(None)
    assert len(campaign.points()) == 81
    assert len({uid for _, uid, *_ in plan}) == len(plan) == 81 * 4 + 81 * 2 + 10


def test_equilibria_counts_every_sign_change(tmp_path):
    f = tmp_path / "eq.txt"
    f.write_text(" 0.0 1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [1.5]
    f.write_text(" 0.0 -1.0\n 1.0 1.0\n 2.0 -1.0\n")
    assert campaign.equilibria(f) == [0.5, 1.5]


def test_real_tx_readiness_shifts_stimuli_and_samples_but_not_code_period():
    tb = testbench.load(SIM / "bias-tx-trim" / "testbench")
    fragment = tb.netlist.read_text()
    assert "Ven en 0 PWL(0 0 5200n 0 5201n" in fragment
    assert "Vmode mode10 0 PWL(0 0 18100n 0 18101n" in fragment
    assert "time-5200n)/200n" in fragment and "time-20200n)/200n" in fragment
    assert "meas tran c100_63_pos FIND v(mdi) AT=17950n" in tb.analyses
    assert "meas tran c10_63_pos FIND v(mdi) AT=32950n" in tb.analyses
    assert "meas tran ready100_min MIN i(vi100) FROM=4700n TO=5199n" in tb.analyses
    assert "meas tran ready10_min MIN i(vi10) FROM=19700n TO=20199n" in tb.analyses
    assert tb.checks["ready10_min_error"]["max"] == 0.01
    manchester = testbench.load(SIM / "bias-tx-10baset" / "testbench")
    assert any("meas tran pdp_iref FIND v(iref10)" in x for x in manchester.analyses)
    assert not any("xmnsr100.m0[id]" in x for x in manchester.analyses)
