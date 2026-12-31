#!/usr/bin/env python3
"""Author the TX line driver benches (issue #48): the three experiment
directories under sim/ that drive design/netlist/tx_line_driver.spice into
the committed section 4.2 load.

  sim/tx-driver-mlt3/     100BASE-TX: MLT-3 traffic, 8 ns UI (rows 9, 11, 12; row 26)
  sim/tx-driver-10baset/  10BASE-TX: Manchester data and one NLP (row 14; row 26)
  sim/tx-driver-trim/     all 64 codes of both modes, into the load (row 10)

Each gets testbench/tb.json and a netlist fragment. Everything is generated,
never edited by hand; run from the repository root:

    python3 sim/tx-line-driver/gen_benches.py

The harness composes one deck per PVT point from these (sim/harness/runner.py
compose_deck); sim/tx-line-driver/campaign.py adds per-point parameters
(the provisioned trim codes), ships the decks to the batch fleet and grades
what comes back. The DUT netlist is a shared subcircuit of every bench.

The traffic benches also probe the driver's internals (issue #132): the
pre-driver's pull-up mirror and clamp at each polarity's hold (where the sink
current per unit comes from), and the signed terminal voltages of every 3.3 V
device of the pre-driver, the mode gates, the top-level mirror and one bit
cell per mode (row 26; the earlier records tabulated the output sinks only).
The trim sweep additionally takes, per code, every output sink's signed VGD
and the pin's peak and valley over that code's slot (issue #142): the whole-
trace extrema cannot say at which code an excursion happens, nor separate the
reference current, the code and the load swing that add up to it.
sim/bias-gen/gen_benches.py builds the real-bias twins from this module's
main(), so they carry the same probes.  The MLT-3 bench also times the
gate-drive path (issue #144, ``gate_drive``): the pre-driver output, the
mode gate's output and one bank gate against the pon / non edge.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM))

from measure.tx_grade import MLT3_RUNS, SPEED_WAIT_NS, STARTUP_NS, T_EN_NS, T_PATTERN, UI, switch_times  # noqa: E402

DUT = "../../../design/netlist/tx_line_driver.spice"
MODELS = ["../../models/transformer_ct.spice", "../../models/ref_network.spice"]
BITS = [f"t100_{k}" for k in range(6)] + [f"t10_{k}" for k in range(6)]

#: Ideal reference currents: one per mode, exactly one live (the bias generator
#: is out of scope, issue #48). Each reference diode is 4 units, so the 100BASE-TX
#: unit carries 0.6 mA and the 10BASE-TX unit, 2.5x wider, 1.5 mA: the nominal
#: code 32 (68 units) drives 1.0 V and 2.5 V into the section 4.2 load, whose
#: MDI voltage is 24.9 ohm x the sink current (issue #54).
I_REF100, I_REF10 = "2.4m", "6.0m"


def header(name: str, what: str) -> list[str]:
    return [
        f"* {name} -- {what}",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control",
        "* block and .end. Harness parameters: vdd_val, vdd_nom, temp_c.",
        "* The reference currents are IDEAL sources: the bias generator is out of",
        "* scope (issue #48); every record taken with this bench says so.",
        "* mode10 is a logic input at vdd_val, and the reference currents switch on",
        "* its level: record 20261224-121841 multiplied it as if it were 1 V and drew",
        "* 3.3x the 10BASE-TX reference current (issue #54).",
        "Vavdd avdd 0 {vdd_val}",
        "Vvss vss 0 0",
        f"Biref100 0 iref100 I=\"(v(mode10)<vdd_val/2?{I_REF100}:0)\"",
        f"Biref10 0 iref10 I=\"(v(mode10)<vdd_val/2?0:{I_REF10})\"",
        "Xload txp txn avdd mdi_p mdi_m eth_tx_testload",
        f"Xdut txp txn avdd vss en mode10 pon non {' '.join(BITS)} iref100 iref10 tx_line_driver",
        "let_mdi_placeholder",
    ]


def bit_sources(mode: str, param: str) -> list[str]:
    """Voltage sources decoding bit ``k`` of ``param`` (a code, or a node
    voltage holding one) onto the mode's trim input ``t<mode>_<k>``."""
    return [
        f"Btb{mode}_{k} t{mode}_{k} 0 V='{{vdd_val*(floor({param}/{2 ** k})-2*floor({param}/{2 ** (k + 1)}))}}'"
        for k in range(6)
    ]


def pwl(name: str, positive: str, negative: str, segments: list[tuple[float, int]]) -> str:
    """A PWL source for one polarity: `segments` are (start time in ns, level)."""
    pts = []
    last = 0
    for start, level in segments:
        if level != last:
            pts.append(f"{start - 0.5:g}n {'{vdd_val}' if last else '0'}")
            pts.append(f"{start + 0.5:g}n {'{vdd_val}' if level else '0'}")
            last = level
    return f"{name} {positive} {negative} PWL(0 0 {' '.join(pts)})"


