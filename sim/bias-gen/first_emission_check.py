#!/usr/bin/env python3
"""The first loaded MDI emission after a commit, measured through enable and from each lobe's own edge (#155).

``commit_tx_check.py`` enabled TX into the section 4.2 load a fixed wait after
a commit. Its fleet record stops the inhibition and reference readings 1 ns
before enable, samples every lobe from the schedule and drives no pulse input
during the wait. This bench closes those gaps on the same circuit. One unit
holds a commit, a first emission, a wait and a PVT point:

  first      rtrim 0 and both amplitude words 0 (the reset state), all three
             codes committed together on 1 ps edges
  recommit   rtrim 31 and the complement of both provisioned words, all three
             codes committed together on 1 ps edges
  skewed     the complement of all three codes, so all 17 bits switch, lowest
             bit first on 10 ns edges that start over 100 ns

  mlt3       scrambled IDLE from the PCS reset state, encoded as MLT-3
  manchester the Manchester bytes of the 10BASE-T bench
  link       one 100 ns link pulse as the first emission (an NLP or the first
             clock pulse of an FLP burst) and the burst's next pulse 62.5 us on

Times count from the first committed edge. During the wait the driver's inputs
request a 100 ns link pulse and then data, ending 56–70 ns before enable.
The MDI extrema run from 20 ns to the start of the enable ramp, and the
reference error is read there. Lobes are sampled at the section 2.4 points,
timed from the entering edge at the MDI. In 100BASE-TX the 28 scheduled ±0.5 V
crossings through the late holds are measured and each must follow its own edge,
so a graded hold that breaks up cannot pass on its sample. An extra excursion
after the last of them is not seen. The first ±50 mV crossing there keeps its sign.

  python3 sim/bias-gen/first_emission_check.py stage
  python3 sim/bias-gen/first_emission_check.py submit
  python3 sim/bias-gen/first_emission_check.py attach <job-id>...
  python3 sim/bias-gen/first_emission_check.py local <unit-id>
  python3 sim/bias-gen/first_emission_check.py collect
  python3 sim/bias-gen/first_emission_check.py restate
  python3 sim/bias-gen/first_emission_check.py recheck <record.json>

``attach`` collects every job of an interrupted or partly collected launch again,
on any batch host with the same plan staged, and launches nothing. ``submit`` takes
no ``--resume``: klt reports the units it already holds without the worker that ran
them, so ``collect`` would have to reject them. Both set an earlier launch's tree,
shard map and report aside first.

``collect`` counts a unit only on the worker's receipt of the staged deck and
requires the currents before the commit and at the end to agree within 1 % with
the pairs walk at the same codes. The units of :data:`RESTARTS` failed that in
the first launch, because DC stepping failed and ngspice started them from the
end of its default 10 us transient operating point. Their decks allow 500 us.
They run directly with that allowance. The original two launches are recorded
in CARRIED. Only units whose plan changed are submitted. Matching executions
are checked again against their receipts and graded from their output text.
``restate`` applies the corrected plan to the archive alone, leaving changed
units pending. ``recheck`` repeats the checks and reproduces the new reports.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import re
import shutil
import subprocess
import sys
from itertools import groupby
from pathlib import Path

import campaign as c
import commit_tx_check as ct
import recommit10_check as r10
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS

sys.path.insert(0, str(c.REPO / "verification"))
import pcs_line_model as pcs  # noqa: E402

BUILD = c.BUILD / "first-emission-idle"
CARRIED = c.RECORDS / "20270102-080505-ad7b18b-first-emission.json"
CARRIED_SHA256 = "50fb1b1407ece36a5dc3750f3a665dca741a9d019cde0437581999165e011bb8"
#: Filed records whose plan or renderer has since changed: the revision that rebuilds each, and its digests.
FROZEN = {
    CARRIED.name: ("ad7b18b", CARRIED_SHA256, "8e70054be3cd79ca4b20946c560dae712de45075fa8aea24a85b476b30956072"),
    "20270102-101155-d9dd170-first-emission-restated.json": (
        "ed3c574", "23a85ce241a5037470647bb939854d77c9e44f79e438a824da953eeae817e9b5", "eb30e48aef74f10e57a15db779dc162943b73465ae2279ed8fdca793f5aaaa1d"),
}
RESTATED = "20270102-101155-d9dd170-first-emission-restated.md"
REQUEST = "first_emission.request.json"
OUTPUTS = [batch.SCALARS]
MAX_UNITS = 81
UNIT_TIMEOUT_S = 900
AMP_BITS = 6
T_COMMIT_NS = 100.0
WAITS_NS = (500.0, 600.0)
KINDS = ("first", "recommit", "skewed")
#: Edge time and the span from the first to the last edge's start, in ns.
EDGES = {"first": (0.001, 0.0), "recommit": (0.001, 0.0), "skewed": (10.0, 100.0)}
#: First emission: the speed mode whose bench drives it.
PATTERNS = {"mlt3": "100", "manchester": "10", "link": "10"}
#: Units whose DC start fails, and the line that lets their transient operating point settle (as in rx_check.py).
RESTARTS = tuple(f"fe-recommit-mlt3-w{w:g}_ss_-40c_3.63v" for w in WAITS_NS)
RESTART_LINE = "optran 1 1 1 100n 500u 0"
#: Enable to the pattern's first edge, and the last request's minimum distance from enable.
PATTERN_NS, REQUEST_END_NS = 40.0, 50.0
#: Clause 28: FLP pulse positions are 62.5 us apart.
FLP_SPACING_NS = 62500.0
PULSE_NS = 100.0
#: Twelve /I/ code groups give two runs of at least three UIs on each rail.
IDLE_UI = 60
IDLE_SEED = pcs.SCRAMBLER_RESET_STATE
#: End of the transient in ns from the pattern.
END_NS = {"mlt3": IDLE_UI * ct.UI_NS, "manchester": 900.0, "link": FLP_SPACING_NS + 200.0}
STEP = {"mlt3": ("10p", "50p"), "manchester": ("0.5n", "0.5n"), "link": ("0.5n", "5n")}


@dataclasses.dataclass(frozen=True)
class Lobe:
    """A lobe entered ``start`` ns into the pattern, sampled ``sample`` ns after the MDI crosses ``level``."""
    start: float
    level: float
    sample: float
    window: float  # how long after its scheduled edge the entry may come
    sign: int


def idle_runs() -> list[tuple[int, float, float]]:
    """Driven pin spans as (MDI sign, start ns, end ns), including the short levels."""
    runs, start = [], 0
    levels, _ = pcs.mlt3_encode(pcs.scrambled_idle(IDLE_UI, IDLE_SEED))
    for level, group in groupby(levels):
        end = start + len(list(group))
        if level:
            # As in tx-line-driver/gen_benches.py, +1 selects pon. It sinks TXP, driving the MDI negative.
            runs.append((-level, start * ct.UI_NS, end * ct.UI_NS))
        start = end
    return runs


IDLE_RUNS = idle_runs()


def idle_lobes() -> dict[str, Lobe]:
    """Section 2.4 applies to the first qualifying hold of each sign, not necessarily the first edge."""
    lobes = {}
    for sign, suffix in ((1, "p"), (-1, "n")):
        starts = [a for level, a, b in IDLE_RUNS if level == sign and b - a >= 3 * ct.UI_NS]
        if len(starts) < 2:
            raise ValueError(f"need distinct first and late holds for MLT-3 level {sign}")
        for which, start in (("first", starts[0]), ("late", starts[-1])):
            lobes[f"{which}_{suffix}"] = Lobe(start, sign * ct.HALF_V, ct.SAMPLE_NS, ct.ENTER_WINDOW_NS, sign)
    return lobes


#: Section 2.4. Half the nominal step: 0.5 V for an MLT-3 run, 1.25 V for a lobe entered from idle and
#: 0 V between Manchester half-bits. The late lobes are read the same way once the reference is settled.
LOBES = {
    "mlt3": idle_lobes(),
    "manchester": {"first_p": Lobe(0, 1.25, 25, 25, 1), "first_n": Lobe(50, 0, 25, 25, -1),
                   "late_p": Lobe(700, 0, 25, 25, 1), "late_n": Lobe(750, 0, 25, 25, -1)},
    "link": {"pulse_1": Lobe(0, 1.25, 50, 50, 1), "pulse_2": Lobe(FLP_SPACING_NS, 1.25, 50, 50, 1)},
}
#: The lobes graded against the row 9 or row 14 window. Every one is a first emission or the burst's next pulse.
GRADED = {"mlt3": ("first_p", "first_n"), "manchester": ("first_p", "first_n"), "link": ("pulse_1", "pulse_2")}
SCREENS = ("inhibited", "ready", "on_time", "in_window")


def idle_edges() -> dict[str, tuple[int, float, float]]:
    """MDI visits as ``{name: (sign, start ns, end ns)}`` in order, through the last sampled hold.

    The k-th visit to a level is entered and left by the k-th crossing of its
    half-step in each direction, so one extra or missing crossing displaces
    every later one.
    """
    last = max(l.start for l in LOBES["mlt3"].values())
    seen, out = {1: 0, -1: 0}, {}
    for sign, a, b in IDLE_RUNS:
        if a <= last:
            seen[sign] += 1
            out[f"{'p' if sign > 0 else 'n'}{seen[sign]}"] = (sign, a, b)
    return out


IDLE_EDGES = idle_edges()
#: Section 2.4 as tx_waveform.find_holds applies it: a hold of three UIs lasts at least 2.5 UI between half-steps.
HOLD_NS = 2.5 * ct.UI_NS


def screens(pattern: str) -> tuple[str, ...]:
    return (*SCREENS, "held") if pattern == "mlt3" else SCREENS


COMMON = ("dis_max", "dis_min", "armed_max", "armed_min", "ref_pre", "ref_at_en", "ref_late", "t_ready", "t_emit")
DIS_LIMIT_V, EMIT_V = ct.DIS_LIMIT_V, ct.EMIT_V
#: The skewed-edge walk's record, whose corrected maximum is quoted beside this bench's commits.
SKEW_RECORD = "20270101-092425-b0ed219-transitions-corrected.md"
SKEW_MAX_NS = 540.1


def unit_id(kind: str, pattern: str, wait: float, corner_id: str) -> str:
    return f"fe-{kind}-{pattern}-w{wait:g}_{corner_id}"


def codes(kind: str, post: dict[str, int]) -> dict[str, int]:
    """The three codes held before the commit."""
    if kind == "first":
        return dict.fromkeys(post, 0)
    top = {"rtrim": 2 ** RT_BITS - 1, "code100": 2 ** AMP_BITS - 1, "code10": 2 ** AMP_BITS - 1}
    held = {k: top[k] - v for k, v in post.items()}
    return {**held, "rtrim": top["rtrim"]} if kind == "recommit" else held


def schedule(pattern: str, wait: float) -> dict[str, float]:
    """Commit, enable, pattern and end of the transient in ns."""
    start = T_COMMIT_NS + wait + PATTERN_NS
    return {"commit": T_COMMIT_NS, "enable": T_COMMIT_NS + wait, "pattern": start, "end": start + END_NS[pattern]}


# ---------------------------------------------------------------------------
# stimulus
# ---------------------------------------------------------------------------

def bit_source(name: str, pre: int, post: int, k: int, width: int, kind: str) -> str:
    """Bit ``k`` of a ``width``-bit field: its held level, then its committed one."""
    edge, span = EDGES[kind]
    start = T_COMMIT_NS + span * k / (width - 1)
    low, high = (ct.level(code >> k & 1) for code in (pre, post))
    return f"V{name} {name} 0 PWL(0 {low} {start:g}n {low} {start + edge:g}n {high})"


def pulses(spans: list[tuple[float, float]]) -> str:
    """PWL points of pulses between the given 50 % times, on 1 ns edges."""
    return " ".join(f"{a - 0.5:g}n 0 {a + 0.5:g}n {{vdd_val}} {b - 0.5:g}n {{vdd_val}} {b + 0.5:g}n 0" for a, b in spans)


def requests(mode: str, t_en: float) -> dict[str, list[tuple[float, float]]]:
    """Input pulses while TX is disabled: one link pulse, then half-bits or 8 ns MLT-3 levels."""
    start = T_COMMIT_NS + 30
    out = {"non": [(start, start + PULSE_NS)], "pon": []}
    slot, turn = (50.0, ("non", "pon")) if mode == "10" else (ct.UI_NS, ("non", None, "pon", None))
    at, k = start + PULSE_NS + 50, 0
    while at + slot <= t_en - REQUEST_END_NS:
        if turn[k % len(turn)]:
            out[turn[k % len(turn)]].append((at, at + slot))
        at, k = at + slot, k + 1
    return out


def idle_spans(pin: str, start: float) -> list[tuple[float, float]]:
    sign = 1 if pin == "non" else -1
    return [(start + a, start + b) for level, a, b in IDLE_RUNS if level == sign]


def fragment(source: str, kind: str, pattern: str, wait: float, post: dict[str, int]) -> str:
    """The committed real-bias bench with this unit's commit, requests, enable and first emission."""
    mode, s, pre, asked = PATTERNS[pattern], schedule(pattern, wait), codes(kind, post), requests(PATTERNS[pattern], T_COMMIT_NS + wait)
    out, seen = [], []
    for line in source.splitlines():
        if line.startswith("*"):
            continue
        if m := re.fullmatch(r"Vrt(\d) rt\d 0 \{.*\}", line):
            line = bit_source(f"rt{m[1]}", pre["rtrim"], post["rtrim"], int(m[1]), RT_BITS, kind)
            seen.append("rt")
        elif m := re.fullmatch(r"Btb(100|10)_(\d) \S+ 0 V=.*", line):
            field = f"code{m[1]}"
            line = bit_source(f"t{m[1]}_{m[2]}", pre[field], post[field], int(m[2]), AMP_BITS, kind)
            seen.append("amp")
        elif line.startswith("Vmode mode10 0 "):
            line = f"Vmode mode10 0 {ct.level(mode == '10')}"
            seen.append("mode")
        elif line.startswith("Ven en 0 "):
            line = f"Ven en 0 PWL(0 0 {s['enable']:g}n 0 {s['enable'] + 1:g}n {{vdd_val}})"
            seen.append("en")
        elif m := re.fullmatch(r"V(pon|non) (?:pon|non) 0 PWL\(0 0 (.*)\)", line):
            pin = m[1]
            if pattern == "mlt3":
                emitted = pulses(idle_spans(pin, s["pattern"]))
            elif pattern == "link":
                emitted = pulses([(s["pattern"] + at, s["pattern"] + at + PULSE_NS) for at in (0.0, FLP_SPACING_NS)]) if pin == "non" else ""
            else:
                emitted = ct.shift_ns(m[2], s["enable"] - ct.COMMITTED_EN_NS)
            line = f"V{pin} {pin} 0 PWL(0 0 {' '.join(filter(None, (pulses(asked[pin]), emitted)))})"
            seen.append(pin)
        out.append(line)
    if sorted(seen) != sorted(["rt"] * RT_BITS + ["amp"] * 2 * AMP_BITS + ["mode", "en", "pon", "non"]):
        raise SystemExit(f"the {ct.BENCH[mode][0]} fragment is not as expected: {seen}")
    return "\n".join([f"* {ct.BENCH[mode][0]}: {kind} commit from {T_COMMIT_NS:g} ns, TX enabled at {s['enable']:g} ns, {pattern} first (issue #155)",
                      *out]) + "\n"


