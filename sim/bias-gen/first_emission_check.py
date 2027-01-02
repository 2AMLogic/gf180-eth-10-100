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

  mlt3       the MLT-3 runs of the 100BASE-TX bench
  manchester the Manchester bytes of the 10BASE-T bench
  link       one 100 ns link pulse as the first emission (an NLP or the first
             clock pulse of an FLP burst) and the burst's next pulse 62.5 us on

Times count from the first committed edge. Throughout the wait the driver's
inputs request a 100 ns link pulse and then data, up to 50 ns before enable.
The MDI extrema run from 20 ns to the start of the enable ramp, and the
reference error is read there. Lobes are sampled at the section 2.4 points,
timed from the entering edge at the MDI.

  python3 sim/bias-gen/first_emission_check.py stage [--restarts]
  python3 sim/bias-gen/first_emission_check.py submit [--restarts] [--resume]
  python3 sim/bias-gen/first_emission_check.py local <unit-id>
  python3 sim/bias-gen/first_emission_check.py collect
  python3 sim/bias-gen/first_emission_check.py recheck <record.json>

``collect`` counts a unit only on the worker's receipt of the staged deck and
requires the currents before the commit and at the end to agree within 1 % with
the pairs walk at the same codes. The units of :data:`RESTARTS` failed that in
the first launch, because DC stepping failed and ngspice started them from the
end of its default 10 us transient operating point. Their decks allow 500 us.
``--restarts`` stages or launches those units alone, and ``collect`` takes them
from that launch and keeps the first launch's reason. ``recheck`` rebuilds the plan, repeats the
receipt match and reproduces the Markdown, at the recording revision.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import campaign as c
import commit_tx_check as ct
import recommit10_check as r10
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS

BUILD = c.BUILD / "first-emission"
RESTART_BUILD = BUILD / "restarts"
REQUEST = "first_emission.request.json"
OUTPUTS = [batch.SCALARS]
MAX_UNITS = 122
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
#: Enable to the pattern's first edge, and the last request's distance from enable.
PATTERN_NS, REQUEST_END_NS = 40.0, 50.0
#: Clause 28: FLP pulse positions are 62.5 us apart.
FLP_SPACING_NS = 62500.0
PULSE_NS = 100.0
#: End of the transient in ns from the pattern.
END_NS = {"mlt3": 480.0, "manchester": 900.0, "link": FLP_SPACING_NS + 200.0}
STEP = {"mlt3": ("10p", "50p"), "manchester": ("0.5n", "0.5n"), "link": ("0.5n", "5n")}


@dataclasses.dataclass(frozen=True)
class Lobe:
    """A lobe entered ``start`` ns into the pattern, sampled ``sample`` ns after the MDI crosses ``level``."""
    start: float
    level: float
    sample: float
    window: float  # how long after its scheduled edge the entry may come
    sign: int


#: Section 2.4. Half the nominal step: 0.5 V for an MLT-3 run, 1.25 V for a lobe entered from idle and
#: 0 V between Manchester half-bits. The late lobes are read the same way once the reference is settled.
LOBES = {
    "mlt3": {name: Lobe(start, ct.HALF_V if name.endswith("_p") else -ct.HALF_V, ct.SAMPLE_NS, ct.ENTER_WINDOW_NS,
                        1 if name.endswith("_p") else -1) for name, (start, _) in ct.RUNS.items()},
    "manchester": {"first_p": Lobe(0, 1.25, 25, 25, 1), "first_n": Lobe(50, 0, 25, 25, -1),
                   "late_p": Lobe(700, 0, 25, 25, 1), "late_n": Lobe(750, 0, 25, 25, -1)},
    "link": {"pulse_1": Lobe(0, 1.25, 50, 50, 1), "pulse_2": Lobe(FLP_SPACING_NS, 1.25, 50, 50, 1)},
}
#: The lobes graded against the row 9 or row 14 window. Every one is a first emission or the burst's next pulse.
GRADED = {"mlt3": ("first_p", "first_n"), "manchester": ("first_p", "first_n"), "link": ("pulse_1", "pulse_2")}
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
            pin, emitted = m[1], ct.shift_ns(m[2], s["enable"] - ct.COMMITTED_EN_NS)
            if pattern == "link":
                emitted = pulses([(s["pattern"] + at, s["pattern"] + at + PULSE_NS) for at in (0.0, FLP_SPACING_NS)]) if pin == "non" else ""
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
    return [*COMMON, *(x for name in LOBES[pattern] for x in (f"enter_{name}", name)), *(["rest"] if pattern == "link" else []), "transient_end"]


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
    for name, lobe in LOBES[pattern].items():
        pin = "non" if lobe.sign > 0 else "pon"
        if not any(abs(a - s["pattern"] - lobe.start) < 1e-6 for a, _ in driven[pin]):
            raise ValueError(f"{uid}: {pin} does not start {name}")
    if min(a for p in driven.values() for a, _ in p if a > s["enable"]) < s["pattern"]:
        raise ValueError(f"{uid}: the pattern starts early")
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


