#!/usr/bin/env python3
"""Direct releases of the five reference shunts with the start-up bench loads (#155).

    python3 sim/bias-gen/shunt_check.py stage
    python3 sim/bias-gen/shunt_check.py submit [--resume]
    python3 sim/bias-gen/shunt_check.py collect
    python3 sim/bias-gen/shunt_check.py recheck <record.json>
    python3 sim/bias-gen/shunt_check.py summary <record.json>
    python3 sim/bias-gen/shunt_check.py local <unit-id>

One unit holds the speed, starting code, PVT and reltol fixed. Each transient
starts at the DC operating point with the supply up, as in replay_shunt.py.
Compare the starting current with the same code in the verified pairs walk.
The code is a stress stimulus, not a replacement for the calibration.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import campaign as c
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS, SHUNT_VOLTAGE_LIMITS

BUILD = c.BUILD / "shunts-settled"
REQUEST = "shunts.request.json"
TABLE = "shunts.txt"
PAIRS = c.RECORDS / f"{tc.SLOT_TIMED_RECORD}-transitions.json"
CODES = (24, 25, 26, 28)
TOLS = ("1e-3", "1e-5")
#: At 1e-5 ngspice's DC stepping fails at many points and it substitutes the end of a 10 us transient op,
#: which has not settled. Those units start each transient from a 500 us transient op without the DC
#: attempts. The command sets the circuit's own options, so it follows `reset`.
SETTLED = {"1e-5": ["optran 0 0 0 100n 500u 0"]}
#: The first launch, every transient from DC. Its default-tolerance units are this plan's, deck for deck.
FIRST = c.RECORDS / "20270101-145416-acefc9d-shunts.json"
FIRST_SHA256 = "5b173c95060c474e82d24a93af3bcd87d5e4e59cf7f171e5905fef1d574794b5"
STEPS_PS = (40, 10)
START_PS, STOP_PS = 10000, 40000
BITS = range(RT_BITS)


def releases(code: int) -> dict[str, tuple[int, dict[int, int]]]:
    """Return the edge length and actual start delay of each falling bit in ps."""
    bits = [k for k in BITS if code >> k & 1]
    schedules = {"fast": (1, [0] * len(bits)), "1ns": (1000, [0] * len(bits)), "10ns": (10000, [0] * len(bits))}
    if code == 24:  # Only bits 3 and 4 are high.
        schedules.update(bit3_first=(1, [0, 10000]), bit4_first=(1, [10000, 0]))
    else:
        # Keep 3 and 4 together or 500 ps apart. Reverse the entire order.
        schedules.update(pair_first=(1, [10000, 0, 0]), pair_last=(1, [0, 10000, 10000]),
                         uneven_first=(1, [10000, 500, 0]), uneven_last=(1, [0, 9500, 10000]))
    return {label: (edge, dict(zip(bits, delays, strict=True))) for label, (edge, delays) in schedules.items()}


def fragment(source: str, mode: str, code: int) -> str:
    lines = {"Vbvdd": "Vbvdd bvdd 0 {vdd_val}", "Vm": "Vm mode10 0 " + ("0" if mode == "100" else "{vdd_val}")}
    for k in BITS:
        wave = f"PWL(0 {{vdd_val}} {{at{k}}} {{vdd_val}} {{at{k}+edge}} 0)" if code >> k & 1 else "0"
        lines[f"Vrt{k}"] = f"Vrt{k} rt{k} 0 {wave}"
    for name, line in lines.items():
        source, count = re.subn(rf"(?m)^{name} .*$", line, source)
        if count != 1:
            raise ValueError(f"expected one {name} in the start-up fragment")
    return "\n".join(line for line in source.splitlines() if not line.startswith("*")) + "\n"


def measurements(mode: str) -> dict[str, str]:
    """All scalar expressions run on the saved transient vectors, before setscale."""
    data = {"tmax_s": "vecmax(dt)", "pre_a": f"{tc.LIVE[mode]}[0]"}
    for k in BITS:
        data[f"rt{k}_area"] = f"vecmax(integ(v(rt{k})))"
        d, g = f"v(xb.rt{k})", f"v(xb.rg{k})"
        s = f"v(xb.rt{k-1})" if k else "(0*time)"
        terms = {"vgs": f"{g}-{s}", "vgd": f"{g}-{d}", "vgb": g, "vds": f"{d}-{s}", "vdb": d, "vsb": s}
        for j in ("d", "s"):
            current = f"@m.xb.xmnrt{k}.m0[ib{j}]"
            terms[f"ib{j}"] = current
            data[f"rt{k}_ib{j}_samples"] = f"length({current})-length(time)"
            data[f"rt{k}_v{j}b_below_s"] = f"below{k if j == 'd' else k-1}" if j == "d" or k else "0"
        for term, expr in terms.items():
            for fn in ("min", "max"):
                data[f"rt{k}_{term}_{fn}"] = f"vec{fn}({expr})"
        data[f"rt{k}_end"] = f"{d}[lastpt]"
    return data


def analyses(mode: str, code: int, start: list[str] = ()) -> list[str]:
    """One row per fresh operating point and release. No resampling. ``start`` precedes each transient."""
    saved = [tc.LIVE[mode]]
    for k in BITS:
        saved += [f"v(rt{k})", f"v(xb.rt{k})", f"v(xb.rg{k})", f"@m.xb.xmnrt{k}.m0[ibd]", f"@m.xb.xmnrt{k}.m0[ibs]"]
    lines = ["set wr_singlescale", "set appendwrite", "set noinit", "foreach shape " + " ".join(map(str, range(len(releases(code)))))]
    for i, (edge, delays) in enumerate(releases(code).values()):
        lines += [f"if $shape = {i}", f"alterparam edge = {edge}p"]
        lines += [f"alterparam at{k} = {START_PS + delay}p" for k, delay in delays.items()]
        lines += ["end"]
    # reset clears saves. Without an explicit save ngspice can return just
    # the final device current, even though the voltages are full vectors.
    lines += ["reset", "foreach step " + " ".join(f"{ps}p" for ps in STEPS_PS), *start,
              "save " + " ".join(saved), f"tran 40p {STOP_PS}p 0 $step",
              "let stop = vecmax(time)", "let lastpt = length(time)-1", "let dt = time[1,lastpt]-time[0,lastpt-1]"]
    for k in BITS:
        # Piecewise-linear time below the limit, including disjoint dips.
        # On a crossing, the negative endpoint's magnitude divided by the
        # sum of magnitudes is the fraction below. A flat zero contributes 0.
        lines += [f"let margin = v(xb.rt{k}) - ({tc.JUNCTION_V})",
                  "let a = margin[0,lastpt-1]", "let b = margin[1,lastpt]",
                  "let frac = ((a lt 0)*abs(a)+(b lt 0)*abs(b))/(abs(a)+abs(b)+1e-30)",
                  f"let below{k} = mean(dt*frac)*lastpt"]
    measures = measurements(mode)
    lines += [f"let q{i} = {expr}" for i, expr in enumerate(measures.values())]
    lines += ["setscale stop", f"wrdata {TABLE} " + " ".join(f"q{i}" for i in range(len(measures))),
              "destroy $curplot", "end", "end"]
    return lines


def baseline(point, mode: str, pairs: dict, inputs: dict) -> dict[int, float]:
    """Current after arrival at each stress code in the checksum-pinned fleet walk."""
    uid = tc.unit_id("pairs", mode, point.corner_id)
    unit = pairs["units"][uid]
    if (unit["status"] != "pass" or unit["point"] != point.as_dict()
            or any(unit["includes"].get(name) != sha for name, sha in inputs.items())
            or c.archived_execution_issue(uid, unit, pairs["stamp_sha256"], tc.OUTPUTS)):
        raise ValueError(f"{uid} does not match the direct-step circuit")
    walk = tc.pair_steps(unit["params"]["rtrim"])
    rows = tc.table(unit["execution"]["outputs"][tc.TABLE], len(walk))
    return {s.code: row["settled_a"] for s, row in zip(walk, rows, strict=True) if s.code in CODES}


def pairs_archive() -> dict:
    raw = PAIRS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != tc.SLOT_TIMED_SHA256:
        raise ValueError("the reference walk archive changed")
    return json.loads(raw)


def first_launch() -> dict:
    raw = FIRST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIRST_SHA256:
        raise ValueError("the first launch's archive changed")
    return json.loads(raw)


def with_first(units: dict) -> dict:
    """The first launch's default-tolerance units, then this launch's."""
    return {**{uid: unit for uid, unit in first_launch()["units"].items() if unit["reltol"] not in SETTLED}, **units}


def plan(pdk, stage: Path | None = None, start: dict = SETTLED) -> tuple[str, dict]:
    """Every unit of both tolerances. An empty ``start`` gives the first launch's decks."""
    pairs = pairs_archive()
    tb = testbench.load(c.SIM / tc.EXPERIMENT / "testbench")
    files = {str(p): p.name for p in (tb.netlist, *tb.subckts)}
    includes = {}
    for path, blob in zip(tb.subckts, tb.captured_subckts(), strict=True):
        includes[path.name] = hashlib.sha256(blob).hexdigest()
        if stage:
            (stage / path.name).write_bytes(blob)
    units = {}
    for mode in tc.MODES:
        currents = {p.corner_id: baseline(p, mode, pairs, includes) for p in c.points()}
        for code in CODES:
            name = f"release_{mode}_{code}.spice"
            blob = fragment(tb.captured_netlist().decode(), mode, code).encode()
            if stage:
                (stage / name).write_bytes(blob)
            hashes = {**includes, name: hashlib.sha256(blob).hexdigest()}
            params = {"rtrim": code, "edge": "1p", **{f"at{k}": f"{START_PS}p" for k in BITS}}
            for tol in TOLS:
                bench = dataclasses.replace(tb, params=params, analyses=analyses(mode, code, start.get(tol, [])),
                                            measure={}, checks={}, options=[*tb.options, f"reltol={tol}"])
                for point in c.points():
                    uid = f"shunt-{mode}-{code}-{tol}_{point.corner_id}"
                    deck, included = batch.relocate(runner.compose_deck(bench, pdk, point, num_threads=1), pdk, files)
                    if set(included) != {*includes, tc.FRAGMENT}:
                        raise ValueError("unexpected start-up includes")
                    deck = deck.replace(f'"{tc.FRAGMENT}"', f'"{name}"')
                    if stage:
                        (stage / f"{uid}.spice").write_text(deck)
                    units[uid] = {"point": point.as_dict(), "mode": mode, "from": code, "reltol": tol,
                                  "baseline_a": currents[point.corner_id][code], "includes": hashes,
                                  "deck_sha256": hashlib.sha256(deck.encode()).hexdigest()}
    return pairs["stamp_sha256"], units


