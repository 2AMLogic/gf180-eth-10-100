#!/usr/bin/env python3
"""Stage, run and record the closed-loop benches of the clock multiplier (#131).

  python3 sim/clk-mult/campaign.py stage          # compose every deck, write one request per group
  python3 sim/clk-mult/campaign.py submit lock    # one `klt sim` job on the batch fleet (never a local grid)
  python3 sim/clk-mult/campaign.py status lock
  python3 sim/clk-mult/campaign.py attach lock    # wait for the job and collect its report
  python3 sim/clk-mult/campaign.py local <uid>    # one debug unit on this host
  python3 sim/clk-mult/campaign.py collect lock   # grade and write the record

Groups: ``lock`` (the eight lock points of DR-0004 and their R = 0 twins) and
``jitter`` (one noise realization at each of the four MOS lock points, the noise-off
numerical floor at each, a tighter timestep at TT and a free-running
oscillator at TT for context). The jitter decks take the clamp voltage and the
noise density from ``gen_tb.py``'s estimate of the buffered ring's lock point;
the lock record measures both, and the jitter record scales its figures by the
measured density when the two differ.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / "gf180mcuD"))

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import batch, pdk as pdk_mod, report, runner, testbench as tb_mod  # noqa: E402
from harness.corners import CORNERS, PvtPoint  # noqa: E402



def _module(name: str, path: Path):
    """Load a sibling module under a private name (test suites import other
    ``gen_tb`` and ``campaign`` modules by those names)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen_tb = _module("clk_mult_gen_tb", HERE / "gen_tb.py")
loopmath = _module("clk_mult_loopmath", HERE / "loopmath.py")

BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
REQUEST = "{group}.request.json"
CAPACITY_REFUSALS = {"batch_no_capacity", "batch_concurrency_cap"}
JOB_ID = r"klt-sim-[0-9a-f]+"
CAPACITY_WAIT_S = "1800"
WORKERS = 8
PDK = "gf180mcuD"
REALIZATIONS = 1
PDKT = {"tt": "typical", "ff": "ff", "ss": "ss", "res_ff": "typical", "res_ss": "typical",
        "mimcap_ff": "typical", "mimcap_ss": "typical"}
#: Delay cell's output-referred noise current at 10 MHz, A^2/Hz, from the
#: standalone `.noise` probe (one cell, inputs at the ring's common mode, tail
#: at the estimated lock voltage) that sized the committed jitter decks.
S_IN_ESTIMATE = {"tt_27c_3.30v": 3.8866e-24, "ff_-40c_3.63v": 6.31441e-24,
                 "ss_125c_3.63v": 2.56173e-24, "ss_-40c_2.97v": 3.65885e-24}


def lock_point_uid(point: tuple) -> str:
    return point[3]


def lock_units() -> list[tuple[str, PvtPoint, dict]]:
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.LOCK_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        units.append((f"lock_{point.corner_id}", point, {"vc_start": vc, "r_zero": False}))
        units.append((f"rzero_{point.corner_id}", point, {"vc_start": vc, "r_zero": True}))
    return units


def jitter_units() -> list[tuple[str, PvtPoint, dict]]:
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.JIT_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        s1 = S_IN_ESTIMATE[ref]
        na = math.sqrt(s1 / (2 * gen_tb.JIT_NT))
        for r in range(1, REALIZATIONS + 1):
            units.append((f"jit_{point.corner_id}_r{r}", point, {"vc0": vc, "na": na, "tmax": gen_tb.JIT_TMAX}))
        if ref == "tt_27c_3.30v":
            units.append((f"floor_{point.corner_id}", point, {"vc0": vc, "na": 0.0, "tmax": gen_tb.JIT_TMAX}))
            units.append((f"fine_{point.corner_id}", point, {"vc0": vc, "na": na, "tmax": gen_tb.JIT_TMAX / 2}))
            units.append((f"free_{point.corner_id}", point, {"vc0": vc, "na": na, "tmax": gen_tb.JIT_TMAX, "free": True}))
    return units


GROUPS = {"lock": ("clk-mult-lock", lock_units, 3400), "jitter": ("clk-mult-jitter", jitter_units, 3400)}