# ---------------------------------------------------------------------------
# 100BASE-TX MLT-3 traffic
# ---------------------------------------------------------------------------

T_EN = T_EN_NS
T_END_MLT3 = T_PATTERN + UI * sum(n for _, n in MLT3_RUNS) + 40

# (level, ns) Manchester half-bit stream of bytes FF 00 55 01: bit 1 is + then -,
# bit 0 is - then + (IEEE 802.3 10BASE-T Manchester, either sense).
MANCHESTER_BYTES = [0xFF, 0x00, 0x55, 0x01]
HALF = 50.0
#: The NLP follows the data by 460 ns of idle: the grader calls a gap idle
#: once the MDI has sat at its middle level for 150 ns (sim/limits/tx_10baset.json),
#: and the first gap of 160 ns left too little of it once the edges were counted.
T_NLP = 3900.0
#: 500 ns of idle after the pulse, so it returns to an idle the grader can see
#: before the trace ends.
T_END_10 = T_NLP + 600


def manchester_levels(pattern_start: float = T_PATTERN) -> list[tuple[float, float]]:
    out = []
    t = pattern_start
    for byte in MANCHESTER_BYTES:
        for k in range(7, -1, -1):
            bit = (byte >> k) & 1
            out.append((1.0 if bit else -1.0, t))
            out.append((-1.0 if bit else 1.0, t + HALF))
            t += 2 * HALF
    return out


def sink_probes(mode: str, pol: str) -> tuple[dict, dict]:
    g, d = f"xdut.vg{pol}{mode}", f"tx{pol}"
    _, measure, checks = terminal_dev("sink", f"xdut.xmoff{mode}{pol}", g, d, "vss", "vss", 6, True)
    def name(key):
        terminal, extent = key.removeprefix("sink_").rsplit("_", 1)
        return f"{terminal}{mode}{pol}_{extent}"
    return ({name(k): v for k, v in measure.items()},
            {name(k): v for k, v in checks.items()})


#: The four output sinks: (tag, gate node, drain pin).  Their signed VGD is
#: brought out as a node so a `.meas ... FROM/TO` can take it per code.
SINKS = (("100p", "vgp100", "txp"), ("100n", "vgn100", "txn"),
         ("10p", "vgp10", "txp"), ("10n", "vgn10", "txn"))
#: The trim sweep's slot: one code takes PER ns, a + and a - half of SLOT.
SLOT = 100.0
PER = 2 * SLOT


def sink_vgd_devices(tag: str) -> list[str]:
    """The gate node of every device sinking output ``tag``: the fixed offset
    sink, then the six trim-bank cells, each behind its own selector."""
    mode, pol = tag[:-1], tag[-1]
    fixed = next(g for t, g, _ in SINKS if t == tag)
    return [fixed] + [f"xb{mode}{pol}{bit}.g" for bit in range(6)]


def sink_vgd_sources() -> list[str]:
    """B-sources holding each output's most negative signed sink VGD over the
    fixed offset sink and the six trim-bank sinks (issue #142)."""
    out = []
    for tag, _, d in SINKS:
        expr = None
        for g in sink_vgd_devices(tag):
            term = f"v(xdut.{g})-v({d})"
            expr = term if expr is None else f"min({expr},{term})"
        out.append(f"Bvgd{tag} vgd{tag} 0 V='{expr}'")
    return out


def code_terminals(phase: str, t0: float, analyses: list[str], measure: dict, checks: dict) -> None:
    """Per code of the ``phase`` sweep, over the code's whole slot: every
    output's signed VGD minimum over its fixed and
    trim-bank sinks, and the pin's peak (the floating end, which a
    parked sink's gate at vss sees as -VGD) and valley (the driven end).  The
    parked mode's sinks are included: their gates sit at vss while the other
    mode drives the shared pins.  Each minimum is checked against the
    6 V gate ceiling, so a bank sink alone can fail row 26."""
    for c in range(64):
        lo, hi = t0 + c * PER, t0 + (c + 1) * PER
        for tag, _, _ in SINKS:
            name = f"vgd{phase}_{tag}_c{c}"
            analyses.append(f"meas tran {name} MIN v(vgd{tag}) FROM={lo:g}n TO={hi:g}n")
            measure[name] = name
            checks[name] = {"min": -6.0, "description": f"output {tag}, code {c} of the {phase} sweep: lowest VGD of its fixed and trim-bank sinks"}
        for key, fn in (("vpk", "MAX"), ("vly", "MIN")):
            name = f"{key}{phase}_c{c}"
            analyses.append(f"meas tran {name} {fn} v(txp) FROM={lo:g}n TO={hi:g}n")
            measure[name] = name


