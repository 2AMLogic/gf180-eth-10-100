#!/usr/bin/env python3
"""Generate the xschem sheet of the 100BASE-TX signal detector
(design/eth_sig_det.sch; spec row 18, issue #67).

The sheet reuses the receive front end's comparator and inverter sheets
(rx_slicer, rx_inv, written by gen_rx_front_end.py) and its placement
helpers. Generated, never edited by hand. From design/:

    python3 gen_signal_detect.py
    klt netlist eth_sig_det.sch -o netlist/eth_sig_det.spice --block \\
        --rcfile xschemrc --pdk gf180mcuD --pdk-root <pinned open_pdks root> \\
        --relative-paths [--check]

Circuit. A window comparator on the RX pins. ``MFP`` / ``MFN``
(``nfet_06v0``, DR-0001 D9) follow the pins; ``MRH`` / ``MRL`` are identical
followers of the reference levels AVDD and AVDD - Vth, so the followers' gain
and level shift act alike on signal and threshold and cancel. ``XCP`` pulls
``dp`` low while v(rxp) - v(rxn) > +Vth and ``XCN`` pulls ``dn`` low while it
is below -Vth: together the two are the rectifier. Amplitude hysteresis:
``MSON`` passes ``vron`` (AVDD - Vth_on) to the reference follower while
``sel`` is low and ``MSOF`` passes ``vroff`` (AVDD - Vth_off) while it is
high; ``sel`` is the digital filter's detect output. The hit pulses are
filtered in time by rtl/eth_signal_detect.v.

Ideal placeholders for the bias generator (issue #65), stated in every
record: the follower currents IFP IFN IRH IRL and the comparator tails
(inside rx_slicer), and the threshold levels vron / vroff.
"""

from __future__ import annotations

from pathlib import Path

import gen_rx_front_end as rx
import gen_tx_line_driver as tx

HERE = Path(__file__).resolve().parent

#: Followers: the front end's pin followers, same size and current.
FOL_W, FOL_L, I_FOL = rx.FOL_W, rx.FOL_L, rx.I_FOL
#: Threshold-select pass devices.
SW_W, SW_L = "4u", "0.35u"
PORTS = ("rxp", "rxn", "avdd", "vss", "vron", "vroff", "sel", "dp", "dn")


def top_sheet() -> str:
    out = [tx.header().rstrip("\n"),
           tx.text("eth_sig_det -- 100BASE-TX signal detect: window comparator on the RX pins (spec row 18; issue #67)", 0, -260),
           tx.text("MFP / MFN follow the pins (nfet_06v0, DR-0001 D9); MRH / MRL are identical followers of AVDD and AVDD - Vth.", 0, -230),
           tx.text("XCP: dp low while v(rxp) - v(rxn) > +Vth. XCN: dn low while v(rxp) - v(rxn) < -Vth.", 0, -205),
           tx.text("sel low selects vron (assert threshold), sel high vroff (release threshold): amplitude hysteresis.", 0, -180),
           tx.text("Time filtering is digital (rtl/eth_signal_detect.v). Ideal placeholders: the current sources, vron, vroff.", 0, -155)]
    for i, n in enumerate(PORTS):
        out += tx.pin(n, 0, 40 * i, "iopin" if n in ("rxp", "rxn", "avdd", "vss") else "opin" if n in ("dp", "dn") else "ipin")
    fol = dict(L=FOL_L, W=FOL_W, nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    for i, (name, gate, src, isr) in enumerate((("MFP", "rxp", "fp", "IFP"), ("MFN", "rxn", "fn", "IFN"),
                                                ("MRH", "avdd", "frh", "IRH"), ("MRL", "vr", "frl", "IRL"))):
        x = 400 + 240 * i
        out += tx.mos(rx.NMOS6, name, x, 40, {"G": gate, "D": "avdd", "S": src, "B": "vss"}, **fol)
        out += rx.isrc(isr, x + 100, 240, src, "vss", I_FOL)
    sw = dict(L=SW_L, W=SW_W, nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += rx.pmos("MSON", 1460, 40, {"G": "sel", "D": "vr", "S": "vron", "B": "avdd"}, **sw)
    out += rx.pmos("MSOF", 1660, 40, {"G": "selb", "D": "vr", "S": "vroff", "B": "avdd"}, **sw)
    out += tx.block("rx_inv.sym", "XSEL", 1900, 40, {"out": "selb", "in": "sel", "avdd": "avdd", "vss": "vss"}, rx.INV_PINS)
    common = {"refp": "frh", "refn": "frl", "avdd": "avdd", "vss": "vss"}
    out += tx.block("rx_slicer.sym", "XCP", 2300, 100, {"inp": "fp", "inn": "fn", "out": "dp", **common}, rx.SLICER_PINS)
    out += tx.block("rx_slicer.sym", "XCN", 2700, 100, {"inp": "fn", "inn": "fp", "out": "dn", **common}, rx.SLICER_PINS)
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "eth_sig_det.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
