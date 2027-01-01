#!/usr/bin/env python3
"""Independent check of the ambiguous forced-``vfb`` points (issue #155).

The equilibrium bench forces ``vfb`` and counts sign changes of the forcing
current with the pinned bandgap supplying ``vref``. At some points the DC sweep
reports solver stepping failures and counts more than one. This check takes
those points from a campaign record and runs each twice on the fleet:

  bg    the bench's circuit, also writing ``v(vref)`` at every sweep sample
  held  the same circuit with ``vref`` driven by an ideal source at the value
        the record's operating point reports for that PVT point

``held`` counts the generator loop's equilibria alone. It says nothing about
whether the bandgap has a second operating state.

  python3 sim/bias-gen/eq_check.py stage
  python3 sim/bias-gen/eq_check.py submit [--resume]
  python3 sim/bias-gen/eq_check.py attach <job-id>
  python3 sim/bias-gen/eq_check.py collect [--note TEXT]
  python3 sim/bias-gen/eq_check.py recheck <record.json>

``attach`` collects a job the fleet already ran for this stage, launching
nothing. ``collect`` keeps each counted unit's receipt and output text in the
record, and ``recheck`` repeats the receipt match and the crossing count from a
committed record alone.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import shutil
import sys
from pathlib import Path

import campaign as c
from harness import batch, report, runner
from harness import testbench as tb_mod

SOURCE = c.RECORDS / "20270101-002943-56f239b.json"
BUILD = c.BUILD / "eqcheck"
STAGE = BUILD / "stage"
EXPERIMENT = "bias-gen-eq"
OUTPUTS = ["eq.txt", batch.SCALARS]
MAX_UNITS = 24
FRAGMENT = "bias_gen_eq.spice"
HELD = "bias_gen_eq_held.spice"
BANDGAP_LINE = "Xbg bvdd 0 vref bandgap_top"
#: A sample is off-nominal when the swept bandgap's vref is this far from the
#: operating point's.
VREF_TOL_V = 0.01
# The two wrdata vectors share the bench's dc Vf 0 2.0 0.005 grid.
VFB_STEP_V = 0.005
VFB_SAMPLES = 401


def comparison_plan(stamp: str) -> tuple[str, dict]:
    """Derive both sweeps from one verified operating point, at stage and again at collection."""
    digest, units = c.followup_source(SOURCE, stamp)
    points = {p.corner_id: p.as_dict() for p in c.points()}
    plan = {}
    for uid, eq in units.items():
        if eq["experiment"] != EXPERIMENT or len(eq.get("equilibria_v", [])) == 1:
            continue
        pid = eq["point"]["corner_id"]
        op_uid = f"bias-gen-op_{pid}"
        op = units.get(op_uid, {})
        vref = op.get("measurements", {}).get("vref_m100")
        inputs = op.get("bias_dc_inputs") or {}
        if uid != f"{EXPERIMENT}_{pid}" or pid not in points or "equilibria_v" not in eq:
            raise SystemExit(f"{SOURCE}: invalid equilibrium sweep {uid}")
        if op.get("experiment") != "bias-gen-op" or type(vref) not in (float, int) or not math.isfinite(vref):
            raise SystemExit(f"{SOURCE}: missing or invalid vref_m100 for {op_uid}")
        if set(inputs) != set(c.BIAS_DC_NETLISTS) or not all(inputs.values()):
            raise SystemExit(f"{SOURCE}: incomplete DC netlists for {op_uid}")
        for name, unit in ((op_uid, op), (uid, eq)):
            if not c.pinned(unit) or unit["pdk_stamp"] != stamp or unit.get("point") != points[pid]:
                raise SystemExit(f"{SOURCE}: unverified PVT or worker model for {name}")
            if unit.get("bias_dc_inputs") != inputs or unit.get("reference_inputs") != c.reference_inputs(inputs):
                raise SystemExit(f"{SOURCE}: inconsistent DC netlists for {name}")
        # The OP measures the bandgap at reset. Retain the original equilibrium
        # sweep's applied trim for both follow-ups.
        for variant in ("bg", "held"):
            params = {**eq["params"], **({"vref_val": vref} if variant == "held" else {})}
            plan[f"eq-{variant}_{pid}"] = {
                "variant": variant, "source_sha256": digest, "source_unit": uid, "op_unit": op_uid,
                "point": points[pid], "params": params, "vref_v": vref, "bias_dc_inputs": inputs,
                "source_equilibria_v": eq["equilibria_v"]}
    return digest, plan


def check_deck(uid: str, meta: dict) -> None:
    """Match the staged circuit, loads and actual settings to the source comparison."""
    deck = (STAGE / f"{uid}.spice").read_text()
    held = meta["variant"] == "held"
    fragment = HELD if held else FRAGMENT
    if (any(meta["includes"].get(Path(name).name) != sha for name, sha in meta["bias_dc_inputs"].items())
            or fragment not in meta["includes"] or f'.include "{fragment}"' not in deck.splitlines()
            or re.findall(r"(?im)^\.param rtrim=(.*)$", deck) != [str(meta["params"]["rtrim"])]
            or re.findall(r"(?im)^\.param vref_val=(.*)$", deck) != ([str(meta["vref_v"])] if held else [])):
        raise ValueError(f"{uid} deck does not match the operating point and sweep in {SOURCE.name}")


def held_fragment(text: str) -> str:
    if text.count(BANDGAP_LINE) != 1:
        raise SystemExit("the bench fragment no longer instantiates the bandgap as expected")
    return text.replace(BANDGAP_LINE, "Vref vref 0 {vref_val}")


def crossing_evidence(rows: list[tuple], indices: list[int] | range) -> tuple[list[float], list[dict]]:
    """Interpolate only between adjacent samples. Retain sign changes across holes as brackets."""
    crossings, gaps = [], []
    for left, right in zip(indices, indices[1:]):
        x0, i0 = rows[left][:2]
        x1, i1 = rows[right][:2]
        if (i0 > 0) == (i1 > 0):
            continue
        if right == left + 1:
            crossings.append(x1 - i1 * (x1 - x0) / (i1 - i0))
        else:
            gaps.append({"from_v": x0, "to_v": x1, "excluded_samples": right - left - 1})
    return crossings, gaps


def sweep_evidence(trace: str, nominal_vref: float) -> dict:
    """Check every coordinate and both vectors before interpreting the forcing current."""
    rows = [tuple(map(float, line.split())) for line in trace.splitlines() if line.strip()]
    if len(rows) != VFB_SAMPLES or not math.isfinite(nominal_vref):
        raise ValueError("expected a finite operating-point vref and 401 sweep samples")
    nominal, off = [], []
    for index, row in enumerate(rows):
        expected = index * VFB_STEP_V
        if (len(row) != 4 or not all(math.isfinite(x) for x in row)
                or any(abs(row[col] - expected) > 1e-9 for col in (0, 2))):
            raise ValueError(f"expected two finite wrdata vectors at vfb={expected:g} V")
        vfb, current, _, vref = row
        if abs(vref - nominal_vref) > VREF_TOL_V:
            off.append({"vfb_v": vfb, "vref_v": vref, "i_vf_a": current})
        else:
            nominal.append(index)
    all_crossings, _ = crossing_evidence(rows, range(len(rows)))
    observed, gaps = crossing_evidence(rows, nominal)
    return {"samples": len(rows), "equilibria_v": all_crossings, "equilibria_vref_nominal_v": observed,
            "vref_gap_brackets": gaps, "vref_off": off}


def stage() -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    _, units = comparison_plan(models["pdk_expect"]["stamp_sha256"])
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    tb = tb_mod.load(c.SIM / EXPERIMENT / "testbench")
    files = {}
    for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
        (STAGE / path.name).write_bytes(data)
        files[str(path)] = path.name
    (STAGE / HELD).write_text(held_fragment((STAGE / FRAGMENT).read_text()))
    points = {p.corner_id: p for p in c.points()}
    decks = []
    for uid, meta in units.items():
        point = points[meta["point"]["corner_id"]]
        bench = dataclasses.replace(tb, params={**tb.params, **meta["params"]})
        deck, included = batch.relocate(
            batch.with_scalars(runner.compose_deck(bench, pdk, point, num_threads=1), bench.measure), pdk, files)
        if deck.count("wrdata eq.txt i(vf)") != 1:
            raise SystemExit("the composed deck no longer writes eq.txt as expected")
        deck = deck.replace("wrdata eq.txt i(vf)", "wrdata eq.txt i(vf) v(vref)")
        if meta["variant"] == "held":
            if deck.count(f'"{FRAGMENT}"') != 1:
                raise SystemExit("the composed deck no longer includes the bench fragment as expected")
            deck = deck.replace(f'"{FRAGMENT}"', f'"{HELD}"')
            included = [HELD if x == FRAGMENT else x for x in included]
        path = STAGE / f"{uid}.spice"
        path.write_text(deck)
        meta.update(deck_sha256=c.file_sha256(path), includes={x: c.file_sha256(STAGE / x) for x in included})
        check_deck(uid, meta)
        decks.append({"id": uid, "deck": f"stage/{uid}.spice", "outputs": ["scalars.txt", "eq.txt"], "timeout_s": 600})
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": 600, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / "eq.request.json").write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print(f"{len(units) // 2} points, {len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / "eq.request.json", c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), *(["--resume"] if resume else [])), append=True)
    return code


def attach(job: str) -> int:
    return c.attach_followup(BUILD / "eq.request.json", BUILD, job, MAX_UNITS)


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The sweep of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    evidence = sweep_evidence(data["eq.txt"].decode(), meta["vref_v"])
    if meta["variant"] == "held" and evidence["vref_off"]:
        raise ValueError(f"held vref off nominal at {len(evidence['vref_off'])} samples")
    # ngspice can put all stepping diagnostics on stderr. Both streams are
    # needed to distinguish a measured zero from an unknown count.
    try:
        failures = sum((BUILD / "out" / uid / name).read_bytes().count(b"stepping failed")
                       for name in ("stdout.bin", "stderr.bin"))
    except OSError:
        failures = None
    return {**evidence, "stepping_failures": failures, "execution": c.execution_evidence(uid, found, BUILD, data)}


def recheck(path: Path) -> list[str]:
    """Problems with a committed record's counted units, from its archived receipts and traces alone."""
    record = json.loads(path.read_text())
    problems = []
    for uid, unit in record["units"].items():
        if unit.get("status") != "pass":
            continue
        issue = c.archived_execution_issue(uid, unit, record.get("stamp_sha256"), OUTPUTS)
        if not issue:
            try:
                again = sweep_evidence(unit["execution"]["outputs"]["eq.txt"], unit["vref_v"])
                if any(unit[key] != value for key, value in again.items()):
                    issue = "the archived trace does not give the recorded crossings"
                elif unit["variant"] == "held" and again["vref_off"]:
                    issue = "held vref off nominal"
            except (ValueError, KeyError, TypeError) as exc:
                issue = f"{type(exc).__name__}: {exc}"
        if issue:
            problems.append(f"{uid}: {issue}")
    return problems


