#!/usr/bin/env python3
"""Author the row 15 edge and jitter benches (issue #133): the five
experiment directories under sim/ that drive design/netlist/tx_line_driver.spice
into the committed section 4.2 load with the 10BASE-T encoder's own output.

  sim/tx-edge-zero/   a frame of the 1024-bit all-zero payload (row 15)
  sim/tx-edge-one/    ... all-one payload
  sim/tx-edge-alt/    ... alternating payload
  sim/tx-edge-prbs/   ... seeded pseudorandom payload
  sim/tx-edge-link/   one fast link pulse and one normal link pulse, captured
                      apart from the data (row 15; row 26)

The pattern of each is what the RTL transmits: sim/tx-edge-10baset/stimulus.py
runs rtl/eth_10baset.v (and, for the fast link pulse, rtl/eth_autoneg.v) in
Icarus and reads the two-level symbol back; this script writes it as the PWL
of the driver's two polarity selects. There is no Manchester generator here.
Each directory gets testbench/tb.json and a netlist fragment. Generated, never
edited by hand; run from the repository root (needs iverilog and vvp):

    python3 sim/tx-edge-10baset/gen_benches.py

The harness composes one deck per PVT point from these (sim/harness/runner.py
compose_deck); sim/tx-edge-10baset/campaign.py ships them to the batch fleet
and grades what comes back with sim/measure/tx_waveform.py's row 15 grader.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(HERE))

import stimulus as st  # noqa: E402

MODELS = ["../../models/transformer_ct.spice", "../../models/ref_network.spice"]
DUT = "../../../design/netlist/tx_line_driver.spice"
#: The driver's ``en`` rises here; the first edge of every pattern is at 500 ns.
T_EN = 200.0
T_START = 500.0
#: Idle kept after the last edge of a pattern, ns.
TAIL = 1000.0
#: The transient's time step (tstep and tmax), ns.
DT_NS = 0.5
BENCHES = {name: f"tx-edge-{name}" for name in (*st.PATTERNS, "link")}
WORDS = {**st.PATTERN_WORDS, "link": "link pulse"}


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tx = load("tx_driver_gen", SIM / "tx-line-driver" / "gen_benches.py")


def pattern(name: str) -> tuple[list, list, str]:
    """``(steps, edges, t_end)`` of one bench: the encoder's stream shifted
    to start at T_START, the nominal edges it launches and when the deck ends."""
    if name == "link":
        steps = st.encode_link()
        shift = int(T_START) - steps[0][0]
        shifted = [(t + shift, level, en) for t, level, en in steps]
        return shifted, [], shifted[-1][0] + int(TAIL)
    steps = st.encode_frame(st.payload(name))
    shift = int(T_START) - steps[0][0]
    shifted = [(t + shift, level, en) for t, level, en in steps]
    _, *rest = st.edges(shifted)
    return shifted, rest, shifted[-1][0] + int(TAIL)


def fragment(name: str, steps, what: str) -> list[str]:
    """The bench's netlist fragment: the issue #48 driver bench's header (the
    DUT, the load, the ideal reference currents) and the encoder's stream on
    ``pon`` / ``non``."""
    pon, non = st.sources(steps)
    lines = [x for x in tx.header(BENCHES[name].replace("-", "_"), what) if x != "let_mdi_placeholder"]
    lines[0] = f"* {BENCHES[name].replace('-', '_')} -- {what}"
    lines += [
        "* The pattern is the 10BASE-T encoder's own output (rtl/eth_10baset.v run in",
        "* Icarus by sim/tx-edge-10baset/stimulus.py): level 1, the positive MDI level,",
        "* is the non side and level 0 the pon side; idle is both low. First edge: 500 ns.",
        "Vmode mode10 0 {vdd_val}",
        f"Ven en 0 PWL(0 0 {T_EN:g}n 0 {T_EN + 1:g}n {{vdd_val}})",
        st.pwl("Vpon", "pon", pon),
        st.pwl("Vnon", "non", non),
        *tx.bit_sources("100", "code100"), *tx.bit_sources("10", "code10"),
    ]
    return lines


def manifest(name: str, what: str, t_end: float) -> dict:
    p_measure, p_checks = tx.sink_probes("10", "p")
    n_measure, n_checks = tx.sink_probes("10", "n")
    # The sinks' source and body sit at vss (0 V): their bias is 0 V by
    # construction, and `v(xdut.vss)` is not a vector every ngspice resolves.
    measure = {"mdi_dis_pos": "dis_pos", "mdi_dis_neg": "dis_neg",
               "vpin_p_max": "vecmax(v(txp))", "vpin_p_min": "vecmin(v(txp))",
               "vpin_n_max": "vecmax(v(txn))", "vpin_n_min": "vecmin(v(txn))",
               "vclamp_max": "vecmax(v(xdut.vgp))",
               **{k: e for k, e in {**p_measure, **n_measure}.items() if not k.startswith("vbs")}}
    checks = {"mdi_dis_pos": {"max": 0.01, "description": "TX disabled (en low): |MDI| <= 10 mV (see tx-driver-mlt3)"},
              "mdi_dis_neg": {"min": -0.01, "description": "TX disabled (en low): |MDI| <= 10 mV"},
              "vclamp_max": {"max": 3.63, "description": "pre-driver clamp: under the 3.63 V thin-oxide bound"},
              **p_checks, **n_checks}
    checks = {k: c for k, c in checks.items() if k in measure}
    return {
        "name": BENCHES[name].replace("-", "_"),
        "description": what,
        "claim": "None. Schematic-level evidence for spec/target-spec.md row 15 (and row 26 terminal voltages; proposed spec, not ratified): the DUT is design/netlist/tx_line_driver.spice, driven by the 10BASE-T encoder's output into the section 4.2 load. Scores no row (spec section 2.3).",
        "netlist": f"{BENCHES[name].replace('-', '_')}.spice",
        "subckts": [*MODELS, DUT],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "params": {"code100": 0, "code10": 32},
        "analyses": [f"tran {DT_NS:g}n {t_end:g}n 0 {DT_NS:g}n",
                     "let mdi = v(mdi_p) - v(mdi_m)",
                     f"meas tran dis_pos MAX v(mdi) FROM=20n TO={T_EN:g}n",
                     f"meas tran dis_neg MIN v(mdi) FROM=20n TO={T_EN:g}n",
                     "wrdata mdi.txt mdi"],
        "options": ["method=gear", "abstol=1e-10"],
        "measure": measure,
        "checks": checks,
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": "simulated: ngspice, schematic netlist, ideal reference currents (bias generator out of scope); the pattern is the RTL encoder's output (Icarus)",
            "extra": {"dut": "design/netlist/tx_line_driver.spice", "load": "sim/models/ref_network.spice eth_tx_testload",
                      "stimulus": "rtl/eth_10baset.v, rtl/eth_autoneg.v (link), sim/tx-edge-10baset/encoder_tb.v"},
            "notes": ["Schematic evidence (spec section 2.3): no extraction, no mismatch, nominal load tolerances.",
                      "Ideal reference currents stand in for the bias generator.",
                      "The digital inputs are ideal 1 ns ramps at the clock edges the RTL schedules them on; the clock's own jitter is not modelled."],
        },
    }


def main() -> None:
    for name, experiment in BENCHES.items():
        steps, edges, t_end = pattern(name)
        if name == "link":
            what = ("10BASE-TX link pulses: one fast link pulse of rtl/eth_autoneg.v and one normal link pulse of "
                    "rtl/eth_10baset.v, each 100 ns, from the encoder's own output into the section 4.2 load (row 15, captured apart from the data; row 26).")
        else:
            what = (f"10BASE-TX frame of the 1024-bit {WORDS[name]} payload with the encoder's preamble, SFD and "
                    "start-of-idle, from rtl/eth_10baset.v's own output into the section 4.2 load (row 15; row 26).")
        d = SIM / experiment / "testbench"
        d.mkdir(parents=True, exist_ok=True)
        stem = BENCHES[name].replace("-", "_")
        (d / f"{stem}.spice").write_text("\n".join(fragment(name, steps, what)) + "\n")
        (d / "tb.json").write_text(json.dumps(manifest(name, what, t_end), indent=2) + "\n")
        print(f"{experiment}: {len(steps)} changes, {len(edges)} data edges, {t_end:g} ns")


if __name__ == "__main__":
    main()