def stage(build: Path) -> None:
    """Stage every unit, or the restarts alone in their own build."""
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    if (build / "stage").exists():
        shutil.rmtree(build / "stage")
    (build / "stage").mkdir(parents=True)
    stamp, units = plan(pdk, build / "stage")
    if models["pdk_expect"]["stamp_sha256"] != stamp:
        raise ValueError("the staged PDK differs from the reference walk")
    request = {"backend": "batch", "models": models,
               "decks": [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S}
                         for uid in (RESTARTS if build == RESTART_BUILD else units)],
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (build / REQUEST).write_text(json.dumps(request, indent=1) + "\n")
    print(f"{len(request['decks'])} decks")


def submit(build: Path, resume: bool) -> int:
    code, _ = batch.run_fleet(
        build / REQUEST, c.REPO, outdir=build / "out", report_path=build / "report.json",
        transcript=build / "transcript.log", stdout_path=build / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])), append=True)
    return code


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
    windows = {"t_ready": (s["commit"], s["end"]), "t_emit": (s["enable"], s["pattern"] + 100),
               **{f"enter_{n}": (s["pattern"] + l.start, s["pattern"] + l.start + l.window) for n, l in LOBES[pattern].items()}}
    for name, (low, high) in windows.items():
        if not low * 1e-9 - 1e-15 <= m[name] <= high * 1e-9 + 1e-15:
            raise ValueError(f"{name} lies outside its window")
    return m


def grade(meta: dict, m: dict) -> dict:
    """The three screens, and the times from the first committed edge."""
    s, pattern = meta["timing"], meta["pattern"]
    t_c, t_en = s["commit"] * 1e-9, s["enable"] * 1e-9
    low, high = ct.WINDOW[meta["mode"]]
    peaks = {n: m[n] * LOBES[pattern][n].sign for n in GRADED[pattern]}
    margins = {n: min(v - low, high - v) for n, v in peaks.items()}
    error = abs(m["ref_at_en"] / m["ref_late"] - 1)
    return {"inhibited": max(m["dis_max"], -m["dis_min"]) <= DIS_LIMIT_V,
            "ready": error <= tc.BAND and m["t_ready"] <= t_en, "ready_error": error,
            "in_window": all(x >= 0 for x in margins.values()), "margins": margins,
            "settle_s": m["t_ready"] - t_c, "commit_to_emit_s": m["t_emit"] - t_c, "enable_to_emit_s": m["t_emit"] - t_en}


def passes(unit: dict) -> bool:
    return all(unit["grade"][k] for k in ("inhibited", "ready", "in_window"))


def reread(uid: str, unit: dict, stamp: str) -> dict:
    """Measurements and grade of an execution whose receipt covers its deck, includes and outputs."""
    if issue := c.archived_execution_issue(uid, unit, stamp, OUTPUTS):
        raise ValueError(issue)
    m = scalars(unit, unit["execution"]["outputs"][batch.SCALARS])
    return {"measurements": m, "grade": grade(unit, m), "execution": unit["execution"]}


