#!/usr/bin/env python3
"""Stage, run and record the closed-loop benches of the clock multiplier (#131).

  python3 sim/clk-mult/campaign.py stage          # compose every deck, write one request per group
  python3 sim/clk-mult/campaign.py submit lock    # `klt sim` jobs on the batch fleet (never a local grid)
  python3 sim/clk-mult/campaign.py status lock
  python3 sim/clk-mult/campaign.py attach lock [--partial]  # collect the group's report
  python3 sim/clk-mult/campaign.py local <uid>    # one debug unit on this host
  python3 sim/clk-mult/campaign.py collect lock   # grade and write the record

Groups: ``noise`` (the delay cell's noise at the four MOS lock points, split into thermal
and flicker; its record fixes the densities in ``gen_tb.py``), ``lock`` (the eight near-lock starts, a 0.9 V slow-cold start and their R = 0 twins) and
``jitter`` (noise realizations at each of the four MOS lock points, the noise-off
numerical floor at TT, the nominal realization and the floor again at the tighter
tolerance, and a free-running oscillator at TT for context). The jitter decks take
the clamp voltage from ``gen_tb.py``'s estimate of the buffered ring's lock point
and the noise densities the noise record measured there.

Each group is one request split into jobs of ``UNITS_PER_JOB`` decks, each deck
on its own worker, so no job outlasts the fleet's whole-job ceiling: a deck
takes about 40 s per simulated microsecond, and the 3400 s unit timeout admits
the 0.9 V start's 71 us and the tighter-tolerance jitter control.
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
UNIT_TIMEOUT_S = 3400
JOB_TIMEOUT_S = 3500
REALIZATIONS = 4
#: More at the fast cold point, whose interval of four straddled the allocation.
POINT_REALIZATIONS = {"ff_-40c_3.63v": 16}
#: Decks per job: one worker per deck on an 8-core instance, so a job is one wave.
UNITS_PER_JOB = {"noise": 4, "lock": 6, "jitter": 7}
PDKT = {"tt": "typical", "ff": "ff", "ss": "ss", "res_ff": "typical", "res_ss": "typical",
        "mimcap_ff": "typical", "mimcap_ss": "typical"}
#: The committed check of the injected spectrum (noise_check.py).
INJECTION_RECORD = "20261229-040524-21a9cce-injection"
#: The jitter record the comparison section reads (the total density, injected as white).
PREVIOUS_JITTER_RECORD = "20261228-205751-c2b27dd"
#: Source synthesis of the submissions whose receipts predate ``synthesis``, by
#: submitted commit, as that commit's gen_tb.py had it. Fixed history: never
#: update these from the current generator.
_NT_ONLY = {"nt_s": 100e-12}
LEGACY_SYNTHESIS = {
    "cf6f1d0138536cf930a9ef032c5e658a4810ad3c": _NT_ONLY,
    "671acc132056eaf9b9798539d051745809896586": _NT_ONLY,
    "c2b27dd5a33dbded68431c22e23a94abefa5eb6b": _NT_ONLY,
    "21a9cce4134388866bc91d7457c87ba4d314dfdc": {**_NT_ONLY, "fl_corners_hz": [1e4, 1e5, 1e6, 1e7, 1e8, 1e9]},
}
#: reltol of the jitter decks by MOS family; the others take the nominal one.
JITTER_RELTOL = {"ss": gen_tb.RELTOL_FINE}
#: Two-sided 95 % Student-t quantiles by degrees of freedom (1..30).
T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
        2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
        2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)


def lock_point_uid(point: tuple) -> str:
    return point[3]


def lock_units() -> list[tuple[str, PvtPoint, dict]]:
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.LOCK_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        near = {"vc_start": vc, "r_zero": False, "t_step": gen_tb.T_STEP}
        units.append((f"lock_{point.corner_id}", point, near))
        units.append((f"rzero_{point.corner_id}", point, {**near, "r_zero": True}))
        if ref == "ss_-40c_2.97v":
            for prefix, r_zero in (("lock", False), ("rzero", True)):
                units.append((f"{prefix}_floor_{point.corner_id}", point,
                              {"vc_start": gen_tb.VC_LO, "r_zero": r_zero, "t_step": gen_tb.T_STEP_SLOW}))
    return units


def realizations(tag: str) -> int:
    return POINT_REALIZATIONS.get(tag, REALIZATIONS)


def noise_units() -> list[tuple[str, PvtPoint, dict]]:
    """The noise calibration at the four MOS points: the near-lock start of the lock bench."""
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.JIT_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        units.append((f"noise_{point.corner_id}", point,
                      {"vc_start": vc, "r_zero": False, "t_step": gen_tb.T_STEP, "noise_cal": True}))
    return units


def jitter_units() -> list[tuple[str, PvtPoint, dict]]:
    units = []
    for corner, temp, vdd, ref, vc_target in gen_tb.JIT_POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        vc = gen_tb.clamp_voltage(vc_target, gen_tb.KVCO[ref])
        na = gen_tb.white_sigma(gen_tb.S_TH_LOCK[ref])
        flicker = gen_tb.flicker_weights(*gen_tb.S_FL_LOCK[ref])
        # The ss decks did not converge at the default tolerance on the fleet
        # (jobs klt-sim-6520c702a502: timestep too small at the pump output node
        # 8 to 11 us in, as the loop pulls in); they run at the tighter one.
        nominal = {"vc0": vc, "na": na, "flicker": flicker, "tmax": gen_tb.JIT_TMAX, "seed": gen_tb.JIT_SEED,
                   "reltol": JITTER_RELTOL.get(corner, gen_tb.RELTOL)}
        for r in range(realizations(point.corner_id)):
            units.append((f"jit_{point.corner_id}_r{r + 1}", point, {**nominal, "seed": gen_tb.JIT_SEED + r}))
        if ref == "tt_27c_3.30v":
            units.append((f"floor_{point.corner_id}", point, {**nominal, "na": 0.0, "flicker": ()}))
            units.append((f"fine_{point.corner_id}", point, {**nominal, "reltol": gen_tb.RELTOL_FINE}))
            units.append((f"floorfine_{point.corner_id}", point,
                          {**nominal, "na": 0.0, "flicker": (), "reltol": gen_tb.RELTOL_FINE}))
            units.append((f"free_{point.corner_id}", point, {**nominal, "free": True}))
    return units


GROUPS = {"noise": ("clk-mult-lock", noise_units), "lock": ("clk-mult-lock", lock_units), "jitter": ("clk-mult-jitter", jitter_units)}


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
    """Compose one unit's deck from this unit's own fragment, timing and design
    variant, relocate its includes for the fleet, and write the fragment, the
    design files and the deck into ``staged_dir``."""
    subckts, subbytes = list(tb.subckts), list(tb.captured_subckts())
    if tb.experiment == "clk-mult-lock":
        tm = gen_tb.Times(options["t_step"])
        fragment = gen_tb.lock_fragment(options["vc_start"], options["r_zero"], tm)
        manifest = (gen_tb.noise_cal_manifest(tm) if options.get("noise_cal")
                    else gen_tb.lock_manifest(tm, options["r_zero"]))
        if options["r_zero"]:
            pll = next(i for i, path in enumerate(subckts) if path.name == "pll.spice")
            subckts[pll] = subckts[pll].with_name("pll_rzero.spice")
            subbytes[pll] = rzero_design(subbytes[pll])
    else:
        free = options.get("free", False)
        fragment = gen_tb.jitter_fragment(options["vc0"], options["na"], free=free,
                                          flicker=tuple(options.get("flicker", ())))
        manifest = gen_tb.jitter_manifest(tmax=options["tmax"], seed=options["seed"], free=free,
                                          reltol=options.get("reltol", gen_tb.RELTOL), na=options["na"],
                                          flicker=tuple(options.get("flicker", ())))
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
    benches = {experiment: pinned_testbench(experiment, head) for experiment, _ in GROUPS.values()}
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    index = {}
    request_sha256 = {}
    dut_sha256 = {}
    for group, (experiment, units) in GROUPS.items():
        decks = []
        staged_dir = STAGE / group
        staged_dir.mkdir()
        dut_sha256[group] = {}
        for uid, point, options in units():
            tb = compose(pdk, benches[experiment], point, options, uid, staged_dir)
            for path, blob in zip(tb.subckts, tb.captured_subckts(), strict=True):
                dut_sha256[group][path.name] = hashlib.sha256(blob).hexdigest()
            decks.append({"id": uid, "deck": f"{group}/{uid}.deck.spice", "timeout_s": UNIT_TIMEOUT_S})
            index[uid] = {"group": group, "experiment": experiment, "corner": point.corner.name,
                          "temp_c": point.temp_c, "vdd": point.vdd, "options": options,
                          "grading": {"measure": list(tb.measure), "checks": tb.checks}}
        per_job = UNITS_PER_JOB[group]
        request = {"backend": "batch", "models": models, "decks": decks,
                   "options": {"max_workers": per_job, "require_pdk_match": True},
                   "batch": {"job_timeout_s": JOB_TIMEOUT_S, "max_units_per_job": per_job}}
        # beside the group's directory: deck paths resolve against the request
        request_path = STAGE / REQUEST.format(group=group)
        request_path.write_text(json.dumps(request, indent=1) + "\n")
        request_sha256[group] = batch.request_identity(request_path)
    index_bytes = (json.dumps(index, indent=1, default=str) + "\n").encode()
    (STAGE / "units.json").write_bytes(index_bytes)
    frozen = {"head": head, "dut_sha256": dut_sha256, "request_sha256": request_sha256,
              "units_sha256": hashlib.sha256(index_bytes).hexdigest(),
              "models": models, "pdk_revision": pdk.version, "toolchain_pins": pins,
              "calibration": {"noise_record": gen_tb.NOISE_RECORD, "injection_record": INJECTION_RECORD},
              "synthesis": {"nt_s": gen_tb.JIT_NT, "fl_corners_hz": list(gen_tb.FL_CORNERS)}}
    (STAGE / "frozen.json").write_text(json.dumps(frozen) + "\n")


def klt(cmd: list[str], stem: Path) -> int:
    # appended, not with_suffix: that would turn "lock.status" into "lock.json"
    log, out_path = Path(f"{stem}.log"), Path(f"{stem}.json")
    with log.open("w") as err, out_path.open("w") as out:
        done = subprocess.run(cmd, stdout=out, stderr=err, cwd=REPO, check=False)
    print(f"klt sim exit {done.returncode} (see {log} and {out_path})", flush=True)
    return done.returncode


def receipt_jobs(receipt: dict) -> list[str]:
    """Every job id of a submission: its one job, or every shard's."""
    if receipt.get("sharded"):
        return [str(s.get("job_id")) for s in receipt.get("shards") or []]
    return [str(receipt.get("job_id"))]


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
           "--max-units-per-job", str(UNITS_PER_JOB[group]),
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
    jobs = receipt_jobs(body if isinstance(body, dict) else {})
    if not jobs or not all(re.fullmatch(JOB_ID, j) for j in jobs):
        print(f"No admitted job receipt in {receipt}: {receipt.read_text()[-2000:]}")
        return 1
    manifest = ""
    if body.get("sharded"):
        path = Path(str(body.get("manifest_path") or ""))
        if not path.is_absolute():
            path = attempt / path
        if path.name != "batch-shards.json" or not path.is_file():
            print(f"The split submit left no shard map at {path}")
            return 1
        manifest = str(path.relative_to(BUILD)) if path.is_relative_to(BUILD) else str(path)
    body.update(attempt=attempt.name, manifest=manifest, submitted_s=round(time.monotonic() - started))
    (BUILD / f"{group}.submit.json").write_text(json.dumps(body, indent=1) + "\n")
    print(f"{group}: jobs {', '.join(jobs)} submitted", flush=True)
    return 0