# ---------------------------------------------------------------------------
# measurement
# ---------------------------------------------------------------------------

def lobe_lines(name: str, lobe: Lobe, pattern_ns: float) -> list[str]:
    start = pattern_ns + lobe.start
    return [f"meas tran enter_{name} WHEN v(mdi)={lobe.level:g} {'RISE' if lobe.sign > 0 else 'FALL'}=1 FROM={start:g}n TO={start + lobe.window:g}n",
            f"let at_{name} = enter_{name} + {lobe.sample:g}n", f"meas tran {name} FIND v(mdi) AT=$&at_{name}"]


def analyses(pattern: str, wait: float) -> list[str]:
    """One transient. Every scalar is a meas on it."""
    s, live = schedule(pattern, wait), tc.LIVE[PATTERNS[pattern]]
    t_c, t_en, t_p, end = s["commit"], s["enable"], s["pattern"], s["end"]
    step, most = STEP[pattern]
    lines = [f"tran {step} {end:g}n 0 {most}", "let mdi = v(mdi_p) - v(mdi_m)", "let size = abs(mdi)"]
    for name, lobe in LOBES[pattern].items():
        lines += lobe_lines(name, lobe, t_p)
    if pattern == "mlt3":
        # Count every half-step crossing from the pattern. The first visit lasts one UI and precedes both amplitude probes.
        for name, (sign, _, _) in IDLE_EDGES.items():
            into, out = ("RISE", "FALL") if sign > 0 else ("FALL", "RISE")
            lines += [f"meas tran {verb}_{name} WHEN v(mdi)={sign * ct.HALF_V:g} {edge}={name[1:]} FROM={t_p:g}n TO={end:g}n"
                      for verb, edge in (("in", into), ("out", out))]
        # The first excursion of each sign, and the return of the one the pattern asks for.
        sign = IDLE_RUNS[0][0]
        into, out = ("RISE", "FALL") if sign > 0 else ("FALL", "RISE")
        lines += [f"meas tran {name} WHEN v(mdi)={side * EMIT_V:g} {edge}=1 FROM={t_en:g}n TO={end:g}n"
                  for name, side, edge in (("emit_own", sign, into), ("emit_other", -sign, out), ("emit_back", sign, out))]
    if pattern == "link":  # what is left of the first pulse just before the next
        lines += [f"meas tran rest FIND v(mdi) AT={t_p + FLP_SPACING_NS - 10:g}n"]
    return [*lines,
        f"meas tran dis_max MAX v(mdi) FROM=20n TO={t_en:g}n", f"meas tran dis_min MIN v(mdi) FROM=20n TO={t_en:g}n",
        f"meas tran armed_max MAX v(mdi) FROM={t_en:g}n TO={t_p - 1:g}n", f"meas tran armed_min MIN v(mdi) FROM={t_en:g}n TO={t_p - 1:g}n",
        f"meas tran ref_pre FIND {live} AT={t_c - 1:g}n", f"meas tran ref_at_en FIND {live} AT={t_en:g}n",
        f"meas tran ref_late FIND {live} AT={end - 10:g}n",
        # held outside the band before the commit, so the last crossing is the last entry
        f"let o = (time lt {t_c:g}n) + (time ge {t_c:g}n)*(abs({live}-ref_late)-{tc.BAND:g}*abs(ref_late))",
        f"meas tran t_ready WHEN o=0 CROSS=LAST FROM={t_c:g}n TO={end:g}n",
        f"meas tran t_emit WHEN size={EMIT_V:g} RISE=1 FROM={t_en:g}n TO={end:g}n"]


