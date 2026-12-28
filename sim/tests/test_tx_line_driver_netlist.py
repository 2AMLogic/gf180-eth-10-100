"""Hermetic connectivity check of the committed TX line driver netlist against
its generator: no PDK, no xschem.

The generator wires by labelled stubs on a sheet, so two instances placed over
each other silently short their nets in the exported netlist. Every instance's
connections must be the ones the generator asked for.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

DESIGN = Path(__file__).resolve().parents[2] / "design"


def _intent(monkeypatch, sheet: str) -> dict[str, list[str]]:
    """``{instance: nets}`` of one generated sheet, in netlist pin order."""
    spec = importlib.util.spec_from_file_location("gen_tx", DESIGN / "gen_tx_line_driver.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    want: dict[str, list[str]] = {}
    order = {"txdrv_bit.sym": ("vb", "b", "avdd", "d", "vss"),
             "txdrv_pre.sym": ("g", "x", "en", "avdd", "vss", "pbn", "vb100", "vb10")}
    # The PDK's pfet symbols mirror D and S against nfet; the device is symmetric.
    monkeypatch.setattr(gen, "mos", lambda sym, name, x, y, nets, **a: want.update(
        {f"X{name}": [nets[p] for p in ("SGDB" if "pfet" in sym else "DGSB")]}) or [])
    monkeypatch.setattr(gen, "cap", lambda name, x, y, top, bottom, **a: want.update({f"X{name}": [top, bottom]}) or [])
    monkeypatch.setattr(gen, "res", lambda name, x, y, nets, **a: want.update({f"X{name}": [nets["M"], nets["P"], nets["B"]]}) or [])
    monkeypatch.setattr(gen, "block", lambda sym, name, x, y, nets, pins, **a: want.update(
        {name: [nets[p] for p in order[sym]]}) or [])
    getattr(gen, sheet)()
    return want


@pytest.mark.parametrize(("sheet", "subckt", "instances"), [
    ("top_sheet", "tx_line_driver", 49), ("bit_sheet", "txdrv_bit", 6), ("pre_sheet", "txdrv_pre", 10)])
def test_netlist_connections_match_the_generator(monkeypatch, sheet, subckt, instances):
    want = _intent(monkeypatch, sheet)
    text = (DESIGN / "netlist" / "tx_line_driver.spice").read_text().replace("\n+", " ")
    body = text.split(f".subckt {subckt} ", 1)[1].split(".ends", 1)[0]
    got = {}
    for line in body.splitlines():
        if line.startswith("X"):
            words = line.split()
            got[words[0]] = words[1:1 + len(want.get(words[0], []))]
    assert len(want) >= instances
    assert got == want


def test_row_26_probes_name_the_exported_pins():
    """Each probed device's g, d, s, b are its pins in the netlist (PDK order
    D G S B), so VDS has its sign and each junction its label (issue #132)."""
    spec = importlib.util.spec_from_file_location("gen_tx_benches", DESIGN.parent / "sim/tx-line-driver/gen_benches.py")
    benches = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benches)
    text = (DESIGN / "netlist" / "tx_line_driver.spice").read_text().replace("\n+", " ")
    cells = {}
    for block in text.split(".subckt ")[1:]:
        words = block.split(".ends", 1)[0].splitlines()
        cells[words[0].split()[0]] = (words[0].split()[1:], {w[0].lower(): w for w in (x.split() for x in words[1:]) if w and w[0][0] == "X"})
    top = cells["tx_line_driver"][1]
    for tag, inst, g, d, s, b, _, _ in benches.driver_devices():
        _, *path = inst.split(".")
        ports, rename, prefix = None, {}, "xdut."
        devices = top
        if len(path) == 2:
            call = top[path[0]]
            kind = next(c for c in cells if c in call and c != "tx_line_driver")
            ports, devices = cells[kind]
            rename = dict(zip(ports, call[1:call.index(kind)]))
            prefix = f"xdut.{path[0]}."
        words = devices[path[-1]]

        def node(net):
            if net in rename:
                net, scope = rename[net], "xdut."
            else:
                scope = prefix
            if net in ("avdd", "vss"):
                return net
            if net in ("en", "mode10", "pon", "non", "iref100", "iref10") or net.startswith("t1"):
                return net
            return scope + net

        assert [node(n) for n in words[1:5]] == [d, g, s, b], tag