def read_submit(group: str) -> dict:
    path = BUILD / f"{group}.submit.json"
    try:
        receipt = json.loads(path.read_text())
    except (OSError, ValueError):
        receipt = None
    jobs = receipt_jobs(receipt if isinstance(receipt, dict) else {})
    if not jobs or not all(re.fullmatch(JOB_ID, j) for j in jobs):
        raise SystemExit(f"No admitted job for {group}: inspect {path}")
    return receipt


def attach_target(receipt: dict, group: str) -> list[str]:
    """The `--attach` arguments: the shard map of a split submit, else its job id."""
    if receipt.get("sharded"):
        return ["--attach", str(BUILD / receipt["manifest"]), "--max-units-per-job", str(UNITS_PER_JOB[group])]
    return ["--attach", receipt["job_id"]]


def attach(group: str, partial: bool = False) -> int:
    """Collect the group's report. ``partial`` reads each job's state once
    instead of waiting: finished shards are merged, every other shard's units
    come back ``lost_shard`` (klt exit 4) and a later attach finishes them."""
    receipt = read_submit(group)
    root = OUT / receipt["attempt"]
    root.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="attach-", dir=root))
    request = BUILD / receipt["attempt"] / REQUEST.format(group=group)
    cmd = ["klt", "sim", str(request), "--backend", "batch", *attach_target(receipt, group),
           "--format", "json", "-o", str(dest), "--report-out", str(dest / "report.json"),
           *(["--collect-partial"] if partial else [])]
    code = klt(cmd, dest / "attach")
    if (dest / "report.json").is_file() and (code in (0, 4)):
        shutil.copyfile(dest / "report.json", BUILD / receipt["attempt"] / "report.json")
        print(f"{group}: report written (klt exit {code})", flush=True)
        return code
    streams = [(dest / f"attach.{ext}") for ext in ("json", "log")]
    stdout, stderr = (p.read_text(errors="replace") if p.is_file() else "" for p in streams)
    error = batch.error_envelope(stdout, stderr)
    detail = f"{error.get('code')}: {error.get('message')}" if error else (stderr or stdout)[-3000:]
    print(f"{group}: no report collected. {detail}", flush=True)
    return code or 1


