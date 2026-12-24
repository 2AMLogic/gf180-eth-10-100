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
    t, v, *, levels: int = 3, band: float = 0.1, low_pct: float = 0.1, high_pct: float = 0.9,
    nominal: list[float] | None = None,
) -> list[Edge]:
    """Every transition between two of the waveform's ``levels`` nominal levels.

    The levels are ``nominal_levels(v, levels)`` unless ``nominal`` gives
    them (for a slice of a longer waveform, whose own extremes may not be
    its levels). A sample is *at* a level when it lies within ``band`` of one
    level step from it. Walking the waveform, each time the signal is at a
    level other than the last one it was at, that pair is an edge; samples
    outside every band (the transition itself, ringing) are skipped, and
    ringing that returns to the same level is not an edge. ``low_pct`` /
    ``high_pct`` select the two fractions of the edge's own amplitude that
    bound its duration. A transition that lands a sample inside an
    *intermediate* level's band is reported as two edges, which is what an
    MLT-3 stream (adjacent levels only) never does. An edge without samples
    bracketing the requested crossings raises :class:`WaveformError`.
    """
    _check_waveform("waveform", t, v)
    if not 0 <= low_pct < high_pct <= 1:
        raise WaveformError(f"need 0 <= low_pct < high_pct <= 1, got {low_pct!r}, {high_pct!r}")
    if band <= 0 or band >= 0.5:
        raise WaveformError(f"band must be in (0, 0.5) of a level step, got {band!r}")
    lv = nominal_levels(v, levels) if nominal is None else list(nominal)
    if len(lv) < 2:
        raise WaveformError(f"a waveform needs at least two levels, got {lv!r}")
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


# ---------------------------------------------------------------------------
# 10BASE-TX: half-bit and link-pulse sampling (row 14)
# ---------------------------------------------------------------------------

#: Committed row-14 thresholds, relative to this file.
DEFAULT_10BASET_LIMITS_PATH = Path(__file__).resolve().parent.parent / "limits" / "tx_10baset.json"


#: A gap shorter than this, as a multiple of the nominal pulse width, is not
#: idle: no two link pulses come that close (NLPs 62.5 us apart, FLP pulses
#: 62.5 us apart) and no Manchester gap is that long.
MIN_IDLE_PULSES = 1.5


@dataclass(frozen=True)
class Limits10:
    """Row-14 thresholds read from a JSON config (see :func:`Limits10.load`).

    ``min_idle_s`` is how long the driver must sit at the middle level for a
    gap to be idle (``MIN_IDLE_PULSES`` times ``pulse_s`` unless the file sets
    it); ``min_pulses`` is how many link pulses a waveform must have scored
    before the row is graded (a bench with an NLP sets 1, so an NLP that is
    missing, merged into the data or too short to be a pulse fails as not
    measured instead of passing unnoticed)."""

    peak_min_v: float
    peak_max_v: float
    halfbit_s: float
    sample_frac: float
    min_halfbits: int
    pulse_s: float
    pulse_frac: float
    low_pct: float
    high_pct: float
    band: float
    row: int
    status: str
    source: str
    path: str
    min_idle_s: float | None = None
    min_pulses: int = 0

    @property
    def idle_s(self) -> float:
        """The least gap that counts as idle, in seconds."""
        return MIN_IDLE_PULSES * self.pulse_s if self.min_idle_s is None else self.min_idle_s

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> "Limits10":
        path = Path(path) if path is not None else DEFAULT_10BASET_LIMITS_PATH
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
    def from_dict(cls, doc, where: str = "limits", path: str = "") -> "Limits10":
        if not isinstance(doc, dict):
            raise WaveformError(f"{where}: limits must be a JSON object, got {type(doc).__name__}")
        w = f"{where}: "
        peak = _span(doc, "peak_v", w, "V")
        halfbit = _number(doc, "halfbit_s", w, 1e-15, math.inf)
        frac = _number(doc, "sample_frac", w, 0.0, 1.0)
        min_halfbits = doc.get("min_halfbits", 4)
        if isinstance(min_halfbits, bool) or not isinstance(min_halfbits, int) or min_halfbits < 1:
            raise WaveformError(f"{w}'min_halfbits' must be an integer >= 1, got {min_halfbits!r}")
        pulse = _number(doc, "pulse_s", w, 1e-15, math.inf)
        pfrac = _number(doc, "pulse_frac", w, 0.0, 1.0)
        edge = _object(doc, "edge", w)
        low_pct = _number(edge, "low_pct", w + "'edge': ", 0.0, 1.0)
        high_pct = _number(edge, "high_pct", w + "'edge': ", 0.0, 1.0)
        if not low_pct < high_pct:
            raise WaveformError(f"{w}'edge.low_pct' must be below 'edge.high_pct'")
        band = _number(edge, "band", w + "'edge': ", 0.0, 0.5)
        row = doc.get("row", 14)
        if isinstance(row, bool) or not isinstance(row, int) or row < 1:
            raise WaveformError(f"{w}'row' must be an integer >= 1, got {row!r}")
        status = doc.get("status", "unspecified")
        if not isinstance(status, str) or not status.strip():
            raise WaveformError(f"{w}'status' must be a non-blank string, got {status!r}")
        source = doc.get("source", "")
        if not isinstance(source, str):
            raise WaveformError(f"{w}'source' must be a string, got {type(source).__name__}")
        min_idle = doc.get("min_idle_s")
        if min_idle is not None:
            min_idle = _number(doc, "min_idle_s", w, 1e-15, math.inf)
        min_pulses = doc.get("min_pulses", 0)
        if isinstance(min_pulses, bool) or not isinstance(min_pulses, int) or min_pulses < 0:
            raise WaveformError(f"{w}'min_pulses' must be an integer >= 0, got {min_pulses!r}")
        return cls(*peak, halfbit, frac, min_halfbits, pulse, pfrac, low_pct, high_pct, band, row,
                   status.strip(), source, path, min_idle, min_pulses)


