"""Run a composed PVT grid on the batch fleet through ``klt sim``.

THIS BLOCK. ``runner.run_grid`` starts one local ``ngspice -b`` per point,
which is the right thing on a developer box and the wrong thing on a shared
dispatch worker (CLAUDE.md: multi-corner grids go to the Spot fleet as a
``klt sim`` request). This module keeps the harness's per-point contract
and swaps only the executor:

1. ``compose_deck`` renders every point exactly as a local run would.
2. :func:`relocate` rewrites each deck's absolute include paths: the PDK's
   two files become ``$PDK_ROOT/<variant>/...`` (expanded on the fleet
   worker, which has the PDK baked into its image), and the run's own frozen
   inputs (fragment, shared subcircuits) are staged beside the deck and
   referenced by basename.
3. :func:`submit` writes one deck-list request and runs ``klt sim`` with
   ``--wait-for-capacity``; the fleet runs each deck verbatim, in its own
   directory, with ``ngspice -b``. The request pins the worker's expected
   PDK stamp to the SOURCES marker captured for the harness's preflight.
4. :func:`collect` takes each unit's completion verdict from the report
   (:func:`unit_verdict`), and only for a verified unit parses its captured
   stdout with the same ``parse_measurements`` a local run uses. The stream
   and the deck are copied into the evidence bundle as ``<corner-id>.log`` /
   ``.spice`` either way.
5. :func:`fleet_environment` derives the record's engine, models and
   toolchain verdict from what the *worker* reported, never from this host.

The campaign scripts (``sim/*/campaign.py``), which stage their own deck-list
requests, share four more helpers here: :func:`run_fleet` submits a staged
request with the campaign's job flags and keeps ``klt``'s streams where the
campaign names them, :func:`run_local` runs one debug unit of a staged request on this
host, :func:`run_grouped_local` is the same for a campaign that stages one
request per group and indexes them in ``units.json``, and
:func:`fleet_summary` is the portable part of a ``klt sim`` report.

Nothing here grades the electrical result: the deck ships byte-for-byte and
the harness's own checks evaluate the measurements.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from . import toolchain as toolchain_mod
from .corners import check_unique_artifact_ids
from .pdk import Pdk, find_pdk
from .runner import PointResult, _ERROR_RE, absolute_path, compose_deck, parse_measurements

KLT = "klt"
CAPACITY_WAIT_S = 600
#: Stated whole-job wall bound: the fleet's ``sim`` profile ceiling. The decks
#: run concurrently on one instance, so without it ``klt`` would bound the job
#: by the serial sum of the per-deck timeouts, far above that ceiling.
JOB_TIMEOUT_S = 3600


class BatchError(RuntimeError):
    """The fleet did not run the request; nothing was simulated."""


def pin_pdk_sources(pdk: Pdk) -> Pdk:
    """Capture the SOURCES text used for preflight, deck headers and klt's stamp."""
    if pdk.sources_snapshot:
        return pdk
    path = pdk.path / "SOURCES"
    try:
        with path.open("rb") as stream:
            # klt's sources-sha256 scheme hashes the normalized first 16 KiB.
            text = stream.read(16 * 1024).decode("utf-8", "replace")
    except OSError as exc:
        raise BatchError(f"cannot read {path} to pin the expected worker stamp: {exc}") from exc
    normalized = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").strip().split("\n"))
    if not normalized:
        raise BatchError(f"cannot pin the expected worker stamp: {path} is empty")
    return replace(pdk, sources_snapshot=normalized)


#: A campaign's scalar measurements, written by the deck itself and declared as
#: an output so that the execution receipt hashes them: the receipt need not
#: carry a digest of stdout.
SCALARS = "scalars.txt"


def with_scalars(deck: str, measure) -> str:
    """``deck`` with every measurement also appended to :data:`SCALARS`."""
    head, end, tail = deck.rpartition("\n.endc")
    if not end:
        raise SystemExit("composed deck has no .endc")
    return head + "".join(f"\n  print m_{name} >> {SCALARS}" for name in measure) + end + tail


