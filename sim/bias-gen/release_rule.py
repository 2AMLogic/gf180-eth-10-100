#!/usr/bin/env python3
"""The driver timing rule of DR-0006 R1 for the reference-trim inputs (#221).

The rule, at the bias generator's `rtrim` ports, for every commit:

  edge   each switching bit takes 10 to 20 ns rail to rail, and never slews
         faster than the 10 ns ramp (0.363 V/ns at 3.63 V)
  skew   every switching bit starts within 10 ns after the commit, so the last
         one has finished 30 ns after it
  order  any

Five groups of fleet units check it on the merged netlists:

  release  24, 25, 26 and 28 to 0 from a settled start at the 27 points at
           3.63 V, in both modes, at two relative tolerances and two maximum
           timesteps (432 units). Start times on a 5 ns lattice over the skew
           window cover every order, with finer offsets, slower, mixed and
           bent edges where the lattice is lowest
  scan     the same releases at the same points between the lattice: finer
           starts and edges around its lowest release and seeded random
           releases inside the rule, at one solver setting (216 units)
  walk     the first commit from reset and all 992 ordered pairs of codes over
           M81 (transition_check.py's circuit and measurements), on the fastest
           legal edge with bits 3 and 4 late and on the slowest edge with the
           whole skew window in both orders (486 units)
  emit     the first emission at the loaded MDI after a commit
           (commit_tx_check.py's circuit, measurements and screens) on the
           slowest edge with the whole skew window in both orders (1,944 units)
  traffic  the first emission again in first_emission_check.py's circuit, with
           its measurements and screens: scrambled IDLE, Manchester or a link
           pulse first, 500 and 600 ns after a commit from reset or from code
           31, on the edges of ``emit`` (1,944 units). It corrects ``emit``,
           whose bench has none of that traffic

  python3 sim/bias-gen/release_rule.py stage <group>
  python3 sim/bias-gen/release_rule.py submit <group> <part>
  python3 sim/bias-gen/release_rule.py attach <group> <part> <job-id>
  python3 sim/bias-gen/release_rule.py collect <group> [--note TEXT]
  python3 sim/bias-gen/release_rule.py recheck <record.json>
  python3 sim/bias-gen/release_rule.py local <group> <unit-id>

A group is cut into parts of a fixed size, in plan order. Part ``5r`` holds the
units that the attached part 5 did not return, as after a job timeout. ``submit`` launches
one part as one fleet job, prints the job and does not wait for it.
``attach`` brings a finished job's results back, on any host that has staged the
group. ``collect`` reads every attached part. It counts a unit only on the worker's receipt of the staged deck, and
keeps the receipt and the output text. ``recheck`` rebuilds the plan, repeats
the receipt match and reproduces the Markdown. ``local`` runs one staged unit
on this host (a debug point, never a grid).
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import json
import math
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import campaign as c
import commit_tx_check as ct
import first_emission_check as fe
import recommit10_check as r10
import shunt_check as sc
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS, SHUNT_VOLTAGE_LIMITS

BUILD = c.BUILD / "release-rule"
GROUPS = ("release", "scan", "walk", "emit", "traffic")
BITS = range(RT_BITS)
#: The rule, in ps.
FAST_PS, SLOW_PS, SKEW_PS = 10000, 20000, 10000
VDD = 3.63
CODES, TOLS, STEPS_PS = sc.CODES, sc.TOLS, sc.STEPS_PS
START_PS, STOP_PS = 2000, 40000
#: At 1e-5 ngspice's DC stepping fails at many points (shunt_check.py), so those units start each transient
#: from a transient operating point. 200 us outlasts the slowest start-up of record (44.1 us), and
#: every start must match the settled walk within :data:`SETTLED_BAND`.
START = {"1e-3": [], "1e-5": ["optran 0 0 0 100n 200u 0"]}
SETTLED_BAND = 1e-4
TABLE = "release.txt"
#: group: outputs, units per job, unit timeout in s. Few wide jobs: a fleet instance has 16 cores, and every
#: shard costs this host a launcher.
LAUNCH = {"release": ([TABLE], 72, 1800), "scan": ([TABLE], 108, 1800), "walk": (tc.OUTPUTS, 81, 900), "emit": (ct.OUTPUTS, 486, 900),
          "traffic": (fe.OUTPUTS, 162, 900)}
WORKERS = 16
TITLE = {"release": "Reference shunt releases under the driver timing rule (#221)",
         "scan": "Reference shunt releases between the lattice points of the driver timing rule (#221)",
         "walk": "Every reference-code transition under the driver timing rule (#221)",
         "emit": "First emission after a commit under the driver timing rule (#221)",
         "traffic": "First emission with scrambled IDLE, Manchester and link pulses under the driver timing rule (#221)"}


# ---------------------------------------------------------------------------
# release: stimulus and deck
# ---------------------------------------------------------------------------

def shapes(code: int) -> dict[str, dict[int, tuple[int, int, int]]]:
    """Per falling bit: its start after the commit, and the time of each half of its swing, in ps."""
    bits = [k for k in BITS if code >> k & 1]
    fast, slow = (FAST_PS // 2,) * 2, (SLOW_PS // 2,) * 2

    def shape(starts, edges=None):
        return {k: (at, *edge) for k, at, edge in zip(bits, starts, edges or [fast] * len(bits), strict=True)}

    lattice = [s for s in itertools.product((0, SKEW_PS // 2, SKEW_PS), repeat=len(bits)) if min(s) == 0]
    out = {"start " + "/".join(f"{at / 1000:g}" for at in s): shape(s) for s in lattice}
    if len(bits) == 2:
        worst = (0, 0)
        for s in ((0, 2500), (2500, 0)):
            out["start " + "/".join(f"{at / 1000:g}" for at in s)] = shape(s)
        out["slow"] = shape(worst, [slow, slow])
    else:
        worst = (0, 7500, 7500)
        for at in (2500, 7500):
            out[f"start 0/{at / 1000:g}/{at / 1000:g}"] = shape((0, at, at))
        out["slow"] = shape((0, 0, 0), [slow] * 3)
        out["slow, 3 and 4 late"] = shape((0, SKEW_PS, SKEW_PS), [slow] * 3)
        out["slow low bit, 3 and 4 late"] = shape((0, SKEW_PS, SKEW_PS), [slow, fast, fast])
    rest = [fast] * (len(bits) - 2)
    out["slow bit 4"] = shape(worst, [*rest, fast, slow])
    out["slow bit 3"] = shape(worst, [*rest, slow, fast])
    # The fastest legal slew over half the swing and half that slew over the other half.
    out["bent, fast first"] = shape(worst, [(fast[0], slow[1])] * len(bits))
    out["bent, fast last"] = shape(worst, [(slow[0], fast[1])] * len(bits))
    return out


#: The one solver setting of the scan, and its random draws. `release` moves no minimum by more than 0.06 mV over its four settings.
SCAN_TOLS, SCAN_STEPS_PS, SCAN_RANDOM, SCAN_SEED = ("1e-3",), (40,), 32, 221


def scan_shapes(code: int) -> dict[str, dict[int, tuple[int, int, int]]]:
    """Legal releases off the lattice, as in :func:`shapes`: around its lowest one, then seeded random ones."""
    bits = [k for k in BITS if code >> k & 1]
    half = FAST_PS // 2
    out = {}

    def add(name, starts, low=(half, half)):
        edges = [low, *[(half, half)] * (len(bits) - 1)]
        out[name] = {k: (at, *edge) for k, at, edge in zip(bits, starts, edges, strict=True)}

    if len(bits) == 2:
        for s in ((0, 500), (500, 0), (0, 1000), (1000, 0)):
            add("start " + "/".join(f"{at / 1000:g}" for at in s), s)
    else:
        for s in ((0, 6000, 6000), (0, 6500, 6500), (0, 7000, 7000), (0, 6000, 6500), (0, 6500, 6000)):
            add("start " + "/".join(f"{at / 1000:g}" for at in s), s)
        for edge, late in ((12500, 6000), (12500, 7500), (12500, 8750), (15000, 7500), (15000, 10000)):
            add(f"low bit {edge / 1000:g} ns, start 0/{late / 1000:g}/{late / 1000:g}", (0, late, late), (edge // 2,) * 2)
        for name, low in (("fast", (half, 2 * half)), ("slow", (2 * half, half))):
            add(f"low bit bent, {name} first, start 0/8.75/8.75", (0, 8750, 8750), low)
    draw = random.Random(f"{SCAN_SEED}-{code}")
    for i in range(SCAN_RANDOM):
        # Every other draw takes each start and half swing from the ends of its range half of the time.
        ends = i % 2 == 1

        def pick(lo, hi):
            return draw.choice((lo, hi)) if ends and draw.random() < 0.5 else draw.randrange(lo, hi + 1)

        out[f"random {i}"] = {k: (pick(0, SKEW_PS), pick(half, 2 * half), pick(half, 2 * half)) for k in bits}
    return out


def check_legal(every: dict[str, dict[int, tuple[int, int, int]]]) -> None:
    """Refuse a stimulus outside the rule. The reader's input areas cannot tell a steep segment from a linear ramp."""
    for name, shape in every.items():
        for at, a, b in shape.values():
            if not 0 <= at <= SKEW_PS or min(a, b) < FAST_PS / 2 or a + b > SLOW_PS:
                raise ValueError(f"{name} breaks the rule's start, slew or edge limit")