def halfbit_samples(t, v, edges, *, halfbit: float, sample_frac: float = 0.5) -> list[Hold]:
    """Sample a two-level (Manchester) waveform ``sample_frac`` into every
    half-bit of every plateau between consecutive full-step transitions.

    A plateau that lasted ``n`` half-bits (``n = round(duration / halfbit)``,
    at least one) is sampled ``n`` times: at the entering transition plus
    ``(k + sample_frac)`` half-bits for ``k`` in ``0..n-1``. With
    ``sample_frac = 0.5`` that is 25 ns after each half-bit boundary for a
    50 ns half-bit, the section 2.4 convention, and a 50 ns plateau is one
    sample. ``level`` is the plateau's nominal level; a plateau that begins
    or ends with the trace has no entering or leaving transition and is not
    scored.
    """
    if not math.isfinite(halfbit) or halfbit <= 0:
        raise WaveformError(f"halfbit must be above 0, got {halfbit!r}")
    if not 0.0 <= sample_frac <= 1.0:
        raise WaveformError(f"sample_frac must be in [0, 1], got {sample_frac!r}")
    out: list[Hold] = []
    for entering, leaving in pairwise(edges):
        n = round((leaving.t_mid - entering.t_mid) / halfbit)
        for k in range(max(n, 1)):
            when = entering.t_mid + (k + sample_frac) * halfbit
            out.append(Hold(entering.v_to, entering.t_mid, leaving.t_mid, when, _value_at(t, v, when)))
    return out


def idle_visits(t, v, *, band: float, min_idle: float) -> list[tuple[int, int]]:
    """Sample index ranges of the visits to the middle level that lasted at
    least ``min_idle``.

    The middle level is the midpoint of the trace's bottom and top levels:
    where a two-level driver sits while it transmits nothing. A sample is at a
    level when within ``band`` of the bottom-to-top swing of it (the tolerance
    the two-level edge finder uses, though this split has three levels). A
    transition between the two levels passes through the middle band in a
    fraction of its own duration, never for ``min_idle``, so a data stream is
    one visit-free stretch between idles however many half-bits it holds."""
    lo, hi = min(v), max(v)
    mid = (lo + hi) / 2
    return [(first, last) for level, first, last in _level_visits(v, [lo, mid, hi], band * (hi - lo))
            if level == mid and t[last] - t[first] >= min_idle]