def rzero_design() -> bytes:
    text = (SIM.parent / "design" / "clock_multiplier" / "pll.spice").read_text()
    old = "XR vctl vz vss ppolyf_u_3k r_width=2u r_length=16.1u m=1"
    if old not in text:
        raise SystemExit("pll.spice: the loop filter resistor line changed; update rzero_design()")
    return text.replace(old, "VR vctl vz 0").encode()


def compose(experiment: str, point: PvtPoint, options: dict, uid: str, staged_dir: Path) -> None:
    """Compose one unit's deck from this unit's own fragment and design
    variant, relocate its includes for the fleet, and write the fragment, the
    design files and the deck into ``staged_dir``."""
    tb = tb_mod.load(SIM / experiment / "testbench")
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(SIM))
    subckts, subbytes = list(tb.subckts), list(tb.captured_subckts())
    if experiment == "clk-mult-lock":
        fragment = gen_tb.lock_fragment(options["vc_start"], options["r_zero"])
        if options["r_zero"]:
            subckts[1], subbytes[1] = SIM / "clk-mult-lock" / "testbench" / "pll_rzero.spice", rzero_design()
    else:
        fragment = gen_tb.jitter_fragment(options["vc0"], options["na"], release=not options.get("free"),
                                          tmax=options["tmax"])
        tb = replace(tb, analyses=(gen_tb.tran_line(options["tmax"]), *tb.analyses[1:]))
    unique = f"{uid}.spice"
    tb = replace(tb, netlist=SIM / experiment / "testbench" / unique, netlist_bytes=fragment.encode(),
                 subckts=tuple(subckts), subckt_bytes=tuple(subbytes), manifest_bytes=None)
    deck = runner.compose_deck(tb, pdk, point, num_threads=1)
    staged = {str(tb.netlist): unique}
    for path, blob in zip(subckts, subbytes, strict=True):
        name = path.name
        staged[str(path)] = name
        (staged_dir / name).write_bytes(blob)
    deck, _ = batch.relocate(deck, pdk, staged)
    (staged_dir / unique).write_text(fragment)
    (staged_dir / f"{uid}.deck.spice").write_text(deck)


def stage() -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    index = {}
    for group, (experiment, units, timeout) in GROUPS.items():
        decks = []
        staged_dir = STAGE / group
        staged_dir.mkdir()
        for uid, point, options in units():
            compose(experiment, point, options, uid, staged_dir)
            decks.append({"id": uid, "deck": f"{group}/{uid}.deck.spice", "timeout_s": timeout})
            index[uid] = {"group": group, "experiment": experiment, "corner": point.corner.name,
                          "temp_c": point.temp_c, "vdd": point.vdd, "options": options}
        request = {"backend": "batch", "models": {"pdk": PDK}, "decks": decks,
                   "options": {"max_workers": WORKERS, "require_pdk_match": True},
                   "batch": {"job_timeout_s": 3500}}
        # beside the group's directory: deck paths resolve against the request
        (STAGE / REQUEST.format(group=group)).write_text(json.dumps(request, indent=1) + "\n")
    (STAGE / "units.json").write_text(json.dumps(index, indent=1, default=str) + "\n")
    manifests = {experiment: json.loads((SIM / experiment / "testbench" / "tb.json").read_text())
                 for experiment, _, _ in GROUPS.values()}
    (STAGE / "frozen.json").write_text(json.dumps({"head": git_short(), "manifests": manifests}) + "\n")


def klt(cmd: list[str], stem: Path) -> int:
    with stem.with_suffix(".log").open("w") as err, stem.with_suffix(".json").open("w") as out:
        done = subprocess.run(cmd, stdout=out, stderr=err, cwd=REPO, check=False)
    print(f"klt sim exit {done.returncode} (see {stem}.log and {stem}.json)", flush=True)
    return done.returncode


def error_envelope(stdout: str, stderr: str) -> dict:
    for text in (stdout, stderr):
        for start in (0, text.rfind("\n{") + 1):
            try:
                envelope = json.loads(text[start:])
            except ValueError:
                continue
            error = envelope.get("error") if isinstance(envelope, dict) else None
            if isinstance(error, dict):
                return error
    return {}