def request_models(pdk: Pdk) -> dict:
    """Identify the worker models by the same SOURCES snapshot used for preflight."""
    stamp = hashlib.sha256(pin_pdk_sources(pdk).sources_snapshot.encode("utf-8")).hexdigest()
    return {"pdk": pdk.variant, "pdk_expect": {"stamp_sha256": stamp}}


def worker_pdk(report: dict) -> dict | None:
    """Return the worker PDK when every reported job agrees on its stamp."""
    remote = (report.get("environment") or {}).get("remote") or {}
    stamps = [((shard.get("remote") or shard).get("worker_environment") or {}).get("pdk") or {}
              for shard in remote.get("shards") or [remote]]
    stamp = stamps[0].get("stamp_sha256")
    return stamps[0] if stamp and all(pdk.get("stamp_sha256") == stamp for pdk in stamps) else None


def relocate(deck: str, pdk: Pdk, staged: dict[str, str]) -> tuple[str, list[str]]:
    """Rewrite ``deck``'s absolute include targets for the fleet.

    ``staged`` maps an absolute path among the run's frozen inputs to the
    basename it is staged under. Returns the deck text and the staged
    basenames, in first-seen order.
    """
    pdk_prefix = str(pdk.path) + os.sep
    inputs: list[str] = []

    def rewrite(match: "re.Match[str]") -> str:
        target = match.group(1)
        if target.startswith(pdk_prefix):
            replaced = f"$PDK_ROOT/{pdk.variant}/{target[len(pdk_prefix):]}"
        elif target in staged:
            replaced = staged[target]
            if replaced not in inputs:
                inputs.append(replaced)
        else:
            raise BatchError(f"deck includes {target}, which is neither in the PDK nor a frozen input")
        return f'"{replaced}"'

    text = re.sub(r'"(/[^"]+)"', rewrite, deck)
    return text, inputs


_SPICE_INCLUDE = re.compile(r"""^[ \t]*\.(?:include|inc|lib)[ \t]+("[^"\r\n]+"|'[^'\r\n]+'|\S+)""",
                            re.IGNORECASE | re.MULTILINE)


def request_identity(request_path: Path) -> str:
    """Hash a campaign request, its decks, explicit inputs and local SPICE includes.

    Keep the front-end campaign's digest order and framing so its historical
    launch records still match. The worker supplies the PDK includes.
    """
    digest = hashlib.sha256()
    seen: set[Path] = set()
    pending = deque([request_path])
    try:
        for deck in json.loads(request_path.read_text())["decks"]:
            pending.append(request_path.parent / deck["deck"])
            for item in deck.get("inputs", []):
                source = item["path"] if isinstance(item, dict) else item
                pending.append(request_path.parent / source)
    except (OSError, ValueError, KeyError, TypeError):
        pending = deque([request_path])  # Identify an unreadable request by its bytes alone.
    while pending:
        path = pending.popleft().resolve()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        data = path.read_bytes()
        digest.update(f"{path.name}\0{len(data)}\0".encode() + data)
        for match in _SPICE_INCLUDE.finditer(data.decode("utf-8", errors="replace")):
            target = match[1].strip("\"'")
            if not target.startswith(("$", "/")):
                pending.append(path.parent / target)
    return digest.hexdigest()


