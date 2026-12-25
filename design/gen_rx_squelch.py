#!/usr/bin/env python3
"""Generate the xschem sheets of the 10BASE-T receive comparator with squelch
(design/eth_rx_squelch.sch, sq_cmp.sch and sq_cmp.sym; issue #66).

Spec row 19 and DR-0001 D9. Three identical continuous-time comparators whose
input pairs are ``nfet_06v0`` (thick oxide) with the RXP / RXN pins on their
gates: the positive squelch, the negative squelch and the data polarity. Their
drains load into resistors from AVDD ahead of a 3.3 V second stage, so no
thin-oxide gate sees a voltage above AVDD. Each comparator has a second, matched 6 V pair on two
taps of one resistor string from AVDD; the output changes where the two pairs'
current differences are equal, so the threshold is the tap voltage, a
resistor ratio of AVDD. The pulse-width and alternation qualification is
digital (rtl/eth_10baset_squelch.v).

Run from ``design/``, then netlist with ``klt netlist`` (see README.md):

    python3 gen_rx_squelch.py
"""

from __future__ import annotations

from pathlib import Path

import gen_rx_front_end as fe
import gen_tx_line_driver as tx

HERE = Path(__file__).resolve().parent
NMOS3 = tx.NMOS3

#: Signal and reference pairs (6 V). The overdrive has to exceed the threshold
#: over sqrt(2) for the pair to stay linear up to the switching point.
PAIR_W, PAIR_L, I_TAIL = "8u", "1u", "100u"
#: Resistive load of the shared drains: about 6.7 kohm, a 0.67 V common-mode
#: drop, so the pairs keep their headroom with the gates at the pins' rail
#: common mode. A diode-connected pfet load left them in triode.
RD_W, RD_L = "1u", "18u"
#: Second stage (3.3 V): NMOS pair on the two drain nodes into pfet mirrors, both
#: sides mirrored to one rail-to-rail node (the pair's input common mode sits near
#: avdd, so its own drains cannot swing to the inverter threshold).
S2_W, S2_L, I_S2 = "20u", "0.5u", "100u"
MR_W, MR_L = "20u", "0.5u"
MN_W, MN_L = "8u", "0.5u"
#: The threshold string: unit length 2 um of 1 um ppolyf_u. AVDD - vz is 1
#: unit, AVDD - vth is 8 units, the whole string 64: at 3.30 V, 52 mV and
#: 413 mV.
UNIT_L_UM = 2.0
UNITS_Z, UNITS_TH, UNITS_ALL = 1, 8, 64


#: sq_cmp.sym's pins and their offsets, in the netlist's @pinlist order.
CMP_PINS = {"inp": (-120, -90), "inn": (-120, -30), "refp": (-120, 30), "refn": (-120, 90),
            "avdd": (0, -150), "out": (120, 0), "vss": (0, 150)}


def isrc(name: str, x: int, y: int, p: str, m: str, value: str) -> list[str]:
    """One ideal current source (devices/isource.sym) drawing ``value`` from p into m."""
    out = [f"C {{devices/isource.sym}} {x} {y} 0 0 {{name={name}\nvalue={value}\n}}"]
    for px, py, lx, ly, net in ((x, y - 30, x, y - 60, p), (x, y + 30, x, y + 60, m)):
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={net}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p_{net} sig_type=std_logic lab={net}}}")
    return out


