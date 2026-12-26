"""Grade the receive front end's transient benches (issue #55): decode the
slicer outputs against the launched MLT-3 sequence, find the best sampling
phase, and measure the eye at the slicer input.

The deck brings home ``eye.txt`` (``wrdata``, a 1 ns grid from ``set
interp``): per DUT instance the two slicer outputs summed as ``sp + 3 sn``
(so one column carries both: sn alone reads near 3 VDD, sp near VDD, both
near 4 VDD, which is a decode error), and per boost code the differential
slicer input ``v(eqp) - v(eqn)``. Everything here is pure Python on those
columns; nothing is re-simulated.

Definitions, fixed before any comparison (the record restates them):

* **UI grid.** UI ``k`` of the launched pattern occupies ``t0 + k UI`` at
  the launch plane and ``t0 + k UI + theta`` at the pins, with one constant
  latency per run. ``theta`` is found by correlating the launched levels
  with the flat code's slicer input (1 ns steps over a search range the
  caller gives, around the channel's delay), then the best *phase* is the
  best of the eight 1 ns offsets around it: one fixed sampling phase per
  run, chosen with the launched sequence known (no CDR is modelled).
* **Sequence check.** The slicer outputs decoded at every scored UI must
  equal the launched level: ``sp`` high is +1 at the pins (the equalizer
  inverts), ``sn`` high is -1, neither is 0, both is an error. The timing
  margin is the smallest distance, over the scored UIs, from a sample to
  the nearest transition of that instance's slicer outputs, capped at half
  a UI.
* **Eye.** At sampling phase ``phi`` the differential slicer input is
  sampled at every scored UI and split by the launched level. The eye
  height at ``phi`` is the smaller of the two openings between adjacent
  levels, ``min(N) - max(Z)`` and ``min(Z) - max(P)``; the eye height is
  its maximum over ``phi`` (a 0.25 ns grid with linear interpolation across
  one UI around ``theta``). It is reported as taken and normalised to the
  outer-level amplitude ``A = (mean N - mean P) / 2``, because a bypassed
  equalizer changes the gain as well as the shape. The eye width is the
  contiguous interval around the best phase on which the height stays
  positive. The slicing margin is the maximum over ``phi`` of the worst
  signed distance of a scored sample to the slicer thresholds ``+/- VTH``
  (VTH at the slicer input); the slicing width is the interval around
  that phase on which every UI clears them.
"""

from __future__ import annotations

import bisect
import math
import os
from pathlib import Path

UI_S = 8e-9
#: The slicer thresholds at the slicer input, +/- this: the reference pair
#: spans 450 mV (vrefp - vrefn) and the slicer compares the two differences,
#: so `sp` fires below -450 mV and `sn` above +450 mV of v(eqp) - v(eqn).
#: gen_benches.py builds the benches' reference from this value.
VTH = 0.45
#: Sampling phases per UI for the sequence check (1 ns grid on an 8 ns UI).
PHASES = 8
#: Eye phase grid, in ns, by linear interpolation of the 1 ns columns.
EYE_STEP_NS = 0.25
#: The summed slicer pair ``sp + 3 sn`` against VDD: sn alone reads above
#: SN_FLOOR, sp alone above SP_FLOOR, both high above BOTH_FLOOR.
SN_FLOOR = 2.0
SP_FLOOR = 0.5
BOTH_FLOOR = 3.5


class WaveformError(ValueError):
    """A waveform that cannot be graded as if it were complete."""


def load_wrdata(path: str | os.PathLike[str], nvec: int) -> tuple[list[float], list[list[float]]]:
    """``(times, columns)`` of an ngspice ``wrdata`` file holding ``nvec``
    vectors on one uniform grid: each line is ``t v1 t v2 ...`` with the time
    repeated. Times are in seconds. A short line, a non-numeric or non-finite
    field, fewer than two samples, a time axis that does not strictly
    increase or a grid that is not uniform is a :class:`WaveformError`."""
    path = Path(path)
    try:
        text = path.read_text()
    except OSError as exc:
        raise WaveformError(f"{path}: cannot be read: {exc}") from exc
    return parse_wrdata(text, nvec, path)