def run_grid_batch(
    tb, pdk: Pdk, points, workdir: Path, log_dir: Path | None, timeout_s: int = 600,
    capacity_wait_s: int = CAPACITY_WAIT_S, num_threads: int = 1,
) -> tuple[list[PointResult], dict]:
    """The batch-fleet counterpart of ``runner.run_grid``.

    ``workdir`` holds the request and the relocated decks; ``log_dir`` (the
    evidence bundle) receives each point's stream and deck. Returns the
    results in grid order and the fleet's report envelope.
    """
    check_unique_artifact_ids(points)
    workdir = absolute_path(workdir)
    log_dir = None if log_dir is None else absolute_path(log_dir)
    workspace = Path(tempfile.mkdtemp(prefix="batch-", dir=workdir))
    decks_dir = workspace / "decks"
    decks_dir.mkdir()
    staged: dict[str, str] = {}
    for path in (tb.include_path, *tb.subckt_paths):
        staged[str(absolute_path(path))] = path.name
        shutil.copyfile(path, decks_dir / path.name)
    request, decks = build_request(tb, pdk, points, decks_dir, staged, timeout_s, num_threads)
    request_path = workspace / "request.json"
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    report = submit(request_path, workspace / "out", capacity_wait_s, pdk_root=pdk.path.parent)
    units = {unit.get("id"): unit for unit in report.get("units") or []}
    results = collect(
        tb, points, decks, units, workspace / "out", log_dir,
        report_error=_report_error(report),
    )
    return results, report


def build_request(
    tb, pdk: Pdk, points, decks_dir: Path, staged: dict[str, str], timeout_s: int,
    num_threads: int,
) -> tuple[dict, dict[str, str]]:
    """Write every point's relocated deck into ``decks_dir`` and return the
    ``klt sim`` deck-list request (saved beside ``decks_dir``) and the deck
    paths by corner id."""
    pdk = pin_pdk_sources(pdk)
    units = []
    decks: dict[str, str] = {}
    for point in points:
        deck, _ = relocate(
            compose_deck(tb, pdk, point, num_threads=num_threads), pdk, staged
        )
        deck_path = decks_dir / f"{point.corner_id}.spice"
        deck_path.write_text(deck)
        decks[point.corner_id] = str(deck_path)
        # No ``inputs``: ``klt`` stages a relative include found beside the
        # deck by itself, and a declared input that the deck includes makes
        # the worker's PDK stamp ``not_comparable`` (stamp_scope_image).
        units.append({
            "id": point.corner_id,
            "deck": f"{decks_dir.name}/{deck_path.name}",
            "timeout_s": timeout_s,
        })
    request = {
        "backend": "batch",
        "models": request_models(pdk),
        "decks": units,
        # No ``options.threads_per_worker``: each deck already pins its own
        # ``set num_threads`` in its control block (compose_deck), and the
        # request option needs a fleet runner >= 0.10.8, which the published
        # image (0.10.0) predates, so under the client's default
        # ``runner_version_check: enforce`` it refuses the submit before launch.
        "options": {"require_pdk_match": True},
        # One instance for the whole grid (sharding asks the fleet for one per
        # slice, which a busy fleet refuses). A bound that does not fit the
        # ceiling is refused before anything is uploaded.
        "batch": {"job_timeout_s": JOB_TIMEOUT_S, "job_ceiling_check": "enforce"},
    }
    return request, decks


def submit(
    request_path: Path, outdir: Path, capacity_wait_s: int, pdk_root: Path | None = None
) -> dict:
    """Run ``klt sim`` on ``request_path`` and return its report envelope.

    ``pdk_root`` is the parent of the PDK variant the harness resolved. It
    goes to ``klt`` as ``$PDK_ROOT`` for local discovery. The request itself
    carries the expected stamp for collection.
    """
    report_path = absolute_path(request_path.parent / "report.json")
    command = [
        KLT, "sim", str(absolute_path(request_path)), "--wait-for-capacity", str(capacity_wait_s),
        "-o", str(absolute_path(outdir)), "--report-out", str(report_path), "--format", "json",
    ]
    print("submitting to the batch fleet: " + " ".join(command[:4]) + " ...", flush=True)
    env = {**os.environ, "PDK_ROOT": str(pdk_root)} if pdk_root is not None else None
    proc = subprocess.run(command, capture_output=True, text=True, check=False, env=env)
    if not report_path.is_file():
        raise BatchError(
            f"klt sim exited {proc.returncode} without a report:\n{proc.stderr[-2000:]}\n{proc.stdout[-2000:]}"
        )
    report = json.loads(report_path.read_text())
    report["_klt_exit"] = proc.returncode
    return report