def names(pattern: str) -> list[str]:
    extra = {"mlt3": [*(f"{verb}_{name}" for name in IDLE_EDGES for verb in ("in", "out")), "emit_own", "emit_other", "emit_back"],
             "manchester": [], "link": ["rest"]}
    return [*COMMON, *(x for name in LOBES[pattern] for x in (f"enter_{name}", name)), *extra[pattern], "transient_end"]


def bench(tb, uid: str, pattern: str, wait: float, post: dict[str, int]):
    measure = {n: f"tran1.{n}" for n in names(pattern)}
    measure["transient_end"] = "vecmax(tran1.time)"
    return dataclasses.replace(tb, params={**tb.params, "code100": post["code100"], "code10": post["code10"]},
                               analyses=[*([RESTART_LINE] if uid in RESTARTS else []), *analyses(pattern, wait)], measure=measure, checks={})


def waveform(text: str, name: str) -> list[tuple[float, float]]:
    """``(ns, level)`` breakpoints of one PWL source, with the supply as 1."""
    m = re.search(rf"(?m)^V{name} {name} 0 PWL\((.*)\)$", text)
    if not m:
        raise ValueError(f"no PWL source drives {name}")
    cells = m[1].split()
    points = [(float(t.removesuffix("n")), {"0": 0.0, "{vdd_val}": 1.0}[v]) for t, v in zip(cells[::2], cells[1::2], strict=True)]
    if any(b <= a for (a, _), (b, _) in zip(points, points[1:])):
        raise ValueError(f"the {name} source does not advance")
    return points


