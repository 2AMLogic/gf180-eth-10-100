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
  python3 sim/bias-gen/eq_check.py collect
"""

from __future__ import annotations

import dataclasses
import json
import math
import shutil
import sys

import campaign as c
from harness import batch, report, runner
from harness import pdk as pdk_mod
from harness import testbench as tb_mod

SOURCE = c.RECORDS / "20270101-002943-56f239b.json"
BUILD = c.BUILD / "eqcheck"
STAGE = BUILD / "stage"
EXPERIMENT = "bias-gen-eq"
FRAGMENT = "bias_gen_eq.spice"
HELD = "bias_gen_eq_held.spice"
BANDGAP_LINE = "Xbg bvdd 0 vref bandgap_top"
#: A sample is off-nominal when the swept bandgap's vref is this far from the
#: operating point's.
VREF_TOL_V = 0.01
# The two wrdata vectors share the bench's dc Vf 0 2.0 0.005 grid.
VFB_STEP_V = 0.005
VFB_SAMPLES = 401


def ambiguous(record: dict) -> list[str]:
    return [uid for uid, u in record["units"].items()
            if u["experiment"] == EXPERIMENT and len(u.get("equilibria_v", [])) != 1]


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
    record = json.loads(SOURCE.read_text())
    uids = ambiguous(record)
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(c.SIM))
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
    units, decks = {}, []
    for uid in uids:
        old = record["units"][uid]
        corner_id = old["point"]["corner_id"]
        vref = record["units"][f"bias-gen-op_{corner_id}"]["measurements"]["vref_m100"]
        for variant in ("bg", "held"):
            name = f"eq-{variant}_{corner_id}"
            params = {**old["params"], **({"vref_val": vref} if variant == "held" else {})}
            bench = dataclasses.replace(tb, params={**tb.params, **params})
            deck, included = batch.relocate(
                batch.with_scalars(runner.compose_deck(bench, pdk, points[corner_id], num_threads=1), bench.measure), pdk, files)
            if deck.count("wrdata eq.txt i(vf)") != 1:
                raise SystemExit("the composed deck no longer writes eq.txt as expected")
            deck = deck.replace("wrdata eq.txt i(vf)", "wrdata eq.txt i(vf) v(vref)")
            if variant == "held":
                if deck.count(f'"{FRAGMENT}"') != 1:
                    raise SystemExit("the composed deck no longer includes the bench fragment as expected")
                deck = deck.replace(f'"{FRAGMENT}"', f'"{HELD}"')
                included = [HELD if x == FRAGMENT else x for x in included]
            (STAGE / f"{name}.spice").write_text(deck)
            units[name] = {"variant": variant, "source_unit": uid, "point": old["point"], "params": params, "vref_v": vref,
                           "source_equilibria_v": old["equilibria_v"], "deck_sha256": c.file_sha256(STAGE / f"{name}.spice"),
                           "includes": {x: c.file_sha256(STAGE / x) for x in included}}
            decks.append({"id": name, "deck": f"stage/{name}.spice", "outputs": ["scalars.txt", "eq.txt"], "timeout_s": 600})
    request = {"backend": "batch", "models": batch.request_models(pdk), "decks": decks,
               "options": {"timeout_s": 600, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / "eq.request.json").write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print(f"{len(uids)} points, {len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / "eq.request.json", c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", "24", *(["--resume"] if resume else [])), append=True)
    return code


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The sweep of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, ["eq.txt", batch.SCALARS])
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
    return {**evidence, "stepping_failures": failures}


def stepping_count(unit: dict) -> str:
    count = unit.get("stepping_failures")
    return "unknown" if count is None else str(count)


def collect() -> int:
    found = c.read_json(BUILD / "report.json")
    units = json.loads((BUILD / "units.json").read_text())
    stamp = c.read_json(BUILD / "eq.request.json")["models"]["pdk_expect"]["stamp_sha256"]
    for uid, meta in units.items():
        try:
            meta.update(status="pass", **read_unit(uid, meta, found, stamp))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            meta["status"] = f"rejected: {type(exc).__name__}: {exc}"
    git = report.git_provenance(c.REPO)
    record_id, bundle, md = c.reserve_record(git, "-eq-vref-check")
    passed = [u for u in units.values() if u["status"] == "pass"]
    held = [u for u in passed if u["variant"] == "held"]
    bg = [u for u in passed if u["variant"] == "bg"]
    inputs = next(iter(units.values()))["includes"]
    lines = [
        f"# Bias generator -- forced-vfb check of the ambiguous points ({record_id})", "",
        f"- **Issue**: #155. **Source points**: the units of record `{SOURCE.stem}` with other than one sign change.",
        "- **Evidence class**: schematic; scores no spec row.",
        f"- Git commit `{git['commit'][:12]}` ({'dirty' if git['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK/model stamp `{stamp[:16]}`.",
        "- **Inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) + f"; held fragment {c.file_sha256(STAGE / HELD)[:16]}.",
        "- **Fleet jobs**: " + ", ".join(str(s.get("job_id")) for s in (found.get("environment", {}).get("remote", {}).get("shards") or [found.get("environment", {}).get("remote", {})])) + ".",
        f"- **Units**: {len(passed)} of {len(units)} verified.", "",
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
                     {"record_id": record_id, "git": git, "source_record": SOURCE.name,
                      "stamp_sha256": stamp, "units": units})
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