def release_fragment(source: str, mode: str, code: int) -> str:
    """shunt_check's fragment with a start and two half-swing times per falling bit."""
    text = sc.fragment(source, mode, code)
    for k in BITS:
        if code >> k & 1:
            old = f"{{at{k}}} {{vdd_val}} {{at{k}+edge}} 0)"
            if text.count(old) != 1:
                raise ValueError(f"expected one release of bit {k}")
            text = text.replace(old, f"{{at{k}}} {{vdd_val}} {{at{k}+a{k}}} {{vdd_val/2}} {{at{k}+a{k}+b{k}}} 0)")
    return text


def measured(mode: str) -> dict[str, str]:
    """shunt_check's scalars less each source's, which is the next lower shunt's drain."""
    return {name: expr for name, expr in sc.measurements(mode).items() if not re.match(r"rt\d_vsb_", name)}


def release_analyses(mode: str, every: list[dict], tol: str, steps_ps: tuple[int, ...]) -> list[str]:
    """One row per release and maximum timestep, each from a fresh operating point."""
    lines = ["set wr_singlescale", "set appendwrite", "set noinit", "set numdgt=5", "foreach shape " + " ".join(map(str, range(len(every))))]
    for i, shape in enumerate(every):
        lines += [f"if $shape = {i}"]
        for k, (at, a, b) in shape.items():
            lines += [f"alterparam at{k} = {START_PS + at}p", f"alterparam a{k} = {a}p", f"alterparam b{k} = {b}p"]
        lines += ["end"]
    saved = [tc.LIVE[mode]]
    for k in BITS:
        saved += [f"v(rt{k})", f"v(xb.rt{k})", f"v(xb.rg{k})", f"@m.xb.xmnrt{k}.m0[ibd]", f"@m.xb.xmnrt{k}.m0[ibs]"]
    lines += ["reset", "foreach step " + " ".join(f"{ps}p" for ps in steps_ps), *START[tol], "save " + " ".join(saved),
              f"tran 40p {STOP_PS}p 0 $step", "let stop = vecmax(time)", "let lastpt = length(time)-1",
              "let dt = time[1,lastpt]-time[0,lastpt-1]"]
    for k in BITS:  # Piecewise-linear time below the screen, as in shunt_check.
        lines += [f"let margin = v(xb.rt{k}) - ({tc.JUNCTION_V})", "let a = margin[0,lastpt-1]", "let b = margin[1,lastpt]",
                  "let frac = ((a lt 0)*abs(a)+(b lt 0)*abs(b))/(abs(a)+abs(b)+1e-30)", f"let below{k} = mean(dt*frac)*lastpt"]
    names = measured(mode)
    return [*lines, *(f"let q{i} = {expr}" for i, expr in enumerate(names.values())), "setscale stop",
            f"wrdata {TABLE} " + " ".join(f"q{i}" for i in range(len(names))), "destroy $curplot", "end", "end"]