def stage():
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    target = BUILD / "stage"
    target.mkdir(parents=True, exist_ok=True)
    stamp, units = plan(pdk, target)
    if models["pdk_expect"]["stamp_sha256"] != stamp:
        raise ValueError("the staged PDK differs from the reference walk")
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": [TABLE], "timeout_s": 600}
             for uid, meta in units.items() if meta["reltol"] in SETTLED]
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": 600, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / REQUEST).write_text(json.dumps(request, indent=1) + "\n")
    print(f"{len(decks)} decks")


def parse(meta: dict, text: str) -> dict:
    """Reject partial tables, unsaved currents, wrong edges and dead operating points."""
    columns = ["end_s", *measurements(meta["mode"])]
    lines = text.splitlines()
    shapes = releases(meta["from"])
    cases = [(name, ps) for name in shapes for ps in STEPS_PS]
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} transients, found {len(lines)}")
    rows = {}
    for line, (name, ps) in zip(lines, cases, strict=True):
        m = dict(zip(columns, map(float, line.split()), strict=True))
        if not all(map(math.isfinite, m.values())):
            raise ValueError("non-finite scalar")
        if abs(m["end_s"] * 1e12 - STOP_PS) > 0.001 or abs(m["tmax_s"] * 1e12 - ps) > 0.001:
            raise ValueError("wrong transient end or maximum timestep")
        if abs(m["pre_a"] / meta["baseline_a"] - 1) > tc.BAND:
            raise ValueError("DC pre-step current differs from settled walk by more than 1%")
        edge, delays = shapes[name]
        for k in BITS:
            # For a falling PWL the area divided by VDD is the midpoint time.
            expected = START_PS + delays[k] + edge / 2 if k in delays else 0
            if abs(m[f"rt{k}_area"] * 1e12 / meta["point"]["vdd"] - expected) > 0.01:
                raise ValueError(f"wrong bit {k} release in {name}")
            if m[f"rt{k}_end"] <= tc.JUNCTION_V:
                raise ValueError("excursion still present at the end of the observation window")
            for term in (*SHUNT_VOLTAGE_LIMITS, "ibd", "ibs"):
                if m[f"rt{k}_{term}_min"] > m[f"rt{k}_{term}_max"]:
                    raise ValueError(f"inverted rt{k} {term} extrema")
            for j in ("d", "s"):
                if m[f"rt{k}_ib{j}_samples"] != 0:
                    raise ValueError(f"missing rt{k} ib{j} samples")
                duration = m[f"rt{k}_v{j}b_below_s"]
                if not 0 <= duration <= m["end_s"] or (duration > 0) != (m[f"rt{k}_v{j}b_min"] < tc.JUNCTION_V):
                    raise ValueError(f"inconsistent rt{k} v{j}b excursion duration")
        rows[name, ps] = m
    return rows


