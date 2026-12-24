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
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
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

#: (level, UIs) -- MLT-3 runs with holds of 3 to 5 UI for the row 9 sampling
#: rule (third UI of a hold of at least three UI) and 1-2 UI short levels.
MLT3_RUNS = [(0, 4), (1, 4), (0, 1), (-1, 3), (0, 2), (1, 1), (0, 1), (-1, 1), (0, 3), (1, 5),
             (0, 1), (-1, 4), (0, 2), (1, 2), (0, 1), (-1, 3), (0, 3), (1, 3), (0, 1), (-1, 1),
             (0, 2), (1, 4), (0, 1), (-1, 2)]
UI = 8.0
T_EN = 200.0
T_PATTERN = 240.0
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


def manchester_levels() -> list[tuple[float, float]]:
    out = []
    t = T_PATTERN
    for byte in MANCHESTER_BYTES:
        for k in range(7, -1, -1):
            bit = (byte >> k) & 1
            out.append((1.0 if bit else -1.0, t))
            out.append((-1.0 if bit else 1.0, t + HALF))
            t += 2 * HALF
    return out


def terminal(mode: str, pol: str) -> dict[str, str]:
    """Signed terminal voltages of one polarity's offset sink (its drain is the
    pin, its gate the mode's polarity gate node; source and bulk are vss)."""
    g, d = f"xdut.vg{pol}{mode}", f"tx{pol}"
    return {
        f"vgs{mode}{pol}_max": f"vecmax(v({g}))",
        f"vgd{mode}{pol}_max": f"vecmax(v({g})-v({d}))",
        f"vgd{mode}{pol}_min": f"vecmin(v({g})-v({d}))",
        f"vds{mode}{pol}_max": f"vecmax(v({d}))",
        f"vds{mode}{pol}_min": f"vecmin(v({d}))",
        f"vbs{mode}{pol}_min": f"vecmin(v(xdut.vss))",
    }


def term_checks(mode: str, pol: str) -> dict:
    d = f"the {mode}-mode {pol} sink (a 6 V device at the pin)"
    return {
        f"vgs{mode}{pol}_max": {"max": 6.0, "description": f"VGS max of {d}: |gate-to-node| <= 6.0 V (DR-0001 D10, DRM 14.1.4.2)"},
        f"vgd{mode}{pol}_max": {"max": 6.0, "description": f"VGD max of {d}: |gate-to-node| <= 6.0 V (DR-0001 D10)"},
        f"vgd{mode}{pol}_min": {"min": -6.0, "description": f"VGD min of {d}: |gate-to-node| <= 6.0 V (DR-0001 D10)"},
        f"vds{mode}{pol}_max": {"max": 6.6, "description": f"VDS max of {d}: |VDS| <= 6.6 V drain-bias screen (DR-0001 D10)"},
        f"vds{mode}{pol}_min": {"min": -0.3, "description": f"VDS min of {d}: the drain never forward-biases its body junction"},
        f"vbs{mode}{pol}_min": {"min": -0.3, "description": f"source-body bias of {d} (source and body at vss)"},
    }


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


