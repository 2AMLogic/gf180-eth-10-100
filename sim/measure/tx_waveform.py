"""Measure and grade a differential transmit waveform (100BASE-TX MLT-3 or a
two-level 10BASE-TX stream).

BLOCK-SPECIFIC MEASUREMENT LAYER. The harness records scalar ngspice
expressions; this module takes the waveform itself -- ``(time, voltage)``
samples of the *differential* voltage, from :func:`load_wrdata` on an ngspice
``wrdata`` dump or built in Python -- and measures what the transmit spec
rows talk about: peak-to-peak swing, and the rise / fall time of every
level-to-level transition measured between two fractions of that
transition's own amplitude. :func:`grade` compares the measurements with a
:class:`Limits` object.

THRESHOLDS ARE CONFIG, NOT LITERALS. :func:`Limits.load` reads them from a
JSON file (:data:`DEFAULT_LIMITS_PATH`, ``sim/limits/tx_waveform.json``).
Nothing in this module knows a spec number; the file carries a ``status``
so a verdict can say it was taken against draft limits, never against the
ratified spec, until issue #1 lands.

Pure standard library: no numpy, so it imports the same way in a bare agent
container as on a developer box.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

#: The committed thresholds, relative to this file: ``sim/limits/tx_waveform.json``.
DEFAULT_LIMITS_PATH = Path(__file__).resolve().parent.parent / "limits" / "tx_waveform.json"


class WaveformError(ValueError):
    """A waveform or a limits file that cannot be measured or applied."""


# ---------------------------------------------------------------------------
# waveform input
# ---------------------------------------------------------------------------

def load_wrdata(path: str | os.PathLike[str], column: int = 1) -> tuple[list[float], list[float]]:
    """``(time, value)`` samples from an ngspice ``wrdata`` file.

    ``wrdata`` writes one line per time point with ``time value`` pairs for
    every vector it was given; ``column`` (1-based) selects which vector.
    Blank lines are skipped; any other line with fewer than ``2 * column``
    numbers, a non-numeric field, a non-finite value, fewer than two samples
    or a time axis that does not strictly increase is a
    :class:`WaveformError` naming the file and line, because a silently
    parsed partial waveform would grade as if it were complete.
    """
    path = Path(path)
    if column < 1:
        raise WaveformError(f"{path}: column must be >= 1, got {column}")
    times: list[float] = []
    values: list[float] = []
    try:
        text = path.read_text()
    except OSError as exc:
        raise WaveformError(f"{path}: cannot be read: {exc}") from exc
    for lineno, raw in enumerate(text.splitlines(), start=1):
        parts = raw.split()
        if not parts:
            continue
        if len(parts) < 2 * column:
            raise WaveformError(
                f"{path}: line {lineno} has {len(parts)} field(s), needs the "
                f"{column}. vector's time and value ({2 * column})"
            )
        try:
            t = float(parts[2 * column - 2])
            v = float(parts[2 * column - 1])
        except ValueError as exc:
            raise WaveformError(f"{path}: line {lineno} is not numeric: {raw.strip()!r}") from exc
        if not (math.isfinite(t) and math.isfinite(v)):
            raise WaveformError(f"{path}: line {lineno} is not finite: {raw.strip()!r}")
        times.append(t)
        values.append(v)
    _check_waveform(path, times, values)
    return times, values


def _check_waveform(where, t, v) -> None:
    if len(t) != len(v):
        raise WaveformError(f"{where}: {len(t)} time(s) for {len(v)} value(s)")
    if len(t) < 2:
        raise WaveformError(f"{where}: a waveform needs at least two samples, got {len(t)}")
    if any(not math.isfinite(x) for x in t) or any(not math.isfinite(x) for x in v):
        raise WaveformError(f"{where}: every sample must be finite")
    for i in range(1, len(t)):
        if not t[i] > t[i - 1]:
            raise WaveformError(
                f"{where}: time must strictly increase (t[{i - 1}]={t[i - 1]!r}, t[{i}]={t[i]!r})"
            )


def differential(v_p, v_m) -> list[float]:
    """``v_p - v_m``, the differential voltage of a pair of single-ended traces."""
    if len(v_p) != len(v_m):
        raise WaveformError(f"pair traces differ in length: {len(v_p)} vs {len(v_m)}")
    return [p - m for p, m in zip(v_p, v_m, strict=True)]


# ---------------------------------------------------------------------------
# measurements
# ---------------------------------------------------------------------------

def vpp(v) -> float:
    """Peak-to-peak voltage: ``max - min``."""
    return max(v) - min(v)


@dataclass(frozen=True)
class Edge:
    """One level-to-level transition.

    ``v_from`` / ``v_to`` are the nominal levels the signal left and entered
    (see :func:`find_edges`). ``t_start`` / ``t_end`` are the last sample
    inside the start level's band and the first sample inside the end
    level's band. ``t_low`` / ``t_high`` are the interpolated times the
    signal crosses ``v_from + low_pct * (v_to - v_from)`` and the same with
    ``high_pct`` -- for a rise the 10 % and 90 % points, for a fall the 90 %
    and 10 % points -- and :attr:`duration` is their difference, the edge's
    rise or fall time.
    """

    v_from: float
    v_to: float
    t_start: float
    t_end: float
    t_low: float
    t_high: float

    @property
    def rising(self) -> bool:
        return self.v_to > self.v_from

    @property
    def falling(self) -> bool:
        return self.v_to < self.v_from

    @property
    def duration(self) -> float:
        return self.t_high - self.t_low


def nominal_levels(v, levels: int = 3) -> list[float]:
    """The ``levels`` equally spaced levels a signal of this swing occupies,
    from its minimum to its maximum: three for MLT-3 (``-A, 0, +A``), two
    for a two-level stream."""
    if levels < 2:
        raise WaveformError(f"levels must be >= 2, got {levels}")
    lo, hi = min(v), max(v)
    step = (hi - lo) / (levels - 1)
    return [lo + k * step for k in range(levels)]


def _crossing(t, v, start: int, stop: int, target: float, upward: bool) -> tuple[int, float]:
    """Return the first crossing's left sample index and interpolated time."""
    if v[start] == target:
        return start, t[start]
    for j in range(start + 1, stop + 1):
        v0, v1 = v[j - 1], v[j]
        bracketed = v0 < target <= v1 if upward else v0 > target >= v1
        if bracketed:
            when = t[j - 1] + (target - v0) * (t[j] - t[j - 1]) / (v1 - v0)
            return j - 1, when
    raise WaveformError(f"no crossing of {target!r} between t={t[start]!r} and t={t[stop]!r}")


