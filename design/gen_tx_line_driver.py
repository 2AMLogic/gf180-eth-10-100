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
  logic          nfet_03v3 / pfet_03v3 at L=0.3u
  bypass         cap_mim_2f0_m3m4_noshield, 25 pF on each reference node

The sinks' gates are switched, not their drains: each polarity's pre-driver
ramps its gate node vgp / vgn between 0 and the reference VGS with a current
starved inverter, and a diode clamp made of CLAMP_M reference units stops the
ramp exactly at the reference VGS (same current density as the diode, so the
same VGS).  The sinks' drains are the pins: they see the pin voltage, which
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
#: Pre-driver current sources: the gate slew per mode.  The pull-up mirror
#: (MNsr*, 1050 um of the mode's unit) charges the gate node at I_dyn; the
#: pull-down (MNcs*, 140 um) discharges it at I_dyn / 7.5.  I_dyn is 21 unit
#: currents in 100BASE-TX and the 10BASE-TX density of the same 1050 um at vb10.
SR_W, SR_M, CS_W, CS_M, CS_L = "70u", 15, "70u", 2, "2u"
#: The pre-driver's diode clamp: CLAMP_M 100BASE-TX units, carrying I_dyn at
#: the reference current density (21 x 0.6 mA in 100BASE-TX), so the ramp
#: stops exactly at the reference VGS in either mode.
CLAMP_M = 21
#: PMOS mirror of the pull-up current (diode MPbn and the two MPcs copies):
#: 2400 um each.  The sink current is I_dyn / CLAMP_M per unit, so the mirror
#: must copy MNsr exactly: MPcs is in saturation only while avdd - vgp covers
#: its vdsat plus the pull-up switch's drop.  At 600 um that failed at the
#: slow corner (issue #132): vdsat 1.14 V and a 1.0 V drop left MPcs in triode
#: with 0.51 V, it delivered 7.9 of 12.0 mA, the clamp stopped at 1.46 V
#: against a 1.69 V reference and the sinks carried 0.38 instead of 0.6 mA per
#: unit.  At 2400 um vdsat is 0.57 V there and the switch drops 0.30 V; the
#: mirror copies within 1.2 % and the clamp lands within 10 mV of the
#: reference at tt, ss / 125 C / 2.97 V and ff / -40 C / 3.63 V.
PM_W, PM_M, PM_L = "100u", 24, "1u"
#: The pre-driver's pull-up switch (MPu).  It sits between MPcs and the gate
#: node with its gate at 0 V when on, so it is in triode and its drop is
#: I_dyn times its on-resistance, spent from MPcs's saturation margin (see
#: PM_M).  720 um drops 0.30 V at 12.4 mA at ss / 125 C / 2.97 V where 120 um
#: dropped 1.0 V; its gate and drain charge on the gate node is 0.2 pF.
PU_W, PU_M = "60u", 12
#: Gate width of the pre-driver's pull-down switch.  The turn-off used to
#: start with a hard pull (a 40 um switch into an uncharged current source)
#: that the turn-on, slowed by the clamp's knee, could not match: rise/fall
#: mismatch 1.48 ns against the 0.5 ns of row 12.  A 2 um switch passes the
#: pull-down current and no more, so both ramps are set by the current
#: sources (0.29 ns at tt, issue #54).
PULLDOWN_W = "2u"
#: Each reference diode is REF_M unit devices, so the bias generator supplies
#: REF_M unit currents per mode and the reference node's 1/gm is REF_M lower.
REF_M = 4
#: Bypass on each reference node (2 fF/um2 MIM): the sinks' drain-gate charge
#: division when their drain node swings would otherwise modulate the mirror.
BYP_W, BYP_L = "112u", "112u"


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


def cap(name: str, x: int, y: int, top: str, bottom: str) -> list[str]:
    """One MIM capacitor (cap_mim_2f0fF.sym): G at (x, y-30), B at (x, y+30)."""
    out = [f"C {{symbols/cap_mim_2f0fF.sym}} {x} {y} 0 0 {{name={name}\nW={BYP_W}\nL={BYP_L}\nmodel=cap_mim_2f0_m3m4_noshield\nspiceprefix=X\nm=1\n}}"]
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
#: Gate width of the bit cell's pass device (nfet_03v3) in 100BASE-TX, and of
#: the four mode-gate pass devices that route vgp / vgn to the live mode's
#: banks.  The pass devices are in triode with no DC current, so they set no
#: voltage; their on-resistance times the gate capacitance behind them is the
#: tail of the sink-gate ramp after the clamp's knee (issue #132).
PASS_W = "40u"
MODE_W = "80u"
#: The same in 10BASE-TX, 2.5x wider: the 10BASE-TX banks carry 2.5x the gate
#: charge of the 100BASE-TX ones at the same pull-up current, so at the 100BASE-TX
#: widths the 10BASE-TX sink gates lagged the clamp by about 12 ns at ss / 125 C /
#: 2.97 V (the pass devices' RC), the top codes of the trim sweep read 2 %
#: low at the bench's 50 ns sample, and the 25 ns 10BASE-TX sample read 2.5 %
#: low.  At 2.5x the width the 10BASE-TX tail is the 100BASE-TX one.
PASS_W10 = "100u"
MODE_W10, MODE_M10 = "100u", 2


