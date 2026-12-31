#!/usr/bin/env python3
"""Generate the xschem sheet of the bias generator (design/bias_gen.sch, .sym).

DR-0001 D12 adopts the sibling bandgap as the voltage reference and leaves the
buffer and the current generators to this block (issue #65). One loop does
both: an OTA drives a PMOS source until the voltage across an on-chip poly
resistor equals ``vref``, so the bandgap sees one MOS gate and the current is
``vref / R``. The outputs are copies of that unit PMOS in the ratios 48:120:1
(iref100 : iref10 : irx).

The current inherits the absolute spread of R (issue #132): the library's
resistor sections set ``rsh_ppolyf_u`` to 280 / 350 / 420 ohm/sq at ``res_ff``
/ typical / ``res_ss``, so the unit current spans 1.53x over the corners while
the MOS families alone move it about 1 % (sim/bias-gen/records). Row 10's
64-code ladder admits about 1.15x of unit-current spread, so R is trimmed
(issue #155): RREF is an 18.4 kohm base in series with five binary-weighted
ppolyf_u segments (437.5 ohm x 1 / 2 / 4 / 8 / 16: 7 kohm the largest,
13.5625 kohm in total) and a 6 V NMOS shunt across each. The thick oxide
allows for undershoot at the segment terminals during speed and code changes
with a shunt gate at the high rail. A high ``rtrim<k>`` shorts segment k, so
the current rises with the code. Ideal-switch sizing puts code 0 at 0.75x
and code 31 at 1.31x of nominal at typical sheet. One code per unit is chosen
at 27 C / 3.30 V and held over temperature and supply.

    python3 design/gen_bias_gen.py
    cd design && klt netlist bias_gen.sch -o netlist/bias_gen.spice --block \\
        --rcfile xschemrc --pdk gf180mcuD --pdk-root <pinned open_pdks root> \\
        --relative-paths [--check]

Ports: avdd vss vref mode10 iref100 iref10 irx rtrim0..rtrim4.
  vref     the bandgap output (gate load only)
  mode10   low: iref100 sources 48 units (2.4 mA); high: iref10 sources 120
           units (6.0 mA). The other output's cascode gate sits at avdd.
  irx      one unit (50 uA) into the receive front end's ``ibias`` port
  rtrim    the reference trim code (issue #155), avdd-level bits written by
           the host beside the two amplitude codes (spec section 6.3); 0 until
           then, the lowest current
Nets worth probing: ``vfb`` (the buffered reference, across R), ``vsns`` (the
OTA feedback gate, joined to vfb through the 0 V source VPRB so a bench can
inject a loop-gain stimulus), ``pbias`` (mirror gate), ``vcas`` (cascode gate).

The OTA tail comes from its own resistor off avdd, not from the loop, so the
loop has no self-biased zero-current state.
"""

from __future__ import annotations

from pathlib import Path

import gen_tx_line_driver as tx
from gen_rx_front_end import pmos, res

HERE = Path(__file__).resolve().parent

#: The mirror unit (pfet_03v3): one unit carries vref / R = 50 uA.
MW, ML = "32u", "1u"
#: The cascode unit.
CW, CL = "32u", "0.5u"
#: Output ratios in units: 100BASE-TX 2.4 mA, 10BASE-TX 6.0 mA, receive 50 uA.
M100, M10, MRX = 48, 120, 1
#: The reference resistor (ppolyf_u: under 1.5 % over -40 to 125 C), trimmed
#: (issue #155): a base in series with RT_BITS binary-weighted segments, each
#: shorted by an NMOS on its rtrim bit. Nominal ohm at the typical sheet; the
#: 64-code TX ladder admits 1.15x of unit-current spread and the sheet alone
#: spans 1.5x. The five segments total 13.5625 kohm (the largest is 7 kohm); with
#: ideal switches that is 0.75x to 1.31x of nominal at code 0 and 31.
R_W, R_BASE = "2u", 18.4e3
RT_BITS, RT_LSB = 5, 437.5
#: The segment shunts take avdd-level bits. Speed changes couple into the
#: string through the bias loop and can pull a terminal below vss while the
#: gate is high, so use 6 V oxide on all five bits. W keeps Ron small relative
#: to the 437 ohm LSB at the low rail.
RT_SW_W, RT_SW_L = "96u", "0.7u"
#: A series resistor (ppolyf_u_1k_6p0, about 20 kohm) between each rtrim port and
#: its shunt gate. A standard cell switches a port in about 1 ns, and that edge
#: couples through the shunt's overlap capacitance into the segment node and
#: forward-biases the junction. The resistor and the gate set the edge at the
#: gate inside the block, whatever drives the port. It carries no DC current.
#: Both terminals reach the port's high level (3.63 V) and overshoot it on the
#: coupled edge (3.75 V against the grounded substrate, PR #173 review), so it
#: is the 6 V-area device, as the TX driver's RB is: layout draws it under
#: Dualgate, and tb.json's +/-6 V screen on rg<k> covers it.
RG_MODEL = "ppolyf_u_1k_6p0"
RG_W, RG_L = "1u", "20u"
#: The ppolyf_u model (sm141064.ngspice): rsh_ppolyf_u over (r_length - 2 r_dl)
#: / (r_width - 2 r_dw) plus a 60 ohm/sq end at each terminal (l = 1u).
PPOLY_RSH, PPOLY_END_RSH, PPOLY_DW, PPOLY_DL = 350.0, 60.0, 2 * 25.5e-9, 2 * 20e-15
#: OTA: input pair, mirror load, tail mirror and the tail's own resistor.
PAIR_W, PAIR_L = "80u", "1u"
LOAD_W, LOAD_L = "10u", "2u"
TAIL_W, TAIL_L = "10u", "2u"
RT_W, RT_L = "1u", "230u"
#: The cascode gate's diode: a quarter-width device, so it sits one threshold
#: plus two overdrives below avdd.
VC_W, VC_L = "6u", "1u"
#: Compensation on pbias (MIM to avdd), side of the square plate.
CC = "60u"