def _level_visits(v, levels, tolerance):
    """Yield the level, first and last in-band sample for each successive visit."""
    current = None
    first = last = 0
    for i, value in enumerate(v):
        level = next((level for level in levels if abs(value - level) <= tolerance), None)
        if level is None:
            continue
        if level != current:
            if current is not None:
                yield current, first, last
            current, first = level, i
        last = i
    if current is not None:
        yield current, first, last


def find_edges(
    t, v, *, levels: int = 3, band: float = 0.1, low_pct: float = 0.1, high_pct: float = 0.9
) -> list[Edge]:
    """Every transition between two of the waveform's ``levels`` nominal levels.

    A sample is *at* a level when it lies within ``band`` of one level step
    from it. Walking the waveform, each time the signal is at a level other
    than the last one it was at, that pair is an edge; samples outside every
    band (the transition itself, ringing) are skipped, and ringing that
    returns to the same level is not an edge. ``low_pct`` / ``high_pct``
    select the two fractions of the edge's own amplitude that bound its
    duration. A transition that lands a sample inside an *intermediate*
    level's band is reported as two edges, which is what an MLT-3 stream
    (adjacent levels only) never does. An edge without samples bracketing
    the requested crossings raises :class:`WaveformError`.
    """
    _check_waveform("waveform", t, v)
    if not 0 <= low_pct < high_pct <= 1:
        raise WaveformError(f"need 0 <= low_pct < high_pct <= 1, got {low_pct!r}, {high_pct!r}")
    if band <= 0 or band >= 0.5:
        raise WaveformError(f"band must be in (0, 0.5) of a level step, got {band!r}")
    lv = nominal_levels(v, levels)
    step = lv[1] - lv[0]
    if step == 0:
        return []
    edges: list[Edge] = []
    for source, destination in pairwise(_level_visits(v, lv, band * step)):
        v_from, first, departure = source
        v_to, arrival, stop = destination
        upward = v_to > v_from
        low = v_from + low_pct * (v_to - v_from)
        high = v_from + high_pct * (v_to - v_from)
        # A wide source band may contain the low crossing.
        start = departure
        while start > first and (v[start] > low if upward else v[start] < low):
            start -= 1
        segment, t_low = _crossing(t, v, start, stop, low, upward)
        _, t_high = _crossing(t, v, segment, stop, high, upward)
        edges.append(Edge(v_from, v_to, t[departure], t[arrival], t_low, t_high))
    return edges