def verified(uid: str, meta: dict, execution: dict, stamp: str) -> dict:
    if issue := c.archived_execution_issue(uid, {**meta, "execution": execution}, stamp, [TABLE]):
        raise ValueError(issue)
    return parse(meta, execution["outputs"][TABLE])


def compare(values: list[float]) -> str:
    """Expand both ends of the observed interval by its width before screening."""
    lo, hi = min(values), max(values)
    if hi + (hi - lo) < tc.JUNCTION_V:
        return "miss"
    if lo - (hi - lo) >= tc.JUNCTION_V:
        return "inside"
    return "uncertain"


def results(units: dict, stamp: str, settled: bool = False) -> str:
    """Compare corresponding junctions only where both reltols and both steps ran."""
    lines = ["| PVT | Mode | Release | Shape | Junction | Result | Min range (V) | Peak I range (nA) | Time below (ps) |",
             "|---|---|---|---|---|---|---|---|---|"]
    groups = {}
    rejected, others, partial = [], [], []
    counts = {"inside": 0, "miss": 0, "uncertain": 0}
    for uid, unit in units.items():
        if "rejected" in unit:
            rejected.append(f"- {uid} — {unit['rejected']}")
            continue
        rows = verified(uid, unit, unit["execution"], stamp)
        for (shape, ps), m in rows.items():
            key = (unit["point"]["corner_id"], unit["mode"], unit["from"], shape)
            groups.setdefault(key, {})[unit["reltol"], ps] = m
            for k in BITS:
                for term, (lo, hi) in SHUNT_VOLTAGE_LIMITS.items():
                    field = f"rt{k}_{term}"
                    if (term not in ("vdb", "vsb") and m[field + "_min"] < lo) or m[field + "_max"] > hi:
                        others.append(f"- {uid}, {shape}, {ps} ps, {field} outside [{lo}, {hi}] V")
    for (point, mode, code, shape), settings in sorted(groups.items()):
        complete = len(settings) == len(TOLS) * len(STEPS_PS)
        for k in BITS:
            for j in ("d", "s"):
                field = f"rt{k}_v{j}b"
                volts = [m[field + "_min"] for m in settings.values()]
                if not complete:
                    if min(volts) < tc.JUNCTION_V:
                        partial.append(f"- {point}, {mode}, {code}→0, {shape}, {field} reached {min(volts):.7g} V")
                    continue
                verdict = compare(volts)
                counts[verdict] += 1
                if verdict == "inside":
                    continue
                currents = [m[f"rt{k}_ib{j}_max"] * 1e9 for m in settings.values()]
                durations = [m[field + "_below_s"] * 1e12 for m in settings.values()]
                cells = [f"{min(v):.7g} to {max(v):.7g}" for v in (volts, currents, durations)]
                lines.append(f"| {point} | {mode} | {code}→0 | {shape} | {field} | {verdict} | " + " | ".join(cells) + " |")
    return "\n".join([
        "# Direct shunt releases (#155)", "", ("Schematic only. No spec row scored. "
        f"{len(units) - len(rejected)} of {len(units)} planned fleet units verified on gf180mcuD `{stamp}`."),
        "", ("The companion JSON retains the receipts and full signed extrema, currents and times in `shunts.txt` "
        "in the order of `columns`. Per starting code the row order is given by `stimuli`, 40 then 10 ps per release. "
        "The supply is already up. DC live current must agree within 1% with the corresponding "
        f"[pairs walk]({PAIRS.name}). Each release starts at 10 ns and observation ends at 40 ns."),
        *(["", (f"The {TOLS[0]} units are the [first launch]({FIRST.with_suffix('.md').name})'s, verified again here from "
           f"its archive (SHA-256 `{FIRST_SHA256}`). Each of their transients starts at its DC operating point. "
           f"At {TOLS[1]} that launch lost units to a DC start that did not converge. The {TOLS[1]} units here are a "
           f"second launch of the same decks with `{SETTLED[TOLS[1]][0]}` before each transient, so each starts from "
           "the end of a 500 us transient operating point with no DC attempt. Only they are in the companion JSON.")]
          if settled else []),
        "", ("For each junction, expand the range of minima across all four solver settings by its width "
        "at each end. An interval wholly below −0.30 V is a miss. One wholly at or above is inside. "
        "The rest are uncertain. This sensitivity check gives no error guarantee or qualification "
        "of junction current or duration. Only sampled edges are covered."),
        "", (f"Junction comparisons with all settings — {counts['inside']} inside, {counts['miss']} misses, "
        f"{counts['uncertain']} uncertain. Missing settings leave that comparison open."), "",
        *lines, "", "## Crossings with incomplete comparisons", "", *(partial or ["None observed."]),
        "", "## Other voltage excursions", "", *(others or ["None observed."]),
        "", "## Missing or rejected units", "", *(rejected or ["None."]), ""])