PORTS = ["avdd", "vss", "vref", "mode10", "iref100", "iref10", "irx", *[f"rtrim{k}" for k in range(RT_BITS)]]


def vprobe(name: str, x: int, y: int, p: str, m: str) -> list[str]:
    """A 0 V source (devices/vsource.sym): p at (x, y-30), m at (x, y+30)."""
    out = [f"C {{devices/vsource.sym}} {x} {y} 0 0 {{name={name}\nvalue=0\n}}"]
    for px, py, lx, ly, net in ((x, y - 30, x, y - 60, p), (x, y + 30, x, y + 60, m)):
        out.append(f"N {px} {py} {lx} {ly} {{\nlab={net}}}")
        out.append(f"C {{devices/lab_pin.sym}} {lx} {ly} 0 0 {{name=p_{net} sig_type=std_logic lab={net}}}")
    return out


def mim(name: str, x: int, y: int, top: str, bottom: str) -> list[str]:
    from gen_rx_front_end import cap
    return cap(name, x, y, top, bottom, W=CC, L=CC)


def poly_length(r_ohm: float) -> str:
    """The ppolyf_u r_length of R_W width that reads ``r_ohm`` at the typical sheet."""
    w_eff = 2.0 - PPOLY_DW * 1e6
    end = 2 * PPOLY_END_RSH * 1.0 / w_eff
    return f"{PPOLY_DL * 1e6 + (r_ohm - end) * w_eff / PPOLY_RSH:.3g}u"


def rtrim_string(x: int, y: int) -> list[str]:
    """RREF from vfb (y) to vss: the base, then RT_BITS segments, MSB at the top.

    Each segment RRT<k> runs between node rt<k> (below) and the segment above;
    MNrt<k> shunts it when rtrim<k> (through RG<k>) is high, so a code's resistance is the
    base plus the segments whose bits are low.
    """
    out = res("RREF", x, y, {"P": "vfb", "M": "rt4", "B": "vss"}, W=R_W, L=poly_length(R_BASE), m=1)
    y += 200
    for k in range(RT_BITS - 1, -1, -1):
        lo = f"rt{k - 1}" if k else "vss"
        hi = f"rt{k}" if k < RT_BITS - 1 else f"rt{RT_BITS - 1}"
        out += res(f"RRT{k}", x, y, {"P": hi, "M": lo, "B": "vss"}, W=R_W, L=poly_length(RT_LSB * 2 ** k), m=1)
        out += _res_1k(f"RG{k}", x + 400, y, f"rtrim{k}", f"rg{k}", W=RG_W, L=RG_L, model=RG_MODEL)
        out += tx.mos(tx.NMOS6, f"MNrt{k}", x + 200, y, {"G": f"rg{k}", "D": hi, "S": lo, "B": "vss"},
                      L=RT_SW_L, W=RT_SW_W, nf=1, m=1, model="nfet_06v0", spiceprefix="X")
        y += 200
    return out