def parse_wrdata(text: str, nvec: int, path: Path) -> tuple[list[float], list[list[float]]]:
    """Parse a snapshot of a wrdata file, using its path in diagnostics."""
    times: list[float] = []
    columns: list[list[float]] = [[] for _ in range(nvec)]
    width = 2 * nvec
    for lineno, raw in enumerate(text.splitlines(), start=1):
        parts = raw.split()
        if not parts:
            continue
        if len(parts) < width:
            raise WaveformError(f"{path}: line {lineno} has {len(parts)} field(s), needs {width} for {nvec} vectors")
        try:
            values = [float(parts[i]) for i in range(width)]
        except ValueError as exc:
            raise WaveformError(f"{path}: line {lineno} is not numeric: {raw.strip()!r}") from exc
        if not all(math.isfinite(v) for v in values):
            raise WaveformError(f"{path}: line {lineno} is not finite: {raw.strip()!r}")
        for j in range(nvec):
            if values[2 * j] != values[0]:
                raise WaveformError(f"{path}: line {lineno}: vector {j + 1} has its own time {values[2 * j]!r}")
        times.append(values[0])
        for j in range(nvec):
            columns[j].append(values[2 * j + 1])
    if len(times) < 2:
        raise WaveformError(f"{path}: fewer than two samples")
    dt = (times[-1] - times[0]) / (len(times) - 1)
    for i, (a, b) in enumerate(zip(times, times[1:]), start=1):
        if b <= a or abs(b - a - dt) > 1e-3 * dt:
            raise WaveformError(f"{path}: the time grid is not uniform at line {i} ({a!r}, {b!r})")
    return times, columns


def _samples(column: list[float], t0: float, dt: float, offsets: list[float]) -> list[float]:
    """Linear interpolation of ``column`` (grid ``t0 + i dt``) at ``t0 + offset``
    for every offset; an offset past the end of the record is an error."""
    n = len(column)
    out = []
    for offset in offsets:
        x = offset / dt
        i = int(math.floor(x))
        if i < 0 or i + 1 >= n and x > n - 1:
            raise WaveformError(f"sample at offset {offset!r} s falls outside the record ({n} points, dt {dt!r})")
        i = min(i, n - 2)
        frac = x - i
        out.append(column[i] + frac * (column[i + 1] - column[i]))
    return out


def decode(value: float, vdd: float) -> int | None:
    """The pin level one summed slicer pair encodes: +1 (sp high), -1 (sn
    high), 0 (neither) or ``None`` (both high: a decode error)."""
    if value > BOTH_FLOOR * vdd:
        return None
    if value > SN_FLOOR * vdd:
        return -1
    if value > SP_FLOOR * vdd:
        return +1
    return 0


def latency(times: list[float], vd: list[float], levels: list[int], ui_s: float, lo_ns: float, hi_ns: float,
            t0_s: float = 0.0) -> float:
    """The latency ``theta`` (s) that best aligns the launched levels with the
    flat code's slicer input: the maximum over 1 ns steps from ``lo_ns`` to
    ``hi_ns`` of the correlation ``sum levels[k] * (-vd(t0 + k UI + theta))``,
    where UI ``k`` opens at ``t0 + k UI`` at the launch plane. The sign is
    inverted because the equalizer inverts."""
    dt = times[1] - times[0]
    best, best_score = None, -math.inf
    step = 1e-9
    theta = lo_ns * 1e-9
    n = len(vd)
    while theta <= hi_ns * 1e-9:
        score = 0.0
        for k, level in enumerate(levels):
            if not level:
                continue
            x = (t0_s + k * ui_s + theta - times[0]) / dt
            if 0 <= x <= n - 1:
                i = min(int(x), n - 2)
                score -= level * (vd[i] + (x - i) * (vd[i + 1] - vd[i]))
        if score > best_score:
            best, best_score = theta, score
        theta += step
    if best is None:
        raise WaveformError("no sampling time of the latency search falls inside the record")
    return best


