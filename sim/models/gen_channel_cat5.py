#!/usr/bin/env python3
"""``channel_cat5.spice`` -- the spec §4.4 Cat 5 channel -- is generated, not
hand-edited: its series loss is a Foster chain of parallel R-L branches in
every one of ``SECTIONS`` ladder sections, and SPICE has no loop to express
either the section count or the branch table. This module derives that table
from the §4.4 bullet, renders the whole file (documentation header included)
and answers in pure Python the questions the ngspice test asks of the
committed netlist, so a hermetic test can hold the file to its own header.

Usage, from the repository root::

    python3 sim/models/gen_channel_cat5.py            # (re)write the file
    python3 sim/models/gen_channel_cat5.py --check    # exit 1 if it drifted
    python3 sim/models/gen_channel_cat5.py --refit    # re-derive; exit 1 if the
                                                     # committed table is stale

What the model is, and where every number comes from, is the header of the
generated file itself. Standard library only.
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path
from typing import NamedTuple

#: Ladder sections the channel is built from. The section length is
#: ``len_m / SECTIONS`` (0.1 m at the nominal 100 m). A constant-k ladder
#: attenuates each section by ``1 / sqrt(1 - x^2)`` times the continuous line,
#: ``x = pi f t_pd dx`` (0.208 at 125 MHz and 100 m), and the series loss is
#: fitted to the ladder's own response at ``FIT_LENGTH_M`` (below), so the
#: count is what bounds the residual band-edge error away from that length.
SECTIONS = 1000

# The §4.4 channel bullet, as named values.
Z0_NOM_OHM = 100.0
DELAY_PER_100M_S = 530e-9
C_PER_M_F = 52e-12
R_DC_PER_M_OHM = 0.188
#: ``alpha(f) = ATT_SQRT_DB * sqrt(f) + ATT_LIN_DB * f`` dB per 100 m, f in MHz.
ATT_SQRT_DB = 1.84
ATT_LIN_DB = 0.023
LEN_NOMINAL_M = 100.0
LEN_STRETCH_M = 120.0
#: The band over which the datasheet fit was made and is asserted.
FIT_BAND_HZ = (1e6, 125e6)
#: Frequencies at which the header states, and the ngspice test measures, the
#: insertion loss: the 1-2-5 grid plus the band edge.
TEST_FREQS_MHZ = (1.0, 2.0, 5.0, 10.0, 20.0, 31.25, 50.0, 100.0, 125.0)

#: Source and load the insertion loss is defined between: the §4.4 launch
#: convention, a 100 ohm Thevenin source into a 100 ohm load.
TERMINATION_OHM = 100.0

#: Inductance per metre that gives exactly 530 ns per 100 m with 52 pF/m.
L_FROM_DELAY_H_PER_M = (DELAY_PER_100M_S / 100.0) ** 2 / C_PER_M_F
#: Impedance those two numbers imply (the datasheet's 100 ohm is nominal).
Z_FROM_DELAY_OHM = (DELAY_PER_100M_S / 100.0) / C_PER_M_F

#: Skin-effect branch corners of the fitting dictionary, MHz: three per decade
#: from 0.1 MHz to 1 GHz, so the fit's own band edges sit far outside 1-125 MHz;
#: the fit leaves the corners above the ladder's useful band at zero or small.
DICTIONARY_MHZ = tuple(0.1 * 10 ** (i / 3) for i in range(13))

#: The length at which the ladder's excess attenuation is calibrated out: the
#: geometric mean of the two spec lengths, so neither is favoured.
FIT_LENGTH_M = math.sqrt(LEN_NOMINAL_M * LEN_STRETCH_M)


class Fit(NamedTuple):
    """A series-loss fit: Foster branches ``(corner_MHz, r_ohm_per_m, l_h_per_m)``
    with every value positive, and the external inductance per metre."""
    branches: tuple[tuple[float, float, float], ...]
    l_ext: float


#: The committed fit, derived by :func:`derive` and embedded so that rendering
#: is pure text formatting and reproduces byte for byte on any platform
#: (``--refit`` re-derives it and compares).
FIT = Fit(
    branches=(
        (0.1, 0.0689429323186, 1.09726084698e-07),
        (0.464158883361, 0.0958160294892, 3.28542558751e-08),
        (1, 0.09808362079, 1.56104930851e-08),
        (2.15443469003, 0.305896786702, 2.25975685895e-08),
        (4.64158883361, 0.244387842618, 8.37978859794e-09),
        (10, 0.550862064842, 8.76724205815e-09),
        (21.5443469003, 0.713917953271, 5.27393899434e-09),
        (46.4158883361, 1.06722276687, 3.65938873124e-09),
        (100, 1.81489080565, 2.88848842891e-09),
        (215.443469003, 3.87007495563, 2.85894746392e-09),
    ),
    l_ext=5.19343570234e-07,
)

#: What the header states, and what the tests enforce.
IL_TOLERANCE_DB = 0.25
DELAY_TOLERANCE_PCT = 2.0
STEP_DELAY_NS = 535.8
STEP_DELAY_TOLERANCE_PCT = 2.0


# ---------------------------------------------------------------------------
# the spec's attenuation law and the model's series impedance
# ---------------------------------------------------------------------------

def alpha_db_per_100m(f_hz: float) -> float:
    """The §4.4 attenuation fit, dB per 100 m."""
    fm = f_hz / 1e6
    return ATT_SQRT_DB * math.sqrt(fm) + ATT_LIN_DB * fm


def z_series_per_m(f_hz: float, fit: Fit = FIT) -> complex:
    """Series impedance per metre at ``f_hz``: the DC resistance, the external
    inductance and the Foster chain, each branch ``r || j w l``."""
    w = 2 * math.pi * f_hz
    z = complex(R_DC_PER_M_OHM, w * fit.l_ext)
    for _, r, inductance in fit.branches:
        z += 1j * w * r * inductance / (r + 1j * w * inductance)
    return z


def l_internal_per_m(f_hz: float, fit: Fit = FIT) -> float:
    """Internal (skin-effect) inductance per metre: the reactive part of the
    Foster chain divided by ``omega``."""
    return (z_series_per_m(f_hz, fit) - complex(R_DC_PER_M_OHM, 0.0)).imag / (2 * math.pi * f_hz) - fit.l_ext


def r_series_per_m(f_hz: float, fit: Fit = FIT) -> float:
    """Series resistance per metre at ``f_hz``; ``r_dc_per_m`` at DC."""
    return z_series_per_m(f_hz, fit).real


# ---------------------------------------------------------------------------
# ladder response in closed form
# ---------------------------------------------------------------------------

def ladder_transfer(
    f_hz: float,
    length_m: float,
    z_per_m: complex | None = None,
    fit: Fit = FIT,
    sections: int = SECTIONS,
    z_source: float = TERMINATION_OHM,
    z_load: float = TERMINATION_OHM,
) -> complex:
    """``V(load) / V(source, open circuit)`` of ``sections`` L-sections (series
    ``Z``, then shunt ``Y``) that make up ``length_m``, between ``z_source``
    and ``z_load``.

    The per-section matrix ``[[1 + ZY, Z], [Y, 1]]`` has unit determinant and
    eigenvalues ``exp(+/- gamma)`` with ``cosh(gamma) = 1 + ZY / 2``, so the
    chain of ``N`` sections is ``sinh(N g)/sinh(g) * M - sinh((N-1) g)/sinh(g)
    * I`` (Cayley-Hamilton): closed form, no loop over sections.
    :func:`chain_transfer` is the explicit product this is held to.
    """
    w = 2 * math.pi * f_hz
    dx = length_m / sections
    z = (z_series_per_m(f_hz, fit) if z_per_m is None else z_per_m) * dx
    y = 1j * w * C_PER_M_F * dx
    zy = z * y
    gamma = cmath.acosh(1 + zy / 2)
    # Factored so that e^(N gamma) never leaves the double-precision range:
    #   H = e^(-(N-1) g) (1 - e^(-2 g)) / ((1 - e^(-2 N g)) P - e^(-g) (1 - e^(-2 (N-1) g)) Q)
    # with P = (1 + ZY) + Z / z_load + z_source (Y + 1 / z_load), the terminated
    # chain's numerator, and Q = 1 + z_source / z_load.
    p = (1 + zy) + z / z_load + z_source * (y + 1 / z_load)
    q = 1 + z_source / z_load
    e1 = cmath.exp(-gamma)
    e2 = e1 * e1
    en = e2 ** sections
    en1 = e2 ** (sections - 1)
    den = (1 - en) * p - e1 * (1 - en1) * q
    log_mag = -(sections - 1) * gamma.real + math.log(abs(1 - e2)) - math.log(abs(den))
    if log_mag < -700:
        return 0j
    arg = -(sections - 1) * gamma.imag + cmath.phase(1 - e2) - cmath.phase(den)
    return math.exp(log_mag) * cmath.exp(1j * arg)


def chain_transfer(f_hz: float, length_m: float, sections: int, fit: Fit = FIT) -> complex:
    """The same transfer by explicit chain multiplication, one matrix product
    per section: the reference :func:`ladder_transfer` is held to in the tests."""
    w = 2 * math.pi * f_hz
    dx = length_m / sections
    z = z_series_per_m(f_hz, fit) * dx
    y = 1j * w * C_PER_M_F * dx
    a, b, c, d = 1 + 0j, 0j, 0j, 1 + 0j
    for _ in range(sections):
        a, b = a, a * z + b                  # [1 z; 0 1] on the right
        c, d = c, c * z + d
        a, c = a + b * y, c + d * y          # [1 0; y 1] on the right
    return 1.0 / (a + b / TERMINATION_OHM + TERMINATION_OHM * c + d)


def insertion_loss_db(f_hz: float, length_m: float, z_per_m: complex | None = None, fit: Fit = FIT) -> float:
    """``-20 log10(|V(load)| / (V(source) / 2))``: what the launched signal
    loses relative to an ideal through-connection between the same 100 ohm
    source and load."""
    h = 2 * ladder_transfer(f_hz, length_m, z_per_m, fit)
    return math.inf if h == 0 else -20 * math.log10(abs(h))


def phase_delay_s(f_hz: float, length_m: float, fit: Fit = FIT) -> float:
    """``-arg(V(load) / V(source)) / omega``, the phase unwrapped around the
    nominal delay ``length_m * 5.3 ns/m``."""
    h = ladder_transfer(f_hz, length_m, fit=fit)
    w = 2 * math.pi * f_hz
    nominal = DELAY_PER_100M_S * length_m / 100.0
    turns = round((w * nominal + cmath.phase(h)) / (2 * math.pi))
    return -(cmath.phase(h) - 2 * math.pi * turns) / w


def group_delay_s(f_hz: float, length_m: float, fit: Fit = FIT) -> float:
    """``-d(arg H) / d(omega)`` from two points 0.1 % apart in frequency."""
    f2 = f_hz * 1.001
    h1 = ladder_transfer(f_hz, length_m, fit=fit)
    h2 = ladder_transfer(f2, length_m, fit=fit)
    return -cmath.phase(h2 / h1) / (2 * math.pi * (f2 - f_hz))


def il_deviation_db(f_hz: float, length_m: float, fit: Fit = FIT) -> float:
    """Model insertion loss minus the §4.4 law, dB."""
    return insertion_loss_db(f_hz, length_m, fit=fit) - alpha_db_per_100m(f_hz) * length_m / 100.0


def delay_deviation_pct(f_hz: float, length_m: float, fit: Fit = FIT) -> float:
    """Model group delay minus ``530 ns`` per 100 m, percent."""
    nominal = DELAY_PER_100M_S * length_m / 100.0
    return (group_delay_s(f_hz, length_m, fit) / nominal - 1.0) * 100.0


class Accuracy(NamedTuple):
    """The deviations the header states, each measured the way it says."""
    il_worst_db: float
    il_worst_at: tuple[float, float]       # (MHz, m)
    delay_worst_pct: tuple[float, float]   # most negative, most positive


def accuracy(fit: Fit = FIT) -> Accuracy:
    """Worst insertion-loss deviation at the test frequencies over the two spec
    lengths, and the range of the group-delay deviation over 1-125 MHz."""
    worst = max(
        (abs(il_deviation_db(f * 1e6, length, fit)), f, length)
        for f in TEST_FREQS_MHZ for length in (LEN_NOMINAL_M, LEN_STRETCH_M)
    )
    band = [1e6 * 125 ** (k / 60) for k in range(61)]
    devs = [delay_deviation_pct(f, length, fit) for f in band for length in (LEN_NOMINAL_M, LEN_STRETCH_M)]
    return Accuracy(worst[0], (worst[1], worst[2]), (min(devs), max(devs)))


# ---------------------------------------------------------------------------
# deriving the fit
# ---------------------------------------------------------------------------

def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c and m[c][c]:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] if m[i][i] else 0.0 for i in range(n)]


def _nnls(a: list[list[float]], b: list[float]) -> list[float]:
    """Lawson-Hanson non-negative least squares, given the normal equations
    ``(a, b)``. Thirteen unknowns, so pure Python is enough."""
    n = len(b)
    passive = [False] * n
    x = [0.0] * n

    def gradient() -> list[float]:
        return [b[j] - sum(a[j][k] * x[k] for k in range(n)) for j in range(n)]

    w = gradient()
    for _ in range(4 * n):
        candidates = [j for j in range(n) if not passive[j] and w[j] > 1e-18]
        if not candidates:
            break
        passive[max(candidates, key=lambda j: w[j])] = True
        while True:
            idx = [t for t in range(n) if passive[t]]
            s = _solve([[a[p][q] for q in idx] for p in idx], [b[p] for p in idx])
            if min(s) > 0:
                for t, v in zip(idx, s):
                    x[t] = v
                break
            alpha = min(x[t] / (x[t] - v) for t, v in zip(idx, s) if v <= 0)
            for t, v in zip(idx, s):
                x[t] += alpha * (v - x[t])
            for t in idx:
                if x[t] <= 0:
                    x[t], passive[t] = 0.0, False
        w = gradient()
    return x


def _weight(f_hz: float) -> float:
    """1 inside 0.5-200 MHz, falling with the distance in decades outside it,
    never below 0.05: the fit is told which band matters."""
    lo, hi = 0.5e6, 200e6
    if lo <= f_hz <= hi:
        return 1.0
    ratio = lo / f_hz if f_hz < lo else f_hz / hi
    return max(0.05, 10 ** (-0.75 * math.log10(ratio)))


def _solve_r(f_hz: float, l_tot_per_m: float, length_m: float = FIT_LENGTH_M) -> float:
    """The resistance per metre whose *ladder* insertion loss at ``f_hz`` over
    ``length_m`` equals the §4.4 law (bisection; the loss grows with R)."""
    want = alpha_db_per_100m(f_hz) * length_m / 100.0
    guess = 2 * Z_FROM_DELAY_OHM * want / 8.686 / length_m
    lo, hi = 0.0, 4 * guess
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if insertion_loss_db(f_hz, length_m, complex(mid, 2 * math.pi * f_hz * l_tot_per_m)) < want:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _fit_branches(targets: list[tuple[float, float]]) -> list[float]:
    """Non-negative least squares of the branch resistances (per metre) to
    ``[(f_hz, r_per_m)]``, in relative error."""
    corners = DICTIONARY_MHZ
    n = len(corners)
    a = [[0.0] * n for _ in range(n)]
    b = [0.0] * n
    for f_hz, target in targets:
        w = _weight(f_hz)
        phi = []
        for corner in corners:
            x = (f_hz / 1e6) / corner
            phi.append(x * x / (1 + x * x) / target)
        g = (target - R_DC_PER_M_OHM) / target
        for p in range(n):
            b[p] += w * phi[p] * g
            for q in range(n):
                a[p][q] += w * phi[p] * phi[q]
    return _nnls(a, b)


def _targets(r_1mhz: float, l_tot: list[float], freqs: list[float]) -> list[tuple[float, float]]:
    """Fit targets: the ladder-inverted resistance at and above 1 MHz, and
    below it the bridge ``sqrt(R_dc^2 + (R(1 MHz)^2 - R_dc^2) f)`` that leaves
    the DC resistance at zero frequency and joins the band edge."""
    out = []
    for f_hz, lt in zip(freqs, l_tot, strict=True):
        if f_hz >= FIT_BAND_HZ[0]:
            out.append((f_hz, _solve_r(f_hz, lt)))
        else:
            fm = f_hz / 1e6
            out.append((f_hz, math.sqrt(R_DC_PER_M_OHM ** 2 + (r_1mhz ** 2 - R_DC_PER_M_OHM ** 2) * fm)))
    return out


def _minimax_l_ext(branches: list[tuple[float, float, float]]) -> float:
    """The external inductance that equalises the largest positive and the
    most negative group-delay deviation from 530 ns over 1-125 MHz at 100 m."""
    band = [1e6 * 125 ** (k / 60) for k in range(61)]

    def spread(l_ext: float) -> float:
        fit = Fit(tuple(branches), l_ext)
        devs = [delay_deviation_pct(f, LEN_NOMINAL_M, fit) for f in band]
        return max(devs) + min(devs)

    lo, hi = 0.6 * L_FROM_DELAY_H_PER_M, 1.2 * L_FROM_DELAY_H_PER_M
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if spread(mid) > 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def derive() -> Fit:
    """Derive the fit from the §4.4 values.

    Fixed point over three coupled unknowns: the branch table (the model's
    own loss, not the small-loss formula, is inverted at each fit frequency,
    and the reactive part of the chain adds inductance that changes that
    inversion), and the external inductance that centres the delay.
    """
    # 0.03 MHz .. 300 MHz: the ladder passes nothing above its cutoff, so
    # there is no target to invert beyond a safety margin under it.
    freqs = [0.03e6 * 10 ** (4 * k / 399) for k in range(400)]
    fit = Fit((), L_FROM_DELAY_H_PER_M)
    for _ in range(8):
        l_tot = [fit.l_ext + l_internal_per_m(f, fit) for f in freqs]
        resistors = _fit_branches(_targets(_solve_r(1e6, fit.l_ext + l_internal_per_m(1e6, fit)), l_tot, freqs))
        branches = tuple(
            (corner, r, r / (2 * math.pi * corner * 1e6))
            for corner, r in zip(DICTIONARY_MHZ, resistors) if r > 0
        )
        new = Fit(branches, _minimax_l_ext(branches))
        if abs(new.l_ext - fit.l_ext) < 1e-15 and new.branches == fit.branches:
            return new
        fit = new
    return fit


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def _fmt(value: float) -> str:
    return f"{value:.12g}"


def render(fit: Fit = FIT, accuracy_measured: Accuracy | None = None) -> str:
    """The complete ``channel_cat5.spice`` text."""
    acc = accuracy_measured if accuracy_measured is not None else accuracy(fit)
    worst_f, worst_len = acc.il_worst_at
    branches = "\n".join(
        f"*     {index:>2}  f = {corner:9.3f} MHz   r = {r * 100:8.4f} ohm/100 m   l = {inductance * 1e6 * 100:7.4f} uH/100 m"
        for index, (corner, r, inductance) in enumerate(fit.branches)
    )
    tests = ", ".join(f"{f:g}" for f in TEST_FREQS_MHZ)
    header = f"""* channel_cat5.spice -- spec section 4.4 channel: 100 m (stretch 120 m) of Cat 5.
