#!/usr/bin/env python3
"""Stage, run and record the closed-loop benches of the clock multiplier (#131).

  python3 sim/clk-mult/campaign.py stage          # compose every deck, write one request per group
  python3 sim/clk-mult/campaign.py submit lock    # one `klt sim` job on the batch fleet (never a local grid)
  python3 sim/clk-mult/campaign.py status lock
  python3 sim/clk-mult/campaign.py attach lock    # wait for the job and collect its report
  python3 sim/clk-mult/campaign.py local <uid>    # one debug unit on this host
  python3 sim/clk-mult/campaign.py collect lock   # grade and write the record

Groups: ``lock`` (the eight near-lock starts, a 0.9 V slow-cold start and their R = 0 twins) and
``jitter`` (one noise realization at each of the four MOS lock points, the noise-off
numerical floor at TT, a paired tighter timestep at TT and a free-running
oscillator at TT for context). The jitter decks take the clamp voltage and the
noise density from ``gen_tb.py``'s estimate of the buffered ring's lock point;
the lock bench measures both for comparison before the estimates are used as evidence.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import batch, pdk as pdk_mod, report, runner, testbench as tb_mod, toolchain  # noqa: E402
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
        if ref == "ss_-40c_2.97v":
            for prefix, r_zero in (("lock", False), ("rzero", True)):
                units.append((f"{prefix}_floor_{point.corner_id}", point,
                              {"vc_start": gen_tb.VC_LO, "r_zero": r_zero}))
    return units


def jitter_units() -> list[tuple[str, PvtPoint, dict]]:
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.JIT_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        s1 = S_IN_ESTIMATE[ref]
        na = math.sqrt(s1 / (2 * gen_tb.JIT_NT))
        nominal = {"vc0": vc, "na": na, "tmax": gen_tb.JIT_TMAX, "seed": gen_tb.JIT_SEED}
        for r in range(REALIZATIONS):
            units.append((f"jit_{point.corner_id}_r{r + 1}", point, {**nominal, "seed": gen_tb.JIT_SEED + r}))
        if ref == "tt_27c_3.30v":
            units.append((f"floor_{point.corner_id}", point, {**nominal, "na": 0.0}))
            units.append((f"fine_{point.corner_id}", point, {**nominal, "tmax": gen_tb.JIT_TMAX / 2}))
            units.append((f"free_{point.corner_id}", point, {**nominal, "free": True}))
    return units


GROUPS = {"lock": ("clk-mult-lock", lock_units, 3400), "jitter": ("clk-mult-jitter", jitter_units, 3400)}


def rzero_design(pll: bytes) -> bytes:
    old = b"XR vctl vz vss ppolyf_u_3k r_width=2u r_length=16.1u m=1"
    if pll.count(old) != 1:
        raise SystemExit("pll.spice: the loop filter resistor line changed; update rzero_design()")
    return pll.replace(old, b"VR vctl vz 0")


def pinned_testbench(experiment: str, head: str) -> tb_mod.Testbench:
    """Verify the captured DUT bytes against the commit named in the record."""
    tb = tb_mod.load(SIM / experiment / "testbench")
    for path, blob in zip(tb.subckts, tb.captured_subckts(), strict=True):
        rel = path.relative_to(REPO)
        pinned = subprocess.run(["git", "cat-file", "blob", f"{head}:{rel.as_posix()}"],
                                cwd=REPO, capture_output=True, check=False)
        if pinned.returncode or pinned.stdout != blob:
            raise SystemExit(f"Cannot stage {rel}: its bytes differ from the pinned commit {head}.")
    return tb


def compose(pdk: pdk_mod.Pdk, tb: tb_mod.Testbench, point: PvtPoint, options: dict,
            uid: str, staged_dir: Path) -> tb_mod.Testbench:
    """Compose one unit's deck from this unit's own fragment and design
    variant, relocate its includes for the fleet, and write the fragment, the
    design files and the deck into ``staged_dir``."""
    subckts, subbytes = list(tb.subckts), list(tb.captured_subckts())
    if tb.experiment == "clk-mult-lock":
        fragment = gen_tb.lock_fragment(options["vc_start"], options["r_zero"])
        if options["r_zero"]:
            pll = next(i for i, path in enumerate(subckts) if path.name == "pll.spice")
            subckts[pll] = subckts[pll].with_name("pll_rzero.spice")
            subbytes[pll] = rzero_design(subbytes[pll])
    else:
        free = options.get("free", False)
        fragment = gen_tb.jitter_fragment(options["vc0"], options["na"], free=free)
        manifest = gen_tb.jitter_manifest(tmax=options["tmax"], seed=options["seed"], free=free)
        tb = replace(tb, analyses=tuple(manifest["analyses"]), options=tuple(manifest["options"]),
                     measure=manifest["measure"], checks=manifest["checks"])
    unique = f"{uid}.spice"
    tb = replace(tb, netlist=tb.directory / unique, netlist_bytes=fragment.encode(),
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
    return tb


def stage() -> None:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(SIM))
    pins = toolchain.load_pins(SIM)
    drifts = toolchain.check(pdk.version, runner.ngspice_version(), sys.version.split()[0], pins)
    if drifts:
        raise SystemExit(toolchain.format_drifts(drifts))
    models = batch.request_models(pdk)
    benches = {experiment: pinned_testbench(experiment, head) for experiment, _, _ in GROUPS.values()}
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    index = {}
    request_sha256 = {}
    dut_sha256 = {}
    for group, (experiment, units, timeout) in GROUPS.items():
        decks = []
        staged_dir = STAGE / group
        staged_dir.mkdir()
        dut_sha256[group] = {}
        for uid, point, options in units():
            tb = compose(pdk, benches[experiment], point, options, uid, staged_dir)
            for path, blob in zip(tb.subckts, tb.captured_subckts(), strict=True):
                dut_sha256[group][path.name] = hashlib.sha256(blob).hexdigest()
            decks.append({"id": uid, "deck": f"{group}/{uid}.deck.spice", "timeout_s": timeout})
            index[uid] = {"group": group, "experiment": experiment, "corner": point.corner.name,
                          "temp_c": point.temp_c, "vdd": point.vdd, "options": options,
                          "grading": {"measure": list(tb.measure), "checks": tb.checks}}
        request = {"backend": "batch", "models": models, "decks": decks,
                   "options": {"max_workers": WORKERS, "require_pdk_match": True},
                   "batch": {"job_timeout_s": 3500}}
        # beside the group's directory: deck paths resolve against the request
        request_path = STAGE / REQUEST.format(group=group)
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        request_sha256[group] = batch.request_identity(request_path)
    index_bytes = (json.dumps(index, indent=1, default=str) + "\n").encode()
    (STAGE / "units.json").write_bytes(index_bytes)
    frozen = {"head": head, "dut_sha256": dut_sha256, "request_sha256": request_sha256,
              "units_sha256": hashlib.sha256(index_bytes).hexdigest(),
              "models": models, "pdk_revision": pdk.version, "toolchain_pins": pins}
    (STAGE / "frozen.json").write_text(json.dumps(frozen) + "\n")


def klt(cmd: list[str], stem: Path) -> int:
    # appended, not with_suffix: that would turn "lock.status" into "lock.json"
    log, out_path = Path(f"{stem}.log"), Path(f"{stem}.json")
    with log.open("w") as err, out_path.open("w") as out:
        done = subprocess.run(cmd, stdout=out, stderr=err, cwd=REPO, check=False)
    print(f"klt sim exit {done.returncode} (see {log} and {out_path})", flush=True)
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


def snapshot_matches(group: str, attempt: Path, frozen: dict, index_bytes: bytes) -> bool:
    """Check the copied unit index and all request inputs against the stage snapshot."""
    expected = frozen.get("request_sha256", {}).get(group)
    netlists = frozen.get("dut_sha256", {}).get(group, {})
    if (not expected or not netlists or expected != batch.request_identity(attempt / REQUEST.format(group=group))
            or frozen.get("units_sha256") != hashlib.sha256(index_bytes).hexdigest()):
        return False
    for name, digest in netlists.items():
        path = attempt / group / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return False
    return True


def submit(group: str, wait_s: str = CAPACITY_WAIT_S) -> int:
    name = REQUEST.format(group=group)
    if not (STAGE / name).is_file():
        raise SystemExit("Run stage before submit.")
    attempt = Path(tempfile.mkdtemp(prefix=f"submit-{group}-", dir=BUILD))
    request = attempt / name
    for meta in (name, "units.json", "frozen.json"):
        shutil.copyfile(STAGE / meta, attempt / meta)
    shutil.copytree(STAGE / group, attempt / group)
    frozen = json.loads((attempt / "frozen.json").read_text())
    if not snapshot_matches(group, attempt, frozen, (attempt / "units.json").read_bytes()):
        raise SystemExit("Staged inputs do not match their snapshot. Run stage again before submit.")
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


def attach(group: str) -> int:
    """Wait for the job and collect its report. Each group is one unsharded job,
    for which klt has no partial collection; use ``status`` while it runs."""
    receipt = read_submit(group)
    job = receipt["job_id"]
    root = OUT / job
    root.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="attach-", dir=root))
    request = BUILD / receipt["attempt"] / REQUEST.format(group=group)
    cmd = ["klt", "sim", str(request), "--backend", "batch", "--attach", job,
           "--format", "json", "-o", str(dest), "--report-out", str(dest / "report.json")]
    code = klt(cmd, dest / "attach")
    if code in (0, 4) and (dest / "report.json").is_file():
        shutil.copyfile(dest / "report.json", BUILD / receipt["attempt"] / "report.json")
        print(f"{group}: report written (klt exit {code})", flush=True)
        return code
    streams = [(dest / f"attach.{ext}") for ext in ("json", "log")]
    stdout, stderr = (p.read_text(errors="replace") if p.is_file() else "" for p in streams)
    error = error_envelope(stdout, stderr)
    detail = f"{error.get('code')}: {error.get('message')}" if error else (stderr or stdout)[-3000:]
    print(f"{group}: no report collected. {detail}", flush=True)
    return code or 1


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

# ngspice exits 0 after a failed `alter`, `let` or `meas` in a control block and
# goes on to export whatever values it holds, possibly stale ones.
DIAGNOSTIC_RE = re.compile(
    r"^\s*(?:(?:Error|ERROR|Fatal|fatal error|doAnalyses:)|.*: no such command available"
    r"|.*simulation\(s\) aborted|.*Simulation interrupted due to error).*$", re.MULTILINE)
# Older submitted decks used meas WHEN and then tried to export the missing
# vector. Accept only that diagnostic chain on a measured unlock.
NO_WIDE_PULSE_END_RE = re.compile(r"Error: measure\s+t_wide_last\s+when\(WHEN\) : out of interval")
ABSENT_TIMESTAMP_RHS = {
    'Error: RHS "t_wide_last" invalid',
    'Error: RHS "t_wide_last-5e-08" invalid',
    'Error: RHS "t_wide_last_rel" invalid',
}


def diagnostics(streams: list[str], missing_pulse_end: bool) -> list[str]:
    """Simulator errors, accounting for the optional timestamp in older decks."""
    found = [match.group().strip() for text in streams for match in DIAGNOSTIC_RE.finditer(text)]
    if missing_pulse_end and any(NO_WIDE_PULSE_END_RE.fullmatch(line) for line in found):
        return [line for line in found if not NO_WIDE_PULSE_END_RE.fullmatch(line) and line not in ABSENT_TIMESTAMP_RHS]
    return found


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
    index_bytes = (attempt / "units.json").read_bytes()
    index = json.loads(index_bytes)
    frozen = json.loads((attempt / "frozen.json").read_text())
    models = frozen.get("models", {})
    expected_stamp = models.get("pdk_expect", {}).get("stamp_sha256")
    worker = remote.get("worker_environment") or {}
    actual_stamp = (worker.get("pdk") or {}).get("stamp_sha256")
    pins = frozen.get("toolchain_pins", {})
    _, _, drifts = batch.worker_toolchain(fleet, pins)
    dut_sha256 = frozen.get("dut_sha256", {}).get(group, {})
    unverified = ""
    if not expected_stamp or actual_stamp != expected_stamp:
        unverified = "worker PDK stamp does not match a pinned submission"
    elif not pins.get("ngspice_min_major"):
        unverified = "submission did not record a simulator pin"
    elif drifts:
        unverified = "fleet toolchain drift: " + "; ".join(map(str, drifts))
    elif not snapshot_matches(group, attempt, frozen, index_bytes):
        unverified = "submitted DUT and request inputs could not be verified"
    results = {}
    for unit in fleet.get("units") or []:
        uid = unit["id"]
        meta = index[uid]
        streams = [base / uid / name for name in ("stdout.bin", "stderr.bin")] if base else []
        captured = [p.read_text(errors="replace") for p in streams if p.is_file()]
        text = captured[0] if streams and streams[0].is_file() else ""
        verdict, message = batch.unit_verdict(unit)
        if verdict == "ok" and unverified:
            verdict, message = "unverified", unverified
        measurements = runner.parse_measurements(text) if verdict == "ok" else {}
        grading = meta.get("grading") or frozen.get("manifests", {}).get(meta["experiment"], {})
        # A discriminator that never falls has no last wide pulse.
        unlocked = measurements.get("locked") == 0
        optional = {"t_wide_last", "t_wide_last_rel"} if unlocked else set()
        missing = [n for n in grading.get("measure", ()) if n not in optional and n not in measurements]
        if verdict == "ok" and missing:
            verdict, message = "failed", "measurements missing: " + ", ".join(missing)
        if verdict in ("ok", "failed"):
            errors = diagnostics(captured, unlocked and "t_wide_last" not in measurements)
            if errors or len(captured) != 2:
                reason = ("simulator diagnostic: " + "; ".join(errors[:5]) if errors
                          else "a captured stream is missing, so errors cannot be ruled out")
                message = f"{reason} ({message})" if verdict == "failed" else reason
                verdict, measurements = "failed", {}
        # The scalar-export interface has no null value. Check the presence
        # of every declared export and the simulator diagnostics above before
        # decoding an explicitly unavailable conditional measurement.
        unavailable = [name for name, value in measurements.items() if value == gen_tb.UNAVAILABLE]
        for name in unavailable:
            del measurements[name]
        failures = report.evaluate_checks(grading["checks"], [_point_result(meta, verdict, measurements, message)],
                                          {}, {}) if verdict == "ok" else []
        results[uid] = {"status": verdict, "message": message, "measurements": measurements,
                        "missing": missing, "failures": failures, "seconds": unit.get("duration_s"),
                        "options": meta["options"], "corner": meta["corner"], "temp_c": meta["temp_c"],
                        "vdd": meta["vdd"]}
        if unavailable:
            results[uid]["unavailable"] = unavailable
    return {"job_id": job, "head": frozen["head"], "models": models, "dut_sha256": dut_sha256,
            "request_sha256": frozen.get("request_sha256", {}).get(group), "toolchain_pins": pins,
            "pdk_revision": frozen.get("pdk_revision"), "expected": [u for u, m in index.items() if m["group"] == group],
            "fleet": batch.fleet_summary(fleet), "environment": worker,
            "engine": (fleet.get("environment") or {}).get("engine_version"), "units": results}


def _point_result(meta, verdict, measurements, message):
    from harness.runner import PointResult
    point = PvtPoint(CORNERS[meta["corner"]], float(meta["temp_c"]), float(meta["vdd"]))
    return PointResult(point=point, status="ok" if verdict == "ok" else "error", measurements=measurements,
                       message=message, missing=[])


def control_evidence(measurements: dict) -> list[str]:
    """Measured outcomes that demonstrate the effect of shorting the resistor."""
    outcomes = (("locked", 0, "failed pre-step L4"), ("post_lost", 1, "sustained loss before hold-off"),
                ("ringing", 1, "ringing in the step response"))
    return [reason for name, value, reason in outcomes if measurements.get(name) == value]


def campaign_passes(group: str, results: dict) -> bool:
    """The one verdict behind the record's status and the CLI exit code. Every
    expected unit must have returned a valid measurement. An R = 0 twin must
    show failure to acquire, sustained loss of tracking, or repeated ringing."""
    units, expected = results["units"], results.get("expected") or []
    if not expected or any(units.get(u, {}).get("status") != "ok" for u in expected):
        return False
    for uid in expected:
        unit = units[uid]
        if group == "lock" and uid.startswith("rzero_"):
            if not control_evidence(unit["measurements"]):
                return False
        elif unit["failures"]:
            return False
    return True


def _f(value, digits=4):
    return "n/a" if value is None else f"{value:.{digits}g}"


def reading(measurements, name, scale=1, digits=4):
    value = measurements.get(name)
    return _f(value * scale if value is not None else None, digits)


def record_id(head: str) -> str:
    return report.format_record_id(head[:7], dt.datetime.now(dt.timezone.utc))


def dut_provenance(results: dict) -> list[str]:
    lines = [f"- Submitted DUT revision: `{results.get('head', 'unknown')}`."]
    digests = results.get("dut_sha256", {})
    if digests:
        lines += [f"  - `{name}` SHA-256: `{digest}`." for name, digest in digests.items()]
    else:
        lines.append("  - Netlist SHA-256 digests were not recorded.")
    return lines


def record_header(group, title, results, identifier):
    job = results.get("job_id") or results.get("job") or next(
        (s.get("job_id") for s in (results.get("fleet") or {}).get("shards", [])), None)
    expected_stamp = results.get("models", {}).get("pdk_expect", {}).get("stamp_sha256")
    worker = results.get("environment", {}).get("pdk") or {}
    return [f"# {identifier} -- {title}", "",
            "**Status**: " + ("pass" if campaign_passes(group, results) else "fail"),
            f"**Experiment**: clk-mult-{group}",
            "**Claim**: None. Schematic clock-multiplier bench for DR-0005.", "",
            *dut_provenance(results),
            f"- Submitted request SHA-256: {results.get('request_sha256') or 'not recorded'}.",
            f"- Fleet job: `{job or 'unknown'}`, ngspice-{results.get('engine') or 'unknown'}.",
            f"- Submitted ngspice major floor: {results.get('toolchain_pins', {}).get('ngspice_min_major', 'not recorded')}.",
            f"- Submitted PDK revision: {results.get('pdk_revision') or 'not recorded'}. "
            f"Expected SOURCES SHA-256: {expected_stamp or 'not recorded'}.",
            f"- Worker PDK: {worker.get('stamp_text', 'not reported')}. "
            f"SOURCES SHA-256: {worker.get('stamp_sha256', 'not reported')}.", ""]


def expected_units(group, results):
    # Older launch-only records carry no index. Show the absent data explicitly.
    return results.get("expected") or list(results["units"]) or [uid for uid, _, _ in GROUPS[group][1]()]


def unit_verdict(unit, negative=False, free=False):
    if unit is None:
        return "missing"
    if unit["status"] == "unverified":
        return f"unverified: {unit['message']}"
    if unit["status"] != "ok":
        return f"simulation error: {unit['message']}"
    failures = unit["failures"]
    m = unit["measurements"]
    if negative:
        verdict = ", ".join(control_evidence(m)) or "negative control failed (no measured loss of lock or ringing)"
    elif failures:
        verdict = "; ".join(report.describe_failure(f) for f in failures)
    else:
        verdict = "free-running" if free else "in lock"
    if "pairs0" in m and m.get("slips0", 0) > 0:
        verdict += f"; incomplete pre-step baseline ({m['pairs0']:g} paired slots)"
    if "pairs1" in m and m.get("slips1", 0) > 0:
        verdict += f"; incomplete step response ({m['pairs1']:g} paired slots)"
    for failure in failures:
        if failure["measurement"] == "n_tj":
            verdict += f"; incomplete jitter window ({m['n_tj']:g}/{failure['limit']:g} crossings)"
    return verdict


def model_columns(m, r_zero):
    """UP and DN separately bound the model for an asymmetric pump."""
    r = 0.0 if r_zero else m.get("r_lf")
    if r is None or r < 0 or any(m.get(k, 0) <= 0 for k in ("kvco", "c1", "c2")):
        return "n/a"
    estimates = []
    for current in ("i_up", "i_dn"):
        if m.get(current, 0) <= 0:
            return "n/a"
        fc, zeta, _ = loopmath.loop(m[current], m["kvco"], r, m["c1"], m["c2"])
        estimates.append(f"{fc/1e3:.3g}, {zeta:.3g}")
    return " / ".join(estimates)


def lock_record(results: dict, identifier: str | None = None) -> str:
    lines = record_header("lock", "lock of the 125 MHz clock multiplier (DR-0005)", results,
                          identifier or record_id(results.get("head", "unknown")))
    lines += ["R=0 units short the damping resistor. VCTL, ripple, pump biases, supply current "
              "and phase spacing refer to the pre-step L4 window. On an unlocked unit these "
              "characterize the observed bias point. The model uses the measured UP and DN "
              "current plateaus at that bias. A negative settling-time sentinel "
              "in the raw data means the observation window ended before settling.", "",
              "| unit | start (V) | last wide pulse after reset (µs) | phase mean / max (ns) | "
              "VCTL (V) | ripple (mV) | f err (ppm) | overshoot (ns) | 5% settling (µs) | "
              "Kvco (MHz/V) | R (kΩ), C1, C2 (pF) | UP / DN (µA) | IDD (µA) | spacing error (ps) | "
              "Sᵢ at 10 MHz (A²/Hz) | UP / DN model (kHz, ζ) | verdict |",
              "|" + "---|" * 17]
    for uid in expected_units("lock", results):
        unit = results["units"].get(uid)
        negative = uid.startswith("rzero_")
        verdict = unit_verdict(unit, negative=negative)
        if not unit or unit["status"] != "ok":
            lines.append("| " + " | ".join([uid, *(["—"] * 15), verdict]) + " |")
            continue
        m = unit["measurements"]
        settle = reading(m, "t_settle", 1e6)
        if m.get("n_ok") == 0:
            window = m.get("settle_window", m.get("t_settle"))
            settle = (f"did not settle within {window * 1e6:g} µs" if window and window > 0
                      else "did not settle within the observation window")
        pulse_end = "n/a" if m.get("t_wide_last") == -1 else reading(m, "t_wide_last_rel", 1e6)
        cols = [uid, _f(unit["options"].get("vc_start")), pulse_end,
                f"{reading(m, 'dt0_mean', 1e9)} / {reading(m, 'dt0_maxabs', 1e9)}",
                reading(m, "vctl_avg"), reading(m, "vctl_pp", 1e3), reading(m, "f_err_ppm"),
                reading(m, "e_pos", 1e9), settle, reading(m, "kvco", 1e-6),
                ", ".join(("0" if negative else reading(m, "r_lf", 1e-3),
                           reading(m, "c1", 1e12), reading(m, "c2", 1e12))),
                f"{reading(m, 'i_up', 1e6)} / {reading(m, 'i_dn', 1e6)}", reading(m, "i_dd", 1e6),
                reading(m, "perr", 1e12), reading(m, "s_in_10m"), model_columns(m, negative), verdict]
        lines.append("| " + " | ".join(cols) + " |")
    return "\n".join(lines) + "\n"


def jitter_record(results: dict, identifier: str | None = None) -> str:
    lines = record_header("jitter", "jitter of the 125 MHz clock (DR-0005)", results,
                          identifier or record_id(results.get("head", "unknown")))
    lines += ["CLK0 residuals use a fitted grid over 2047 periods. Only an L4-qualified "
              "window measures locked jitter. The oscillator allocation is 0.30 ns p-p "
              "of the 1.4 ns MDI limit. Each nominal unit is one thermal-noise realization.", "",
              "At TT, floor is the zero-current control, fine halves the maximum timestep with "
              "the nominal realization, and free holds the detector in reset and both filter nodes "
              "at the start bias.", "",
              "| unit | seed | max step (ps) | noise σ (A) | window p-p (ps) | rms (ps) | "
              "cycle rms (ps) | fitted period offset (ps) | L4 period error (ppm) | "
              "max phase error (ns) | slip violations | VCTL (V) | verdict |", "|" + "---|" * 13]
    for uid in expected_units("jitter", results):
        unit = results["units"].get(uid)
        verdict = unit_verdict(unit, free=uid.startswith("free_"))
        if not unit or unit["status"] != "ok":
            lines.append("| " + " | ".join([uid, *(["—"] * 11), verdict]) + " |")
            continue
        m, opt = unit["measurements"], unit["options"]
        cols = [uid, str(opt.get("seed", "not recorded")), reading(opt, "tmax", 1e12),
                reading(opt, "na"), reading(m, "jit8_pp", 1e12), reading(m, "jit8_rms", 1e12),
                reading(m, "per_rms", 1e12), reading(m, "per_fit_ps"), reading(m, "f_err_ppm"),
                reading(m, "phase_max", 1e9) if m.get("phase_max", -1) >= 0 else "n/a",
                reading(m, "slips"), reading(m, "vctl_avg"), verdict]
        lines.append("| " + " | ".join(cols) + " |")
    return "\n".join(lines) + "\n"


def collect(group: str) -> int:
    results = unit_results(group)
    experiment = GROUPS[group][0]
    records = SIM / experiment / "records"
    records.mkdir(parents=True, exist_ok=True)
    identifier = record_id(results["head"])
    text = (lock_record if group == "lock" else jitter_record)(results, identifier)
    # exclusive creation: a record is append-only evidence, never overwritten
    with (records / f"{identifier}.md").open("x") as out:
        out.write(text)
    with (records / f"{identifier}.json").open("x") as out:
        out.write(json.dumps(results, indent=1, default=str) + "\n")
    print(f"wrote {records / (identifier + '.md')}")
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
    frozen = json.loads((attempt / "frozen.json").read_text())
    head = frozen["head"]
    provenance = {"head": head, "dut_sha256": frozen.get("dut_sha256", {}).get(group, {}),
                  "request_sha256": frozen.get("request_sha256", {}).get(group),
                  "toolchain_pins": frozen.get("toolchain_pins", {})}
    identifier = record_id(head)
    lines = [f"# {identifier} -- {group} of the clock multiplier: launched, no units returned", "",
             "**Status**: error (pending on the batch fleet)", f"**Experiment**: {experiment}",
             "**Claim**: None. No unit of this launch has returned; this record holds the launch "
             "so a later attach completes it.", "",
             f"- Fleet job: `{job}` (state pending at record time, {identifier[:15]} UTC).",
             f"- Submitted PDK revision: {frozen.get('pdk_revision') or 'not recorded'}. "
             f"Expected SOURCES SHA-256: {frozen.get('models', {}).get('pdk_expect', {}).get('stamp_sha256', 'not recorded')}.",
             f"- Staged decks ({len(decks)}): " + ", ".join(d["id"] for d in decks) + ".",
             "- Deck digests (sha256 of `_build/stage/<group>/<uid>.deck.spice`):", ""]
    for d in decks:
        path = attempt / group / f"{d['id']}.deck.spice"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else "missing"
        lines.append(f"  - `{d['id']}`: {digest}")
    lines += ["", *dut_provenance(provenance), ""]
    with (records / f"{identifier}.md").open("x") as out:
        out.write("\n".join(lines) + "\n")
    with (records / f"{identifier}.json").open("x") as out:
        out.write(json.dumps({"status": "pending", "job": job, **provenance,
                              "models": frozen.get("models", {}), "pdk_revision": frozen.get("pdk_revision"),
                              "expected": [d["id"] for d in decks], "units": {}}, indent=1) + "\n")
    print(f"wrote {records / (identifier + '.md')}")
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
        if args[1:]:
            raise SystemExit(f"attach takes only a group, not {args[1:]}; use status while the job runs")
        return attach(args[0])
    if command == "local":
        return local(args[0])
    if command == "collect":
        return collect(args[0])
    if command == "pending":
        return record_pending(args[0], args[1])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
