#!/usr/bin/env python3
"""Generate the xschem sheet of the bias generator (design/bias_gen.sch, .sym).

DR-0001 D12 adopts the sibling bandgap as the voltage reference and leaves the
buffer and the current generators to this block (issue #65). One loop does
both: an OTA drives a PMOS source until the voltage across an on-chip poly
resistor equals ``vref``, so the bandgap sees one MOS gate and the current is
``vref / R``. Every output is a unit-ratio copy of that PMOS.

The current therefore inherits the absolute spread of R (issue #132): the
library's resistor sections set ``rsh_ppolyf_u`` to 280 / 350 / 420 ohm/sq at
``res_ff`` / typical / ``res_ss``, and the global ``ff`` / ``ss`` corners carry
those sections, so the unit current spans 1.5x over the corners while the MOS
families alone move it about 1 % (sim/bias-gen/records). DR-0001 D8 lets a
resistor set an absolute value only behind the TX trim; row 10's 64-code ladder
admits about 1.15x of unit-current spread, so the TX line driver's row 10 at its
ff and ss points with this generator is a decision on the reference, not a
sizing of this loop (vfb sits within 0.3 mV of vref at all 81 points).

    python3 design/gen_bias_gen.py
    cd design && klt netlist bias_gen.sch -o netlist/bias_gen.spice --block \\
        --rcfile xschemrc --pdk gf180mcuD --pdk-root <pinned open_pdks root> \\
        --relative-paths [--check]

Ports: avdd vss vref mode10 iref100 iref10 irx.
  vref     the bandgap output (gate load only)
  mode10   low: iref100 sources 48 units (2.4 mA); high: iref10 sources 120
           units (6.0 mA). The other output's cascode gate sits at avdd.
  irx      one unit (50 uA) into the receive front end's ``ibias`` port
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
#: vref / R resistor (ppolyf_u: under 1.5 % over -40 to 125 C).
R_W, R_L = "2u", "133.5u"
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

PORTS = ["avdd", "vss", "vref", "mode10", "iref100", "iref10", "irx"]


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


def top_sheet() -> str:
    out = [tx.header().rstrip("\n"),
           tx.text("bias_gen -- reference buffer and current generators (DR-0001 D12; issue #65)", 0, -330),
           tx.text("The OTA (MNa / MNb, PMOS mirror load) drives pbias until vfb, across R, equals vref: I = vref / R.", 0, -300),
           tx.text("vref sees only the gate of MNb. MPm / MPc is the cascoded master; every output is a ratio of its units.", 0, -275),
           tx.text("mode10 switches the unused output's cascode gate to avdd and the live one's to vcas.", 0, -250),
           tx.text("MNt's current comes from RT off avdd, not from the loop: there is no self-biased zero-current state.", 0, -225)]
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
    # master, resistor, probe, compensation
    out += mirror("MPm", 900, 100, "nm", 1)
    out += casc("MPc", 900, 300, "vcas", "vfb", "nm", 1)
    out += res("RREF", 900, 500, {"P": "vfb", "M": "vss", "B": "vss"}, W=R_W, L=R_L, m=1)
    out += vprobe("VPRB", 1100, 500, "vfb", "vsns")
    out += mim("CCOMP", 1100, 100, "avdd", "pbias")
    # cascode gate: an uncascoded copy drives nbias, which sinks the vcas diode
    out += mirror("MPn", 1300, 100, "nbias", 1)
    out += tx.mos(tx.NMOS3, "MNn", 1300, 500, {"G": "nbias", "D": "nbias", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += tx.mos(tx.NMOS3, "MNv", 1500, 500, {"G": "nbias", "D": "vcas", "S": "vss", "B": "vss"}, L=TAIL_L, W=TAIL_W, m=1, **n3)
    out += pmos("MPvc", 1500, 100, {"G": "vcas", "D": "vcas", "S": "avdd", "B": "avdd"}, L=VC_L, W=VC_W, m=1, **p3)
    # outputs
    for name, x, gate, port, m in (("100", 1800, "cg100", "iref100", M100), ("10", 2100, "cg10", "iref10", M10), ("rx", 2400, "vcas", "irx", MRX)):
        out += mirror(f"MPm{name}", x, 100, f"n{name}", m)
        out += casc(f"MPc{name}", x, 300, gate, port, f"n{name}", m)
    # mode switch: cg<live> = vcas through a transmission gate, cg<off> = avdd
    out += tx.mos(tx.NMOS3, "MNinv", 2700, 500, {"G": "mode10", "D": "mode100", "S": "vss", "B": "vss"}, L="0.3u", W="4u", m=1, **n3)
    out += pmos("MPinv", 2700, 100, {"G": "mode10", "D": "mode100", "S": "avdd", "B": "avdd"}, L="0.3u", W="8u", m=1, **p3)
    for k, (suffix, gate, on, onb) in enumerate((("100", "cg100", "mode100", "mode10"), ("10", "cg10", "mode10", "mode100"))):
        x = 2900 + 300 * k
        out += tx.mos(tx.NMOS3, f"MNsw{suffix}", x, 500, {"G": on, "D": gate, "S": "vcas", "B": "vss"}, L="0.3u", W="10u", m=1, **n3)
        out += pmos(f"MPsw{suffix}", x, 300, {"G": onb, "D": gate, "S": "vcas", "B": "avdd"}, L="0.3u", W="20u", m=1, **p3)
        out += pmos(f"MPoff{suffix}", x, 100, {"G": on, "D": gate, "S": "avdd", "B": "avdd"}, L="0.3u", W="10u", m=1, **p3)
    return "\n".join(out) + "\n"


def _res_1k(name: str, x: int, y: int, p: str, m: str) -> list[str]:
    """The OTA tail resistor: ppolyf_u_1k (1 kohm / square), bulk at vss."""
    body = res(name, x, y, {"P": p, "M": m, "B": "vss"}, W=RT_W, L=RT_L, m=1)
    body[0] = body[0].replace("symbols/ppolyf_u.sym", "symbols/ppolyf_u_1k.sym").replace("model=ppolyf_u\n", "model=ppolyf_u_1k\n")
    return body


def main() -> None:
    (HERE / "bias_gen.sch").write_text(top_sheet())


if __name__ == "__main__":
    main()
