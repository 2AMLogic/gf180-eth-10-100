#!/usr/bin/env python3
"""Generate the xschem schematics of the TX line driver (design/*.sch, *.sym).

The driver is three sheets: ``tx_line_driver`` (top), ``txdrv_bit`` (one
trim-weighted current-sink bank with its gate selector) and ``txdrv_pre``
(the slew-limited switch pre-driver). Sheets are generated, never edited by
hand, because the top level instantiates the same two cells 26 times with
different sizes and a hand edit of one instance would be invisible in review.
Every symbol pin gets a wire stub and a label; nets join by label.

Sizing lives in the tables below (issue #48, DR-0001 D8/D10; issue #54):
  unit devices   nfet_06v0  W=50u  L=2u  (100BASE-TX)   W=62.5u L=2u m=2 (10BASE-TX)
  gate-drive    nfet_06v0 / pfet_06v0 switches, 3.3 V pull-up mirror
  bypass         cap_mim_2f0_m3m4_noshield, 25 pF on each reference node

The sinks' gates are switched, not their drains: each polarity's pre-driver
ramps its gate node vgp / vgn between 0 and the reference VGS with a current
starved inverter, and a diode clamp made of CLAMP_M reference units stops the
ramp exactly at the reference VGS (same current density as the diode, so the
same VGS).  The gate path behind the clamp charges exponentially (the clamp's
conductance and the pass gates' resistance against the sinks' gate charge)
while the sinks' current is square-law in that voltage, so the turn-on's
last 10 % waits for the last 3 % of gate voltage: the edge time is the
gate-drive path's RC, not the pull-up slew alone (issue #144).  The pass
gates are widened and a MIM on vgp / vgn sets the time scale.  The sinks' drains are the pins: they see the pin voltage, which
keeps them in saturation down to the 1.57 V pin of 10BASE-TX at 2.97 V.
Ports: txp txn avdd vss en mode10 pon non t100_0..5 t10_0..5 iref100 iref10.
Run from the repository root:  python3 design/gen_tx_line_driver.py

The sink current per unit is the pull-up current over CLAMP_M, a ratio of the
reference current only as exactly as the pre-driver's PMOS mirror copies the
NMOS mirror of the reference diode; that copy is the amplitude's weak point
across PVT (issue #132, sizing of PM_M and PU_M below).
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent

NMOS6 = "symbols/nfet_06v0.sym"
NMOS3 = "symbols/nfet_03v3.sym"
PMOS3 = "symbols/pfet_03v3.sym"
PMOS6 = "symbols/pfet_06v0.sym"

#: 100BASE-TX unit sink (one reference-diode device; banks are m=cnt of it).
W100, L100 = "50u", "2u"
#: 10BASE-TX unit sink: 2.5x the 100BASE-TX width at the same VGS, so 2.5x
#: the current. The model bin caps W at 100 um, so the unit is M10 devices.
W10, L10, M10 = "62.5u", "2u", 2
#: The ladder's always-on part: 36 units, so the nominal code 32 is 68 units,
#: code 0 sits at 0.53 of nominal and code 63 at 1.46.  Row 10 wants +/-40 %
#: of nominal measured on the sweep at every point; 47 units put the top of
#: the ladder at 1.39 x the code-32 amplitude, which lost the range wherever
#: the untrimmed amplitude sat below the window (issue #54).
OFFSET_UNITS = 36
#: Pre-driver currents. The 2100 um NMOS mirror supplies 42 reference
#: unit currents, and the NMOS pull-down discharges at 1/7.5 of that.
#: Both currents and the clamp/mirror widths were doubled to drive the
#: additional capacitance of the thick-oxide gate-drive path.
SR_W, SR_M, CS_W, CS_M, CS_L = "70u", 30, "70u", 4, "2u"
CLAMP_M = 42
#: Slew capacitance on each pre-driver output (2 fF/um2 MIM). The edge is
#: the gate path charging at the pull-up current, which mirrors the
#: reference, over this capacitance plus the sinks' gate charge: the
#: current and the MIM are both PVT-stable, so a MIM large against the
#: gate charge pins the edge time (issue #144).
SLEW_W = "90u"
#: The pre-driver's NAND, MP1/MP2 and MN1/MN2: its output delay is part
#: of every edge and spreads 2x over the grid, so it is widened to halve it.
NAND_M = 8
#: MPbn and MPcs retain the thin-oxide precision mirror and its current
#: density. The earlier 600 um version entered triode at ss / 125 C /
#: 2.97 V; the increased width restores its headroom (issue #132).
PM_W, PM_M, PM_L = "100u", 48, "1u"
#: MPu and MNd are thick oxide: n1 and the gate nodes can be driven
#: beyond the rail by capacitive feedthrough. Size the switches to
#: pass the mirror currents, with the clamp setting the final gate voltage.
PU_W, PU_M = "100u", 48
PULLDOWN_W = "10u"
#: Each reference diode is REF_M unit devices, so the bias generator supplies
#: REF_M unit currents per mode and the reference node's 1/gm is REF_M lower.
REF_M = 4
#: Bypass on each reference node (2 fF/um2 MIM): the sinks' drain-gate charge
#: division when their drain node swings would otherwise modulate the mirror.
BYP_W, BYP_L = "112u", "112u"


def res(name: str, x: int, y: int, nets: dict[str, str]) -> list[str]:
    """One ppolyf_u_1k_6p0 resistor: P at (x, y-30), M at (x, y+30), B at (x-20, y)."""
    out = [f"C {{symbols/ppolyf_u_1k_6p0.sym}} {x} {y} 0 0 {{name={name}\nmodel=ppolyf_u_1k_6p0\nspiceprefix=X\nW={RB_W}\nL={RB_L}\nm=1\n}}"]
    for pin, (px, py) in (("P", (x, y - 30)), ("M", (x, y + 30)), ("B", (x - 20, y))):
        dx, dy = {"P": (0, -30), "M": (0, 30), "B": (-30, 0)}[pin]
        lx, ly = px + dx, py + dy
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={nets[pin]}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p{pin} sig_type=std_logic lab={nets[pin]}}}")
    return out


def mos(symbol: str, name: str, x: int, y: int, nets: dict[str, str], **attrs) -> list[str]:
    """One MOS symbol with a labelled stub on each of its pins.

    nfet/pfet symbols of gf180mcuD: G at (x-20, y), D at (x+20, y-30),
    S at (x+20, y+30), B at (x+20, y) on the sheet.
    """
    pins = {"G": (x - 20, y), "D": (x + 20, y - 30), "S": (x + 20, y + 30), "B": (x + 20, y)}
    out = []
    body = "\n".join(f"{k}={v}" for k, v in attrs.items())
    out.append(f"C {{{symbol}}} {x} {y} 0 0 {{name={name}\n{body}\n}}")
    n = 0
    for pin, (px, py) in pins.items():
        dx, dy = {"G": (-30, 0), "D": (0, -30), "S": (0, 30), "B": (30, 0)}[pin]
        lx, ly = px + dx, py + dy
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={nets[pin]}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p{n} sig_type=std_logic lab={nets[pin]}}}")
        n += 1
    return out


def pmos(symbol: str, name: str, x: int, y: int, nets: dict[str, str], **attrs) -> list[str]:
    """:func:`mos` for a pfet, whose symbol carries S where the nfet has D: the
    exported D and S pins are then the nets named here (row 26 probes them)."""
    return mos(symbol, name, x, y, {**nets, "D": nets["S"], "S": nets["D"]}, **attrs)


def cap(name: str, x: int, y: int, top: str, bottom: str, w: str = BYP_W, l: str = BYP_L) -> list[str]:
    """One MIM capacitor (cap_mim_2f0fF.sym): G at (x, y-30), B at (x, y+30)."""
    out = [f"C {{symbols/cap_mim_2f0fF.sym}} {x} {y} 0 0 {{name={name}\nW={w}\nL={l}\nmodel=cap_mim_2f0_m3m4_noshield\nspiceprefix=X\nm=1\n}}"]
    for px, py, lx, ly, net in ((x, y - 30, x, y - 60, top), (x, y + 30, x, y + 60, bottom)):
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={net}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p net lab={net}}}")
    return out


def pin(name: str, x: int, y: int, kind: str = "ipin") -> list[str]:
    return [f"C {{devices/{kind}.sym}} {x} {y} 0 0 {{name=p_{name} lab={name}}}"]


def text(txt: str, x: int, y: int) -> str:
    return f"T {{{txt}}} {x} {y} 0 0 0.3 0.3 {{layer=15}}"


def block(sym: str, name: str, x: int, y: int, nets: dict[str, str], pins: dict[str, tuple[int, int]], **attrs) -> list[str]:
    """One subcircuit instance with labelled stubs; ``pins`` maps pin name to
    its offset from the instance origin on the sheet."""
    body = "\n".join(f"{k}={v}" for k, v in attrs.items())
    out = [f"C {{{sym}}} {x} {y} 0 0 {{name={name}\n{body}\n}}"]
    for i, (p, (dx, dy)) in enumerate(pins.items()):
        px, py = x + dx, y + dy
        lx, ly = px + (-30 if dx < 0 else 30 if dx > 0 else 0), py + (-30 if dy < 0 else 30 if dy > 0 else 0)
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={nets[p]}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p{i} sig_type=std_logic lab={nets[p]}}}")
    return out


def isrc(name: str, x: int, y: int, p: str, m: str, value: str) -> list[str]:
    """One ideal current source (devices/isource.sym): p at (x, y-30), m at (x, y+30).

    SPICE `I p m value` draws `value` from p into m, so p is the sink node.
    """
    out = [f"C {{devices/isource.sym}} {x} {y} 0 0 {{name={name}\nvalue={value}\n}}"]
    for px, py, lx, ly, net in ((x, y - 30, x, y - 60, p), (x, y + 30, x, y + 60, m)):
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={net}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p_{net} sig_type=std_logic lab={net}}}")
    return out


def header() -> str:
    return "v {xschem version=3.1.0 file_version=1.2}\n\n}\nG {}\nK {}\nV {}\nS {}\nE {}\n"


def symbol(name: str, pins: list[tuple[str, str, int, int, str]], params: str) -> str:
    """A rectangular block symbol. ``pins``: (name, side, x, y, dir)."""
    xs = [p[2] for p in pins]
    ys = [p[3] for p in pins]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    keys = [kv.split("=")[0] for kv in params.split()]
    fmt = "@name @pinlist @symname " + " ".join(f"{k}=@{k}" for k in keys)
    out = [header().rstrip("\n"), "K {type=subcircuit", f'format="{fmt}"',
           f'template="name=x1 {params}"', "}", f"T {{{name}}} {x0 + 10} {y0 - 20} 0 0 0.3 0.3 {{}}",
           f"T {{@name}} {x0 + 10} {y1 + 20} 0 0 0.2 0.2 {{}}",
           f"L 4 {x0} {y0} {x1} {y0} {{}}", f"L 4 {x1} {y0} {x1} {y1} {{}}",
           f"L 4 {x1} {y1} {x0} {y1} {{}}", f"L 4 {x0} {y1} {x0} {y0} {{}}"]
    for pname, side, px, py, direction in pins:
        out.append(f"B 5 {px - 2.5} {py - 2.5} {px + 2.5} {py + 2.5} {{name={pname} dir={direction}}}")
        tx, ty = (px + 15, py + 5) if side == "l" else (px - 40, py + 5) if side == "r" else (px - 15, py + 20)
        out.append(f"T {{{pname}}} {tx} {ty} 0 0 0.2 0.2 {{layer=10}}")
    return "\n".join(out) + "\n"


# pin offsets (dx, dy) on the sheet for each generated symbol
BIT_PINS = {"vb": (-100, 30), "b": (-100, 0), "d": (100, 0), "avdd": (0, -70), "vss": (0, 70)}
PRE_PINS = {"en": (-120, 60), "x": (-120, 0), "avdd": (0, -90), "vss": (0, 90), "vb100": (120, 60),
            "vb10": (120, 90), "pbn": (120, 0), "g": (-120, -60)}
#: The rail-driven selectors are complementary thick-oxide pass gates.
#: Their PMOS halves avoid the slow-corner NMOS body-effect resistance.
#: The 10BASE-T banks carry 2.5 times the sink gate charge, so the pass
#: devices have additional parallel fingers in that mode.
#: The selector width scales with its bank (bit 5: 100 um). A full-width
#: selector on a one-unit bank coupled its control edge onto the small bank
#: gate and took it 0.84 V below vss (issue #132).
PASS_W_BIT0 = 100 / 32
PASS_W = "100u"
#: Parallel fingers per selector width unit (4 in 100BASE-TX, 12 in
#: 10BASE-TX). At ss / 2.97 V the pass devices' overdrive collapses near
#: the reference VGS (NMOS: VDD minus VGS minus the body effect; PMOS: VSG
#: minus |VT|). From 1 to 8 ns on the pre-#144 driver at ss / 125 C /
#: 2.97 V, the mode gate rose from 58 to 290 ohm and the bit 3 selector
#: from 321 to 1744 ohm (baseline-path record 20261228-093945-e5fba17).
#: Extra fingers reduce this lag. Rb limits coupling from the trim edge.
PASS_M = 4
#: The mode gates drive every bank. Their mode control is static during traffic.
MODE_W = "100u"
MODE_W10 = "100u"
#: Mode-gate fingers: 2 (100BASE-TX) and 5 (10BASE-TX) per 100 um before
#: issue #144, both 8x wider now.
MODE_M100, MODE_M10 = 16, 40
#: A poly resistor in the selector's control path. The trim word is static,
#: so its edge may be slow; with 2 kohm against the pass gates' own gate
#: capacitance the instantaneous control edge of the trim sweep no longer
#: couples onto the small bank gate (the 4x selectors alone took it to
#: -0.31 V, past the -0.3 V junction screen; with Rb: -0.13 V).
#: It is the 6.0 V-area device: its terminals see the coupled edge above the
#: rail (4.5 V to its VSS substrate), outside the 3.3 V-area ppolyf_u_1k.
RB_W, RB_L = "2u", "4u"


def bit_sheet() -> str:
    """txdrv_bit: ``cnt`` unit sinks gated onto ``vb`` when ``b`` is high."""
    out = [header().rstrip("\n"), text("txdrv_bit -- one trim bit: cnt unit nfet_06v0 sinks (gates at vb) selected by b", 0, -140),
           text("b=1: Mpass/Mpassp connect vb to the bank gate.  b=0: Mpd pulls it to vss (the sinks carry no current).", 0, -110),
           text("Rb slows the static control edge so it does not couple onto the small bank gate (issue #144).", 0, -62),
           text("The bank current is cnt x the reference-diode current: a ratio, not an absolute value.", 0, -85)]
    for i, (n, dx, dy) in enumerate([("vb", -100, 30), ("b", -100, 0), ("avdd", 0, -70), ("d", 100, 0), ("vss", 0, 70)]):
        out += pin(n, dx, dy, "iopin" if n in ("vb", "d") else "ipin")
    out += mos(NMOS6, "Mbank", 240, 40, {"G": "g", "D": "d", "S": "vss", "B": "vss"},
               L="l", W="w", nf=1, m="cnt", model="nfet_06v0", spiceprefix="X")
    out += res("Rb", 240, 110, {"P": "b", "M": "bi", "B": "vss"})
    out += mos(NMOS6, "Mpass", 240, 220, {"G": "bi", "D": "g", "S": "vb", "B": "vss"}, L="0.7u", W="pw", nf=1, m="pm", model="nfet_06v0", spiceprefix="X")
    # Complementary thick-oxide pass devices avoid the high-VGS body-effect
    # resistance of an NMOS-only selector at the slow, low-supply corner.
    out += pmos(PMOS6, "Mpassp", 680, 220, {"G": "bn", "D": "g", "S": "vb", "B": "avdd"}, L="0.55u", W="pw", nf=1, m="pm", model="pfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Mpd", 240, 360, {"G": "bn", "D": "g", "S": "vss", "B": "vss"}, L="0.7u", W="10u", nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    out += pmos(PMOS6, "MPbn", 480, 220, {"G": "b", "D": "bn", "S": "avdd", "B": "avdd"}, L="0.55u", W="8u", nf=1, m=1, model="pfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNbn", 480, 360, {"G": "b", "D": "bn", "S": "vss", "B": "vss"}, L="0.7u", W="8u", nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    return "\n".join(out) + "\n"


def pre_sheet() -> str:
    """txdrv_pre: n1 = ~(en & x); a current-starved inverter slews the switch gate ``g``."""
    out = [header().rstrip("\n"), text("txdrv_pre -- sink-gate pre-driver with edge-rate control", 0, -200),
           text("MP1/MP2/MN1/MN2: n1 = ~(en & x).  MPu/MPcs and MNd/MNcs form a current-starved inverter:", 0, -170),
           text("g ramps at I_dyn / C_gate; the output current edge is set by that ramp, not by logic speed.", 0, -145),
           text("The pull-up current is a PMOS mirror of pbn; the pull-down is the NMOS mirror of the live", 0, -120),
           text("mode reference (vb100 or vb10), so the slew scales with the mode's reference current.", 0, -95),
           text("MPcs / MPbn are 4800 um and MPu 4800 um (issue #132): the sink current is I_dyn / CLAMP_M", 0, -70),
           text("per unit, so MPcs must stay in saturation at avdd - vgp to copy MNsr, the NMOS mirror of iref.", 0, -45),
           text("MNd (10 um) limits the turn-off's initial pull to the pull-down current, matching the edges.", 0, -25),
           text("Mclamp: CLAMP_M reference units, diode-connected: the ramp stops at the reference VGS.", 0, -5)]
    for n, (dx, dy) in PRE_PINS.items():
        out += pin(n, dx, dy, "ipin")
    out += pmos(PMOS6, "MP1", 240, 120, {"G": "en", "D": "n1", "S": "avdd", "B": "avdd"}, L="0.55u", W="60u", nf=1, m=NAND_M, model="pfet_06v0", spiceprefix="X")
    out += pmos(PMOS6, "MP2", 420, 120, {"G": "x", "D": "n1", "S": "avdd", "B": "avdd"}, L="0.55u", W="60u", nf=1, m=NAND_M, model="pfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MN1", 240, 300, {"G": "en", "D": "n1", "S": "na", "B": "vss"}, L="0.7u", W="96u", nf=1, m=NAND_M, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MN2", 420, 300, {"G": "x", "D": "na", "S": "vss", "B": "vss"}, L="0.7u", W="96u", nf=1, m=NAND_M, model="nfet_06v0", spiceprefix="X")
    out += pmos(PMOS3, "MPcs", 700, 120, {"G": "pbn", "D": "ps", "S": "avdd", "B": "avdd"}, L="pm_l", W="pm_w", nf=1, m="pm_m", model="pfet_03v3", spiceprefix="X")
    out += pmos(PMOS6, "MPu", 700, 300, {"G": "n1", "D": "g", "S": "ps", "B": "avdd"}, L="0.55u", W=PU_W, nf=1, m=PU_M, model="pfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNd", 900, 300, {"G": "n1", "D": "g", "S": "ns", "B": "vss"}, L="0.7u", W=PULLDOWN_W, nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNcs1", 900, 520, {"G": "vb100", "D": "ns", "S": "vss", "B": "vss"}, L="cs_l", W="cs_w", nf=1, m="cs_m", model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNcs2", 1100, 520, {"G": "vb10", "D": "ns", "S": "vss", "B": "vss"}, L="cs_l", W="cs_w", nf=1, m="cs_m", model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Mclamp", 1300, 300, {"G": "g", "D": "g", "S": "vss", "B": "vss"}, L="cl_l", W="cl_w", nf=1, m="clamp_m", model="nfet_06v0", spiceprefix="X")
    return "\n".join(out) + "\n"


def top_sheet() -> str:
    bits = [f"t100_{k}" for k in range(6)] + [f"t10_{k}" for k in range(6)]
    ports = ["txp", "txn", "avdd", "vss", "en", "mode10", "pon", "non", *bits, "iref100", "iref10"]
    out = [header().rstrip("\n"),
           text("tx_line_driver -- current-mode 10/100BASE-TX line driver (DR-0001 D8, D10; issue #48)", 0, -230),
           text("Current sinks at one primary pin at a time; the transformer center tap is at avdd off chip.", 0, -205),
           text("The sinks' drains are the pins (txp / txn); their gates are switched by the pre-drivers (vgp / vgn)", 0, -90),
           text("through the mode gates: vgp100 / vgn100 when mode10 is low, vgp10 / vgn10 when it is high.", 0, -65),
           text("iref100 / iref10 also carry the mode: the bias generator supplies only the live mode's current.", 0, -40),
           text("iref100 / iref10: one ideal reference current in, one per mode; exactly one is live (the bias", 0, -180),
           text("generator, out of scope, selects the mode).  Each diode-connected unit sets its mode's VGS; every", 0, -155),
           text("bank is a ratio of unit devices.  t100_* / t10_*: two independent 6-bit trim words.", 0, -130),
           text("en=0 turns both output switches off whatever pon / non / the trim words hold.", 0, -105)]
    for i, n in enumerate(ports):
        out += pin(n, 0, 40 * i, "iopin" if n in ("txp", "txn", "iref100", "iref10") else "ipin")
    # references and the PMOS slew-mirror reference
    x0 = 320
    out += mos(NMOS6, "Mref100", x0, 60, {"G": "iref100", "D": "iref100", "S": "vss", "B": "vss"}, L=L100, W=W100, nf=1, m=REF_M, model="nfet_06v0", spiceprefix="X")
    out += cap("Cbyp100", x0 + 100, 60, "iref100", "vss")
    out += mos(NMOS6, "Mref10", x0, 240, {"G": "iref10", "D": "iref10", "S": "vss", "B": "vss"}, L=L10, W=W10, nf=1, m=M10 * REF_M, model="nfet_06v0", spiceprefix="X")
    out += cap("Cbyp10", x0 + 100, 240, "iref10", "vss")
    out += mos(NMOS6, "MNsr100", 560, 60, {"G": "iref100", "D": "pbn", "S": "vss", "B": "vss"}, L=L100, W=SR_W, nf=1, m=SR_M, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNsr10", 560, 240, {"G": "iref10", "D": "pbn", "S": "vss", "B": "vss"}, L=L10, W=SR_W, nf=1, m=SR_M, model="nfet_06v0", spiceprefix="X")
    out += pmos(PMOS3, "MPbn", 760, 60, {"G": "pbn", "D": "pbn", "S": "avdd", "B": "avdd"}, L=PM_L, W=PM_W, nf=1, m=PM_M, model="pfet_03v3", spiceprefix="X")
    # offset banks (always on)
    out += mos(NMOS6, "Moff100p", 760, 240, {"G": "vgp100", "D": "txp", "S": "vss", "B": "vss"}, L=L100, W=W100, nf=1, m=OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff100n", 960, 240, {"G": "vgn100", "D": "txn", "S": "vss", "B": "vss"}, L=L100, W=W100, nf=1, m=OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff10p", 1160, 240, {"G": "vgp10", "D": "txp", "S": "vss", "B": "vss"}, L=L10, W=W10, nf=1, m=M10 * OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff10n", 1360, 240, {"G": "vgn10", "D": "txn", "S": "vss", "B": "vss"}, L=L10, W=W10, nf=1, m=M10 * OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    # mode gates: mode100 = ~mode10; each mode's gate node follows vgp / vgn through
    # a pass device while its mode is live and is pulled down otherwise.
    out += pmos(PMOS6, "MPmode", 1560, 60, {"G": "mode10", "D": "mode100", "S": "avdd", "B": "avdd"}, L="0.55u", W="60u", nf=1, m=1, model="pfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "MNmode", 1560, 240, {"G": "mode10", "D": "mode100", "S": "vss", "B": "vss"}, L="0.7u", W="20u", nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    for i, (name, g, d, ctrl, w, mu) in enumerate((("MPas100p", "mode100", "vgp100", "vgp", MODE_W, MODE_M100), ("MPas100n", "mode100", "vgn100", "vgn", MODE_W, MODE_M100),
                                                   ("MPas10p", "mode10", "vgp10", "vgp", MODE_W10, MODE_M10), ("MPas10n", "mode10", "vgn10", "vgn", MODE_W10, MODE_M10))):
        out += mos(NMOS6, name, 1560 + 200 * i, 420, {"G": g, "D": d, "S": ctrl, "B": "vss"}, L="0.7u", W=w, nf=1, m=mu, model="nfet_06v0", spiceprefix="X")
    for i, (name, g, d) in enumerate((("MPd100p", "mode10", "vgp100"), ("MPd100n", "mode10", "vgn100"), ("MPd10p", "mode100", "vgp10"), ("MPd10n", "mode100", "vgn10"))):
        out += mos(NMOS6, name, 1560 + 200 * i, 600, {"G": g, "D": d, "S": "vss", "B": "vss"}, L="0.7u", W="20u", nf=1, m=1, model="nfet_06v0", spiceprefix="X")
    # PMOS complements of the mode pass devices: the low supply must still
    # pass the full reference VGS, despite the thick-oxide NMOS body effect.
    for i, (name, g, d, ctrl, mu) in enumerate((
        ("MPasp100p", "mode10", "vgp100", "vgp", MODE_M100),
        ("MPasp100n", "mode10", "vgn100", "vgn", MODE_M100),
        ("MPasp10p", "mode100", "vgp10", "vgp", MODE_M10),
        ("MPasp10n", "mode100", "vgn10", "vgn", MODE_M10),
    )):
        out += pmos(PMOS6, name, 1560 + 200 * i, 800, {"G": g, "D": d, "S": ctrl, "B": "avdd"}, L="0.55u", W="100u", nf=1, m=mu, model="pfet_06v0", spiceprefix="X")
    # trim banks
    for mode, w, l, mu in (("100", W100, L100, 1), ("10", W10, L10, M10)):
        for pol, d in (("p", "txp"), ("n", "txn")):
            g = f"vg{'p' if pol == 'p' else 'n'}{mode}"
            row = 2 * (0 if mode == "100" else 1) + (0 if pol == "p" else 1)
            for k in range(6):
                nets = {"vb": g, "b": f"t{mode}_{k}", "d": d, "avdd": "avdd", "vss": "vss"}
                out += block("txdrv_bit.sym", f"XB{mode}{pol}{k}", 2600 + 280 * k, 60 + 280 * row, nets, BIT_PINS, w=w, l=l, pw=f"{PASS_W_BIT0 * 2 ** k:g}u", pm=PASS_M if mode == "100" else 3 * PASS_M, cnt=mu * 2 ** k)
    # pre-drivers
    out += block("txdrv_pre.sym", "XPDp", 1720, 1300, {"en": "en", "x": "pon", "avdd": "avdd", "vss": "vss", "vb100": "iref100", "vb10": "iref10", "pbn": "pbn", "g": "vgp"}, PRE_PINS)
    out += block("txdrv_pre.sym", "XPDn", 2200, 1300, {"en": "en", "x": "non", "avdd": "avdd", "vss": "vss", "vb100": "iref100", "vb10": "iref10", "pbn": "pbn", "g": "vgn"}, PRE_PINS)
    # slew capacitance on each pre-driver output: the edge-time reference
    out += cap("Cslewp", 1720, 1500, "vgp", "vss", w=SLEW_W, l=SLEW_W)
    out += cap("Cslewn", 2200, 1500, "vgn", "vss", w=SLEW_W, l=SLEW_W)
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "txdrv_bit.sym").write_text(symbol("txdrv_bit", [("vb", "l", -100, 30, "in"), ("b", "l", -100, 0, "in"), ("avdd", "t", 0, -70, "inout"),
                                                            ("d", "r", 100, 0, "inout"), ("vss", "b", 0, 70, "inout")], f"w={W100} l={L100} pw={PASS_W} pm={PASS_M} cnt=1"))
    (HERE / "txdrv_pre.sym").write_text(symbol("txdrv_pre", [("g", "l", -120, -60, "out"), ("x", "l", -120, 0, "in"), ("en", "l", -120, 60, "in"),
                                                            ("avdd", "t", 0, -90, "inout"), ("vss", "b", 0, 90, "inout"), ("pbn", "r", 120, 0, "in"),
                                                            ("vb100", "r", 120, 60, "in"), ("vb10", "r", 120, 90, "in")], f"cs_w={CS_W} cs_m={CS_M} cs_l={CS_L} clamp_m={CLAMP_M} cl_w={W100} cl_l={L100} pm_w={PM_W} pm_m={PM_M} pm_l={PM_L}"))
    (HERE / "txdrv_bit.sch").write_text(bit_sheet())
    (HERE / "txdrv_pre.sch").write_text(pre_sheet())
    (HERE / "tx_line_driver.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
