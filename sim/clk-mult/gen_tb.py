#!/usr/bin/env python3
"""Generate the closed-loop benches of the 125 MHz clock multiplier (DR-0005, #131).

Writes ``sim/clk-mult-lock/testbench/`` and ``sim/clk-mult-jitter/testbench/``
(``tb.json`` and the netlist fragment each) from one stimulus definition, so
the decks, their measurements and the negative-control variants cannot drift
apart. Never edit the outputs by hand: re-run ``python3 sim/clk-mult/gen_tb.py``.

Both decks close the loop of ``design/clock_multiplier`` (``vco.spice`` and
``pll.spice``) around an ideal 50 MHz CMOS reference and an ideal 50 uA
reference current, from a quiet start (every source at zero, the supply ramps
in 20 ns, no ``.ic``, no ``uic``).

``clk-mult-lock`` -- one long transient per point, starting unlocked with the
both filter capacitors at the specified start voltage:

* a pulse-width discriminator (``Bgl``): ``g`` is high while
  ``RST_N`` is low or while an UP or DN pulse has lasted ``lock_tol`` (an
  ideal delay line holds the pulse back by ``lock_tol``); ``t_wide_last``, the
  last falling edge of ``g``, is a diagnostic only. Pulses narrow before the
  L4 phase error is met, so it is not an acquisition time, which this bench
  does not measure;
* the comparison phase error over 64 cycles before the step and 128 cycles
  after it, the control-voltage ripple, the pump plateaus at the measured
  bias, the mean clock period in lock and the eight-phase spacing;
* a 1.5 ns step on the reference at ``t_step`` (the loop's own response);
* the oscillator gain at the locked point: the loop is held off (``RST_N``
  low, pump tri-stated) and a 1 uA current is stepped into the filter;
* the filter's resistor and both capacitors measured on copies inside the
  deck, and the delay cell's output-referred noise current at the locked
  operating point from ``.noise`` with a 1 A AC probe (what sizes the
  differential noise sources of the jitter deck).

``clk-mult-jitter`` -- the same loop started from the locked control voltage
(a clamp released at 50 ns), with one seeded Gaussian current source across each
delay cell’s differential output, the 50 % crossings of CLK0 over 2047 periods and the
residuals against the fitted timing grid (row 13's definition, applied to the
multiplier's clock; frequency offset from 8 ns reported separately). ``na`` 0 is the noise-off numerical-floor control and a
smaller ``tmax`` the timestep control.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
DESIGN = "../../../design/clock_multiplier/"
VCO = DESIGN + "vco.spice"
PLL = DESIGN + "pll.spice"
PHASES = 8
T_REF = 20e-9          # 50 MHz REF_CLK
T_CMP = 40e-9          # 25 MHz comparison
T_CLK = 8e-9           # 125 MHz
IREF = 50e-6           # the bias generator's unit current
VC_LO = 0.9            # the control range's floor (DR-0002 M4): the unlocked start
T_EDGE = 0.5e-9        # reference edge time
T_RST = 50e-9          # RST_N release
# lock deck. Every window is placed from the step time so a shorter debug run
# keeps the same shape.
PHASE_TOL = 2e-9
PERIOD_TOL_PPM = 500.0
LOCK_TOL = 3.5e-9      # pump pulse width that still counts as unlocked
T_STEP = 30e-6         # reference phase step
STEP = 1.5e-9
N_PRE = 64             # comparison cycles read before the step
N_POST = 128           # comparison cycles read after the step
T_RIPPLE0, T_RIPPLE1 = T_STEP - 5e-6, T_STEP - 1e-6
T_HOLD = T_STEP + 12e-6  # the loop is held off from here (RST_N low)
N_LOCK_PER = 256       # CLK0 periods per pre-step frequency estimate
T_K0, T_K1 = T_HOLD + 0.5e-6, T_HOLD + 2e-6
T_INJ0, T_INJ1, I_INJ = T_HOLD + 2e-6, T_HOLD + 4e-6, 1e-6
T_K2, T_K3 = T_HOLD + 4.5e-6, T_HOLD + 6e-6
N_KPER = 128           # clock periods per gain measurement
T_C0, T_C1, I_CAL = T_HOLD + 5.1e-6, T_HOLD + 6.4e-6, 1e-6
T_STOP = T_HOLD + 6.6e-6
LOCK_TMAX = 100e-12
R_WIDTH, R_LENGTH = 2e-6, 16.1e-6  # the filter resistor as drawn (25 kohm at 25 C)
# jitter deck
JIT_T_W0 = 10e-6       # the window starts at the first CLK0 edge after this
JIT_N = 2048           # 2047 periods
JIT_NT = 100e-12       # Gaussian sample-and-hold interval
JIT_SEED = 131001      # first realization, also used for the TT timestep control
JIT_TMAX = 50e-12
JIT_CAPTURE_MARGIN = 0.3e-6
JIT_TSTOP = JIT_T_W0 + JIT_N * T_CLK + JIT_CAPTURE_MARGIN
FREE_MIN_HZ = 100e6    # the TT control runs at about 115 MHz at the start bias
#: Delay cell's output-referred noise current at 10 MHz at tt (standalone `.noise` probe).
S_IN_TT = 3.8866e-24


def _e(x: float) -> str:
    """``x`` as an ngspice number (no exponent suffix ambiguity)."""
    return repr(float(x))


def ref_clock(t_stop: float, step_at: float | None = None, step: float = 0.0,
              first: float = 20e-9) -> str:
    """A PWL 50 MHz CMOS clock with 50 % duty and ``T_EDGE`` edges; every edge
    at or after ``step_at`` is later by ``step`` (the phase step)."""
    half = T_REF / 2
    points = ["0 0"]
    t_r = first
    while t_r < t_stop + T_REF:
        shift = step if step_at is not None and t_r >= step_at else 0.0
        t_f = t_r + half
        rise = t_r + shift
        fall = t_f + (step if step_at is not None and t_f >= step_at else 0.0)
        points += [f"{_e(rise - T_EDGE / 2)} 0",
                   f"{_e(rise + T_EDGE / 2)} {{vdd_val}}", f"{_e(fall - T_EDGE / 2)} {{vdd_val}}",
                   f"{_e(fall + T_EDGE / 2)} 0"]
        t_r += T_REF
    points.append(f"{_e(t_stop + 2 * T_REF)} 0")
    return "PWL(" + " ".join(points) + ")"


def first_refd_rise() -> float:
    """The first REF-DIV rising edge after ``T_RST``: the divide-by-2 is cleared
    while RST_N is low, so it rises on the first REF edge after the release."""
    edges_before = int((T_RST - 20e-9) / T_REF) + 1  # REF edges at 20 ns + j*20 ns
    return 20e-9 + edges_before * T_REF


def cmp_edge(k: int, step: bool = False) -> float:
    """Nominal time of the k-th REF-DIV rising edge (k from 1), after ``T_RST``."""
    t = first_refd_rise() + (k - 1) * T_CMP
    return t + (STEP if step else 0.0)


def cmp_index_at(t: float) -> int:
    """Index of the first REF-DIV rising edge at or after ``t``."""
    return int((t - first_refd_rise()) / T_CMP) + 1


def pwl(points: list[tuple[float, float]]) -> str:
    return "PWL(" + " ".join(f"{_e(t)} {v}" for t, v in points) + ")"


def noise_sources(na: float) -> list[str]:
    """One independent Gaussian current per differential calibration port."""
    drive = f"trrandom(2 {_e(JIT_NT)} 0 {_e(na)} 0)" if na else "dc 0"
    return [f"In{k} ph{k} ph{k + PHASES // 2} {drive}" for k in range(PHASES // 2)]


def circuit(freeze_vctl: float | None = None, with_step: bool = True, t_stop: float = T_STOP,
            na: float = 0.0, noise: bool = False, release: bool = True) -> list[str]:
    """The shared circuit: supplies, reference, the multiplier and the
    discriminator. ``freeze_vctl`` clamps both filter nodes to that voltage
    until reset is released. With ``release`` false, reset and the clamp both
    stay asserted for the whole run."""
    lines = [
        "Vavdd avdd 0 " + pwl([(0, 0), (20e-9, "{vdd_val}"), (t_stop + 1e-6, "{vdd_val}")]),
        f"Iref 0 iref DC {_e(IREF)}",
        "Vrst rst_n 0 " + pwl([(0, 0), (T_RST, 0), (T_RST + T_EDGE, "{vdd_val}" if release else 0)]
                              + ([(T_HOLD, "{vdd_val}"), (T_HOLD + T_EDGE, 0)] if with_step and release else [])
                              + [(t_stop + 1e-6, (0 if with_step else "{vdd_val}") if release else 0)]),
        "Vref ref 0 " + ref_clock(t_stop, T_STEP if with_step else None, STEP if with_step else 0.0),
        "Xdut ref iref rst_n avdd 0 vctl vz ph0 ph1 ph2 ph3 ph4 ph5 ph6 ph7 "
        "clk0 clk1 clk2 clk3 clk4 clk5 clk6 clk7 clock_multiplier",
        "* DC path the design has no need for in the bench: the bleed a pad or a test",
        "* buffer would give the node; at 1 Gohm it draws 2 pA at the lock point.",
        "Rbleed vctl 0 1g",
    ]
    if noise:
        lines += noise_sources(na)
    if freeze_vctl is not None:
        clamp_control = "5"
        if release:
            clamp_control = pwl([(0, 5), (T_RST, 5), (T_RST + T_EDGE, 0), (t_stop + 1e-6, 0)])
        lines += [
            "* acquisition start: both filter nodes are clamped to the selected bias",
            "* and released with the reset.",
            f"Vclamp clamp 0 " + pwl([(0, 0), (20e-9, freeze_vctl), (t_stop + 1e-6, freeze_vctl)]),
            "Vcl ctl 0 " + clamp_control,
            "* both filter nodes, so the resistor carries no current at the release",
            "Sclamp vctl clamp ctl 0 swclamp",
            "Sclamp2 vz clamp ctl 0 swclamp",
            ".model swclamp sw vt=2.5 vh=0.1 ron=10 roff=1e12",
        ]
    if with_step:
        lines += [
            "* the gain measurement: a current step into the filter while the loop is held off",
            "Iinj 0 vctl " + pwl([(0, 0), (T_INJ0, 0), (T_INJ0 + 1e-9, I_INJ), (T_INJ1, I_INJ),
                                  (T_INJ1 + 1e-9, 0), (t_stop + 1e-6, 0)]),
        ]
    half = "{vdd_val/2}"
    lines += [
        "* pulse-width discriminator: g is high in reset and while UP or DN has lasted lock_tol",
        "Eup upc 0 xdut.up 0 1",
        "Edn dnc 0 xdut.dn 0 1",
        f"Tup upc 0 dup 0 z0=1k td={_e(LOCK_TOL)}",
        f"Tdn dnc 0 ddn 0 z0=1k td={_e(LOCK_TOL)}",
        "Rdup dup 0 1k",
        "Rddn ddn 0 1k",
        f"Bgl g 0 V = ((v(upc)>{half}) && (v(dup)>{half})) || ((v(dnc)>{half}) && (v(ddn)>{half})) "
        "|| (v(rst_n)<0.8) ? 1 : 0",
    ]
    if with_step:
        lines += [
            "* copies of the filter's resistor and capacitors, measured in the same deck",
            "Ircal 0 cr_a 10u",
            "Vrcal cr_b 0 0",
            f"XR cr_a cr_b 0 ppolyf_u_3k r_width={_e(R_WIDTH)} r_length={_e(R_LENGTH)} m=1",
            "Iccal1 0 cc1 " + pwl([(0, 0), (T_C0 - 0.1e-6, 0), (T_C0 - 0.099e-6, I_CAL),
                                   (T_C1 + 0.001e-6, I_CAL), (T_C1 + 0.002e-6, 0), (t_stop + 1e-6, 0)]),
            "XC1 cc1 0 cap_mim_2f0_m3m4_noshield c_width=184u c_length=184.9u m=1",
            "Iccal2 0 cc2 " + pwl([(0, 0), (T_C0 - 0.1e-6, 0), (T_C0 - 0.099e-6, I_CAL),
                                   (T_C1 + 0.001e-6, I_CAL), (T_C1 + 0.002e-6, 0), (t_stop + 1e-6, 0)]),
            "XC2 cc2 0 cap_mim_2f0_m3m4_noshield c_width=60u c_length=56.7u m=1",
            "* one delay cell biased at the locked operating point for the .noise calibration",
            "* its own DC supply: .noise linearises at t = 0, where the shared PWL rail is 0 V,",
            "* and its current must not be read as the loop's",
            "Vcalvdd calvdd 0 {vdd_val}",
            "Vcal calp 0 1.5",
            "Vcctl ctlc 0 1.5",
            "Xcal calp calp oc_p oc_n calvdd 0 ctlc vco_delay_cell",
            "Ical oc_p oc_n dc 0 ac 1",
            "* Held-on pump replicas for the DC plateau at the measured pre-step bias.",
            "Vnbcal nbcal 0 0", "Vpbcal pbcal 0 0",
            "Xpup calvdd 0 nbcal pbcal cup calvdd 0 pll_cp",
            "Xpdn 0 calvdd nbcal pbcal cdn calvdd 0 pll_cp",
            "Vcup cup ctlc 0", "Vcdn cdn ctlc 0",
        ]
    return lines


def scalars_max(names: list[str], prefix: str, analyses: list[str]) -> str:
    """Balanced ``max(a,b)`` tree over scalars, appended to ``analyses``."""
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


def scalars_sum(names: list[str], prefix: str, analyses: list[str]) -> str:
    """Balanced ``a+b`` tree over scalars, appended to ``analyses``."""
    level = list(names)
    depth = 0
    while len(level) > 1:
        nxt = []
        for j in range(0, len(level) - 1, 2):
            name = f"{prefix}_{depth}_{j // 2}"
            analyses.append(f"let {name} = {level[j]}+{level[j + 1]}")
            nxt.append(name)
        if len(level) % 2:
            nxt.append(level[-1])
        level, depth = nxt, depth + 1
    return level[0]


def half_supply() -> list[str]:
    """``$&vh``: half of this point's actual supply, for every 50 % crossing."""
    return ["let vh = vecmax(v(avdd))/2"]