def run_fleet(
    request_path: Path, cwd: Path, *, outdir: Path, report_path: Path, transcript: Path,
    stdout_path: Path, job_flags: Sequence[str] = (), label: str = "", append: bool = False,
    announce: bool = True,
) -> tuple[int, str]:
    """Run a campaign's staged request on the batch fleet.

    The campaign's ``submit`` keeps its scheduling and resume policy in
    ``job_flags``, the ``klt sim`` options it adds (``--max-units-per-job``,
    ``--max-concurrent-jobs``, ``--resume``), and names where the run goes;
    this function owns the command prefix, the output flags and the capture.
    The units land in ``outdir``, the report in ``report_path``, ``klt``'s
    stderr in ``transcript`` (replaced, or extended with ``append``) and its
    stdout in ``stdout_path``. ``label`` names the run on the console line; a
    campaign that prints its own line passes ``announce=False``.

    Returns ``klt``'s exit code and the stderr of this run alone, so an
    appended transcript does not report an earlier launch's error; bytes that
    do not decode are replaced there and kept as written in the file. Unlike
    :func:`submit`, a run that leaves no report is not raised.
    """
    command = [
        KLT, "sim", str(request_path), "--backend", "batch", "--wait-for-capacity", str(CAPACITY_WAIT_S),
        *job_flags, "--format", "json", "-o", str(outdir), "--report-out", str(report_path),
    ]
    with open(transcript, "a+" if append else "w+", errors="replace") as fh:
        offset = fh.tell()
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=fh, text=True, cwd=cwd, check=False)
        fh.seek(offset)
        said = fh.read()
    stdout_path.write_text(done.stdout)
    if announce:
        print(" ".join(filter(None, ("klt sim", label, f"exit {done.returncode}; transcript {transcript}"))))
    return done.returncode, said


def run_local(
    request_path: Path, uid: str, *, pdk_root: Path | None = None, cwd: Path | None = None,
    drop_pdk_match: bool = False, omp_threads: int | None = None,
) -> int:
    """Run one staged debug unit locally and return the exit code from ``klt sim``.

    KLT resolves relative deck paths from the request's directory. Write
    ``local-<uid>.request.json`` beside the staged request and collect output
    there in ``local-<uid>/``, regardless of the subprocess working directory.
    An explicit ``pdk_root`` overrides harness PDK discovery for this run.
    ``drop_pdk_match`` removes the fleet-only ``require_pdk_match`` option from
    the local request; ``omp_threads`` pins ``OMP_NUM_THREADS`` for the child.
    """
    request_path = absolute_path(request_path)
    try:
        request = json.loads(request_path.read_text())
    except FileNotFoundError:
        raise SystemExit(f"no unit {uid!r}: {request_path.name} has not been staged") from None
    request["decks"] = [d for d in request["decks"] if d["id"] == uid]
    if not request["decks"]:
        raise SystemExit(f"no unit {uid!r}")
    if pdk_root is None:
        pdk_root = find_pdk().path.parent
    request["backend"] = "local"
    request.pop("batch", None)
    if drop_pdk_match:
        request["options"].pop("require_pdk_match", None)
    one = request_path.with_name(f"local-{uid}.request.json")
    one.write_text(json.dumps(request))
    out = request_path.parent / f"local-{uid}"
    command = [KLT, "sim", str(one), "--backend", "local", "--format", "json", "-o", str(out),
               "--report-out", str(out / "report.json")]
    env = dict(os.environ, KLT_SIM_MAX_WORKERS="1", PDK_ROOT=str(pdk_root))
    if omp_threads is not None:
        env["OMP_NUM_THREADS"] = str(omp_threads)
    proc = subprocess.run(command, capture_output=True, text=True, cwd=cwd, env=env, check=False)
    print(f"klt sim exit {proc.returncode}")
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        print(proc.stderr[-2000:])
    else:
        for unit in report.get("units") or []:
            print(unit["id"], unit["status"], unit.get("exit_code"), unit.get("duration_s"), unit.get("diagnostics"),
                  unit.get("missing_outputs"))
    return proc.returncode