def metadata(stamp: str, settled: bool = False) -> dict:
    return {**({"first_launch": {"record": FIRST.stem, "sha256": FIRST_SHA256}} if settled else {}),
            "pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "source_sha256": tc.SLOT_TIMED_SHA256,
            "columns": ["end_s", *measurements("100")],
            "steps_ps": list(STEPS_PS),
            "stimuli": {str(code): [{"shape": shape, "edge_ps": edge,
                                     "delay_ps": {str(k): v for k, v in delays.items()}}
                                    for shape, (edge, delays) in releases(code).items()] for code in CODES}}


def collect() -> None:
    stamp, expected = plan(c.pinned_pdk())
    if c.followup_stamp(BUILD / REQUEST) != stamp:
        raise ValueError("staged worker stamp differs from the reference walk")
    found = c.read_json(BUILD / "report.json")
    if not found.get("units"):
        raise ValueError("no fleet report with unit results")
    unexpected = {u["id"] for u in found.get("units", [])} - expected.keys()
    if unexpected:
        raise ValueError(f"unexpected units {sorted(unexpected)}")
    units = {}
    for uid, meta in expected.items():
        if meta["reltol"] not in SETTLED:
            continue  # From the first launch's archive.
        try:
            data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, [TABLE])
            execution = c.execution_evidence(uid, found, BUILD, data)
            verified(uid, meta, execution, stamp)
            units[uid] = {**meta, "execution": execution}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            units[uid] = {**meta, "rejected": f"{type(exc).__name__}: {exc}"}
    git = report.git_provenance(c.REPO)
    text = results(with_first(units), stamp, True)
    rid, bundle, path = c.reserve_record(git, "-shunts")
    c.publish_record(bundle, path, text, {**metadata(stamp, True), "record_id": rid, "git": git, "units": units})


