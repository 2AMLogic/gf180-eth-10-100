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

``clk-mult-lock`` -- one long transient per point, starting unlocked with both
filter capacitors at the specified start voltage:

* a pulse-width discriminator (``Bgl``): ``g`` is high while ``RST_N`` is low
  or while an UP or DN pulse has lasted ``lock_tol`` (the pulse
  charges a capacitor whose voltage passes a threshold after ``lock_tol``); ``t_wide_last``, the last falling
  edge of ``g``, is one of the three inputs of the lock time below;
* the lock time: over every comparison slot from the reset release to the
  reference step, each slot's paired phase error, every 256-period CLK0 mean
  bounded by crossings in that interval and every wide pump pulse. ``lock_hold``
  is the length of the final interval before the step in which all three meet
  L4 (2 ns, 500 ppm, no wide pulse, no slip) and ``lock_time`` the time from
  the reset release to its start. The loop counts as locked when the interval
  is at least ``LOCK_HOLD`` long;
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

The step time is a ``Times`` of its own per unit: the committed deck is the
near-lock bench (``T_STEP``) and the 0.9 V slow-cold start runs with
``T_STEP_SLOW``, the pump slew from the control range's floor to the lock point.

``clk-mult-jitter`` -- the same loop started from the locked control voltage
(a clamp released at 50 ns), with seeded Gaussian current sources across each
delay cell’s differential output (one white at the thermal density, and filtered
ones that give the flicker spectrum; densities from the noise calibration,
``noise_cal_manifest``), the 50 % crossings of CLK0 over 2047 periods and the
residuals against the fitted timing grid (row 13's definition, applied to the
multiplier's clock; frequency offset from 8 ns reported separately). ``na`` 0 is the noise-off numerical-floor control. The timestep is
not what limits the adaptive step (a 100 ps and a 200 ps bound give the same
step count at ``reltol`` 1e-4), so the tighter control is ``reltol`` 1e-4
against the nominal 1e-3: ``fine`` repeats the nominal realization and
``floorfine`` the floor at the tighter tolerance.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import NamedTuple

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
T_STEP = 20e-6         # reference phase step of the near-lock bench (the TT loop locks in about 7 us
                       # from its clamp, which sits 0.1 V under the lock point)
T_STEP_SLOW = 52e-6    # ... of the 0.9 V start: about 1 V of pump slew, then the pull-in (it locked
                       # at 41 us, record 20261228-195347-671acc1, so the step leaves the hold)
LOCK_HOLD = 5e-6       # a sustained L4 interval of this length before the step defines lock
STEP = 1.5e-9
N_PRE = 64             # comparison cycles read before the step
N_POST = 128           # comparison cycles read after the step
HOLD_AFTER_STEP = 12e-6  # the loop is held off (RST_N low) from this long after the step
N_LOCK_PER = 256       # CLK0 periods per frequency estimate
N_KPER = 128           # CLK0 periods per gain measurement
LOCK_TMAX = 100e-12
RELTOL = 1e-3          # ngspice's default; the adaptive step, not tmax, sets the step count
RELTOL_FINE = 1e-4     # the tighter-tolerance control of the jitter deck
R_WIDTH, R_LENGTH = 2e-6, 16.1e-6  # the filter resistor as drawn (25 kohm at 25 C)
# jitter deck
JIT_T_W0 = 12e-6       # the window starts at the first CLK0 edge after this: the loop has settled
JIT_N = 2048           # 2047 periods
JIT_NT = 100e-12       # Gaussian sample-and-hold interval
JIT_SEED = 131001      # first realization, also used for the TT tolerance controls
JIT_TMAX = 50e-12
JIT_CAPTURE_MARGIN = 0.3e-6
# The harness exports scalar numbers. This out-of-domain wire value denotes a
# conditional quantity with no sample. The campaign omits it from measurements.
UNAVAILABLE = -1e30
FREE_MIN_HZ = 100e6    # the TT control runs at about 115 MHz at the start bias
#: Delay cell's noise calibration at each point's locked operating point, A^2/Hz
#: across the differential port, from noise record NOISE_RECORD (the ``noise``
#: group of campaign.py): the thermal (all but flicker) density at 10 MHz, and
#: the flicker density at 1 MHz and 100 MHz that fixes its power law.
#: sim/tests/test_clk_mult.py holds these to the record.
NOISE_RECORD = "20261229-040455-610656c-noise"
S_TH_LOCK = {"tt_27c_3.30v": 2.5801e-24, "ff_-40c_3.63v": 1.9811e-24,
             "ss_125c_3.63v": 3.1861e-24, "ss_-40c_2.97v": 2.4473e-24}
S_FL_LOCK = {"tt_27c_3.30v": (9.9444e-24, 1.2114e-25),
             "ff_-40c_3.63v": (7.2267e-24, 8.8108e-26),
             "ss_125c_3.63v": (1.1649e-23, 1.4151e-25),
             "ss_-40c_2.97v": (1.3212e-23, 1.6089e-25)}
#: Flicker synthesis: seeded white currents through one-pole low-passes, one per
#: decade, summed into the port. The corner frequencies and the band over which
#: the sum is fitted to the power law (below it the 16 us window and the loop
#: remove the noise; above it flicker is under 5 % of the thermal density).
FL_CORNERS = (1e4, 1e5, 1e6, 1e7, 1e8, 1e9)
FL_BAND = (3e4, 3e8)
FL_R = 1e6             # the filter's resistor: keeps the node voltages well above vntol


def flicker_alpha(s_1m: float, s_100m: float) -> float:
    """Exponent of ``S(f) = S(1 MHz) (f / 1 MHz)^-alpha``."""
    return math.log10(s_1m / s_100m) / 2


def band_frequencies() -> list[float]:
    lo, hi = (math.log10(f) for f in FL_BAND)
    return [10 ** (lo + (hi - lo) * k / 200) for k in range(201)]


def lorentzians(weights: tuple, f: float, poles: tuple = FL_CORNERS) -> float:
    return sum(w / (1 + (f / fc) ** 2) for w, fc in zip(weights, poles, strict=True))


def flicker_weights(s_1m: float, s_100m: float) -> tuple[float, ...]:
    """Low-frequency density of each filtered source, A^2/Hz: proportional to
    ``fc^-alpha``, scaled so the sum's geometric mean over FL_BAND is the target's."""
    alpha = flicker_alpha(s_1m, s_100m)
    shape = tuple((fc / 1e6) ** -alpha for fc in FL_CORNERS)
    logs = [math.log(s_1m * (f / 1e6) ** -alpha / lorentzians(shape, f)) for f in band_frequencies()]
    scale = math.exp(sum(logs) / len(logs))
    return tuple(scale * w for w in shape)


def flicker_error(s_1m: float, s_100m: float) -> float:
    """Largest relative departure of the synthesized flicker density from the
    power law over FL_BAND (sample-and-hold droop apart)."""
    alpha, weights = flicker_alpha(s_1m, s_100m), flicker_weights(s_1m, s_100m)
    return max(abs(lorentzians(weights, f) / (s_1m * (f / 1e6) ** -alpha) - 1) for f in band_frequencies())


def white_sigma(density: float) -> float:
    """Standard deviation of an NT sample-and-hold current of one-sided density ``density``."""
    return math.sqrt(density / (2 * JIT_NT))


class Times(NamedTuple):
    """Every window of the lock bench, placed from the reference step time."""

    t_step: float

    @property
    def t_hold(self) -> float:
        return self.t_step + HOLD_AFTER_STEP

    @property
    def t_k0(self) -> float:
        return self.t_hold + 0.5e-6

    @property
    def t_k1(self) -> float:
        return self.t_hold + 2e-6

    @property
    def t_inj0(self) -> float:
        return self.t_hold + 2e-6

    @property
    def t_inj1(self) -> float:
        return self.t_hold + 4e-6

    @property
    def t_k2(self) -> float:
        return self.t_hold + 4.5e-6

    @property
    def t_k3(self) -> float:
        return self.t_hold + 6e-6

    @property
    def t_c0(self) -> float:
        return self.t_hold + 5.1e-6

    @property
    def t_c1(self) -> float:
        return self.t_hold + 6.4e-6

    @property
    def t_stop(self) -> float:
        return self.t_hold + 6.6e-6

    @property
    def n_acq(self) -> int:
        """Comparison slots between the reset release and the step."""
        return int((self.t_step - T_RST) // T_CMP)

    @property
    def t_acq0(self) -> float:
        """Start of the acquisition slot grid: whole comparison slots ending
        exactly at the step, on the grid of the final 64-slot L4 window."""
        return self.t_step - self.n_acq * T_CMP


TIMES = Times(T_STEP)
I_INJ = I_CAL = 1e-6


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


def pwl(points: list[tuple[float, float]]) -> str:
    return "PWL(" + " ".join(f"{_e(t)} {v}" for t, v in points) + ")"


def noise_sources(na: float, flicker: tuple = ()) -> list[str]:
    """Per differential calibration port: one white (thermal) Gaussian current
    of standard deviation ``na`` and, with ``flicker`` weights, one filtered
    Gaussian current per FL_CORNERS entry, all independent."""
    drive = f"trrandom(2 {_e(JIT_NT)} 0 {_e(na)} 0)" if na else "dc 0"
    lines = [f"In{k} ph{k} ph{k + PHASES // 2} {drive}" for k in range(PHASES // 2)]
    for k in range(PHASES // 2):
        for j, (weight, fc) in enumerate(zip(flicker, FL_CORNERS)):
            node = f"nf{k}_{j}"
            lines += [f"Ifl{k}_{j} 0 {node} trrandom(2 {_e(JIT_NT)} 0 {_e(white_sigma(weight))} 0)",
                      f"Rfl{k}_{j} {node} 0 {_e(FL_R)}",
                      f"Cfl{k}_{j} {node} 0 {_e(1 / (2 * math.pi * fc * FL_R))}",
                      f"Gfl{k}_{j} ph{k} ph{k + PHASES // 2} {node} 0 {_e(1 / FL_R)}"]
    return lines


def circuit(freeze_vctl: float | None = None, with_step: bool = True, t_stop: float | None = None,
            na: float = 0.0, noise: bool = False, release: bool = True, tm: Times | None = None,
            flicker: tuple = ()) -> list[str]:
    tm = tm or TIMES
    """The shared circuit: supplies, reference, the multiplier and the
    discriminator. ``freeze_vctl`` clamps both filter nodes to that voltage
    until reset is released. With ``release`` false, reset and the clamp both
    stay asserted for the whole run."""
    if t_stop is None:
        t_stop = tm.t_stop
    lines = [
        "Vavdd avdd 0 " + pwl([(0, 0), (20e-9, "{vdd_val}"), (t_stop + 1e-6, "{vdd_val}")]),
        f"Iref 0 iref DC {_e(IREF)}",
        "Vrst rst_n 0 " + pwl([(0, 0), (T_RST, 0), (T_RST + T_EDGE, "{vdd_val}" if release else 0)]
                              + ([(tm.t_hold, "{vdd_val}"), (tm.t_hold + T_EDGE, 0)] if with_step and release else [])
                              + [(t_stop + 1e-6, (0 if with_step else "{vdd_val}") if release else 0)]),
        "Vref ref 0 " + ref_clock(t_stop, tm.t_step if with_step else None, STEP if with_step else 0.0),
        "Xdut ref iref rst_n avdd 0 vctl vz ph0 ph1 ph2 ph3 ph4 ph5 ph6 ph7 "
        "clk0 clk1 clk2 clk3 clk4 clk5 clk6 clk7 clock_multiplier",
        "* DC path the design has no need for in the bench: the bleed a pad or a test",
        "* buffer would give the node; at 1 Gohm it draws 2 pA at the lock point.",
        "Rbleed vctl 0 1g",
    ]
    if noise:
        lines += noise_sources(na, flicker)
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
            "Iinj 0 vctl " + pwl([(0, 0), (tm.t_inj0, 0), (tm.t_inj0 + 1e-9, I_INJ), (tm.t_inj1, I_INJ),
                                   (tm.t_inj1 + 1e-9, 0), (t_stop + 1e-6, 0)]),
        ]
    half = "{vdd_val/2}"
    lines += [
        "* pulse-width discriminator: g is high in reset and while UP or DN has lasted lock_tol.",
        "* Each pulse charges 1 pF at 1 mA (1 V per ns) and a 10 ps discharge follows its end.",
        "* No delay line: its breakpoints are kept out of the adaptive step.",
        "Eup upc 0 xdut.up 0 1",
        "Edn dnc 0 xdut.dn 0 1",
        f"Bup 0 rup I = v(upc)>{half} ? 1m : -0.1*v(rup)",
        f"Bdn 0 rdn I = v(dnc)>{half} ? 1m : -0.1*v(rdn)",
        "Cup rup 0 1p",
        "Cdn rdn 0 1p",
        f"Bgl g 0 V = (v(rup)>{_e(round(LOCK_TOL * 1e9, 6))}) || (v(rdn)>{_e(round(LOCK_TOL * 1e9, 6))}) "
        "|| (v(rst_n)<0.8) ? 1 : 0",
    ]
    if with_step:
        lines += [
            "* copies of the filter's resistor and capacitors, measured in the same deck",
            "Ircal 0 cr_a 10u",
            "Vrcal cr_b 0 0",
            f"XR cr_a cr_b 0 ppolyf_u_3k r_width={_e(R_WIDTH)} r_length={_e(R_LENGTH)} m=1",
            "Iccal1 0 cc1 " + pwl([(0, 0), (tm.t_c0 - 0.1e-6, 0), (tm.t_c0 - 0.099e-6, I_CAL),
                                    (tm.t_c1 + 0.001e-6, I_CAL), (tm.t_c1 + 0.002e-6, 0), (t_stop + 1e-6, 0)]),
            "XC1 cc1 0 cap_mim_2f0_m3m4_noshield c_width=184u c_length=184.9u m=1",
            "Iccal2 0 cc2 " + pwl([(0, 0), (tm.t_c0 - 0.1e-6, 0), (tm.t_c0 - 0.099e-6, I_CAL),
                                    (tm.t_c1 + 0.001e-6, I_CAL), (tm.t_c1 + 0.002e-6, 0), (t_stop + 1e-6, 0)]),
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
            "* off during the transient (NMOS gate low, PMOS gate at the rail); the",
            "* operating point alters both to the measured bias",
            "Vnbcal nbcal 0 0", "Vpbcal pbcal 0 {vdd_val}",
            "Xpup calvdd 0 nbcal pbcal cup calvdd 0 pll_cp",
            "Xpdn 0 calvdd nbcal pbcal cdn calvdd 0 pll_cp",
            "Vcup cup ctlc 0", "Vcdn cdn ctlc 0",
        ]
    return lines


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


def time_window(start: float, stop: float) -> str:
    return f"(cross_t >= {_e(start)}) & (cross_t < {_e(stop)})"


def comparison_slots(start: float, count: int, tag: str) -> list[str]:
    """Pair divider crossings in fixed comparison slots. Missing or extra edges
    invalidate their own slot without shifting the subsequent pairs."""
    window = time_window(start, start + count * T_CMP)
    lines = []
    for sig in ("refd", "fb"):
        edges = f"{sig}_edges"
        lines += rising_crossings(f"xdut.{sig}", edges, window)
        lines.append(f"let {sig}_slot = floor(({edges}-{_e(start)})/{_e(T_CMP)})")
    return lines + [
        f"let dt{tag} = 0*vector({count})", f"let paired{tag} = 0*vector({count})",
        f"let slips{tag} = 0", "let k = 0", f"while k < {count}",
        "  let ref_here = (refd_slot = k)", "  let fb_here = (fb_slot = k)",
        "  let nr = floor(mean(ref_here)*length(ref_here)+0.5)",
        "  let nf = floor(mean(fb_here)*length(fb_here)+0.5)",
        f"  let slips{tag} = slips{tag} + abs(nr-1) + abs(nf-1)",
        "  if (nr = 1) & (nf = 1)",
        f"    let dt{tag}[k] = vecmax(fb_edges*fb_here) - vecmax(refd_edges*ref_here)",
        f"    let paired{tag}[k] = 1", "  end", "  let k = k+1", "end",
        f"let pairs{tag} = floor(mean(paired{tag})*{count}+0.5)",
    ]


def pre_step_lock_lines(start: float, tm: Times | None = None) -> list[str]:
    tm = tm or TIMES
    """Score L4 in the final N_PRE slots with every complete 256-period mean."""
    return [
        f"meas tran g_pre MAX v(g) FROM={_e(start)} TO={_e(tm.t_step)}",
        *comparison_slots(start, N_PRE, "0"),
        f"let dt0_mean = {UNAVAILABLE}", f"let dt0_maxabs = {UNAVAILABLE}",
        "if pairs0 > 0", f"  let dt0_mean = mean(dt0)*{N_PRE}/pairs0",
        "  let dt0_maxabs = vecmax(abs(dt0))", "end",
        *rising_crossings("clk0", "clk_pre", time_window(start, tm.t_step)),
        "let locked = 0", f"let t_mean = {UNAVAILABLE}", f"let f_err_ppm = {UNAVAILABLE}",
        "if n_clk_pre > 1",
        # Report the observable period even if a slow clock supplies too few
        # crossings for a full frequency estimate.
        f"  let span = min(n_clk_pre-1,{N_LOCK_PER})",
        "  let periods = (clk_pre[span,n_clk_pre-1] - clk_pre[0,n_clk_pre-1-span])/span",
        "  let fastest = vecmin(periods)", "  let slowest = vecmax(periods)",
        f"  let t_mean = (abs(fastest-{_e(T_CLK)}) > abs(slowest-{_e(T_CLK)}) ? fastest : slowest)",
        f"  let f_err_ppm = (1-t_mean/{_e(T_CLK)})*1e6",
        f"  let locked = (g_pre < 0.5) & (span = {N_LOCK_PER}) & (abs(f_err_ppm) <= {PERIOD_TOL_PPM})"
        f" & (dt0_maxabs <= {_e(PHASE_TOL)}) & (slips0 = 0)",
        "end",
    ]


def acquisition_lines(tm: Times | None = None) -> list[str]:
    tm = tm or TIMES
    """The lock time: the start of the final interval before the step in which
    every comparison slot pairs one REF-DIV and one feedback edge within
    ``PHASE_TOL``, every complete 256-period CLK0 mean lies within
    ``PERIOD_TOL_PPM`` and no pump pulse is wide (``lock_hold``, from the reset
    release; ``lock_time``). A discriminator still high at the step leaves no
    lock. Each 256-period mean is charged to the end of its own window, so
    the interval starts no earlier than the last bad mean."""
    count = tm.n_acq
    return [
        f"meas tran g_acq MAX v(g) FROM={_e(T_RST + T_EDGE)} TO={_e(tm.t_step)}",
        f"meas tran g_at_step FIND v(g) AT={_e(tm.t_step)}",
        *crossing_times("g", "0.5", rising=False),
        f"let take = crossing & (cross_t >= {_e(T_RST - 5e-9)}) & (cross_t < {_e(tm.t_step)})",
        "let t_wide_acq = vecmax(take*cross_t - (1-take))",
        *rising_crossings("clk0", "clk_acq", time_window(T_RST, tm.t_step)),
        *comparison_slots(tm.t_acq0, count, "acq"),
        f"let slot_bad = (1-pairedacq) | (abs(dtacq) > {_e(PHASE_TOL)})",
        f"let t_slot_bad = vecmax(slot_bad*({_e(tm.t_acq0)}+(vector({count})+1)*{_e(T_CMP)}))",
        "let t_freq_bad = 0", f"if n_clk_acq > {N_LOCK_PER}",
        f"  let roll = (clk_acq[{N_LOCK_PER},n_clk_acq-1]-clk_acq[0,n_clk_acq-1-{N_LOCK_PER}])/{N_LOCK_PER}",
        f"  let t_freq_bad = vecmax((abs(roll-{_e(T_CLK)}) > {_e(T_CLK * PERIOD_TOL_PPM * 1e-6)}) *clk_acq[{N_LOCK_PER},n_clk_acq-1])",
        "end",
        f"let t_lock = max(max(t_slot_bad,t_freq_bad),max(t_wide_acq,{_e(T_RST)}))",
        f"let lock_hold = (g_at_step > 0.5 ? 0 : {_e(tm.t_step)}-t_lock)",
        f"let lock_time = (lock_hold > 0 ? t_lock-{_e(T_RST)} : {UNAVAILABLE})",
    ]


def step_response_lines(tm: Times | None = None) -> list[str]:
    tm = tm or TIMES
    """Measure retention per slot and ringing about the pre-step phase baseline."""
    tol = _e(0.05 * STEP)
    return [
        *comparison_slots(tm.t_step, N_POST, "1"),
        *[f"let {name} = {UNAVAILABLE}" for name in ("e_first", "e_pos", "e_neg", "n_ok", "t_settle", "ringing")],
        f"if (pairs0 = {N_PRE}) & (pairs1 = {N_POST})",
        "  let residual = dt1-dt0_mean",
        "  let e_first = residual[0]", "  let e_pos = vecmax(residual)", "  let e_neg = -vecmin(residual)",
        "  let n_ok = 0", "  let side = 0", "  let reversals = 0", "  let k = 0",
        f"  while k < {N_POST}",
        f"    if abs(residual[k]) < {tol}",
        "      let n_ok = n_ok+1",
        "    else",
        "      let n_ok = 0",
        "      let new_side = (residual[k] > 0 ? 1 : -1)",
        "      if side*new_side < 0", "        let reversals = reversals+1", "      end",
        "      let side = new_side", "    end",
        "    let k = k+1", "  end",
        "  let ringing = (reversals >= 2)",
        f"  let t_settle = (n_ok > 0 ? ({N_POST}-n_ok)*{_e(T_CMP)} : -1)", "end",
    ]


def retention_lines(tm: Times | None = None) -> list[str]:
    tm = tm or TIMES
    """Look for persistent tracking loss at the end of the closed-loop run."""
    start = tm.t_hold - N_PRE * T_CMP
    return [
        *comparison_slots(start, N_PRE, "late"),
        f"let tracking = pairedlate & (abs(dtlate) <= {_e(PHASE_TOL)})",
        *rising_crossings("clk0", "clk_late", time_window(start, tm.t_hold)),
        "let rate_lost = 1", "if n_clk_late > 1",
        "  let last = n_clk_late-1", "  let periods = clk_late[1,last]-clk_late[0,last-1]",
        f"  let ppm = (1-periods/{_e(T_CLK)})*1e6",
        f"  let rate_lost = (vecmin(ppm) > {PERIOD_TOL_PPM}) | (vecmax(ppm) < -{PERIOD_TOL_PPM})",
        "end", "let post_lost = (vecmax(tracking) = 0) | rate_lost",
    ]


def spacing_lines() -> list[str]:
    """Worst adjacent spacing in *every complete CLK0 cycle* of the L4 window.
    Anchor the phase sequence on CLK0. Both wraparound neighbors then belong to
    the same measured period, independent of where the observation starts."""
    phases = " ".join(f"clk{k}" for k in range(1, PHASES))
    crossings = rising_crossings("$ph", "phase_t", "(cross_t >= clk_pre[0]) & (cross_t < clk_pre[cycles])")
    return [
        "let spacing_complete = 0", f"let perr = {UNAVAILABLE}", "if n_clk_pre > 1",
        "  let cycles = n_clk_pre-1", "  let begin = clk_pre[0,cycles-1]", "  let finish = clk_pre[1,cycles]",
        "  let ideal = (finish-begin)/8", "  let prev = begin", "  let worst = 0", "  let spacing_complete = 1",
        f"  foreach ph {phases}",
        *[f"    {line}" for line in crossings],
        "    if n_phase_t = cycles",
        "      if (vecmin(phase_t-begin) < 0) | (vecmin(finish-phase_t) <= 0)",
        "        let spacing_complete = 0", "      end",
        "      let worst = max(worst,vecmax(abs(phase_t-prev-ideal)))",
        "      let prev = phase_t", "    else", "      let spacing_complete = 0", "    end",
        "  end",
        "  if spacing_complete", "    let perr = max(worst,vecmax(abs(finish-prev-ideal)))",
        "  end", "end",
    ]


def pulse_width_lines(signal: str, start: float, tm: Times | None = None) -> list[str]:
    tm = tm or TIMES
    """Last pulse with both half-supply crossings in the qualification window."""
    window = time_window(start, tm.t_step)
    return [
        *crossing_times(f"xdut.{signal}", "vh", rising=False),
        f"let take = crossing & ({window})", "let fall = vecmax(take*cross_t - (1-take))",
        *crossing_times(f"xdut.{signal}", "vh", rising=True),
        f"let take = crossing & (cross_t >= {_e(start)}) & (cross_t < fall)",
        "let rise = vecmax(take*cross_t - (1-take))",
        f"let w_{signal} = (rise >= 0 ? fall-rise : {UNAVAILABLE})",
    ]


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
    return capture if free else JIT_T_W0 + JIT_N * T_CLK + JIT_CAPTURE_MARGIN


def tran_line(tmax: float, *, free: bool = False) -> str:
    """The jitter deck's analysis; ``tmax`` is the per-unit timestep control."""
    return f"tran 100p {_e(jitter_stop(free))} 0 {_e(tmax)}"


LOCK_PARAMS = {"iref": _e(IREF), "t_step": _e(TIMES.t_step), "step": _e(STEP), "lock_tol": _e(LOCK_TOL)}
JIT_PARAMS = {"iref": _e(IREF), "lock_tol": _e(LOCK_TOL)}


def lock_manifest(tm: Times | None = None, r_zero: bool = False) -> dict:
    tm = tm or TIMES
    analyses = [f"tran 200p {_e(tm.t_stop)} 0 {_e(LOCK_TMAX)}"]
    measure: dict[str, str] = {}
    checks: dict[str, dict] = {}

    def m(name: str, expr: str) -> None:
        analyses.append(f"let {name} = {expr}")
        measure[name] = name

    analyses += half_supply() + sample_intervals() + last_wide_pulse_lines()
    measure["t_wide_last"] = "t_wide_last"
    m("t_wide_last_rel", f"(t_wide_last < 0 ? -1 : t_wide_last-{_e(T_RST)})")
    # ---- acquisition: the lock time ------------------------------------
    analyses += acquisition_lines(tm)
    measure.update({name: name for name in ("lock_hold", "lock_time")})
    start = tm.t_step - N_PRE * T_CMP
    interval = f"FROM={_e(start)} TO={_e(tm.t_step)}"
    analyses += pre_step_lock_lines(start, tm)
    measure.update({name: name for name in ("locked", "pairs0", "slips0", "dt0_mean", "dt0_maxabs", "t_mean", "f_err_ppm")})
    # ---- step response ------------------------------------------------
    analyses.append(f"meas tran g_post MAX v(g) FROM={_e(tm.t_step)} TO={_e(tm.t_hold - 0.1e-6)}")
    m("pulse_ok_post", "(g_post < 0.5)")
    analyses += step_response_lines(tm) + retention_lines(tm)
    measure.update({name: name for name in ("pairs1", "slips1", "post_lost", "ringing", "e_first", "e_pos",
                                              "e_neg", "n_ok", "t_settle")})
    m("settle_window", _e(N_POST * T_CMP))
    # ---- ripple, pump, period, spacing ---------------------------------
    analyses += [
        f"meas tran vctl_avg AVG v(vctl) {interval}",
        f"meas tran vctl_pp PP v(vctl) {interval}",
        f"meas tran vin_op AVG v(ph0) {interval}",
        f"meas tran nb_avg AVG v(iref) {interval}",
        f"meas tran pb_avg AVG v(xdut.pb) {interval}",
        f"meas tran i_dd_a AVG i(Vavdd) {interval}",
        *spacing_lines(), *pulse_width_lines("up", start, tm), *pulse_width_lines("dn", start, tm),
    ]
    measure.update({name: name for name in ("vctl_avg", "vctl_pp", "spacing_complete", "perr", "w_up", "w_dn")})
    # ---- gain at the locked point ---------------------------------------
    for k, lo, hi in ((1, tm.t_k0, tm.t_k1), (2, tm.t_k2, tm.t_k3)):
        analyses += [
            f"meas tran vctl{k} AVG v(vctl) FROM={_e(lo)} TO={_e(hi)}",
            *rising_crossings("clk0", "gain_edges", time_window(lo, hi), limit=N_KPER + 1),
            f"let f_free{k} = {UNAVAILABLE}", f"if n_gain_edges > {N_KPER}",
            f"  let f_free{k} = {N_KPER}/(gain_edges[{N_KPER}]-gain_edges[0])", "end",
        ]
        measure[f"f_free{k}"] = f"f_free{k}"
    analyses.append(f"meas tran dvj AVG v(vctl) FROM={_e(tm.t_inj0)} TO={_e(tm.t_inj1)}")
    m("dv_free", "vctl2-vctl1")
    m("gain_complete", "(f_free1 > 0) & (f_free2 > 0) & (abs(dv_free) > 0)")
    analyses += [f"let kvco = {UNAVAILABLE}", "if gain_complete",
                 "  let kvco = (f_free2-f_free1)/dv_free", "end"]
    measure["kvco"] = "kvco"
    m("dv_inj", "dvj-vctl1")
    # ---- filter as modelled at this corner -------------------------------
    analyses += [
        f"meas tran vr AVG v(cr_a) {interval}",
        f"meas tran vc1_0 FIND v(cc1) AT={_e(tm.t_c0)}",
        f"meas tran vc1_1 FIND v(cc1) AT={_e(tm.t_c1)}",
        f"meas tran vc2_0 FIND v(cc2) AT={_e(tm.t_c0)}",
        f"meas tran vc2_1 FIND v(cc2) AT={_e(tm.t_c1)}",
    ]
    m("r_lf", "vr/10e-6")
    m("c1", f"{_e(I_CAL)}*{_e(tm.t_c1 - tm.t_c0)}/(vc1_1-vc1_0)")
    m("c2", f"{_e(I_CAL)}*{_e(tm.t_c1 - tm.t_c0)}/(vc2_1-vc2_0)")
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
    checks["lock_hold"] = {"min": LOCK_HOLD, "description": (
        f"the final interval before the reference step in which every comparison slot pairs within "
        f"2 ns with no slip, every 256-period CLK0 mean is within 500 ppm and no pump pulse is wide "
        f"is at least {LOCK_HOLD * 1e6:g} us long (lock time = step time - this interval - reset release)")}
    checks["pulse_ok_post"] = {"min": 1, "description": "no wide pump pulse after the step until hold-off"}
    checks["post_lost"] = {"max": 0, "description": "phase and clock rate show no sustained loss over the final 64 slots before hold-off"}
    checks["ringing"] = {"max": 0, "description": "fewer than two step-response reversals across the 5% settling band"}
    checks["gain_complete"] = {"min": 1, "description": "128 periods in both gain windows and a nonzero control-voltage change"}
    checks["spacing_complete"] = {"min": 1, "description": "all eight phases captured over complete pre-step CLK0 cycles"}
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
            "start at the selected clamp voltage, the lock time, comparison phase error, ripple, "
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
        "params": {**LOCK_PARAMS, "t_step": _e(tm.t_step)},
        "analyses": analyses,
        "options": ["method=gear", f"reltol={RELTOL:g}", "abstol=1e-11"],
        "measure": measure,
        "checks": checks,
        "evidence": {"record_kind": "corner-matrix", "extra": {
            "Oscillator": "design/clock_multiplier/vco.spice, 4-stage differential ring, 8 phases",
            "Loop": "design/clock_multiplier/pll.spice: PFD, 3.125 uA charge pump, 25 kohm + 68 pF + 6.8 pF filter, /2 and /5",
            "Reference": f"ideal 50 MHz CMOS clock, 0.5 ns edges, 50 % duty; {STEP * 1e9:g} ns phase step at {tm.t_step * 1e6:g} us",
            "Bias": "ideal 50 uA into IREF; every other current is mirrored on chip",
            "Lock criterion": f"L4 in the final 64 comparison cycles before the reference step; lock time is the start of the "
                              f"final interval meeting L4 sustained for at least {LOCK_HOLD * 1e6:g} us",
            "Per-point table columns": "t_wide_last_rel,lock_time,lock_hold,dt0_mean,dt0_maxabs,vctl_avg,vctl_pp,t_mean,f_err_ppm,"
                                       "e_pos,t_settle,kvco,r_lf,c1,c2,i_up,i_dn,s_in_10m",
        }},
    }


def noise_cal_lines() -> list[str]:
    """``.noise`` of the delay cell at the locked operating point, split by
    ngspice's per-device flicker contributions: ``s_fl`` is the sum of the seven
    MOSFETs' ``.1overf`` powers, ``s_th`` the rest, both referred to the port by
    the total's own gain. ``closure`` is the largest departure, over the whole
    spectrum, of the per-device sum from the reported total."""
    devices = [f"onoise.m.xcal.{d}" for d in ("xtail.m0", "mnp", "mnn", "mdp", "mdn", "mlp", "mln")]
    lines = [
        "alter vcctl dc = $&vctl_avg", "alter vcal dc = $&vin_op",
        "noise v(oc_p,oc_n) ical dec 10 1meg 1g 1",
        "setplot noise1",
        "let dev_sum = " + " + ".join(f"{d}^2" for d in devices),
        "let fl_sum = " + " + ".join(f"{d}.1overf^2" for d in devices),
        "let closure = vecmax(abs(dev_sum/onoise_spectrum^2 - 1))",
    ]
    names = ["closure"]
    for tag, k in (("1m", 0), ("10m", 10), ("100m", 20)):
        lines += [f"let s_in_{tag} = inoise_spectrum[{k}]^2",
                  f"let s_fl_{tag} = s_in_{tag}*fl_sum[{k}]/onoise_spectrum[{k}]^2",
                  f"let s_th_{tag} = s_in_{tag} - s_fl_{tag}"]
        names += [f"s_in_{tag}", f"s_fl_{tag}", f"s_th_{tag}"]
    return lines + ["setplot tran1", *[f"let {n} = noise1.{n}" for n in names]]


NOISE_CAL_NAMES = ("closure", *[f"s_{kind}_{tag}" for tag in ("1m", "10m", "100m") for kind in ("in", "fl", "th")])


def noise_cal_manifest(tm: Times | None = None) -> dict:
    """The lock bench up to the reference step (same stimulus, so the same
    locked bias), then the split noise analysis. Used with ``lock_fragment``."""
    tm = tm or TIMES
    start = tm.t_step - N_PRE * T_CMP
    interval = f"FROM={_e(start)} TO={_e(tm.t_step)}"
    analyses = [f"tran 200p {_e(tm.t_step + 100e-9)} 0 {_e(LOCK_TMAX)}", *half_supply(), *sample_intervals(),
                *pre_step_lock_lines(start, tm),
                f"meas tran vctl_avg AVG v(vctl) {interval}",
                f"meas tran vin_op AVG v(ph0) {interval}",
                *noise_cal_lines()]
    names = ("locked", "vctl_avg", "vin_op", *NOISE_CAL_NAMES)
    checks = {"locked": {"min": 1, "description": "L4 over the 64 comparison cycles the bias is averaged over"},
              "closure": {"max": 1e-6, "description": "the per-device powers sum to the reported output noise"}}
    return {**lock_manifest(tm), "analyses": analyses, "measure": {n: n for n in names}, "checks": checks}


def lock_fragment(vc_start: float, r_zero: bool = False, tm: Times | None = None) -> str:
    tm = tm or TIMES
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
        f"* at 50 ns. The reference step follows at {tm.t_step * 1e6:g} us. See gen_tb.py for the",
        "* observation windows.",
        "",
    ] + circuit(freeze_vctl=vc_start, tm=tm)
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


def _calibrated(na: float, flicker: tuple) -> tuple[bool, bool]:
    """Whether the white and flicker settings are those of the TT calibration."""
    return (na == white_sigma(S_TH_LOCK["tt_27c_3.30v"]),
            tuple(flicker) == flicker_weights(*S_FL_LOCK["tt_27c_3.30v"]))


def noise_summary(na: float, flicker: tuple) -> str:
    """The sources a fragment built with ``na`` and ``flicker`` drives."""
    if not na and not flicker:
        return "noise-off control, no live noise source"
    white_cal, flicker_cal = _calibrated(na, flicker)
    white = ("no white source" if not na else
             "each delay cell's output-referred thermal noise density injected as white noise" if white_cal else
             f"white noise of a custom, uncalibrated amplitude ({na:.4g} A)")
    filtered = ("no flicker source" if not flicker else
                "its flicker noise separately with its own spectrum" if flicker_cal else
                "filtered noise of custom, uncalibrated weights")
    return f"{white}, {filtered}, across its differential output"


def noise_evidence(seed: int, na: float, flicker: tuple) -> str:
    if not na and not flicker:
        return "Noise-off control: no live noise source"
    white_cal, flicker_cal = _calibrated(na, flicker)
    text = (f"Seed {seed}, independent Gaussian samples every {JIT_NT * 1e12:g} ps across each phase pair; "
            + noise_summary(na, flicker) + f"; white NA = {na:.4g} A, "
            f"{len(flicker)} one-pole-filtered sources per pair")
    calibrated = [name for name, used, cal in (("white", na, white_cal), ("flicker", flicker, flicker_cal))
                  if used and cal]
    if calibrated:
        text += f"; {' and '.join(calibrated)} densities from noise record {NOISE_RECORD}"
    return text


def jitter_manifest(tmax: float = JIT_TMAX, seed: int = JIT_SEED, *, free: bool = False,
                    reltol: float = RELTOL, na: float | None = None, flicker: tuple | None = None) -> dict:
    """``na`` and ``flicker`` are the fragment's source settings, which the
    manifest describes; omitted, they are the TT calibration."""
    na = white_sigma(S_TH_LOCK["tt_27c_3.30v"]) if na is None else na
    flicker = flicker_weights(*S_FL_LOCK["tt_27c_3.30v"]) if flicker is None else tuple(flicker)
    n = JIT_N
    analyses = [tran_line(tmax, free=free), *half_supply(), *sample_intervals()]
    measure: dict[str, str] = {}
    checks: dict[str, dict] = {}

    fit = ("jit8_pp", "jit8_rms", "per_fit_ps", "per_rms", "per_pp", "vctl_avg", "vctl_pp")
    qualification = () if free else ("f_err_ppm", "phase_max", "slips")
    if not free:
        analyses += [*last_wide_pulse_lines(), "let locked = 0"]
        measure.update({"t_wide_last": "t_wide_last", "locked": "locked"})
    analyses += [
        *rising_crossings("clk0", "tj", f"cross_t >= {_e(JIT_T_W0)}", limit=n),
        *[f"let {name} = {UNAVAILABLE}" for name in (*fit, *qualification)],
        f"if n_tj = {n}", "let start_t = tj[0]", f"let end_t = tj[{n - 1}]",
    ]
    if not free:
        analyses += jitter_lock_lines(n)
    analyses += fitted_grid_lines(n)
    analyses += [
        "let jit8_pp = vecmax(r)-vecmin(r)", "let jit8_rms = sqrt(mean(r*r))",
        "let per_fit_ps = (per-8e-9)*1e12",
        f"let dper = tj[1,{n - 1}] - tj[0,{n - 2}]", "let dper0 = dper - mean(dper)",
        "let per_rms = sqrt(mean(dper0*dper0))", "let per_pp = vecmax(dper)-vecmin(dper)",
        "meas tran vctl_avg AVG v(vctl) FROM=$&start_t TO=$&end_t",
        "meas tran vctl_pp PP v(vctl) FROM=$&start_t TO=$&end_t", "end",
    ]
    measure.update({name: name for name in ("n_tj", *qualification, *fit)})
    checks["n_tj"] = {"min": n, "description": f"complete jitter capture of {n} rising CLK0 crossings"}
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
            f"Jitter of the locked 125 MHz clock (DR-0005): {noise_summary(na, flicker)}; "
            "2047 periods of CLK0 scored against the fitted timing grid."),
        "claim": (
            "None -- closed-loop schematic evidence for DR-0005, the multiplier's "
            "contribution to row 13's jitter only. Interim per spec 2.3; it scores no row "
            "and does not claim row 13."),
        "netlist": "clk_mult_jitter.spice",
        "subckts": [VCO, PLL],
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        # The committed fragment carries one point's noise calibration, so the
        # generic harness entry point is restricted to that point. Multi-point
        # runs go through campaign.py, which composes a calibrated deck per point.
        "temperatures_c": [27],
        "supply_tolerance": 0.0,
        "corners": ["tt"],
        "calibrated_corners_only": True,
        "params": JIT_PARAMS,
        "analyses": analyses,
        "options": [f"seed={seed}", "method=gear", f"reltol={reltol:g}", "abstol=1e-11"],
        "measure": measure,
        "checks": {"n_tj": checks["n_tj"]} if free else checks,
        "evidence": {"record_kind": "corner-matrix", "extra": {
            "Noise": noise_evidence(seed, na, flicker),
            "Supported conditions": "tt, 27 C, 3.3 V only (the committed deck's calibration); other points run through "
                                    "sim/clk-mult/campaign.py (the harness refuses other --corners)",
            "Window": "2047 periods of CLK0 from 10 us, residuals against the fitted grid (phase and period)",
            "Per-point table columns": "jit8_pp,jit8_rms,per_fit_ps,per_rms,per_pp,vctl_avg,vctl_pp",
        }},
    }


def jitter_fragment(freeze_vctl: float, na: float, *, free: bool = False, flicker: tuple = ()) -> str:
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
        "* output has one sampled Gaussian current source for the thermal noise (In*) and one",
        "* low-pass filtered source per decade for the flicker noise (Ifl*, Gfl*). NA = 0 with",
        "* no flicker sources selects the noise-off control.",
        "",
    ] + circuit(freeze_vctl=freeze_vctl, with_step=False, t_stop=jitter_stop(free), na=na, noise=True, release=not free, flicker=flicker)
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
    na = white_sigma(S_TH_LOCK["tt_27c_3.30v"]) if na is None else na
    flicker = flicker_weights(*S_FL_LOCK["tt_27c_3.30v"]) if na else ()  # na 0: the noise-off control
    write(sim / "clk-mult-jitter" / "testbench", jitter_manifest(na=na, flicker=flicker),
          jitter_fragment(vc0, na, flicker=flicker))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--vc0", type=float, default=None, help="clamp voltage of the committed jitter deck")
    parser.add_argument("--na", type=float, default=None, help="Gaussian current standard deviation of the committed jitter deck")
    args = parser.parse_args(argv)
    generate(vc0=args.vc0, na=args.na)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