def read_unit(uid: str, meta: dict, found: dict, stamp: str, build: Path) -> dict:
    data = c.verified_check_outputs(uid, meta, found, stamp, build, OUTPUTS)
    return reread(uid, {**meta, "execution": c.execution_evidence(uid, found, build, data)}, stamp)


def first_start(uid: str, meta: dict, found: dict) -> dict:
    """The first launch's run of a restarted unit: its job, deck and the start that disqualified it."""
    receipt = c.read_json(BUILD / "out" / uid / "unit.json")
    text = (BUILD / "out" / uid / batch.SCALARS).read_text()
    if receipt["output_sha256"][batch.SCALARS] != hashlib.sha256(text.encode()).hexdigest() or receipt["key"]["deck_sha256"] == meta["deck_sha256"]:
        raise ValueError(f"{uid}: no receipted first launch of another deck")
    return {"job_id": c.unit_job(found, uid), "deck_sha256": receipt["key"]["deck_sha256"],
            "ref_pre": runner.parse_measurements(text)["ref_pre"], "before_a": meta["before_a"],
            "transient_op": b"Transient op started" in (BUILD / "out" / uid / "stderr.bin").read_bytes()}


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def table(head: list[str], body: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(str, r)) + " |" for r in body), ""]


def span(values: list[float], scale: float, digits: int) -> str:
    return f"{scale * min(values):.{digits}f} to {scale * max(values):.{digits}f}"


def groups(units: dict):
    """``(kind, pattern, wait, planned units, verified units)`` in plan order."""
    for kind in KINDS:
        for pattern in PATTERNS:
            for wait in WAITS_NS:
                mine = {uid: u for uid, u in units.items() if (u["kind"], u["pattern"], u["wait_ns"]) == (kind, pattern, wait)}
                yield kind, pattern, wait, mine, {uid: u for uid, u in mine.items() if ct.verified(u)}