def _timing_margin(decoded: list[int | None], indices: list[int], dt: float, ui_s: float) -> float:
    """Smallest distance (s), over the samples at ``indices``, to the nearest
    change of ``decoded``; capped at half a UI."""
    changes = [i for i in range(1, len(decoded)) if decoded[i] != decoded[i - 1]]
    cap = ui_s / (2 * dt)  # half a UI, in samples
    if not changes:
        return cap * dt
    worst = cap
    for i in indices:
        j = bisect.bisect_left(changes, i)
        near = cap
        if j < len(changes):
            near = min(near, changes[j] - i)
        if j > 0:
            near = min(near, i - changes[j - 1])
        worst = min(worst, near)
    return worst * dt


def sequence(times: list[float], summed: list[float], levels: list[int], vdd: float, theta: float, ui_s: float,
             t0_s: float) -> dict:
    """Grade one instance's slicer outputs at sampling phase ``theta``."""
    dt = times[1] - times[0]
    indices = [int(round((t0_s + k * ui_s + theta - times[0]) / dt)) for k in range(len(levels))]
    if indices[0] < 0 or indices[-1] >= len(summed):
        raise WaveformError(f"the scored UIs fall outside the record at theta {theta!r} s")
    decoded_all = [decode(v, vdd) for v in summed]
    decoded = [decoded_all[i] for i in indices]
    errors = [k for k, (got, want) in enumerate(zip(decoded, levels)) if got != want]
    by_level = {str(level): sum(1 for k in errors if levels[k] == level) for level in (-1, 0, 1)}
    both = sum(1 for k in errors if decoded[k] is None)
    return {"errors": len(errors), "uis": len(levels), "theta_ns": theta * 1e9, "phase_ns": (theta * 1e9) % (ui_s * 1e9),
            "timing_margin_ns": _timing_margin(decoded_all, indices, dt, ui_s) * 1e9,
            "first_error_ui": errors[0] if errors else None, "errors_by_level": by_level, "both_high": both}


def best_phase(times: list[float], summed: list[float], levels: list[int], vdd: float, theta: float, ui_s: float,
               t0_s: float) -> dict:
    """The best of the ``PHASES`` sampling phases around ``theta``: fewest
    errors, then the widest timing margin."""
    step = ui_s / PHASES
    results = [sequence(times, summed, levels, vdd, theta + j * step, ui_s, t0_s) for j in range(PHASES)]
    best = min(results, key=lambda r: (r["errors"], -r["timing_margin_ns"]))
    return {**best, "errors_by_phase": [r["errors"] for r in results]}


def eye_at(times: list[float], vd: list[float], levels: list[int], phi: float, ui_s: float, t0_s: float, vth: float) -> dict:
    """The eye of one code's slicer input at sampling phase ``phi``."""
    dt = times[1] - times[0]
    samples = _samples(vd, times[0], dt, [t0_s + k * ui_s + phi - times[0] for k in range(len(levels))])
    p = [s for s, level in zip(samples, levels) if level > 0]
    z = [s for s, level in zip(samples, levels) if level == 0]
    n = [s for s, level in zip(samples, levels) if level < 0]
    if not p or not z or not n:
        raise WaveformError("the scored pattern has no UI at one of the three levels")
    height = min(min(n) - max(z), min(z) - max(p))
    # Signed distance of every sample to the threshold that separates it from
    # the adjacent level (sp fires below -vth, sn above +vth at the slicer input).
    margin = min([(-vth - s) for s in p] + [min(vth - s, s + vth) for s in z] + [(s - vth) for s in n])
    return {"phi_ns": phi * 1e9, "height_v": height, "margin_v": margin,
            "amplitude_v": (sum(n) / len(n) - sum(p) / len(p)) / 2,
            "levels_v": {"p": sum(p) / len(p), "z": sum(z) / len(z), "n": sum(n) / len(n)}}