def sample_intervals() -> list[str]:
    """Time endpoints for interpolating crossings between adjacent samples."""
    return ["let ns = length(time)-1", "let ta = time[0,ns-1]", "let tb = time[1,ns]"]


def crossing_times(signal: str, level: str, *, rising: bool) -> list[str]:
    """Mark bracketing sample intervals and interpolate crossing times within them."""
    before, after = ("<", ">=") if rising else (">=", "<")
    return [
        f"let va = v({signal})[0,ns-1]", f"let vb = v({signal})[1,ns]",
        f"let crossing = (va {before} {level}) & (vb {after} {level})",
        f"let cross_t = ta + ({level}-va)*(tb-ta)/((vb-va)*crossing+(1-crossing))",
    ]


def last_wide_pulse_lines() -> list[str]:
    """Last falling discriminator crossing near/after reset release, or -1 if absent."""
    return [
        *crossing_times("g", "0.5", rising=False),
        f"let take = crossing & (cross_t >= {_e(T_RST - 5e-9)})",
        "let t_wide_last = vecmax(take*cross_t - (1-take))",
    ]


def pre_step_lock_lines() -> list[str]:
    """Score L4 in the last N_PRE complete comparison slots before the step.

    The step falls halfway between nominal rising divider edges. Count and
    pair only crossings in these slots, including the CLK0 endpoints of each
    frequency estimate. A missing final edge cannot be borrowed from the step
    response. The period error retains the sign of the worst 256-period mean.
    """
    start = T_STEP - N_PRE * T_CMP
    window = f"(cross_t >= {_e(start)}) & (cross_t < {_e(T_STEP)})"
    lines = [f"meas tran g_pre MAX v(g) FROM={_e(start)} TO={_e(T_STEP)}"]
    for sig in ("refd", "fb"):
        edges = f"{sig}_pre"
        lines += rising_crossings(f"xdut.{sig}", edges, window)
        lines.append(f"let {sig}_slot = floor(({edges}-{_e(start)})/{_e(T_CMP)})")
    # Score each slot independently: a missed/extra edge cannot shift the
    # pairing in later slots. The empty-crossing placeholder (-1 s) is outside
    # every slot. Only uniquely paired comparisons contribute a phase error.
    lines += [
        "let k = 0", "let pairs = 0", "let slips0 = 0", "let dt_sum = 0", "let dt0_maxabs = 0",
        f"while k < {N_PRE}",
        "  let ref_here = (refd_slot = k)", "  let fb_here = (fb_slot = k)",
        "  let nr = floor(mean(ref_here)*length(ref_here)+0.5)",
        "  let nf = floor(mean(fb_here)*length(fb_here)+0.5)",
        "  let slips0 = slips0 + abs(nr-1) + abs(nf-1)",
        "  if (nr = 1) & (nf = 1)",
        "    let dt = vecmax(fb_pre*fb_here) - vecmax(refd_pre*ref_here)",
        "    let pairs = pairs+1", "    let dt_sum = dt_sum+dt",
        "    let dt0_maxabs = max(dt0_maxabs,abs(dt))",
        "  end", "  let k = k+1", "end",
        "if pairs > 0", "  let dt0_mean = dt_sum/pairs", "end",
    ]
    lines += rising_crossings("clk0", "clk_pre", window)
    lines += [
        "let locked = 0",
        "if n_clk_pre > 1",
        # A slow clock can supply fewer than 256 periods. Report its observable
        # period, but require a full estimate to declare lock.
        f"  let span = min(n_clk_pre-1,{N_LOCK_PER})",
        "  let periods = (clk_pre[span,n_clk_pre-1] - clk_pre[0,n_clk_pre-1-span])/span",
        "  let fastest = vecmin(periods)", "  let slowest = vecmax(periods)",
        f"  let t_mean = (abs(fastest-{_e(T_CLK)}) > abs(slowest-{_e(T_CLK)}) ? fastest : slowest)",
        f"  let f_err_ppm = (1-t_mean/{_e(T_CLK)})*1e6",
        f"  let locked = (g_pre < 0.5) & (span = {N_LOCK_PER}) & (abs(f_err_ppm) <= {PERIOD_TOL_PPM})"
        f" & (dt0_maxabs <= {_e(PHASE_TOL)}) & (slips0 = 0)",
        "end",
    ]
    return lines