def bit_sheet() -> str:
    """txdrv_bit: ``cnt`` unit sinks gated onto ``vb`` when ``b`` is high."""
    out = [header().rstrip("\n"), text("txdrv_bit -- one trim bit: cnt unit nfet_06v0 sinks (gates at vb) selected by b", 0, -140),
           text("b=1: Mpass passes vb to the bank gate.  b=0: Mpd pulls it to vss (the sinks carry no current).", 0, -110),
           text("The bank current is cnt x the reference-diode current: a ratio, not an absolute value.", 0, -85)]
    for i, (n, dx, dy) in enumerate([("vb", -100, 30), ("b", -100, 0), ("avdd", 0, -70), ("d", 100, 0), ("vss", 0, 70)]):
        out += pin(n, dx, dy, "iopin" if n in ("vb", "d") else "ipin")
    out += mos(NMOS6, "Mbank", 240, 40, {"G": "g", "D": "d", "S": "vss", "B": "vss"},
               L="l", W="w", nf=1, m="cnt", model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS3, "Mpass", 240, 220, {"G": "b", "D": "g", "S": "vb", "B": "vss"}, L="0.3u", W="pw", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "Mpd", 240, 360, {"G": "bn", "D": "g", "S": "vss", "B": "vss"}, L="0.3u", W="10u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += mos(PMOS3, "MPbn", 480, 220, {"G": "b", "D": "bn", "S": "avdd", "B": "avdd"}, L="0.3u", W="2u", nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "MNbn", 480, 360, {"G": "b", "D": "bn", "S": "vss", "B": "vss"}, L="0.3u", W="2u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    return "\n".join(out) + "\n"


def pre_sheet() -> str:
    """txdrv_pre: n1 = ~(en & x); a current-starved inverter slews the switch gate ``g``."""
    out = [header().rstrip("\n"), text("txdrv_pre -- sink-gate pre-driver with edge-rate control", 0, -200),
           text("MP1/MP2/MN1/MN2: n1 = ~(en & x).  MPu/MPcs and MNd/MNcs form a current-starved inverter:", 0, -170),
           text("g ramps at I_dyn / C_gate; the output current edge is set by that ramp, not by logic speed.", 0, -145),
           text("The pull-up current is a PMOS mirror of pbn; the pull-down is the NMOS mirror of the live", 0, -120),
           text("mode reference (vb100 or vb10), so the slew scales with the mode's reference current.", 0, -95),
           text("MPcs / MPbn are 2400 um and MPu 720 um (issue #132): the sink current is I_dyn / CLAMP_M", 0, -70),
           text("per unit, so MPcs must stay in saturation at avdd - vgp to copy MNsr, the NMOS mirror of iref.", 0, -45),
           text("MNd (2 um) limits the turn-off's initial pull to the pull-down current, matching the edges.", 0, -25),
           text("Mclamp: CLAMP_M reference units, diode-connected: the ramp stops at the reference VGS.", 0, -5)]
    for n, (dx, dy) in PRE_PINS.items():
        out += pin(n, dx, dy, "ipin")
    nand = {"n1": "n1", "na": "na"}
    out += mos(PMOS3, "MP1", 240, 120, {"G": "en", "D": "n1", "S": "avdd", "B": "avdd"}, L="0.3u", W="4u", nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += mos(PMOS3, "MP2", 420, 120, {"G": "x", "D": "n1", "S": "avdd", "B": "avdd"}, L="0.3u", W="4u", nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "MN1", 240, 300, {"G": "en", "D": "n1", "S": "na", "B": "vss"}, L="0.3u", W="8u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "MN2", 420, 300, {"G": "x", "D": "na", "S": "vss", "B": "vss"}, L="0.3u", W="8u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    out += mos(PMOS3, "MPcs", 700, 120, {"G": "pbn", "D": "ps", "S": "avdd", "B": "avdd"}, L="pm_l", W="pm_w", nf=1, m="pm_m", model="pfet_03v3", spiceprefix="X")
    out += mos(PMOS3, "MPu", 700, 300, {"G": "n1", "D": "g", "S": "ps", "B": "avdd"}, L="0.3u", W=PU_W, nf=1, m=PU_M, model="pfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "MNd", 900, 300, {"G": "n1", "D": "g", "S": "ns", "B": "vss"}, L="0.3u", W=PULLDOWN_W, nf=1, m=1, model="nfet_03v3", spiceprefix="X")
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
    out += mos(PMOS3, "MPbn", 760, 60, {"G": "pbn", "D": "pbn", "S": "avdd", "B": "avdd"}, L=PM_L, W=PM_W, nf=1, m=PM_M, model="pfet_03v3", spiceprefix="X")
    # offset banks (always on)
    out += mos(NMOS6, "Moff100p", 760, 240, {"G": "vgp100", "D": "txp", "S": "vss", "B": "vss"}, L=L100, W=W100, nf=1, m=OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff100n", 960, 240, {"G": "vgn100", "D": "txn", "S": "vss", "B": "vss"}, L=L100, W=W100, nf=1, m=OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff10p", 1160, 240, {"G": "vgp10", "D": "txp", "S": "vss", "B": "vss"}, L=L10, W=W10, nf=1, m=M10 * OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    out += mos(NMOS6, "Moff10n", 1360, 240, {"G": "vgn10", "D": "txn", "S": "vss", "B": "vss"}, L=L10, W=W10, nf=1, m=M10 * OFFSET_UNITS, model="nfet_06v0", spiceprefix="X")
    # mode gates: mode100 = ~mode10; each mode's gate node follows vgp / vgn through
    # a pass device while its mode is live and is pulled down otherwise.
    out += mos(PMOS3, "MPmode", 1560, 60, {"G": "mode10", "D": "mode100", "S": "avdd", "B": "avdd"}, L="0.3u", W="4u", nf=1, m=1, model="pfet_03v3", spiceprefix="X")
    out += mos(NMOS3, "MNmode", 1560, 240, {"G": "mode10", "D": "mode100", "S": "vss", "B": "vss"}, L="0.3u", W="4u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    for i, (name, g, d, ctrl, w, mu) in enumerate((("MPas100p", "mode100", "vgp100", "vgp", MODE_W, 1), ("MPas100n", "mode100", "vgn100", "vgn", MODE_W, 1),
                                                   ("MPas10p", "mode10", "vgp10", "vgp", MODE_W10, MODE_M10), ("MPas10n", "mode10", "vgn10", "vgn", MODE_W10, MODE_M10))):
        out += mos(NMOS3, name, 1560 + 200 * i, 420, {"G": g, "D": d, "S": ctrl, "B": "vss"}, L="0.3u", W=w, nf=1, m=mu, model="nfet_03v3", spiceprefix="X")
    for i, (name, g, d) in enumerate((("MPd100p", "mode10", "vgp100"), ("MPd100n", "mode10", "vgn100"), ("MPd10p", "mode100", "vgp10"), ("MPd10n", "mode100", "vgn10"))):
        out += mos(NMOS3, name, 1560 + 200 * i, 600, {"G": g, "D": d, "S": "vss", "B": "vss"}, L="0.3u", W="10u", nf=1, m=1, model="nfet_03v3", spiceprefix="X")
    # trim banks
    for mode, w, l, mu, pw in (("100", W100, L100, 1, PASS_W), ("10", W10, L10, M10, PASS_W10)):
        for pol, d in (("p", "txp"), ("n", "txn")):
            g = f"vg{'p' if pol == 'p' else 'n'}{mode}"
            row = 2 * (0 if mode == "100" else 1) + (0 if pol == "p" else 1)
            for k in range(6):
                nets = {"vb": g, "b": f"t{mode}_{k}", "d": d, "avdd": "avdd", "vss": "vss"}
                out += block("txdrv_bit.sym", f"XB{mode}{pol}{k}", 2600 + 280 * k, 60 + 280 * row, nets, BIT_PINS, w=w, l=l, pw=pw, cnt=mu * 2 ** k)
    # pre-drivers
    out += block("txdrv_pre.sym", "XPDp", 1720, 1300, {"en": "en", "x": "pon", "avdd": "avdd", "vss": "vss", "vb100": "iref100", "vb10": "iref10", "pbn": "pbn", "g": "vgp"}, PRE_PINS)
    out += block("txdrv_pre.sym", "XPDn", 2200, 1300, {"en": "en", "x": "non", "avdd": "avdd", "vss": "vss", "vb100": "iref100", "vb10": "iref10", "pbn": "pbn", "g": "vgn"}, PRE_PINS)
    return "\n".join(out) + "\n"


def main() -> None:
    (HERE / "txdrv_bit.sym").write_text(symbol("txdrv_bit", [("vb", "l", -100, 30, "in"), ("b", "l", -100, 0, "in"), ("avdd", "t", 0, -70, "inout"),
                                                            ("d", "r", 100, 0, "inout"), ("vss", "b", 0, 70, "inout")], f"w={W100} l={L100} pw={PASS_W} cnt=1"))
    (HERE / "txdrv_pre.sym").write_text(symbol("txdrv_pre", [("g", "l", -120, -60, "out"), ("x", "l", -120, 0, "in"), ("en", "l", -120, 60, "in"),
                                                            ("avdd", "t", 0, -90, "inout"), ("vss", "b", 0, 90, "inout"), ("pbn", "r", 120, 0, "in"),
                                                            ("vb100", "r", 120, 60, "in"), ("vb10", "r", 120, 90, "in")], f"cs_w={CS_W} cs_m={CS_M} cs_l={CS_L} clamp_m={CLAMP_M} cl_w={W100} cl_l={L100} pm_w={PM_W} pm_m={PM_M} pm_l={PM_L}"))
    (HERE / "txdrv_bit.sch").write_text(bit_sheet())
    (HERE / "txdrv_pre.sch").write_text(pre_sheet())
    (HERE / "tx_line_driver.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
