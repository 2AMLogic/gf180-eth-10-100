#!/usr/bin/env python3
"""Author the receive front end bench (issue #49): the experiment directory
under sim/ that drives design/netlist/eth_rx_fe.spice and records, at one
PVT point, its DC operating point, the equalizer's AC response for every
boost setting, and the two slicer thresholds.

  sim/rx-fe-dc-ac/   four instances of the DUT, one per boost code b1 b0,
                     beside a fifth share of the same sources; op, ac, dc

Everything is generated, never edited by hand; run from the repository
root:

    python3 sim/rx-front-end/gen_benches.py

The harness composes one deck per PVT point from these (sim/harness/runner.py
compose_deck) and `python3 -m harness.cli run rx-fe-dc-ac --corners tt
--subset-reason "..."` records it. The DUT netlist is a shared subcircuit.

What the one deck holds, in this order:

  op   the operating point of every code (the four instances differ only in
       their switch gates, which carry no DC current, so the op point is the
       same for all; the measurements read instance 00)
  ac   1 V differential at the pins about the rail common mode, 50 kHz to
       200 MHz on a 50 kHz grid, so 1, 5, 10, 20, 31.25, 62.5, 100 and 200
       MHz are grid points and `meas ... find ... at=` reads them exactly
  dc   the differential pin voltage from -0.5 V to +0.5 V about the same
       common mode (two vcvs keep the common mode fixed), for the thresholds
  op   again, so the operating-point vectors are current when the harness
       evaluates the manifest's `measure` expressions

The AC gain is v(eqp) - v(eqn) of each instance per volt of differential
stimulus. Derived measurements in the same record put each setting next to
the channel: the tilt 31.25 MHz against 1 MHz, the boost over the flat
setting's own tilt, the section 4.4 channel loss at the three frequencies,
and the shortfall of each setting against the 9.1 dB (31.25 MHz) and 14.1 dB
(62.5 MHz) loss differences.

Ideal elements, stated in every record taken with this bench: the 50 uA bias
input of each instance (``ibias``; the DUT's tails are transistor mirrors of
it, issue #65) and the threshold reference (vrefp / vrefn, two ideal voltages
from this fragment). The bias generator itself (design/bias_gen.sch) is
characterized by sim/bias-gen/ and is not part of these benches.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
EXPERIMENT = "rx-fe-dc-ac"
DUT = "../../../design/netlist/eth_rx_fe.spice"
FRAGMENT = "rx_fe_dc_ac.spice"

#: The boost codes of the four DUT instances, as (b1, b0): 00 flat, 01 the
#: RZA branch, 10 the RZB branch, 11 both. The instance and its nodes carry
#: the two bits: Xd01 drives eqp01 / eqn01 / sp01 / sn01.
CODES = (("00", 0, 0), ("01", 0, 1), ("10", 1, 0), ("11", 1, 1))

#: Threshold reference: 120 mV around the equalizer's output common mode
#: (avdd - 100 uA x 13.6 kohm = 1.94 V at nominal). An ideal voltage pair.
VREF_P, VREF_N = "2.0", "1.88"

#: Section 4.4 channel, 100 m Cat 5: alpha(f) = 1.84 sqrt(f) + 0.023 f dB
#: with f in MHz. The spec quotes 1.9, 11.0 and 16.0 dB at 1, 31.25 and
#: 62.5 MHz; the loss differences against 1 MHz are 9.1 and 14.1 dB.
#: (measurement suffix, grid frequency) of the eight frequencies read off
#: the sweep. 50 kHz steps put all of them on the grid.
FREQS = (("1mhz", "1meg"), ("5mhz", "5meg"), ("10mhz", "10meg"), ("20mhz", "20meg"), ("31m25mhz", "31.25meg"),
         ("62m5mhz", "62.5meg"), ("100mhz", "100meg"), ("200mhz", "200meg"))
SPEC_FREQS = ("1mhz", "31m25mhz", "62m5mhz")
CHANNEL_DB = {"1mhz": "1.84*sqrt(1)+0.023*1", "31m25mhz": "1.84*sqrt(31.25)+0.023*31.25",
              "62m5mhz": "1.84*sqrt(62.5)+0.023*62.5"}
#: The channel's loss difference against 1 MHz, dB (spec section 4.4).
LOSS_DIFF_DB = {"31m25mhz": "9.1", "62m5mhz": "14.1"}


#: The DUT's bias input current: the bias generator's ``irx`` output.
I_BIAS = "50u"


def db(x: str) -> str:
    return f"20*log10({x})"


def level(bit: int) -> str:
    """A boost gate's voltage: the rail for a set bit, ground for a clear one."""
    return "{vdd_val}" if bit else "0"


