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

Ideal elements, stated in every record taken with this bench: the DUT's bias
currents (current sources inside the subcircuit) and the threshold reference
(vrefp / vrefn, two ideal voltages from this fragment). The bias generator
is out of scope.
"""

from __future__ import annotations

import json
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
        "* IDEAL elements, placeholders for the bias generator (out of scope): the DUT's",
        "* current sources (followers 100 uA each, equalizer tail 200 uA, slicer tails",
        "* 100 uA each) and the threshold reference vrefp / vrefn of this fragment.",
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
        lines.append(f"Xd{tag} rxp rxn avdd vss vrefp vrefn b0_{tag} b1_{tag} eqp{tag} eqn{tag} sp{tag} sn{tag} eth_rx_fe")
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
    d = SIM / EXPERIMENT / "testbench" if directory is None else directory
    d.mkdir(parents=True, exist_ok=True)
    (d / FRAGMENT).write_text("\n".join(lines) + "\n")
    manifest = {
        "name": FRAGMENT[:-6],
        "description": "100BASE-TX receive front end at one PVT point: operating point, equalizer AC response for every boost code, and the two slicer thresholds (issue #49; DR-0001 D9).",
        "claim": "None. Schematic-level characterization of design/netlist/eth_rx_fe.spice (klt netlist export of design/eth_rx_fe.sch) at tt / 27 C / 3.30 V. Scores no spec row (spec section 2.3); row 17 (100BASE-TX RX cable reach and BER) is not claimed.",
        "netlist": FRAGMENT,
        "subckts": [DUT],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0,
        "temperatures_c": [27],
        "corners": ["tt"],
        "params": params,
        "analyses": analyses,
        "options": [],
        "measure": measure,
        "checks": {},
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": "simulated: ngspice, schematic netlist, ideal bias currents and an ideal threshold reference (bias generator out of scope)",
            "extra": {
                "dut": "design/netlist/eth_rx_fe.spice",
                "ideal_bias": "IDEAL current sources inside the DUT: IFP and IFN 100 uA (followers), IEQ 200 uA (equalizer tail), ISP and IRP 100 uA per slicer pair",
                "ideal_reference": f"vrefp = {VREF_P} V and vrefn = {VREF_N} V from the bench (120 mV around the equalizer output common mode)",
                "boost_codes": "b1 b0 of instances 00, 01, 10, 11: flat, RZA branch, RZB branch, both",
                "channel_loss_db": "section 4.4, 100 m Cat 5: 1.9 dB at 1 MHz, 11.0 dB at 31.25 MHz, 16.0 dB at 62.5 MHz; loss differences against 1 MHz: 9.1 and 14.1 dB",
            },
            "notes": ["Schematic evidence (spec section 2.3): no extraction, no mismatch, one PVT point (tt / 27 C / 3.30 V).",
                      "The 45-point grid, the transient eye and sequence benches and the terminal-voltage checks are issue #55.",
                      "The adaptation loop, signal detect, the 10BASE-T receiver, noise and the BER estimate are out of scope.",
                      "shortfall = channel loss difference - boost over the flat setting; positive means the setting boosts less than the channel removes."],
        },
    }
    (d / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return d


if __name__ == "__main__":
    generate()