def phase_errors(tag: str, t0: float, n: int) -> tuple[list[str], list[str]]:
    """FB minus REF-DIV time of the n edges of each counted from ``t0`` (half a
    comparison period before a nominal edge), so edges missed before the window
    do not shift the pairing. ``slips<tag>`` is the difference of the two edge
    spans in comparison periods."""
    lines, names = [], []
    for j in range(n):
        for sig, pre in (("refd", "tr"), ("fb", "tf")):
            lines.append(f"meas tran {pre}{tag}_{j} WHEN v(xdut.{sig})=$&vh RISE={j + 1} TD={_e(t0)}")
        lines.append(f"let dt{tag}_{j} = tf{tag}_{j}-tr{tag}_{j}")
        names.append(f"dt{tag}_{j}")
    lines.append(f"let slips{tag} = abs((tf{tag}_{n - 1}-tf{tag}_0)-(tr{tag}_{n - 1}-tr{tag}_0))/{_e(T_CMP)}")
    return names, lines


def settle_lines(post: list[str], n_name: str, t_name: str) -> list[str]:
    """The number of trailing cycles with every residual under 5 % of the step,
    and the time of the first of them after the step."""
    n = len(post)
    tol = 0.05 * STEP
    ok = [f"(abs({p}-dt0_mean) < {_e(tol)} ? 1 : 0)" for p in post]
    lines = [f"let ok_{n - 1} = {ok[-1]}"]
    lines += [f"let ok_{j} = {ok[j]}*ok_{j + 1}" for j in range(n - 2, -1, -1)]
    total = scalars_sum([f"ok_{j}" for j in range(n)], "ok", lines)
    lines += [f"let {n_name} = {total}", f"let {t_name} = ({n_name} > 0 ? ({n}-{n_name})*{_e(T_CMP)} : -1)"]
    return lines