def submit(group: str, wait_s: str = CAPACITY_WAIT_S) -> int:
    name = REQUEST.format(group=group)
    if not (STAGE / name).is_file():
        raise SystemExit("Run stage before submit.")
    attempt = Path(tempfile.mkdtemp(prefix=f"submit-{group}-", dir=BUILD))
    request = attempt / name
    for meta in (name, "units.json", "frozen.json"):
        shutil.copyfile(STAGE / meta, attempt / meta)
    shutil.copytree(STAGE / group, attempt / group)
    cmd = ["klt", "sim", str(request), "--backend", "batch", "--submit-only",
           "--wait-for-capacity", wait_s, "--format", "json", "-o", str(attempt)]
    started = time.monotonic()
    code = klt(cmd, attempt / "submit")
    receipt = attempt / "submit.json"
    if code or not receipt.is_file():
        log = (attempt / "submit.log").read_text() if (attempt / "submit.log").is_file() else ""
        print(log[-3000:])
        return code or 1
    try:
        body = json.loads(receipt.read_text())
    except ValueError:
        body = None
    if not isinstance(body, dict) or not re.fullmatch(JOB_ID, str(body.get("job_id"))):
        print(f"No admitted job receipt in {receipt}: {receipt.read_text()[-2000:]}")
        return 1
    body.update(attempt=attempt.name, submitted_s=round(time.monotonic() - started))
    (BUILD / f"{group}.submit.json").write_text(json.dumps(body, indent=1) + "\n")
    print(f"{group}: job {body['job_id']} submitted", flush=True)
    return 0


def read_submit(group: str) -> dict:
    path = BUILD / f"{group}.submit.json"
    try:
        receipt = json.loads(path.read_text())
    except (OSError, ValueError):
        receipt = None
    if not isinstance(receipt, dict) or not re.fullmatch(JOB_ID, str(receipt.get("job_id"))):
        raise SystemExit(f"No admitted job for {group}: inspect {path}")
    return receipt


def attach(group: str, partial: bool = False) -> int:
    """Collect the job's report. ``partial`` takes the units that have finished
    while the job is still running (``--collect-partial``); the rest come back
    as not run and the record lists them."""
    receipt = read_submit(group)
    job = receipt["job_id"]
    root = OUT / job
    root.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="attach-", dir=root))
    request = BUILD / receipt["attempt"] / REQUEST.format(group=group)
    cmd = ["klt", "sim", str(request), "--backend", "batch", "--attach", job,
           "--format", "json", "-o", str(dest), "--report-out", str(dest / "report.json")]
    if partial:
        cmd.append("--collect-partial")
    code = klt(cmd, dest / "attach")
    if partial and not (dest / "report.json").is_file():
        print("no partial report yet")
        return code or 1
    if code in (0, 4) or partial and (dest / "report.json").is_file():
        shutil.copyfile(dest / "report.json", BUILD / receipt["attempt"] / "report.json")
        print(f"{group}: report written (klt exit {code})", flush=True)
    return code


def status(group: str) -> int:
    receipt = read_submit(group)
    request = BUILD / receipt["attempt"] / REQUEST.format(group=group)
    return klt(["klt", "sim", str(request), "--job-status", receipt["job_id"], "--format", "json"],
               BUILD / f"{group}.status")


def local(uid: str) -> int:
    """One unit on this host (a debug probe, never a grid)."""
    index = json.loads((STAGE / "units.json").read_text())
    if uid not in index:
        raise SystemExit(f"no unit {uid!r}")
    meta = index[uid]
    return batch.run_local(STAGE / REQUEST.format(group=meta["group"]), uid, cwd=REPO,
                           pdk_root=pdk_mod.find_pdk(SIM).path.parent, drop_pdk_match=True, omp_threads=1)


# ------------------------------------------------------------------ collection

