#!/usr/bin/env python3
"""The 0 -> 31 reference recommit in 10BASE-T over M81 (issue #155).

The start-up bench recommits selected -> 31 -> 0 in 10BASE-T and 0 -> 31 in
100BASE-TX only. This check is that bench, cut at 800 us, with one more step in
10BASE-T: 0 -> 31 at 700 us. It records the settling time of iref10 (last entry
into +/-1 % of its value at 799 us), the excursion, and the signed extrema of
every trim-shunt terminal over the whole waveform. It measures the reference
current only, not the MDI. The initial commit uses the verified calibration
sweeps in 20270101-002943-56f239b.json, independent of local rcodes exports.

  python3 sim/bias-gen/recommit10_check.py stage
  python3 sim/bias-gen/recommit10_check.py submit [--resume]
  python3 sim/bias-gen/recommit10_check.py collect
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import campaign as c
from harness import batch, report, runner
from harness import pdk as pdk_mod
from harness import testbench as tb_mod
from measure.reference_trim import SHUNT_VOLTAGE_LIMITS, RT_BITS

SOURCE = c.RECORDS / "20270101-002943-56f239b.json"
BUILD = c.BUILD / "recommit10"
STAGE = BUILD / "stage"
EXPERIMENT = "bias-gen-startup"
FRAGMENT = "bias_gen_startup.spice"
MINE = "bias_gen_recommit10.spice"
STEP_US, END_US = 700, 800
EXTREMA = [f"rt{k}_{term}_{b}" for k in range(RT_BITS) for term in SHUNT_VOLTAGE_LIMITS for b in ("min", "max")]
SCALAR_NAMES = ["rf", "rc", "rp", "rn", "vp", "transient_end"]


def fragment(text: str) -> str:
    """Each rtrim source stops after its 600 us step to 0 and steps to 31 at 700 us."""
    out, count = re.subn(r"(?m)^(Vrt\d rt\d 0 PWL\(.* 600\.000001u 0) .*\)$",
                         rf"\1 {STEP_US}u 0 {STEP_US}.000001u {{vdd_val}})", text)
    if count != RT_BITS:
        raise SystemExit("the start-up fragment's reference-code sources are not as expected")
    return out


def bench(tb):
    keep = [a for a in tb.analyses if re.match(r"(meas tran \S+ \S+ rt\d_|let rt\d_)", a)]
    analyses = ["set measdgt=9", f"tran 0.1u {END_US}u", "let c = i(vi10)",
                f"meas tran rf find i(vi10) at={END_US - 1}u",
                f"let o = (time lt {STEP_US}u) + (time ge {STEP_US}u)*(abs(c-rf)-0.01*rf)",
                f"meas tran rc when o=0 cross=last from=0 to={END_US - 1}u",
                f"meas tran rp max c from={STEP_US}u to={END_US - 1}u",
                f"meas tran rn min c from={STEP_US}u to={END_US - 1}u",
                f"meas tran vp max v(xb.vfb) from={STEP_US}u to={END_US - 1}u", *keep]
    measure = {n: f"tran1.{n}" for n in (*SCALAR_NAMES[:-1], *EXTREMA)}
    measure["transient_end"] = "vecmax(time)"
    return dataclasses.replace(tb, analyses=analyses, measure=measure, checks={})


def calibration(stamp: str) -> tuple[str, dict]:
    """Recompute each nominal code and check the cited fleet sweep and model set."""
    raw = SOURCE.read_bytes()
    record = json.loads(raw)
    if record["record_id"] != SOURCE.stem:
        raise SystemExit(f"{SOURCE}: calibration record ID mismatch")
    units = record["units"]
    refs = c.verified_references(units)
    for corner in c.resolve_corners(["m81"]):
        point = c.PvtPoint(corner, *c.TYP[1:])
        op = units.get(f"bias-gen-op_{point.corner_id}", {})
        ref = refs.get(corner.name)
        grade = {}
        c.grade_reference_sweep(grade, op.get("measurements", {}))
        if (not ref or ref["source"] != point.corner_id or op.get("point") != point.as_dict()
                or ref["pdk_stamp"] != stamp or set(ref["inputs"]) != set(c.REFERENCE_NETLISTS)
                or grade.get("rtrim_sweep") != op.get("rtrim_sweep")):
            raise SystemExit(f"{SOURCE}: no matching verified calibration for {corner.name}")
    return hashlib.sha256(raw).hexdigest(), refs


def check_calibration(uid: str, meta: dict, digest: str, refs: dict) -> None:
    """Bind the first commit in the actual deck to the source of the shunt measurement."""
    ref = refs[meta["point"]["corner"]]
    deck = (STAGE / f"{uid}.spice").read_text()
    if (meta.get("source_sha256") != digest or meta.get("source_unit") != f"bias-gen-op_{ref['source']}"
            or meta["params"]["rtrim"] != ref["code"]
            or re.findall(r"(?im)^\.param rtrim=(.*)$", deck) != [str(ref["code"])]
            or any(meta["includes"].get(Path(name).name) != sha for name, sha in ref["inputs"].items())):
        raise ValueError(f"{uid} does not match the calibration in {SOURCE.name}")


def stage() -> None:
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(c.SIM))
    models = batch.request_models(pdk)
    digest, refs = calibration(models["pdk_expect"]["stamp_sha256"])
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    tb = tb_mod.load(c.SIM / EXPERIMENT / "testbench")
    files = {}
    for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
        (STAGE / path.name).write_bytes(data)
        files[str(path)] = path.name
    (STAGE / MINE).write_text(fragment((STAGE / FRAGMENT).read_text()))
    variant = bench(tb)
    units, decks = {}, []
    for point in c.points():
        name = f"recommit10_{point.corner_id}"
        ref = refs[point.corner.name]
        params = {"rtrim": ref["code"]}
        deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(
            dataclasses.replace(variant, params={**variant.params, **params}), pdk, point, num_threads=1),
            variant.measure), pdk, files)
        if deck.count(f'"{FRAGMENT}"') != 1:
            raise SystemExit("the composed deck no longer includes the bench fragment as expected")
        (STAGE / f"{name}.spice").write_text(deck.replace(f'"{FRAGMENT}"', f'"{MINE}"'))
        included = [MINE if x == FRAGMENT else x for x in included]
        units[name] = {"point": point.as_dict(), "params": params,
                       "source_sha256": digest, "source_unit": f"bias-gen-op_{ref['source']}",
                       "deck_sha256": c.file_sha256(STAGE / f"{name}.spice"),
                       "includes": {x: c.file_sha256(STAGE / x) for x in included}}
        check_calibration(name, units[name], digest, refs)
        decks.append({"id": name, "deck": f"stage/{name}.spice", "outputs": ["scalars.txt"], "timeout_s": 600})
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": 600, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / "recommit10.request.json").write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print(f"{len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / "recommit10.request.json", c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", "81", *(["--resume"] if resume else [])), append=True)
    return code


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The scalars of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, [batch.SCALARS])
    m = runner.parse_measurements(data[batch.SCALARS].decode(errors="replace"))
    if why_not := c.incomplete(m, [*SCALAR_NAMES, *EXTREMA]):
        raise ValueError(why_not)
    if m["transient_end"] < END_US * 1e-6 - 1e-12:
        raise ValueError("transient stopped short")
    return m


def misses(m: dict) -> list[str]:
    return [f"{n} = {m[n]:+.7f} V" for n in EXTREMA
            for lo, hi in [SHUNT_VOLTAGE_LIMITS[n.split("_")[1]]] if not lo <= m[n] <= hi]


def collect() -> int:
    found = c.read_json(BUILD / "report.json")
    units = json.loads((BUILD / "units.json").read_text())
    stamp = c.read_json(BUILD / "recommit10.request.json")["models"]["pdk_expect"]["stamp_sha256"]
    digest, refs = calibration(stamp)
    for uid, meta in units.items():
        try:
            check_calibration(uid, meta, digest, refs)
            meta.update(status="pass", measurements=read_unit(uid, meta, found, stamp))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            meta.update(status=f"rejected: {type(exc).__name__}: {exc}", measurements={})
    git = report.git_provenance(c.REPO)
    record_id, bundle, md = c.reserve_record(git, "-recommit10")
    good = {u: v for u, v in units.items() if v["status"] == "pass"}
    inputs = next(iter(units.values()))["includes"]
    remote = (found.get("environment") or {}).get("remote") or {}
    lines = [
        f"# Bias generator -- 0 to 31 recommit in 10BASE-T ({record_id})", "",
        "- **Issue**: #155. **Evidence class**: schematic; reference current and shunt terminals only, not the MDI; scores no spec row.",
        f"- Git commit `{git['commit'][:12]}` ({'dirty' if git['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK/model stamp `{stamp[:16]}`.",
        "- **Inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) + ".",
        "- **Fleet jobs**: " + ", ".join(str(s.get("job_id")) for s in remote.get("shards") or [remote]) + ".",
        f"- **Units**: {len(good)} of {len(units)} verified.",
        f"- The initial reference codes come from [`{SOURCE.name}`]({SOURCE.name}) (SHA-256 `{digest}`).", ""]
    rejected = [f"- {u}: {v['status']}" for u, v in units.items() if u not in good]
    if good:
        tt = good.get("recommit10_tt_27c_3.30v")
        def row(name, f):
            vals = sorted((f(v["measurements"]), u.removeprefix("recommit10_")) for u, v in good.items())
            nominal = f"{f(tt['measurements']):.4g}" if tt else "n/a"
            return f"| {name} | {vals[0][0]:.4g} ({vals[0][1]}) | {nominal} | {vals[-1][0]:.4g} ({vals[-1][1]}) |"
        lines += ["| quantity (from the 700 us step) | min (point) | tt / 27 C / 3.30 V | max (point) |", "|---|---|---|---|",
                  row("settle into +/-1 %, us", lambda m: 1e6 * m["rc"] - STEP_US),
                  row("settled iref10, mA", lambda m: 1e3 * m["rf"]),
                  row("iref10 maximum, mA", lambda m: 1e3 * m["rp"]),
                  row("iref10 minimum, mA", lambda m: 1e3 * m["rn"]),
                  row("vfb maximum, V", lambda m: m["vp"]), "",
                  "## Shunt terminal extrema (DR-0001 D10), V", "",
                  "Whole waveform: ramp, commit, speed switch and the three 10BASE-T recommits.", "",
                  "| shunt | " + " | ".join(t.upper() for t in SHUNT_VOLTAGE_LIMITS) + " |",
                  "|---|" + "---|" * len(SHUNT_VOLTAGE_LIMITS)]
        for k in range(RT_BITS):
            lines.append(f"| MNrt{k} | " + " | ".join(
                f"{min(v['measurements'][f'rt{k}_{t}_min'] for v in good.values()):+.4f} / "
                f"{max(v['measurements'][f'rt{k}_{t}_max'] for v in good.values()):+.4f}" for t in SHUNT_VOLTAGE_LIMITS) + " |")
        bad = [f"- {u}: {', '.join(x)}" for u, v in good.items() if (x := misses(v["measurements"]))]
        lines += ["", f"Within the screen: {len(good) - len(bad)} of {len(good)} verified points.", *bad]
    if rejected:
        lines += ["", "## Not verified", "", *rejected]
    c.publish_record(bundle, md, "\n".join(lines) + "\n",
                     {"record_id": record_id, "git": git, "source_record": SOURCE.name,
                      "source_sha256": digest, "stamp_sha256": stamp, "units": units})
    return 0


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "stage":
        stage()
    elif command == "submit":
        sys.exit(submit("--resume" in sys.argv))
    elif command == "collect":
        sys.exit(collect())
    else:
        sys.exit(__doc__)