def fragment() -> tuple[list[str], list[str], dict[str, str], dict[str, str]]:
    """The netlist fragment lines, the analyses, and the measurements."""
    lines = [
        f"* {FRAGMENT[:-6]} -- the 100BASE-TX receive front end: op, equalizer AC per boost code, slicer thresholds",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control",
        "* block and .end. Harness parameters: vdd_val, vdd_nom, temp_c.",
        "* Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row.",
        "* IDEAL elements: 50 uA into each instance's ibias port (standing for the bias generator,",
        "* which these benches leave out; the DUT's tails mirror it) and the threshold reference",
        "* vrefp / vrefn of this fragment.",
        "Vavdd avdd 0 {vdd_val}",
        "Vvss vss 0 0",
        "* The pins sit at the rail common mode. Vd carries the differential: the vcvs pair",
        "* puts +v(vd)/2 on rxp and -v(vd)/2 on rxn about cm, so the common mode stays at",
        "* cm. Vd has ac magnitude 1, so each gain below is per volt of differential input;",
        "* the dc analysis sweeps it for the thresholds.",
        "Vcm cm 0 {vdd_val}",
        "Vd vd 0 0 ac 1",
        "Ep rxp cm vd 0 0.5",
        "En rxn cm vd 0 -0.5",
        "Vvrefp vrefp 0 {vrefp}",
        "Vvrefn vrefn 0 {vrefn}",
    ]
    for tag, b1, b0 in CODES:
        lines.append(f"Vb1_{tag} b1_{tag} 0 {level(b1)}")
        lines.append(f"Vb0_{tag} b0_{tag} 0 {level(b0)}")
        lines.append(f"Iib_{tag} avdd ibias_{tag} {I_BIAS}")
        lines.append(f"Xd{tag} rxp rxn avdd vss vrefp vrefn b0_{tag} b1_{tag} eqp{tag} eqn{tag} sp{tag} sn{tag} ibias_{tag} eth_rx_fe")
    analyses = ["op", "ac lin 4000 50k 200meg"]
    for tag, _, _ in CODES:
        analyses.append(f"let g{tag} = mag(v(eqp{tag})-v(eqn{tag}))")
        for name, freq in FREQS:
            analyses.append(f"meas ac g{tag}_{name} find g{tag} at={freq}")
    analyses += ["dc Vd -0.5 0.5 0.001", "let deq = v(eqp00)-v(eqn00)",
                 "meas dc th_sp_in_v WHEN v(sp00)=1.65 RISE=1",
                 "meas dc th_sn_in_v WHEN v(sn00)=1.65 FALL=1",
                 "meas dc eq_at_th_sp_v FIND deq WHEN v(sp00)=1.65 RISE=1",
                 "meas dc eq_at_th_sn_v FIND deq WHEN v(sn00)=1.65 FALL=1",
                 "meas dc sp_high_v MAX v(sp00) FROM=-0.5 TO=0.5",
                 "meas dc sp_low_v MIN v(sp00) FROM=-0.5 TO=0.5",
                 "meas dc sn_high_v MAX v(sn00) FROM=-0.5 TO=0.5",
                 "meas dc sn_low_v MIN v(sn00) FROM=-0.5 TO=0.5",
                 "meas dc eq_p3 FIND deq AT=0.3",
                 "meas dc eq_m3 FIND deq AT=-0.3",
                 "meas dc eq_cm FIND v(eqp00) AT=0",
                 "op"]
    measure: dict[str, str] = {}
    for tag, _, _ in CODES:
        for name, _ in FREQS:
            measure[f"g{tag}_{name}"] = f"ac1.g{tag}_{name}"
        for f in SPEC_FREQS:
            measure[f"gain{tag}_{f}_db"] = db(f"ac1.g{tag}_{f}")
    for tag, _, _ in CODES:
        for f in ("31m25mhz", "62m5mhz"):
            measure[f"tilt{tag}_{f}_db"] = db(f"ac1.g{tag}_{f}/ac1.g{tag}_1mhz")
    def boost(tag: str, f: str) -> str:
        tilt = f"{db(f'ac1.g{tag}_{f}/ac1.g{tag}_1mhz')} - {db(f'ac1.g00_{f}/ac1.g00_1mhz')}"
        return f"({tilt})"

    for tag, _, _ in CODES[1:]:
        for f in ("31m25mhz", "62m5mhz"):
            measure[f"boost{tag}_{f}_db"] = boost(tag, f)
            measure[f"shortfall{tag}_{f}_db"] = f"{LOSS_DIFF_DB[f]} - {boost(tag, f)}"
    for f in SPEC_FREQS:
        measure[f"chloss_{f}_db"] = CHANNEL_DB[f]
    measure.update({
        "th_sp_in_v": "dc1.th_sp_in_v",
        "th_sn_in_v": "dc1.th_sn_in_v",
        "eq_at_th_sp_v": "dc1.eq_at_th_sp_v",
        "eq_at_th_sn_v": "dc1.eq_at_th_sn_v",
        "sp_high_v": "dc1.sp_high_v",
        "sp_low_v": "dc1.sp_low_v",
        "sn_high_v": "dc1.sn_high_v",
        "sn_low_v": "dc1.sn_low_v",
        "eq_gain_dc": "(dc1.eq_p3 - dc1.eq_m3)/0.6",
        "eq_out_cm_v": "v(eqp00)",
        "v_fp": "v(xd00.fp)",
        "v_fn": "v(xd00.fn)",
        "v_esp": "v(xd00.esp)",
        "v_st": "v(xd00.st)",
        "v_slicer_oa": "v(xd00.xslp.oa)",
        "v_slicer_ob": "v(xd00.xslp.ob)",
        "v_slicer_ns": "v(xd00.xslp.ns)",
        "v_slicer_nr": "v(xd00.xslp.nr)",
        "v_sp": "v(sp00)",
        "v_sn": "v(sn00)",
        "gm_eq": "@m.xd00.xmep.m0[gm]",
        "gm_fol": "@m.xd00.xmfp.m0[gm]",
        "vgs_fol": "@m.xd00.xmfp.m0[vgs]",
        "vgs_eq": "@m.xd00.xmep.m0[vgs]",
    })
    return lines, analyses, measure, {"vrefp": VREF_P, "vrefn": VREF_N}


def generate(directory: Path | None = None) -> Path:
    """Write the manifest and the fragment into ``directory`` (default: the
    experiment's ``testbench/``); returns the directory."""
    lines, analyses, measure, params = fragment()
    return write_experiment(
        EXPERIMENT, lines, analyses, measure, params, grid=False, directory=directory, claim=SINGLE_CLAIM,
        notes=["Schematic evidence (spec section 2.3): no extraction, no mismatch, one PVT point (tt / 27 C / 3.30 V).",
               "The 45-point grid, the transient eye and sequence benches and the terminal-voltage checks are issue #55.",
               "The adaptation loop, signal detect, the 10BASE-T receiver, noise and the BER estimate are out of scope.",
               "shortfall = channel loss difference - boost over the flat setting; positive means the setting boosts less than the channel removes."],
        extra={"ideal_reference": f"vrefp = {VREF_P} V and vrefn = {VREF_N} V from the bench (120 mV around the equalizer output common mode)",
               "boost_codes": "b1 b0 of instances 00, 01, 10, 11: flat, RZA branch, RZB branch, both",
               "channel_loss_db": "section 4.4, 100 m Cat 5: 1.9 dB at 1 MHz, 11.0 dB at 31.25 MHz, 16.0 dB at 62.5 MHz; loss differences against 1 MHz: 9.1 and 14.1 dB"})