def status(group: str) -> int:
    receipt = read_submit(group)
    request = BUILD / receipt["attempt"] / REQUEST.format(group=group)
    code = 0
    for job in receipt_jobs(receipt):
        code |= klt(["klt", "sim", str(request), "--job-status", job, "--format", "json"],
                    BUILD / f"{group}.{job}.status")
    return code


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


#: Read before the reference step: complete when a transient aborts after it.
PRE_STEP = ("lock_time", "lock_hold", "t_wide_last", "t_wide_last_rel", "locked", "pairs0", "slips0", "dt0_mean",
            "dt0_maxabs", "t_mean", "f_err_ppm", "vctl_avg", "vctl_pp", "spacing_complete", "perr", "w_up", "w_dn",
            "i_dd", "vin_op", "nb_avg", "pb_avg", "r_lf",
            # the operating point and the noise density follow the pre-step averages alone
            "i_up", "i_dn", "s_in_1m", "s_in_10m", "s_in_100m")
ABORT_RE = re.compile(r"Timestep too small; time = ([0-9.e+-]+)")


def aborted(streams: list[str]) -> float | None:
    """The time at which the transient aborted, or ``None`` when it did not."""
    found = [ABORT_RE.search(text) for text in streams]
    return min(float(m.group(1)) for m in found if m) if any(found) else None


def complete_before(stopped: float | None, meta: dict) -> tuple[str, ...]:
    """The readings a lock deck keeps although its transient aborted at
    ``stopped``: every reading before the reference step when the transient
    ran past it, otherwise none. A jitter deck's fit needs its whole capture,
    so an aborted jitter deck keeps nothing."""
    if stopped is None or meta["experiment"] != "clk-mult-lock" or stopped < meta["options"]["t_step"]:
        return ()
    return PRE_STEP


def diagnostics(streams: list[str], missing_pulse_end: bool) -> list[str]:
    """Simulator errors, accounting for the optional timestamp in older decks."""
    found = [match.group().strip() for text in streams for match in DIAGNOSTIC_RE.finditer(text)]
    if missing_pulse_end and any(NO_WIDE_PULSE_END_RE.fullmatch(line) for line in found):
        return [line for line in found if not NO_WIDE_PULSE_END_RE.fullmatch(line) and line not in ABSENT_TIMESTAMP_RHS]
    return found