def highs(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The 50 % times of every pulse."""
    mids = [(a + b) / 2 for (a, u), (b, v) in zip(points, points[1:]) if u != v]
    return list(zip(mids[::2], [*mids[1::2], float("inf")]))


def check_deck(uid: str, meta: dict, deck: str, text: str) -> None:
    """Read the sources back: codes, skew, requests, enable and first emission, then the deck's measurements."""
    s, pattern, kind, post, pre = meta["timing"], meta["pattern"], meta["kind"], meta["codes"], meta["from"]
    edge, span = EDGES[kind]
    starts = []
    for field, width, prefix in (("rtrim", RT_BITS, "rt"), ("code100", AMP_BITS, "t100_"), ("code10", AMP_BITS, "t10_")):
        for k in range(width):
            p = waveform(text, f"{prefix}{k}")
            if [v for _, v in p] != [pre[field] >> k & 1, pre[field] >> k & 1, post[field] >> k & 1] or abs(p[2][0] - p[1][0] - edge) > 1e-6:
                raise ValueError(f"{uid}: {prefix}{k} does not commit its bit")
            starts.append(p[1][0])
    if (min(starts), max(starts)) != (s["commit"], s["commit"] + span):
        raise ValueError(f"{uid}: the commit does not span {span:g} ns")
    if waveform(text, "en") != [(0, 0), (s["enable"], 0), (s["enable"] + 1, 1)] or f"Vmode mode10 0 {ct.level(meta['mode'] == '10')}" not in text.splitlines():
        raise ValueError(f"{uid}: wrong enable time or mode")
    driven = {pin: highs(waveform(text, pin)) for pin in ("pon", "non")}
    for pin in driven:
        asked = [p for p in driven[pin] if p[0] < s["enable"]]
        if not asked or asked[0][0] < s["commit"] or asked[-1][1] > s["enable"] - REQUEST_END_NS:
            raise ValueError(f"{uid}: {pin} is not exercised during the wait alone")
        if pattern == "mlt3" and [p for p in driven[pin] if p[0] >= s["enable"]] != idle_spans(pin, s["pattern"]):
            raise ValueError(f"{uid}: {pin} does not drive scrambled IDLE")
    for name, lobe in LOBES[pattern].items():
        pin = "non" if lobe.sign > 0 else "pon"
        if not any(abs(a - s["pattern"] - lobe.start) < 1e-6 for a, _ in driven[pin]):
            raise ValueError(f"{uid}: {pin} does not start {name}")
    if min(a for p in driven.values() for a, _ in p if a >= s["enable"]) != s["pattern"]:
        raise ValueError(f"{uid}: wrong first driven edge")
    lines = [line.strip() for line in deck.splitlines()]
    want = [f'.include "{meta["fragment"]}"', *(f".param {k}={post[k]}" for k in ("code100", "code10")), *analyses(pattern, s["enable"] - s["commit"])]
    if missing := [line for line in want if lines.count(line) != 1]:
        raise ValueError(f"{uid}: the deck does not hold {missing[0]!r} once")
    if [line for line in lines if line.startswith("optran")] != ([RESTART_LINE] if uid in RESTARTS else []):
        raise ValueError(f"{uid}: the deck does not start as planned")


@functools.cache
def settled(mode: str, point, code: int, includes: tuple) -> float:
    return ct.walk_settled(mode, point, code, dict(includes))


@functools.cache
def arrivals(mode: str) -> tuple[float, int, str]:
    """The slowest arrival at the provisioned code from any of the other 31 codes in the pairs walk: ``(s, from, unit)``."""
    found = []
    for point in c.points():
        uid = tc.unit_id("pairs", mode, point.corner_id)
        unit = ct.pairs_walk()["units"][uid]
        code = unit["params"]["rtrim"]
        steps = tc.pair_steps(code)
        rows = tc.table(unit["execution"]["outputs"][tc.TABLE], len(steps))
        into = [(row["settle_s"], a, uid) for (a, b), row in zip(tc.transitions(steps), rows, strict=True) if b == code]
        if {a for _, a, _ in into} != set(range(tc.CODES)) - {code}:
            raise ValueError(f"{uid} does not arrive at {code} from every other code")
        found += into
    return max(found)


def plan(pdk, stage: Path | None = None) -> tuple[str, dict]:
    """Compose every unit's relocated deck; write it and its includes when ``stage`` is given."""
    stamp = ct.pairs_walk()["stamp_sha256"]
    digest, refs = r10.calibration(stamp)
    pairs, blobs, shared, units = ct.words(), {}, {}, {}
    for mode, (exp, name) in ct.BENCH.items():
        tb = testbench.load(c.SIM / exp / "testbench")
        if tb.netlist.name != name:
            raise SystemExit(f"{exp}: expected the fragment {name}")
        for path, data in zip(tb.subckts, tb.captured_subckts(), strict=True):
            if blobs.setdefault(path.name, data) != data:
                raise SystemExit(f"two different inputs are both named {path.name}")
        shared[mode] = (tb, tb.captured_netlist().decode(), {p.name: hashlib.sha256(blobs[p.name]).hexdigest() for p in tb.subckts})
    for point in c.points():
        ref = refs[point.corner.name]
        post = {"rtrim": ref["code"], **pairs[point.corner.name]}
        for kind in KINDS:
            for pattern, mode in PATTERNS.items():
                tb, source, includes = shared[mode]
                pre = codes(kind, post)
                current = {k: settled(mode, point, held["rtrim"], tuple(sorted(includes.items()))) for k, held in (("before_a", pre), ("after_a", post))}
                for wait in WAITS_NS:
                    mine = f"fe_{kind}_{pattern}_w{wait:g}_c{post['rtrim']}_a{post['code100']}_{post['code10']}.spice"
                    if mine not in blobs:
                        blobs[mine] = fragment(source, kind, pattern, wait, post).encode()
                    uid = unit_id(kind, pattern, wait, point.corner_id)
                    variant = bench(tb, uid, pattern, wait, post)
                    deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(variant, pdk, point, num_threads=1), variant.measure),
                                                    pdk, {str(p): p.name for p in (tb.netlist, *tb.subckts)})
                    if deck.count(f'"{tb.netlist.name}"') != 1 or set(included) != {tb.netlist.name, *includes}:
                        raise SystemExit(f"{tb.netlist.name}: the composed deck no longer includes the bench as expected")
                    deck = deck.replace(f'"{tb.netlist.name}"', f'"{mine}"')
                    meta = {"point": point.as_dict(), "kind": kind, "pattern": pattern, "mode": mode, "wait_ns": wait, "from": pre, "codes": post,
                            "timing": schedule(pattern, wait), **current, "source_sha256": digest, "source_unit": f"bias-gen-op_{ref['source']}",
                            "words_sha256": ct.WORDS_SHA256, "fragment": mine, "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(),
                            "includes": {**includes, mine: hashlib.sha256(blobs[mine]).hexdigest()}}
                    check_deck(uid, meta, deck, blobs[mine].decode())
                    units[uid] = meta
                    if stage is not None:
                        (stage / f"{uid}.spice").write_text(deck)
    if stage is not None:
        for name, data in blobs.items():
            (stage / name).write_bytes(data)
    return stamp, units