def cmp_sheet() -> str:
    """sq_cmp: out is high while v(inp) - v(inn) is below v(refp) - v(refn)."""
    out = [tx.header().rstrip("\n"),
           tx.text("sq_cmp -- one pin comparator: 6 V signal pair (MSP/MSN) against a matched 6 V reference pair (MRP/MRN)", 0, -200),
           tx.text("Shared drains oa / ob on resistors to avdd, then a 3.3 V differential stage (MA/MB) and rx_inv.", 0, -170),
           tx.text("Ideal tail current sources (bias-generator placeholder). out is high while v(inp)-v(inn) < v(refp)-v(refn).", 0, -140)]
    for n, (dx, dy) in CMP_PINS.items():
        out += tx.pin(n, dx, dy, "opin" if n == "out" else "iopin" if n in ("avdd", "vss") else "ipin")
    n6 = dict(L=PAIR_L, W=PAIR_W, nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    out += tx.mos(tx.NMOS6, "MSP", 240, 40, {"G": "inp", "D": "oa", "S": "ns", "B": "vss"}, **n6)
    out += tx.mos(tx.NMOS6, "MSN", 440, 40, {"G": "inn", "D": "ob", "S": "ns", "B": "vss"}, **n6)
    out += isrc("ISP", 340, 240, "ns", "vss", I_TAIL)
    out += tx.mos(tx.NMOS6, "MRP", 700, 40, {"G": "refp", "D": "ob", "S": "nr", "B": "vss"}, **n6)
    out += tx.mos(tx.NMOS6, "MRN", 900, 40, {"G": "refn", "D": "oa", "S": "nr", "B": "vss"}, **n6)
    out += isrc("IRP", 800, 240, "nr", "vss", I_TAIL)
    out += fe.res("RDA", 1100, 40, {"P": "avdd", "M": "oa", "B": "avdd"}, W=RD_W, L=RD_L, m=1)
    out += fe.res("RDB", 1260, 40, {"P": "avdd", "M": "ob", "B": "avdd"}, W=RD_W, L=RD_L, m=1)
    s2 = dict(L=S2_L, W=S2_W, nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += tx.mos(NMOS3, "MA", 1460, 40, {"G": "ob", "D": "x", "S": "nt", "B": "vss"}, **s2)
    out += tx.mos(NMOS3, "MB", 1660, 40, {"G": "oa", "D": "w", "S": "nt", "B": "vss"}, **s2)
    out += isrc("IS2", 1560, 240, "nt", "vss", I_S2)
    m3 = dict(L=MR_L, W=MR_W, nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += fe.pmos("MPA", 1860, 40, {"G": "x", "D": "x", "S": "avdd", "B": "avdd"}, **m3)
    out += fe.pmos("MPB", 2060, 40, {"G": "w", "D": "w", "S": "avdd", "B": "avdd"}, **m3)
    out += fe.pmos("MPAO", 2260, 40, {"G": "x", "D": "y", "S": "avdd", "B": "avdd"}, **m3)
    out += fe.pmos("MPBO", 2460, 40, {"G": "w", "D": "v", "S": "avdd", "B": "avdd"}, **m3)
    mn = dict(L=MN_L, W=MN_W, nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += tx.mos(NMOS3, "MND", 2460, 240, {"G": "v", "D": "v", "S": "vss", "B": "vss"}, **mn)
    out += tx.mos(NMOS3, "MNO", 2260, 240, {"G": "v", "D": "y", "S": "vss", "B": "vss"}, **mn)
    out += tx.block("rx_inv.sym", "XI", 2740, 40, {"out": "out", "in": "y", "avdd": "avdd", "vss": "vss"}, fe.INV_PINS)
    return "\n".join(out) + "\n"


def top_sheet() -> str:
    """eth_rx_squelch: the string and the three comparators."""
    ports = ["rxp", "rxn", "avdd", "vss", "vth", "vz", "pos", "neg", "dat"]
    out = [tx.header().rstrip("\n"),
           tx.text("eth_rx_squelch -- 10BASE-T receive comparator with squelch (spec row 19, DR-0001 D9; issue #66)", 0, -260),
           tx.text("pos: v(rxp)-v(rxn) > +Vth.  neg: v(rxp)-v(rxn) < -Vth.  dat: v(rxp)-v(rxn) > +Vz (idle reads low).", 0, -230),
           tx.text("Vth = AVDD - v(vth) and Vz = AVDD - v(vz), taps of one resistor string (8 and 1 of 64 units).", 0, -200),
           tx.text("vth / vz are ports so a bench can probe them, and short the squelch (vth to vz) as a negative control.", 0, -170),
           tx.text("Qualification is digital: rtl/eth_10baset_squelch.v.", 0, -140)]
    for i, n in enumerate(ports):
        out += tx.pin(n, 0, 40 * i, "opin" if n in ("pos", "neg", "dat") else "iopin")
    for name, x, p, m, units in (("RZ", 400, "avdd", "vz", UNITS_Z), ("RTH", 600, "vz", "vth", UNITS_TH - UNITS_Z),
                                 ("RB", 800, "vth", "vss", UNITS_ALL - UNITS_TH)):
        out += fe.res(name, x, 100, {"P": p, "M": m, "B": "avdd"}, W="1u", L=f"{units * UNIT_L_UM:g}u", m=1)
    common = {"avdd": "avdd", "vss": "vss", "refn": "avdd"}
    for name, x, nets in (("XPOS", 1200, {"inp": "rxn", "inn": "rxp", "refp": "vth", "out": "pos"}),
                          ("XNEG", 1600, {"inp": "rxp", "inn": "rxn", "refp": "vth", "out": "neg"}),
                          ("XDAT", 2000, {"inp": "rxn", "inn": "rxp", "refp": "vz", "out": "dat"})):
        out += tx.block("sq_cmp.sym", name, x, 100, {**common, **nets}, CMP_PINS)
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "sq_cmp.sym").write_text(tx.symbol("sq_cmp", [("inp", "l", -120, -90, "in"), ("inn", "l", -120, -30, "in"),
                                                          ("refp", "l", -120, 30, "in"), ("refn", "l", -120, 90, "in"),
                                                          ("avdd", "t", 0, -150, "inout"), ("out", "r", 120, 0, "out"),
                                                          ("vss", "b", 0, 150, "inout")], ""))
    (HERE / "sq_cmp.sch").write_text(cmp_sheet())
    (HERE / "eth_rx_squelch.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