def spacing_lines(t0: float) -> list[str]:
    """``perr``: largest deviation from per/8 of the intervals between adjacent
    buffered phases, taken modulo the period ``per`` so that where the window
    opens does not matter."""
    lines = [f"meas tran p_{k} WHEN v(clk{k})=$&vh RISE=1 TD={_e(t0)}" for k in range(PHASES)]
    for k in range(PHASES):
        lines.append(f"let s_{k} = p_{k}-p_{(k - 1) % PHASES}")
        lines.append(f"let a_{k} = (s_{k} > 0 ? s_{k} : s_{k} + per)")
        lines.append(f"let e_{k} = abs(a_{k}-per/8)")
    worst = scalars_max([f"e_{k}" for k in range(PHASES)], "pm", lines)
    return lines + [f"let perr = {worst}"]


def fitted_grid_lines(n: int) -> list[str]:
    """Residuals ``r`` of the crossings ``tj`` against the least-squares grid
    (phase and period both fitted); the frequency offset is ``per_fit_ps``."""
    return [
        f"let idx = vector({n})",
        "let ic = idx - mean(idx)",
        "let tc = tj - mean(tj)",
        "let per = mean(ic*tc)/mean(ic*ic)",
        "let r = tc - ic*per",
    ]


def jitter_stop(free: bool) -> float:
    capture = JIT_T_W0 + JIT_N / FREE_MIN_HZ + JIT_CAPTURE_MARGIN
    return capture if free else JIT_TSTOP


def tran_line(tmax: float, *, free: bool = False) -> str:
    """The jitter deck's analysis; ``tmax`` is the per-unit timestep control."""
    return f"tran 100p {_e(jitter_stop(free))} 0 {_e(tmax)}"