def shard_workers(fleet: dict) -> list[dict]:
    """The worker environment of every shard (a report without a shard list
    stands as its own single shard)."""
    remote = (fleet.get("environment") or {}).get("remote") or {}
    return [((s.get("remote") or s).get("worker_environment") or {}) for s in (remote.get("shards") or [remote]) if s]


def shard_drifts(fleet: dict, pins: dict) -> list:
    """Toolchain drift of any shard; empty when every shard satisfies the pins."""
    engine = (fleet.get("environment") or {}).get("engine_version")
    found = []
    for worker in shard_workers(fleet):
        _, _, drifts = batch.worker_toolchain(
            {"environment": {"engine_version": engine, "remote": {"worker_environment": worker}}}, pins)
        found += [str(d) for d in drifts]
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
    jobs = [str(sh.get("job_id")) for sh in (remote.get("shards") or [remote]) if sh]
    if sorted(jobs) != sorted(receipt_jobs(receipt)):
        raise SystemExit(f"{report_path} is for jobs {jobs!r}, not the submitted {receipt_jobs(receipt)!r}")
    outdir = fleet.get("outdir")
    if isinstance(outdir, dict):
        base = (REPO / outdir["path"]).resolve() if outdir.get("scope") == "repo" else None
    else:
        base = Path(outdir).resolve() if outdir else None
    if base is None:
        bases = sorted(OUT.glob(f"{receipt['attempt']}/attach-*/"), key=lambda p: p.stat().st_mtime)
        base = bases[-1] if bases else None
    index_bytes = (attempt / "units.json").read_bytes()
    index = json.loads(index_bytes)
    frozen = json.loads((attempt / "frozen.json").read_text())
    models = frozen.get("models", {})
    expected_stamp = models.get("pdk_expect", {}).get("stamp_sha256")
    workers = shard_workers(fleet)
    stamps = {((w.get("pdk") or {}).get("stamp_sha256")) for w in workers}
    pins = frozen.get("toolchain_pins", {})
    drifts = shard_drifts(fleet, pins)
    dut_sha256 = frozen.get("dut_sha256", {}).get(group, {})
    unverified = ""
    if not workers or len(stamps) != 1 or stamps == {None}:
        unverified = "a fleet worker reported no PDK stamp"
    elif stamps != {expected_stamp}:
        unverified = "worker PDK stamp does not match a pinned submission"
    elif not pins.get("ngspice_min_major"):
        unverified = "submission did not record a simulator pin"
    elif drifts:
        unverified = "fleet toolchain drift: " + "; ".join(drifts)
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
                verdict = "failed"
                # A transient that stopped after the step time leaves the readings
                # taken before it complete; nothing after it is kept.
                stopped = aborted(captured)
                keep = complete_before(stopped, meta)
                measurements = {k: v for k, v in measurements.items() if k in keep}
                if keep:
                    message = f"transient aborted at {stopped * 1e6:.3g} us; readings before the reference step kept. {reason}"
                    missing = [n for n in missing if n in PRE_STEP]
        # The scalar-export interface has no null value. Check the presence
        # of every declared export and the simulator diagnostics above before
        # decoding an explicitly unavailable conditional measurement.
        unavailable = [name for name, value in measurements.items() if value == gen_tb.UNAVAILABLE]
        for name in unavailable:
            del measurements[name]
        # the checks score whatever readings a unit kept, so an aborted deck shows
        # which of them its pre-step readings fail
        failures = report.evaluate_checks(grading["checks"], [_point_result(meta, "ok" if measurements else verdict,
                                                                          measurements, message)], {}, {}) if measurements else []
        results[uid] = {"status": verdict, "message": message, "measurements": measurements,
                        "missing": missing, "failures": failures, "seconds": unit.get("duration_s"),
                        "options": meta["options"], "corner": meta["corner"], "temp_c": meta["temp_c"],
                        "vdd": meta["vdd"]}
        if unavailable:
            results[uid]["unavailable"] = unavailable
    return {"job_id": jobs[0] if len(jobs) == 1 else None, "job_ids": jobs, "head": frozen["head"],
            "models": models, "dut_sha256": dut_sha256,
            "request_sha256": frozen.get("request_sha256", {}).get(group), "toolchain_pins": pins,
            "pdk_revision": frozen.get("pdk_revision"), "calibration": frozen.get("calibration", {}),
            "synthesis": frozen.get("synthesis", {}),
            "expected": [u for u, m in index.items() if m["group"] == group],
            "fleet": batch.fleet_summary(fleet), "environment": (workers[0] if workers else {}),
            "engine": (fleet.get("environment") or {}).get("engine_version"), "units": results}


def _point_result(meta, verdict, measurements, message):
    from harness.runner import PointResult
    point = PvtPoint(CORNERS[meta["corner"]], float(meta["temp_c"]), float(meta["vdd"]))
    return PointResult(point=point, status="ok" if verdict == "ok" else "error", measurements=measurements,
                       message=message, missing=[])


