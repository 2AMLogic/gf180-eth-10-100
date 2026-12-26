#!/usr/bin/env python3
"""Stage, run and grade the 10BASE-T squelch bench (issue #66).

  python3 sim/rx-squelch/campaign.py stage
  python3 sim/rx-squelch/campaign.py submit [wait-s] # launch one request on the batch fleet, never a local grid
  python3 sim/rx-squelch/campaign.py status          # read the launched job's state
  python3 sim/rx-squelch/campaign.py attach          # wait for the job and collect its report
  python3 sim/rx-squelch/campaign.py local <unit-id> # one debug unit
  python3 sim/rx-squelch/campaign.py collect         # grade and write the record
  python3 sim/rx-squelch/campaign.py collect --local # record single local units (partial)

Units: `tran_<pvt>` and `mc_<pvt>` at the 45 M45 points and the res_ff /
res_ss passive corners (the threshold string and the loads are on-chip
resistors, spec section 2.1).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / "gf180mcuD"))

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(HERE))

from harness import batch, pdk as pdk_mod, runner, testbench as tb_mod  # noqa: E402
from harness.corners import PvtPoint, default_pvt_grid  # noqa: E402

import grade as grading  # noqa: E402

BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
RECORDS = HERE / "records"
REQUEST = "all.request.json"
#: Attachment directories under ``fleet/<job id>/``.
ATTACH_PREFIX = "attach-"
LEGACY_ARTIFACTS = "artifacts"
JOB_ID = r"klt-sim-[0-9a-f]+"
CAPACITY_REFUSALS = {"batch_no_capacity", "batch_concurrency_cap"}
PDK = "gf180mcuD"
#: Seconds klt sim keeps retrying a capacity refusal (the fleet is shared).
CAPACITY_WAIT_S = "1800"
#: Units run at once on the instance (the fleet default is cpu_count // 8).
WORKERS = 8
#: group -> (experiment, output files, per-unit timeout s)
GROUPS = {"tran": ("rx-squelch-tran", ["code.txt"], 900), "mc": ("rx-squelch-mc", [], 900)}


def points() -> list[PvtPoint]:
    return default_pvt_grid(["mos", "res_ff", "res_ss"])


def stage() -> None:
    """Compose every deck and write one request for the whole campaign (one
    fleet instance for both groups)."""
    pdk = pdk_mod.find_pdk(SIM)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    decks = []
    for group, (experiment, outputs, timeout) in GROUPS.items():
        tb = tb_mod.load(SIM / experiment / "testbench")
        staged = {}
        for path in (tb.netlist, *tb.subckts):
            shutil.copyfile(path, STAGE / path.name)
            staged[str(path)] = path.name
        for point in points():
            uid = f"{group}_{point.corner_id}"
            deck, _ = batch.relocate(runner.compose_deck(tb, pdk, point, num_threads=1), pdk, staged)
            (STAGE / f"{uid}.spice").write_text(deck)
            decks.append({"id": uid, "deck": f"stage/{uid}.spice", "outputs": outputs, "timeout_s": timeout})
    request = {"backend": "batch", "models": {"pdk": PDK}, "decks": decks,
               "options": {"threads_per_worker": 1, "max_workers": WORKERS, "require_pdk_match": True},
               "batch": {"job_timeout_s": 3500}}
    (BUILD / REQUEST).write_text(json.dumps(request, indent=1) + "\n")


def klt(cmd: list[str], stem: Path) -> int:
    """Keep both streams, including diagnostics from an interrupted client."""
    with stem.with_suffix(".log").open("w") as err, stem.with_suffix(".json").open("w") as out:
        done = subprocess.run(cmd, stdout=out, stderr=err, cwd=REPO, check=False)
    print(f"klt sim exit {done.returncode} (see {stem}.log and {stem}.json)", flush=True)
    return done.returncode


def error_envelope(stdout: str, stderr: str) -> dict:
    """klt's JSON error envelope, from stdout or from the end of stderr."""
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


def refused_launches(staged_sha256: str) -> list[dict]:
    """Confirmed earlier refusals with the same request, decks and inputs."""
    found = [json.loads(p.read_text()) for p in (BUILD / "refused").glob("klt-sim-*.json")]
    return sorted((r for r in found if r.get("staged_sha256") == staged_sha256
                   and r.get("code") in CAPACITY_REFUSALS), key=lambda r: r["refused_at"])