def transmissions(t, v, *, band: float, min_idle: float) -> list[tuple[int, int]]:
    """Sample index ranges of the bursts between the idles of :func:`idle_visits`:
    each is the trace from one idle's end to the next idle's start, or to a
    trace end. A flat trace has none."""
    out: list[tuple[int, int]] = []
    start = 0
    for first, last in idle_visits(t, v, band=band, min_idle=min_idle):
        if first - 1 >= start:
            out.append((start, first - 1))
        start = last + 1
    if len(t) - 1 >= start:
        out.append((start, len(t) - 1))
    return out


def _pulse_of_transmission(t, v, levels, *, band: float, width: float, at: float) -> Hold | None:
    """The link pulse of one transmission, or ``None`` when it is not one.

    ``levels`` are the whole trace's ``(bottom, middle, top)``, not the
    transmission's own. A link pulse (an NLP, or one pulse of an FLP burst) is
    a transmission that is a single visit to the top level: entered from idle
    and returned to idle, with no visit to the bottom level and no transition
    inside. Its duration is taken between the 50 % crossings of the two
    idle-to-top transitions; it is a pulse when that lies within half again
    of ``width``. A transmission that touches a trace end has no second
    crossing and is not scored."""
    if not math.isfinite(width) or width <= 0:
        raise WaveformError(f"width must be above 0, got {width!r}")
    if not math.isfinite(at) or at < 0:
        raise WaveformError(f"at must be >= 0, got {at!r}")
    lo, mid, hi = levels
    visits = [(level, first, last) for level, first, last in _level_visits(v, levels, band * (hi - lo))
              if level != mid]
    if [level for level, _, _ in visits] != [hi]:
        return None
    half = mid + 0.5 * (hi - mid)
    _, first, last = visits[0]
    try:
        _, t_enter = _crossing(t, v, 0, first, half, True)
        _, t_leave = _crossing(t, v, last, len(t) - 1, half, False)
    except WaveformError:
        return None
    if not 0.5 * width <= t_leave - t_enter <= 1.5 * width:
        return None
    return Hold(hi, t_enter, t_leave, t_enter + at, _value_at(t, v, t_enter + at))


@dataclass
class Metrics10:
    """What :func:`measure_10baset` found in a 10BASE-TX waveform."""

    samples: int
    t_start: float
    t_end: float
    vpp: float
    levels: list[float]
    halfbits: list[Hold]
    pulses: list[Hold]

    @property
    def all_samples(self) -> list[Hold]:
        return [*self.halfbits, *self.pulses]

    def peak(self, sign: float) -> float | None:
        """Mean magnitude of the signed samples; ``None`` if there is none."""
        return _mean(abs(h.value) for h in self.all_samples if h.level * sign > 0)

    @property
    def peak_pos(self) -> float | None:
        return self.peak(1)

    @property
    def peak_neg(self) -> float | None:
        return self.peak(-1)

    @property
    def symmetry_pct(self) -> float | None:
        peak_pos, peak_neg = self.peak_pos, self.peak_neg
        if peak_pos is None or not peak_neg:
            return None
        return 100.0 * peak_pos / peak_neg

    @property
    def worst(self) -> float:
        """The largest magnitude of any scored sample, in volts."""
        return max(abs(h.value) for h in self.all_samples)


def measure_10baset(t, v, limits: Limits10) -> Metrics10:
    """Half-bit and link-pulse samples of one 10BASE-TX differential waveform,
    measured the way ``limits`` says (a two-level waveform).

    The trace is cut at its idles into transmissions (see
    :func:`transmissions`). Every plateau between two transitions of a
    transmission is sampled as half-bits (:func:`halfbit_samples`); a
    transmission that is one excursion from idle to idle is a link pulse
    (:func:`link_pulses`). The first and last plateau of a transmission are
    entered from or left to idle, so they bound no plateau and are not
    scored."""
    _check_waveform("waveform", t, v)
    halfbits: list[Hold] = []
    pulses: list[Hold] = []
    at = limits.pulse_frac * limits.pulse_s
    levels = nominal_levels(v, 2)
    for first, last in transmissions(t, v, band=limits.band, min_idle=limits.idle_s):
        if last - first < 1:
            continue
        ts, vs = t[first:last + 1], v[first:last + 1]
        edges = find_edges(ts, vs, band=limits.band, low_pct=limits.low_pct, high_pct=limits.high_pct,
                           nominal=levels)
        halfbits += halfbit_samples(ts, vs, edges, halfbit=limits.halfbit_s, sample_frac=limits.sample_frac)
        pulse = _pulse_of_transmission(ts, vs, nominal_levels(v, 3), band=limits.band, width=limits.pulse_s, at=at)
        if pulse is not None:
            pulses.append(pulse)
    return Metrics10(samples=len(t), t_start=t[0], t_end=t[-1], vpp=vpp(v), levels=levels,
                     halfbits=halfbits, pulses=pulses)