@dataclass
class Metrics:
    """What :func:`measure` found in a waveform."""

    vpp: float
    edges: list[Edge]
    samples: int
    t_start: float
    t_end: float

    @property
    def rises(self) -> list[float]:
        return [e.duration for e in self.edges if e.rising]

    @property
    def falls(self) -> list[float]:
        return [e.duration for e in self.edges if e.falling]

    @property
    def n_edges(self) -> int:
        return len(self.edges)


def measure(
    t, v, *, levels: int = 3, band: float = 0.1, low_pct: float = 0.1, high_pct: float = 0.9
) -> Metrics:
    """Swing and edges of one differential waveform (see :func:`find_edges`)."""
    return Metrics(
        vpp=vpp(v),
        edges=find_edges(t, v, levels=levels, band=band, low_pct=low_pct, high_pct=high_pct),
        samples=len(t),
        t_start=t[0],
        t_end=t[-1],
    )


# ---------------------------------------------------------------------------
# limits and grading
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Limits:
    """Thresholds read from a JSON config (see :func:`Limits.load`).

    ``vpp_min`` / ``vpp_max`` bound the differential peak-to-peak swing in
    volts; ``rise_min_s`` .. ``fall_max_s`` bound every edge's duration in
    seconds; ``edge`` carries how an edge is measured; ``min_edges`` is how
    many edges a waveform must have before it is graded at all (a flat or
    truncated trace fails here rather than passing vacuously). ``status``
    and ``source`` travel with every verdict taken against these limits.
    """

    vpp_min: float
    vpp_max: float
    rise_min_s: float
    rise_max_s: float
    fall_min_s: float
    fall_max_s: float
    low_pct: float = 0.1
    high_pct: float = 0.9
    levels: int = 3
    band: float = 0.1
    min_edges: int = 1
    status: str = "unspecified"
    source: str = ""
    path: str = ""

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> "Limits":
        """Read :data:`DEFAULT_LIMITS_PATH`, or the file ``path`` names."""
        path = Path(path) if path is not None else DEFAULT_LIMITS_PATH
        try:
            text = path.read_text()
        except OSError as exc:
            raise WaveformError(f"{path}: cannot be read: {exc}") from exc
        try:
            doc = json.loads(text)
        except ValueError as exc:
            raise WaveformError(f"{path} is not valid JSON: {exc}") from exc
        return cls.from_dict(doc, where=str(path), path=str(path))

    @classmethod
    def from_dict(cls, doc, where: str = "limits", path: str = "") -> "Limits":
        """Build limits from an already-decoded mapping, validating every field."""
        if not isinstance(doc, dict):
            raise WaveformError(f"{where}: limits must be a JSON object, got {type(doc).__name__}")
        where = f"{where}: "
        vpp = _span(doc, "vpp", where, "V")
        rise = _span(doc, "rise_s", where, "s")
        fall = _span(doc, "fall_s", where, "s")
        edge = doc.get("edge", {})
        if not isinstance(edge, dict):
            raise WaveformError(f"{where}'edge' must be an object, got {type(edge).__name__}")
        low_pct = _number(edge, "low_pct", where + "'edge': ", 0.0, 1.0)
        high_pct = _number(edge, "high_pct", where + "'edge': ", 0.0, 1.0)
        if not low_pct < high_pct:
            raise WaveformError(f"{where}'edge.low_pct' must be below 'edge.high_pct'")
        levels = edge.get("levels", 3)
        if isinstance(levels, bool) or not isinstance(levels, int) or levels < 2:
            raise WaveformError(f"{where}'edge.levels' must be an integer >= 2, got {levels!r}")
        band = _number(edge, "band", where + "'edge': ", 0.0, 0.5)
        if band == 0.0:
            raise WaveformError(f"{where}'edge.band' must be above 0")
        min_edges = doc.get("min_edges", 1)
        if isinstance(min_edges, bool) or not isinstance(min_edges, int) or min_edges < 0:
            raise WaveformError(f"{where}'min_edges' must be an integer >= 0, got {min_edges!r}")
        status = doc.get("status", "unspecified")
        if not isinstance(status, str) or not status.strip():
            raise WaveformError(f"{where}'status' must be a non-blank string, got {status!r}")
        source = doc.get("source", "")
        if not isinstance(source, str):
            raise WaveformError(f"{where}'source' must be a string, got {type(source).__name__}")
        return cls(
            vpp_min=vpp[0], vpp_max=vpp[1],
            rise_min_s=rise[0], rise_max_s=rise[1],
            fall_min_s=fall[0], fall_max_s=fall[1],
            low_pct=low_pct, high_pct=high_pct, levels=levels, band=band,
            min_edges=min_edges, status=status.strip(), source=source, path=path,
        )