def recheck(path: Path) -> None:
    """Run at the recording revision, with the pinned PDK configuration but no host PDK."""
    record = c.read_json(path)
    settled = "first_launch" in record
    stamp, expected = plan(c.pinned_pdk(), start=SETTLED if settled else {})
    if settled and any(unit.get("reltol") not in SETTLED for unit in record["units"].values()):
        raise ValueError("the second launch's archive holds a unit it did not run")
    units = with_first(record["units"]) if settled else record["units"]
    commit = record["git"]["commit"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7])):
        raise ValueError("archive ID does not match the recorded revision")
    if units.keys() != expected.keys() or any(record.get(key) != value for key, value in metadata(stamp, settled).items()):
        raise ValueError("the recorded plan or PDK differs")
    for uid, meta in expected.items():
        unit = units[uid]
        if any(unit.get(k) != v for k, v in meta.items()):
            raise ValueError(f"{uid} differs from plan")
        if "rejected" in unit and ("execution" in unit or not unit["rejected"]):
            raise ValueError(f"{uid} has ambiguous status")
    if results(units, stamp, settled) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")


SETTINGS = [(tol, ps) for tol in TOLS for ps in STEPS_PS]
JUNCTIONS = [(k, j) for k in BITS for j in ("d", "s")]
SUPPLIES = (3.63, 3.30, 2.97)
NAMES = {"100": "100BASE-TX", "10": "10BASE-T"}


def comparisons(units: dict, stamp: str) -> tuple[list[dict], list[dict]]:
    """Every verified transient, and one entry per junction of each release with all four settings."""
    rows, groups = [], {}
    for uid, unit in units.items():
        if "rejected" in unit:
            continue
        for (shape, ps), m in verified(uid, unit, unit["execution"], stamp).items():
            rows.append(m)
            key = (unit["point"]["corner_id"], unit["mode"], unit["from"], shape)
            groups.setdefault(key, {"vdd": unit["point"]["vdd"], "temp": unit["point"]["temp_c"]})[unit["reltol"], ps] = m
    found = []
    for (point, mode, code, shape), group in sorted(groups.items()):
        if not all(setting in group for setting in SETTINGS):
            continue
        for k, j in JUNCTIONS:
            field = f"rt{k}_v{j}b"
            volts = [group[s][field + "_min"] for s in SETTINGS]
            found.append({"point": point, "vdd": group["vdd"], "temp": group["temp"], "mode": NAMES[mode],
                          "release": f"{code}→0", "shape": shape,
                          "case": (point, mode, code, shape), "junction": f"MNrt{k} {j.upper()}", "volts": volts,
                          "amps": [group[s][f"rt{k}_ib{j}_max"] for s in SETTINGS],
                          "secs": [group[s][field + "_below_s"] for s in SETTINGS], "verdict": compare(volts)})
    return rows, found


def tally(found: list[dict], key: str = "case") -> str:
    """Distinct keys with a confirmed miss, with an uncertain junction and no miss, and in all."""
    every = {c[key] for c in found}
    miss = {c[key] for c in found if c["verdict"] == "miss"}
    unsure = {c[key] for c in found if c["verdict"] == "uncertain"} - miss
    return f"{len(miss)} / {len(unsure)} / {len(every)}"


def verdicts(found: list[dict]) -> str:
    return " / ".join(str(sum(c["verdict"] == v for c in found)) for v in ("miss", "uncertain", "inside"))


def number(value: float, digits: int) -> str:
    text = f"{value:.{digits}f}"
    return text.lstrip("-") if float(text) == 0 else text


def worst(found: list[dict], *names: str) -> list[str]:
    """Lowest junction voltage and where, then the highest peak diode current and longest time below the screen."""
    low = min(found, key=lambda c: min(c["volts"]))
    return [number(min(low["volts"]), 4), ", ".join(low[name] for name in names) if min(low["volts"]) < 0 else "—",
            number(1e9 * max(max(c["amps"]) for c in found), 2), number(1e12 * max(max(c["secs"]) for c in found), 0)]


def stimulus(code: int, shape: str) -> str:
    edge, delays = releases(code)[shape]
    return (f"{edge} ps" if edge < 1000 else f"{edge // 1000} ns") + " edges, " + ", ".join(
        f"bit {k} at {delay / 1000:g}" for k, delay in delays.items()) + " ns"