* GENERATED by sim/models/gen_channel_cat5.py; do not edit by hand.
*
* in out    the two ends of the pair, as one differential path with the
*           return conductor as node 0: `in` is the far-end MDI, driven by
*           the launch (sim/models/thevenin_launch.spice); `out` is the near
*           end, feeding the DUT's RX transformer (mdi_rx_p of
*           sim/models/ref_network.spice, with mdi_rx_m at node 0)
*
* What it models (spec/target-spec.md section 4.4, "Channel"):
*   characteristic impedance   100 ohm nominal            z0_nom
*   propagation delay          530 ns per 100 m           delay_per_100m
*   capacitance                52 pF/m                    c_per_m
*   DC loop resistance         0.188 ohm/m                r_dc_per_m
*   attenuation                alpha(f) = att_sqrt_db * sqrt(f) + att_lin_db * f
*                              dB per 100 m, f in MHz:    att_sqrt_db, att_lin_db
*                              (fitted to the datasheet over 1-125 MHz)
*   length                     len_m, 100 m nominal and 120 m stretch (len_stretch_m)
*
* How (SECTIONS = {SECTIONS} L-sections of dx = len_m/{SECTIONS} each):
*   series arm   r_dc_per_m * dx, then a Foster chain of {len(fit.branches)} series
*                sections, each a parallel R-L pair (rs_k || ls_k, k = 0..{len(fit.branches) - 1}),
*                then lext * dx
*   shunt arm    c_per_m * dx to the return conductor
*   A parallel R-L section is j w L at low frequency and R above its corner,
*   so the chain's resistance is 0 at DC (the arm is r_dc_per_m alone) and
*   follows the sqrt(f) law across 1-125 MHz; its reactive part
*   is the causal (minimum-phase) companion of that law, the conductor's
*   internal inductance, falling from {l_internal_per_m(1e6, fit) * 1e9:.1f} nH/m at 1 MHz to
*   {l_internal_per_m(125e6, fit) * 1e9:.1f} nH/m at 125 MHz. Below 1 MHz the fit is a bridge from
*   r_dc_per_m at DC to the 1 MHz point, not datasheet. Every element is
*   positive: the model is passive and causal by construction. z0_nom,
*   delay_per_100m, att_sqrt_db and att_lin_db record the fit targets; the
*   netlist's equations use r_dc_per_m, c_per_m, lext and the branch table,
*   so changing a target does not refit the ladder (gen_channel_cat5.py
*   --refit re-derives it).
*
*   530 ns and 52 pF/m fix sqrt(L/C) at t_pd / C = {Z_FROM_DELAY_OHM:.1f} ohm, not the nominal
*   100 ohm: the datasheet's four numbers are over-determined by 1.9 %. The
*   model keeps the delay and the capacitance (the two a bench measures) and
*   takes the impedance. The causal sqrt(f) loss also makes the delay fall
*   with frequency; lext = {_fmt(fit.l_ext)} H/m centres the group delay on
*   530 ns over 1-125 MHz: its largest and smallest deviations from 530 ns
*   over that band are equal and opposite.
*
*   A lumped ladder attenuates each section by 1 / sqrt(1 - x^2) times the
*   continuous line, x = pi f t_pd dx: the series loss is fitted to the
*   ladder's own response at the geometric-mean length {FIT_LENGTH_M:.1f} m, so
*   the residual is second order in (length - {FIT_LENGTH_M:.1f} m) and only
*   shows at the top of the band.
*
* Stated accuracy -- the tests fail beyond these:
*   insertion loss vs alpha(f) at {tests} MHz,
*     100 m and 120 m: worst deviation {acc.il_worst_db:.3f} dB (at {worst_f:g} MHz, {worst_len:g} m);
*     tolerance {IL_TOLERANCE_DB:.2f} dB
*   group delay vs 530 ns per 100 m over 1-125 MHz, 100 m and 120 m:
*     {acc.delay_worst_pct[0]:+.2f} % to {acc.delay_worst_pct[1]:+.2f} %; tolerance +/-{DELAY_TOLERANCE_PCT:.1f} %
*   transient 50 % step delay, 1 ns edge, 100 m, matched (ngspice-47):
*     {STEP_DELAY_NS:.1f} ns; tolerance +/-{STEP_DELAY_TOLERANCE_PCT:.1f} %
*   The sqrt(f) law is the datasheet fit's own 0.4 dB accuracy; the numbers
*   above are the model's deviation from that law.
*
* What it leaves out: connectors and crosstalk (excluded by the spec); any
*   impedance discontinuity along the pair; the pair-to-pair and common-mode
*   paths (the return conductor is ideal); the cable's temperature
*   coefficient; the behaviour above 125 MHz, where the sqrt(f) law is an
*   extrapolation, and below 0.1 MHz, where nothing was fitted.
*
* The committed fit (corner, resistance, internal inductance per 100 m):
{branches}
*
* Usage (fragment; a testbench names this file in its manifest's "subckts"):
*   Xch mdi out eth_tp_cat5 len_m=100
*   Xch mdi out eth_tp_cat5 len_m=120            (the stretch channel)
"""
    return header + _netlist(fit)


def _netlist(fit: Fit) -> str:
    count = len(fit.branches)
    chain = [".subckt eth_tp_cat5_seg in out", "Rdc in x0 {r_dc_per_m*dx}"]
    for index in range(count):
        following = f"x{index + 1}" if index < count - 1 else "xb"
        chain.append(f"Rsk{index} x{index} {following} {{rs{index}*dx}}")
        chain.append(f"Lsk{index} x{index} {following} {{ls{index}*dx}}")
    chain += ["Lext xb out {lext*dx}", "Cout out 0 {c_per_m*dx}", ".ends eth_tp_cat5_seg", ""]
    params = (
        "params: len_m=100 z0_nom=100 delay_per_100m=530n c_per_m=52p "
        "r_dc_per_m=0.188 att_sqrt_db=1.84 att_lin_db=0.023 len_stretch_m=120"
    )
    lines = [f".subckt eth_tp_cat5 in out {params}", f".param dx={{len_m/{SECTIONS}}} lext={_fmt(fit.l_ext)}"]
    for index, (_, r, inductance) in enumerate(fit.branches):
        lines.append(f".param rs{index}={_fmt(r)} ls{index}={_fmt(inductance)}")
    previous = "in"
    for index in range(1, SECTIONS + 1):
        following = "out" if index == SECTIONS else f"n{index:04d}"
        lines.append(f"Xs{index} {previous} {following} eth_tp_cat5_seg")
        previous = following
    lines += [".ends eth_tp_cat5", ""]
    return "\n".join(chain) + "\n" + "\n".join(lines)


DEFAULT_OUTPUT = Path(__file__).resolve().with_name("channel_cat5.spice")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    output = DEFAULT_OUTPUT
    if "--refit" in args:
        derived = derive()
        same = all(
            abs(a - b) <= 1e-9 * max(1.0, abs(b))
            for fa, fb in zip(derived.branches, FIT.branches, strict=True)
            for a, b in zip(fa, fb, strict=True)
        ) and abs(derived.l_ext - FIT.l_ext) <= 1e-9 * FIT.l_ext
        print("committed fit", "is current" if same else "DIFFERS from the derived one")
        print("  branches:", derived.branches)
        print(f"  lext: {derived.l_ext!r}")
        print("  accuracy:", accuracy(derived))
        return 0 if same else 1
    text = render()
    if "--check" in args:
        current = output.read_text() if output.is_file() else ""
        if current == text:
            print(f"{output} is up to date")
            return 0
        print(f"{output} differs from gen_channel_cat5.py's output; regenerate it")
        return 1
    output.write_text(text)
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