@functools.cache
def carried_record() -> dict:
    raw = CARRIED.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CARRIED_SHA256:
        raise ValueError("the original first-emission record changed")
    return json.loads(raw)


def carried(uid: str, meta: dict, stamp: str) -> dict | None:
    """Regrade a receipted execution only when every field of the current plan matches."""
    old = carried_record()["units"].get(uid, {})
    if "execution" not in old or any(old.get(k) != v for k, v in meta.items()):
        return None
    return {**reread(uid, old, stamp), "carried_from": CARRIED.name}


def stage() -> None:
    """Request only the decks without a matching, verified execution."""
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    if (BUILD / "stage").exists():
        shutil.rmtree(BUILD / "stage")
    (BUILD / "stage").mkdir(parents=True)
    stamp, units = plan(pdk, BUILD / "stage")
    if models["pdk_expect"]["stamp_sha256"] != stamp:
        raise ValueError("the staged PDK differs from the reference walk")
    request = {"backend": "batch", "models": models,
               "decks": [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S}
                         for uid, meta in units.items() if carried(uid, meta, stamp) is None],
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / REQUEST).write_text(json.dumps(request, indent=1) + "\n")
    print(f"{len(request['decks'])} decks")


def set_aside() -> None:
    """Keep an earlier launch's tree, shard map and report under the next free attempt number."""
    names = ("out", "attached", "report.json", "stdout.json")
    attempt = 1
    while any((BUILD / f"attempt{attempt}" / n).exists() for n in names):
        attempt += 1
    for path in (BUILD / n for n in names):
        if path.exists():
            (BUILD / f"attempt{attempt}").mkdir(exist_ok=True)
            path.rename(BUILD / f"attempt{attempt}" / path.name)


def submit() -> int:
    set_aside()
    code, _ = batch.run_fleet(
        BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS)), append=True)
    return code


def job_decks(job: str, decks: list[str]) -> list[str]:
    """The slice of the request that ``submit`` gave this fleet job. klt refuses the attach if the job ran any other."""
    done = subprocess.run([batch.KLT, "sim", "--job-status", job, "--format", "json"], capture_output=True, text=True, cwd=c.REPO, check=False)
    try:
        status = json.loads(done.stdout)
        first = MAX_UNITS * (status.get("shard_index") or 0)
        mine = decks[first:first + MAX_UNITS]
        if not mine or status["unit_count"] != len(mine):
            raise ValueError("it did not run one slice of the staged request")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit(f"{job}: {exc!r} {done.stderr[-500:]}") from exc
    return mine


def attach(jobs: list[str]) -> int:
    """Collect the fleet jobs of a launch into a fresh tree. Launches nothing.

    Every job is read again, including those an interrupted client already
    collected, so each unit keeps the worker and job that ran it. ``collect``
    then ties each unit to its staged deck through the worker's receipt. A job
    that returns no report leaves its units missing, and they are rejected.
    """
    if not jobs or len(set(jobs)) != len(jobs) or not all(re.fullmatch(r"klt-sim-[0-9a-f]+", job) for job in jobs):
        raise SystemExit("attach needs each fleet job id once, klt-sim-<hex>")
    decks = [d["id"] for d in c.read_json(BUILD / REQUEST).get("decks") or []]
    slices = {job: job_decks(job, decks) for job in jobs}
    set_aside()
    (BUILD / "attached").mkdir()
    worst, units, shards = 0, [], []
    for job, mine in slices.items():
        path = BUILD / "attached" / f"{job}.json"
        code, _ = batch.run_fleet(
            BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=path,
            transcript=BUILD / "transcript.log", stdout_path=BUILD / "attached" / f"{job}-stdout.json",
            job_flags=("--attach", job, *(flag for uid in mine for flag in ("--attach-deck", uid))), label=job, append=True)
        found = c.read_json(path)
        remote = (found.get("environment") or {}).get("remote") or {}
        if remote.get("job_id") != job:
            worst = worst or code or 1
            continue
        worst = worst or code
        units += found.get("units") or []
        shards.append({"job_id": job, "unit_ids": [u["id"] for u in found.get("units") or []], "remote": remote})
    (BUILD / "report.json").write_text(json.dumps({"units": units, "environment": {"remote": {"shards": shards}}}, indent=1) + "\n")
    print(f"{len(units)} of {len(decks)} requested units in {len(shards)} of {len(jobs)} jobs")
    return worst


# ---------------------------------------------------------------------------
# reading one unit
# ---------------------------------------------------------------------------

def scalars(meta: dict, text: str) -> dict:
    """Every scalar of a run that reached its end from and to the walk's settled currents, or ``ValueError``."""
    m, s, pattern = runner.parse_measurements(text), meta["timing"], meta["pattern"]
    if why := c.incomplete(m, names(pattern)):
        raise ValueError(why)
    if m["transient_end"] < s["end"] * 1e-9 - 1e-12:
        raise ValueError("transient stopped short")
    for name, key in (("ref_pre", "before_a"), ("ref_late", "after_a")):
        if abs(m[name] / meta[key] - 1) > tc.BAND:
            raise ValueError(f"{name} differs from the settled walk by more than 1 %")
    windows = {"t_ready": (s["commit"], s["end"]), "t_emit": (s["enable"], s["end"]),
               **{f"enter_{n}": (s["pattern"] + l.start, s["pattern"] + l.start + l.window) for n, l in LOBES[pattern].items()}}
    for name, (low, high) in windows.items():
        if not low * 1e-9 - 1e-15 <= m[name] <= high * 1e-9 + 1e-15:
            raise ValueError(f"{name} lies outside its window")
    return m


def held(meta: dict, m: dict) -> bool:
    """Every counted half-step crossing belongs to its scheduled edge, and only the scheduled holds last as section 2.4 asks."""
    t_p, slack = meta["timing"]["pattern"], 1e-6
    for name, (_, a, b) in IDLE_EDGES.items():
        entered, left = (1e9 * m[f"{verb}_{name}"] - t_p for verb in ("in", "out"))
        if not (a - slack <= entered <= a + ct.ENTER_WINDOW_NS + slack and b - slack <= left <= b + ct.ENTER_WINDOW_NS + slack):
            return False
        if (left - entered >= HOLD_NS - slack) != (b - a >= 3 * ct.UI_NS):
            return False
    return True


