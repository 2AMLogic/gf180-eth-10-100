#!/usr/bin/env python3
"""Direct releases of the five reference shunts with the start-up bench loads (#155).

    python3 sim/bias-gen/shunt_check.py stage
    python3 sim/bias-gen/shunt_check.py submit [--resume]
    python3 sim/bias-gen/shunt_check.py collect
    python3 sim/bias-gen/shunt_check.py recheck <record.json>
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
from pathlib import Path

import campaign as c
import transition_check as tc
from harness import batch, report, runner, testbench
from measure.reference_trim import RT_BITS, SHUNT_VOLTAGE_LIMITS

BUILD = c.BUILD / "shunts"
REQUEST = "shunts.request.json"
TABLE = "shunts.txt"
PAIRS = c.RECORDS / f"{tc.SLOT_TIMED_RECORD}-transitions.json"
CODES = (24, 25, 26, 28)
TOLS = ("1e-3", "1e-5")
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


def analyses(mode: str, code: int) -> list[str]:
    """One row per fresh operating point and release. No resampling."""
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
    lines += ["reset", "foreach step " + " ".join(f"{ps}p" for ps in STEPS_PS),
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


def plan(pdk, stage: Path | None = None) -> tuple[str, dict]:
    raw = PAIRS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != tc.SLOT_TIMED_SHA256:
        raise ValueError("the reference walk archive changed")
    pairs = json.loads(raw)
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
            variant = dataclasses.replace(tb, params=params, analyses=analyses(mode, code), measure={}, checks={})
            for tol in TOLS:
                bench = dataclasses.replace(variant, options=[*tb.options, f"reltol={tol}"])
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
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": [TABLE], "timeout_s": 600} for uid in units]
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


def results(units: dict, stamp: str) -> str:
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
        "", ("For each junction, expand the range of minima across all four solver settings by its width "
        "at each end. An interval wholly below −0.30 V is a miss. One wholly at or above is inside. "
        "The rest are uncertain. This sensitivity check gives no error guarantee or qualification "
        "of junction current or duration. Only sampled edges are covered."),
        "", (f"Junction comparisons with all settings — {counts['inside']} inside, {counts['miss']} misses, "
        f"{counts['uncertain']} uncertain. Missing settings leave that comparison open."), "",
        *lines, "", "## Crossings with incomplete comparisons", "", *(partial or ["None observed."]),
        "", "## Other voltage excursions", "", *(others or ["None observed."]),
        "", "## Missing or rejected units", "", *(rejected or ["None."]), ""])


def metadata(stamp: str) -> dict:
    return {"pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "source_sha256": tc.SLOT_TIMED_SHA256,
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
        try:
            data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, [TABLE])
            execution = c.execution_evidence(uid, found, BUILD, data)
            verified(uid, meta, execution, stamp)
            units[uid] = {**meta, "execution": execution}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            units[uid] = {**meta, "rejected": f"{type(exc).__name__}: {exc}"}
    git = report.git_provenance(c.REPO)
    text = results(units, stamp)
    rid, bundle, path = c.reserve_record(git, "-shunts")
    c.publish_record(bundle, path, text, {**metadata(stamp), "record_id": rid, "git": git, "units": units})


def recheck(path: Path) -> None:
    """Run at the recording revision, with the pinned PDK configuration but no host PDK."""
    record = c.read_json(path)
    stamp, expected = plan(c.pinned_pdk())
    units = record["units"]
    commit = record["git"]["commit"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or not report.RECORD_ID_RE.fullmatch(record["record_id"])
            or not record["record_id"].endswith("-" + commit[:7])):
        raise ValueError("archive ID does not match the recorded revision")
    if units.keys() != expected.keys() or any(record[key] != value for key, value in metadata(stamp).items()):
        raise ValueError("the recorded plan or PDK differs")
    for uid, meta in expected.items():
        unit = units[uid]
        if any(unit.get(k) != v for k, v in meta.items()):
            raise ValueError(f"{uid} differs from plan")
        if "rejected" in unit and ("execution" in unit or not unit["rejected"]):
            raise ValueError(f"{uid} has ambiguous status")
    if results(units, stamp) != path.with_suffix(".md").read_text():
        raise ValueError("archive does not reproduce the filed results")
    print(f"{path}: plan, counted executions and report rechecked")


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
    else:
        sys.exit(__doc__)