def stepping_count(unit: dict) -> str:
    count = unit.get("stepping_failures")
    return "unknown" if count is None else str(count)


def collect(note: str | None = None) -> int:
    found = c.read_json(BUILD / "report.json")
    staged = json.loads((BUILD / "units.json").read_text())
    stamp = c.followup_stamp(BUILD / "eq.request.json")
    digest, units = comparison_plan(stamp)
    for uid, meta in units.items():
        try:
            actual = staged[uid]
            for key, expected in meta.items():
                if actual.get(key) != expected:
                    raise ValueError(f"staged {key} differs from {SOURCE.name}")
            meta.update(deck_sha256=actual["deck_sha256"], includes=actual["includes"])
            check_deck(uid, meta)
            meta.update(status="pass", **read_unit(uid, meta, found, stamp))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            meta["status"] = f"rejected: {type(exc).__name__}: {exc}"
    git = report.git_provenance(c.REPO)
    record_id, bundle, md = c.reserve_record(git, "-eq-vref-check")
    passed = [u for u in units.values() if u["status"] == "pass"]
    held = [u for u in passed if u["variant"] == "held"]
    bg = [u for u in passed if u["variant"] == "bg"]
    inputs = {name: sha for u in passed for name, sha in u["includes"].items()}
    lines = [
        f"# Bias generator -- forced-vfb check of the ambiguous points ({record_id})", "",
        f"- **Issue**: #155. **Source points**: the units of [`{SOURCE.name}`]({SOURCE.name}) with other than one sign change "
        f"and their matching `bias-gen-op` values of `vref_m100` (SHA-256 `{digest}`).",
        "- **Evidence class**: schematic; scores no spec row.",
        f"- Git commit `{git['commit'][:12]}` ({'dirty' if git['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK `{c.PDK_VARIANT}` and model stamp `{stamp[:16]}`.",
        "- **Verified inputs** (sha256): " + ("; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) or "none") + ".",
        "- **Fleet jobs**: " + ", ".join(str(s.get("job_id")) for s in (found.get("environment", {}).get("remote", {}).get("shards") or [found.get("environment", {}).get("remote", {})])) + ".",
        f"- **Units**: {len(passed)} of {len(units)} verified: the report row, the worker's receipt and both outputs are of one "
        "completed run of the staged deck and includes at the unit's PVT point. The JSON keeps each receipt and output text "
        "(`eq_check.py recheck`). The stepping counts come from the collected solver logs, which this runner's receipt does not hash.",
        *([f"- **Note**: {note}"] if note else []), "",
        f"`bg`: bandgap supplies vref, `v(vref)` written at every sample (off-nominal: more than {1e3 * VREF_TOL_V:g} mV from the operating point's). "
        "`held`: every sample must stay within the same tolerance of the operating point. "
        "The stepping failure count is unknown if either solver log is unavailable.", "",
        "| point | source count | bg count | bg off-nominal vref samples (vfb V: vref V) | bg crossings between adjacent nominal samples | opposite signs across excluded samples (bracket, V) | held count | held equilibrium, V | stepping failures bg / held |",
        "|---|---|---|---|---|---|---|---|---|"]
    by = {(u["source_unit"], u["variant"]): u for u in units.values()}
    for source in dict.fromkeys(u["source_unit"] for u in units.values()):
        a, b = by[source, "bg"], by[source, "held"]
        ok_a, ok_b = a["status"] == "pass", b["status"] == "pass"
        off = ("; ".join(f"{s['vfb_v']:.3f}: {s['vref_v']:.4f}" for s in a["vref_off"][:6])
               + (f"; ... ({len(a['vref_off'])} in all)" if len(a["vref_off"]) > 6 else "") or "none") if ok_a else a["status"]
        gaps = ("; ".join(f"{g['from_v']:.3f}–{g['to_v']:.3f} ({g['excluded_samples']} excluded)"
                          for g in a["vref_gap_brackets"]) or "none") if ok_a else "not run"
        lines.append(
            f"| {a['point']['corner_id']} | {len(a['source_equilibria_v'])} | {len(a['equilibria_v']) if ok_a else 'not run'} | {off} | "
            f"{len(a['equilibria_vref_nominal_v']) if ok_a else 'not run'} | {gaps} | {len(b['equilibria_v']) if ok_b else 'not run'} | "
            f"{', '.join(f'{x:.5f}' for x in b['equilibria_v'][:5]) if ok_b else b['status']} | "
            f"{stepping_count(a)} / {stepping_count(b)} |")
    single = sum(len(u["equilibria_v"]) == 1 for u in held)
    lines += ["", f"- With vref held: {single} of {len(held)} verified points have exactly one equilibrium.",
              f"- With the bandgap in the sweep: {sum(len(u['equilibria_vref_nominal_v']) == 1 for u in bg)} of {len(bg)} verified points have exactly one crossing between adjacent nominal-vref samples. Gap brackets are reported separately.",
              "- Not established: whether the off-nominal vref samples are a solver artefact or a second bandgap operating state. "
              "The bandgap is a pinned third-party block (reuse.lock.json) and this check does not characterize it.", ""]
    c.publish_record(bundle, md, "\n".join(lines),
                     {"record_id": record_id, "git": git, "note": note, "source_record": SOURCE.name,
                      "source_sha256": digest, "pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "units": units})
    return 0


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and args in ([], ["--resume"]):
        sys.exit(submit(bool(args)))
    elif command == "attach" and len(args) == 1:
        sys.exit(attach(args[0]))
    elif command == "collect" and (not args or (len(args) == 2 and args[0] == "--note")):
        sys.exit(collect(*args[1:]))
    elif command == "recheck" and len(args) == 1:
        problems = recheck(Path(args[0]))
        print("\n".join(problems) or f"{args[0]}: every unit rechecks")
        sys.exit(1 if problems else 0)
    else:
        sys.exit(__doc__)