def spread(found: list[dict], field: str, scale: float) -> list[str]:
    """Largest difference over all four settings, from reltol alone and from the maximum step alone."""
    index = {setting: i for i, setting in enumerate(SETTINGS)}
    total = max(max(c[field]) - min(c[field]) for c in found)
    tol = max(abs(c[field][index[TOLS[0], ps]] - c[field][index[TOLS[1], ps]]) for c in found for ps in STEPS_PS)
    step = max(abs(c[field][index[t, STEPS_PS[0]]] - c[field][index[t, STEPS_PS[1]]]) for c in found for t in TOLS)
    return [f"{scale * value:.4g}" for value in (total, tol, step)]


def table(head: list[str], body: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(map(str, line)) + " |" for line in body), ""]


def walk_minima() -> dict[tuple[str, str, int], float]:
    """Lowest shunt drain or source voltage of each release to 0 in the checksum-pinned simultaneous walk."""
    pairs, found = pairs_archive()["units"], {}
    for mode in tc.MODES:
        for point in c.points():
            unit = pairs[tc.unit_id("pairs", mode, point.corner_id)]
            walk = tc.pair_steps(unit["params"]["rtrim"])
            rows = tc.table(unit["execution"]["outputs"][tc.TABLE], len(walk))
            for before, after, row in zip(walk[:-1], walk[1:], rows[1:], strict=True):
                if before.code in CODES and after.code == 0:
                    found[point.corner_id, mode, before.code] = row["node_min_v"]
    return found


def start_check(units: dict, stamp: str) -> list[str]:
    """The first launch's tighter-tolerance units, each transient from DC, against this launch's."""
    first = {uid: unit for uid, unit in first_launch()["units"].items() if unit["reltol"] in SETTLED}
    refused = [unit for unit in first.values() if "rejected" in unit]

    def share(temp: float, vdd: float) -> str:
        here = [unit for unit in first.values() if (unit["point"]["temp_c"], unit["point"]["vdd"]) == (temp, vdd)]
        return f"{sum('rejected' in unit for unit in here)} of {len(here)}"

    L = ["### Transient-op start against the DC start", "",
         (f"The [first launch]({FIRST.with_suffix('.md').name}) ran the {TOLS[1]} units from DC. It rejected "
          f"{len(refused)} of {len(first)}, counted below by temperature and supply out of the units planned there. "
          "Reasons: " + "; ".join(f"{why} ({n})" for why, n in sorted(Counter(u["rejected"] for u in refused).items())) + "."), ""]
    L += table(["Temperature (°C)", *(f"{vdd:.2f} V" for vdd in SUPPLIES)],
               [[f"{temp:g}", *(share(temp, vdd) for vdd in SUPPLIES)]
                for temp in sorted({unit["point"]["temp_c"] for unit in first.values()})])
    pairs = []  # One transient from each start, with the walk's settled current.
    both = 0
    for uid, unit in first.items():
        if "execution" in unit and "execution" in units.get(uid, {}):
            both += 1
            settled = verified(uid, units[uid], units[uid]["execution"], stamp)
            pairs += [(dc, settled[key], unit["baseline_a"]) for key, dc in verified(uid, unit, unit["execution"], stamp).items()]
    if not pairs:
        return [*L, "No unit verified from both starts.", ""]

    def off(dc: dict, base: float) -> float:
        return abs(dc["pre_a"] / base - 1)

    close = [pair for pair in pairs if off(pair[0], pair[2]) <= 1e-5]

    def most(scale: float, *endings: str) -> list[str]:
        names = [name for name in pairs[0][0] if name.endswith(endings)]
        return [f"{scale * max(abs(dc[name] - op[name]) for dc, op, _ in some for name in names):.4g}" if some else "—"
                for some in (pairs, close)]

    split = sum((dc[f"rt{k}_v{j}b_min"] < tc.JUNCTION_V) != (op[f"rt{k}_v{j}b_min"] < tc.JUNCTION_V)
                for dc, op, _ in pairs for k, j in JUNCTIONS)
    L += [(f"Both starts verified at {both} units, {len(pairs)} transients. Largest difference for one transient, over all "
           f"of them and over the {len(close)} whose DC start is within 10 ppm of the walk's settled current:"), ""]
    L += table(["Quantity", "All", "DC start within 10 ppm"],
               [["Starting live current from DC against the walk's settled current (ppm)",
                 *(f"{1e6 * max(off(dc, base) for dc, _, base in some):.4g}" if some else "—" for some in (pairs, close))],
                ["Starting live current from the transient op against the walk's settled current (ppm)",
                 *(f"{1e6 * max(off(op, base) for _, op, base in some):.4g}" if some else "—" for some in (pairs, close))],
                ["Junction minimum between the starts, any drain or source (µV)", *most(1e6, "_vdb_min", "_vsb_min")],
                ["Peak model diode current between the starts (nA)", *most(1e9, "_ibd_max", "_ibs_max")],
                ["Time below the screen between the starts (ps)", *most(1e12, "b_below_s")]])
    L += [f"Junction minima on opposite sides of the screen between the two starts: {split}.", ""]
    return L