@dataclass
class Verdict10:
    """:func:`grade_10baset` of one waveform against :class:`Limits10`."""

    passed: bool
    failures: list[str] = field(default_factory=list)
    metrics: Metrics10 | None = None
    limits: Limits10 | None = None

    @property
    def limits_status(self) -> str:
        return self.limits.status if self.limits is not None else "unspecified"

    def as_dict(self) -> dict:
        m = self.metrics
        return {
            "passed": self.passed,
            "failures": list(self.failures),
            "limits_status": self.limits_status,
            "metrics": None if m is None else {
                "vpp": m.vpp, "samples": m.samples, "t_start": m.t_start, "t_end": m.t_end,
                "levels": list(m.levels),
                "halfbits": [{"level": h.level, "t_sample": h.t_sample, "value": h.value} for h in m.halfbits],
                "pulses": [{"level": h.level, "t_sample": h.t_sample, "value": h.value} for h in m.pulses],
                "peak_pos": m.peak_pos, "peak_neg": m.peak_neg, "symmetry_pct": m.symmetry_pct,
            },
        }


def grade_10baset(metrics: Metrics10, limits: Limits10) -> Verdict10:
    """Row 14: every scored half-bit and link-pulse sample of either polarity
    inside the peak window, and enough of each to have measured the row."""
    row = f"row {limits.row}: "
    failures: list[str] = []
    if len(metrics.halfbits) < limits.min_halfbits:
        failures.append(
            f"{row}only {len(metrics.halfbits)} half-bit sample(s), at least {limits.min_halfbits} expected "
            "(flat or truncated waveform)"
        )
    if len(metrics.pulses) < limits.min_pulses:
        failures.append(
            f"{row}only {len(metrics.pulses)} link pulse(s) scored, at least {limits.min_pulses} expected "
            "(missing, merged into the data, or outside half again of the nominal width)"
        )
    for sign, name in ((1, "+"), (-1, "-")):
        if not any(h.level * sign > 0 for h in metrics.all_samples):
            failures.append(f"{row}{name} peak not measured: no {name} plateau was scored")
    failures += [
        f"{row}{('half-bit' if i < len(metrics.halfbits) else 'pulse')} sample "
        f"{_fmt_volts(abs(h.value))} at t={_fmt_seconds(h.t_sample)} "
        f"outside [{limits.peak_min_v:g}, {limits.peak_max_v:g}] V"
        for i, h in enumerate(metrics.all_samples)
        if not limits.peak_min_v <= abs(h.value) <= limits.peak_max_v
    ]
    return Verdict10(passed=not failures, failures=failures, metrics=metrics, limits=limits)


def grade_waveform_10baset(t, v, limits: Limits10) -> Verdict10:
    return grade_10baset(measure_10baset(t, v, limits), limits)


# ---------------------------------------------------------------------------
# trim sweep (row 10)
# ---------------------------------------------------------------------------

#: Committed row-10 thresholds, relative to this file.
DEFAULT_TRIM_LIMITS_PATH = Path(__file__).resolve().parent.parent / "limits" / "tx_trim.json"