LOCK_PARAMS = {"iref": _e(IREF), "t_step": _e(T_STEP), "step": _e(STEP), "lock_tol": _e(LOCK_TOL)}
JIT_PARAMS = {"iref": _e(IREF), "lock_tol": _e(LOCK_TOL)}


def lock_manifest(r_zero: bool = False) -> dict:
    analyses = [f"tran 200p {_e(T_STOP)} 0 {_e(LOCK_TMAX)}"]
    measure: dict[str, str] = {}
    checks: dict[str, dict] = {}

    def m(name: str, expr: str) -> None:
        analyses.append(f"let {name} = {expr}")
        measure[name] = name

    analyses += half_supply() + sample_intervals() + last_wide_pulse_lines()
    measure["t_wide_last"] = "t_wide_last"
    m("t_wide_last_rel", f"(t_wide_last < 0 ? -1 : t_wide_last-{_e(T_RST)})")
    analyses += pre_step_lock_lines()
    measure.update({name: name for name in ("locked", "slips0", "dt0_mean", "dt0_maxabs", "t_mean", "f_err_ppm")})
    # ---- step response ------------------------------------------------
    analyses.append(f"meas tran g_post MAX v(g) FROM={_e(T_STEP)} TO={_e(T_HOLD - 0.1e-6)}")
    m("pulse_ok_post", "(g_post < 0.5)")
    k1 = cmp_index_at(T_STEP) + 1  # the first REF-DIV edge whose REF edge is stepped
    post, lines = phase_errors("1", cmp_edge(k1) - T_CMP / 2, N_POST)
    analyses += lines
    measure["slips1"] = "slips1"
    m("e_first", f"dt1_0-dt0_mean")
    m("e_pos", scalars_max([f"({p}-dt0_mean)" for p in post], "ep", analyses))
    m("e_neg", scalars_max([f"(dt0_mean-{p})" for p in post], "en", analyses))
    analyses += settle_lines(post, "n_ok", "t_settle")
    m("settle_window", _e(N_POST * T_CMP))
    measure.update({"n_ok": "n_ok", "t_settle": "t_settle", "vctl_avg": "vctl_avg", "vctl_pp": "vctl_pp"})
    # ---- ripple, pump, period, spacing ---------------------------------
    analyses += [
        f"meas tran vctl_avg AVG v(vctl) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran vctl_pp PP v(vctl) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran vin_op AVG v(ph0) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran per TRIG v(clk0) VAL=$&vh RISE=1 TD={_e(T_RIPPLE0)} "
        f"TARG v(clk0) VAL=$&vh RISE=2 TD={_e(T_RIPPLE0)}",
        f"meas tran t_ur WHEN v(xdut.up)=$&vh RISE=last TD={_e(T_RIPPLE0)}",
        f"meas tran t_uf WHEN v(xdut.up)=$&vh FALL=last TD={_e(T_RIPPLE0)}",
        f"meas tran t_dr WHEN v(xdut.dn)=$&vh RISE=last TD={_e(T_RIPPLE0)}",
        f"meas tran t_df WHEN v(xdut.dn)=$&vh FALL=last TD={_e(T_RIPPLE0)}",
        f"meas tran nb_avg AVG v(iref) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran pb_avg AVG v(xdut.pb) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran i_dd_a AVG i(Vavdd) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
    ]
    analyses += spacing_lines(T_RIPPLE0)
    measure["perr"] = "perr"
    m("w_up", "t_uf-t_ur")
    m("w_dn", "t_df-t_dr")
    # ---- gain at the locked point ---------------------------------------
    analyses += [
        f"meas tran pk1 TRIG v(clk0) VAL=$&vh RISE=1 TD={_e(T_K0)} "
        f"TARG v(clk0) VAL=$&vh RISE={N_KPER + 1} TD={_e(T_K0)}",
        f"meas tran vctl1 AVG v(vctl) FROM={_e(T_K0)} TO={_e(T_K1)}",
        f"meas tran pk2 TRIG v(clk0) VAL=$&vh RISE=1 TD={_e(T_K2)} "
        f"TARG v(clk0) VAL=$&vh RISE={N_KPER + 1} TD={_e(T_K2)}",
        f"meas tran vctl2 AVG v(vctl) FROM={_e(T_K2)} TO={_e(T_K3)}",
        f"meas tran dvj AVG v(vctl) FROM={_e(T_INJ0)} TO={_e(T_INJ1)}",
    ]
    m("f_free1", f"{N_KPER}/pk1")
    m("f_free2", f"{N_KPER}/pk2")
    m("dv_free", "vctl2-vctl1")
    m("kvco", f"({N_KPER}/pk2-{N_KPER}/pk1)/(vctl2-vctl1)")
    m("dv_inj", f"dvj-vctl1")
    # ---- filter as modelled at this corner -------------------------------
    analyses += [
        f"meas tran vr AVG v(cr_a) FROM={_e(T_RIPPLE0)} TO={_e(T_RIPPLE1)}",
        f"meas tran vc1_0 FIND v(cc1) AT={_e(T_C0)}",
        f"meas tran vc1_1 FIND v(cc1) AT={_e(T_C1)}",
        f"meas tran vc2_0 FIND v(cc2) AT={_e(T_C0)}",
        f"meas tran vc2_1 FIND v(cc2) AT={_e(T_C1)}",
    ]
    m("r_lf", "vr/10e-6")
    m("c1", f"{_e(I_CAL)}*{_e(T_C1 - T_C0)}/(vc1_1-vc1_0)")
    m("c2", f"{_e(I_CAL)}*{_e(T_C1 - T_C0)}/(vc2_1-vc2_0)")
    # ---- noise calibration at the locked operating point -----------------
    analyses += [
        "alter vcctl dc = $&vctl_avg",
        "alter vcal dc = $&vin_op",
        "alter vnbcal dc = $&nb_avg",
        "alter vpbcal dc = $&pb_avg",
        "op",
        "let i_up = i(Vcup)", "let i_dn = -i(Vcdn)",
        "noise v(oc_p,oc_n) ical dec 10 1meg 1g",
        "setplot noise1",
        "let s_in_1m = inoise_spectrum[0]^2",
        "let s_in_10m = inoise_spectrum[10]^2",
        "let s_in_100m = inoise_spectrum[20]^2",
        "setplot tran1",
        "let i_up = op1.i_up", "let i_dn = op1.i_dn",
        "let s_in_1m = noise1.s_in_1m",
        "let s_in_10m = noise1.s_in_10m",
        "let s_in_100m = noise1.s_in_100m",
    ]
    measure.update({"s_in_1m": "s_in_1m", "s_in_10m": "s_in_10m", "s_in_100m": "s_in_100m", "i_up": "i_up", "i_dn": "i_dn"})
    # ---- supply current of the loop in lock ------------------------------
    m("i_dd", "-i_dd_a")

    checks["locked"] = {"min": 1, "description": (
        "L4 in the final 64 comparison cycles before the reference step requires pump pulses under "
        "3.5 ns, mean period within 500 ppm, comparison phase within 2 ns and no slip")}
    checks["pulse_ok_post"] = {"min": 1, "description": "no wide pump pulse after the step until hold-off"}
    for name in ("slips0", "slips1"):
        checks[name] = {"max": 0.5, "description": "no cycle slip inside the phase-error window"}
    checks["f_err_ppm"] = {"min": -PERIOD_TOL_PPM, "max": PERIOD_TOL_PPM, "description": (
        "every 256-period CLK0 mean in the pre-step phase window within 500 ppm of 8 ns")}
    checks["dt0_maxabs"] = {"max": PHASE_TOL, "description": (
        "every comparison phase error over the 64 cycles before the step within "
        "+/- 2 ns (a quarter of the 125 MHz unit interval)")}
    checks["perr"] = {"max": 100e-12, "description": (
        "largest deviation of one adjacent buffered-phase interval from T/8 in lock "
        "(DR-0002 M7 limit, 100 ps)")}
    provenance = "schematic" if not r_zero else "schematic (negative control: loop-filter resistor 0 ohm)"
    return {
        "name": "clk-mult-lock",
        "description": (
            "Closed loop of the 125 MHz clock multiplier (DR-0005): lock from an unlocked "
            "start at the selected clamp voltage, comparison phase error, ripple, "
            "pump currents, the response to a reference phase step, the oscillator gain at "
            "the lock point, the filter as modelled and the delay cell's output-referred "
            "noise there."),
        "claim": (
            "None -- closed-loop schematic evidence for DR-0005. Interim per spec 2.3; it "
            "scores no row and does not claim row 13."),
        "netlist": "clk_mult_lock.spice",
        "subckts": [VCO, PLL],
        "netlist_provenance": provenance,
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "params": LOCK_PARAMS,
        "analyses": analyses,
        "options": ["method=gear", "reltol=1e-4", "abstol=1e-11"],
        "measure": measure,
        "checks": checks,
        "evidence": {"record_kind": "corner-matrix", "extra": {
            "Oscillator": "design/clock_multiplier/vco.spice, 4-stage differential ring, 8 phases",
            "Loop": "design/clock_multiplier/pll.spice: PFD, 3.125 uA charge pump, 25 kohm + 68 pF + 6.8 pF filter, /2 and /5",
            "Reference": f"ideal 50 MHz CMOS clock, 0.5 ns edges, 50 % duty; {STEP * 1e9:g} ns phase step at {T_STEP * 1e6:g} us",
            "Bias": "ideal 50 uA into IREF; every other current is mirrored on chip",
            "Lock criterion": "L4 in the final 64 comparison cycles before the reference step; acquisition time is not measured",
            "Per-point table columns": "t_wide_last_rel,dt0_mean,dt0_maxabs,vctl_avg,vctl_pp,t_mean,f_err_ppm,"
                                       "e_pos,t_settle,kvco,r_lf,c1,c2,i_up,i_dn,s_in_10m",
        }},
    }


