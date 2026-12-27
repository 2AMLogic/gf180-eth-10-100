#!/usr/bin/env python3
"""Generate the open-loop oscillator bench (``sim/vco-tuning``, DR-0002, #50).

Writes ``testbench/tb.json`` and ``testbench/vco_tuning.spice`` from one
stimulus definition, so the deck, its measurements and the negative-control
variants cannot drift apart. Never edit the two outputs by hand: re-run this
script (``python3 sim/vco-tuning/gen_tb.py``) after changing anything here.

One transient per PVT point. The supply ramps from a quiet state (every
source at zero) and VCTL then walks a staircase of ``nsteps`` control values
from ``vc_lo`` to ``vdd_val - vc_margin``. Every step has two half-windows:
the first at the point's supply, the second with the supply lowered by
``dv``. The lowest step's half-windows are ``half_low`` long and every other
step's ``half``: the ring is slowest at the lowest control voltage, where the
tail's overdrive is smallest, and most of all at the slow cold corners. The
first fleet grid (``records/20261227-163012-4077917``) measured a 325 ns
period at ss / -40 C / 2.97 V, where the ss / 125 C probe that sized the
original 400 ns windows had shown 82 ns, so nine points could not fit three
periods and reported no measurement at that step. Between settling and the
next supply ramp the bench measures three
periods of PH0 and the eight adjacent inter-phase intervals, and so gets the
frequency, the phase-spacing error and (from the two halves) the supply
sensitivity at every control step. ``measure`` then selects the step pair
that brackets the target frequency and reports its gain, spacing error,
current and supply sensitivity, plus the control voltage that reaches the
target and its margin to each end of the control range. That placement
assumes the frequency rises with VCTL at every step, so the bench also counts
the adjacent steps that do (``n_rise``) and checks that all of them do.

``--extra-load F`` adds a capacitor to one stage output (the phase-spacing
negative control) and ``--stair-top V`` caps the staircase below the target
(the control-range negative control); both write a ``netlist_provenance``
that says so.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

TESTBENCH = Path(__file__).resolve().parent / "testbench"
DESIGN = "../../../design/clock_multiplier/vco.spice"
PHASES = 8
PERIODS = 3
HALF = 400e-9
HALF_LOW = 1.5e-6


def _e(x: float) -> str:
    """``x`` as an ngspice number (no exponent suffix ambiguity)."""
    return repr(float(x))


def half_durations(nsteps: int, half: float = HALF, half_low: float = HALF_LOW) -> list[float]:
    """The half-window length of every control step, lowest step first."""
    return [half_low] + [half] * (nsteps - 1)


def generate(
    directory: Path = TESTBENCH,
    *,
    nsteps: int = 7,
    half: float = HALF,
    half_low: float = HALF_LOW,
    tset: float = 40e-9,
    t_ramp: float = 20e-9,
    t_edge: float = 10e-9,
    vc_lo: float = 0.9,
    vc_margin: float = 0.2,
    dv: float = 0.1,
    f_target: float = 125e6,
    extra_load: float | None = None,
    stair_top: float | None = None,
) -> dict:
    if nsteps < 3:
        raise ValueError("nsteps must be at least 3")
    top = _e(stair_top) if stair_top is not None else f"vdd_val-{_e(vc_margin)}"
    halves = half_durations(nsteps, half, half_low)
    tstop = t_ramp + 2 * sum(halves) + 20e-9
    step = f"({top}-{_e(vc_lo)})/{nsteps - 1}"
    params = {"vc_lo": vc_lo, "vc_hi": top, "t_target": _e(f_target)}

    def t(i: int, h: int = 0, extra: float = 0.0) -> str:
        return _e(t_ramp + 2 * sum(halves[:i]) + h * halves[i] + extra)

    def vctl(i: int) -> str:
        return f"{{{_e(vc_lo)}+{i}*{step}}}"

    # ---- stimulus -----------------------------------------------------
    supply = [f"PWL(0 0 {_e(t_ramp)} {{vdd_val}}"]
    for i in range(nsteps):
        supply.append(
            f"{t(i, 1, -t_edge)} {{vdd_val}} {t(i, 1)} {{vdd_val-{_e(dv)}}} "
            f"{t(i, 2, -t_edge)} {{vdd_val-{_e(dv)}}} {t(i, 2)} {{vdd_val}}"
        )
    supply.append(f"{_e(tstop)} {{vdd_val}})")
    ctl = [f"PWL(0 0 {_e(t_ramp)} {vctl(0)}"]
    for i in range(1, nsteps):
        ctl.append(f"{t(i)} {vctl(i - 1)} {t(i, 0, 1e-15)} {vctl(i)}")
    ctl.append(f"{_e(tstop)} {vctl(nsteps - 1)})")

    fragment = [
        "* vco-tuning -- open-loop multiphase oscillator bench (DR-0002, issue #50)",
        "*",
        "* Netlist FRAGMENT. The harness supplies the models, corner sections, the",
        "* design (design/clock_multiplier/vco.spice, named in tb.json's \"subckts\"),",
        "* .temp, the .control block and .end. Parameters from the harness: vdd_val,",
        "* vdd_nom, temp_c; from tb.json: vc_lo, vc_hi, t_target and the staircase",
        "* definition written by gen_tb.py.",
        "*",
        "* Stimulus: every source starts at zero (quiet state, no .ic, no uic). The",
        "* supply ramps to vdd_val while VCTL ramps to the first control step; the",
        "* ring must start from there. VCTL then steps up once per window and the",
        "* supply drops by the sensitivity step in the second half of each window;",
        "* the lowest step's windows are longer because the ring is slowest there.",
        "* The design's VCO takes VCTL as its only bias: no mirror, no second pin.",
        "",
        "Vavdd avdd 0 " + " ".join(supply),
        "Vctl  ctl  0 " + " ".join(ctl),
        "Xdut  avdd 0 ctl ph0 ph1 ph2 ph3 ph4 ph5 ph6 ph7 vco",
    ]
    provenance = "schematic"
    if extra_load:
        fragment += ["*", "* NEGATIVE CONTROL: one stage output loaded extra", f"Cload ph1 0 {_e(extra_load)}"]
        provenance = f"schematic (negative control: {extra_load:g} F extra load on PH1)"
    if stair_top is not None:
        fragment += ["*", f"* NEGATIVE CONTROL: staircase capped at {stair_top:g} V"]
        provenance = f"schematic (negative control: VCTL staircase capped at {stair_top:g} V)"
    fragment.append("")

    # ---- simulator commands and measurements ----------------------------
    # Every derived value is a `let` vector in the control block: `measure`
    # only names vectors, so each quantity is computed exactly once, and
    # nothing reads a .param (control-block `let` cannot see them): the control
    # voltage and the supply of each half-window are measured like the rest.
    # d[k] is phase k against its complement: its rising crossing is phase k's edge.
    d = [f"d{k}" for k in range(PHASES)]
    analyses = [f"tran 10p {_e(tstop)} 0 20p"]
    analyses += [f"let d{k} = v(ph{k})-v(ph{(k + 4) % PHASES})" for k in range(PHASES)]

    def scalars_max(names: list[str], prefix: str) -> str:
        """Balanced `max(a,b)` tree over scalars; returns the root's name."""
        level = list(names)
        depth = 0
        while len(level) > 1:
            nxt = []
            for j in range(0, len(level) - 1, 2):
                name = f"{prefix}_{depth}_{j // 2}"
                analyses.append(f"let {name} = max({level[j]},{level[j + 1]})")
                nxt.append(name)
            if len(level) % 2:
                nxt.append(level[-1])
            level, depth = nxt, depth + 1
        return level[0]

    analyses.append(f"meas tran t_start WHEN {d[0]}=0 RISE=1 TD={_e(t_ramp)}")
    measure: dict[str, str] = {"t_start": "t_start"}
    checks: dict[str, dict] = {}
    for i in range(nsteps):
        for h in (0, 1):
            tag = f"{i}{'ab'[h]}"
            window = f"FROM={t(i, h, tset)} TO={t(i, h + 1, -t_edge)}"
            trigger = f"TRIG {d[0]} VAL=0 RISE=1 {window}"
            analyses.append(f"meas tran p8_{tag} {trigger} TARG {d[0]} VAL=0 RISE={PERIODS + 1} {window}")
            analyses.append(f"meas tran p1_{tag} {trigger} TARG {d[0]} VAL=0 RISE=2 {window}")
            for k in range(PHASES):
                # The first edges in the window can straddle a cycle boundary.
                analyses.append(
                    f"meas tran s_{tag}_{k} TRIG {d[(k - 1) % PHASES]} VAL=0 RISE=1 {window} "
                    f"TARG {d[k]} VAL=0 RISE=1 {window}"
                )
                analyses.append(f"let a_{tag}_{k} = (s_{tag}_{k} > 0 ? s_{tag}_{k} : s_{tag}_{k} + p1_{tag})")
                analyses.append(f"let e_{tag}_{k} = abs(a_{tag}_{k}-p8_{tag}/{PERIODS * PHASES})")
            analyses.append(f"let f_{tag} = {PERIODS}/p8_{tag}")
            analyses.append(f"let perr_{tag} = {scalars_max([f'e_{tag}_{k}' for k in range(PHASES)], f'pm_{tag}')}")
            lo, hi = t(i, h, tset), t(i, h, halves[i] - 2 * tset)
            analyses.append(f"meas tran vdd_{tag} AVG v(avdd) FROM={lo} TO={hi}")
        lo, hi = t(i, 0, tset), t(i, 1, -tset)
        analyses.append(f"meas tran vc_{i} AVG v(ctl) FROM={lo} TO={hi}")
        analyses.append(f"meas tran i_{i}a AVG i(Vavdd) FROM={lo} TO={hi}")
        analyses.append(f"meas tran v_{i}a PP {d[0]} FROM={lo} TO={hi}")
        analyses.append(f"let i_dd_{i} = -i_{i}a")
        analyses.append(f"let vswing_{i} = v_{i}a")
        analyses.append(f"let ps_{i} = (f_{i}a-f_{i}b)/(vdd_{i}a-vdd_{i}b)")

    # ---- derived: bracket, control voltage, margin, operating step -------
    for i in range(nsteps - 1):
        analyses.append(f"let c_{i} = ({_e(f_target)}-f_{i}a)/(f_{i + 1}a-f_{i}a)")
        analyses.append(f"let k_{i} = (c_{i} >= 0 ? (c_{i} < 1 ? c_{i} : 1) : 0)")
    analyses.append("let s_bracket = " + "+".join(f"k_{i}" for i in range(nsteps - 1)))
    analyses.append(f"let vc_span = vc_{nsteps - 1}-vc_0")
    analyses.append(f"let vc_target = vc_0+s_bracket*vc_span/{nsteps - 1}")
    analyses.append("let margin_lo = (vc_target-vc_0)/vc_span")
    analyses.append(f"let margin_hi = (vc_{nsteps - 1}-vc_target)/vc_span")
    # The bracket sum above places the target only if the staircase rises at
    # every step: a step pair whose frequency falls with VCTL adds 0 or 1
    # out of order and moves vc_target off the bracket that holds the target.
    analyses.append(
        "let n_rise = " + "+".join(f"(f_{i + 1}a > f_{i}a ? 1 : 0)" for i in range(nsteps - 1))
    )

    def pick(term) -> str:
        """``term(n)`` for the step pair ``n`` that brackets the target."""
        chain = term(nsteps - 2)
        for i in range(nsteps - 2, 0, -1):
            chain = f"(s_bracket < {i} ? {term(i - 1)} : {chain})"
        return chain

    analyses.append(f"let kvco = {pick(lambda n: f'(f_{n + 1}a-f_{n}a)/(vc_{n + 1}-vc_{n})')}/1e6")
    analyses.append(f"let ps = {pick(lambda n: f'ps_{n}')}/1e6")
    analyses.append(f"let perr_op = {pick(lambda n: f'perr_{n}a')}")
    analyses.append(f"let i_dd_op = {pick(lambda n: f'i_dd_{n}')}")
    analyses.append(f"let perr_max = {scalars_max([f'perr_{i}a' for i in range(nsteps)], 'pmax')}")
    analyses.append("let f_lo = f_0a")
    analyses.append(f"let f_hi = f_{nsteps - 1}a")
    for line in analyses:
        if line.startswith("let ") and not line.startswith("let d"):
            measure[line.split()[1]] = line.split()[1]
    keep = {"t_start", "f_lo", "f_hi", "vc_target", "vc_span", "margin_lo", "margin_hi", "kvco", "ps",
            "perr_op", "perr_max", "i_dd_op", "s_bracket", "n_rise"}
    for i in range(nsteps):
        keep |= {f"f_{i}a", f"ps_{i}", f"perr_{i}a", f"i_dd_{i}", f"vswing_{i}", f"vc_{i}"}
    measure = {name: expr for name, expr in measure.items() if name in keep}

    checks["t_start"] = {"max": 100e-9, "description": (
        "the ring produces its first PH0 rising crossing within 100 ns of the "
        "20 ns supply ramp at every point: oscillation grows from the quiet "
        "state, with no .ic and no forced start")}
    checks["margin_lo"] = {"min": 0.10, "description": (
        "fraction of the control range (0.9 V to vdd_val - 0.2 V) left below the "
        "control voltage that reaches 125 MHz; 0 means the top of the range "
        "does not reach 125 MHz (DR-0002 control-range margin, 10 %)")}
    checks["margin_hi"] = {"min": 0.10, "description": (
        "fraction of the control range (0.9 V to vdd_val - 0.2 V) left above the "
        "control voltage that reaches 125 MHz; 0 means the bottom of the range "
        "is already above 125 MHz (DR-0002 control-range margin, 10 %)")}
    checks["perr_op"] = {"max": 100e-12, "description": (
        "largest deviation of one adjacent-phase interval from T/8, at the "
        "control step that brackets 125 MHz (DR-0002 phase-spacing limit; "
        "perr_max over every step is reported, not checked: at the lowest "
        "steps the ring runs at the edge of oscillation and its crossings "
        "are not clean)")}
    checks["n_rise"] = {"min": nsteps - 1, "description": (
        "adjacent control steps, out of " + str(nsteps - 1) + ", whose frequency "
        "rises with VCTL; the bracket sum that places the control voltage and "
        "its margins (s_bracket, vc_target) is a position only when the "
        "staircase rises at every step (PR #53 review)")}

    manifest = {
        "name": "vco-tuning",
        "description": (
            "Open-loop multiphase oscillator of the 125 MHz clock multiplier "
            "(DR-0002): one VCTL staircase and a supply step per PVT point give "
            "the tuning curve, the control margins around 125 MHz, the gain, the "
            "phase-spacing error, the supply sensitivity and the current."),
        "claim": (
            "None -- open-loop schematic evidence for DR-0002. Interim per "
            "spec 2.3; it scores no row and does not claim row 13."),
        "netlist": "vco_tuning.spice",
        "subckts": [DESIGN],
        "netlist_provenance": provenance,
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "params": params,
        "analyses": analyses,
        "options": ["method=gear", "reltol=1e-4", "abstol=1e-11"],
        "measure": measure,
        "checks": checks,
        "evidence": {
            "record_kind": "corner-matrix",
            "extra": {
                "Oscillator": "design/clock_multiplier/vco.spice, 4-stage differential ring, 8 phases",
                "Control range": f"VCTL from {vc_lo:g} V to vdd_val - {vc_margin:g} V",
                "Target frequency": f"{f_target / 1e6:g} MHz",
                "Supply sensitivity step": f"-{dv:g} V in the second half of every control step",
                "Control step windows": (
                    f"{PERIODS} periods per half-window; the lowest control step lasts "
                    f"{half_low * 1e6:g} us per half-window and every other step "
                    f"{half * 1e9:g} ns, because the ring is slowest at the lowest control voltage"),
                "Phase-spacing limit": "100 ps (DR-0002 jitter split)",
                "Per-point table columns": (
                    "vc_target,margin_lo,margin_hi,kvco,ps,perr_op,i_dd_op,t_start,f_lo,f_hi,n_rise"),
                "Per-point table units": (
                    "vc_target in V (control voltage that reaches the target); "
                    "margin_lo, margin_hi as a fraction of the control span "
                    "(vc_span, in V); kvco and ps in MHz/V; perr_op in s; "
                    "i_dd_op in A (supply current at the operating step); "
                    "t_start in s; f_lo, f_hi in Hz (first and last control "
                    "step at the point's supply); n_rise a count"),
            },
        },
    }
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (directory / "vco_tuning.spice").write_text("\n".join(fragment))
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=TESTBENCH)
    parser.add_argument("--extra-load", type=float, default=None,
                        help="negative control: extra load capacitance (F) on PH1")
    parser.add_argument("--stair-top", type=float, default=None,
                        help="negative control: cap the VCTL staircase below the target (V)")
    args = parser.parse_args(argv)
    generate(args.out, extra_load=args.extra_load, stair_top=args.stair_top)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
