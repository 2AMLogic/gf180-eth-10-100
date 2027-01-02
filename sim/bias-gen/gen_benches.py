#!/usr/bin/env python3
"""Author the bias generator benches (issue #65).

  sim/bias-gen-op/       each output current, supply current, loop gain (both modes)
  sim/bias-gen-startup/  10 us supply ramp, then the 10/100 mode switch
  sim/bias-gen-dead/     released from the zero-current state with the supply up
  sim/bias-gen-eq/       vfb forced 0 to 2 V: how many equilibria the loop has
  sim/bias-tx-{trim,mlt3,10baset}/  the issue #48 TX benches with the real generator
                         in place of the ideal reference currents
  sim/bias-rx-{ac,term}/ the RX dc-ac and terminal benches with the real generator
  sim/bias-rx-{ac,term}-ideal/  the same against the frozen ideal-source netlist

The loads are the real consumers: the TX driver's reference diodes and the
RX front end's ``ibias`` diode.

The generator's reference trim (issue #155): every real-bias bench drives the
five ``rtrim`` bits from one harness parameter ``rtrim`` (a code, 0 until a
campaign provisions it), and the op bench additionally runs all 32 codes so one unit per process case calibrates the code (one operating point
per code). Generated, never edited by hand:

    python3 sim/bias-gen/gen_benches.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent

BANDGAP = "../../../design/netlist/bandgap_top.inc.spice"
BIAS = "../../../design/netlist/bias_gen.spice"
TXDUT = "../../../design/netlist/tx_line_driver.spice"
RXDUT = "../../../design/netlist/eth_rx_fe.spice"
RXIDEAL = "../../bias-gen/reference/eth_rx_fe_ideal.spice"
#: The bandgap's amplifier has multi-finger devices wider than one model bin:
#: its own benches select the bin by W/nf. No device of this block has nf > 1.
WNFLAG = "wnflag=1"

#: The generator and its reference, on their own supply so its current is read alone.
GENERATOR = [
    "* The voltage reference is the pinned gf180-bandgap (reuse.lock.json), the currents",
    "* are design/bias_gen.sch's. Vbvdd supplies those two alone.",
    "Xbg bvdd 0 vref bandgap_top",
]
#: The reference trim (issue #155, design/gen_bias_gen.py): the five bit
#: inputs of bias_gen, decoded from the harness parameter ``rtrim`` by voltage
#: sources at vdd_val, in the subcircuit's port order rtrim0 .. rtrim4.
RT_BITS = 5
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measure.reference_trim import RECOMMITS, SHUNT_VOLTAGE_LIMITS, STARTUP_END_US  # noqa: E402


def rtrim_sources(tag: str = "") -> tuple[list[str], list[str]]:
    """``(lines, nodes)``: one voltage source per bit decoding ``rtrim``, and
    the bit nodes in bias_gen's port order (rtrim0 first)."""
    nodes = [f"rt{k}{tag}" for k in range(RT_BITS)]
    lines = [f"Vrt{k}{tag} {n} 0 {{vdd_val*(floor(rtrim/{2 ** k})-2*floor(rtrim/{2 ** (k + 1)}))}}"
             for k, n in enumerate(nodes)]
    return lines, nodes


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write(sim: Path, exp: str, what: str, lines: list[str], subckts: list[str], analyses: list[str],
          measure: dict[str, str], params: dict | None = None, checks: dict | None = None) -> None:
    d = sim / exp / "testbench"
    d.mkdir(parents=True, exist_ok=True)
    name = exp.replace("-", "_")
    (d / f"{name}.spice").write_text("\n".join(lines) + "\n")
    manifest = {
        "name": name,
        "description": what,
        "claim": "None. Schematic-level evidence for the bias generator (issue #65; DR-0001 D12); the spec is `proposed`. Scores no row (spec section 2.3).",
        "netlist": f"{name}.spice",
        "subckts": subckts,
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["m81"],
        "params": params or {},
        "analyses": analyses,
        "options": ["method=gear", "abstol=1e-10", WNFLAG],
        "measure": measure,
        "checks": checks or {},
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": "simulated: ngspice, schematic netlist, pinned bandgap netlist",
            "extra": {"dut": "design/netlist/bias_gen.spice", "reference": "design/netlist/bandgap_top.inc.spice"},
            "notes": ["Schematic evidence (spec section 2.3): no extraction, no mismatch."],
        },
    }
    (d / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")


# ---------------------------------------------------------------------------
# the generator alone, loaded by its consumers
# ---------------------------------------------------------------------------

def bias_bench(title: str, supply: str, mode: str, extra: list[str] | None = None, bits: list[str] | None = None) -> list[str]:
    """One generator bench: ``bits`` drives the trim inputs (the ``rtrim``
    voltage sources unless the bench sweeps them itself)."""
    return [
        f"* {title}",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control",
        "* block and .end. Harness parameters: vdd_val, vdd_nom, temp_c.",
        *GENERATOR,
        "Xb bvdd 0 vref mode10 i100 i10 irx " + " ".join(rtrim_sources()[1]) + " bias_gen",
        supply,
        mode,
        *(bits if bits is not None else rtrim_sources()[0]),
        "* 0 V probes: the current delivered into each consumer.",
        "Vi100 i100 p100 0",
        "Vi10 i10 p10 0",
        "Virx irx prx 0",
        "* Loads: the TX driver (disabled; its reference diodes and 25 pF bypasses) and the",
        "* RX front end (its ibias diode and tails), pins at the rail common mode.",
        "Vavdd avdd 0 {vdd_val}",
        "Xd txp txn avdd 0 0 mode10 0 0 0 0 0 0 0 0 0 0 0 0 0 0 p100 p10 tx_line_driver",
        "Vtp txp 0 {vdd_val}",
        "Vtn txn 0 {vdd_val}",
        "Xr rxp rxp avdd 0 vrp vrn 0 0 eqp eqn sp sn prx eth_rx_fe",
        "Vrxp rxp 0 {vdd_val}",
        "Vvrp vrp 0 2.0",
        "Vvrn vrn 0 1.88",
        *(extra or []),
    ]


def generator_benches(sim: Path) -> None:
    subckts = [BANDGAP, BIAS, TXDUT, RXDUT]
    supply = "Vbvdd bvdd 0 {vdd_val}"

    # The reference-trim sweep (issue #155): the bits follow v(rc) so one `dc`
    # sweep of Vcode runs every code; the two `op` runs hold the provisioned one.
    analyses = ["alter @v.xb.vprb[acmag]=1"]
    measure = {}
    for k, (mode, level) in enumerate((("100", 0), ("10", 1)), start=1):
        analyses += [f"alter vmsel dc = {level}", "op"]
        for name, expr in (("i100", "i(vi100)"), ("i10", "i(vi10)"), ("irx", "i(virx)"), ("ibias", "-i(vbvdd)"),
                           ("vref", "v(vref)"), ("vfb", "v(xb.vfb)"), ("pbias", "v(xb.pbias)"), ("vcas", "v(xb.vcas)"),
                           ("p100", "v(p100)"), ("p10", "v(p10)"), ("prx", "v(prx)"),
                           ("ifp", "@m.xr.xmtfp.m0[id]"), ("ieq", "@m.xr.xmteq.m0[id]"), ("isp", "@m.xr.xslp.xmtsp.m0[id]")):
            analyses.append(f"let v_{name} = {expr}")
            measure[f"{name}_m{mode}"] = f"op{k}.v_{name}"
        # loop gain: T = -v(vfb)/v(vsns) with the stimulus in the 0 V source between them
        analyses += ["ac dec 20 100 1g", "let tg = -v(xb.vfb)/v(xb.vsns)", "let mg = db(tg)",
                     "let ph = 180/pi*cph(tg)", "meas ac fu when mg=0", "meas ac phu find ph when mg=0",
                     "let dcg = mg[0]", "let pm = 180+phu"]
        for name in ("fu", "pm", "dcg"):
            measure[f"{name}_m{mode}"] = f"ac{k}.{name}"
    # The reference trim, one operating point per code in mode 100 (op3 is code
    # 0, op34 code 31), the two mode points above holding the provisioned code.
    analyses.append("alter vmsel dc = 0")
    for code in range(2 ** RT_BITS):
        analyses += [f"alter Vcode dc = {code}", "op", "let v_r100 = i(vi100)", "let v_rrx = i(virx)", "let v_vfb = v(xb.vfb)"]
        for name, expr in (("r100", "v_r100"), ("rrx", "v_rrx"), ("rvfb", "v_vfb")):
            measure[f"{name}_{code}"] = f"op{3 + code}.{expr}"
    write(sim, "bias-gen-op", "Bias generator: output currents, supply current and loop gain in both modes, and the reference trim swept over its 32 codes (issues #65, #155).",
          bias_bench("bias_gen_op -- currents, supply current, loop gain, reference trim sweep", supply,
                     "Vmsel msel 0 0\nBmode mode10 0 V='v(msel)*{vdd_val}'",
                     bits=["* the reference trim's bits follow v(rc), so Vcode selects the code (swept in the analyses)",
                           "Vcode rc 0 {rtrim}",
                           *(f"Brt{k} rt{k} 0 V='vdd_val*(floor(v(rc)/{2 ** k})-2*floor(v(rc)/{2 ** (k + 1)}))'" for k in range(RT_BITS))]),
          subckts, analyses, measure, params={"rtrim": 0})

    # Reset to provisioned (DR-0006 R4): every bit low through the ramp, the code at 200 us.
    commit = ["* the reference code is 0 through the supply ramp; the host commits rtrim at 200 us",
              "* then recommits: selected code -> 31 -> 0 in 10BASE-T, 0 -> 31 -> 0 -> 31 in 100BASE-TX"]
    for k, line in enumerate(rtrim_sources()[0]):
        name, node, gnd, value = line.split(" ", 3)
        pwl, held = ["0 0"], "0"
        for at, level in [(200, value)] + [(at, "{vdd_val}" if code else "0") for at, code, _, _ in RECOMMITS]:
            # a 1 ps edge from an ideal source bounds any driver on the port
            pwl.append(f"{at}u {held} {at}.000001u {level}")
            held = level
        commit.append(f"{name} {node} {gnd} PWL({' '.join(pwl)})")
    analyses = ["set measdgt=9", f"tran 0.1u {STARTUP_END_US}u",
                "let rts = " + "+".join(f"v({n})" for n in rtrim_sources()[1]),
                "meas tran rtpre max rts from=0 to=199.9u",
                "meas tran f0 find i(vi100) at=199u", "meas tran f0rx find i(virx) at=199u",
                "meas tran f100 find i(vi100) at=399u", "meas tran frx find i(virx) at=399u", "meas tran f10 find i(vi10) at=499u",
                "let a = i(vi100)", "let b = i(virx)", "let c = i(vi10)",
                *(f"meas tran {n} max {x} from=0 to=500u" for n, x in (("pk100", "a"), ("pkrx", "b"), ("pk10", "c"), ("pkfb", "v(xb.vfb)"))),
                "let e0 = abs(a-f0)-0.01*f0", "let e0rx = abs(b-f0rx)-0.01*f0rx", "let e10 = abs(c-f10)-0.01*f10",
                "meas tran t100 when e0=0 cross=last from=0 to=199u", "meas tran trx when e0rx=0 cross=last from=0 to=199u",
                # last entry into the band (not the last outside sample), interpolated; held outside before the commit, so a
                # code that moves nothing crosses at the commit (reads 0) instead of failing
                "let oc = (time lt 200u) + (time ge 200u)*(abs(a-f100)-0.01*f100)",
                "let ocrx = (time lt 200u) + (time ge 200u)*(abs(b-frx)-0.01*frx)",
                "meas tran tc100 when oc=0 cross=last from=0 to=399u", "meas tran tcrx when ocrx=0 cross=last from=0 to=399u",
                "meas tran t10 when e10=0 cross=last from=400u to=499u"]
    # each recommit: last entry into +/-1 % of the live output's settled value, as tc100 above
    for k, (at, _, mode, end) in enumerate(RECOMMITS):
        live, name = {"100": ("a", "vi100"), "10": ("c", "vi10")}[mode]
        analyses += [f"meas tran rf{k} find i({name}) at={end - 1}u",
                     f"let o{k} = (time lt {at}u) + (time ge {at}u)*(abs({live}-rf{k})-0.01*rf{k})",
                     f"meas tran rc{k} when o{k}=0 cross=last from=0 to={end - 1}u",
                     # excursion over the segment: a down step overshoots in the minimum
                     f"meas tran rp{k} max {live} from={at}u to={end - 1}u",
                     f"meas tran rn{k} min {live} from={at}u to={end - 1}u",
                     f"meas tran vp{k} max v(xb.vfb) from={at}u to={end - 1}u"]
    names = (*(f"{p}{k}" for k in range(len(RECOMMITS)) for p in ("rf", "rc", "rp", "rn", "vp")), "rtpre", "f0", "f0rx", "f100", "frx", "f10", "pk100", "pkrx", "pk10", "pkfb", "t100", "trx", "tc100", "tcrx", "t10")
    measure = {n: f"tran1.{n}" for n in names}
    measure["transient_end"] = "vecmax(time)"
    checks = {"transient_end": {"min": STARTUP_END_US * 1e-6 - 1e-12}}
    # Signed extrema throughout the ramp, both speed changes and all commits.
    # Inside Xb, rg<k> is the shunt gate behind its series resistor and rt<k>
    # the segment's high node.
    for k in range(RT_BITS):
        # A grounded pin is a zero-valued vector so even VSB of MNrt0
        # has a sample at every transient time.
        ground = "(0*time)"
        pins = {"g": f"v(xb.rg{k})", "d": f"v(xb.rt{k})",
                "s": f"v(xb.rt{k - 1})" if k else ground, "b": ground}
        for term, (lo, hi) in SHUNT_VOLTAGE_LIMITS.items():
            _, positive, negative = term
            probe = f"rt{k}_{term}"
            analyses.append(f"let {probe} = {pins[positive]}-{pins[negative]}")
            for bound in ("min", "max"):
                name = f"{probe}_{bound}"
                analyses.append(f"meas tran {name} {bound} {probe}")
                measure[name] = f"tran1.{name}"
                checks[name] = {"min": lo, "max": hi}
    write(sim, "bias-gen-startup",
          "Bias generator start-up from a 10 us supply ramp at reference code 0. The code is committed at 200 us. "
          "The bench enters 10BASE-T at 400 us and recommits to 31 and 0, then returns to 100BASE-TX at 800 us "
          "and recommits to 31, 0, 31. Signed shunt terminal voltages cover the whole waveform (issues #65, #155).",
          bias_bench("bias_gen_startup -- supply ramp, then the mode switch", "Vbvdd bvdd 0 PWL(0 0 10u {vdd_val})",
                     "Vm mode10 0 PWL(0 0 400u 0 400.01u {vdd_val} 800u {vdd_val} 800.01u 0)", bits=commit),
          subckts, analyses, measure, params={"rtrim": 0}, checks=checks)

    dead = [".ic v(xb.pbias)={vdd_val} v(xb.vcas)={vdd_val} v(xb.nbias)=0 v(xb.vfb)=0 v(vref)=0 v(xbg.fb)={vdd_val}",
            "+ v(xbg.casc)={vdd_val} v(xbg.ibias)=0 v(p100)=0 v(p10)=0 v(prx)=0 v(i100)=0 v(irx)=0"]
    write(sim, "bias-gen-dead", "Bias generator and bandgap released from the zero-current state with the supply already up (issue #65).",
          bias_bench("bias_gen_dead -- released from the zero-current state", supply, "Vm mode10 0 0", dead),
          subckts, ["tran 0.1u 400u uic", "meas tran f100 find i(vi100) at=399u", "meas tran frx find i(virx) at=399u",
                    "meas tran vr find v(vref) at=399u"], {n: f"tran1.{n}" for n in ("f100", "frx", "vr")},
          params={"rtrim": 0})

    write(sim, "bias-gen-eq", "Bias generator loop equilibria: vfb forced from 0 to 2 V, the current the forcing source takes (issue #65).",
          bias_bench("bias_gen_eq -- vfb forced; every zero of i(vf) is an equilibrium", supply, "Vm mode10 0 0",
                     ["Vf xb.vfb 0 1.2"]),
          subckts, ["dc Vf 0 2.0 0.005", "wrdata eq.txt i(vf)", "meas dc i0 find i(vf) at=0"], {"i0": "dc1.i0"}, params={"rtrim": 0})


# ---------------------------------------------------------------------------
# TX and RX benches with the real generator
# ---------------------------------------------------------------------------

def tx_benches(sim: Path) -> None:
    """The issue #48 benches, the two ideal reference sources replaced."""
    tx = load("bias_tx_gen", SIM / "tx-line-driver" / "gen_benches.py")
    ideal_header = tx.header

    def header(name: str, what: str) -> list[str]:
        lines = [x for x in ideal_header(name, what) if not x.startswith(("Biref", "* The reference currents are IDEAL", "* scope (issue #48)",
                                                                           "* mode10 is a logic", "* its level", "* 3.3x"))]
        at = lines.index("Vvss vss 0 0") + 1
        return lines[:at] + [*GENERATOR, "Vbvdd bvdd 0 {vdd_val}",
                             "Xbias bvdd 0 vref mode10 bias100 bias10 irx " + " ".join(rtrim_sources()[1]) + " bias_gen",
                             "Vi100 bias100 iref100 0", "Vi10 bias10 iref10 0",
                             "* the generator's receive output into a diode-like load (no RX in this bench)",
                             "Vrx irx 0 0.75", "* the reference trim's bits from the harness parameter rtrim (issue #155)",
                             *rtrim_sources()[0]] + lines[at:]

    captured = []

    def capture(exp, name, what, lines, analyses, measure, checks, params):
        captured.append((exp, what, [x for x in lines if x != "let_mdi_placeholder"], analyses, measure, checks, {**(params or {}), "rtrim": 0}))

    tx.header, tx.write = header, capture
    tx.main(real_bias=True)
    short = {"tx-driver-trim": "bias-tx-trim", "tx-driver-mlt3": "bias-tx-mlt3", "tx-driver-10baset": "bias-tx-10baset"}
    for exp, what, lines, analyses, measure, checks, params in captured:
        write(sim, short[exp], what + " With the real bias generator (issue #65).", lines,
              [*tx.MODELS, BANDGAP, BIAS, TXDUT], analyses, measure, params, checks)


def rx_fragments() -> dict[str, tuple]:
    """The dc-ac and terminal benches as sim/rx-front-end/gen_benches.py writes them."""
    rx = load("bias_rx_gen", SIM / "rx-front-end" / "gen_benches.py")
    ac_lines, ac_analyses, ac_measure, ac_params = rx.fragment()
    t_lines, t_analyses, t_measure, _, t_params = rx.terminal_fragment()
    # These decks do not reduce the device currents that bench saves, so they
    # keep the default save list and the identity their archived runs name.
    t_analyses = [line for line in t_analyses if not line.startswith("save ")]
    return {"ac": (ac_lines, ac_analyses, ac_measure, ac_params), "term": (t_lines, t_analyses, t_measure, t_params)}


def rx_benches(sim: Path) -> None:
    for kind, (lines, analyses, measure, params) in rx_fragments().items():
        measure = dict(measure)
        if kind == "ac":
            analyses = list(analyses)
            measure.update({"i_tail_fol": "@m.xd00.xmtfp.m0[id]", "i_tail_eq": "@m.xd00.xmteq.m0[id]",
                            "i_tail_slicer": "@m.xd00.xslp.xmtsp.m0[id]"})
        else:
            analyses = [*analyses, "meas tran st_min min v(xd00.st)", "meas tran st_max max v(xd00.st)",
                        "meas tran rxp_min min v(rxp)"]
            measure = {"st_min": "st_min", "st_max": "st_max", "rxp_min": "rxp_min"}
            params = dict(params, mode10="0")
        # real: one generator per DUT instance (each instance has one ibias port)
        real = [x for x in lines if not x.startswith("Iib_")]
        tags = [x.split()[0][4:] for x in lines if x.startswith("Iib_")]
        real += [*GENERATOR, "Vbvdd bvdd 0 {vdd_val}", "Vm mode10bias 0 0"]
        real += [f"Xbias_{t} bvdd 0 vref mode10bias i100_{t} i10_{t} ibias_{t} " + " ".join(rtrim_sources(f"_{t}")[1]) + " bias_gen" for t in tags]
        real += [line for t in tags for line in rtrim_sources(f"_{t}")[0]]
        real += [f"Vl100_{t} i100_{t} 0 1.4" for t in tags]
        write(sim, f"bias-rx-{kind}", f"RX {kind} bench with the real bias generator on every instance's ibias (issue #65).",
              real, [BANDGAP, BIAS, RXDUT] if kind == "ac" else
              ["../../models/transformer_ct.spice", "../../models/ref_network.spice", "../../models/thevenin_launch.spice", BANDGAP, BIAS, RXDUT],
              analyses, measure, {**params, "rtrim": 0})
        ideal = [re.sub(r" ibias_\w+ eth_rx_fe$", " eth_rx_fe", x) for x in lines if not x.startswith("Iib_")]
        ideal_measure = {k: v for k, v in measure.items() if not k.startswith("i_tail")}
        write(sim, f"bias-rx-{kind}-ideal", f"RX {kind} bench against the frozen netlist with ideal tail sources (issue #65 comparison).",
              ideal, [RXIDEAL] if kind == "ac" else
              ["../../models/transformer_ct.spice", "../../models/ref_network.spice", "../../models/thevenin_launch.spice", RXIDEAL],
              analyses, ideal_measure, params)


def generate_all(sim: Path = SIM) -> None:
    generator_benches(sim)
    tx_benches(sim)
    rx_benches(sim)


if __name__ == "__main__":
    generate_all()