def release_plan(pdk, stage: Path | None, group: str = "release") -> tuple[str, dict, dict[str, bytes]]:
    prefix, tols, steps_ps = ("scan", SCAN_TOLS, SCAN_STEPS_PS) if group == "scan" else ("rule", TOLS, STEPS_PS)
    pairs = sc.pairs_archive()
    tb = testbench.load(c.SIM / tc.EXPERIMENT / "testbench")
    files = {str(p): p.name for p in (tb.netlist, *tb.subckts)}
    blobs = {p.name: data for p, data in zip(tb.subckts, tb.captured_subckts(), strict=True)}
    includes = {name: digest(data) for name, data in blobs.items()}
    points = [p for p in c.points() if p.vdd == VDD]
    units = {}
    for mode in tc.MODES:
        currents = {p.corner_id: sc.baseline(p, mode, pairs, includes) for p in points}
        for code in CODES:
            name = f"rule_release_{mode}_{code}.spice"
            blobs[name] = release_fragment(tb.captured_netlist().decode(), mode, code).encode()
            params = {"rtrim": code, **{f"{p}{k}": f"{v}p" for k in BITS for p, v in (("at", START_PS), ("a", FAST_PS // 2), ("b", FAST_PS // 2))}}
            check_legal(SHAPES[group](code))
            every = list(SHAPES[group](code).values())
            for tol in tols:
                bench = dataclasses.replace(tb, params=params, analyses=release_analyses(mode, every, tol, steps_ps), measure={}, checks={},
                                            options=[*tb.options, f"reltol={tol}"])
                for point in points:
                    uid = f"{prefix}-{mode}-{code}-{tol}_{point.corner_id}"
                    deck, included = batch.relocate(runner.compose_deck(bench, pdk, point, num_threads=1), pdk, files)
                    units[uid] = {"point": point.as_dict(), "mode": mode, "from": code, "reltol": tol,
                                  "baseline_a": currents[point.corner_id][code],
                                  **write(stage, uid, deck, included, tc.FRAGMENT, name, blobs)}
    return pairs["stamp_sha256"], units, blobs


def scan_plan(pdk, stage: Path | None) -> tuple[str, dict, dict[str, bytes]]:
    return release_plan(pdk, stage, "scan")


SHAPES = {"release": shapes, "scan": scan_shapes}


def columns(mode: str) -> list[str]:
    return ["end_s", *measured(mode)]


def read_release(meta: dict, outputs: dict[str, str], group: str = "release") -> dict:
    """Every transient's scalars by shape and maximum step. Reject partial tables, wrong edges and unsettled starts."""
    names, stimuli = columns(meta["mode"]), SHAPES[group](meta["from"])
    cases = [(name, ps) for name in stimuli for ps in (SCAN_STEPS_PS if group == "scan" else STEPS_PS)]
    lines = outputs[TABLE].splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} transients, found {len(lines)}")
    rows = {}
    for line, (name, ps) in zip(lines, cases, strict=True):
        m = dict(zip(names, map(float, line.split()), strict=True))
        if not all(map(math.isfinite, m.values())):
            raise ValueError("non-finite scalar")
        if abs(m["end_s"] * 1e12 - STOP_PS) > 1 or abs(m["tmax_s"] * 1e12 - ps) > 0.01:
            raise ValueError("wrong transient end or maximum timestep")
        if abs(m["pre_a"] / meta["baseline_a"] - 1) > SETTLED_BAND:
            raise ValueError(f"starting current differs from the settled walk by more than {1e6 * SETTLED_BAND:g} ppm")
        shape = stimuli[name]
        for k in BITS:
            at, a, b = shape.get(k, (-START_PS, 0, 0))
            # The area under the input divided by the supply, for two linear half swings.
            if abs(m[f"rt{k}_area"] * 1e12 / meta["point"]["vdd"] - (START_PS + at + 0.75 * a + 0.25 * b)) > 0.5:
                raise ValueError(f"wrong bit {k} release in {name}")
            for part in ("min", "max", "below_s"):
                m[f"rt{k}_vsb_{part}"] = m[f"rt{k - 1}_vdb_{part}"] if k else 0.0
            for term in (*SHUNT_VOLTAGE_LIMITS, "ibd", "ibs"):
                if m[f"rt{k}_{term}_min"] > m[f"rt{k}_{term}_max"]:
                    raise ValueError(f"inverted rt{k} {term} extrema")
            if m[f"rt{k}_end"] <= tc.JUNCTION_V:
                raise ValueError("excursion still present at the end of the observation window")
            for j in "ds":
                if m[f"rt{k}_ib{j}_samples"] != 0:
                    raise ValueError(f"missing rt{k} ib{j} samples")
                below = m[f"rt{k}_v{j}b_below_s"]
                if not 0 <= below <= m["end_s"] or (below > 0) != (m[f"rt{k}_v{j}b_min"] < tc.JUNCTION_V):
                    raise ValueError(f"inconsistent rt{k} v{j}b excursion duration")
        rows[name, ps] = m
    return rows


def read_scan(meta: dict, outputs: dict[str, str]) -> dict:
    return read_release(meta, outputs, "scan")


# ---------------------------------------------------------------------------
# walk and emit: the earlier benches on the rule's edges
# ---------------------------------------------------------------------------

#: Edge in ps and each bit's start in ps, whether or not the bit switches.
STIMULI = {"fast, 3 and 4 late": (FAST_PS, (0, 0, 0, 7500, 7500)),
           "slow, bit 4 last": (SLOW_PS, tuple(k * SKEW_PS // (RT_BITS - 1) for k in BITS)),
           "slow, bit 4 first": (SLOW_PS, tuple((RT_BITS - 1 - k) * SKEW_PS // (RT_BITS - 1) for k in BITS))}
SHORT = {"fast, 3 and 4 late": "fast", "slow, bit 4 last": "last", "slow, bit 4 first": "first"}
#: The slowest commits bound the wait; the fastest settled sooner than these in the walk of record.
EMIT_STIMULI = tuple(STIMULI)[1:]


def walk_steps(code: int, stimulus: str) -> list[tc.Step]:
    edge, delays = STIMULI[stimulus]
    return [dataclasses.replace(s, edge_s=edge * 1e-12, delays_s=tuple(d * 1e-12 for d in delays), label=stimulus)
            for s in tc.pair_steps(code)]


ABSOLUTE_WALK = "20270102-170421-babb32d"


def walk_plan(pdk, stage: Path | None, *, legacy_abs: bool = False) -> tuple[str, dict, dict[str, bytes]]:
    stamp = sc.pairs_archive()["stamp_sha256"]
    source_digest, refs = r10.calibration(stamp)
    tb = testbench.load(c.SIM / tc.EXPERIMENT / "testbench")
    files = {str(p): p.name for p in (tb.netlist, *tb.subckts)}
    blobs = {p.name: data for p, data in zip(tb.subckts, tb.captured_subckts(), strict=True)}
    units, benches = {}, {}
    for point in c.points():
        ref = refs[point.corner.name]
        for mode in tc.MODES:
            for stimulus, short in SHORT.items():
                name = f"rule_walk_{short}_{mode}_c{ref['code']}.spice"
                if name not in benches:
                    steps = walk_steps(ref["code"], stimulus)
                    blobs[name] = tc.fragment(tb.captured_netlist().decode(), mode, steps).encode()
                    benches[name] = tc.bench(tb, mode, steps, legacy_abs=legacy_abs)
                bench = benches[name]
                deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(
                    dataclasses.replace(bench, params={**bench.params, "rtrim": ref["code"]}), pdk, point, num_threads=1),
                    bench.measure), pdk, files)
                uid = f"walk-{short}-{mode}_{point.corner_id}"
                units[uid] = {"point": point.as_dict(), "params": {"rtrim": ref["code"]}, "mode": mode, "stimulus": stimulus,
                              "source_sha256": source_digest, "source_unit": f"bias-gen-op_{ref['source']}",
                              **write(stage, uid, deck, included, tc.FRAGMENT, name, blobs)}
                r10.check_calibration(uid, units[uid], source_digest, refs, deck=deck)
    return stamp, units, blobs


def read_walk(meta: dict, outputs: dict[str, str]) -> dict:
    """Per transition: the time from the commit into +/-1 %, the overshoot and the lowest shunt node."""
    steps = walk_steps(meta["params"]["rtrim"], meta["stimulus"])
    m = tc.scalars(outputs[batch.SCALARS], steps)
    rows = tc.table(outputs[tc.TABLE], len(steps))
    out, start = [], m["f0"]
    edge, delays = STIMULI[meta["stimulus"]]
    arrivals = {}
    for (a, b), row in zip(tc.transitions(steps), rows, strict=True):
        if not 0 <= row["settle_s"] <= tc.SETTLED_US * 1e-6:
            raise ValueError(f"{a} to {b} has no settling time inside its segment")
        if row["settle_s"] == 0 and (row["min_a"] < (1 - tc.BAND) * row["settled_a"]
                                     or row["max_a"] > (1 + tc.BAND) * row["settled_a"]):
            raise ValueError(f"{a} to {b} has zero settling time despite an excursion")
        over, under = tc.overshoot(row, start)
        done = max(delays[k] for k in BITS if (a ^ b) >> k & 1) + edge
        out.append({"from": a, "to": b, "settle_s": row["settle_s"], "after_last_s": row["settle_s"] - done * 1e-12,
                    "over": over, "under": under, "node_min_v": row["node_min_v"]})
        arrivals.setdefault(b, []).append(row["settled_a"])
        start = row["settled_a"]
    spread = max(max(v) / min(v) - 1 for v in arrivals.values())
    if spread > 1e-3:
        raise ValueError("arrivals at one code disagree by more than 0.1 %, so a segment had not settled")
    return {"steps": out, "spread": spread, "extrema": {k: m[k] for k in tc.EXTREMA}}


def rule_edges(text: str, stimulus: str) -> str:
    """A bench fragment whose five reference bits step at the commit, with each bit on the rule's edge instead."""
    edge, delays = STIMULI[stimulus]
    old = f"{ct.T_COMMIT_NS + ct.EDGE_NS:g}n"

    def slowed(m: re.Match) -> str:
        at = ct.T_COMMIT_NS + delays[int(m[1])] / 1000
        return f"Vrt{m[1]} rt{m[1]} 0 PWL(0 {m[2]} {at:g}n {m[2]} {at + edge / 1000:g}n {m[3]})"

    text, count = re.subn(rf"(?m)^Vrt(\d) rt\d 0 PWL\(0 (\S+) {ct.T_COMMIT_NS:g}n \S+ {re.escape(old)} (\S+)\)$", slowed, text)
    if count != RT_BITS:
        raise ValueError("expected five reference-code sources")
    return text


def emit_fragment(source: str, mode: str, kind: str, t_en: float, code: int, pair: dict, stimulus: str) -> str:
    """commit_tx_check's fragment with each reference bit on the rule's edge. The amplitude words still switch at the commit."""
    return rule_edges(ct.fragment(source, mode, kind, t_en, code, pair), stimulus)


def emit_plan(pdk, stage: Path | None) -> tuple[str, dict, dict[str, bytes]]:
    stamp = ct.pairs_walk()["stamp_sha256"]
    source_digest, refs = r10.calibration(stamp)
    pairs, blobs, benches, units = ct.words(), {}, {}, {}
    for mode in ct.MODES:
        tb = testbench.load(c.SIM / ct.BENCH[mode][0] / "testbench")
        for path, data in zip(tb.subckts, tb.captured_subckts(), strict=True):
            if blobs.setdefault(path.name, data) != data:
                raise ValueError(f"two different inputs are both named {path.name}")
        benches[mode] = (tb, {p.name: digest(blobs[p.name]) for p in tb.subckts})
    for point in c.points():
        ref, pair = refs[point.corner.name], pairs[point.corner.name]
        for mode in ct.MODES:
            tb, includes = benches[mode]
            files = {str(p): p.name for p in (tb.netlist, *tb.subckts)}
            settled = {k: ct.walk_settled(mode, point, code, includes) for k, code in ct.PRE.items()}
            for kind, wait, stimulus in itertools.product(ct.KINDS, ct.WAITS_NS, EMIT_STIMULI):
                short = SHORT[stimulus]
                name = f"rule_emit_{kind}_{short}_{mode}_w{wait:g}_c{ref['code']}_a{pair['code100']}_{pair['code10']}.spice"
                if name not in blobs:
                    blobs[name] = emit_fragment(tb.captured_netlist().decode(), mode, kind, ct.T_COMMIT_NS + wait, ref["code"], pair,
                                                stimulus).encode()
                bench = ct.bench(tb, mode, wait, pair)
                deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(bench, pdk, point, num_threads=1),
                                                                   bench.measure), pdk, files)
                uid = f"emit-{kind}-{short}-{mode}-w{wait:g}_{point.corner_id}"
                units[uid] = {"point": point.as_dict(), "mode": mode, "kind": kind, "wait_ns": wait, "stimulus": stimulus,
                              "from": ct.PRE[kind], "code": ref["code"], **pair, "timing": ct.schedule(mode, wait),
                              "baseline_a": settled[kind], "source_sha256": source_digest, "words_sha256": ct.WORDS_SHA256,
                              **write(stage, uid, deck, included, tb.netlist.name, name, blobs)}
    return stamp, units, blobs


def read_emit(meta: dict, outputs: dict[str, str]) -> dict:
    m = ct.scalars(meta, outputs[batch.SCALARS])
    return {"m": m, "grade": ct.grade(meta, m)}


#: The commits of first_emission_check.py whose codes all step at the commit. Its `skewed` one has a 100 ns skew of its own.
TRAFFIC_KINDS = ("first", "recommit")


def traffic_plan(pdk, stage: Path | None) -> tuple[str, dict, dict[str, bytes]]:
    """first_emission_check's units with only the reference bits' edges changed. Its own deck check runs before they move."""
    stamp = ct.pairs_walk()["stamp_sha256"]
    source_digest, refs = r10.calibration(stamp)
    pairs, blobs, before, benches, units = ct.words(), {}, {}, {}, {}
    for mode in ct.MODES:
        tb = testbench.load(c.SIM / ct.BENCH[mode][0] / "testbench")
        for path, data in zip(tb.subckts, tb.captured_subckts(), strict=True):
            if blobs.setdefault(path.name, data) != data:
                raise ValueError(f"two different inputs are both named {path.name}")
        benches[mode] = (tb, tb.captured_netlist().decode(), {p.name: digest(blobs[p.name]) for p in tb.subckts})
    for point in c.points():
        ref = refs[point.corner.name]
        post = {"rtrim": ref["code"], **pairs[point.corner.name]}
        for kind, pattern, wait, stimulus in itertools.product(TRAFFIC_KINDS, fe.PATTERNS, fe.WAITS_NS, EMIT_STIMULI):
            mode, pre, short = fe.PATTERNS[pattern], fe.codes(kind, post), SHORT[stimulus]
            tb, source, includes = benches[mode]
            held = {key: ct.walk_settled(mode, point, codes["rtrim"], includes) for key, codes in (("before_a", pre), ("after_a", post))}
            name = f"rule_traffic_{kind}_{pattern}_{short}_w{wait:g}_c{post['rtrim']}_a{post['code100']}_{post['code10']}.spice"
            if name not in blobs:
                before[name] = fe.fragment(source, kind, pattern, wait, post)
                blobs[name] = rule_edges(before[name], stimulus).encode()
            # The earlier bench's ID selects its longer start where DC stepping failed.
            earlier = fe.unit_id(kind, pattern, wait, point.corner_id)
            bench = fe.bench(tb, earlier, pattern, wait, post)
            deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(bench, pdk, point, num_threads=1), bench.measure),
                                            pdk, {str(p): p.name for p in (tb.netlist, *tb.subckts)})
            uid = f"traffic-{kind}-{pattern}-{short}-w{wait:g}_{point.corner_id}"
            meta = {"point": point.as_dict(), "mode": mode, "kind": kind, "pattern": pattern, "wait_ns": wait, "stimulus": stimulus,
                    "from": pre, "codes": post, "timing": fe.schedule(pattern, wait), **held, "source_sha256": source_digest,
                    "words_sha256": ct.WORDS_SHA256, "fragment": name}
            fe.check_deck(earlier, meta, deck.replace(f'"{tb.netlist.name}"', f'"{name}"'), before[name])
            units[uid] = {**meta, **write(stage, uid, deck, included, tb.netlist.name, name, blobs)}
    return stamp, units, blobs


def read_traffic(meta: dict, outputs: dict[str, str]) -> dict:
    m = fe.scalars(meta, outputs[batch.SCALARS])
    return {"m": m, "grade": fe.grade(meta, m)}


# ---------------------------------------------------------------------------
# staging, submission and collection
# ---------------------------------------------------------------------------

PLAN = {"release": release_plan, "scan": scan_plan, "walk": walk_plan, "emit": emit_plan, "traffic": traffic_plan}
READ = {"release": read_release, "scan": read_scan, "walk": read_walk, "emit": read_emit, "traffic": read_traffic}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(stage: Path | None, uid: str, deck: str, included: list[str], old: str, new: str, blobs: dict[str, bytes]) -> dict:
    """Point the relocated deck at its own fragment, write it when staging, and return its receipt keys."""
    if deck.count(f'"{old}"') != 1:
        raise ValueError(f"{uid}: the composed deck no longer includes the bench fragment as expected")
    deck = deck.replace(f'"{old}"', f'"{new}"')
    if stage is not None:
        (stage / f"{uid}.spice").write_text(deck)
    return {"deck_sha256": digest(deck.encode()), "includes": {x: digest(blobs[x]) for x in (new if y == old else y for y in included)}}


def request_path(group: str) -> Path:
    return BUILD / group / "rule.request.json"


def stage(group: str) -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    target = BUILD / group / "stage"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    stamp, units, blobs = PLAN[group](pdk, target)
    if models["pdk_expect"]["stamp_sha256"] != stamp:
        raise ValueError("the staged PDK differs from the reference walk")
    for name, data in blobs.items():
        (target / name).write_bytes(data)
    outputs, _, timeout = LAUNCH[group]
    request = {"backend": "batch", "models": models,
               "decks": [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": outputs, "timeout_s": timeout} for uid in units],
               "options": {"timeout_s": timeout, "max_workers": WORKERS, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    request_path(group).write_text(json.dumps(request, indent=1) + "\n")
    print(f"{len(units)} decks")


def part_dir(group: str, part: str) -> Path:
    """One part's request beside its own outputs and report, over the group's stage."""
    decks = c.read_json(request_path(group))["decks"]
    size = LAUNCH[group][1]
    if not re.fullmatch(r"\d+r*", part) or int(part.rstrip("r")) * size >= len(decks):
        raise SystemExit(f"{group} has parts 0 to {(len(decks) - 1) // size}, each with an r appended for what it did not return")
    here = BUILD / group / f"part-{part}"
    if not here.exists():
        if part.endswith("r"):
            lost = {u["id"] for u in c.read_json(part_dir(group, part[:-1]) / "report.json")["units"] if u["status"] != "pass"}
            mine = [d for d in decks if d["id"] in lost]
        else:
            mine = decks[int(part) * size:(int(part) + 1) * size]
        if not mine:
            raise SystemExit(f"{group} part {part} is empty")
        here.mkdir()
        (here / "stage").symlink_to("../stage")
        request = {**c.read_json(request_path(group)), "decks": mine}
        (here / request_path(group).name).write_text(json.dumps(request, indent=1) + "\n")
    return here


def submit(group: str, part: str) -> int:
    here = part_dir(group, part)
    command = [batch.KLT, "sim", str(here / request_path(group).name), "--backend", "batch", "--wait-for-capacity",
               str(batch.CAPACITY_WAIT_S), "--max-units-per-job", str(LAUNCH[group][1]), "--submit-only", "--format", "json"]
    done = subprocess.run(command, capture_output=True, text=True, cwd=c.REPO, check=False)
    (here / "submit.log").write_text(done.stderr + done.stdout)
    print(f"{group} part {part}: " + (json.loads(done.stdout)["job_id"] if done.returncode == 0 else f"not launched, see {here / 'submit.log'}"))
    return done.returncode


def attach(group: str, part: str, job: str) -> int:
    here = part_dir(group, part)
    return c.attach_followup(here / request_path(group).name, here, job, LAUNCH[group][1])


def metadata(group: str, stamp: str) -> dict:
    def releases(steps_ps, every):
        return {"columns": columns("100"), "steps_ps": list(steps_ps),
                "shapes": {str(code): {name: {str(k): v for k, v in shape.items()} for name, shape in every(code).items()} for code in CODES}}

    own = {"release": releases(STEPS_PS, shapes), "scan": {**releases(SCAN_STEPS_PS, scan_shapes), "seed": SCAN_SEED},
           "walk": {"stimuli": STIMULI}, "emit": {"stimuli": {name: STIMULI[name] for name in EMIT_STIMULI}},
           "traffic": {"stimuli": {name: STIMULI[name] for name in EMIT_STIMULI}, "idle_seed": fe.IDLE_SEED, "idle_ui": fe.IDLE_UI}}[group]
    rule = {"edge_ps": [FAST_PS, SLOW_PS], "skew_ps": SKEW_PS}
    return json.loads(json.dumps({"group": group, "rule": rule, "pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp,
                                  "walk_sha256": tc.SLOT_TIMED_SHA256, **own}))


def read_all(group: str, units: dict, stamp: str) -> dict:
    """Readings of every counted unit, each against its own receipt."""
    found = {}
    for uid, unit in units.items():
        if "rejected" in unit:
            continue
        if issue := c.archived_execution_issue(uid, unit, stamp, LAUNCH[group][0]):
            raise ValueError(f"{uid}: {issue}")
        found[uid] = READ[group](unit, unit["execution"]["outputs"])
    return found


def render(group: str, units: dict, stamp: str, git: dict, note: str) -> str:
    found = read_all(group, units, stamp)
    refused = [f"- `{uid}` — {unit['rejected']}" for uid, unit in units.items() if "rejected" in unit]
    ran = [units[uid]["execution"] for uid in found]
    netlists = sorted({(name, sha) for uid in found for name, sha in units[uid]["includes"].items() if not name.startswith("rule_")})
    L = [f"# {TITLE[group]}", "",
         f"Schematic evidence for DR-0006 R1. No spec row scored. {len(found)} of {len(units)} planned fleet units verified, "
         f"{len(refused)} rejected.", "",
         f"- Git commit `{git['commit'][:12]}`{' (dirty)' if git.get('dirty') else ''}. PDK gf180mcuD, model stamp `{stamp}`.",
         f"- Fleet jobs: {', '.join(sorted({x['job_id'] for x in ran})) or 'none'}.",
         f"- Netlists: {', '.join(f'`{name}` `{sha[:8]}`' for name, sha in netlists) or 'none'}.",
         f"- The rule: each switching bit takes {FAST_PS / 1000:g} to {SLOW_PS / 1000:g} ns rail to rail and never slews faster than the "
         f"{FAST_PS / 1000:g} ns ramp, starts within {SKEW_PS / 1000:g} ns after the commit, in any order.", "", *([note, ""] if note else [])]
    if found:
        L += {"release": release_text, "scan": scan_text, "walk": walk_text, "emit": emit_text, "traffic": traffic_text}[group](units, found)
    return "\n".join([*L, "## Rejected units", "", *(refused or ["None."]), ""])


def collect(group: str, note: str = "") -> None:
    stamp, expected, _ = PLAN[group](c.pinned_pdk(), None)
    if c.followup_stamp(request_path(group)) != stamp:
        raise ValueError("staged worker stamp differs from the reference walk")
    reports = [(here, c.read_json(here / "report.json")) for here in sorted((BUILD / group).glob("part-*")) if (here / "report.json").is_file()]
    if unexpected := {u["id"] for _, found in reports for u in found.get("units") or []} - expected.keys():
        raise ValueError(f"unexpected units {sorted(unexpected)}")
    outputs, units = LAUNCH[group][0], {}
    for uid, meta in expected.items():
        reasons = []
        for here, found in reports:
            try:
                execution = c.execution_evidence(uid, found, here, c.verified_check_outputs(uid, meta, found, stamp, here, outputs))
                unit = {**meta, "execution": execution}
                read_all(group, {uid: unit}, stamp)
                units[uid] = unit
                break
            except (ValueError, KeyError, TypeError, OSError) as exc:
                reasons.append(f"{type(exc).__name__}: {exc}")
        else:
            units[uid] = {**meta, "rejected": "; ".join(reasons) or "no attached part holds this unit"}
    git = report.git_provenance(c.REPO)
    text = render(group, units, stamp, git, note)
    rid, bundle, path = c.reserve_record(git, f"-rule-{group}")
    c.publish_record(bundle, path, text, {**metadata(group, stamp), "record_id": rid, "git": git, "note": note, "units": units})


def recheck(path: Path) -> dict:
    """Rebuild the plan offline, match every receipt and reproduce the Markdown."""
    record = c.read_json(path)
    group, units, commit = record["group"], record["units"], record["git"]["commit"]
    # Rebuild the exact deck covered by each receipt, including the original
    # walk's absolute-error measurement. New walks interpolate signed current.
    if group == "walk" and record["record_id"] == ABSOLUTE_WALK:
        stamp, expected, _ = walk_plan(c.pinned_pdk(), None, legacy_abs=True)
    else:
        stamp, expected, _ = PLAN[group](c.pinned_pdk(), None)
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7]) or path.name != f"{record['record_id']}-rule-{group}.json"):
        raise ValueError("archive ID does not match the recorded revision")
    if units.keys() != expected.keys() or any(record.get(k) != v for k, v in metadata(group, stamp).items()):
        raise ValueError("the recorded plan or PDK differs")
    for uid, meta in expected.items():
        unit = units[uid]
        if json.loads(json.dumps(meta)) != {k: unit.get(k) for k in meta}:
            raise ValueError(f"{uid} differs from plan")
        if unit.keys() - meta.keys() not in ({"execution"}, {"rejected"}) or unit.get("rejected") == "":
            raise ValueError(f"{uid} has ambiguous status")
    if render(group, units, stamp, record["git"], record["note"]) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")
    return record


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def junctions(units: dict, found: dict, settings=sc.SETTINGS) -> list[dict]:
    """One entry per junction of each release that ran at every solver setting."""
    groups = {}
    for uid, rows in found.items():
        unit = units[uid]
        for (shape, ps), m in rows.items():
            groups.setdefault((unit["point"]["corner_id"], unit["mode"], unit["from"], shape), {})[unit["reltol"], ps] = m
    out = []
    for (point, mode, code, shape), runs in groups.items():
        if len(runs) != len(settings):
            continue
        for k, j in sc.JUNCTIONS:
            volts = [runs[s][f"rt{k}_v{j}b_min"] for s in settings]
            out.append({"case": (point, mode, code, shape), "point": point, "mode": sc.NAMES[mode], "code": code, "shape": shape,
                        "junction": f"MNrt{k} {j.upper()}", "volts": volts, "verdict": sc.compare(volts),
                        "amps": [runs[s][f"rt{k}_ib{j}_max"] for s in settings],
                        "secs": [runs[s][f"rt{k}_v{j}b_below_s"] for s in settings]})
    return out


def figures(group: list[dict]) -> list[str]:
    """Count, verdicts, lowest voltage and where, least margin, highest current and longest time below."""
    low = min(group, key=lambda g: min(g["volts"]))
    v = min(low["volts"])
    return [str(len({g["case"] for g in group})), sc.verdicts(group), f"{v:.4f}",
            f"{low['point']}, {low['mode']}, {low['code']}→0, {low['shape']}, {low['junction']}", f"{1e3 * (v - tc.JUNCTION_V):.1f}",
            f"{1e9 * max(max(g['amps']) for g in group):.3f}", f"{1e12 * max(max(g['secs']) for g in group):.0f}"]


FIGURES = ["Releases", "Junctions miss / uncertain / inside", "Lowest (V)", "Lowest at", "Least margin (mV)", "Peak diode current (nA)", "Below −0.30 V (ps)"]


def release_text(units: dict, found: dict) -> list[str]:
    every = junctions(units, found)
    rows = [m for unit in found.values() for m in unit.values()]
    planned = len({(u["point"]["corner_id"], u["mode"], u["from"]) for u in units.values()})
    planned_cases = sum(len(shapes(code)) for code in CODES) * planned // len(CODES)
    L = [f"{planned} transition, point and mode combinations planned at {VDD:g} V. {len({g['case'][:3] for g in every})} were compared, "
         f"in {len({g['case'] for g in every})} of {planned_cases} planned releases and {len(rows)} transients.", "",
         f"Each transient starts settled at the code with the supply up (starting current within {1e6 * SETTLED_BAND:g} ppm of the "
         f"[pairs walk]({sc.PAIRS.name})), commits at {START_PS / 1000:g} ns and ends at {STOP_PS / 1000:g} ns. A release is compared only when both "
         f"relative tolerances ({' and '.join(TOLS)}) and both maximum steps ({' and '.join(map(str, STEPS_PS))} ps) ran. A junction is inside "
         "when the range of its four minima, widened by its own width at each end, lies at or above −0.30 V. Currents are the "
         "model's junction diode currents, positive from bulk, without displacement current.", "", "## Result", ""]
    if not every:
        return [*L, "No release has all four solver settings.", ""]
    L += sc.table(["Set", *FIGURES], [["All releases", *figures(every)], *([f"{code}→0", *figures([g for g in every if g["code"] == code])]
                                                                         for code in CODES if any(g["code"] == code for g in every))])
    L += ["## By stimulus", "",
          "Start times in ns after the commit, low bit / bit 3 / bit 4 (bit 3 / bit 4 on 24→0), on 10 ns edges unless stated. "
          "Slow is 20 ns. Bent edges take half the swing at the 10 ns slew and half at the 20 ns slew. Mixed and bent edges "
          "start at 0/7.5/7.5, and at 0/0 on 24→0.", ""]
    for title, codes in (("24→0", (24,)), ("25→0, 26→0 and 28→0", (25, 26, 28))):
        mine = [g for g in every if g["code"] in codes]
        L += [f"### {title}", "", *sc.table(["Stimulus", *FIGURES],
                                            [[name, *figures([g for g in mine if g["shape"] == name])] for name in dict.fromkeys(g["shape"] for g in mine)])]
    L += ["## By point", "", *sc.table(["PVT", *FIGURES], [[p, *figures([g for g in every if g["point"] == p])] for p in sorted({g["point"] for g in every})])]
    L += ["## Every shunt", "", "D is the drain junction and S the source junction. MNrt(k) S is MNrt(k−1) D, and MNrt0 S is ground.", "",
          *sc.table(["Junction", *FIGURES], [[name, *figures([g for g in every if g["junction"] == name])] for name in dict.fromkeys(g["junction"] for g in every)])]
    terms = [(t, 1, 4) for t in SHUNT_VOLTAGE_LIMITS] + [("ibd", 1e9, 3), ("ibs", 1e9, 3)]
    L += ["Signed extrema, minimum / maximum over every verified transient:", "",
          *sc.table(["Device", *(f"{t.upper()} (V)" for t in SHUNT_VOLTAGE_LIMITS), "ibd (nA)", "ibs (nA)"],
                    [*([f"MNrt{k}", *(" / ".join(sc.number(scale * fn(m[f"rt{k}_{t}_{end}"] for m in rows), d) for fn, end in ((min, "min"), (max, "max")))
                                      for t, scale, d in terms)] for k in BITS),
                     ["Screen", *(f"{lo:g} / {hi:g}" for lo, hi in SHUNT_VOLTAGE_LIMITS.values()), "—", "—"]])]
    outside = sum(m[f"rt{k}_{t}_min"] < lo or m[f"rt{k}_{t}_max"] > hi for m in rows for k in BITS for t, (lo, hi) in SHUNT_VOLTAGE_LIMITS.items())
    L += [f"Terminal extrema outside their screen over all transients: {outside}.", "", "## Solver settings", "",
          "Largest difference for one junction of one release.", "",
          *sc.table(["Quantity", "All four settings", "Tolerance alone", "Step alone"],
                    [[name, *sc.spread(every, field, scale)] for name, field, scale in
                     (("minimum (mV)", "volts", 1e3), ("peak current (nA)", "amps", 1e9), ("time below (ps)", "secs", 1e12))])]
    return L


def scan_text(units: dict, found: dict) -> list[str]:
    every = junctions(units, found, [(tol, ps) for tol in SCAN_TOLS for ps in SCAN_STEPS_PS])
    planned = len({(u["point"]["corner_id"], u["mode"], u["from"]) for u in units.values()})
    L = [f"{planned} transition, point and mode combinations planned at {VDD:g} V. {len({g['case'][:3] for g in every})} ran, "
         f"in {len({g['case'] for g in every})} releases. The stimuli lie inside the rule and off the lattice of the `release` group. "
         f"Each code has its own {SCAN_RANDOM} random releases (seed {SCAN_SEED}). Even ones draw every start from 0 to {SKEW_PS / 1000:g} ns and every half "
         f"swing from {FAST_PS / 2000:g} to {SLOW_PS / 2000:g} ns. Odd ones take the ends of those ranges half of the time.", "",
         f"One solver setting, `reltol` {SCAN_TOLS[0]} and a {SCAN_STEPS_PS[0]} ps maximum step, so no verdict here carries a solver margin. "
         "The `release` group measures that spread.", "", "## Result", ""]
    if not every:
        return [*L, "No release ran.", ""]
    L += sc.table(["Set", *FIGURES], [["All releases", *figures(every)],
                                      *([name, *figures(some)] for name, some in
                                        (("Around the lattice's lowest", [g for g in every if not g["shape"].startswith("random")]),
                                         ("Random", [g for g in every if g["shape"].startswith("random")])) if some),
                                      *([f"{code}→0", *figures([g for g in every if g["code"] == code])] for code in CODES if any(g["code"] == code for g in every))])
    L += ["## By stimulus", "", "Each falling bit as start after the commit + first half swing + second half swing, in ns.", ""]
    for code in CODES:
        mine = [g for g in every if g["code"] == code]
        if mine:
            L += [f"### {code}→0", "", *sc.table(["Stimulus", *(f"Bit {k}" for k in BITS if code >> k & 1), "Releases", "Below −0.30 V", "Lowest (V)", "At"], [
                [name, *(" + ".join(f"{x / 1000:g}" for x in part) for part in shape.values()), len({g["case"] for g in some}),
                 sum(min(g["volts"]) < tc.JUNCTION_V for g in some), f"{min(low['volts']):.4f}", f"{low['point']}, {low['mode']}, {low['junction']}"]
                for name, shape in scan_shapes(code).items() if (some := [g for g in mine if g["shape"] == name])
                for low in [min(some, key=lambda g: min(g["volts"]))]])]
    return L


def walk_text(units: dict, found: dict) -> list[str]:
    L = ["Each walk takes the first commit from reset, then all 992 ordered pairs of codes, one every 5 µs, with the mode held from the "
         "supply ramp. Times run from the commit to the last entry into ±1 % of the settled live current. The last switching bit finishes up to 30 ns "
         "after the commit. Solver settings are the earlier walk's (Gear, default `reltol`, no maximum step), so the junction "
         "minima here carry no solver comparison.", "", "## Settling", ""]
    steps = [(units[uid], i == 0, s) for uid, r in found.items() for i, s in enumerate(r["steps"])]
    body, nodes = [], []
    for name, mode in itertools.product(STIMULI, tc.MODES):
        mine = [x for x in steps if x[0]["stimulus"] == name and x[0]["mode"] == mode]
        for what, first in (("first commit", True), ("recommits", False)):
            some = [x for x in mine if x[1] == first]
            if some:
                u, _, s = max(some, key=lambda x: x[2]["settle_s"])
                body.append([name, sc.NAMES[mode], what, len({x[0]["point"]["corner_id"] for x in some}), len(some), f"{1e6 * s['settle_s']:.4f}",
                             f"{s['from']} to {s['to']}, {u['point']['corner_id']}", f"{1e6 * max(x[2]['after_last_s'] for x in some):.4f}",
                             f"{100 * max(max(x[2]['over'], x[2]['under']) for x in some):.2f}"])
    for name, vdd in itertools.product(STIMULI, sc.SUPPLIES):
        mine = [x for x in steps if x[0]["stimulus"] == name and x[0]["point"]["vdd"] == vdd]
        if mine:
            u, _, s = min(mine, key=lambda x: x[2]["node_min_v"])
            nodes.append([name, f"{vdd:.2f}", len(mine), sum(x[2]["node_min_v"] < tc.JUNCTION_V for x in mine), f"{s['node_min_v']:.4f}",
                          f"{s['from']} to {s['to']}, {u['point']['corner_id']}, {sc.NAMES[u['mode']]}"])
    L += sc.table(["Stimulus", "Mode", "Transitions", "Points", "Timed", "Longest (µs)", "At", "Longest after the last edge ends (µs)",
                   "Largest excursion beyond start and settled value (%)"], body)
    L += ["## Lowest shunt drain or source", "", *sc.table(["Stimulus", "Supply (V)", "Transitions", "Below −0.30 V", "Lowest (V)", "At"], nodes)]
    worst = [(lo, hi, t, min(r["extrema"][f"rt{k}_{t}_min"] for r in found.values() for k in BITS),
              max(r["extrema"][f"rt{k}_{t}_max"] for r in found.values() for k in BITS)) for t, (lo, hi) in SHUNT_VOLTAGE_LIMITS.items()]
    return [*L, "## Shunt terminals over the whole waveforms", "",
            *sc.table(["Terminal", "Minimum (V)", "Maximum (V)", "Screen (V)"], [[t.upper(), f"{a:.4f}", f"{b:.4f}", f"{lo:g} / {hi:g}"] for lo, hi, t, a, b in worst])]


def emit_text(units: dict, found: dict) -> list[str]:
    L = ["The circuit, schedule, readings and screens are `commit_tx_check.py`'s. Only the reference bits' edges differ. The amplitude words "
         "of a first commit still switch at the commit on 1 ps edges. TX enables the stated wait after the commit, and the last reference bit finishes 30 ns "
         "after the commit when bits 0 to 4 all switch. The traffic pattern starts 40 ns after enable.", "",
         "Inhibited: |MDI| at most 10 mV from 20 ns to 1 ns before enable. Ready: the reference 1 ns before enable within 1 % of its late value. Lobes: the first "
         "+ and − data lobes (and the NLP in 10BASE-T) in the row 9 or row 14 window. 100BASE-TX lobes are sampled 20 ns after the measured "
         "±0.5 V entry, 10BASE-T lobes at scheduled times.", "", "## Screens", ""]
    screens, times = [], []
    for kind, mode, stimulus, wait in itertools.product(ct.KINDS, ct.MODES, EMIT_STIMULI, ct.WAITS_NS):
        mine = {uid: r for uid, r in found.items() if (units[uid]["kind"], units[uid]["mode"], units[uid]["stimulus"], units[uid]["wait_ns"])
                == (kind, mode, stimulus, wait)}
        if not mine:
            continue
        grades, ms = [r["grade"] for r in mine.values()], [r["m"] for r in mine.values()]
        margin, where = min((lobe["margin"], units[uid]["point"]["corner_id"]) for uid, r in mine.items() for lobe in r["grade"]["lobes"].values())
        label = [kind, sc.NAMES[mode], stimulus, f"{wait:g}"]
        screens.append([*label, len(mine), *(sum(g[k] for g in grades) for k in ("inhibited", "ready", "first_in_window")),
                        f"{1e6 * max(max(abs(m['dis_pos']), abs(m['dis_neg'])) for m in ms):.3f}", f"{100 * max(m['ready_error'] for m in ms):.3f}",
                        f"{1e3 * margin:.1f} ({where})"])
        ranges = [(min(x), max(x)) for x in ([1e9 * g[k] for g in grades] for k in ("settle_s", "commit_to_emit_s", "enable_to_emit_s"))]
        times.append([*label, *(f"{lo:.1f} to {hi:.1f}" for lo, hi in ranges)])
    L += sc.table(["Transition", "Mode", "Stimulus", "Wait (ns)", "Verified of 81", "Inhibited", "Ready", "First lobes in window", "Largest |MDI| inhibited (µV)",
                   "Worst reference error (%)", "Least lobe margin (mV)"], screens)
    L += ["## Timing", "", "Ranges over the points, in ns.", "",
          *sc.table(["Transition", "Mode", "Stimulus", "Wait (ns)", "Commit to last entry into ±1 %", "Commit to first ±50 mV at the MDI",
                     "Enable to first ±50 mV"], times)]
    bad = [f"- `{uid}`: reference error {100 * r['m']['ready_error']:.3f} %, lobe margins "
           + ", ".join(f"{name} {1e3 * lobe['margin']:.1f} mV" for name, lobe in r["grade"]["lobes"].items())
           for uid, r in found.items() if not all(r["grade"][k] for k in ("inhibited", "ready", "first_in_window"))]
    return [*L, "## Units that miss a screen", "", *(bad or ["None."]), ""]


def traffic_text(units: dict, found: dict) -> list[str]:
    first = fe.LOBES["mlt3"]
    L = ["This corrects the `emit` group, whose bench drives a hand-picked MLT-3 pattern or Manchester data, samples 10BASE-T from the "
         "schedule and stops its reference reading 1 ns before enable. The circuit, schedule, readings and screens here are "
         "`first_emission_check.py`'s (#155). Only the reference bits' edges differ from its `first` and `recommit` commits. The amplitude words still "
         "switch at the commit on 1 ps edges. Waits count from the commit, and the last reference bit finishes 30 ns after it when bits 0 to 4 "
         "all switch. During the wait the inputs request a link pulse and data. The first driven edge follows enable by 40 ns.", "",
         f"`mlt3` is {fe.IDLE_UI} UIs of scrambled IDLE from seed `{fe.IDLE_SEED:#05x}`, whose first holds of three UIs start {first['first_n'].start:g} ns "
         f"(negative) and {first['first_p'].start:g} ns (positive) into it. `link` is two 100 ns link pulses 62.5 µs apart.", "",
         "Inhibited: |MDI| at most 10 mV from 20 ns into the run to the start of enable. Ready: the reference stays within 1 % of its late value from the start of enable on. "
         "On time: the first ±50 mV crossing lies between the first driven edge and its half-step crossing, with nothing above 50 mV between enable and the pattern. "
         "In window: both graded lobes, sampled from their own entry at the MDI, lie in the row 9 or row 14 window. Held (100BASE-TX): every scheduled "
         "±0.5 V crossing through the late holds follows its own edge.", "", "## Screens", ""]
    screens, times, lobes = [], [], []
    for kind, pattern, stimulus, wait in itertools.product(TRAFFIC_KINDS, fe.PATTERNS, EMIT_STIMULI, fe.WAITS_NS):
        key = (kind, pattern, stimulus, wait)
        planned = [uid for uid, u in units.items() if (u["kind"], u["pattern"], u["stimulus"], u["wait_ns"]) == key]
        mine = {uid: found[uid] for uid in planned if uid in found}
        if not mine:
            continue
        label, grades, ms = [kind, pattern, stimulus, f"{wait:g}"], [r["grade"] for r in mine.values()], [r["m"] for r in mine.values()]
        screens.append([*label, len(planned), len(mine), *(sum(g[k] for g in grades) for k in fe.SCREENS),
                        sum(g["held"] for g in grades) if "held" in fe.screens(pattern) else "—",
                        sum(all(g[k] for k in fe.screens(pattern)) for g in grades)])
        late = max(mine, key=lambda uid: mine[uid]["grade"]["settle_s"])
        slowest = 1e9 * mine[late]["grade"]["settle_s"]
        times.append([*label, f"{1e6 * max(max(m['dis_max'], -m['dis_min']) for m in ms):.3f}", f"{slowest:.1f} ({units[late]['point']['corner_id']})",
                      f"{wait - slowest:.1f}", f"{100 * max(g['ready_error'] for g in grades):.4f}",
                      *(fe.span([g[k] for g in grades], 1e9, 1) for k in ("commit_to_emit_s", "enable_to_emit_s"))])
        for name in fe.GRADED[pattern]:
            low = min(mine, key=lambda uid: mine[uid]["grade"]["margins"][name])
            lobes.append([*label, name, fe.span([m[name] for m in ms], 1, 4),
                          f"{1e3 * mine[low]['grade']['margins'][name]:.1f} ({units[low]['point']['corner_id']})"])
    head = ["Commit", "First emission", "Stimulus", "Wait (ns)"]
    L += sc.table([*head, "Planned", "Verified", "Inhibited", "Ready", "On time", "In window", "Held", "All"], screens)
    L += ["## Inhibition and timing", "", *sc.table([*head, "Largest inhibited MDI magnitude (µV)", "Slowest last entry into ±1 % (ns)", "Least settling margin (ns)",
                                                     "Worst reference error at enable (%)", "Commit to first ±50 mV (ns)", "Enable to first ±50 mV (ns)"], times)]
    L += ["## Graded lobes", "", *sc.table([*head, "Lobe", "MDI (V)", "Least margin (mV)"], lobes)]
    bad = [f"- `{uid}`: " + ", ".join(k for k in fe.screens(units[uid]["pattern"]) if not r["grade"][k]) + f" not met. Reference error {100 * r['grade']['ready_error']:.3f} %, "
           "lobe margins " + ", ".join(f"{name} {1e3 * margin:.1f} mV" for name, margin in r["grade"]["margins"].items())
           for uid, r in found.items() if not all(r["grade"][k] for k in fe.screens(units[uid]["pattern"]))]
    return [*L, "## Units that miss a screen", "", *(bad or ["None."]), ""]


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "recheck" and len(args) == 1:
        recheck(Path(args[0]))
    elif not args or args[0] not in GROUPS:
        sys.exit(__doc__)
    elif command == "stage" and len(args) == 1:
        stage(args[0])
    elif command == "submit" and len(args) == 2:
        sys.exit(submit(args[0], args[1]))
    elif command == "attach" and len(args) == 3:
        sys.exit(attach(args[0], args[1], args[2]))
    elif command == "collect" and (len(args) == 1 or len(args) == 3 and args[1] == "--note"):
        collect(args[0], *args[2:])
    elif command == "local" and len(args) == 2:
        sys.exit(batch.run_local(request_path(args[0]), args[1], cwd=c.REPO, drop_pdk_match=True))
    else:
        sys.exit(__doc__)