def results(units: dict, stamp: str, git: dict, first: dict) -> str:
    ok = {uid: u for uid, u in units.items() if ct.verified(u)}
    jobs = sorted({u["execution"]["job_id"] for u in ok.values()})
    L = ["# First emission after a commit, through enable and at the section 2.4 points (#155)", "",
         f"Schematic evidence. No spec row scored. {len(ok)} of {len(units)} planned fleet units verified on gf180mcuD `{stamp}`.", "",
         f"- Git commit `{git['commit'][:12]}`{' (dirty)' if git.get('dirty') else ''}. Fleet jobs: {', '.join(jobs) or 'none'}.",
         f"- This run supersedes the scheduled lobe samples and the pre-enable window of [{ct.CARRIED.stem}]({ct.CARRIED.with_suffix('.md').name}) "
         "at the waits it covers. That record stands for the 250 and 1000 ns waits and for the NLP that follows data.", "",
         "Every time counts from the first committed edge. The units start at the DC operating point of the codes held before the "
         "commit, with the supply up and TX disabled.", "",
         "- **first**: reset codes (all 0) to the provisioned set, 17 bits together on 1 ps edges.",
         "- **recommit**: `rtrim` 31 and the complement of both provisioned words to the provisioned set, together on 1 ps edges.",
         "- **skewed**: the complement of all three codes to the provisioned set, so every bit switches, lowest bit first on 10 ns edges "
         "whose starts span 100 ns.", "",
         "While TX is disabled the driver's inputs request a 100 ns link pulse and then data until 50 ns before enable. The pattern starts "
         "40 ns after enable.", "", "## Screens", "",
         "- **Inhibited**: |MDI| at most 10 mV from 20 ns into the run to the start of the enable ramp.",
         "- **Ready**: the live reference is within 1 % of its late value at the start of the enable ramp and does not leave that band again.",
         "- **In window**: both graded lobes have the driven sign and a magnitude in the row 9 (0.95–1.05 V) or row 14 (2.2–2.8 V) window "
         "at the section 2.4 point, timed from the entering edge at the MDI. MLT-3: 20 ns after ±0.5 V. Manchester: 25 ns after 1.25 V for the "
         "first half-bit from idle and after the zero crossing for the next. Link pulses: 50 ns after 1.25 V.", ""]
    L += table(["Commit", "First emission", "Wait (ns)", "Planned", "Verified", "Inhibited", "Ready", "In window", "All three"],
               [[k, p, f"{w:g}", len(mine), len(good), *(sum(u["grade"][x] for u in good.values()) for x in ("inhibited", "ready", "in_window")),
                 sum(map(passes, good.values()))] for k, p, w, mine, good in groups(units)])
    if first:
        L += ["## Restarted units", "",
              "In the first launch DC stepping failed for these units. ngspice started them from the end of its default 10 µs transient operating "
              "point, where the reference had not settled, and the 1 % start check rejected them. Their decks now allow 500 µs "
              f"(`{RESTART_LINE}`), and the tables count that second run. No other unit's deck carries that line.", "",
              *(f"- `{uid}`: first launch {f['job_id']} started at {1e3 * f['ref_pre']:.3f} mA against {1e3 * f['before_a']:.3f} mA settled."
                for uid, f in first.items()), ""]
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
                         f"{100 * max(abs(x[name] / x[other] - 1) for x in m):.3f} %"])
    L += table(["Commit", "First emission", "Wait (ns)", "Lobe", "Line delay (ns)", "MDI (V)", "Least margin (mV)", "Against the other, worst"], body)
    rest = [abs(u["measurements"]["rest"]) for u in ok.values() if u["pattern"] == "link"]
    if rest:
        L += [f"The MDI is within {1e3 * max(rest):.3f} mV of zero 10 ns before the second pulse of the burst.", ""]
    L += wait_section(units)
    bad = [f"- `{uid}`: " + ", ".join(x for x in ("inhibited", "ready", "in_window") if not u["grade"][x]) + " not met" for uid, u in sorted(ok.items()) if not passes(u)]
    L += ["## Failures", "", *(bad or ["None."]), "", "## Rejected units", "",
          *([f"- `{uid}`: {u['rejected']}" for uid, u in sorted(units.items()) if "rejected" in u] or ["None."]), ""]
    return "\n".join(L)


def wait_section(units: dict) -> list[str]:
    """The waits that pass everywhere, the walk's bound on the codes not run here, and what stays open."""
    full = {w: all(len(good) == len(mine) == len(c.points()) and all(map(passes, good.values()))
                   for _, _, x, mine, good in groups(units) if x == w) for w in WAITS_NS}
    L = ["## Candidate wait", ""]
    L += [f"- **{w:g} ns**: " + ("every unit of all three commits and first emissions passes all three screens at all points."
                                 if yes else "not supported. Some planned units failed a screen or were not verified.") for w, yes in full.items()]
    for mode in ct.MODES:
        t, code, uid = arrivals(mode)
        L += [f"- **Codes not run here, {ct.MODES[mode]}**: in the [pairs walk](20270101-092425-b0ed219-transitions.md) the slowest arrival at the provisioned code "
              f"from any of the other 31 codes takes {1e9 * t:.1f} ns (from {code}, `{uid.split('_', 1)[1]}`). Edges there are simultaneous and 1 ps."]
    L += [f"- **Other skews**: the walk's [corrected maximum]({SKEW_RECORD}) is {SKEW_MAX_NS:g} ns for the edges and skews through 100 ns it tested."]
    supported = [w for w, yes in full.items() if yes and w > SKEW_MAX_NS]
    L += ["", (f"**Candidate: {min(supported):g} ns from the first committed edge.** It is the shortest wait run here that passes everywhere and exceeds every "
               f"settling time above, by {min(supported) - SKEW_MAX_NS:.1f} ns. It holds only for commits whose edges start within 100 ns." if supported
               else "**No candidate.** No wait run here both passes everywhere and exceeds every settling time above.")]
    return [*L, "",
            "## Left open", "",
            "- The wait itself. DR-0006 is proposed, and rows 9 and 14 are proposed.",
            "- Skews above 100 ns, other bit orders with TX enabled, and a real register and level-shifter driver.",
            "- Loads other than the nominal section 4.2 network, mismatch and extraction.",
            "- A commit during the supply ramp or before the reference has settled at the held code.",
            "- FLP pulses after the second. Each has the same width and spacing, and starts from the same idle line.",
            "- Junction voltages on a release at 3.63 V, which are in the [shunt summary](20270101-153748-ba509f6-shunts-summary.md).", ""]