def grade(meta: dict, m: dict) -> dict:
    """Grade the first crossing independently of the later amplitude samples."""
    s, pattern = meta["timing"], meta["pattern"]
    t_c, t_en = s["commit"] * 1e-9, s["enable"] * 1e-9
    low, high = ct.WINDOW[meta["mode"]]
    peaks = {n: m[n] * LOBES[pattern][n].sign for n in GRADED[pattern]}
    margins = {n: min(v - low, high - v) for n, v in peaks.items()}
    error = abs(m["ref_at_en"] / m["ref_late"] - 1)
    entry = {"mlt3": "in_" + next(iter(IDLE_EDGES)), "manchester": "enter_first_p", "link": "enter_pulse_1"}[pattern]
    # Search from enable, so a glitch anywhere before the first driven edge cannot hide behind a good lobe.
    on_time = max(m["armed_max"], -m["armed_min"]) < EMIT_V and s["pattern"] * 1e-9 <= m["t_emit"] <= m[entry]
    extra = {}
    if pattern == "mlt3":
        # One excursion of the requested sign must come first and last through its own half-step.
        on_time = on_time and s["pattern"] * 1e-9 <= m["emit_own"] <= m[entry] < m["emit_back"] and m["emit_own"] < m["emit_other"]
        extra = {"held": held(meta, m)}
    return {"inhibited": max(m["dis_max"], -m["dis_min"]) <= DIS_LIMIT_V, "on_time": on_time,
            "ready": error <= tc.BAND and m["t_ready"] <= t_en, "ready_error": error,
            "in_window": all(x >= 0 for x in margins.values()), "margins": margins, **extra,
            "settle_s": m["t_ready"] - t_c, "commit_to_emit_s": m["t_emit"] - t_c, "enable_to_emit_s": m["t_emit"] - t_en}


def passes(unit: dict) -> bool:
    return all(unit["grade"][k] for k in screens(unit["pattern"]))


def reread(uid: str, unit: dict, stamp: str) -> dict:
    """Measurements and grade of an execution whose receipt covers its deck, includes and outputs."""
    if issue := c.archived_execution_issue(uid, unit, stamp, OUTPUTS):
        raise ValueError(issue)
    m = scalars(unit, unit["execution"]["outputs"][batch.SCALARS])
    return {"measurements": m, "grade": grade(unit, m), "execution": unit["execution"]}


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    return reread(uid, {**meta, "execution": c.execution_evidence(uid, found, BUILD, data)}, stamp)


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def table(head: list[str], body: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(str, r)) + " |" for r in body), ""]


def span(values: list[float], scale: float, digits: int) -> str:
    return f"{scale * min(values):.{digits}f} to {scale * max(values):.{digits}f}"


def apart(pairs: list[tuple[float, float]]) -> str:
    """The worst relative difference, or how many pairs have no ratio because the second reading is zero."""
    if zero := sum(other == 0 for _, other in pairs):
        return f"undefined ({zero} of {len(pairs)} read zero)"
    return f"{100 * max(abs(x / other - 1) for x, other in pairs):.3f} %"


def groups(units: dict):
    """``(kind, pattern, wait, planned units, verified units)`` in plan order."""
    for kind in KINDS:
        for pattern in PATTERNS:
            for wait in WAITS_NS:
                mine = {uid: u for uid, u in units.items() if (u["kind"], u["pattern"], u["wait_ns"]) == (kind, pattern, wait)}
                yield kind, pattern, wait, mine, {uid: u for uid, u in mine.items() if ct.verified(u)}


