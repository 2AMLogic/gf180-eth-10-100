"""Synthetic differential waveforms for the grader's hermetic tests.

Pure functions over plain lists, with shapes chosen so the quantity under
test has a closed form: a linear edge of total duration ``T`` has a
10 %-90 % time of ``0.8 T``, and an exponential edge has
``ln(9) * tau``. A planted fault is a parameter change -- a smaller swing, a
slower or faster edge, a flat trace, a trace cut mid-edge -- never a
hand-written expected value.
"""

from __future__ import annotations

import math

NS = 1e-9


def render(breakpoints, dt: float):
    """Sample the piecewise-linear trace through ``breakpoints`` -- ``(t, v)``
    corners in increasing time -- every ``dt`` with every corner included
    exactly, so a linear edge's crossings interpolate without error."""
    times: list[float] = []
    values: list[float] = []
    for (t0, v0), (t1, v1) in zip(breakpoints, breakpoints[1:], strict=False):
        if t1 <= t0:
            raise ValueError(f"breakpoint times must increase: {t0!r} then {t1!r}")
        n = max(1, math.ceil((t1 - t0) / dt))
        for k in range(n):
            f = k / n
            times.append(t0 + f * (t1 - t0))
            values.append(v0 + f * (v1 - v0))
    times.append(breakpoints[-1][0])
    values.append(breakpoints[-1][1])
    return times, values


def level_stream(levels, ui: float, edge_total: float, amplitude: float = 1.0, tail: float = 0.0):
    """A multi-level stream: each entry of ``levels`` (``-1``, ``0``, ``1``)
    is settled at the start of its ``ui``-second symbol, holds for
    ``ui - edge_total``, then transitions linearly into the next level over
    ``edge_total`` seconds (so ``0.8 * edge_total`` between 10 % and 90 %).
    ``tail`` seconds of the final level follow the last symbol."""
    if edge_total >= ui:
        raise ValueError("edge_total must be shorter than ui")
    breakpoints = [(0.0, levels[0] * amplitude)]
    for index, (previous, following) in enumerate(zip(levels, levels[1:], strict=False)):
        start = index * ui
        breakpoints.append((start + ui - edge_total, previous * amplitude))
        breakpoints.append((start + ui, following * amplitude))
    if tail > 0:
        breakpoints.append(((len(levels) - 1) * ui + tail, levels[-1] * amplitude))
    return breakpoints


def exponential_edge(tau: float, v_from: float, v_to: float, t0: float, t1: float, dt: float):
    """``v_from -> v_to`` as ``v_to - (v_to - v_from) * exp(-(t - t0) / tau)``:
    an RC-shaped edge whose 10 %-90 % time is ``ln(9) * tau``, on a uniform grid."""
    times = []
    t = 0.0
    while t < t1:
        times.append(t)
        t += dt
    times.append(t1)
    values = [v_from if t <= t0 else v_to - (v_to - v_from) * math.exp(-(t - t0) / tau) for t in times]
    return times, values


MLT3_LEVELS = [-1, 0, 1, 0, -1, 0, 1, 1, 0, -1]