@dataclass(frozen=True)
class LimitsTrim:
    """Row-10 thresholds read from a JSON config (see :func:`LimitsTrim.load`).
    ``modes`` maps each mode name to its nominal MDI peak (the value its code
    is provisioned for) and the row's peak window."""

    modes: dict[str, tuple[float, float, float]]
    range_frac: float
    step_frac: float
    tolerance: float
    row: int
    status: str
    source: str
    path: str

    def nominal(self, mode: str) -> float:
        return self._mode(mode)[0]

    def window(self, mode: str) -> tuple[float, float]:
        """The row's peak window ``[lo, hi]`` for ``mode``."""
        return self._mode(mode)[1], self._mode(mode)[2]

    def _mode(self, mode: str) -> tuple[float, float, float]:
        try:
            return self.modes[mode]
        except KeyError as exc:
            raise WaveformError(f"{self.path}: no limits for mode {mode!r}") from exc

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> "LimitsTrim":
        path = Path(path) if path is not None else DEFAULT_TRIM_LIMITS_PATH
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
    def from_dict(cls, doc, where: str = "limits", path: str = "") -> "LimitsTrim":
        if not isinstance(doc, dict):
            raise WaveformError(f"{where}: limits must be a JSON object, got {type(doc).__name__}")
        w = f"{where}: "
        raw = _object(doc, "modes", w)
        modes: dict[str, tuple[float, float, float]] = {}
        for mode, entry in raw.items():
            if not isinstance(entry, dict):
                raise WaveformError(f"{w}'modes.{mode}' must be an object, got {type(entry).__name__}")
            at = f"{w}'modes.{mode}': "
            nominal = _number(entry, "nominal_v", at, 1e-15, math.inf)
            lo, hi = _span(entry, "window_v", at, "V")
            if not lo <= nominal <= hi:
                raise WaveformError(f"{at}'window_v' [{lo:g}, {hi:g}] must contain the nominal {nominal:g} V")
            modes[mode] = (nominal, lo, hi)
        if not modes:
            raise WaveformError(f"{w}'modes' must name at least one mode")
        return cls(
            modes,
            _number(doc, "range_frac", w, 0.0, 1.0),
            _number(doc, "step_frac", w, 0.0, math.inf),
            _number(doc, "tolerance", w, 0.0, math.inf),
            _int(doc, "row", w, 14),
            _status(doc, w), _source(doc, w), path,
        )


def _int(doc: dict, key: str, where: str, default: int) -> int:
    value = doc.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise WaveformError(f"{where}{key!r} must be an integer >= 1, got {value!r}")
    return value


def _status(doc: dict, where: str) -> str:
    status = doc.get("status", "unspecified")
    if not isinstance(status, str) or not status.strip():
        raise WaveformError(f"{where}'status' must be a non-blank string, got {status!r}")
    return status.strip()


def _source(doc: dict, where: str) -> str:
    source = doc.get("source", "")
    if not isinstance(source, str):
        raise WaveformError(f"{where}'source' must be a string, got {type(source).__name__}")
    return source


@dataclass
class TrimSweep:
    """One mode's 64-code sweep: the signed MDI peak of every code, both
    polarities, into the section 4.2 load.  ``v_pos`` / ``v_neg`` are indexed
    by code; magnitudes are graded, so their sign is free."""

    mode: str
    v_pos: list[float]
    v_neg: list[float]

    def __post_init__(self) -> None:
        if len(self.v_pos) != 64 or len(self.v_neg) != 64:
            raise WaveformError(
                f"a trim sweep has 64 codes, got {len(self.v_pos)} positive and {len(self.v_neg)} negative"
            )
        if any(not math.isfinite(x) for x in (*self.v_pos, *self.v_neg)):
            raise WaveformError("every code's peak must be finite")

    @property
    def mag_pos(self) -> list[float]:
        return [abs(x) for x in self.v_pos]

    @property
    def mag_neg(self) -> list[float]:
        return [abs(x) for x in self.v_neg]


@dataclass
class VerdictTrim:
    """:func:`grade_trim` of one sweep."""

    passed: bool
    failures: list[str] = field(default_factory=list)
    monotonic: bool = True
    range_low_frac: float = 0.0
    range_high_frac: float = 0.0
    largest_step_frac: float = 0.0
    code: int | None = None
    guard_frac: float = 0.0
    limits: LimitsTrim | None = None

    @property
    def limits_status(self) -> str:
        return self.limits.status if self.limits is not None else "unspecified"

    def as_dict(self) -> dict:
        return {
            "passed": self.passed, "failures": list(self.failures), "monotonic": self.monotonic,
            "range_low_frac": self.range_low_frac, "range_high_frac": self.range_high_frac,
            "largest_step_frac": self.largest_step_frac, "code": self.code, "guard_frac": self.guard_frac,
            "limits_status": self.limits_status,
        }


