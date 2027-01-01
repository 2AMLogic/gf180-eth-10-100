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
import datetime as dt
import hashlib
import json
import shutil
import sys
from pathlib import Path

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


def ambiguous(record: dict) -> list[str]:
    return [uid for uid, u in record["units"].items()
            if u["experiment"] == EXPERIMENT and len(u.get("equilibria_v", [])) != 1]


def held_fragment(text: str) -> str:
    if text.count(BANDGAP_LINE) != 1:
        raise SystemExit("the bench fragment no longer instantiates the bandgap as expected")
    return text.replace(BANDGAP_LINE, "Vref vref 0 {vref_val}")


def crossings(rows: list[tuple[float, float]]) -> list[float]:
    return [x1 - y1 * (x1 - x0) / (y1 - y0) for (x0, y0), (x1, y1) in zip(rows, rows[1:]) if (y0 > 0) != (y1 > 0)]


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
    reported = next((u for u in found.get("units") or [] if u.get("id") == uid), None)
    status, why = batch.unit_verdict(reported)
    if status != "ok":
        raise ValueError(why)
    tree = BUILD / "out" / uid
    receipt = c.read_json(tree / "unit.json")
    if {reported["deck_sha256"], c.file_sha256(STAGE / f"{uid}.spice")} != {meta["deck_sha256"]}:
        raise ValueError("report is not of the staged deck")
    if receipt["key"]["includes"] != meta["includes"]:
        raise ValueError("the simulated includes are not the staged files")
    for name in ("eq.txt", "scalars.txt"):
        if c.file_sha256(tree / name) != receipt["output_sha256"][name]:
            raise ValueError(f"{name} does not match its recorded digest")
    if c.unit_stamp(found, uid) != stamp:
        raise ValueError("worker PDK stamp is missing or differs")
    rows = [tuple(map(float, line.split())) for line in (tree / "eq.txt").read_text().splitlines() if line.strip()]
    log = "".join((tree / name).read_text(errors="replace") for name in ("stdout.bin", "stderr.bin") if (tree / name).is_file())
    vref = [r[3] for r in rows]
    off = [i for i, v in enumerate(vref) if abs(v - meta["vref_v"]) > VREF_TOL_V]
    current = [(r[0], r[1]) for r in rows]
    return {"samples": len(rows), "equilibria_v": crossings(current),
            "equilibria_vref_nominal_v": crossings([p for i, p in enumerate(current) if i not in set(off)]),
            "vref_off": [{"vfb_v": current[i][0], "vref_v": vref[i], "i_vf_a": current[i][1]} for i in off],
            "stepping_failures": log.count("stepping failed")}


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
    record_id = report.format_record_id(git["short"], dt.datetime.now(dt.timezone.utc))
    md = c.RECORDS / f"{record_id}-eq-vref-check.md"
    if md.exists():
        raise SystemExit(f"{md} exists; records are append-only")
    passed = [u for u in units.values() if u["status"] == "pass"]
    held = [u for u in passed if u["variant"] == "held"]
    bg = [u for u in passed if u["variant"] == "bg"]
    inputs = {name: digest for name, digest in next(iter(units.values()))["includes"].items()}
    lines = [
        f"# Bias generator -- forced-vfb check of the ambiguous points ({record_id})", "",
        f"- **Issue**: #155. **Source points**: the units of record `{SOURCE.stem}` with other than one sign change.",
        "- **Evidence class**: schematic; scores no spec row.",
        f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}); worker PDK/model stamp sha256 {stamp[:16]} verified per unit.",
        "- **Inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) + f"; held fragment {hashlib.sha256((STAGE / HELD).read_bytes()).hexdigest()[:16]}.",
        "- **Fleet jobs**: " + ", ".join(str(s.get("job_id")) for s in (found.get("environment", {}).get("remote", {}).get("shards") or [found.get("environment", {}).get("remote", {})])) + ".",
        f"- **Units**: {len(passed)} of {len(units)} verified.", "",
        f"`bg`: bandgap supplies vref, `v(vref)` written at every sample (off-nominal: more than {1e3 * VREF_TOL_V:g} mV from the operating point's). "
        "`held`: ideal vref at the operating point's value.", "",
        "| point | source count | bg count | bg off-nominal vref samples (vfb V: vref V) | bg count without those samples | held count | held equilibrium, V | stepping failures bg / held |",
        "|---|---|---|---|---|---|---|---|"]
    by = {(u["source_unit"], u["variant"]): u for u in units.values()}
    for source in dict.fromkeys(u["source_unit"] for u in units.values()):
        a, b = by[source, "bg"], by[source, "held"]
        ok_a, ok_b = a["status"] == "pass", b["status"] == "pass"
        off = ("; ".join(f"{s['vfb_v']:.3f}: {s['vref_v']:.4f}" for s in a["vref_off"][:6])
               + (f"; ... ({len(a['vref_off'])} in all)" if len(a["vref_off"]) > 6 else "") or "none") if ok_a else a["status"]
        lines.append(
            f"| {a['point']['corner_id']} | {len(a['source_equilibria_v'])} | {len(a['equilibria_v']) if ok_a else 'not run'} | {off} | "
            f"{len(a['equilibria_vref_nominal_v']) if ok_a else 'not run'} | {len(b['equilibria_v']) if ok_b else 'not run'} | "
            f"{', '.join(f'{x:.5f}' for x in b['equilibria_v'][:5]) if ok_b else b['status']} | "
            f"{a.get('stepping_failures', 'n/a')} / {b.get('stepping_failures', 'n/a')} |")
    single = sum(len(u["equilibria_v"]) == 1 for u in held)
    lines += ["", f"- With vref held: {single} of {len(held)} verified points have exactly one equilibrium.",
              f"- With the bandgap in the sweep: {sum(len(u['equilibria_vref_nominal_v']) == 1 for u in bg)} of {len(bg)} verified points have exactly one once off-nominal-vref samples are left out.",
              "- Not established: whether the off-nominal vref samples are a solver artefact or a second bandgap operating state. "
              "The bandgap is a pinned third-party block (reuse.lock.json) and this check does not characterize it.", ""]
    md.write_text("\n".join(lines))
    md.with_suffix(".json").write_text(json.dumps({"record_id": record_id, "git": git, "source_record": SOURCE.name,
                                                   "stamp_sha256": stamp, "units": units}, separators=(",", ":")) + "\n")
    print(f"wrote {md}")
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