def metadata(stamp: str) -> dict:
    return {"pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "source_sha256": ct.pairs_walk()["source_sha256"], "words_sha256": ct.WORDS_SHA256,
            "waits_ns": list(WAITS_NS), "window": {k: list(v) for k, v in ct.WINDOW.items()},
            "lobes": {p: {n: dataclasses.asdict(l) for n, l in lobes.items()} for p, lobes in LOBES.items()}}


def collect() -> int:
    stamp, expected = plan(c.pinned_pdk())
    found = {build: c.read_json(build / "report.json") for build in (BUILD, RESTART_BUILD)}
    for build, ids in ((BUILD, expected.keys()), (RESTART_BUILD, set(RESTARTS) & expected.keys())):
        if c.followup_stamp(build / REQUEST) != stamp:
            raise ValueError("staged worker stamp differs from the reference walk")
        if {u["id"] for u in found[build].get("units") or []} - ids:
            raise ValueError(f"{build.name}: unexpected units")
    units, first = {}, {}
    for uid, meta in expected.items():
        build = RESTART_BUILD if uid in RESTARTS else BUILD
        if uid in RESTARTS:
            first[uid] = first_start(uid, meta, found[BUILD])
        try:
            units[uid] = {**meta, **read_unit(uid, meta, found[build], stamp, build)}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            units[uid] = {**meta, "rejected": f"{type(exc).__name__}: {exc}"}
    git = report.git_provenance(c.REPO)
    text = results(units, stamp, git, first)
    rid, bundle, path = c.reserve_record(git, "-first-emission")
    c.publish_record(bundle, path, text, {**metadata(stamp), "record_id": rid, "git": git, "first_launch": first, "units": units})
    return 0


def recheck(path: Path) -> None:
    """Run at the recording revision, with the pinned PDK configuration but no host PDK."""
    record = c.read_json(path)
    stamp, expected = plan(c.pinned_pdk())
    units, commit = record["units"], record["git"]["commit"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7])):
        raise ValueError("archive ID does not match the recorded revision")
    if units.keys() != expected.keys() or any(record.get(k) != v for k, v in metadata(stamp).items()):
        raise ValueError("the recorded plan or PDK differs")
    for uid, meta in expected.items():
        unit = units[uid]
        if any(unit.get(k) != v for k, v in meta.items()):
            raise ValueError(f"{uid} differs from plan")
        if "rejected" in unit:
            if not isinstance(unit["rejected"], str) or not unit["rejected"].strip() or unit.keys() - meta.keys() != {"rejected"}:
                raise ValueError(f"{uid} has ambiguous status")
        elif unit != {**meta, **reread(uid, unit, stamp)}:
            raise ValueError(f"{uid} does not re-read")
    if results(units, stamp, record["git"], record["first_launch"]) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    build = RESTART_BUILD if "--restarts" in args else BUILD
    if command == "stage" and args in ([], ["--restarts"]):
        stage(build)
    elif command == "submit" and args in ([], ["--resume"], ["--restarts"], ["--restarts", "--resume"]):
        sys.exit(submit(build, "--resume" in args))
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    elif command == "collect" and not args:
        sys.exit(collect())
    elif command == "recheck" and len(args) == 1:
        recheck(Path(args[0]))
    else:
        sys.exit(__doc__)