def submit(wait_s: str = CAPACITY_WAIT_S) -> int:
    """Only a successful submit replaces the selected job. Every attempt keeps its own logs."""
    if not (BUILD / REQUEST).is_file():
        raise SystemExit("Run stage before submit.")
    attempt = Path(tempfile.mkdtemp(prefix="submit-", dir=BUILD))
    request = attempt / REQUEST
    shutil.copyfile(BUILD / REQUEST, request)
    shutil.copytree(STAGE, attempt / "stage")
    digest = batch.request_identity(request)
    previous = refused_launches(digest)
    cmd = ["klt", "sim", str(request), "--backend", "batch", "--submit-only",
           "--wait-for-capacity", wait_s, "--format", "json", "-o", str(attempt)]
    started = time.monotonic()
    code = klt(cmd, attempt / "submit")
    if code:
        stdout = (attempt / "submit.json").read_text()
        log = (attempt / "submit.log").read_text()
        error = error_envelope(stdout, log)
        job = re.search(rf"batch job ({JOB_ID})\b", log)
        if job and error.get("code") in CAPACITY_REFUSALS:
            refused = BUILD / "refused"
            refused.mkdir(exist_ok=True)
            entry = {"job_id": job[1], "staged_sha256": digest, "code": error["code"],
                     "limit": error.get("limit"), "message": error.get("message"),
                     "refused_at": dt.datetime.now(dt.timezone.utc).isoformat()}
            path = attempt / "refusal.json"
            path.write_text(json.dumps(entry, indent=1) + "\n")
            path.replace(refused / f"{job[1]}.json")
        return code

    receipt = read_receipt(attempt / "submit.json")
    log = (attempt / "submit.log").read_text()
    refusals = len(re.findall(r"launch refused \[(?:" + "|".join(CAPACITY_REFUSALS) + r")\]", log))
    receipt.update(attempt=attempt.name, staged_sha256=digest, refused_launches=previous,
                   capacity_refusals=refusals, submit_s=round(time.monotonic() - started))
    path = attempt / "selected.json"
    path.write_text(json.dumps(receipt, indent=1) + "\n")
    path.replace(BUILD / "submit.json")
    return 0


def read_receipt(path: Path) -> dict:
    try:
        receipt = json.loads(path.read_text())
    except (OSError, ValueError):
        receipt = None
    if (not isinstance(receipt, dict) or receipt.get("status") != "submitted"
            or not re.fullmatch(JOB_ID, str(receipt.get("job_id")))):
        raise SystemExit(f"No admitted job receipt in {path}. Inspect the submit logs.")
    return receipt


def request_for(receipt: dict) -> Path:
    # Receipts written before request snapshots used the original staging directory.
    return BUILD / receipt.get("attempt", "") / REQUEST


def status() -> int:
    receipt = read_receipt(BUILD / "submit.json")
    return klt(["klt", "sim", str(request_for(receipt)), "--job-status", receipt["job_id"],
                "--format", "json"], BUILD / "status")


def artifact_dir(report: dict, fallback: Path) -> Path:
    """Where a report's unit trees are on this host.

    A schema 4 report gives ``outdir`` as ``{path, scope}``: a ``repo`` path
    is relative to the checkout holding the request, and ``external`` names
    no path (a git-ignored ``-o`` is external), so the ``--outdir`` the
    caller passed is the directory. An older report carries the absolute path.
    """
    outdir = report.get("outdir")
    if isinstance(outdir, dict):
        if outdir.get("scope") == "repo" and isinstance(outdir.get("path"), str):
            return (REPO / outdir["path"]).resolve()
        return fallback.resolve()
    return Path(outdir).resolve()


def read_job_report(path: Path, job: str, attempt: Path | None = None) -> dict:
    root = (OUT / job).resolve()
    try:
        report = json.loads(path.read_text())
        report_job = report["environment"]["remote"]["job_id"]
        outdir = artifact_dir(report, attempt or root / LEGACY_ARTIFACTS)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"No usable collected report for {job} ({exc}). Run attach.") from None
    valid_dir = outdir.name == LEGACY_ARTIFACTS or outdir.name.startswith(ATTACH_PREFIX)
    if (report_job != job or outdir.parent != root or not valid_dir
            or (attempt is not None and outdir != attempt.resolve())):
        raise SystemExit(f"Report or artifact directory does not belong to {job}")
    report["outdir"] = str(outdir)
    return report


def attach() -> int:
    """Publish the completed attempt and retain the files of earlier attempts."""
    receipt = read_receipt(BUILD / "submit.json")
    job = receipt["job_id"]
    root = OUT / job
    root.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=ATTACH_PREFIX, dir=root))
    path = dest / "report.json"
    cmd = ["klt", "sim", str(request_for(receipt)), "--backend", "batch", "--attach", job,
           "--format", "json", "-o", str(dest), "--report-out", str(path)]
    code = klt(cmd, dest / "attach")
    # KLT exits 4 for a returned deck report with errored units. A terminal
    # report still supplies partial coverage; a poll or transport failure doesn't.
    if code in (0, 4):
        report = read_job_report(path, job, dest)
        if code == 0 or report["environment"]["remote"].get("state") in ("done", "failed", "timeout"):
            # The normalized report points to this attempt even if KLT omitted the path.
            selected = dest / "selected.json"
            selected.write_text(json.dumps(report, indent=1) + "\n")
            selected.replace(root / "report.json")
    return code


def local(uid: str) -> int:
    """One unit on this host (a debug probe, never a grid)."""
    return batch.run_local(BUILD / REQUEST, uid, cwd=REPO, pdk_root=pdk_mod.find_pdk(SIM).path.parent,
                           drop_pdk_match=True, omp_threads=1)


def main(argv: list[str]) -> int:
    command, *args = argv or ["stage"]
    if command == "stage":
        stage()
        return 0
    if command == "submit":
        return submit(*args)
    if command == "status":
        return status()
    if command == "attach":
        return attach()
    if command == "local":
        return local(args[0])
    if command == "collect":
        import record
        return record.collect("--local" in args)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