def write_experiment(experiment: str, lines: list[str], analyses: list[str], measure: dict[str, str],
                     params: dict[str, str], *, grid: bool, directory: Path | None = None,
                     description: str = "", subckts: tuple[str, ...] = (DUT,), options: list[str] | None = None,
                     checks: dict | None = None, extra: dict | None = None, notes: list[str] | None = None,
                     data_provenance: str = "", claim: str = "", fragment: str = FRAGMENT) -> Path:
    """Write one experiment's manifest and fragment; the single-point and the
    45-point AC manifests share everything but their axes."""
    d = SIM / experiment / "testbench" if directory is None else directory
    d.mkdir(parents=True, exist_ok=True)
    (d / fragment).write_text("\n".join(lines) + "\n")
    manifest = {
        "name": fragment[:-6],
        "description": description or "100BASE-TX receive front end at one PVT point: operating point, equalizer AC response for every boost code, and the two slicer thresholds (issue #49; DR-0001 D9).",
        "claim": claim or CLAIM,
        "netlist": fragment,
        "subckts": list(subckts),
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1 if grid else 0,
        "temperatures_c": [-40, 27, 125] if grid else [27],
        "corners": ["mos"] if grid else ["tt"],
        "params": params,
        "analyses": analyses,
        "options": options or [],
        "measure": measure,
        "checks": checks or {},
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": data_provenance or DATA_PROVENANCE,
            "extra": {"dut": "design/netlist/eth_rx_fe.spice", "ideal_bias": IDEAL_BIAS, **(extra or {})},
            "notes": list(notes or NOTES),
        },
    }
    (d / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return d


# ---------------------------------------------------------------------------
# Issue #55: the 45-point AC grid, the transient channel bench, the terminal bench
# ---------------------------------------------------------------------------

sys.path.insert(0, str(SIM))
from measure import rx_pattern as pat  # noqa: E402

AC_GRID = "rx-fe-ac-grid"
CHAN = "rx-fe-chan"
DIRECT = "rx-fe-direct"
TERMINAL = "rx-fe-terminal"
MODELS = ("../../models/transformer_ct.spice", "../../models/ref_network.spice",
          "../../models/thevenin_launch.spice", "../../models/channel_cat5.spice")
SINGLE_CLAIM = ("None. Schematic-level characterization of design/netlist/eth_rx_fe.spice (klt netlist export of "
                "design/eth_rx_fe.sch) at tt / 27 C / 3.30 V. Scores no spec row (spec section 2.3); row 17 "
                "(100BASE-TX RX cable reach and BER) is not claimed.")
CLAIM = ("None. Schematic-level characterization of design/netlist/eth_rx_fe.spice (klt netlist export of "
         "design/eth_rx_fe.sch). Scores no spec row (spec section 2.3); row 17 (100BASE-TX RX cable reach "
         "and BER) is not claimed.")
DATA_PROVENANCE = "simulated: ngspice, schematic netlist, ideal bias input currents and an ideal threshold reference (bias generator left out)"
IDEAL_BIAS = "IDEAL 50 uA current source into each DUT instance's ibias port; the DUT mirrors it into its tails (followers 2x, equalizer tail 4x, each slicer pair 2x)"
NOTES = ["Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row, and row 17 is not claimed.",
         "The adaptation loop, signal detect, the 10BASE-T receiver, noise and the BER estimate are out of scope."]
#: The threshold reference of the transient benches: each instance's vrefp /
#: vrefn is an IDEAL voltage pair centred on that instance's own equalizer
#: output common mode, +/- VTH (120 mV across, the #49 bench's reference).
VTH = "0.06"
#: The channel's propagation delay (spec section 4.4), used only to place
#: the kept output window after the latency.
CHANNEL_DELAY_NS = 535.0
CODES = (("00", 0, 0), ("01", 0, 1), ("10", 1, 0), ("11", 1, 1))
#: The sabotaged instance (negative control): its reference pair is swapped,
#: so each threshold sits on the far side of the zero level from its own level.
SABOTAGE = "x"
IDEAL_REFERENCE_TRACKING = (f"IDEAL reference tracking: every instance's vrefp / vrefn is an ideal voltage pair "
                            f"centred on that instance's own equalizer output common mode, +/- {VTH} V "
                            f"(120 mV across, the #49 bench's reference); the bias generator and the threshold "
                            f"generator are out of scope")


def instances(sab_bits: tuple[int, int]) -> list[str]:
    """The DUT instances: the four boost codes and the sabotaged one, each with
    its own tracking reference pair."""
    out = ["* Five instances of the front end share the pins and the bias: the four boost codes and one",
           "* negative control. Each instance's vrefp / vrefn is an IDEAL pair centred on that instance's",
           f"* own equalizer output common mode at +/- {VTH} V (the reference the #49 bench used at tt).",
           "* Instance x is the control: its reference pair is swapped, so sp fires while v(eqp) - v(eqn) is",
           "* below +120 mV and sn while it is above -120 mV: each threshold sits on the wrong side of the",
           "* zero level, and a sequence comparison against it must fail."]
    for tag, b1, b0 in CODES:
        out += [f"Vb1_{tag} b1_{tag} 0 {b1}", f"Vb0_{tag} b0_{tag} 0 {b0}",
                f"Brefp_{tag} vrefp_{tag} 0 V='0.5*(v(eqp{tag})+v(eqn{tag}))+{VTH}'",
                f"Brefn_{tag} vrefn_{tag} 0 V='0.5*(v(eqp{tag})+v(eqn{tag}))-{VTH}'",
                f"Iib_{tag} avdd ibias_{tag} {I_BIAS}",
                f"Xd{tag} rxp rxn avdd vss vrefp_{tag} vrefn_{tag} b0_{tag} b1_{tag} eqp{tag} eqn{tag} sp{tag} sn{tag} ibias_{tag} eth_rx_fe"]
    tag = SABOTAGE
    out += [f"Vb1_{tag} b1_{tag} 0 {{sab_b1}}", f"Vb0_{tag} b0_{tag} 0 {{sab_b0}}",
            f"Brefp_{tag} vrefp_{tag} 0 V='0.5*(v(eqp{tag})+v(eqn{tag}))-{VTH}'",
            f"Brefn_{tag} vrefn_{tag} 0 V='0.5*(v(eqp{tag})+v(eqn{tag}))+{VTH}'",
            f"Iib_{tag} avdd ibias_{tag} {I_BIAS}",
                f"Xd{tag} rxp rxn avdd vss vrefp_{tag} vrefn_{tag} b0_{tag} b1_{tag} eqp{tag} eqn{tag} sp{tag} sn{tag} ibias_{tag} eth_rx_fe"]
    return out


def transient_analyses(tstart: float, tstop: float, with_channel: bool = True) -> tuple[list[str], dict[str, str]]:
    """The control-block lines after the transient and the scalar measurements.

    Output is kept on a 1 ns grid from ``tstart`` (``set interp``) and the
    nine vectors the grader needs come home as ``eye.txt``: per instance the
    slicer pair summed (sp + 3 sn) and, for the four codes, the differential
    slicer input v(eqp) - v(eqn).
    """
    analyses = ["set interp", f"tran 1n {tstop:g}n {tstart:g}n"]
    for tag, _, _ in CODES:
        analyses.append(f"let vd{tag} = v(eqp{tag})-v(eqn{tag})")
    tags = [tag for tag, _, _ in CODES] + [SABOTAGE]
    for tag in tags:
        analyses.append(f"let d{tag} = v(sp{tag}) + 3*v(sn{tag})")
    analyses.append("wrdata eye.txt " + " ".join(f"d{tag}" for tag in tags)
                    + " " + " ".join(f"vd{tag}" for tag, _, _ in CODES))
    measure = {"mdi_max": "vecmax(v(mdi))", "mdi_min": "vecmin(v(mdi))"} if with_channel else {}
    measure.update({"vpin_p_max": "vecmax(v(rxp))", "vpin_p_min": "vecmin(v(rxp))",
                    "vpin_n_max": "vecmax(v(rxn))", "vpin_n_min": "vecmin(v(rxn))",
                    "eq_cm00": "mean(v(eqp00))", "fp_max": "vecmax(v(xd00.fp))", "fp_min": "vecmin(v(xd00.fp))",
               "st_max": "vecmax(v(xd00.st))", "st_min": "vecmin(v(xd00.st))",
               "sp_high_v": "vecmax(v(sp00))", "sp_low_v": "vecmin(v(sp00))",
                    "sn_high_v": "vecmax(v(sn00))", "sn_low_v": "vecmin(v(sn00))"})
    return analyses, measure


def launch_front(with_channel: bool, name: str) -> list[str]:
    """The netlist up to the pins: the launch, the channel (or a direct
    connection), the DUT's RX transformer and termination."""
    levels = pat.scrambled_mlt3(pat.LAUNCHED_BITS)
    points = pat.trapezoid(levels, pat.UI_NS, pat.EDGE_NS, pat.T0_NS)
    route = "through the section 4.4 channel ({len_m} m of Cat 5) and " if with_channel else "with no channel (0 m) into "
    lines = [
        f"* {name} -- scrambled MLT-3 {route}the DUT's RX magnetics (issue #55)",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control block and .end.",
        "* Harness parameters: vdd_val, vdd_nom, temp_c. Bench parameters: amp (loaded launch peak, V)"
        + (", len_m (channel length)." if with_channel else "."),
        "* Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row; row 17 is not claimed.",
        f"* Stimulus: {pat.LAUNCHED_BITS} bits of scrambled IDLE from the reset state (seed 0x7FF), {pat.UI_NS:g} ns UI,",
        f"* {pat.EDGE_NS:g} ns linear edges ({0.8 * pat.EDGE_NS:g} ns from 10 % to 90 %); the scored copy is bits",
        f"* {pat.SCORED_BITS} to {pat.LAUNCHED_BITS - 1}, so the first {pat.SCORED_BITS} UI "
        f"({pat.SCORED_BITS * pat.UI_NS / 1000:g} us) are the settling time.",
        "Vavdd avdd 0 {vdd_val}",
        "Vvss vss 0 0",
        ".param ap={amp} an={-1*amp}",
        "* The far-end launch (spec section 4.4): a Thevenin source, 100 ohm differential, whose loaded",
        f"* waveform into 100 ohm at the far-end MDI is this PWL: {pat.EDGE_NS:g} ns linear edges.",
    ]
    lines += pat.pwl("Vin", "in 0", points, "ap")
    if with_channel:
        lines += ["Xsrc mdi 0 in 0 eth_mdi_thevenin", "Xch mdi rxl eth_tp_cat5 len_m={len_m}"]
    else:
        lines += ["* No channel: the launch feeds the RX transformer's line side directly (0 m).",
                  "Xsrc rxl 0 in 0 eth_mdi_thevenin"]
    lines += [
        "* Near end: the DUT's RX transformer and its 49.9 ohm pair, center tap at avdd (sections 4.1 and 4.3).",
        "Xrx rxp rxn avdd rxl 0 eth_xfmr_ct",
        "Xterm rxp rxn avdd eth_ct_termination",
    ]
    return lines


def analyses_for(with_channel: bool, tstart: float, tstop: float) -> tuple[list[str], dict[str, str]]:
    return transient_analyses(tstart, tstop, with_channel)


def transient_fragment(with_channel: bool) -> tuple[list[str], dict[str, str]]:
    """The netlist of the full transient bench: the launch, the channel, the
    magnetics and the five instances of the front end in one deck."""
    name = "rx_fe_chan" if with_channel else "rx_fe_direct"
    lines = launch_front(with_channel, name) + [
        "* IDEAL elements: 50 uA into each instance's ibias port (standing for the bias generator, which",
        "* these benches leave out; the DUT's tails mirror it) and the threshold",
        "* reference vrefp / vrefn of every instance (see below)."]
    lines += instances((1, 1) if with_channel else (0, 0))
    params = {"amp": "1.0", "sab_b1": "1" if with_channel else "0", "sab_b0": "1" if with_channel else "0"}
    if with_channel:
        params["len_m"] = "100"
    _, tstop = pat.pattern_window(latency_ns=CHANNEL_DELAY_NS if with_channel else 0.0)
    tstart, _ = pat.pattern_window(latency_ns=CHANNEL_DELAY_NS if with_channel else 0.0)
    return lines, *analyses_for(with_channel, tstart, tstop), params


#: The line bench stands in for the DUT's loading of the pins: the followers'
#: gate capacitance, about 100 fF per pin against the ~50 ohm of the
#: termination and the reflected line impedance.
PIN_LOAD = "100f"
LINE_CHAN = "rx-fe-line-chan"
LINE_DIRECT = "rx-fe-line-direct"
REPLAY = "rx-fe-replay"


def line_fragment(with_channel: bool) -> tuple[list[str], list[str], dict[str, str]]:
    """Stage 1 of the transient benches: the launch, the channel, the
    magnetics and termination with a fixed capacitor where the DUT's gates
    load the pins, and no DUT. Its differential pin voltage, on the 1 ns
    grid over the whole run, is what the replay benches drive the DUT with."""
    name = "rx_fe_line_chan" if with_channel else "rx_fe_line_direct"
    lines = launch_front(with_channel, name) + [
        "* No DUT here. The pins are loaded by a fixed capacitor standing in for the followers' gate",
        f"* capacitance (about {PIN_LOAD} per pin, against the ~50 ohm of the termination in parallel with",
        "* the reflected line impedance); the full benches with the DUT in the deck are the check of that stand-in.",
        f"Cpin_p rxp vss {PIN_LOAD}",
        f"Cpin_n rxn vss {PIN_LOAD}",
    ]
    _, tstop = pat.pattern_window(latency_ns=CHANNEL_DELAY_NS if with_channel else 0.0)
    params = {"amp": "1.0"}
    if with_channel:
        params["len_m"] = "100"
    measure = ({"mdi_max": "vecmax(v(mdi))", "mdi_min": "vecmin(v(mdi))"} if with_channel else {})
    measure.update({"vpin_p_max": "vecmax(v(rxp))", "vpin_p_min": "vecmin(v(rxp))",
                    "vpin_n_max": "vecmax(v(rxn))", "vpin_n_min": "vecmin(v(rxn))"})
    return lines, ["set interp", f"tran 1n {tstop:g}n", "let vdpin = v(rxn)*0+v(rxp)-v(rxn)", "wrdata pin.txt vdpin"], measure, params


def replay_fragment(diff: list[tuple[float, float]], amplitude: float, tstart: float, tstop: float) -> tuple[list[str], list[str], dict[str, str]]:
    """Stage 2: the line bench's differential pin voltage replayed across the
    DUT's pins by one PWL source, the termination keeping the common mode at
    AVDD, and the five instances of the front end. ``diff`` is
    ``(time in ns, volts at amp = 1)`` on the 1 ns grid."""
    name = "rx_fe_replay"
    points = [(t, amplitude * v) for t, v in diff]
    lines = [
        f"* {name} -- the channel-and-magnetics pin waveform replayed into the receive front end (issue #55)",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control block and .end.",
        "* Harness parameters: vdd_val, vdd_nom, temp_c. Bench parameters: len_m (metres, 0 = none),",
        "* amp (loaded launch peak, V), sab_b1 / sab_b0 (the control instance's boost code).",
        "* Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row; row 17 is not claimed.",
        "* Stage 2 of the transient benches: the line bench (rx_fe_line_*) drove the section 4.4 launch through",
        "* the channel and the DUT's RX transformer and termination once -- they are linear and do not depend",
        "* on the PVT point -- and its differential pin voltage on the 1 ns grid is this PWL, scaled by amp.",
        "* The channel's trtol sensitivity was checked at 7 (default): 20 and 50 change the first edge by 14 %",
        "* and 45 %, and 3 or a 0.5 ns maximum step change it by under 0.1 %.",
        "* IDEAL elements: 50 uA into each instance's ibias port (standing for the bias generator, which",
        "* these benches leave out; the DUT's tails mirror it) and the threshold",
        "* reference vrefp / vrefn of every instance (see below).",
        "Vavdd avdd 0 {vdd_val}",
        "Vvss vss 0 0",
        "* The termination keeps the pins' common mode at AVDD; the PWL sets their difference.",
        "Xterm rxp rxn avdd eth_ct_termination",
    ]
    lines += pwl_volts("Vpin", "rxp rxn", points)
    lines += instances((1, 1))
    analyses, measure = transient_analyses(tstart, tstop)
    return lines, analyses, measure, {"len_m": "100", "amp": "1.0", "sab_b1": "1", "sab_b0": "1"}


def pwl_volts(name: str, nodes: str, points: list[tuple[float, float]], per_line: int = 4) -> list[str]:
    """A PWL voltage source from ``(time in ns, volts)`` points."""
    tokens: list[str] = []
    for t, v in points:
        tokens += [f"{t:g}n", f"{v:.6g}"]
    chunks = [" ".join(tokens[i:i + 2 * per_line]) for i in range(0, len(tokens), 2 * per_line)]
    return [f"{name} {nodes} PWL({chunks[0]}"] + [f"+ {chunk}" for chunk in chunks[1:]] + ["+)"]


def write_replay(directory: Path, diff: list[tuple[float, float]], len_m: float, amplitude: float) -> Path:
    """Write a replay experiment's manifest and fragment for one channel
    length and launch level into ``directory`` (the campaign stages it)."""
    latency = CHANNEL_DELAY_NS * len_m / 100.0
    tstart, tstop = pat.pattern_window(latency_ns=latency)
    lines, analyses, measure, params = replay_fragment(diff, amplitude, tstart, tstop)
    params["len_m"] = f"{len_m:g}"
    # The replay's testbench directory is under the campaign's _build/, so its
    # shared subcircuits are named relative to wherever it was put.
    rel = lambda target: os.path.relpath(SIM / target, directory)  # noqa: E731
    subckts = (rel("models/transformer_ct.spice"), rel("models/ref_network.spice"), rel("../design/netlist/eth_rx_fe.spice"))
    return write_experiment(
        REPLAY, lines, analyses, measure, params, grid=True, directory=directory, subckts=subckts,
        fragment=f"rx_fe_replay_l{len_m:g}_a{amplitude:.2f}.spice".replace(".", "p"), options=["klu", "method=gear", "abstol=1e-10"],
        description="100BASE-TX scrambled MLT-3: the channel-and-magnetics pin waveform of the line bench replayed into the receive front end -- the eye at the slicer input and the slicer outputs against the launched sequence (issue #55; DR-0001 D9).",
        data_provenance="simulated: ngspice transient, schematic netlist, ideal bias input currents and an ideal tracking threshold reference (bias generator left out); the pin waveform is the line bench's response of the spec section 4 launch, channel and magnetics at nominal values",
        extra={"ideal_reference": IDEAL_REFERENCE_TRACKING,
               "stimulus": f"{pat.LAUNCHED_BITS} bits of scrambled IDLE from the reset state (seed 0x7FF), {pat.UI_NS:g} ns UI, {pat.EDGE_NS:g} ns linear launch edges; scored: bits {pat.SCORED_BITS} to {pat.LAUNCHED_BITS - 1} (one scrambler period) after {pat.SCORED_BITS} UI of settling",
               "pin_waveform": f"the line bench's v(rxp) - v(rxn) at {len_m:g} m on a 1 ns grid, scaled to a {amplitude:g} V peak launch (the line is linear)",
               "output_grid": "1 ns (set interp) from one UI before the scored window opens at the pins; eye.txt holds sp + 3 sn per instance and v(eqp) - v(eqn) per code",
               "control": "instance x: the reference pair swapped, so each threshold sits on the wrong side of the zero level; its sequence comparison must fail"},
        notes=["'Best phase' is one fixed sampling phase per run (a 1 ns grid, 8 phases per UI) with a constant latency, chosen with the launched sequence known; no CDR is modelled.",
               "The eye is the differential voltage v(eqp) - v(eqn) at the slicer input over the scored UIs; eye height is the smaller opening between adjacent levels at the best phase, normalised to the outer-level amplitude.",
               "The magnetics and termination are at their nominal section 4.1 / 4.3 values; no tolerance sweep."])


def terminal_measurements() -> tuple[dict[str, str], dict]:
    """Signed terminal extrema of the pin-facing followers (MFP / MFN, 6 V
    devices) and of the equalizer pair (MEP / MEN, 3.3 V devices), and the
    D10 limits they are checked against."""
    devices = {
        "mfp": ("rxp", "avdd", "xd00.fp", "6 V follower MFP, gate at RXP"),
        "mfn": ("rxn", "avdd", "xd00.fn", "6 V follower MFN, gate at RXN"),
        "mep": ("xd00.fp", "eqp", "xd00.esp", "3.3 V equalizer device MEP, gate at the P follower's source"),
        "men": ("xd00.fn", "eqn", "xd00.esn", "3.3 V equalizer device MEN, gate at the N follower's source"),
    }
    measure, checks = {}, {}
    for tag, (g, d, s, what) in devices.items():
        gate_limit, drain_limit = (6.0, 6.6) if tag in ("mfp", "mfn") else (3.63, 3.63)
        terms = {"vgs": f"v({g})-v({s})", "vgd": f"v({g})-v({d})", "vgb": f"v({g})-v(vss)",
                 "vds": f"v({d})-v({s})", "vbs": f"v(vss)-v({s})", "vbd": f"v(vss)-v({d})"}
        for term, expr in terms.items():
            measure[f"{term}_{tag}_max"] = f"vecmax({expr})"
            measure[f"{term}_{tag}_min"] = f"vecmin({expr})"
            if term in ("vbs", "vbd"):
                checks[f"{term}_{tag}_max"] = {"max": 0.3, "description": f"{term.upper()} max of {what}: its body junction never forward-biases beyond 0.3 V (DR-0001 D10)"}
                checks[f"{term}_{tag}_min"] = {"min": -drain_limit, "description": f"{term.upper()} min of {what}: reverse body-junction bias within the {drain_limit:g} V drain-bias screen (DR-0001 D10)"}
            else:
                limit = gate_limit if term in ("vgs", "vgd", "vgb") else drain_limit
                rule = (f"|{term.upper()}| <= {limit:g} V (gate-to-node limit, DR-0001 D10)" if term in ("vgs", "vgd", "vgb")
                        else f"|{term.upper()}| <= {limit:g} V (drain-bias limit, DR-0001 D10)")
                checks[f"{term}_{tag}_max"] = {"max": limit, "description": f"{term.upper()} max of {what}: {rule}"}
                checks[f"{term}_{tag}_min"] = {"min": -limit, "description": f"{term.upper()} min of {what}: {rule}"}
    measure.update({"vpin_p_max": "vecmax(v(rxp))", "vpin_p_min": "vecmin(v(rxp))",
                    "vpin_n_max": "vecmax(v(rxn))", "vpin_n_min": "vecmin(v(rxn))",
                    "mdi_max": "vecmax(v(mdi))", "mdi_min": "vecmin(v(mdi))",
                    "i_mfp_max": "vecmax(abs(@m.xd00.xmfp.m0[id]))", "i_mfn_max": "vecmax(abs(@m.xd00.xmfn.m0[id]))",
                    "i_mep_max": "vecmax(abs(@m.xd00.xmep.m0[id]))", "i_men_max": "vecmax(abs(@m.xd00.xmen.m0[id]))"})
    return measure, checks


def terminal_fragment() -> tuple[list[str], list[str], dict[str, str], dict, dict[str, str]]:
    """The spec section 6.6 RX fixture: the far-end source calibrated to
    1.05 V (100BASE-TX MLT-3) or 2.80 V (10BASE-TX Manchester) into 100 ohm,
    an electrically short lossless 100 ohm link (a direct connection) and the
    DUT's RX transformer and 49.9 ohm pair at AVDD."""
    mlt3 = pat.trapezoid(pat.scrambled_mlt3(pat.SCRAMBLER_PERIOD), pat.UI_NS, pat.EDGE_NS, pat.T0_NS)
    manchester = pat.trapezoid(pat.manchester_levels(2), pat.BIT10_NS / 2, pat.EDGE10_NS, pat.T0_10_NS)
    tstop = max(mlt3[-1][0], manchester[-1][0]) + 200
    lines = [
        "* rx_fe_terminal -- spec section 6.6 RX fixture at the maximum launch: signed terminal voltages of the",
        "* pin-facing followers and the equalizer pair (issue #55; DR-0001 D9 and D10)",
        "* Netlist FRAGMENT: the harness supplies models, corners, .temp, the .control block and .end.",
        "* Harness parameters: vdd_val, vdd_nom, temp_c. Bench parameters: mode10 (0: 100BASE-TX, 1: 10BASE-TX),",
        "* code_b1 / code_b0 (the instance's boost code).",
        "* Schematic evidence (spec section 2.3): no extraction, no mismatch; scores no row; row 26 is not claimed.",
        "* IDEAL elements: 50 uA into each instance's ibias port (standing for the bias generator, which",
        "* these benches leave out; the DUT's tails mirror it) and the threshold",
        f"* reference vrefp / vrefn (an IDEAL pair tracking the equalizer output common mode at +/- {VTH} V).",
        "* The section 4.4 far-end source (100 ohm Thevenin, calibrated into 100 ohm) feeds an electrically",
        "* short lossless 100 ohm link -- a direct connection -- into the DUT's RX transformer and 49.9 ohm pair.",
        "* mode10 = 0: 1.05 V peak MLT-3, one 2047-bit scrambler period of scrambled IDLE, 5 ns linear edges.",
        "* mode10 = 1: 2.80 V peak Manchester (FF 00 55 01, twice: both polarities), 10 ns linear edges.",
        "Vavdd avdd 0 {vdd_val}",
        "Vvss vss 0 0",
        ".param ap100={1.05} an100={-1.05} ap10={2.8} an10={-2.8}",
    ]
    lines += pat.pwl("Vpat100", "n100 0", mlt3, "ap100")
    lines += pat.pwl("Vpat10", "n10 0", manchester, "ap10")
    lines += ["Bin in 0 V='(1-mode10)*v(n100)+mode10*v(n10)'",
              "Xsrc mdi 0 in 0 eth_mdi_thevenin",
              "Xrx rxp rxn avdd mdi 0 eth_xfmr_ct",
              "Xterm rxp rxn avdd eth_ct_termination",
              "Vb1 b1 0 {code_b1}",
              "Vb0 b0 0 {code_b0}",
              f"Brefp vrefp 0 V='0.5*(v(eqp)+v(eqn))+{VTH}'",
              f"Brefn vrefn 0 V='0.5*(v(eqp)+v(eqn))-{VTH}'",
              f"Iib_00 avdd ibias_00 {I_BIAS}",
              "Xd00 rxp rxn avdd vss vrefp vrefn b0 b1 eqp eqn sp sn ibias_00 eth_rx_fe"]
    measure, checks = terminal_measurements()
    return lines, [f"tran 0.5n {tstop:g}n"], measure, checks, {"mode10": "0", "code_b1": "1", "code_b0": "1"}


def generate_all(directory: Path | None = None) -> list[Path]:
    """Write every experiment of issue #55 beside the #49 one (``directory``
    / <experiment> / ``testbench``; default: under ``sim/``)."""
    written = []
    here = lambda experiment: None if directory is None else directory / experiment / "testbench"  # noqa: E731
    lines, analyses, measure, params = fragment()
    written.append(write_experiment(
        AC_GRID, lines, analyses, measure, params, grid=True, directory=here(AC_GRID),
        description="100BASE-TX receive front end over the 45-point grid (M45): operating point, equalizer AC response for every boost code and the two slicer thresholds (issue #55; DR-0001 D9).",
        notes=["The 45-point grid of issue #55; the same fragment as rx-fe-dc-ac (issue #49), whose single-corner record is kept.",
               "shortfall = channel loss difference - boost over the flat setting; positive means the setting boosts less than the channel removes."],
        extra={"ideal_reference": f"vrefp = {VREF_P} V and vrefn = {VREF_N} V from the bench (120 mV around the tt / 27 C / 3.30 V output common mode; the thresholds are read from the DC sweep, not from a tracking reference)",
               "boost_codes": "b1 b0 of instances 00, 01, 10, 11: flat, RZA branch, RZB branch, both",
               "channel_loss_db": "section 4.4, 100 m Cat 5: 1.9 dB at 1 MHz, 11.0 dB at 31.25 MHz, 16.0 dB at 62.5 MHz; loss differences against 1 MHz: 9.1 and 14.1 dB"}))
    for with_channel, experiment, latency in ((False, DIRECT, 0.0), (True, CHAN, CHANNEL_DELAY_NS)):
        lines, analyses, measure, params = transient_fragment(with_channel)
        written.append(write_experiment(
            experiment, lines, analyses, measure, params, grid=True, directory=here(experiment),
            subckts=(*MODELS, DUT) if with_channel else (*MODELS[:3], DUT),
            fragment="rx_fe_chan.spice" if with_channel else "rx_fe_direct.spice",
            options=["klu", "method=gear", "abstol=1e-10"],
            description=(f"100BASE-TX scrambled MLT-3 {'through the section 4.4 channel into ' if with_channel else 'with no channel (0 m) into '}"
                         "the DUT's RX magnetics and the receive front end in one simulation: the eye at the slicer input and the slicer outputs against the launched sequence (issue #55; DR-0001 D9). The check of the replay bench."),
            data_provenance="simulated: ngspice transient, schematic netlist, ideal bias input currents and an ideal tracking threshold reference (bias generator left out); the launch, channel and magnetics are the spec section 4 models at nominal values",
            extra={"ideal_reference": IDEAL_REFERENCE_TRACKING,
                   "stimulus": f"{pat.LAUNCHED_BITS} bits of scrambled IDLE from the reset state (seed 0x7FF), {pat.UI_NS:g} ns UI, {pat.EDGE_NS:g} ns linear edges; scored: bits {pat.SCORED_BITS} to {pat.LAUNCHED_BITS - 1} (one scrambler period) after {pat.SCORED_BITS} UI of settling",
                   "output_grid": "1 ns (set interp) from one UI before the scored window opens at the pins; eye.txt holds sp + 3 sn per instance and v(eqp) - v(eqn) per code",
                   "control": "instance x: the reference pair swapped, so each threshold sits on the wrong side of the zero level; its sequence comparison must fail",
                   "launch": "the section 4.4 Thevenin source; amp is the loaded launch peak at the far-end MDI; mdi_max / mdi_min record what the deck realized"},
            notes=["'Best phase' is one fixed sampling phase per run (a 1 ns grid, 8 phases per UI) with a constant latency, chosen with the launched sequence known; no CDR is modelled.",
                   "The eye is the differential voltage v(eqp) - v(eqn) at the slicer input over the scored UIs; eye height is the smaller opening between adjacent levels at the best phase, normalised to the outer-level amplitude.",
                   "The magnetics and termination are at their nominal section 4.1 / 4.3 values; no tolerance sweep."]))
    for with_channel, experiment in ((False, LINE_DIRECT), (True, LINE_CHAN)):
        lines, analyses, measure, params = line_fragment(with_channel)
        written.append(write_experiment(
            experiment, lines, analyses, measure, params, grid=True, directory=here(experiment),
            subckts=MODELS[:4] if with_channel else MODELS[:3],
            fragment="rx_fe_line_chan.spice" if with_channel else "rx_fe_line_direct.spice",
            options=["klu", "method=gear", "abstol=1e-10"],
            description="Stage 1 of the transient benches: the section 4.4 launch through " + ("the channel and " if with_channel else "") + "the DUT's RX magnetics with a fixed capacitor for the DUT's gate loading; records the differential pin voltage the replay benches drive (issue #55).",
            data_provenance="simulated: ngspice transient of the spec section 4 launch, channel and magnetics at nominal values; no DUT",
            extra={"pin_load": f"a fixed {PIN_LOAD} capacitor per pin stands in for the followers' gate capacitance; the full benches with the DUT in the deck check it"},
            notes=[*NOTES, "The output pin.txt is the differential pin voltage v(rxp) - v(rxn) on a 1 ns grid over the whole run at a 1.00 V peak launch."]))
    lines, analyses, measure, checks, params = terminal_fragment()
    written.append(write_experiment(
        TERMINAL, lines, analyses, measure, params, grid=True, checks=checks, fragment="rx_fe_terminal.spice",
        directory=here(TERMINAL), subckts=(*MODELS[:3], DUT),
        options=["klu", "method=gear", "abstol=1e-10"],
        description="Spec section 6.6 RX fixture at the maximum launch: signed terminal voltages of the receive front end's pin-facing followers and equalizer pair (issue #55; DR-0001 D9 and D10).",
        data_provenance="simulated: ngspice transient, schematic netlist, ideal bias input currents and an ideal tracking threshold reference (bias generator left out); the launch and magnetics are the spec section 4 models at nominal values",
        extra={"ideal_reference": IDEAL_REFERENCE_TRACKING,
               "fixture": "the section 4.4 far-end source into an electrically short lossless 100 ohm link (a direct connection), the DUT's RX transformer and 49.9 ohm pair at AVDD",
               "limits": "DR-0001 D10: |gate-to-node| <= 6.0 V and |VDS| <= 6.6 V for the 6 V followers, 3.63 V for the 3.3 V pair; no body junction forward-biased beyond 0.3 V"},
        notes=["Row 26 is not claimed: this is the RX maximum-launch case at one supply (3.63 V), not the M81 fixture matrix of section 6.6, and junction currents are not tabulated.",
               "The AC asks for the terminal voltages at 3.63 V; the record runs every MOS corner and temperature at that supply."]))
    return written


if __name__ == "__main__":
    generate()
    generate_all()