def unit_results(group: str) -> dict[str, dict]:
    """Measurements and the fleet's verdict per unit of a group, read with the
    units, manifest and commit frozen beside the submitted decks."""
    receipt = read_submit(group)
    attempt = BUILD / receipt["attempt"]
    report_path = attempt / "report.json"
    if not report_path.is_file():
        raise SystemExit(f"No report for {group}: run attach first.")
    fleet = json.loads(report_path.read_text())
    remote = (fleet.get("environment") or {}).get("remote") or {}
    job = remote.get("job_id") or next((s.get("job_id") for s in remote.get("shards") or []), None)
    if job != receipt["job_id"]:
        raise SystemExit(f"{report_path} is for job {job!r}, not the submitted {receipt['job_id']}")
    outdir = fleet.get("outdir")
    if isinstance(outdir, dict):
        base = (REPO / outdir["path"]).resolve() if outdir.get("scope") == "repo" else None
    else:
        base = Path(outdir).resolve() if outdir else None
    if base is None:
        bases = sorted(OUT.glob(f"{job}/attach-*"), key=lambda p: p.stat().st_mtime)
        base = bases[-1] if bases else None
    index = json.loads((attempt / "units.json").read_text())
    frozen = json.loads((attempt / "frozen.json").read_text())
    results = {}
    for unit in fleet.get("units") or []:
        uid = unit["id"]
        meta = index[uid]
        stream = base / uid / "stdout.bin" if base else None
        text = stream.read_text(errors="replace") if stream and stream.is_file() else ""
        verdict, message = batch.unit_verdict(unit)
        measurements = runner.parse_measurements(text) if verdict == "ok" else {}
        manifest = frozen["manifests"][meta["experiment"]]
        free = bool(meta["options"].get("free"))
        optional = set()
        if free:
            optional |= {"t_lock", "locked"}
        if measurements.get("locked") == 0:
            optional |= {"t_lock", "t_lock_rel"}  # a loop that never locks has no lock time
        missing = [n for n in manifest["measure"] if n not in optional and n not in measurements]
        if verdict == "ok" and missing:
            verdict, message = "failed", "measurements missing: " + ", ".join(missing)
        # the free-running oscillator is context: the closed loop's limits do not apply
        checks = {} if free else manifest["checks"]
        failures = report.evaluate_checks(checks, [_point_result(meta, verdict, measurements, message)],
                                          {}, {}) if verdict == "ok" else []
        results[uid] = {"status": verdict, "message": message, "measurements": measurements,
                        "missing": missing, "failures": failures, "seconds": unit.get("duration_s"),
                        "options": meta["options"], "corner": meta["corner"], "temp_c": meta["temp_c"],
                        "vdd": meta["vdd"]}
    return {"job_id": job, "head": frozen["head"], "expected": [u for u, m in index.items() if m["group"] == group],
            "fleet": batch.fleet_summary(fleet), "environment": remote.get("worker_environment") or {},
            "engine": (fleet.get("environment") or {}).get("engine_version"), "units": results}


def _point_result(meta, verdict, measurements, message):
    from harness.runner import PointResult
    point = PvtPoint(CORNERS[meta["corner"]], float(meta["temp_c"]), float(meta["vdd"]))
    return PointResult(point=point, status="ok" if verdict == "ok" else "error", measurements=measurements,
                       message=message, missing=[])


#: The measurements whose failure shows a loop that rings or does not lock.
LOCK_CRITERIA = {"locked", "t_lock", "f_err_ppm", "dt0_maxabs", "slips0", "slips1"}


def campaign_passes(group: str, results: dict) -> bool:
    """The one verdict behind the record's status and the CLI exit code. Every
    expected unit must have returned a valid measurement. An R = 0 twin must
    fail an electrical lock criterion; a simulator error or a spacing failure
    shows neither ringing nor loss of lock."""
    units, expected = results["units"], results.get("expected") or []
    if not expected or any(units.get(u, {}).get("status") != "ok" for u in expected):
        return False
    for uid in expected:
        failed = {f["measurement"] for f in units[uid]["failures"]}
        if group == "lock" and uid.startswith("rzero_"):
            if not failed & LOCK_CRITERIA:
                return False
        elif failed:
            return False
    return True


def _f(x, sig=4):
    if x is None:
        return "n/a"
    if isinstance(x, str):
        return x
    return f"{x:.{sig}g}"


