"""Measure and grade a differential transmit waveform (100BASE-TX MLT-3 or a
two-level 10BASE-TX stream).

BLOCK-SPECIFIC MEASUREMENT LAYER. The harness records scalar ngspice
expressions; this module takes the waveform itself -- ``(time, voltage)``
samples of the *differential* voltage, from :func:`load_wrdata` on an ngspice
``wrdata`` dump or built in Python -- and measures what the transmit spec
rows talk about: the +1 and -1 peak levels, each sampled on a hold that
lasted long enough to be settled; their symmetry; and the rise / fall time
of every level-to-level transition, measured between two fractions of that
transition's own amplitude, with the pattern-wide mismatch between those
times. :func:`grade` compares the measurements with a :class:`Limits`
object and names the spec row each violation falls under.

THRESHOLDS ARE CONFIG, NOT LITERALS. :func:`Limits.load` reads them from a
JSON file (:data:`DEFAULT_LIMITS_PATH`, ``sim/limits/tx_waveform.json``).
Nothing in this module knows a spec number; the file carries a ``status``
so a verdict can say it was taken against proposed limits, never against
the ratified spec, until the spec is ratified.

Pure standard library: no numpy, so it imports the same way in a bare agent
container as on a developer box.
"""

from __future__ import annotations

import bisect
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
    rise or fall time. ``t_mid`` is the interpolated crossing of the step's
    midpoint.
    """

    v_from: float
    v_to: float
    t_start: float
    t_end: float
    t_low: float
    t_high: float
    t_mid: float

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
        _, t_mid = _crossing(t, v, segment, stop, v_from + 0.5 * (v_to - v_from), upward)
        edges.append(Edge(v_from, v_to, t[departure], t[arrival], t_low, t_high, t_mid))
    return edges


@dataclass(frozen=True)
class Hold:
    """One visit to a level that lasted long enough to be sampled.

    ``level`` is the nominal level visited (see :func:`find_holds`),
    ``t_enter`` / ``t_leave`` the 50 % crossings of the edges that entered
    and left it, ``t_sample`` the midpoint of the hold's third UI and
    ``value`` the interpolated voltage there.
    """

    level: float
    t_enter: float
    t_leave: float
    t_sample: float
    value: float

    @property
    def duration(self) -> float:
        return self.t_leave - self.t_enter


def _value_at(t, v, when: float) -> float:
    """The voltage at ``when``, linear between the samples that bracket it."""
    i = bisect.bisect_left(t, when)
    if i < len(t) and t[i] == when:
        return v[i]
    if i == 0 or i == len(t):
        raise WaveformError(f"t={when!r} is outside the waveform (t[0]={t[0]!r}, t[-1]={t[-1]!r})")
    return v[i - 1] + (when - t[i - 1]) * (v[i] - v[i - 1]) / (t[i] - t[i - 1])


def find_holds(
    t, v, edges: list[Edge], *, ui: float, levels: int = 3, hold_uis: int = 3, band: float = 0.1
) -> list[Hold]:
    """The visits to a level that were held for at least ``hold_uis`` UI.

    A hold is the time between two consecutive edges, both of which bound a
    visit to one level. It qualifies when the edges' 50 % crossings are at
    least ``hold_uis - 0.5`` UI apart -- a hold one UI shorter never is --
    and the signal is still inside the level's band at the midpoint of the
    hold's ``hold_uis``-th UI, counted from the entering edge. That midpoint
    is where the level is sampled. A visit that begins or ends with the
    trace is not a hold: nothing shows how long the level was held.
    """
    if not math.isfinite(ui) or ui <= 0:
        raise WaveformError(f"ui must be above 0, got {ui!r}")
    if isinstance(hold_uis, bool) or not isinstance(hold_uis, int) or hold_uis < 2:
        raise WaveformError(f"hold_uis must be an integer >= 2, got {hold_uis!r}")
    lv = nominal_levels(v, levels)
    tolerance = band * (lv[1] - lv[0])
    holds: list[Hold] = []
    for entering, leaving in pairwise(edges):
        t_enter = entering.t_mid
        if leaving.t_mid - t_enter < (hold_uis - 0.5) * ui:
            continue
        t_sample = t_enter + (hold_uis - 0.5) * ui
        value = _value_at(t, v, t_sample)
        if abs(value - leaving.v_from) <= tolerance:
            holds.append(Hold(leaving.v_from, t_enter, leaving.t_mid, t_sample, value))
    return holds


@dataclass
class Metrics:
    """What :func:`measure` found in a waveform.

    ``levels`` are the nominal levels the edges and holds were found
    against; with three they are the -1, 0 and +1 of MLT-3, with two the
    bottom and top level of a two-level stream. The peak properties speak
    of the +1 and -1 level and mean the top and bottom one.
    """

    vpp: float
    edges: list[Edge]
    samples: int
    t_start: float
    t_end: float
    levels: list[float] = field(default_factory=list)
    holds: list[Hold] = field(default_factory=list)

    @property
    def rises(self) -> list[float]:
        return [e.duration for e in self.edges if e.rising]

    @property
    def falls(self) -> list[float]:
        return [e.duration for e in self.edges if e.falling]

    @property
    def n_edges(self) -> int:
        return len(self.edges)

    @property
    def edge_mismatch(self) -> float | None:
        """``max - min`` over the duration of every edge in the waveform;
        ``None`` when there is no edge."""
        durations = [e.duration for e in self.edges]
        return max(durations) - min(durations) if durations else None

    @property
    def peak_pos(self) -> float | None:
        """Mean magnitude of the +1 level's samples; ``None`` if it was
        never held long enough to sample."""
        return self._peak(-1)

    @property
    def peak_neg(self) -> float | None:
        """Mean magnitude of the -1 level's samples; ``None`` if it was
        never held long enough to sample."""
        return self._peak(0)

    def _peak(self, index: int) -> float | None:
        if not self.levels:
            return None
        return _mean(abs(h.value) for h in self.holds if h.level == self.levels[index])

    @property
    def symmetry_pct(self) -> float | None:
        """100 times the +1 peak over the -1 peak, or ``None`` when either
        is unmeasured or the -1 peak is zero."""
        peak_pos, peak_neg = self.peak_pos, self.peak_neg
        if peak_pos is None or not peak_neg:
            return None
        return 100.0 * peak_pos / peak_neg


def _mean(values) -> float | None:
    values = list(values)
    return sum(values) / len(values) if values else None


def measure(
    t, v, *, levels: int = 3, band: float = 0.1, low_pct: float = 0.1, high_pct: float = 0.9,
    ui: float | None = None, hold_uis: int = 3,
) -> Metrics:
    """Swing, edges and (when ``ui`` is given) sampled levels of one
    differential waveform (see :func:`find_edges` and :func:`find_holds`)."""
    edges = find_edges(t, v, levels=levels, band=band, low_pct=low_pct, high_pct=high_pct)
    return Metrics(
        vpp=vpp(v),
        edges=edges,
        samples=len(t),
        t_start=t[0],
        t_end=t[-1],
        levels=nominal_levels(v, levels),
        holds=(
            [] if ui is None
            else find_holds(t, v, edges, ui=ui, levels=levels, hold_uis=hold_uis, band=band)
        ),
    )


# ---------------------------------------------------------------------------
# limits and grading
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Limits:
    """Thresholds read from a JSON config (see :func:`Limits.load`).

    ``peak_min_v`` / ``peak_max_v`` bound the magnitude of the +1 and of the
    -1 level in volts, every sampled hold on its own; ``symmetry_min_pct`` ..
    ``symmetry_max_pct`` bound 100 times one over the other.
    ``rise_min_s`` .. ``fall_max_s`` bound every edge's duration in seconds
    and ``mismatch_max_s`` the difference between the longest and the
    shortest. ``ui_s`` is one unit interval and ``hold_uis`` how many UIs a
    level must be held to be sampled; ``edge`` carries how an edge is
    measured; ``min_edges`` is how many edges a waveform must have before
    it is graded at all (a flat or truncated trace fails here rather than
    passing vacuously). ``rows`` names, per check, the spec table row it
    grades. ``status`` and ``source`` travel with every verdict taken
    against these limits.
    """

    peak_min_v: float
    peak_max_v: float
    symmetry_min_pct: float
    symmetry_max_pct: float
    rise_min_s: float
    rise_max_s: float
    fall_min_s: float
    fall_max_s: float
    mismatch_max_s: float
    ui_s: float
    hold_uis: int = 3
    low_pct: float = 0.1
    high_pct: float = 0.9
    levels: int = 3
    band: float = 0.1
    min_edges: int = 1
    rows: dict[str, int] = field(default_factory=dict)
    status: str = "unspecified"
    source: str = ""
    path: str = ""

    def row(self, check: str) -> int:
        """The spec table row the named check (``peak``, ``symmetry``,
        ``rise_fall``) grades."""
        return self.rows[check]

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
        peak = _span(doc, "peak_v", where, "V")
        vpp = _span(doc, "vpp", where, "V")
        if not all(math.isclose(2 * bound, swing) for bound, swing in zip(peak, vpp, strict=True)):
            raise WaveformError(
                f"{where}'vpp' restates 'peak_v' for symmetric levels and must be twice it, "
                f"got {vpp} for {peak}"
            )
        symmetry = _span(doc, "symmetry_pct", where, "%")
        rise = _span(doc, "rise_s", where, "s")
        fall = _span(doc, "fall_s", where, "s")
        mismatch_at = where + "'edge_mismatch_s': "
        mismatch = _number(
            _object(doc, "edge_mismatch_s", where), "max", mismatch_at, 0.0, math.inf
        )
        amplitude = _object(doc, "amplitude", where)
        ui_s = _number(amplitude, "ui_s", where + "'amplitude': ", 0.0, math.inf)
        if ui_s == 0.0:
            raise WaveformError(f"{where}'amplitude.ui_s' must be above 0")
        hold_uis = amplitude.get("hold_uis", 3)
        if isinstance(hold_uis, bool) or not isinstance(hold_uis, int) or hold_uis < 2:
            raise WaveformError(
                f"{where}'amplitude.hold_uis' must be an integer >= 2, got {hold_uis!r}"
            )
        edge = _object(doc, "edge", where)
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
        rows = _object(doc, "rows", where)
        table = {}
        for check in ("peak", "symmetry", "rise_fall"):
            number = rows.get(check)
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise WaveformError(
                    f"{where}'rows.{check}' must be an integer >= 1, got {number!r}"
                )
            table[check] = number
        status = doc.get("status", "unspecified")
        if not isinstance(status, str) or not status.strip():
            raise WaveformError(f"{where}'status' must be a non-blank string, got {status!r}")
        source = doc.get("source", "")
        if not isinstance(source, str):
            raise WaveformError(f"{where}'source' must be a string, got {type(source).__name__}")
        return cls(
            peak_min_v=peak[0], peak_max_v=peak[1],
            symmetry_min_pct=symmetry[0], symmetry_max_pct=symmetry[1],
            rise_min_s=rise[0], rise_max_s=rise[1],
            fall_min_s=fall[0], fall_max_s=fall[1],
            mismatch_max_s=mismatch, ui_s=ui_s, hold_uis=hold_uis,
            low_pct=low_pct, high_pct=high_pct, levels=levels, band=band,
            min_edges=min_edges, rows=table, status=status.strip(), source=source, path=path,
        )


def _object(doc: dict, key: str, where: str) -> dict:
    value = doc.get(key)
    if not isinstance(value, dict):
        raise WaveformError(f"{where}{key!r} must be an object, got {type(value).__name__}")
    return value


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
                "levels": list(metrics.levels),
                "holds": [
                    {"level": h.level, "t_sample": h.t_sample, "value": h.value}
                    for h in metrics.holds
                ],
                "peak_pos": metrics.peak_pos,
                "peak_neg": metrics.peak_neg,
                "symmetry_pct": metrics.symmetry_pct,
                "rises": metrics.rises,
                "falls": metrics.falls,
                "edge_mismatch": metrics.edge_mismatch,
            },
        }


def _fmt_seconds(value: float) -> str:
    return f"{value * 1e9:.4g} ns"


def _fmt_volts(value: float) -> str:
    return f"{value:.6g} V"


def grade(metrics: Metrics, limits: Limits) -> Verdict:
    """Compare ``metrics`` with ``limits``; every violation is one failure
    line naming the spec row it falls under."""
    failures: list[str] = []
    if metrics.n_edges < limits.min_edges:
        failures.append(
            f"only {metrics.n_edges} edge(s) found, at least {limits.min_edges} expected "
            "(flat or truncated waveform)"
        )
    for name, level in (("+1", metrics.levels[-1]), ("-1", metrics.levels[0])):
        failures += _peak_failures(metrics, name, level, limits)
    failures += _symmetry_failures(metrics, limits)
    rise_fall = f"row {limits.row('rise_fall')}: "
    failures += _edge_failures(
        [e for e in metrics.edges if e.rising], "rise", limits.rise_min_s, limits.rise_max_s,
        rise_fall,
    )
    failures += _edge_failures(
        [e for e in metrics.edges if e.falling], "fall", limits.fall_min_s, limits.fall_max_s,
        rise_fall,
    )
    mismatch = metrics.edge_mismatch
    if mismatch is not None and mismatch > limits.mismatch_max_s:
        durations = [e.duration for e in metrics.edges]
        failures.append(
            f"{rise_fall}rise/fall mismatch {_fmt_seconds(mismatch)} "
            f"(max {_fmt_seconds(max(durations))}, min {_fmt_seconds(min(durations))}) "
            f"outside [0 ns, {_fmt_seconds(limits.mismatch_max_s)}]"
        )
    return Verdict(passed=not failures, failures=failures, metrics=metrics, limits=limits)


def _peak_failures(metrics: Metrics, name: str, level: float, limits: Limits) -> list[str]:
    """Failures of one polarity's sampled holds: the absence of any, or
    every sample outside the peak window on its own."""
    row = f"row {limits.row('peak')}: "
    holds = [hold for hold in metrics.holds if hold.level == level]
    if not holds:
        return [
            f"{row}{name} peak not measured: no {name} level held for at least "
            f"{limits.hold_uis} UI "
            f"({_fmt_seconds(limits.hold_uis * limits.ui_s)}) between two edges"
        ]
    return [
        f"{row}{name} peak {_fmt_volts(abs(hold.value))} at t={_fmt_seconds(hold.t_sample)} "
        f"outside [{limits.peak_min_v:g}, {limits.peak_max_v:g}] V"
        for hold in holds
        if not limits.peak_min_v <= abs(hold.value) <= limits.peak_max_v
    ]


def _symmetry_failures(metrics: Metrics, limits: Limits) -> list[str]:
    row = f"row {limits.row('symmetry')}: "
    symmetry = metrics.symmetry_pct
    if symmetry is None:
        return [f"{row}symmetry not measured: needs a +1 and a -1 peak"]
    if limits.symmetry_min_pct <= symmetry <= limits.symmetry_max_pct:
        return []
    return [
        f"{row}symmetry {symmetry:.4g} % (+1 peak {_fmt_volts(metrics.peak_pos)} over "
        f"-1 peak {_fmt_volts(metrics.peak_neg)}) "
        f"outside [{limits.symmetry_min_pct:g}, {limits.symmetry_max_pct:g}] %"
    ]


def _edge_failures(edges: list[Edge], kind: str, lo: float, hi: float, row: str) -> list[str]:
    return [
        f"{row}{kind} time {_fmt_seconds(e.duration)} at t={_fmt_seconds(e.t_low)} "
        f"outside [{_fmt_seconds(lo)}, {_fmt_seconds(hi)}]"
        for e in edges
        if not lo <= e.duration <= hi
    ]


def grade_waveform(t, v, limits: Limits) -> Verdict:
    """:func:`grade` of :func:`measure`, measuring the edges and sampling the
    levels the way ``limits`` says."""
    metrics = measure(
        t, v, levels=limits.levels, band=limits.band, low_pct=limits.low_pct,
        high_pct=limits.high_pct, ui=limits.ui_s, hold_uis=limits.hold_uis,
    )
    return grade(metrics, limits)