def provision_code(sweep: TrimSweep, nominal: float, guard_frac: float, lo: float, hi: float) -> int | None:
    """The section 6.3 rule: of the codes whose two polarities both lie in the
    guard-banded window ``[lo + g (hi - lo)/2, hi - g (hi - lo)/2]`` (``g`` the
    guard fraction of each half-window), the one whose mean magnitude is
    closest to ``nominal``; ties go to the lower code. ``None`` if none fits."""
    if not 0.0 <= guard_frac < 1.0:
        raise WaveformError(f"guard_frac must be in [0, 1), got {guard_frac!r}")
    g = guard_frac * (hi - lo) / 2
    best: tuple[float, int] | None = None
    for code, (pos, neg) in enumerate(zip(sweep.mag_pos, sweep.mag_neg)):
        if lo + g <= pos <= hi - g and lo + g <= neg <= hi - g:
            key = (abs((pos + neg) / 2 - nominal), code)
            if best is None or key < best:
                best = key
    return None if best is None else best[1]


def grade_trim(sweep: TrimSweep, limits: LimitsTrim, guard_frac: float = 0.4) -> VerdictTrim:
    """Row 10 for one mode: monotonic over all 64 codes in each polarity,
    a correction range of at least ``range_frac`` each way around nominal, and
    no adjacent step above ``step_frac`` of nominal.  ``code`` is the code the
    section 6.3 rule provisions at this point (``None`` when none fits), and
    ``guard_frac`` the guard band it was chosen with."""
    nominal = limits.nominal(sweep.mode)
    row = f"row {limits.row}: "
    failures: list[str] = []
    monotonic = True
    for name, mag in (("+", sweep.mag_pos), ("-", sweep.mag_neg)):
        for code in range(1, 64):
            if mag[code] < mag[code - 1] - limits.tolerance:
                monotonic = False
                failures.append(
                    f"{row}{name} peak not monotonic at code {code}: {_fmt_volts(mag[code])} "
                    f"after {_fmt_volts(mag[code - 1])}"
                )
    low = min(1 - m[0] / nominal for m in (sweep.mag_pos, sweep.mag_neg))
    high = min(m[63] / nominal - 1 for m in (sweep.mag_pos, sweep.mag_neg))
    if low < limits.range_frac - limits.tolerance:
        failures.append(
            f"{row}correction range below nominal is {100 * low:.3g} % of nominal, "
            f"at least {100 * limits.range_frac:g} % required"
        )
    if high < limits.range_frac - limits.tolerance:
        failures.append(
            f"{row}correction range above nominal is {100 * high:.3g} % of nominal, "
            f"at least {100 * limits.range_frac:g} % required"
        )
    largest = max(
        (abs(m[c] - m[c - 1]) for m in (sweep.mag_pos, sweep.mag_neg) for c in range(1, 64)),
        default=0.0,
    ) / nominal
    if largest > limits.step_frac + limits.tolerance:
        failures.append(
            f"{row}largest step {100 * largest:.3g} % of nominal exceeds {100 * limits.step_frac:g} %"
        )
    lo, hi = limits.window(sweep.mode)
    return VerdictTrim(
        passed=not failures, failures=failures, monotonic=monotonic, range_low_frac=low,
        range_high_frac=high, largest_step_frac=largest, code=provision_code(sweep, nominal, guard_frac, lo, hi),
        guard_frac=guard_frac, limits=limits,
    )


def grade_waveform(t, v, limits: Limits) -> Verdict:
    """:func:`grade` of :func:`measure`, measuring the edges and sampling the
    levels the way ``limits`` says."""
    metrics = measure(
        t, v, levels=limits.levels, band=limits.band, low_pct=limits.low_pct,
        high_pct=limits.high_pct, ui=limits.ui_s, hold_uis=limits.hold_uis,
    )
    return grade(metrics, limits)