#: Probe the pre-driver of each driven side at its first qualifying hold.
#: pon drives the negative MDI level and non the positive one.
def hold_times(pattern_start: float = T_PATTERN) -> dict[str, float]:
    out, t = {}, pattern_start
    for level, n in MLT3_RUNS:
        # pon (pre-driver XPDp) is on in the +1 run and non (XPDn) in the -1 run.
        key = "p" if level > 0 else "n" if level < 0 else ""
        if key and key not in out:
            out[key] = t + 2.5 * UI
        t += n * UI
    return out


def pre_driver(pol: str, mode: str, pattern_start: float = T_PATTERN) -> tuple[list[str], dict[str, str], dict]:
    """The active pre-driver ``xdut.xpd{pol}`` at its polarity's hold: the
    reference VGS, the clamp (sink gate) voltage, the pull-up mirror's drain
    and its saturation margin over the run, the currents of the NMOS mirror of
    the reference, the PMOS mirror and the clamp, and the offset sink's current
    and VDS.  The sink current per unit is I_clamp / CLAMP_M, so these show how
    exactly the PMOS mirror copies the NMOS mirror (issue #132)."""
    pd = f"xdut.xpd{pol}"
    when = hold_times(pattern_start)[pol] if mode == "100" else next(
        t + HALF / 2 for level, t in manchester_levels(pattern_start) if (level < 0) == (pol == "p"))
    at = f"AT={when:g}n"
    dev = lambda name, param: f"@m.{pd}.{name}.m0[{param}]"  # noqa: E731
    # A `save` card replaces the default save list: `save all` keeps it and the
    # device currents and the operating-point vdsat are added to it.
    analyses = ["save all", f"save {dev('xmpcs', 'id')} {dev('xmclamp', 'id')} {dev('xmpcs', 'vdsat')} "
                f"@m.xdut.xmnsr{mode}.m0[id] @m.xdut.xmpbn.m0[id] @m.xdut.xmoff{mode}{pol}.m0[id] @m.xdut.xmoff{mode}{pol}.m0[vds]"]
    probes = {"iref": f"FIND v(iref{mode}) {at}", "pbn": f"FIND v(xdut.pbn) {at}", "ps": f"FIND v({pd}.ps) {at}",
              "g": f"FIND v(xdut.vg{pol}) {at}", "i_mnsr": f"FIND @m.xdut.xmnsr{mode}.m0[id] {at}",
              "i_mpbn": f"FIND @m.xdut.xmpbn.m0[id] {at}", "i_pcs": f"FIND {dev('xmpcs', 'id')} {at}",
              "i_clamp": f"FIND {dev('xmclamp', 'id')} {at}", "i_off": f"FIND @m.xdut.xmoff{mode}{pol}.m0[id] {at}",
              "vds_off": f"FIND @m.xdut.xmoff{mode}{pol}.m0[vds] {at}"}
    measure = {f"pd{pol}_{name}": f"pd{pol}_{name}" for name in probes}
    measure[f"pd{pol}_pcs_margin"] = f"pd{pol}_pcs_margin"
    analyses += [f"meas tran pd{pol}_{name} {expr}" for name, expr in probes.items()]
    analyses += [f"let pd{pol}_sat = v(avdd) - v({pd}.ps) - {dev('xmpcs', 'vdsat')}",
                 f"meas tran pd{pol}_pcs_margin FIND pd{pol}_sat {at}"]
    checks = {f"pd{pol}_pcs_margin": {"min": 0.0, "description": f"pre-driver {pol}: at its hold the pull-up current source MPcs is in saturation (VSD minus vdsat there); in triode it under-copies the reference mirror and the sinks fall short (issue #132)"}}
    return analyses, measure, checks


#: The gate-drive path probes of the MLT-3 bench (issue #144): the time
#: after the pon / non edge (its 1.4 V crossing) at which the pre-driver output (vgp / vgn), the
#: mode gate's output (vgp100 / vgn100) and a selected bank gate cross 0.5 V
#: and 1.0 V, so the mode gate's and the selector's lag show against the
#: pre-driver current at a low and a high level of the ramp. The bank gate is
#: that of the highest set bit of the code (:func:`active_bank_source`), so it
#: exists at every code. The MDI edge that switches a sink on is graded beside
#: them in the record.
DRIVE_LEVELS = (("lo", "0.5"), ("hi", "1.0"))


def active_bank_source(pol: str) -> str:
    """A node that copies ``pol``'s 100-mode bank gate of the highest set bit of
    ``code100``.  Code 0 selects no bank: the node then copies the mode gate's
    output, and the record reports no bank lag."""
    expr = f"v(xdut.xb100{pol}5.g)"
    for k in range(4, -1, -1):
        expr = f"{{code100}} < {2 ** (k + 1)} ? v(xdut.xb100{pol}{k}.g) : ({expr})"
    return f"Bdrvgb{pol} drvgb{pol} 0 V='{{code100}} < 1 ? v(xdut.vg{pol}100) : ({expr})'"