def eye(times: list[float], vd: list[float], levels: list[int], theta: float, ui_s: float, t0_s: float,
        vth: float = VTH) -> dict:
    """The eye over the phase grid across one UI around ``theta``. The eye
    height is the maximum over the phases of the smaller opening between
    adjacent levels, taken as found and normalised to the outer-level
    amplitude; the eye width is the contiguous interval around that phase on
    which the height stays positive. The slicing margin is the maximum over
    the phases of the worst signed distance of a scored sample to the
    slicer thresholds ``+/- vth``; the slicing width is the contiguous
    interval around that phase on which every UI clears them."""
    step = EYE_STEP_NS * 1e-9
    count = int(round(ui_s / step))
    grid = [eye_at(times, vd, levels, theta + j * step, ui_s, t0_s, vth) for j in range(count)]

    def around(index: int, key: str) -> float:
        lo = index
        while lo > 0 and grid[lo - 1][key] > 0:
            lo -= 1
        hi = index
        while hi < count - 1 and grid[hi + 1][key] > 0:
            hi += 1
        return (hi - lo + 1) * step * 1e9

    best = max(grid, key=lambda g: g["height_v"])
    sharpest = max(grid, key=lambda g: g["margin_v"])
    amplitude = best["amplitude_v"]
    return {"best_phase_ns": best["phi_ns"], "phase_rel_ns": best["phi_ns"] % (ui_s * 1e9), "height_v": best["height_v"],
            "height_mv": best["height_v"] * 1e3, "amplitude_v": amplitude,
            "height_norm": best["height_v"] / amplitude if amplitude else float("nan"),
            "eye_width_ns": around(grid.index(best), "height_v") if best["height_v"] > 0 else 0.0,
            "margin_v": sharpest["margin_v"], "margin_phase_ns": sharpest["phi_ns"] % (ui_s * 1e9),
            "margin_height_mv": sharpest["height_v"] * 1e3,
            "slicing_width_ns": around(grid.index(sharpest), "margin_v") if sharpest["margin_v"] > 0 else 0.0,
            "levels_v": best["levels_v"],
            "profile": [(g["phi_ns"], g["height_v"], g["margin_v"]) for g in grid]}


def grade_unit(times: list[float], columns: dict[str, list[float]], levels: list[int], vdd: float, search_ns: tuple[float, float],
               ui_s: float = UI_S, t0_s: float = 0.0, codes: tuple[str, ...] = ("00", "01", "10", "11"),
               control: str = "x") -> dict:
    """One deck's result: the latency, each code's sequence check and eye, and
    the control instance's sequence check."""
    vd00 = columns["vd00"]
    theta = latency(times, vd00, levels, ui_s, *search_ns, t0_s=t0_s)
    out: dict = {"latency_ns": theta * 1e9, "codes": {}, "control": None}
    for code in codes:
        out["codes"][code] = {"sequence": best_phase(times, columns[f"d{code}"], levels, vdd, theta, ui_s, t0_s),
                              "eye": eye(times, columns[f"vd{code}"], levels, theta, ui_s, t0_s)}
    out["control"] = best_phase(times, columns[f"d{control}"], levels, vdd, theta, ui_s, t0_s)
    return out


__all__ = ["UI_S", "VTH", "PHASES", "EYE_STEP_NS", "SN_FLOOR", "SP_FLOOR", "BOTH_FLOOR", "WaveformError", "load_wrdata", "parse_wrdata",
           "decode", "latency", "sequence", "best_phase", "eye_at", "eye", "grade_unit"]