def lock_fragment(vc_start: float, r_zero: bool = False) -> str:
    lines = [
        "* clk-mult-lock -- closed-loop lock bench (DR-0005, issue #131)",
        "*",
        "* Netlist FRAGMENT. The harness supplies the models, corner sections, the design",
        "* (design/clock_multiplier/vco.spice and pll.spice, named in tb.json's \"subckts\"),",
        "* .temp, the .control block and .end. Parameters from the harness: vdd_val, vdd_nom,",
        "* temp_c.",
        "*",
        "* Every source starts at zero and the supply ramps in 20 ns: the ring starts from its",
        f"* quiet state. Both filter nodes are clamped to {vc_start:g} V until RST_N releases",
        "* at 50 ns. See gen_tb.py for the observation windows.",
        "",
    ] + circuit(freeze_vctl=vc_start)
    if r_zero:
        lines.append("* NEGATIVE CONTROL: the filter resistor is a short in the design variant")
    return "\n".join(lines) + "\n"


def rising_crossings(signal: str, name: str, window: str, limit: int | None = None) -> list[str]:
    """Extract chronological, interpolated crossings on the adaptive time grid.

    ngspice rounds a control-block `meas WHEN` result before storing its
    scalar. Interpolate directly so this rounding cannot set the jitter floor.
    `ta` and `tb` are the two endpoint times of each transient interval.
    """
    count = f"n_{name}"
    lines = [
        *crossing_times(signal, "vh", rising=True),
        f"let take = crossing & ({window})",
        f"let {count} = floor(mean(take)*ns+0.5)",
    ]
    if limit is not None:
        lines.append(f"let {count} = min({count},{limit})")
    return lines + [
        # Ordered interval indices, with all non-crossings sorted last.
        "let order = sortorder(vector(ns)+(1-take)*ns)",
        f"let {name} = -unitvec(max(1,{count}))",
        "let k = 0", f"while k < {count}", f"  let {name}[k] = cross_t[order[k]]",
        "  let k = k+1", "end",
    ]