def gate_drive(pol: str, pattern_start: float) -> tuple[list[str], dict[str, str], dict]:
    """The first turn-on and turn-off of ``pol``'s gate-drive path: the
    pre-driver current and the node lags at 0.5 V and 1.0 V (issue #144)."""
    x, pd = "pon" if pol == "p" else "non", f"xdut.xpd{pol}"
    on, off = switch_times(pattern_start)
    t_on = on[0] if pol == "p" else next(t for t in on if t > on[0])
    t_off = off[0] if pol == "p" else next(t for t in off if t > off[0])
    nodes = {"gp": f"v(xdut.vg{pol})", "g100": f"v(xdut.vg{pol}100)", "gb": f"v(drvgb{pol})"}
    analyses = [f"save @m.{pd}.xmnd.m0[id]"]
    measure = {}
    for kind, edge, t0, dev in (("on", "RISE", t_on, "xmpcs"), ("off", "FALL", t_off, "xmnd")):
        name = f"drv_{kind}_{pol}_i"
        analyses.append(f"meas tran {name} MAX @m.{pd}.{dev}.m0[id] FROM={t0:g}n TO={t0 + 12:g}n")
        measure[name] = name
        for node, expr in nodes.items():
            for tag, level in DRIVE_LEVELS:
                name = f"drv_{kind}_{pol}_{node}_{tag}"
                # The trigger level is literal: meas takes no expression in VAL (vdd_val/2 fails silently).
                analyses.append(f"meas tran {name} TRIG v({x}) VAL=1.4 {edge}=1 TARG {expr} VAL={level} {edge}=1")
                measure[name] = name
    return analyses, measure, {}


#: Signed terminal voltages of one device of the driver (row 26, DR-0001 D10):
#: ``inst`` is the device's instance path under ``xdut`` and g, d, s, b its
#: node expressions.  ``grade`` is 3.3 (thin oxide: |VGS|, |VGD|, |VGB| and
#: |VDS| <= 3.63 V) or 6 (the thick-oxide devices around the reference nodes:
#: 6.0 V gates, 6.6 V drain).  The junctions are checked against the bulk, not
#: against VDS: a drain or source forward-biases its junction by more than
#: 0.3 V when an NMOS terminal falls 0.3 V below its bulk or a PMOS terminal
#: rises 0.3 V above it (a pass device's drain below its source, both above
#: the bulk, is no junction bias at all).
def terminal_dev(tag: str, inst: str, g: str, d: str, s: str, b: str, grade: float, nmos: bool) -> tuple[list[str], dict[str, str], dict]:
    lim, dlim = (3.63, 3.63) if grade == 3.3 else (6.0, 6.6)
    measure, checks = {}, {}
    nodes = {"vgs": (g, s), "vgd": (g, d), "vgb": (g, b),
             "vds": (d, s), "vdb": (d, b), "vsb": (s, b)}
    what = f"{tag} ({inst}, a {grade:g} V device)"
    for key, (a, z) in nodes.items():
        for ext, fn in (("max", "vecmax"), ("min", "vecmin")):
            name = f"{tag}_{key}_{ext}"
            measure[name] = f"{fn}(v({a})-v({z}))"
            limit = lim if key.startswith("vg") else dlim
            if key in ("vdb", "vsb") and (ext == "min") == nmos:
                limit = 0.3
            checks[name] = {ext: limit if ext == "max" else -limit,
                            "description": f"{what}: {key.upper()} {ext} limit (DR-0001 D10)"}
    return [], measure, checks