def main() -> None:
    # ---- 100BASE-TX MLT-3 --------------------------------------------------
    segs_p, segs_n = [], []
    t = T_PATTERN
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
        "* TX disabled for the first 200 ns (en low, both trim words committed), then an",
        "* MLT-3 pattern of 24 runs: holds of 3 to 5 UI for the row 9 sampling rule and",
        "* short levels of 1 to 2 UI for the edge tests. First emission: the first run.",
        "Vmode mode10 0 0",
        f"Ven en 0 PWL(0 0 {T_EN:g}n 0 {T_EN + 1:g}n {{vdd_val}})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
    ]
    lines += bit_sources("100", "code100") + bit_sources("10", "code10")
    measure = {"mdi_dis_pos": "dis_pos", "mdi_dis_neg": "dis_neg",
               "vpin_p_max": "vecmax(v(txp))", "vpin_p_min": "vecmin(v(txp))",
               "vpin_n_max": "vecmax(v(txn))", "vpin_n_min": "vecmin(v(txn))",
               "vclamp_max": "vecmax(v(xdut.vgp))", "vclamp_n_max": "vecmax(v(xdut.vgn))",
               **terminal("100", "p"), **terminal("100", "n")}
    checks = {
        "mdi_dis_pos": {"max": 0.01, "description": "TX disabled (en low): |MDI| <= 10 mV -- 30x below the 300 mV the 10BASE-T receiver rejects (row 19) and far under the 0.20 Vpp signal-detect de-assert threshold (row 18), so a disabled driver cannot look like a link"},
        "mdi_dis_neg": {"min": -0.01, "description": "TX disabled (en low): |MDI| <= 10 mV (see mdi_dis_pos)"},
        "vclamp_max": {"max": 3.63, "description": "pre-driver clamp (6 V device): gate/drain at the reference VGS, under the 3.63 V thin-oxide bound"},
        **term_checks("100", "p"), **term_checks("100", "n"),
    }
    analyses = [f"tran 10p {T_END_MLT3:g}n 0 20p",
                "let mdi = v(mdi_p) - v(mdi_m)",
                f"meas tran dis_pos MAX v(mdi) FROM=20n TO={T_EN:g}n",
                f"meas tran dis_neg MIN v(mdi) FROM=20n TO={T_EN:g}n",
                "wrdata mdi.txt mdi"]
    write("tx-driver-mlt3", "tx_driver_mlt3", "100BASE-TX MLT-3 traffic: the TX line driver into the section 4.2 TX test load (rows 9, 11, 12; row 26 terminal voltages).",
          lines, analyses, measure, checks, {"code100": 32, "code10": 0})

    # ---- 10BASE-TX Manchester + NLP ----------------------------------------
    segs_p, segs_n = [], []
    data = manchester_levels()
    for lvl, when in data:
        (segs_p if lvl < 0 else segs_n).append((when, 1))
        (segs_n if lvl < 0 else segs_p).append((when, 0))
    # Release the line after the last half-bit: without this it stays driven,
    # there is no idle and no link pulse (records up to 20261224-140729).
    t_data_end = data[-1][1] + HALF
    segs_p.append((t_data_end, 0))
    segs_n.append((t_data_end, 0))
    # A link pulse is positive at the MDI, which is the ``non`` side.
    segs_n.append((T_NLP, 1))
    segs_n.append((T_NLP + 100, 0))
    lines = header("tx_driver_10baset", "10BASE-TX Manchester data and one normal link pulse (row 14; row 26)")
    lines[0] = "* tx_driver_10baset -- 10BASE-TX Manchester data and one NLP into the section 4.2 load"
    lines += [
        "* mode10 high throughout; TX disabled for the first 200 ns, then Manchester",
        "* data FF 00 55 01 (100 ns and 50 ns plateaus), a 460 ns idle gap, and one",
        "* 100 ns normal link pulse. First emission: the first data half-bit.",
        "Vmode mode10 0 {vdd_val}",
        f"Ven en 0 PWL(0 0 {T_EN:g}n 0 {T_EN + 1:g}n {{vdd_val}})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
    ]
    lines += bit_sources("100", "code100") + bit_sources("10", "code10")
    measure = {"mdi_dis_pos": "dis_pos", "mdi_dis_neg": "dis_neg",
               "vpin_p_max": "vecmax(v(txp))", "vpin_p_min": "vecmin(v(txp))",
               "vpin_n_max": "vecmax(v(txn))", "vpin_n_min": "vecmin(v(txn))",
               "vclamp_max": "vecmax(v(xdut.vgp))",
               **terminal("10", "p"), **terminal("10", "n")}
    checks = {
        "mdi_dis_pos": {"max": 0.01, "description": "TX disabled (en low): |MDI| <= 10 mV (see tx-driver-mlt3)"},
        "mdi_dis_neg": {"min": -0.01, "description": "TX disabled (en low): |MDI| <= 10 mV"},
        "vclamp_max": {"max": 3.63, "description": "pre-driver clamp: under the 3.63 V thin-oxide bound"},
        **term_checks("10", "p"), **term_checks("10", "n"),
    }
    analyses = [f"tran 0.5n {T_END_10:g}n 0 0.5n",
                "let mdi = v(mdi_p) - v(mdi_m)",
                f"meas tran dis_pos MAX v(mdi) FROM=20n TO={T_EN:g}n",
                f"meas tran dis_neg MIN v(mdi) FROM=20n TO={T_EN:g}n",
                "wrdata mdi.txt mdi"]
    write("tx-driver-10baset", "tx_driver_10baset", "10BASE-TX Manchester data and one normal link pulse: the TX line driver into the section 4.2 load (row 14; row 26).",
          lines, analyses, measure, checks, {"code100": 0, "code10": 32})

    # ---- trim sweep ----------------------------------------------------------
    SLOT = 100.0
    PER = 2 * SLOT
    T0_100 = 200.0
    T0_10 = 13_200.0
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
        "* Phase 100 (0.2 to 13.0 us): code int((t-200n)/200n), each code one + and",
        "* one - half of 100 ns, so the transformer sees no DC. Phase 10 (13.2 us on):",
        "* the same with mode10 high. TX is disabled between the phases.",
        "Ven en 0 PWL(0 0 200n 0 201n {vdd_val} 13000n {vdd_val} 13001n 0 13200n 0 13201n {vdd_val})",
        "Vmode mode10 0 PWL(0 0 13100n 0 13101n {vdd_val})",
        pwl("Vpon", "pon", "0", segs_p),
        pwl("Vnon", "non", "0", segs_n),
        f"Bcode code 0 V='max(0,min(63,floor((time-{T0_100:g}n)/{PER:g}n)))'",
        f"Bcode10 code10 0 V='max(0,min(63,floor((time-{T0_10:g}n)/{PER:g}n)))'",
    ]
    lines += bit_sources("100", "v(code)") + bit_sources("10", "v(code10)")
    measure, analyses = {}, [f"tran 1n {T_END:g}n 0 1n", "let mdi = v(mdi_p) - v(mdi_m)"]
    for mode, t0 in (("100", T0_100), ("10", T0_10)):
        for c in range(64):
            for pol, off in (("neg", 50), ("pos", 150)):
                name = f"c{mode}_{c}_{pol}"
                analyses.append(f"meas tran {name} FIND v(mdi) AT={t0 + c * PER + off:g}n")
                measure[name] = name
    checks = {f"c{m}_63_pos": {"min": 0.1, "description": "the top code of each mode drives the load: the sweep reached its last code"} for m in ("100", "10")}
    write("tx-driver-trim", "tx_driver_trim", "All 64 trim codes of both modes into the section 4.2 load (row 10: monotonicity, range, step).",
          lines, analyses, measure, checks, {})


if __name__ == "__main__":
    main()