def run_grouped_local(build: Path, uid: str, *, cwd: Path | None = None, drop_pdk_match: bool = False) -> int:
    """Run one debug unit of a campaign that stages one request per group.

    ``build`` holds the index ``units.json`` (unit id -> ``group``) and
    ``<group>.request.json``, both written by the campaign's ``stage`` and
    both read when called. An id the index does not name is refused before
    any request is opened; a named one goes to :func:`run_local`, which
    refuses a group whose request is not staged (a campaign may index a unit
    before it has composed that unit's deck).
    """
    meta = json.loads((build / "units.json").read_text())
    if uid not in meta:
        raise SystemExit(f"no unit {uid!r}")
    return run_local(build / f"{meta[uid]['group']}.request.json", uid, cwd=cwd, drop_pdk_match=drop_pdk_match)


def error_envelope(stdout: str, stderr: str) -> dict:
    """klt's JSON error object, from stdout first, else from stderr.

    Each stream is read whole or as its trailing JSON object (progress lines
    may precede it). Empty if neither holds a dictionary-valued ``error``.
    """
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


def _diagnostics(entry: dict) -> str:
    return "; ".join(
        f"{d.get('code')}: {d.get('message')}" for d in entry.get("diagnostics") or []
    )


def _report_error(report: dict) -> str:
    """Why the request as a whole produced no units, if the report says."""
    error = report.get("error")
    if isinstance(error, dict):
        return f"{error.get('code')}: {error.get('message')}"
    return str(error) if error else _diagnostics(report)


def unit_verdict(unit: dict | None) -> tuple[str, str]:
    """Did the fleet verify that this deck ran to completion?

    Returns ``("ok", "")`` or a non-ok status and why. The transcript is not
    the verdict: a unit cut off mid-run can leave a stream that already holds
    every ``.measure`` line.
    """
    if unit is None:
        return "error", "the fleet's report has no unit for this point"
    problems = []
    if unit.get("status") != "pass":
        problems.append(f"unit status {unit.get('status')!r}")
    if unit.get("exit_code") != 0:
        problems.append(f"exit code {unit.get('exit_code')!r}")
    if unit.get("timed_out"):
        problems.append("timed out")
    for key in ("stdout_partial", "stderr_partial"):
        if unit.get(key):
            problems.append(f"{key}: completion not verified")
    if not problems:
        return "ok", ""
    detail = _diagnostics(unit)
    return "error", ", ".join(problems) + (f" ({detail})" if detail else "")


def collect(tb, points, decks: dict[str, str], units: dict, outdir: Path,
            log_dir: Path | None, report_error: str = "") -> list[PointResult]:
    """Turn the fleet's units and streams into :class:`PointResult` rows.

    ``units`` is the report's ``units[]`` by id. A point is ``ok`` only if
    :func:`unit_verdict` verifies it and its stream holds every measurement;
    an unverified point reports no values at all.
    """
    results = []
    for point in points:
        stream = outdir / point.corner_id / "stdout.bin"
        text = stream.read_text(errors="replace") if stream.is_file() else ""
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{point.corner_id}.log").write_text(text or "no stream returned from the fleet\n")
            shutil.copyfile(decks[point.corner_id], log_dir / f"{point.corner_id}.spice")
        unit = units.get(point.corner_id)
        status, message = unit_verdict(unit)
        if unit is None and report_error:
            message = f"{message}: {report_error}"
        measurements = parse_measurements(text) if status == "ok" else {}
        if status == "ok":
            first_error = next((line.strip() for line in text.splitlines() if _ERROR_RE.match(line)), "")
            if first_error:
                status, message = "failed", first_error
            elif any(n not in measurements for n in tb.measure):
                status, message = "failed", "measurements missing from the fleet's stream"
        results.append(PointResult(
            point=point, status=status, measurements=measurements,
            missing=[n for n in tb.measure if n not in measurements], message=message,
            deck=f"{point.corner_id}.spice", log=f"{point.corner_id}.log",
            deck_path=log_dir / f"{point.corner_id}.spice" if log_dir else None,
            log_path=log_dir / f"{point.corner_id}.log" if log_dir else None,
        ))
    return results