def driver_devices() -> list[tuple[str, str, str, str, str, str, float, bool]]:
    """Pre-drivers, mode gates, top mirror and representative bit cells.
    Each tuple names the instance, four nodes, voltage grade and NMOS polarity."""
    out = []
    for pol in ("p", "n"):
        pd, x, vg = f"xdut.xpd{pol}", "pon" if pol == "p" else "non", f"xdut.vg{pol}"
        out += [("pd1" + pol, f"{pd}.xmp1", "en", f"{pd}.n1", "avdd", "avdd", 6, False),
                ("pd2" + pol, f"{pd}.xmp2", x, f"{pd}.n1", "avdd", "avdd", 6, False),
                ("pdn1" + pol, f"{pd}.xmn1", "en", f"{pd}.n1", f"{pd}.na", "vss", 6, True),
                ("pdn2" + pol, f"{pd}.xmn2", x, f"{pd}.na", "vss", "vss", 6, True),
                ("pcs" + pol, f"{pd}.xmpcs", "xdut.pbn", f"{pd}.ps", "avdd", "avdd", 3.3, False),
                ("pu" + pol, f"{pd}.xmpu", f"{pd}.n1", vg, f"{pd}.ps", "avdd", 6, False),
                ("nd" + pol, f"{pd}.xmnd", f"{pd}.n1", vg, f"{pd}.ns", "vss", 6, True),
                ("ncs1" + pol, f"{pd}.xmncs1", "iref100", f"{pd}.ns", "vss", "vss", 6, True),
                ("ncs2" + pol, f"{pd}.xmncs2", "iref10", f"{pd}.ns", "vss", "vss", 6, True),
                ("clamp" + pol, f"{pd}.xmclamp", vg, vg, "vss", "vss", 6, True)]
    out += [("mpbn", "xdut.xmpbn", "xdut.pbn", "xdut.pbn", "avdd", "avdd", 3.3, False),
            ("mnsr100", "xdut.xmnsr100", "iref100", "xdut.pbn", "vss", "vss", 6, True),
            ("mnsr10", "xdut.xmnsr10", "iref10", "xdut.pbn", "vss", "vss", 6, True),
            ("mpmode", "xdut.xmpmode", "mode10", "xdut.mode100", "avdd", "avdd", 6, False),
            ("mnmode", "xdut.xmnmode", "mode10", "xdut.mode100", "vss", "vss", 6, True)]
    # mode10 is the DUT's port (a top-level node); mode100 is its inverter's output inside the DUT.
    mode_node = {"100": "xdut.mode100", "10": "mode10"}
    for mode, other in (("100", "10"), ("10", "100")):
        for pol in ("p", "n"):
            vb, vg = f"xdut.vg{pol}{mode}", f"xdut.vg{pol}"
            out += [(f"pas{mode}{pol}", f"xdut.xmpas{mode}{pol}", mode_node[mode], vb, vg, "vss", 6, True),
                    (f"pasp{mode}{pol}", f"xdut.xmpasp{mode}{pol}", mode_node[other], vb, vg, "avdd", 6, False),
                    (f"pd{mode}{pol}", f"xdut.xmpd{mode}{pol}", mode_node[other], vb, "vss", "vss", 6, True)]
    for mode in ("100", "10"):
        bc = f"xdut.xb{mode}p5"
        # The selector's gate sits behind the cell's control resistor Rb (issue #144).
        out += [(f"bpass{mode}", f"{bc}.xmpass", f"{bc}.bi", f"{bc}.g", f"xdut.vgp{mode}", "vss", 6, True),
                (f"bpassp{mode}", f"{bc}.xmpassp", f"{bc}.bn", f"{bc}.g", f"xdut.vgp{mode}", "avdd", 6, False),
                (f"bpd{mode}", f"{bc}.xmpd", f"{bc}.bn", f"{bc}.g", "vss", "vss", 6, True),
                (f"bpbn{mode}", f"{bc}.xmpbn", f"t{mode}_5", f"{bc}.bn", "avdd", "avdd", 6, False),
                (f"bnbn{mode}", f"{bc}.xmnbn", f"t{mode}_5", f"{bc}.bn", "vss", "vss", 6, True)]
    return out


def driver_terminals() -> tuple[list[str], dict[str, str], dict]:
    analyses, measure, checks = [], {}, {}
    for tag, inst, g, d, sb, b, grade, nmos in driver_devices():
        a, m, c = terminal_dev(tag, inst, g, d, sb, b, grade, nmos)
        analyses += a
        measure.update(m)
        checks.update(c)
    # Every bank gate is a selector's drain (NMOS body at vss): each bit is
    # loaded differently, so each is probed on both polarities (row 26).
    for mode in ("100", "10"):
        for pol in ("p", "n"):
            for k in range(6):
                for ext, fn, limit in (("max", "vecmax", 6.6), ("min", "vecmin", -0.3)):
                    name = f"cell{mode}{pol}{k}_vdb_{ext}"
                    measure[name] = f"{fn}(v(xdut.xb{mode}{pol}{k}.g)-v(vss))"
                    checks[name] = {ext: limit, "description": f"bank gate of bit {k}, {mode} mode, {pol} side: junction {ext} limit (DR-0001 D10)"}
    return analyses, measure, checks


