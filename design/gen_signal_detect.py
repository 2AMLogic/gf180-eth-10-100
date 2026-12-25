#!/usr/bin/env python3
"""Generate the xschem sheet of the 100BASE-TX signal detector
(design/eth_sig_det.sch, sd_slicer.sch and its symbol; spec row 18, issue #67).

The sheets reuse the receive front end's inverter sheet (rx_inv, written by
gen_rx_front_end.py) and its placement helpers. The comparator, sd_slicer, is
the front end's two-pair slicer topology with ideal tail current sources and
its own pair sizes: rx_slicer itself now mirrors a bias current on an ``ibn``
port (issue #65), which this block does not take yet, and has rescaled pairs
(issue #55). Generated, never edited by hand. From design/:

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
(inside sd_slicer), and the threshold levels vron / vroff.
"""

from __future__ import annotations

from pathlib import Path

import gen_rx_front_end as rx
import gen_tx_line_driver as tx

HERE = Path(__file__).resolve().parent

#: Followers: the front end's pin followers, same size and current.
FOL_W, FOL_L, I_FOL = rx.FOL_W, rx.FOL_L, "100u"
#: Comparator: its own pair sizes, with an ideal current per tail. Not taken
#: from the front end, whose slicer pairs were rescaled for a 450 mV
#: threshold (issue #55): the detector was simulated with these.
SL_W, SL_L, I_SL = "20u", "0.5u", "100u"
SLICER_PINS = {n: xy for n, xy in rx.SLICER_PINS.items() if n != "ibn"}
#: Threshold-select pass devices.
SW_W, SW_L = "4u", "0.35u"
PORTS = ("rxp", "rxn", "avdd", "vss", "vron", "vroff", "sel", "dp", "dn")


def isrc(name: str, x: int, y: int, p: str, m: str, value: str) -> list[str]:
    """One ideal current source (devices/isource.sym): p at (x, y-30), m at (x, y+30).

    SPICE `I p m value` draws `value` from p into m, so p is the sink node.
    """
    out = [f"C {{devices/isource.sym}} {x} {y} 0 0 {{name={name}\nvalue={value}\n}}"]
    for px, py, lx, ly, net in ((x, y - 30, x, y - 60, p), (x, y + 30, x, y + 60, m)):
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={net}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p_{net} sig_type=std_logic lab={net}}}")
    return out


def slicer_sheet() -> str:
    """sd_slicer: signal pair and reference pair into a mirror load, then rx_inv.

    out goes high while v(inp) - v(inn) is below v(refp) - v(refn).
    """
    out = [tx.header().rstrip("\n"),
           tx.text("sd_slicer -- one signal-detect threshold: signal pair and reference pair share two drains", 0, -200),
           tx.text("MSP / MSN take the followed pins, MRP / MRN the followed reference levels; the pfet mirror copies", 0, -170),
           tx.text("the oa current into ob and rx_inv restores ob. Each pair has its own ideal tail (a bias-generator", 0, -145),
           tx.text("placeholder). out is high while v(inp) - v(inn) is below v(refp) - v(refn).", 0, -120)]
    for n, (dx, dy) in SLICER_PINS.items():
        out += tx.pin(n, dx, dy, "opin" if n == "out" else "iopin" if n in ("avdd", "vss") else "ipin")
    n3 = dict(L=SL_L, W=SL_W, nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += tx.mos(rx.NMOS3, "MSP", 240, 40, {"G": "inp", "D": "oa", "S": "ns", "B": "vss"}, **n3)
    out += tx.mos(rx.NMOS3, "MSN", 440, 40, {"G": "inn", "D": "ob", "S": "ns", "B": "vss"}, **n3)
    out += isrc("ISP", 340, 240, "ns", "vss", I_SL)
    out += tx.mos(rx.NMOS3, "MRP", 700, 40, {"G": "refp", "D": "ob", "S": "nr", "B": "vss"}, **n3)
    out += tx.mos(rx.NMOS3, "MRN", 900, 40, {"G": "refn", "D": "oa", "S": "nr", "B": "vss"}, **n3)
    out += isrc("IRP", 800, 240, "nr", "vss", I_SL)
    m3 = dict(L=rx.MR_L, W=rx.MR_W, nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += rx.pmos("MPM", 1160, 40, {"G": "oa", "D": "oa", "S": "avdd", "B": "avdd"}, **m3)
    out += rx.pmos("MPO", 1360, 40, {"G": "oa", "D": "ob", "S": "avdd", "B": "avdd"}, **m3)
    out += tx.block("rx_inv.sym", "XI", 1640, 40, {"out": "out", "in": "ob", "avdd": "avdd", "vss": "vss"}, rx.INV_PINS)
    return "\n".join(out) + "\n"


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
        out += isrc(isr, x + 100, 240, src, "vss", I_FOL)
    sw = dict(L=SW_L, W=SW_W, nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += rx.pmos("MSON", 1460, 40, {"G": "sel", "D": "vr", "S": "vron", "B": "avdd"}, **sw)
    out += rx.pmos("MSOF", 1660, 40, {"G": "selb", "D": "vr", "S": "vroff", "B": "avdd"}, **sw)
    out += tx.block("rx_inv.sym", "XSEL", 1900, 40, {"out": "selb", "in": "sel", "avdd": "avdd", "vss": "vss"}, rx.INV_PINS)
    common = {"refp": "frh", "refn": "frl", "avdd": "avdd", "vss": "vss"}
    out += tx.block("sd_slicer.sym", "XCP", 2300, 100, {"inp": "fp", "inn": "fn", "out": "dp", **common}, SLICER_PINS)
    out += tx.block("sd_slicer.sym", "XCN", 2700, 100, {"inp": "fn", "inn": "fp", "out": "dn", **common}, SLICER_PINS)
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "sd_slicer.sym").write_text(tx.symbol("sd_slicer", [("inp", "l", -120, -90, "in"), ("inn", "l", -120, -30, "in"),
                                                                 ("refp", "l", -120, 30, "in"), ("refn", "l", -120, 90, "in"),
                                                                 ("avdd", "t", 0, -150, "inout"), ("out", "r", 120, 0, "out"),
                                                                 ("vss", "b", 0, 150, "inout")], ""))
    (HERE / "sd_slicer.sch").write_text(slicer_sheet())
    (HERE / "eth_sig_det.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