def jitter_lock_lines(n: int) -> list[str]:
    """Qualify the interval between the first and last *measured* CLK0 edges.

    Interpolate each rising divider crossing once. Include a comparison period
    on either side so an edge just inside a boundary can have its partner just
    outside. Each scored edge of either divider needs exactly one partner in
    its half-period neighborhood; a missed or extra comparison is a slip.
    """
    lines = [
        "meas tran g_win MAX v(g) FROM=$&start_t TO=$&end_t",
        f"let f_err_ppm = ((end_t-start_t)/({n - 1}*{_e(T_CLK)})-1)*1e6",
    ]
    padded = f"(cross_t >= start_t-{_e(T_CMP)}) & (cross_t <= end_t+{_e(T_CMP)})"
    for sig in ("refd", "fb"):
        lines += rising_crossings(f"xdut.{sig}", f"{sig}_t", padded)
    lines += ["let phase_max = -1", "let slips = 0"]
    for sig, other in (("refd", "fb"), ("fb", "refd")):
        lines += [
            "let k = 0", "let previous_edge = start_t", f"while k < n_{sig}_t", f"  let edge = {sig}_t[k]",
            "  if (edge >= start_t) & (edge <= end_t)",
            f"    if edge-previous_edge > {_e(1.5 * T_CMP)}", "      let slips = slips+1", "    end",
            "    let previous_edge = edge", f"    let delta = abs({other}_t-edge)",
            f"    let partners = mean(delta < {_e(T_CMP / 2)})*length(delta)",
            "    if abs(partners-1) > 0.5", "      let slips = slips+1", "    else",
            "      let phase_max = max(phase_max,vecmin(delta))", "    end",
            "  end", "  let k = k+1", "end",
            # Also catch a comparison clock that stops before the last CLK0 edge.
            f"if end_t-previous_edge > {_e(1.5 * T_CMP)}",
            "  let slips = slips+1", "end",
        ]
    lines += [f"let locked = (g_win < 0.5) & (abs(f_err_ppm) <= {PERIOD_TOL_PPM}) & "
              f"(phase_max >= 0) & (phase_max <= {_e(PHASE_TOL)}) & (slips = 0)"]
    return lines


def jitter_manifest(tmax: float = JIT_TMAX, seed: int = JIT_SEED, *, free: bool = False) -> dict:
    n = JIT_N
    analyses = [tran_line(tmax, free=free), *half_supply(), *sample_intervals()]
    measure: dict[str, str] = {}
    checks: dict[str, dict] = {}

    def m(name: str, expr: str) -> None:
        analyses.append(f"let {name} = {expr}")
        measure[name] = name

    # Leave jitter absent if the oscillator did not supply a complete window.
    if not free:
        analyses += [*last_wide_pulse_lines(), "let locked = 0"]
        measure["t_wide_last"] = "t_wide_last"
    analyses += [
        *rising_crossings("clk0", "tj", f"cross_t >= {_e(JIT_T_W0)}", limit=n),
        f"if n_tj = {n}", "let start_t = tj[0]", f"let end_t = tj[{n - 1}]",
    ]
    if not free:
        analyses += jitter_lock_lines(n)
        measure.update({name: name for name in ("locked", "f_err_ppm", "phase_max", "slips")})
    analyses += fitted_grid_lines(n)
    m("jit8_pp", "vecmax(r)-vecmin(r)")
    m("jit8_rms", "sqrt(mean(r*r))")
    m("per_fit_ps", "(per-8e-9)*1e12")
    analyses += [
        f"let dper = tj[1,{n - 1}] - tj[0,{n - 2}]",
        "let dper0 = dper - mean(dper)",
    ]
    m("per_rms", "sqrt(mean(dper0*dper0))")
    m("per_pp", "vecmax(dper)-vecmin(dper)")
    analyses += [
        "meas tran vctl_avg AVG v(vctl) FROM=$&start_t TO=$&end_t",
        "meas tran vctl_pp PP v(vctl) FROM=$&start_t TO=$&end_t",
        "end",
    ]
    measure.update({"vctl_avg": "vctl_avg", "vctl_pp": "vctl_pp"})
    checks["locked"] = {"min": 1, "description": (
        "L4 over the scored CLK0 edges: pump pulses under 3.5 ns, mean period within 500 ppm, "
        "each comparison phase error within 2 ns and no slip")}
    checks["jit8_pp"] = {"max": 0.30e-9, "description": (
        "peak-to-peak residual of the 125 MHz clock's 50 % crossings against the fitted "
        "8 ns grid over 2047 periods (row 13's definition on CLK0), against the 0.30 ns "
        "DR-0002 M7 allocation for the oscillator inside the loop bandwidth; this is "
        "the multiplier's contribution only, not row 13 at the MDI")}
    return {
        "name": "clk-mult-jitter",
        "description": (
            "Jitter of the locked 125 MHz clock (DR-0005): output-referred thermal noise "
            "of each delay cell injected across its differential output; "
            "2047 periods of CLK0 scored against the fitted timing grid."),
        "claim": (
            "None -- closed-loop schematic evidence for DR-0005, the multiplier's "
            "contribution to row 13's jitter only. Interim per spec 2.3; it scores no row "
            "and does not claim row 13."),
        "netlist": "clk_mult_jitter.spice",
        "subckts": [VCO, PLL],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "params": JIT_PARAMS,
        "analyses": analyses,
        "options": [f"seed={seed}", "method=gear", "reltol=1e-4", "abstol=1e-11"],
        "measure": measure,
        "checks": {} if free else checks,
        "evidence": {"record_kind": "corner-matrix", "extra": {
            "Noise": f"Seed {seed}, independent Gaussian samples every {JIT_NT * 1e12:g} ps across each phase pair, NA = sqrt(S1/(2 NT)); "
                     "S1 is the estimated differential current density at the lock point",
            "Window": "2047 periods of CLK0 from 10 us, residuals against the fitted grid (phase and period)",
            "Per-point table columns": "jit8_pp,jit8_rms,per_fit_ps,per_rms,per_pp,vctl_avg,vctl_pp",
        }},
    }


