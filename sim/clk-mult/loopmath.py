"""Linear design maths of the charge-pump loop of DR-0004 (standard library only).

The open-loop gain of a type-II charge-pump loop with a series-R, shunt-C1,
shunt-C2 filter, an oscillator of ``kvco`` Hz/V and a feedback divide ``n``.
The detector's average gain is icp / (2 pi) per radian and the oscillator's is
2 pi kvco rad/s/V:

    L(s) = (icp / 2 pi) * Z(s) * (2 pi kvco / s) / n,  Z(s) = (R + 1/(s C1)) || 1/(s C2).

``loop`` solves |L(j w)| = 1 for the crossover and returns (f_c, zeta, f_n)
in Hz from the second-order model (C2 << C1). ``resistor`` is the closed form
the filter's R was sized with, and ``bounds`` reports the crossover and
damping at both gain extremes of the oscillator record.
"""

from __future__ import annotations

import math

N = 5
C1 = 68e-12
C2 = 6.8e-12
ICP = 3.125e-6  # 1:16 of the 50 uA unit
#: DR-0002's oscillator record at 125 MHz, Hz/V and the points it names.
KVCO_NOM = 162.086e6
KVCO_LO = 83.7052e6   # ss / 125 C / 3.63 V
KVCO_HI = 291.291e6   # ff / -40 C / 3.63 V


def open_loop(w: float, icp: float, kvco_hz: float, r: float, c1: float, c2: float, n: int = N) -> complex:
    s = 1j * w
    return icp / (2 * math.pi) * impedance(w, r, c1, c2) * (2 * math.pi * kvco_hz / s) / n


def impedance(w: float, r: float, c1: float, c2: float) -> complex:
    """VCTL / Ipump of the filter, ohm."""
    s = 1j * w
    return 1.0 / (1.0 / (r + 1.0 / (s * c1)) + s * c2) if r > 0 else 1.0 / (s * (c1 + c2))


def crossover(icp: float, kvco_hz: float, r: float, c1: float, c2: float, n: int = N) -> float:
    """|L(j w)| = 1 by bisection on log w; the gain falls with w above the zero."""
    lo, hi = math.log(2 * math.pi * 10.0), math.log(2 * math.pi * 1e9)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if abs(open_loop(math.exp(mid), icp, kvco_hz, r, c1, c2, n)) > 1:
            lo = mid
        else:
            hi = mid
    return math.exp(0.5 * (lo + hi)) / (2 * math.pi)


def loop(icp: float, kvco_hz: float, r: float, c1: float, c2: float, n: int = N) -> tuple[float, float, float]:
    """(f_c Hz, zeta, f_n Hz). With R = 0 the zero is gone and zeta is 0."""
    fn = math.sqrt(icp * kvco_hz / (n * (c1 + c2))) / (2 * math.pi)
    zeta = (2 * math.pi * fn) * r * c1 / 2 if r > 0 else 0.0
    return crossover(icp, kvco_hz, r, c1, c2, n), zeta, fn


def resistor(icp: float, kvco_hz: float, c1: float, fn_hz: float, zeta: float) -> float:
    """R that gives damping ``zeta`` at natural frequency ``fn_hz``: R = 2 zeta / (w_n C1)."""
    return 2 * zeta / (2 * math.pi * fn_hz * c1)


def bounds(icp: float, r: float, c1: float, c2: float, n: int = N) -> dict[str, tuple[float, float]]:
    """Crossover and damping at the nominal gain and at both extremes."""
    out = {}
    for name, k in (("nominal", KVCO_NOM), ("low", KVCO_LO), ("high", KVCO_HI)):
        fc, zeta, _ = loop(icp, k, r, c1, c2, n)
        out[name] = (fc, zeta)
    return out