def results(units: dict, stamp: str, git: dict) -> str:
    ok = {uid: u for uid, u in units.items() if ct.verified(u)}
    jobs = sorted({u["execution"]["job_id"] for u in ok.values() if "carried_from" not in u})
    reused = sum("carried_from" in u for u in ok.values())
    pending = sum("pending" in u for u in units.values())
    title = "Correction to first-emission evidence" if pending else "First emission with scrambled IDLE, Manchester and link pulses"
    L = [f"# {title} after a trim commit (#155)", "",
         f"Schematic evidence. No spec row scored. {len(ok)} of {len(units)} planned fleet units verified on gf180mcuD `{stamp}`.", "",
         f"- Git commit `{git['commit'][:12]}`{' (dirty)' if git.get('dirty') else ''}. " +
         (f"New fleet jobs were {', '.join(jobs)}." if jobs else "No new fleet jobs counted."),
         f"- This corrects the [original report]({CARRIED.with_suffix('.md').name}). Its hand-picked MLT-3 pattern was not scrambled IDLE. "
         "The first-lobe magnitudes across both signs were 0.9785–1.0198 V. Those samples cannot establish the row 9 margin or the proposed 600 ns wait.",
         f"- It follows the [first restatement]({RESTATED}), whose checker could accept a broken hold or a first excursion of the wrong sign. "
         "That record counted no 100BASE-TX unit, and its 10BASE-T grades are unchanged here.",
         f"- {reused} matching executions regraded from [the original archive]({CARRIED.name}) (SHA-256 `{CARRIED_SHA256}`). "
         "Each counted execution matches the complete plan, including the deck, all includes, calibration, PVT and worker stamp."]
    if pending:
        L += [f"- **{pending} units pending.** This restatement uses archived executions only. All points of each unverified group below need "
              "new fleet measurements. No local results count toward the grid."]
    L += ["", "## Stimulus", "",
         "The supply is up and TX disabled at the start of the transient. All three commits select the provisioned codes. "
         "The wait counts from the first committed edge, 100 ns into the transient.", "",
         "- **first** commits from reset (all zeros) on simultaneous 1 ps edges.",
         "- **recommit** starts at `rtrim` 31 and the complement of each provisioned amplitude word, also with simultaneous 1 ps edges.",
         "- **skewed** starts at the complement of all three codes. All 17 bits switch, lowest bit first in each field, "
         "on 10 ns edges whose starts span 100 ns.", "",
         "During inhibition the inputs request a 100 ns link pulse starting 30 ns after the commit, then data. The last request ends "
         "56 or 60 ns before enable in 100BASE-TX (500 or 600 ns wait) and 70 ns before enable in 10BASE-T, at the input midpoints. "
         "The MDI measurement continues to the start of the enable ramp. The first driven edge follows 40 ns later.", "",
         f"100BASE-TX uses {IDLE_UI} UIs of scrambled IDLE from seed `{IDLE_SEED:#05x}` and MLT-3 state 0. PCS +1 selects `pon` and drives the "
         f"MDI negative. The first level lasts one UI. The first holds of at least three UIs start {LOBES['mlt3']['first_n'].start:g} ns "
         f"(negative) and {LOBES['mlt3']['first_p'].start:g} ns (positive) after the pattern begins.", "",
         "The two recommit decks at `ss_-40c_3.63v` in 100BASE-TX allow 500 µs for the transient operating point on the initial launch. "
         "The original report preserves the two rejected starts and their reruns.", "", "## Screens", "",
         "- **Inhibited** requires |MDI| at most 10 mV from 20 ns into the run to the start of the enable ramp.",
         "- **Ready** requires the live reference to stay within 1 % of its late value from the start of the enable ramp onward.",
         "- **On time** requires the first ±50 mV crossing after enable to fall between the first driven edge and its measured half-step crossing. "
         "The MDI extrema from enable to 1 ns before the pattern must also stay below 50 mV in magnitude. In 100BASE-TX the excursion must have the "
         "sign of the first driven level, precede any of the other sign and last through its half-step. "
         "The 10BASE-T runs time |MDI|, so their first crossing carries no sign.",
         "- **In window** requires both graded lobes to have the driven sign and a magnitude in the row 9 (0.95–1.05 V) or row 14 (2.2–2.8 V) window "
         "at the section 2.4 point. Sample MLT-3 20 ns after ±0.5 V. Sample Manchester 25 ns after 1.25 V for the first half-bit from idle "
         "and after the zero crossing for the next. Sample link pulses 50 ns after 1.25 V.",
         f"- **Held** (100BASE-TX) measures the {2 * len(IDLE_EDGES)} scheduled ±0.5 V crossings through the late holds. Each must follow its "
         f"scheduled edge by 0 to {ct.ENTER_WINDOW_NS:g} ns, and only the scheduled holds of at least three UIs may last {HOLD_NS:g} ns or more. "
         "The graded lobes are then the first qualifying holds at the MDI, unbroken from entry to exit. An extra excursion after the last scheduled "
         "crossing of either sign is not seen.", ""]
    L += table(["Commit", "First emission", "Wait (ns)", "Planned", "Verified", "Inhibited", "Ready", "On time", "In window", "Held", "All"],
               [[k, p, f"{w:g}", len(mine), len(good), *(sum(u["grade"][x] for u in good.values()) for x in SCREENS),
                 sum(u["grade"]["held"] for u in good.values()) if "held" in screens(p) else "—",
                 sum(map(passes, good.values()))] for k, p, w, mine, good in groups(units)])
    L += ["## Inhibition and timing", "",
          "MDI extrema are in µV. The second range runs from enable to 1 ns before the pattern. Emission is the first ±50 mV crossing after enable.", ""]
    body = []
    for k, p, w, _, good in groups(units):
        if good:
            m, g = ([u[x] for u in good.values()] for x in ("measurements", "grade"))
            late = max(good, key=lambda uid: good[uid]["grade"]["settle_s"])
            body.append([k, p, f"{w:g}", f"{1e6 * min(x['dis_min'] for x in m):.3f} to {1e6 * max(x['dis_max'] for x in m):.3f}",
                         f"{1e6 * min(x['armed_min'] for x in m):.3f} to {1e6 * max(x['armed_max'] for x in m):.3f}",
                         f"{1e9 * good[late]['grade']['settle_s']:.1f} (`{late.split('_', 1)[1]}`)", f"{w - 1e9 * good[late]['grade']['settle_s']:.1f}",
                         f"{100 * max(x['ready_error'] for x in g):.4f} %", span([x["commit_to_emit_s"] for x in g], 1e9, 1),
                         span([x["enable_to_emit_s"] for x in g], 1e9, 1)])
    L += table(["Commit", "First emission", "Wait (ns)", "MDI while inhibited (µV)", "MDI, enable to pattern (µV)", "Slowest last entry into ±1 % (ns)",
                "Least settling margin (ns)", "Worst reference error at enable", "Commit to emission (ns)", "Enable to emission (ns)"], body)
    L += ["## First lobes", "", "Line delay is the entering edge at the MDI less its scheduled edge. The last column compares the first lobe with a "
          "later lobe of the same polarity, or the second link pulse with the first.", ""]
    body = []
    for k, p, w, _, good in groups(units):
        for name in GRADED[p] if good else ():
            worst = min(good, key=lambda uid: good[uid]["grade"]["margins"][name])
            m = [u["measurements"] for u in good.values()]
            other = {"first_p": "late_p", "first_n": "late_n", "pulse_1": "pulse_2", "pulse_2": "pulse_1"}[name]
            delay = [1e9 * u["measurements"][f"enter_{name}"] - u["timing"]["pattern"] - LOBES[p][name].start for u in good.values()]
            body.append([k, p, f"{w:g}", name, span(delay, 1, 2), span([x[name] for x in m], 1, 4),
                         f"{1e3 * good[worst]['grade']['margins'][name]:.1f} (`{worst.split('_', 1)[1]}`)",
                         apart([(x[name], x[other]) for x in m])])
    L += table(["Commit", "First emission", "Wait (ns)", "Lobe", "Line delay (ns)", "MDI (V)", "Least margin (mV)", "Against the other, worst"], body)
    rest = [abs(u["measurements"]["rest"]) for u in ok.values() if u["pattern"] == "link"]
    if rest:
        L += [f"The MDI is within {1e3 * max(rest):.3f} mV of zero 10 ns before the second pulse of the burst.", ""]
    L += wait_section(units)
    bad = [f"- `{uid}`: " + ", ".join(x for x in screens(u["pattern"]) if not u["grade"][x]) + " not met" for uid, u in sorted(ok.items()) if not passes(u)]
    L += ["## Failures", "", *(bad or ["None."]), "", "## Rejected units", "",
          *([f"- `{uid}`: {u['rejected']}" for uid, u in sorted(units.items()) if "rejected" in u] or ["None."]), ""]
    return "\n".join(L)