def jitter_fragment(freeze_vctl: float, na: float, *, free: bool = False) -> str:
    lines = [
        "* clk-mult-jitter -- locked-clock jitter bench (DR-0005, issue #131)",
        "*",
        "* Netlist FRAGMENT. The harness supplies the models, corner sections, the design",
        "* (design/clock_multiplier/vco.spice and pll.spice, named in tb.json's \"subckts\"),",
        "* .temp, the .control block and .end. Parameters from the harness: vdd_val, vdd_nom,",
        "* temp_c. The manifest sets the seed and maximum timestep.",
        "*",
        "* The loop starts from the estimated lock voltage (clamped until RST_N releases).",
        "* The window opens at 10 us. Each delay cell's differential",
        "* output has one sampled Gaussian current source. NA = 0 selects the noise-off control.",
        "",
    ] + circuit(freeze_vctl=freeze_vctl, with_step=False, t_stop=jitter_stop(free), na=na, noise=True, release=not free)
    if free:
        lines.append("* FREE-RUNNING CONTROL: RST_N stays low and both filter nodes stay clamped.")
    return "\n".join(lines) + "\n"


def write(directory: Path, manifest: dict, fragment: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (directory / manifest["netlist"]).write_text(fragment)


#: The lock bench's corner set: the nominal point, both gain extremes of the
#: oscillator record (sim/vco-tuning/records/20261227-165121-de4e222.md) and the
#: slow cold point whose oscillator starts at 3 MHz, then the four passive
#: corners of spec 2.1 at the nominal point (the loop filter is the only
#: resistor-capacitor network in the block). ``vc_target`` is that record's
#: control voltage at 125 MHz without the phase buffers; the clamp sits a
#: little below the buffered ring's lock point, which the run measures.
LOCK_POINTS = [
    ("tt", 27, 3.3, "tt_27c_3.30v", 1.51924),
    ("ff", -40, 3.63, "ff_-40c_3.63v", 1.18118),
    ("ss", 125, 3.63, "ss_125c_3.63v", 2.03702),
    ("ss", -40, 2.97, "ss_-40c_2.97v", 1.64193),
    ("res_ff", 27, 3.3, "tt_27c_3.30v", 1.51924),
    ("res_ss", 27, 3.3, "tt_27c_3.30v", 1.51924),
    ("mimcap_ff", 27, 3.3, "tt_27c_3.30v", 1.51924),
    ("mimcap_ss", 27, 3.3, "tt_27c_3.30v", 1.51924),
]
JIT_POINTS = LOCK_POINTS[:4]
#: Oscillator gain at 125 MHz from the same record, Hz/V, by point.
KVCO = {"tt_27c_3.30v": 162.086e6, "ff_-40c_3.63v": 291.291e6,
        "ss_125c_3.63v": 83.7052e6, "ss_-40c_2.97v": 168.059e6}
BUFFER_SHIFT = 0.24  # the buffered ring runs 24 % slow at the record's voltage (tt, 1.52 V)


def clamp_voltage(vc_target: float, kvco_hz: float) -> float:
    """Start voltage of the unlocked clamp: the buffered ring's lock point as
    first estimated from the record (``vc_target`` plus the 24 % shift divided
    by the record's gain), a little under it."""
    return vc_target + BUFFER_SHIFT * 125e6 / kvco_hz - 0.02


def generate(sim: Path = SIM, vc0: float = None, na: float = None) -> None:
    write(sim / "clk-mult-lock" / "testbench",
          lock_manifest(), lock_fragment(clamp_voltage(1.51924, KVCO["tt_27c_3.30v"])))
    vc0 = clamp_voltage(1.51924, KVCO["tt_27c_3.30v"]) if vc0 is None else vc0
    na = math.sqrt(S_IN_TT / (2 * JIT_NT)) if na is None else na
    write(sim / "clk-mult-jitter" / "testbench",
          jitter_manifest(), jitter_fragment(vc0, na))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--vc0", type=float, default=None, help="clamp voltage of the committed jitter deck")
    parser.add_argument("--na", type=float, default=None, help="Gaussian current standard deviation of the committed jitter deck")
    args = parser.parse_args(argv)
    generate(vc0=args.vc0, na=args.na)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