def lock_record(results: dict) -> str:
    rows = {uid: r for uid, r in results["units"].items()}
    lines = [f"# {RECORD_ID} -- lock of the 125 MHz clock multiplier (DR-0004)", "",
             "**Status**: " + ("pass" if campaign_passes("lock", results) else "fail"),
             "**Experiment**: clk-mult-lock",
             "**Claim**: None -- closed-loop schematic evidence for DR-0004. Interim per spec 2.3; it scores no row "
             "and does not claim row 13.", "",
             "Fleet job: " + _f((results["fleet"] or {}).get("shards", [{}])[0].get("job_id")) +
             f"; engine ngspice-{results['engine']}; {len(rows)} units.", "",
             "## Locked loop (pump pulses under 3.5 ns held to the end of the run)", "",
             "| point | t_lock (us) | phase error mean / max (ns) | vctl (V) | ripple (mV) | f err (ppm) | "
             "step: overshoot (ns), settle 5 % (us) | K_vco (MHz/V) | R (kohm), C1, C2 (pF) | I_up, I_dn (nA) | "
             "I_dd (uA) | spacing err (ps) | S_i 10 MHz (A^2/Hz) | f_c (kHz), zeta (model, drawn I_cp) |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for corner, temp, vdd, ref, vc_target in gen_tb.LOCK_POINTS:
        uid = f"lock_tt_{temp:g}c_{vdd:.2f}v".replace("lock_tt", f"lock_{corner}") if corner != "tt" else f"lock_tt_{temp:g}c_{vdd:.2f}v"
        if uid not in rows:
            uid = next((u for u in rows if u.startswith("lock_") and rows[u]["corner"] == corner
                        and rows[u]["temp_c"] == temp and abs(rows[u]["vdd"] - vdd) < 1e-6), None)
        r = rows.get(uid)
        if r is None:
            lines.append(f"| {corner}/{temp:g} C/{vdd:.2f} V | missing |"); continue
        m = r["measurements"]
        fc, zeta, wn = (float("nan"),) * 3
        if m.get("kvco") and m.get("c1") and m.get("c2") and m.get("r_lf"):
            # the drawn pump current: i_up / i_dn are peaks that catch the switch-on spike
            fc, zeta, wn = loopmath.loop(loopmath.ICP, m["kvco"], m["r_lf"], m["c1"], m["c2"], 5)
        lines.append(
            f"| {corner}/{temp:g} C/{vdd:.2f} V | {_f(m.get('t_lock_rel', float('nan')) * 1e6, 3)} | "
            f"{_f(m.get('dt0_mean', float('nan')) * 1e9, 3)} / {_f(m.get('dt0_maxabs', float('nan')) * 1e9, 3)} | "
            f"{_f(m.get('vctl_avg'), 4)} | {_f((m.get('vctl_pp') or float('nan')) * 1e3, 3)} | "
            f"{_f(m.get('f_err_ppm'), 4)} | {_f((m.get('e_pos') or float('nan')) * 1e9, 3)}, "
            f"{_f((m.get('t_settle') or float('nan')) * 1e6, 3)} | {_f((m.get('kvco') or float('nan')) / 1e6, 4)} | "
            f"{_f((m.get('r_lf') or float('nan')) / 1e3, 4)}, {_f((m.get('c1') or float('nan')) * 1e12, 3)}, "
            f"{_f((m.get('c2') or float('nan')) * 1e12, 3)} | {_f((m.get('i_up') or float('nan')) * 1e9, 3)}, "
            f"{_f((m.get('i_dn') or float('nan')) * 1e9, 3)} | {_f((m.get('i_dd') or float('nan')) * 1e6, 4)} | "
            f"{_f((m.get('perr') or float('nan')) * 1e12, 3)} | {_f(m.get('s_in_10m'), 4)} | "
            f"{_f(fc / 1e3 if fc == fc else float('nan'), 3)}, {_f(zeta, 3)} |"
            + ("" if r["status"] == "ok" and not r["failures"] else f" **{r['status']}**: {r['message']} "
               + "; ".join(report.describe_failure(f) for f in r["failures"])))
    lines += ["", "## R = 0 control (same bench, same criterion; the filter resistor is a short)", "",
              "| point | t_lock (us) | phase error max (ns) | f err (ppm) | f_c (kHz), zeta (model) | verdict |", "|---|---|---|---|---|---|"]
    for corner, temp, vdd, ref, vc_target in gen_tb.LOCK_POINTS:
        uid = f"rzero_{corner}_{temp:g}c_{vdd:.2f}v"
        r = rows.get(uid)
        if r is None:
            lines.append(f"| {corner}/{temp:g} C/{vdd:.2f} V | missing |"); continue
        m = r["measurements"]
        verdict = ("locked (control fails to ring)" if r["status"] == "ok" and not r["failures"]
                   else "rings or does not lock: " + "; ".join(report.describe_failure(f) for f in r["failures"] + [{"measurement": "", "kind": "", "note": r["message"]}] * (r["status"] != "ok")))
        fc, zeta = (float("nan"), float("nan"))
        if m.get("kvco") and m.get("c1") and m.get("c2"):
            fc, zeta, _ = loopmath.loop(loopmath.ICP, m["kvco"], 0.0, m["c1"], m["c2"], 5)
        lines.append(f"| {corner}/{temp:g} C/{vdd:.2f} V | {_f((m.get('t_lock_rel') or float('nan')) * 1e6, 3)} | "
                     f"{_f((m.get('dt0_maxabs') or float('nan')) * 1e9, 3)} | {_f(m.get('f_err_ppm'), 4)} | "
                     f"{_f(fc / 1e3 if fc == fc else float('nan'), 3)}, {_f(zeta, 3)} | {verdict} |")
    lines += ["", "## Environment", "",
              f"- ngspice-{results['engine']} on the batch fleet; PDK stamp "
              f"{(results['environment'].get('pdk') or {}).get('stamp_text', 'not reported')}",
              f"- Design: design/clock_multiplier/vco.spice and pll.spice at `{results['head']}`; "
              "schematic netlists, ideal 50 MHz reference and 50 uA bias input.",
              "- Per-unit raw streams and decks: `_build/` (git-ignored) and the fleet job.", ""]
    return "\n".join(lines) + "\n"


def jitter_record(results: dict) -> str:
    rows = results["units"]
    lines = [f"# {RECORD_ID} -- jitter of the locked 125 MHz clock (DR-0004, the multiplier's part of row 13)", "",
             "**Status**: " + ("pass" if campaign_passes("jitter", results) else "fail"),
             "**Experiment**: clk-mult-jitter",
             "**Claim**: None -- the clock multiplier's contribution to row 13's jitter on the schematic "
             "netlist with injected thermal noise. Interim per spec 2.3; it is not row 13 at the MDI and "
             "scores no row.", "",
             "Fleet job: " + _f((results["fleet"] or {}).get("shards", [{}])[0].get("job_id")) +
             f"; engine ngspice-{results['engine']}; {len(rows)} units.", "",
             "Residuals of CLK0's 50 % crossings against the fitted 8 ns grid over 2047 periods, 10 us "
             "after a clamped start; row 13's definition on the multiplier's clock. 1.4 ns is row 13's "
             "limit; 0.30 ns is DR-0002 M7's allocation for the oscillator inside the loop bandwidth.", "",
             "| point | realizations p-p (ps) | mean, min-max (ps) | rms residual (ps) | cycle jitter rms (ps) | "
             "floor p-p (ps) | tighter step p-p (ps) | free-running p-p (ps) | vctl (V) | verdict |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for corner, temp, vdd, ref, vc_target in gen_tb.JIT_POINTS:
        tag = f"{corner}_{temp:g}c_{vdd:.2f}v"
        jit = [rows[u] for u in rows if u.startswith(f"jit_{tag}_r")]
        ok = [r["measurements"]["jit8_pp"] * 1e12 for r in jit if "jit8_pp" in r["measurements"]]
        floor = rows.get(f"floor_{tag}", {}).get("measurements", {}).get("jit8_pp")
        fine = rows.get(f"fine_{tag}", {}).get("measurements", {}).get("jit8_pp")
        free = rows.get(f"free_{tag}", {}).get("measurements", {}).get("jit8_pp")
        rms = [r["measurements"].get("jit8_rms", float("nan")) * 1e12 for r in jit]
        cc = [r["measurements"].get("per_rms", float("nan")) * 1e12 for r in jit]
        vc = [r["measurements"].get("vctl_avg", float("nan")) for r in jit]
        bad = [r for r in jit if r["status"] != "ok" or r["failures"]]
        verdict = "in lock" if not bad else "; ".join(r["message"] or report.describe_failure(r["failures"][0]) for r in bad)
        lines.append(
            f"| {corner}/{temp:g} C/{vdd:.2f} V | {', '.join(_f(x, 3) for x in ok) or 'missing'} | "
            f"{_f(sum(ok) / len(ok), 3) if ok else 'n/a'}, {_f(min(ok), 3) if ok else 'n/a'}-{_f(max(ok), 3) if ok else 'n/a'} | "
            f"{_f(sum(rms) / len(rms), 3) if rms else 'n/a'} | {_f(sum(cc) / len(cc), 3) if cc else 'n/a'} | "
            f"{_f(floor * 1e12 if floor is not None else float('nan'), 3)} | "
            f"{_f(fine * 1e12 if fine is not None else float('nan'), 3)} | "
            f"{_f(free * 1e12 if free is not None else float('nan'), 3)} | {_f(sum(vc) / len(vc), 4) if vc else 'n/a'} | {verdict} |")
    lines += ["", "## Environment", "",
              f"- ngspice-{results['engine']} on the batch fleet; PDK stamp "
              f"{(results['environment'].get('pdk') or {}).get('stamp_text', 'not reported')}",
              "- Noise: `trnoise(NA 100 ps 0 0)` on PH0..PH7, NA = sqrt(S1 / (2 NT)) with S1 the delay cell's "
              "output-referred noise current at 10 MHz at the estimated lock point (standalone `.noise` probe: "
              + ", ".join(f"{k} {v:.3g}" for k, v in S_IN_ESTIMATE.items()) + " A^2/Hz); white, flicker not injected.",
              "- Method error: the noise-off floor (numerical) and the halved maximum timestep at TT; both in the table.", ""]
    return "\n".join(lines) + "\n"


def git_short() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


RECORD_ID = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + f"-{git_short()}"


def collect(group: str) -> int:
    results = unit_results(group)
    experiment = GROUPS[group][0]
    records = SIM / experiment / "records"
    records.mkdir(parents=True, exist_ok=True)
    text = (lock_record if group == "lock" else jitter_record)(results)
    # exclusive creation: a record is append-only evidence, never overwritten
    with (records / f"{RECORD_ID}.md").open("x") as out:
        out.write(text)
    with (records / f"{RECORD_ID}.json").open("x") as out:
        out.write(json.dumps(results, indent=1, default=str) + "\n")
    print(f"wrote {records / (RECORD_ID + '.md')}")
    for uid, r in results["units"].items():
        print(f"{uid:28s} {r['status']:7s} " + ("; ".join(report.describe_failure(f) for f in r["failures"]) or r["message"]))
    return 0 if campaign_passes(group, results) else 1


def record_pending(group: str, job: str) -> int:
    """A launch that returned no units within this step: the job id, the staged
    decks and their digests, so a later attach can complete the record."""
    experiment = GROUPS[group][0]
    records = SIM / experiment / "records"
    records.mkdir(parents=True, exist_ok=True)
    receipt = read_submit(group)
    if receipt["job_id"] != job:
        raise SystemExit(f"{job} is not the submitted job {receipt['job_id']}")
    attempt = BUILD / receipt["attempt"]
    decks = json.loads((attempt / REQUEST.format(group=group)).read_text())["decks"]
    head = json.loads((attempt / "frozen.json").read_text())["head"]
    import hashlib
    lines = [f"# {RECORD_ID} -- {group} of the clock multiplier: launched, no units returned", "",
             "**Status**: error (pending on the batch fleet)", f"**Experiment**: {experiment}",
             "**Claim**: None. No unit of this launch has returned; this record holds the launch "
             "so a later attach completes it.", "",
             f"- Fleet job: `{job}` (state pending at record time, {RECORD_ID[:15]} UTC).",
             f"- Staged decks ({len(decks)}): " + ", ".join(d["id"] for d in decks) + ".",
             "- Deck digests (sha256 of `_build/stage/<group>/<uid>.deck.spice`):", ""]
    for d in decks:
        path = attempt / group / f"{d['id']}.deck.spice"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else "staged"
        lines.append(f"  - `{d['id']}`: {digest}")
    lines += ["", f"- Design: design/clock_multiplier/vco.spice and pll.spice at `{head}`.", ""]
    with (records / f"{RECORD_ID}.md").open("x") as out:
        out.write("\n".join(lines) + "\n")
    with (records / f"{RECORD_ID}.json").open("x") as out:
        out.write(json.dumps({"status": "pending", "job": job, "units": {}}, indent=1) + "\n")
    print(f"wrote {records / (RECORD_ID + '.md')}")
    return 1


def main(argv: list[str]) -> int:
    command, *args = argv or ["stage"]
    if command == "stage":
        stage(); return 0
    if command == "submit":
        return submit(args[0])
    if command == "status":
        return status(args[0])
    if command == "attach":
        return attach(args[0], "--partial" in args)
    if command == "local":
        return local(args[0])
    if command == "collect":
        return collect(args[0])
    if command == "pending":
        return record_pending(args[0], args[1])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
