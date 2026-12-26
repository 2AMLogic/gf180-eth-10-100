"""The 100BASE-TX receive front end of issue #49: the committed schematic
sheets and netlist are what their generator writes and say what it means,
the AC bench (the issue #55 grid, built from the generator) is labelled as
the schematic evidence it is, and on the pinned toolchain one PVT point
shows the equalizer boosting and both slicers switching, while the first
cut's 153 fF capacitors show no boost.

The simulator tests need ``ngspice``, the ``gf180mcuD`` PDK and the toolchain
``sim/toolchain.json`` pins; when any is absent they skip with the reason.
Each runs one PVT point (``tt``, 27 C, 3.3 V) on this host, which is the
single-corner probe the dispatch rules allow.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1]
REPO = SIM_DIR.parent
DESIGN = REPO / "design"
sys.path.insert(0, str(DESIGN))
sys.path.insert(0, str(SIM_DIR / "rx-front-end"))
import gen_rx_front_end as gen  # noqa: E402
import gen_benches  # noqa: E402

from harness import pdk, runner, testbench, toolchain  # noqa: E402
from harness.corners import PvtPoint, resolve_corners  # noqa: E402
from harness.pdk import PdkConfigError, PdkNotFound  # noqa: E402

#: The AC bench is the issue #55 grid: the issue #49 measurement, whose
#: single-point bench was removed in issue #79, at every PVT point.
EXPERIMENT = SIM_DIR / "rx-fe-ac-grid"
NETLIST = DESIGN / "netlist" / "eth_rx_fe.spice"
#: The top sheet has no symbol of its own; the two cells do.
SHEETS = {"eth_rx_fe": (".sch",), "rx_slicer": (".sch", ".sym"), "rx_inv": (".sch", ".sym")}
#: Instance pin order of the netlist, by symbol kind.
ORDER = {"pfet": ("S", "G", "D", "B"), "nfet": ("D", "G", "S", "B")}
simulator = pytest.mark.simulator


def load_generator():
    spec = importlib.util.spec_from_file_location("gen_rx", DESIGN / "gen_rx_front_end.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_sheets_are_what_the_generator_writes(tmp_path):
    module = load_generator()
    module.HERE = tmp_path
    module.main()
    for cell, kinds in SHEETS.items():
        for kind in kinds:
            name = cell + kind
            assert (tmp_path / name).read_text() == (DESIGN / name).read_text(), (
                f"{name} was edited by hand; re-run design/gen_rx_front_end.py")


def intent(monkeypatch, sheet: str) -> dict[str, list[str]]:
    """``{instance: nets}`` of one generated sheet, in netlist pin order."""
    want: dict[str, list[str]] = {}
    monkeypatch.setattr(gen.tx, "mos", lambda sym, name, x, y, nets, **a: want.update(
        {f"X{name}": [nets[p] for p in ORDER["pfet" if "pfet" in sym else "nfet"]]}) or [])
    monkeypatch.setattr(gen, "res", lambda name, x, y, nets, **a: want.update(
        {f"X{name}": [nets["M"], nets["P"], nets["B"]]}) or [])
    monkeypatch.setattr(gen, "cap", lambda name, x, y, top, bottom, **a: want.update(
        {f"X{name}": [top, bottom]}) or [])
    monkeypatch.setattr(gen.tx, "block", lambda sym, name, x, y, nets, pins, **a: want.update(
        {name: [nets[p] for p in pins]}) or [])
    getattr(gen, sheet)()
    return want


def netlist_instances(subckt: str) -> dict[str, list[str]]:
    text = NETLIST.read_text().replace("\n+", " ")
    body = text.split(f".subckt {subckt} ", 1)[1].split(".ends", 1)[0]
    got = {}
    for line in body.splitlines():
        words = line.split()
        if words[0][0] in "XI":
            got[words[0]] = words[1:]
    return got


@pytest.mark.parametrize(("sheet", "subckt", "instances"), [
    ("top_sheet", "eth_rx_fe", 24), ("slicer_sheet", "rx_slicer", 9), ("inv_sheet", "rx_inv", 2)])
def test_netlist_connections_match_the_generator(monkeypatch, sheet, subckt, instances):
    want = intent(monkeypatch, sheet)
    got = netlist_instances(subckt)
    assert len(want) >= instances
    for name, nets in want.items():
        assert got[name][:len(nets)] == nets, name
    assert set(got) == set(want)


def test_only_the_pin_followers_touch_the_pins_and_the_dut_has_no_ideal_element():
    top = netlist_instances("eth_rx_fe")
    for pin, follower in (("rxp", "XMFP"), ("rxn", "XMFN")):
        touching = [name for name, words in top.items() if pin in words[:4]]
        assert touching == [follower], touching
        assert top[follower][4] == "nfet_06v0", "the pin-facing device is the 6 V follower (DR-0001 D9)"
    ideal = {name for name, words in top.items() if not name.startswith("X")}
    assert not ideal, sorted(ideal)
    caps = [words for words in top.values() if "cap_mim_2f0_m3m4_noshield" in words]
    assert len(caps) == 4 and all("c_width=45u" in w and "c_length=45u" in w for w in caps)
    resistors = [words for words in top.values() if "ppolyf_u " in " ".join(words) + " "]
    assert len(resistors) == 8
    # The output bleeds of issue #64: one ppolyf_u_3k resistor from each output to
    # vss, 250 squares of the 3 kohm sheet against the 36.6 um load's 13.6 kohm, so
    # the cut-off output rests below AVDD by more than the gate-drain feedthrough.
    bleeds = {name: words for name, words in top.items() if "ppolyf_u_3k" in words}
    assert set(bleeds) == {"XRBLP", "XRBLN"}
    assert bleeds["XRBLP"][:3] == ["vss", "eqp", "avdd"] and bleeds["XRBLN"][:3] == ["vss", "eqn", "avdd"]
    for words in bleeds.values():
        assert "r_width=0.8u" in words and "r_length=200u" in words and "m=1" in words
    assert all(name[0] == "X" for name in netlist_instances("rx_inv"))
    assert all(name[0] == "X" for name in netlist_instances("rx_slicer"))
    # every tail is a mirror of the one diode on ibias (issue #65)
    assert top["XMBN"][:3] == ["ibias", "ibias", "vss"]
    for name, (node, w) in {"XMTFP": ("fp", "40u"), "XMTFN": ("fn", "40u"), "XMTEQ": ("st", "41u"), "XMBN": ("ibias", "40u")}.items():
        assert top[name][:3] == [node, "ibias", "vss"], name
        assert f"W={w}" in top[name] and "L=1u" in top[name], name
    # the equalizer tail's unit is 41 um against the diode's 40 um: at its 0.29 V node
    # channel-length modulation takes 2.4 % of a 4:1 copy, and the 100 m eye follows that
    # current (issue #55); every mirror keeps L 1 um so its threshold matches the diode's
    assert "m=4" in top["XMTEQ"] and "m=2" in top["XMTFP"] and "m=1" in top["XMBN"]


def test_the_slicers_share_the_reference_and_swap_the_signal():
    top = netlist_instances("eth_rx_fe")
    p, n = top["XSLP"], top["XSLN"]
    assert p[7] == n[7] == "ibias" and p[8] == n[8] == "rx_slicer"
    assert p[4] == n[4] == "avdd" and p[6] == n[6] == "vss"
    assert p[2:4] == n[2:4] == ["vrefn", "vrefp"]
    assert p[:2] == ["eqp", "eqn"] and n[:2] == ["eqn", "eqp"]
    assert p[5] == "sp" and n[5] == "sn"


def test_the_bench_is_labelled_as_schematic_evidence_with_its_ideal_elements():
    tb = testbench.load(EXPERIMENT)
    assert tb.corners == ("mos",) and tb.temperatures_c == (-40.0, 27.0, 125.0) and tb.supply_tolerance == 0.1
    assert tb.nominal_supply_v == 3.3 and tb.netlist_provenance == "schematic"
    assert tb.subckts == (NETLIST,)
    assert "no spec row" in tb.claim and "not claimed" in tb.claim and "row 17" in tb.claim
    assert tb.evidence.record_kind == "characterization"
    assert "ideal" in tb.evidence.data_provenance
    assert "IDEAL" in tb.evidence.extra["ideal_bias"] and "vrefp" in tb.evidence.extra["ideal_reference"]
    assert not tb.checks
    frequencies = ("1mhz", "31m25mhz", "62m5mhz")
    for code in ("00", "01", "10", "11"):
        for f in frequencies:
            assert f"g{code}_{f}" in tb.measure and f"gain{code}_{f}_db" in tb.measure
    for code in ("01", "10", "11"):
        for f in frequencies[1:]:
            assert f"boost{code}_{f}_db" in tb.measure and f"shortfall{code}_{f}_db" in tb.measure
    assert "9.1 - " in tb.measure["shortfall10_31m25mhz_db"]
    assert "14.1 - " in tb.measure["shortfall11_62m5mhz_db"]
    for f in frequencies:
        assert f"chloss_{f}_db" in tb.measure
    assert "FIND deq WHEN v(sp00)=1.65 RISE=1" in " ".join(tb.analyses)
    # op, ac, dc, then op again, so the manifest's expressions see every plot.
    analyses = [a.split()[0] for a in tb.analyses]
    assert analyses[0] == "op" and analyses[-1] == "op" and "ac" in analyses and "dc" in analyses


def test_the_bench_states_its_ideal_elements_in_the_fragment():
    text = (EXPERIMENT / "testbench" / "rx_fe_dc_ac.spice").read_text()
    assert "IDEAL" in text and "bias generator" in text
    for code in ("00", "01", "10", "11"):
        # Each instance's ideal reference pair tracks its own output common mode and spans the grader's threshold.
        assert f"Brefp_{code} vrefp_{code} 0 V='0.5*(v(eqp{code})+v(eqn{code}))+0.225'" in text
        assert f"Brefn_{code} vrefn_{code} 0 V='0.5*(v(eqp{code})+v(eqn{code}))-0.225'" in text
    assert len(re.findall(r"^Xd(00|01|10|11) rxp rxn avdd vss vrefp_\1 vrefn_\1 b0_\1 b1_\1 eqp\1 eqn\1 sp\1 sn\1 ibias_\1 eth_rx_fe$",
                          text, re.M)) == 4


def require_tools():
    if shutil.which(runner.NGSPICE) is None:
        pytest.skip(f"{runner.NGSPICE} is not on PATH")
    try:
        found = pdk.find_pdk()
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(f"the gf180mcuD PDK is not installed: {exc}")
    drifts = toolchain.check(found.version, runner.ngspice_version(), sys.version.split()[0])
    if drifts:
        pytest.skip("the pinned toolchain (sim/toolchain.json) is not satisfied: "
                    + "; ".join(str(d) for d in drifts))
    return found


def one_point(tmp_path: Path, dut: Path | None = None) -> dict[str, float]:
    """Measurements of the AC bench at tt / 27 C / 3.3 V, built from the
    generator, optionally against another copy of the DUT netlist."""
    found = require_tools()
    gen_benches.generate_all(tmp_path)
    directory = tmp_path / "rx-fe-ac-grid" / "testbench"
    doc = json.loads((directory / "tb.json").read_text())
    doc["subckts"] = [str(dut or NETLIST)]
    (directory / "tb.json").write_text(json.dumps(doc, indent=2) + "\n")
    tb = testbench.load(directory)
    testbench.freeze(tb, tmp_path / "frozen")
    point = PvtPoint(resolve_corners(["tt"])[0], 27.0, 3.3)
    result = runner.run_point(tb, found, point, tmp_path / "run", num_threads=1)
    assert result.status == "ok", result.message
    return result.measurements


@simulator
def test_the_nominal_point_shows_the_boost_and_both_thresholds(tmp_path):
    m = one_point(tmp_path)
    assert len(m) == len(testbench.load(EXPERIMENT).measure)
    gains = {code: [m[f"g{code}_{f}"] for f in ("1mhz", "31m25mhz", "62m5mhz")] for code in ("00", "01", "10", "11")}
    # Every code is flat at 1 MHz and shelves up; the codes order themselves.
    assert all(abs(g[0] - gains["00"][0]) < 0.1 for g in gains.values())
    boost = [m[f"boost{code}_31m25mhz_db"] for code in ("01", "10", "11")]
    assert boost == sorted(boost) and boost[-1] > 0, boost
    # Code 10 covers the channel's 9.1 dB loss difference within half a decibel,
    # and no single-pole shelf reaches the 14.1 dB the channel takes at 62.5 MHz.
    assert abs(m["shortfall10_31m25mhz_db"]) < 0.5, m["shortfall10_31m25mhz_db"]
    assert all(m[f"shortfall{code}_62m5mhz_db"] > 0 for code in ("01", "10", "11"))
    assert 0.42 < abs(m["eq_at_th_sp_v"]) < 0.49 and 0.42 < abs(m["eq_at_th_sn_v"]) < 0.49
    assert m["th_sp_in_v"] > 0 > m["th_sn_in_v"]
    assert m["eq_gain_dc"] < 0, "the equalizer inverts, so the positive threshold is a negative input"
    for out in ("sp", "sn"):
        assert m[f"{out}_high_v"] > 0.9 * 3.3 and m[f"{out}_low_v"] < 0.1, out
    # The followers take the rail common mode into the thin-oxide envelope.
    assert 1.0 < m["v_fp"] < 3.3 and m["v_st"] > 0.2


@simulator
def test_the_first_cut_capacitors_leave_no_boost_at_31_mhz(tmp_path):
    """A 153 fF branch capacitor (the first cut's 8.55 um square) puts the
    equalizer's corner near 100 MHz: nothing to see in the 100BASE-TX band."""
    shrunk = tmp_path / "eth_rx_fe_153fF.spice"
    shrunk.write_text(NETLIST.read_text().replace("c_width=45u c_length=45u", "c_width=8.55u c_length=8.55u"))
    assert shrunk.read_text() != NETLIST.read_text()
    m = one_point(tmp_path, dut=shrunk)
    assert all(m[f"boost{code}_31m25mhz_db"] < 1.0 for code in ("01", "10", "11"))