@dataclass(frozen=True)
class WorkerPdk:
    """The models a fleet run resolved, in ``Pdk.provenance``'s shape."""

    record: dict

    def provenance(self) -> dict:
        return self.record


def worker_toolchain(report: dict, pins: dict) -> tuple[str, str, list[toolchain_mod.Drift]]:
    """Check the reported worker engine and PDK along with the harness Python."""
    env = report.get("environment") or {}
    worker = (env.get("remote") or {}).get("worker_environment") or {}
    stamp = worker.get("pdk") or {}
    words = str(stamp.get("stamp_text") or "").split()
    if words[:1] == ["open_pdks"] and len(words) > 1:
        version = words[1]
    else:
        version = words[0] if words else "unknown"
    engine = str(env.get("engine_version") or "")
    ngspice = f"ngspice-{engine}" if engine else "ngspice (version not reported)"
    python = ".".join(str(part) for part in sys.version_info[:3])
    return ngspice, version, toolchain_mod.check(version, ngspice, python, pins)


def fleet_environment(
    report: dict, pdk: Pdk, results: list[PointResult], pins: dict, allow_drift: bool
) -> tuple[list[PointResult], str, WorkerPdk, dict]:
    """The record's engine, models and toolchain verdict, from the worker.

    Returns ``(results, ngspice, pdk, toolchain_summary)``. The pins are
    re-evaluated against the worker's engine and PDK stamp; what the report
    does not state is ``unknown``, which does not satisfy a pin. Unless
    ``allow_drift``, a drifted run's ``ok`` points are demoted to errors.
    """
    env = report.get("environment") or {}
    worker = (env.get("remote") or {}).get("worker_environment") or {}
    stamp = worker.get("pdk") or {}
    ngspice, version, drifts = worker_toolchain(report, pins)
    if drifts and not allow_drift:
        reason = "fleet toolchain drift: " + "; ".join(str(d) for d in drifts)
        results = [
            replace(r, status="error", message=reason, measurements={},
                    missing=r.missing + list(r.measurements))
            if r.status == "ok" else r
            for r in results
        ]
    worker_pdk = WorkerPdk({
        "name": pdk.name,
        "path": f"{stamp.get('root')}/{stamp.get('variant')}" if stamp.get("root") else "not reported",
        "variant": stamp.get("variant") or "variant not reported",
        "version": version,
        "discovered_via": (
            f"batch worker stamp {stamp.get('stamp_scheme')} {stamp.get('stamp_sha256')}"
            if stamp.get("stamp_sha256") else "batch worker, which reported no stamp"
        ),
    })
    return results, ngspice, worker_pdk, toolchain_mod.summary(drifts, pins, allowed=allow_drift)


def fleet_summary(fleet: dict | None) -> dict | None:
    """The portable part of a ``klt sim`` report: the unit counts, the mode and
    one entry per shard (job id, state, error, instance type). ``None`` when
    nothing was submitted from this tree. A report without a shard list stands
    as its own single shard."""
    if not fleet:
        return None
    remote = (fleet.get("environment") or {}).get("remote") or {}
    shards = remote.get("shards") or [remote]
    return {"status": fleet.get("status"), "submitted": fleet.get("unit_count"), "passed": fleet.get("passed"),
            "errored": fleet.get("errored"), "timed_out": fleet.get("timed_out"), "mode": fleet.get("mode"),
            "shards": [{"job_id": sh.get("job_id"), "state": sh.get("state"), "error": (sh.get("remote") or sh).get("error"),
                        "instance_type": (sh.get("remote") or sh).get("instance_type")} for sh in shards if sh]}