def write(exp: str, name: str, what: str, lines: list[str], analyses: list[str], measure: dict, checks: dict, params: dict) -> None:
    d = SIM / exp / "testbench"
    d.mkdir(parents=True, exist_ok=True)
    fragment = "\n".join(x for x in lines if x != "let_mdi_placeholder") + "\n"
    (d / f"{name}.spice").write_text(fragment)
    manifest = {
        "name": name,
        "description": what,
        "claim": "None. Schematic-level evidence for spec/target-spec.md rows 9-12, 14 and 26 (proposed spec, not ratified): the DUT is design/netlist/tx_line_driver.spice, simulated into the section 4.2 load. Scores no row (spec section 2.3).",
        "netlist": f"{name}.spice",
        "subckts": [*MODELS, DUT],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "params": params,
        "analyses": analyses,
        "options": ["method=gear", "abstol=1e-10"],
        "measure": measure,
        "checks": checks,
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": "simulated: ngspice, schematic netlist, ideal reference currents (bias generator out of scope)",
            "extra": {"dut": "design/netlist/tx_line_driver.spice", "load": "sim/models/ref_network.spice eth_tx_testload"},
            "notes": ["Schematic evidence (spec section 2.3): no extraction, no mismatch, nominal load tolerances.",
                      "Ideal reference currents stand in for the bias generator."],
        },
    }
    (d / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")


def with_probes(analyses: list[str], measure: dict, checks: dict, mode: str, pattern_start: float) -> tuple[list[str], dict, dict]:
    """Put the pre-driver and device probes of a traffic bench around its own
    analyses: the ``save`` cards go before the transient, the measurements after."""
    pre: list[str] = []
    for pol in ("p", "n"):
        a, m, c = pre_driver(pol, mode, pattern_start)
        pre += a
        measure.update(m)
        checks.update(c)
    a, m, c = driver_terminals()
    pre += a
    measure.update(m)
    checks.update(c)
    if mode == "100":
        for pol in ("p", "n"):
            a, m, c = gate_drive(pol, pattern_start)
            pre += a
            measure.update(m)
            checks.update(c)
    return [x for x in pre if x.startswith("save ")] + analyses + [x for x in pre if not x.startswith("save ")], measure, checks


def readiness(analyses: list[str], measure: dict, checks: dict, mode: str, enable: float, late: float) -> None:
    """Measure the active reference current before TX enable and late in the
    same mode. Require the entire pre-enable window within 1% of late current."""
    for label, operator, timing in (
        ("min", "MIN", f"FROM={enable-500:g}n TO={enable-1:g}n"),
        ("max", "MAX", f"FROM={enable-500:g}n TO={enable-1:g}n"),
        ("late", "FIND", f"AT={late:g}n"),
    ):
        name = f"ready{mode}_{label}"
        analyses.append(f"meas tran {name} {operator} i(vi{mode}) {timing}")
        measure[name] = name
    for label in ("min", "max"):
        name = f"ready{mode}_{label}_error"
        measure[name] = f"abs(ready{mode}_{label}-ready{mode}_late)/abs(ready{mode}_late)"
        checks[name] = {"max": 0.01, "description": "Reference current stable within 1% of late current before TX enable."}
    checks[f"ready{mode}_late"] = {"min": 1e-6, "description": "Active reference must deliver positive current."}


def main(real_bias: bool = False) -> None:
    # Allow the real generator to settle before enable and after a mode switch.
    # All stimulus and measurement times are derived from these offsets.
    startup = int(STARTUP_NS["real" if real_bias else "ideal"])
    mode_wait = 2000 if real_bias else 0
    en = T_EN + startup
    pattern_start = T_PATTERN + startup
    nlp = T_NLP + startup
    end_mlt3 = T_END_MLT3 + startup
    end_10 = T_END_10 + startup
    # The real-bias traffic benches change speed without a recommit. The
    # mode edge ends speed_wait_ns before enable; the TX sinks stay disabled
    # through the edge and wait. Ideal-bias benches still start at speed.
    def mode_source(final: str, initial: str) -> str:
        if not real_bias:
            return f"Vmode mode10 0 {final}"
        edge_start = f"{{({en - 1:g}-speed_wait_ns)*1e-9}}"
        edge_end = f"{{({en:g}-speed_wait_ns)*1e-9}}"
        return f"Vmode mode10 0 PWL(0 {initial} {edge_start} {initial} {edge_end} {final})"

    speed_params = {"speed_wait_ns": SPEED_WAIT_NS} if real_bias else {}
    mode_comment = "* TX stays inhibited through the mode change and speed_wait_ns; all three codes are held."
    # ---- 100BASE-TX MLT-3 --------------------------------------------------
    segs_p, segs_n = [], []
    t = pattern_start
    level = 0
    for lvl, n in MLT3_RUNS:
        if lvl != level:
            segs_p.append((t, 1 if lvl == 1 else 0))
            segs_n.append((t, 1 if lvl == -1 else 0))
            level = lvl
        t += n * UI
    lines = header("tx_driver_mlt3", "100BASE-TX MLT-3 traffic: the DUT into the section 4.2 load (rows 9, 11, 12; row 26)")
    lines[0] = "* tx_driver_mlt3 -- 100BASE-TX MLT-3 traffic into the section 4.2 TX test load"
    lines += [
        mode_comment if real_bias else f"* TX disabled for the first {en:g} ns (en low, both trim words committed), then an",
        "* MLT-3 pattern of 24 runs: holds of 3 to 5 UI for the row 9 sampling rule and",
        "* short levels of 1 to 2 UI for the edge tests. First emission: the first run.",
        mode_source("0", "{vdd_val}"),
        f"Ven en 0 PWL(0 0 {en:g}n 0 {en + 1:g}n {{vdd_val}})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
    ]
    lines += bit_sources("100", "code100") + bit_sources("10", "code10")
    lines += [active_bank_source(pol) for pol in ("p", "n")]
    measure = {"mdi_dis_pos": "dis_pos", "mdi_dis_neg": "dis_neg",
               "vpin_p_max": "vecmax(v(txp))", "vpin_p_min": "vecmin(v(txp))",
               "vpin_n_max": "vecmax(v(txn))", "vpin_n_min": "vecmin(v(txn))",
               "vclamp_max": "vecmax(v(xdut.vgp))", "vclamp_n_max": "vecmax(v(xdut.vgn))"}
    checks = {
        "mdi_dis_pos": {"max": 0.01, "description": "TX disabled (en low): |MDI| <= 10 mV -- 30x below the 300 mV the 10BASE-T receiver rejects (row 19) and far under the 0.20 Vpp signal-detect de-assert threshold (row 18), so a disabled driver cannot look like a link"},
        "mdi_dis_neg": {"min": -0.01, "description": "TX disabled (en low): |MDI| <= 10 mV (see mdi_dis_pos)"},
        "vclamp_max": {"max": 3.63, "description": "pre-driver clamp (6 V device): gate/drain at the reference VGS, under the 3.63 V thin-oxide bound"},
    }
    for pol in ("p", "n"):
        m, c = sink_probes("100", pol)
        measure.update(m)
        checks.update(c)
    analyses = [f"tran 10p {end_mlt3:g}n 0 {50 if real_bias else 20}p",
                "let mdi = v(mdi_p) - v(mdi_m)",
                f"meas tran dis_pos MAX v(mdi) FROM=20n TO={en:g}n",
                f"meas tran dis_neg MIN v(mdi) FROM=20n TO={en:g}n",
                "wrdata mdi.txt mdi"]
    analyses, measure, checks = with_probes(analyses, measure, checks, "100", pattern_start)
    measure["transient_end"] = "vecmax(time)"
    if real_bias:
        readiness(analyses, measure, checks, "100", en, end_mlt3 - 10)
    write("tx-driver-mlt3", "tx_driver_mlt3", "100BASE-TX MLT-3 traffic: the TX line driver into the section 4.2 TX test load (rows 9, 11, 12; row 26 terminal voltages).",
          lines, analyses, measure, checks, {"code100": 32, "code10": 0, **speed_params})

    # ---- 10BASE-TX Manchester + NLP ----------------------------------------
    segs_p, segs_n = [], []
    data = manchester_levels(pattern_start)
    for lvl, when in data:
        (segs_p if lvl < 0 else segs_n).append((when, 1))
        (segs_n if lvl < 0 else segs_p).append((when, 0))
    # Release the line after the last half-bit: without this it stays driven,
    # there is no idle and no link pulse (records up to 20261224-140729).
    t_data_end = data[-1][1] + HALF
    segs_p.append((t_data_end, 0))
    segs_n.append((t_data_end, 0))
    # A link pulse is positive at the MDI, which is the ``non`` side.
    segs_n.append((nlp, 1))
    segs_n.append((nlp + 100, 0))
    lines = header("tx_driver_10baset", "10BASE-TX Manchester data and one normal link pulse (row 14; row 26)")
    lines[0] = "* tx_driver_10baset -- 10BASE-TX Manchester data and one NLP into the section 4.2 load"
    lines += [
        mode_comment if real_bias else f"* mode10 high throughout; TX disabled for the first {en:g} ns, then Manchester",
        "* data FF 00 55 01 (100 ns and 50 ns plateaus), a 460 ns idle gap, and one",
        "* 100 ns normal link pulse. First emission: the first data half-bit.",
        mode_source("{vdd_val}", "0"),
        f"Ven en 0 PWL(0 0 {en:g}n 0 {en + 1:g}n {{vdd_val}})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
    ]
    lines += bit_sources("100", "code100") + bit_sources("10", "code10")
    measure = {"mdi_dis_pos": "dis_pos", "mdi_dis_neg": "dis_neg",
               "vpin_p_max": "vecmax(v(txp))", "vpin_p_min": "vecmin(v(txp))",
               "vpin_n_max": "vecmax(v(txn))", "vpin_n_min": "vecmin(v(txn))",
               "vclamp_max": "vecmax(v(xdut.vgp))"}
    checks = {
        "mdi_dis_pos": {"max": 0.01, "description": "TX disabled (en low): |MDI| <= 10 mV (see tx-driver-mlt3)"},
        "mdi_dis_neg": {"min": -0.01, "description": "TX disabled (en low): |MDI| <= 10 mV"},
        "vclamp_max": {"max": 3.63, "description": "pre-driver clamp: under the 3.63 V thin-oxide bound"},
    }
    for pol in ("p", "n"):
        m, c = sink_probes("10", pol)
        measure.update(m)
        checks.update(c)
    analyses = [f"tran 0.5n {end_10:g}n 0 0.5n",
                "let mdi = v(mdi_p) - v(mdi_m)",
                f"meas tran dis_pos MAX v(mdi) FROM=20n TO={en:g}n",
                f"meas tran dis_neg MIN v(mdi) FROM=20n TO={en:g}n",
                "wrdata mdi.txt mdi"]
    analyses, measure, checks = with_probes(analyses, measure, checks, "10", pattern_start)
    measure["transient_end"] = "vecmax(time)"
    if real_bias:
        readiness(analyses, measure, checks, "10", en, end_10 - 10)
    write("tx-driver-10baset", "tx_driver_10baset", "10BASE-TX Manchester data and one normal link pulse: the TX line driver into the section 4.2 load (row 14; row 26).",
          lines, analyses, measure, checks, {"code100": 0, "code10": 32, **speed_params})

    # ---- trim sweep ----------------------------------------------------------
    T0_100 = en
    T0_10 = 13_200.0 + startup + mode_wait
    T_END = T0_10 + 64 * PER + 100
    segs_p, segs_n = [], []
    for t0 in (T0_100, T0_10):
        for c in range(64):
            segs_p.append((t0 + c * PER, 1))
            segs_n.append((t0 + c * PER, 0))
            segs_p.append((t0 + c * PER + SLOT, 0))
            segs_n.append((t0 + c * PER + SLOT, 1))
    lines = header("tx_driver_trim", "all 64 trim codes of both modes into the section 4.2 load (row 10)")
    lines[0] = "* tx_driver_trim -- all 64 trim codes of both modes into the section 4.2 load"
    lines += [
        f"* Phase 100 starts at {T0_100:g} ns and phase 10 at {T0_10:g} ns.",
        "* Each code takes 200 ns, one + and one - half of 100 ns.",
        "* TX is disabled between phases and the live reference settles.",
        f"Ven en 0 PWL(0 0 {T0_100:g}n 0 {T0_100+1:g}n {{vdd_val}} "
        f"{T0_100+64*PER:g}n {{vdd_val}} {T0_100+64*PER+1:g}n 0 {T0_10:g}n 0 {T0_10+1:g}n {{vdd_val}})",
        f"Vmode mode10 0 PWL(0 0 {13100+startup:g}n 0 {13101+startup:g}n {{vdd_val}})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
        f"Bcode code 0 V='max(0,min(63,floor((time-{T0_100:g}n)/{PER:g}n)))'",
        f"Bcode10 code10 0 V='max(0,min(63,floor((time-{T0_10:g}n)/{PER:g}n)))'",
        "* Each output's lowest sink VGD (fixed and bank sinks) as a node, taken per code below (issue #142).",
        *sink_vgd_sources(),
    ]
    lines += bit_sources("100", "v(code)") + bit_sources("10", "v(code10)")
    measure, checks, analyses = {}, {}, [f"tran 1n {T_END:g}n 0 1n", "let mdi = v(mdi_p) - v(mdi_m)"]
    for mode, t0 in (("100", T0_100), ("10", T0_10)):
        for c in range(64):
            for pol, off in (("neg", 50), ("pos", 150)):
                name = f"c{mode}_{c}_{pol}"
                analyses.append(f"meas tran {name} FIND v(mdi) AT={t0 + c * PER + off:g}n")
                measure[name] = name
        code_terminals(mode, t0, analyses, measure, checks)
    checks.update({f"c{m}_63_pos": {"min": 0.1, "description": "the top code of each mode drives the load: the sweep reached its last code"} for m in ("100", "10")})
    # The sinks' signed terminals over the whole sweep: its top codes take the pins further than traffic does.
    for mode in ("100", "10"):
        for pol in ("p", "n"):
            m, c = sink_probes(mode, pol)
            measure.update(m)
            checks.update(c)
    _, m, c = driver_terminals()
    measure.update(m)
    checks.update(c)
    measure["transient_end"] = "vecmax(time)"
    if real_bias:
        readiness(analyses, measure, checks, "100", T0_100, T0_100 + 63 * PER)
        readiness(analyses, measure, checks, "10", T0_10, T0_10 + 63 * PER)
    write("tx-driver-trim", "tx_driver_trim", "All 64 trim codes of both modes into the section 4.2 load (row 10: monotonicity, range, step).",
          lines, analyses, measure, checks, {})


if __name__ == "__main__":
    main()