def summary(record: dict) -> str:
    """Tables by supply, release shape, transition, PVT point and device from a collected record."""
    settled, stamp = "first_launch" in record, record["stamp_sha256"]
    units = with_first(record["units"]) if settled else record["units"]
    rows, found = comparisons(units, stamp)
    if not found:
        raise ValueError("no release has all four solver settings")
    ran = [u for u in units.values() if "execution" in u]
    times = [u["execution"]["receipt"]["result"]["duration_s"] for u in ran]
    L = [f"## Generated tables for `{record['record_id']}-shunts`", "",
         ("`python3 sim/bias-gen/shunt_check.py summary <record.json>` prints this section from the record's "
          "receipts and output tables. A release is one starting code, stimulus, mode and PVT point. It is compared "
          f"only when both relative tolerances ({' and '.join(TOLS)}) and both maximum steps "
          f"({' and '.join(map(str, STEPS_PS))} ps) ran. A junction is a miss when the range of its four minima, "
          f"widened by its own width at each end, lies wholly below {tc.JUNCTION_V:g} V, inside when wholly at or "
          "above it, and uncertain otherwise. A voltage is the lowest of the four minima, a current the highest of "
          "the four peak model diode currents and a time the longest of the four totals below the screen."), "",
         "### Coverage", ""]
    L += table(["Supply (V)", "Units planned", "Units verified", "Releases compared", "Junctions miss / uncertain / inside"],
               [[f"{vdd:.2f}", sum(u["point"]["vdd"] == vdd for u in units.values()), sum(u["point"]["vdd"] == vdd for u in ran),
                 len({c["case"] for c in found if c["vdd"] == vdd}), verdicts([c for c in found if c["vdd"] == vdd])]
                for vdd in SUPPLIES])
    L += [(f"Fleet jobs with verified units: {len({u['execution']['job_id'] for u in ran})}. Verified transients: {len(rows)}. "
           f"A unit took {min(times):.0f} to {max(times):.0f} s on its worker."), "",
          "### Release shape by supply", "",
          "Releases with a confirmed miss / with an uncertain junction and no miss / compared, then the lowest junction voltage.", ""]
    body = []
    for shape in dict.fromkeys(shape for code in CODES for shape in releases(code)):
        line = [shape]
        for vdd in SUPPLIES:
            mine = [c for c in found if c["vdd"] == vdd and c["shape"] == shape]
            line += [tally(mine), number(min(min(c["volts"]) for c in mine), 4)] if mine else ["—", "—"]
        body.append(line)
    L += table(["Shape", *(f"{vdd:.2f} V {what}" for vdd in SUPPLIES for what in ("releases", "lowest (V)"))], body)
    for vdd in SUPPLIES:
        here = [c for c in found if c["vdd"] == vdd]
        if not here:
            continue
        L += [f"### Transitions at {vdd:.2f} V", "", "Points are PVT points with a confirmed miss / uncertain and no miss / compared.", ""]
        body = []
        for code in CODES:
            for shape in releases(code):
                mine = [c for c in here if c["case"][2:] == (code, shape)]
                cells = [*(tally([c for c in mine if c["mode"] == mode], "point") for mode in NAMES.values()),
                         *worst(mine, "point", "mode", "junction")] if mine else ["—"] * 6
                body.append([f"{code}→0", shape, stimulus(code, shape), *cells])
        L += table(["Release", "Shape", "Stimulus", *(f"Points, {mode}" for mode in NAMES.values()),
                    "Lowest (V)", "Lowest at", "Peak (nA)", "Below (ps)"], body)
        L += [f"### PVT points at {vdd:.2f} V", ""]
        L += table(["PVT", "Releases miss / uncertain / compared", "Lowest (V)", "Lowest at", "Peak (nA)", "Below (ps)"],
                   [[point, tally(mine), *worst(mine, "mode", "release", "shape", "junction")]
                    for point in sorted({c["point"] for c in here}) for mine in [[c for c in here if c["point"] == point]]])
        L += [f"### Temperature at {vdd:.2f} V", "", "Points are PVT points with a confirmed miss / uncertain and no miss / compared.", ""]
        L += table(["Temperature (°C)", "Points", "Junctions miss / uncertain / inside", "Lowest (V)", "Lowest at", "Peak (nA)", "Below (ps)"],
                   [[f"{temp:g}", tally(mine, "point"), verdicts(mine), *worst(mine, "point", "mode", "release", "shape", "junction")]
                    for temp in sorted({c["temp"] for c in here}) for mine in [[c for c in here if c["temp"] == temp]]])
    L += ["### Against the simultaneous walk", "",
          (f"The [pairs walk]({PAIRS.name}) took each release with all bits on a 1 ps edge at the default relative "
           "tolerance with no maximum step. Its points are those where a shunt drain or source went below the screen. "
           "The `fast` release here is the same edge from a settled start with the supply up. Its points are written "
           "miss / uncertain / inside / not compared."), ""]
    walk, body = walk_minima(), []
    for code in CODES:
        for mode in tc.MODES:
            flagged = {point for (point, m, k), volts in walk.items() if (m, k) == (mode, code) and volts < tc.JUNCTION_V}
            direct = {}
            for entry in found:
                if entry["case"][1:] == (mode, code, "fast"):
                    direct.setdefault(entry["point"], set()).add(entry["verdict"])
            grade = {point: next(v for v in ("miss", "uncertain", "inside") if v in seen) for point, seen in direct.items()}
            split = [sum(grade.get(point, "not compared") == v for point in flagged) for v in ("miss", "uncertain", "inside", "not compared")]
            lows = [min(entry["volts"]) for entry in found if entry["case"][1:] == (mode, code, "fast")]
            body.append([f"{code}→0", NAMES[mode], len(flagged), number(min(v for (_, m, k), v in walk.items() if (m, k) == (mode, code)), 4),
                         " / ".join(map(str, split)), sum(v == "miss" for point, v in grade.items() if point not in flagged),
                         number(min(lows), 4) if lows else "—"])
    L += table(["Release", "Mode", "Walk points below", "Walk lowest (V)", "Those points here", "Other points with a miss here",
                "Lowest here (V)"], body)
    if settled:
        L += start_check(record["units"], stamp)
    L += ["### Devices", "", "All supplies. D is the drain junction and S the source junction. MNrt(k) S is MNrt(k−1) D, and MNrt0 S is ground.", ""]
    L += table(["Junction", "Miss / uncertain / inside", "Lowest (V)", "Lowest at", "Peak (nA)", "Below (ps)"],
               [[name, verdicts(mine), *worst(mine, "point", "mode", "release", "shape")]
                for name in dict.fromkeys(c["junction"] for c in found) for mine in [[c for c in found if c["junction"] == name]]])
    modes = {}
    for entry in found:
        point, mode, code, shape = entry["case"]
        modes.setdefault((point, code, shape, entry["junction"]), {})[mode] = min(entry["volts"])
    gaps = [max(both.values()) - min(both.values()) for both in modes.values() if len(both) == len(NAMES)]
    if gaps:
        L += [(f"Largest difference between the two modes in one junction's lowest voltage, same point, release and shape: "
               f"{1e3 * max(gaps):.4g} mV over {len(gaps)} junctions."), ""]
    L += ["### Signed terminal extrema", "",
          f"Minimum / maximum over all {len(rows)} verified transients, including releases without all four settings.", ""]
    terms = [(term, 1, 4) for term in SHUNT_VOLTAGE_LIMITS] + [("ibd", 1e9, 2), ("ibs", 1e9, 2)]
    body = [[f"MNrt{k}", *(" / ".join(number(scale * fn(m[f"rt{k}_{term}_{end}"] for m in rows), digits)
                                      for fn, end in ((min, "min"), (max, "max"))) for term, scale, digits in terms)] for k in BITS]
    body.append(["Screen", *(f"{lo:g} / {hi:g}" for lo, hi in SHUNT_VOLTAGE_LIMITS.values()), "—", "—"])
    L += table(["Device", *(f"{term.upper()} (V)" for term in SHUNT_VOLTAGE_LIMITS), "ibd (nA)", "ibs (nA)"], body)
    L += ["### Solver settings", "",
          ("Largest difference for one junction of one release: over all four settings, between the two relative "
           "tolerances at the same maximum step, and between the two maximum steps at the same tolerance. "
           f"Near the screen means a lowest minimum within 20 mV of {tc.JUNCTION_V:g} V."), ""]
    near = [c for c in found if abs(min(c["volts"]) - tc.JUNCTION_V) <= 0.02]
    L += table(["Set", "Junctions", "Quantity", "All four", "Tolerance alone", "Step alone"],
               [[label, len(cs), name, *(spread(cs, field, scale) if cs else ["—"] * 3)]
                for label, cs in (("All compared junctions", found), ("Near the screen", near))
                for name, field, scale in (("minimum (mV)", "volts", 1e3), ("peak current (nA)", "amps", 1e9), ("time below (ps)", "secs", 1e12))])
    split = sum(min(c["volts"]) < tc.JUNCTION_V <= max(c["volts"]) for c in found)
    L += [(f"Compared junctions with minima on both sides of the screen among the four settings: {split}. "
           f"Uncertain after widening: {sum(c['verdict'] == 'uncertain' for c in found)}."), ""]
    return "\n".join(L)


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and args in ([], ["--resume"]):
        code, _ = batch.run_fleet(
            BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
            transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
            job_flags=("--max-units-per-job", "54", "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS), *args), append=True)
        sys.exit(code)
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    elif command == "collect" and not args:
        collect()
    elif command == "recheck" and len(args) == 1:
        recheck(Path(args[0]))
    elif command == "summary" and len(args) == 1:
        print(summary(c.read_json(Path(args[0]))), end="")
    else:
        sys.exit(__doc__)