def control_evidence(measurements: dict) -> list[str]:
    """Measured outcomes that demonstrate the effect of shorting the resistor."""
    outcomes = (("locked", lambda m: m.get("locked") == 0, "failed pre-step L4"),
                ("lock_hold", lambda m: m.get("lock_hold") is not None and m["lock_hold"] < gen_tb.LOCK_HOLD,
                 f"did not sustain L4 for {gen_tb.LOCK_HOLD * 1e6:g} us before the step"),
                ("post_lost", lambda m: m.get("post_lost") == 1, "sustained loss before hold-off"),
                ("ringing", lambda m: m.get("ringing") == 1, "ringing in the step response"))
    return [reason for _, seen, reason in outcomes if seen(measurements)]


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
    jobs = results.get("job_ids") or [results.get("job_id") or results.get("job") or next(
        (s.get("job_id") for s in (results.get("fleet") or {}).get("shards", [])), None)]
    expected_stamp = results.get("models", {}).get("pdk_expect", {}).get("stamp_sha256")
    worker = results.get("environment", {}).get("pdk") or {}
    return [f"# {identifier} -- {title}", "",
            "**Status**: " + ("pass" if campaign_passes(group, results) else "fail"),
            f"**Experiment**: {GROUPS[group][0]}",
            "**Claim**: None. Schematic clock-multiplier bench for DR-0005.", "",
            *dut_provenance(results),
            f"- Submitted request SHA-256: {results.get('request_sha256') or 'not recorded'}.",
            f"- Fleet jobs: {', '.join(f'`{j}`' for j in jobs if j)}, ngspice-{results.get('engine') or 'unknown'}.",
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
    if unit["status"] != "ok" and not unit.get("measurements"):
        return f"simulation error: {unit['message']}"
    failures = unit["failures"]
    m = unit["measurements"]
    if negative:
        verdict = ", ".join(control_evidence(m)) or "negative control failed (no measured loss of lock or ringing)"
    elif failures:
        verdict = "; ".join(report.describe_failure(f) for f in failures)
    else:
        verdict = "free-running" if free else "in lock"
    if unit["status"] != "ok":
        # readings kept from a transient that stopped after the reference step
        verdict += f" [transient stopped after the step: {unit['message'].split('. simulator diagnostic')[0]}]"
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
    lines += ["R=0 units short the damping resistor. Lock time is the time from the reset release to "
              "the start of the final interval before the reference step in which every comparison slot "
              "pairs within 2 ns with no slip, every 256-period CLK0 mean is within 500 ppm and no pump "
              f"pulse is wide; the hold is that interval's length, and lock requires at least "
              f"{gen_tb.LOCK_HOLD * 1e6:g} us of it. VCTL, ripple, pump biases, supply current and phase "
              "spacing refer to the final 64 comparison cycles before the step. On an unlocked unit "
              "these characterize the observed bias point. The model uses the measured UP and DN current "
              "plateaus at that bias. A negative settling-time sentinel in the raw data means the "
              "observation window ended before settling. Units suffixed _floor start at 0.9 V with a "
              f"{gen_tb.T_STEP_SLOW * 1e6:g} us step time; the others start at the estimated lock point "
              f"with a {gen_tb.T_STEP * 1e6:g} us one.", "",
              "| unit | start (V) | lock time (µs) | hold (µs) | last wide pulse after reset (µs) | "
              "phase mean / max (ns) | VCTL (V) | ripple (mV) | f err (ppm) | overshoot (ns) | "
              "5% settling (µs) | Kvco (MHz/V) | R (kΩ), C1, C2 (pF) | UP / DN (µA) | IDD (µA) | "
              "spacing error (ps) | Sᵢ at 10 MHz (A²/Hz) | UP / DN model (kHz, ζ) | verdict |",
              "|" + "---|" * 19]
    for uid in expected_units("lock", results):
        unit = results["units"].get(uid)
        negative = uid.startswith("rzero_")
        verdict = unit_verdict(unit, negative=negative)
        if not unit or not unit["measurements"]:
            lines.append("| " + " | ".join([uid, *(["—"] * 17), verdict]) + " |")
            continue
        m = unit["measurements"]
        settle = reading(m, "t_settle", 1e6)
        if m.get("n_ok") == 0:
            window = m.get("settle_window", m.get("t_settle"))
            settle = (f"did not settle within {window * 1e6:g} µs" if window and window > 0
                      else "did not settle within the observation window")
        pulse_end = "n/a" if m.get("t_wide_last") == -1 else reading(m, "t_wide_last_rel", 1e6)
        cols = [uid, _f(unit["options"].get("vc_start")), reading(m, "lock_time", 1e6), reading(m, "lock_hold", 1e6),
                pulse_end,
                f"{reading(m, 'dt0_mean', 1e9)} / {reading(m, 'dt0_maxabs', 1e9)}",
                reading(m, "vctl_avg"), reading(m, "vctl_pp", 1e3), reading(m, "f_err_ppm"),
                reading(m, "e_pos", 1e9), settle, reading(m, "kvco", 1e-6),
                ", ".join(("0" if negative else reading(m, "r_lf", 1e-3),
                           reading(m, "c1", 1e12), reading(m, "c2", 1e12))),
                f"{reading(m, 'i_up', 1e6)} / {reading(m, 'i_dn', 1e6)}", reading(m, "i_dd", 1e6),
                reading(m, "perr", 1e12), reading(m, "s_in_10m"), model_columns(m, negative), verdict]
        lines.append("| " + " | ".join(cols) + " |")
    return "\n".join(lines) + "\n"


def noise_record(results: dict, identifier: str | None = None) -> str:
    lines = record_header("noise", "noise calibration of the delay cell at the lock points (DR-0005)", results,
                          identifier or record_id(results.get("head", "unknown")))
    lines += [
        "Method: the lock bench up to the reference step, then `.noise` of one delay cell at the "
        "locked VCTL and input common mode (means over the last 64 comparison cycles), across its "
        "differential port. Flicker is the sum of the seven MOSFETs' `.1overf` output powers, "
        "referred to the port by the gain of the total; thermal is the total less that. Nothing is "
        "fitted in the split. Errors reported: closure (largest departure of the per-device sum from "
        "the total, 1 MHz to 1 GHz); thermal flatness (S_th at 1 and 100 MHz against 10 MHz); and, "
        "for the power law `S_fl(f) = S_fl(1 MHz) (f/1 MHz)^-alpha` the jitter bench synthesizes, "
        "its departure from the simulated flicker density at 10 MHz and the synthesis ripple over "
        f"{gen_tb.FL_BAND[0]:g} to {gen_tb.FL_BAND[1]:g} Hz. The split is as good as the PDK's noise "
        "model; it is not checked against silicon. It is the cell at one balanced DC bias, not over "
        "the switching cycle, and the differential port rejects the tail transistor's noise.", "",
        "Densities in A^2/Hz across the port.", "",
        "| unit | VCTL (V) | input CM (V) | S total 10 MHz | S_th 1 MHz | S_th 10 MHz | S_th 100 MHz | "
        "S_fl 1 MHz | S_fl 10 MHz | S_fl 100 MHz | flicker share 10 MHz | alpha | law error 10 MHz | "
        "synthesis ripple | closure | verdict |", "|" + "---|" * 16]
    for uid in expected_units("noise", results):
        unit = results["units"].get(uid)
        verdict = unit_verdict(unit)
        if not unit or not unit["measurements"]:
            lines.append("| " + " | ".join([uid, *(["-"] * 14), verdict]) + " |")
            continue
        # A run that failed or aborted may hold only some readings.
        m = unit["measurements"]
        if unit["status"] != "ok":
            verdict = f"simulation error: {unit['message']}"
        have = m.keys().__ge__
        share = alpha = law = ripple = "n/a"
        if have({"s_fl_10m", "s_in_10m"}) and m["s_in_10m"] > 0:
            share = f"{100 * m['s_fl_10m'] / m['s_in_10m']:.1f} %"
        if have({"s_fl_1m", "s_fl_100m"}) and min(m["s_fl_1m"], m["s_fl_100m"]) > 0:
            exponent = gen_tb.flicker_alpha(m["s_fl_1m"], m["s_fl_100m"])
            alpha = f"{exponent:.3f}"
            ripple = f"{100 * gen_tb.flicker_error(m['s_fl_1m'], m['s_fl_100m']):.1f} %"
            if m.get("s_fl_10m", 0) > 0:
                law = f"{100 * (m['s_fl_1m'] * 10 ** -exponent / m['s_fl_10m'] - 1):+.2f} %"
        cols = [uid, reading(m, "vctl_avg", digits=7), reading(m, "vin_op", digits=6),
                *[reading(m, name) for name in ("s_in_10m", "s_th_1m", "s_th_10m", "s_th_100m",
                                                "s_fl_1m", "s_fl_10m", "s_fl_100m")],
                share, alpha, law, ripple,
                reading(m, "closure", digits=2), "locked" if verdict == "in lock" else verdict]
        lines.append("| " + " | ".join(cols) + " |")
    return "\n".join(lines) + "\n"


def t_interval(values: list[float]) -> tuple[float, float | None]:
    """The mean and the half-width of its two-sided 95 % Student-t interval."""
    n = len(values)
    mean = sum(values) / n
    if n < 2 or n - 1 > len(T975):
        return mean, None
    s = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    return mean, T975[n - 2] * s / math.sqrt(n)


def qualified(unit: dict) -> bool:
    """Whether a realization enters the allocation statistics: a clean run whose
    scored window met L4. A locked window over budget stays in."""
    return unit.get("status") == "ok" and unit.get("measurements", {}).get("locked") == 1


def split_noise(results: dict) -> bool:
    """Whether the submitted jitter units carry separate flicker sources."""
    return any(unit.get("options", {}).get("flicker") for unit in results.get("units", {}).values())


def noise_model(results: dict) -> str:
    """The injection model of the submitted decks, from their frozen options."""
    if not split_noise(results):
        return ("Across each delay cell's differential port the submitted decks inject one white "
                "current of the listed density and no separate flicker source (the earlier "
                "submissions took the total 10 MHz density, flicker included, for it).")
    calibration = results.get("calibration") or {}
    source = (f"noise record `{calibration['noise_record']}`" if calibration.get("noise_record")
              else "a noise record the submission did not name")
    return ("Across each delay cell's differential port the submitted decks inject a white current "
            "at the thermal density and, separately, filtered flicker currents (one per decade), "
            f"calibrated from {source}.")


def locked_values(source: dict, tag: str, name: str) -> list[float]:
    """``name`` in ps of every qualified realization at ``tag`` that ``source``
    itself holds, in realization order: the collector's plan plays no part."""
    pattern = re.compile(rf"jit_{re.escape(tag)}_r(\d+)")
    found = sorted((int(m.group(1)), unit) for uid, unit in source.get("units", {}).items()
                   if (m := pattern.fullmatch(uid)))
    return [unit["measurements"][name] * 1e12 for _, unit in found
            if qualified(unit) and unit["measurements"].get(name) is not None]


def point_interval(results: dict, tag: str, name: str) -> tuple[list[float], float, float | None, list[float], float, float | None]:
    """Per-realization values of ``name`` (ps) at ``tag``, their mean and
    interval, and the same for ``jit8_rms``."""
    pp, rms = locked_values(results, tag, name), locked_values(results, tag, "jit8_rms")
    pp_mean, pp_half = t_interval(pp) if pp else (float("nan"), None)
    rms_mean, rms_half = t_interval(rms) if rms else (float("nan"), None)
    return pp, pp_mean, pp_half, rms, rms_mean, rms_half


def jitter_record(results: dict, identifier: str | None = None) -> str:
    lines = record_header("jitter", "jitter of the 125 MHz clock (DR-0005)", results,
                          identifier or record_id(results.get("head", "unknown")))
    white_sigma_heading = "thermal σ (A)" if split_noise(results) else "white σ (A)"
    lines += ["CLK0 residuals use a fitted grid over 2047 periods. Only an L4-qualified "
              "window measures locked jitter and enters the statistics. The oscillator allocation "
              "is 0.30 ns p-p of the 1.4 ns MDI limit. Schematic, multiplier-only evidence. "
              + noise_model(results) + " The tail transistor's noise does not appear at the "
              "differential port and is not included, so these figures do not decide the full "
              "oscillator allocation. Each point has "
              "independent noise realizations (seeds JIT_SEED + 0..), and the interval is the "
              "two-sided 95 % Student-t interval of the mean over them, with n - 1 degrees of "
              "freedom; the peak-to-peak residual of one 2047-period window is itself a random "
              "variable, so the per-realization values are listed beside it.", "",
              "At TT, floor is the zero-current control, fine repeats the nominal realization "
              "at reltol 1e-4 against the nominal 1e-3 (the adaptive step, not the maximum "
              "timestep, sets the step count), floorfine is the floor at that tolerance, and "
              "free holds the detector in reset and both filter nodes at the start bias. "
              "The ss decks run at reltol 1e-4: at 1e-3 the simulator stopped 8 to 11 us "
              "into the pull-in with a timestep too small at the pump output node (jobs "
              "klt-sim-6520c702a502, the first launch).", "",
              f"| unit | seed | reltol | max step (ps) | {white_sigma_heading} | window p-p (ps) | rms (ps) | "
              "cycle rms (ps) | fitted period offset (ps) | L4 period error (ppm) | "
              "max phase error (ns) | slip violations | VCTL (V) | verdict |", "|" + "---|" * 14]
    for uid in expected_units("jitter", results):
        unit = results["units"].get(uid)
        verdict = unit_verdict(unit, free=uid.startswith("free_"))
        if not unit or not unit["measurements"]:
            lines.append("| " + " | ".join([uid, *(["—"] * 12), verdict]) + " |")
            continue
        m, opt = unit["measurements"], unit["options"]
        cols = [uid, str(opt.get("seed", "not recorded")), str(opt.get("reltol", gen_tb.RELTOL)),
                reading(opt, "tmax", 1e12), reading(opt, "na"),
                reading(m, "jit8_pp", 1e12), reading(m, "jit8_rms", 1e12),
                reading(m, "per_rms", 1e12), reading(m, "per_fit_ps"), reading(m, "f_err_ppm"),
                reading(m, "phase_max", 1e9) if m.get("phase_max", -1) >= 0 else "n/a",
                reading(m, "slips"), reading(m, "vctl_avg"), verdict]
        lines.append("| " + " | ".join(cols) + " |")
    lines += ["", "## Peak-to-peak residual over the realizations, with its 95 % interval", "",
              "| point | realizations | p-p per realization (ps) | mean p-p (ps) | 95 % interval (ps) | "
              "mean rms (ps) | 95 % interval (ps) | against 0.30 ns |", "|" + "---|" * 8]
    for corner, temp, vdd, ref, _ in gen_tb.JIT_POINTS:
        tag = PvtPoint(CORNERS[corner], float(temp), float(vdd)).corner_id
        pp, pp_mean, pp_half, rms, rms_mean, rms_half = point_interval(results, tag, "jit8_pp")
        if not pp:
            lines.append(f"| {tag} | 0 | — | — | — | — | — | no locked realization |")
            continue
        verdict = allocation_verdict(pp, pp_mean, pp_half)
        lines.append(f"| {tag} | {len(pp)} | {', '.join(f'{v:.1f}' for v in pp)} | {pp_mean:.1f} | "
                     f"{'±' + format(pp_half, '.1f') if pp_half is not None else 'n/a'} | "
                     f"{rms_mean:.2f} | {'±' + format(rms_half, '.2f') if rms_half is not None else 'n/a'} | "
                     f"{verdict} |")
    lines += injected_table(results) + comparison_table(results)
    return "\n".join(lines) + "\n"


def allocation_verdict(values: list[float], mean: float, half: float | None) -> str:
    """Where the interval of the mean p-p (ps) lies against the 300 ps
    allocation; when it straddles, the realizations needed at this scatter."""
    if half is None:
        return "no interval"
    if mean + half < 300:
        return "wholly below"
    if mean - half > 300:
        return "wholly above"
    s = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    needed = next((n for n in range(len(values) + 1, 10000)
                   if T975[min(n - 2, len(T975) - 1)] * s / math.sqrt(n) < abs(mean - 300)), None)
    return "straddles; " + (f"about {needed - len(values)} more realizations needed" if needed
                            else "over 10000 realizations needed")


def injected_table(results: dict) -> list[str]:
    """What the submitted decks inject at each point, computed from the frozen
    unit options, never from the collector's current calibration constants."""
    calibration = results.get("calibration") or {}
    check = calibration.get("injection_record")
    synthesis = results.get("synthesis") or LEGACY_SYNTHESIS.get(results.get("head"), {})
    nt, poles = synthesis.get("nt_s"), synthesis.get("fl_corners_hz")
    split = split_noise(results)
    white = "thermal (white)" if split else "white (total 10 MHz density, flicker included)"
    sigma = "thermal sigma (A)" if split else "white sigma (A)"
    lines = ["", "## Injected densities (A^2/Hz across each port)", "",
             "Computed from the submitted units' options and source synthesis: white is `2 NT sigma^2`; "
             "flicker is the synthesized sum of the submitted filtered sources (sample-and-hold droop "
             "apart). " + (f"NT = {nt * 1e12:g} ps. " if nt else "The submission did not record NT. ") +
             (f"The injected spectrum against the requested one: record `{check}`." if check else
              "The submission did not name an injection check."), "",
             f"| point | {white} | flicker at 1 MHz | flicker at 100 MHz | {sigma} |",
             "|" + "---|" * 5]
    for _, _, _, ref, _ in gen_tb.JIT_POINTS:
        options = next((unit["options"] for uid, unit in results.get("units", {}).items()
                        if uid.startswith(f"jit_{ref}_r") and "na" in unit.get("options", {})), None)
        if options is None:
            lines.append(f"| {ref} | not recorded | not recorded | not recorded | not recorded |")
            continue
        weights = options.get("flicker") or ()
        flicker = ["no source" if not weights else "not recorded" if not poles else
                   f"{gen_tb.lorentzians(weights, f, tuple(poles)):.4g}" for f in (1e6, 1e8)]
        density = f"{2 * nt * options['na'] ** 2:.4g}" if nt else "not recorded"
        lines.append(f"| {ref} | {density} | {flicker[0]} | {flicker[1]} | "
                     f"{options['na']:.4g} |")
    return lines


def comparison_table(results: dict) -> list[str]:
    """This run against the previous record, which injected the total 10 MHz density as white noise."""
    path = SIM / "clk-mult-jitter" / "records" / f"{PREVIOUS_JITTER_RECORD}.json"
    if not path.is_file() or not split_noise(results):
        return []
    old = json.loads(path.read_text())
    lines = ["", f"## Against record `{PREVIOUS_JITTER_RECORD}`", "",
             "Old: the total 10 MHz density (flicker included) injected as white noise, four "
             "realizations per point. New: this record. Both count only L4-locked windows. The old "
             "record is unchanged.", "",
             "| point | old n | old mean p-p (ps) | old interval (ps) | new n | new mean p-p (ps) | "
             "new interval (ps) | old mean rms (ps) | new mean rms (ps) |", "|" + "---|" * 9]
    for corner, temp, vdd, ref, _ in gen_tb.JIT_POINTS:
        def summary(source):
            pp, rms = locked_values(source, ref, "jit8_pp"), locked_values(source, ref, "jit8_rms")
            if not pp:
                return ["0", "-", "-"], "-"
            mean, half = t_interval(pp)
            return ([str(len(pp)), f"{mean:.1f}", "n/a" if half is None else f"±{half:.1f}"],
                    f"{sum(rms) / len(rms):.2f}" if rms else "-")
        (a, a_rms), (b, b_rms) = summary(old), summary(results)
        lines.append("| " + " | ".join([ref, *a, *b, a_rms, b_rms]) + " |")
    return lines


def collect(group: str) -> int:
    results = unit_results(group)
    experiment = GROUPS[group][0]
    records = SIM / experiment / "records"
    records.mkdir(parents=True, exist_ok=True)
    identifier = record_id(results["head"])
    if group == "noise":
        identifier += "-noise"
    writer = {"noise": noise_record, "lock": lock_record, "jitter": jitter_record}[group]
    text = writer(results, identifier)
    # exclusive creation: a record is append-only evidence, never overwritten
    with (records / f"{identifier}.md").open("x") as out:
        out.write(text)
    with (records / f"{identifier}.json").open("x") as out:
        out.write(json.dumps(results, indent=1, default=str) + "\n")
    print(f"wrote {records / (identifier + '.md')}")
    for uid, r in results["units"].items():
        print(f"{uid:28s} {r['status']:7s} " + ("; ".join(report.describe_failure(f) for f in r["failures"]) or r["message"]))
    return 0 if campaign_passes(group, results) else 1


def record_pending(group: str) -> int:
    """A launch that returned no units within this step: the job ids, the staged
    decks and their digests, so a later attach can complete the record."""
    experiment = GROUPS[group][0]
    records = SIM / experiment / "records"
    records.mkdir(parents=True, exist_ok=True)
    receipt = read_submit(group)
    jobs = receipt_jobs(receipt)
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
             f"- Fleet jobs: {', '.join(f'`{j}`' for j in jobs)} (state pending at record time, {identifier[:15]} UTC).",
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
        out.write(json.dumps({"status": "pending", "job_ids": jobs, **provenance,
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
        if args[1:] and args[1:] != ["--partial"]:
            raise SystemExit(f"attach takes a group and optionally --partial, not {args[1:]}; use status while the jobs run")
        return attach(args[0], partial=bool(args[1:]))
    if command == "local":
        return local(args[0])
    if command == "collect":
        return collect(args[0])
    if command == "pending":
        return record_pending(args[0])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