def top_sheet() -> str:
    out = [tx.header().rstrip("\n"),
           tx.text("bias_gen -- reference buffer and current generators (DR-0001 D12; issues #65, #155)", 0, -330),
           tx.text("The OTA (MNa / MNb, PMOS mirror load) drives pbias until vfb, across R, equals vref: I = vref / R.", 0, -300),
           tx.text("vref sees only the gate of MNb. MPm / MPc is the cascoded master; every output is a ratio of its units.", 0, -275),
           tx.text("mode10 switches the unused output's cascode gate to avdd and the live one's to vcas.", 0, -250),
           tx.text("MNt's current comes from RT off avdd, not from the loop: there is no self-biased zero-current state.", 0, -225),
           tx.text("RREF is trimmed (issue #155): a base in series with five segments; an rtrim<k> high turns on the thick-oxide shunt across segment k.", 0, -200)]
    for i, n in enumerate(PORTS):
        out += tx.pin(n, 0, 40 * i, "iopin" if n in ("avdd", "vss", "iref100", "iref10", "irx") else "ipin")
    n3 = dict(nf=1, model="nfet_03v3", spiceprefix="X")
    p3 = dict(nf=1, model="pfet_03v3", spiceprefix="X")
    mirror = lambda name, x, y, d, m: pmos(name, x, y, {"G": "pbias", "D": d, "S": "avdd", "B": "avdd"}, L=ML, W=MW, m=m, **p3)  # noqa: E731
    casc = lambda name, x, y, g, d, s, m: pmos(name, x, y, {"G": g, "D": d, "S": s, "B": "avdd"}, L=CL, W=CW, m=m, **p3)  # noqa: E731
    # OTA
    out += tx.mos(tx.NMOS3, "MNa", 400, 300, {"G": "vsns", "D": "na", "S": "tail", "B": "vss"}, L=PAIR_L, W=PAIR_W, m=1, **n3)
    out += tx.mos(tx.NMOS3, "MNb", 600, 300, {"G": "vref", "D": "pbias", "S": "tail", "B": "vss"}, L=PAIR_L, W=PAIR_W, m=1, **n3)
    out += pmos("MPla", 400, 100, {"G": "na", "D": "na", "S": "avdd", "B": "avdd"}, L=LOAD_L, W=LOAD_W, m=1, **p3)
    out += pmos("MPlb", 600, 100, {"G": "na", "D": "pbias", "S": "avdd", "B": "avdd"}, L=LOAD_L, W=LOAD_W, m=1, **p3)
    out += tx.mos(tx.NMOS3, "MNt", 500, 500, {"G": "nt", "D": "tail", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += tx.mos(tx.NMOS3, "MNtd", 300, 500, {"G": "nt", "D": "nt", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += [*_res_1k("RT", 300, 300, "avdd", "nt")]
    # master, trimmed resistor string, probe, compensation
    out += mirror("MPm", 900, 100, "nm", 1)
    out += casc("MPc", 900, 300, "vcas", "vfb", "nm", 1)
    out += rtrim_string(900, 500)
    out += vprobe("VPRB", 1300, 500, "vfb", "vsns")
    out += mim("CCOMP", 1300, 100, "avdd", "pbias")
    # cascode gate: an uncascoded copy drives nbias, which sinks the vcas diode
    out += mirror("MPn", 1500, 100, "nbias", 1)
    out += tx.mos(tx.NMOS3, "MNn", 1500, 500, {"G": "nbias", "D": "nbias", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += tx.mos(tx.NMOS3, "MNv", 1700, 500, {"G": "nbias", "D": "vcas", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += pmos("MPvc", 1700, 100, {"G": "vcas", "D": "vcas", "S": "avdd", "B": "avdd"}, L=VC_L, W=VC_W, m=1, **p3)
    # outputs
    for name, x, gate, port, m in (("100", 2000, "cg100", "iref100", M100), ("10", 2300, "cg10", "iref10", M10), ("rx", 2600, "vcas", "irx", MRX)):
        out += mirror(f"MPm{name}", x, 100, f"n{name}", m)
        out += casc(f"MPc{name}", x, 300, gate, port, f"n{name}", m)
    # mode switch: cg<live> = vcas through a transmission gate, cg<off> = avdd
    out += tx.mos(tx.NMOS3, "MNinv", 2900, 500, {"G": "mode10", "D": "mode100", "S": "vss", "B": "vss"}, L="0.3u", W="4u", m=1, **n3)
    out += pmos("MPinv", 2900, 100, {"G": "mode10", "D": "mode100", "S": "avdd", "B": "avdd"}, L="0.3u", W="8u", m=1, **p3)
    for k, (suffix, gate, on, onb) in enumerate((("100", "cg100", "mode100", "mode10"), ("10", "cg10", "mode10", "mode100"))):
        x = 3100 + 300 * k
        out += tx.mos(tx.NMOS3, f"MNsw{suffix}", x, 500, {"G": on, "D": gate, "S": "vcas", "B": "vss"}, L="0.3u", W="10u", m=1, **n3)
        out += pmos(f"MPsw{suffix}", x, 300, {"G": onb, "D": gate, "S": "vcas", "B": "avdd"}, L="0.3u", W="20u", m=1, **p3)
        out += pmos(f"MPoff{suffix}", x, 100, {"G": on, "D": gate, "S": "avdd", "B": "avdd"}, L="0.3u", W="10u", m=1, **p3)
    return "\n".join(out) + "\n"


def _res_1k(name: str, x: int, y: int, p: str, m: str, W: str = RT_W, L: str = RT_L,
            model: str = "ppolyf_u_1k") -> list[str]:
    """A 1 kohm / square poly resistor, bulk at vss; the OTA tail's by default."""
    body = res(name, x, y, {"P": p, "M": m, "B": "vss"}, W=W, L=L, m=1)
    body[0] = body[0].replace("symbols/ppolyf_u.sym", f"symbols/{model}.sym").replace("model=ppolyf_u\n", f"model={model}\n")
    return body


def main() -> None:
    (HERE / "bias_gen.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