def wait_section(units: dict) -> list[str]:
    """The waits that pass everywhere, the walk's bound on the codes not run here, and what stays open."""
    full = {w: all(len(good) == len(mine) == len(c.points()) and all(map(passes, good.values()))
                   for _, _, x, mine, good in groups(units) if x == w) for w in WAITS_NS}
    L = ["## Candidate wait", ""]
    for w, yes in full.items():
        runs = [u for u in units.values() if u["wait_ns"] == w]
        count = sum(ct.verified(u) and passes(u) for u in runs)
        L += [f"- At **{w:g} ns**, {count} of {len(runs)} planned units pass every screen." +
              ("" if yes else " Coverage is incomplete or a screen failed.")]
    for mode, label in (("100", "100BASE-TX"), ("10", "10BASE-T")):
        t, code, uid = arrivals(mode)
        L += [f"- For {label} the [pairs walk](20270101-092425-b0ed219-transitions.md) reaches the provisioned code "
              f"from any of the other 31 codes within {1e9 * t:.1f} ns (slowest from {code}, `{uid.split('_', 1)[1]}`). Edges there are simultaneous and 1 ps."]
    L += [f"- The walk's [corrected maximum]({SKEW_RECORD}) is {SKEW_MAX_NS:g} ns for the edges and skews through 100 ns it tested."]
    supported = [w for w, yes in full.items() if yes and w > SKEW_MAX_NS]
    L += ["", (f"**The candidate wait is {min(supported):g} ns from the first committed edge.** It is the shortest tested wait that passes everywhere "
               f"and exceeds the walk maximum, by {min(supported) - SKEW_MAX_NS:.1f} ns. The tested edge starts span at most 100 ns." if supported
               else f"**No candidate.** A 500 ns wait falls short of the {SKEW_MAX_NS:g} ns skew result. A 600 ns wait leaves {600 - SKEW_MAX_NS:.1f} ns "
               "above it but still requires passing first emissions in both modes at every point.")]
    return [*L, "",
            "## Left open", "",
            "- The wait itself. DR-0006 is proposed, and rows 9 and 14 are proposed.",
            "- Skews above 100 ns, other bit orders with TX enabled, and a real register and level-shifter driver.",
            "- Loads other than the nominal section 4.2 network, mismatch and extraction.",
            "- A commit during the supply ramp or before the reference has settled at the held code.",
            "- FLP pulses after the second. Pulse positions are 62.5 µs apart, and a zero data bit leaves 125 µs between pulses.",
            "- The sign of the first ±50 mV crossing in 10BASE-T. Those runs time |MDI| only, though the first lobe is sampled with its sign.",
            "- Junction voltages on a release at 3.63 V, which are in the [shunt summary](20270101-153748-ba509f6-shunts-summary.md).", ""]


def metadata(stamp: str) -> dict:
    return {"pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "source_sha256": ct.pairs_walk()["source_sha256"], "words_sha256": ct.WORDS_SHA256,
            "idle_seed": IDLE_SEED, "idle_ui": IDLE_UI, "carried_sha256": CARRIED_SHA256,
            "waits_ns": list(WAITS_NS), "window": {k: list(v) for k, v in ct.WINDOW.items()},
            "lobes": {p: {n: dataclasses.asdict(l) for n, l in lobes.items()} for p, lobes in LOBES.items()}}


def restated(stamp: str, expected: dict) -> tuple[dict, dict]:
    """Rebuild the matching part from the pinned archive. Record the plan digest instead of copying executions."""
    units = {}
    for uid, meta in expected.items():
        units[uid] = {**meta, **(carried(uid, meta, stamp) or {"pending": True})}
    return units, {"corrects": CARRIED.name, "plan_sha256": hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest(),
                   "pending": sorted(uid for uid, u in units.items() if "pending" in u)}


def collect(*, archive_only: bool = False) -> int:
    stamp, expected = plan(c.pinned_pdk())
    if archive_only:
        units, data = restated(stamp, expected)
    else:
        if c.followup_stamp(BUILD / REQUEST) != stamp:
            raise ValueError("staged worker stamp differs from the reference walk")
        found = c.read_json(BUILD / "report.json")
        returned = {u["id"] for u in found.get("units") or []}
        if not returned or returned - expected.keys():
            raise ValueError("empty fleet report or unexpected units")
        units = {}
        for uid, meta in expected.items():
            try:
                kept = None if uid in returned else carried(uid, meta, stamp)
                units[uid] = {**meta, **(kept or read_unit(uid, meta, found, stamp))}
            except (ValueError, KeyError, TypeError, OSError) as exc:
                units[uid] = {**meta, "rejected": f"{type(exc).__name__}: {exc}"}
        data = {"units": units}
    git = report.git_provenance(c.REPO)
    text = results(units, stamp, git)
    rid, bundle, path = c.reserve_record(git, "-first-emission-restated" if archive_only else "-first-emission")
    c.publish_record(bundle, path, text, {**metadata(stamp), "record_id": rid, "git": git, **data})
    return 0


def check_frozen(path: Path) -> None:
    """Verify an earlier record by its digests, and the receipts of any executions it holds."""
    commit, *digests = FROZEN[path.name]
    if [c.file_sha256(path), c.file_sha256(path.with_suffix(".md"))] != digests:
        raise ValueError(f"the filed record {path.name} changed")
    record = c.read_json(path)
    for uid, u in record.get("units", {}).items():
        if issue := c.archived_execution_issue(uid, u, record["stamp_sha256"], OUTPUTS):
            raise ValueError(f"{uid}: {issue}")
        if runner.parse_measurements(u["execution"]["outputs"][batch.SCALARS]) != u["measurements"]:
            raise ValueError(f"{uid}: original scalars differ")
    print(f"{path}: digests and receipts checked; rebuild its report at {commit}")


def recheck(path: Path) -> None:
    """Run at the recording revision, with the pinned PDK configuration but no host PDK."""
    if path.name in FROZEN:
        check_frozen(path)
        return
    record = c.read_json(path)
    stamp, expected = plan(c.pinned_pdk())
    commit = record["git"]["commit"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7])):
        raise ValueError("archive ID does not match the recorded revision")
    if "corrects" in record:
        units, data = restated(stamp, expected)
    else:
        units = record["units"]
        check_units(units, expected, stamp)
        data = {"units": units}
    if record != {**metadata(stamp), "record_id": record["record_id"], "git": record["git"], **data}:
        raise ValueError("the recorded plan or PDK differs")
    if results(units, stamp, record["git"]) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")


def check_units(units: dict, expected: dict, stamp: str) -> None:
    if units.keys() != expected.keys():
        raise ValueError("the recorded units differ from plan")
    for uid, meta in expected.items():
        unit = units[uid]
        if any(unit.get(k) != v for k, v in meta.items()):
            raise ValueError(f"{uid} differs from plan")
        if "rejected" in unit:
            if not isinstance(unit["rejected"], str) or not unit["rejected"].strip() or unit.keys() - meta.keys() != {"rejected"}:
                raise ValueError(f"{uid} has ambiguous status")
        elif "carried_from" in unit:
            if carried(uid, meta, stamp) != {k: v for k, v in unit.items() if k not in meta}:
                raise ValueError(f"{uid} differs from its source execution")
        elif unit != {**meta, **reread(uid, unit, stamp)}:
            raise ValueError(f"{uid} does not re-read")


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and not args:
        sys.exit(submit())
    elif command == "attach":
        sys.exit(attach(args))
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    elif command == "collect" and not args:
        sys.exit(collect())
    elif command == "restate" and not args:
        sys.exit(collect(archive_only=True))
    elif command == "recheck" and len(args) == 1:
        recheck(Path(args[0]))
    else:
        sys.exit(__doc__)