def _number(doc: dict, key: str, where: str, lo: float, hi: float) -> float:
    if key not in doc:
        raise WaveformError(f"{where}{key!r} is required")
    value = doc[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise WaveformError(f"{where}{key!r} must be a finite number, got {value!r}")
    value = float(value)
    if not lo <= value <= hi:
        raise WaveformError(f"{where}{key!r} must be in [{lo:g}, {hi:g}], got {value!r}")
    return value


def _span(doc: dict, key: str, where: str, unit: str) -> tuple[float, float]:
    span = doc.get(key)
    if not isinstance(span, dict):
        raise WaveformError(f"{where}{key!r} must be an object with 'min' and 'max' in {unit}")
    lo = _number(span, "min", f"{where}{key!r}: ", -math.inf, math.inf)
    hi = _number(span, "max", f"{where}{key!r}: ", -math.inf, math.inf)
    if not lo <= hi:
        raise WaveformError(f"{where}{key!r}: min {lo!r} is above max {hi!r}")
    return lo, hi


@dataclass
class Verdict:
    """The result of grading one waveform: whether it passed, why not, and
    the measurements and limits the decision was taken on."""

    passed: bool
    failures: list[str] = field(default_factory=list)
    metrics: Metrics | None = None
    limits: Limits | None = None

    @property
    def limits_status(self) -> str:
        return self.limits.status if self.limits is not None else "unspecified"

    def as_dict(self) -> dict:
        metrics = self.metrics
        return {
            "passed": self.passed,
            "failures": list(self.failures),
            "limits_status": self.limits_status,
            "metrics": None if metrics is None else {
                "vpp": metrics.vpp,
                "samples": metrics.samples,
                "t_start": metrics.t_start,
                "t_end": metrics.t_end,
                "rises": metrics.rises,
                "falls": metrics.falls,
            },
        }


def _fmt_seconds(value: float) -> str:
    return f"{value * 1e9:.4g} ns"


def grade(metrics: Metrics, limits: Limits) -> Verdict:
    """Compare ``metrics`` with ``limits``; every violation is one failure line."""
    failures: list[str] = []
    if metrics.n_edges < limits.min_edges:
        failures.append(
            f"only {metrics.n_edges} edge(s) found, at least {limits.min_edges} expected "
            "(flat or truncated waveform)"
        )
    if not limits.vpp_min <= metrics.vpp <= limits.vpp_max:
        failures.append(
            f"vpp {metrics.vpp:.6g} V outside [{limits.vpp_min:g}, {limits.vpp_max:g}] V"
        )
    failures += _edge_failures(
        [e for e in metrics.edges if e.rising], "rise", limits.rise_min_s, limits.rise_max_s
    )
    failures += _edge_failures(
        [e for e in metrics.edges if e.falling], "fall", limits.fall_min_s, limits.fall_max_s
    )
    return Verdict(passed=not failures, failures=failures, metrics=metrics, limits=limits)


def _edge_failures(edges: list[Edge], kind: str, lo: float, hi: float) -> list[str]:
    return [
        f"{kind} time {_fmt_seconds(e.duration)} at t={_fmt_seconds(e.t_low)} "
        f"outside [{_fmt_seconds(lo)}, {_fmt_seconds(hi)}]"
        for e in edges
        if not lo <= e.duration <= hi
    ]


def grade_waveform(t, v, limits: Limits) -> Verdict:
    """:func:`grade` of :func:`measure`, measuring the edge the way ``limits`` says."""
    metrics = measure(
        t, v, levels=limits.levels, band=limits.band, low_pct=limits.low_pct, high_pct=limits.high_pct
    )
    return grade(metrics, limits)
