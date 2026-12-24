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
   directory, with ``ngspice -b``.
4. :func:`collect`` parses each unit's captured stdout with the same
   ``parse_measurements`` a local run uses and copies the stream and the
   deck into the evidence bundle as ``<corner-id>.log`` / ``.spice``.

Nothing here grades the electrical result: the deck ships byte-for-byte and
the harness's own checks evaluate the measurements, so a fleet record and a
local record of the same deck are the same evidence modulo the engine
instance that ran it (recorded from the fleet's report).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .corners import check_unique_artifact_ids
from .pdk import Pdk
from .runner import PointResult, _ERROR_RE, absolute_path, compose_deck, parse_measurements

KLT = "klt"
CAPACITY_WAIT_S = 600


class BatchError(RuntimeError):
    """The fleet did not run the request; nothing was simulated."""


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
    units = []
    decks: dict[str, str] = {}
    for point in points:
        deck, _ = relocate(
            compose_deck(tb, pdk, point, num_threads=num_threads), pdk, staged
        )
        deck_path = decks_dir / f"{point.corner_id}.spice"
        deck_path.write_text(deck)
        decks[point.corner_id] = str(deck_path)
        units.append({
            "id": point.corner_id,
            "deck": f"decks/{deck_path.name}",
            "inputs": [f"decks/{path.name}" for path in (tb.include_path, *tb.subckt_paths)],
            "timeout_s": timeout_s,
        })
    request = {
        "backend": "batch",
        "models": {"pdk": pdk.variant},
        "decks": units,
        "options": {"threads_per_worker": num_threads},
        # One instance for the whole grid: the worker runs the decks in its
        # own core pool, far inside the whole-job ceiling that the serial
        # bound would trip. Sharding would ask the fleet for one instance per
        # slice, which a busy fleet refuses (batch_no_capacity).
        "batch": {"job_ceiling_check": "warn"},
    }
    request_path = workspace / "request.json"
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    report = submit(request_path, workspace / "out", capacity_wait_s)
    units = {unit.get("id"): unit for unit in report.get("units", [])}
    return collect(tb, points, decks, units, workspace / "out", log_dir), report


def submit(request_path: Path, outdir: Path, capacity_wait_s: int) -> dict:
    """Run ``klt sim`` on ``request_path`` and return its report envelope."""
    report_path = absolute_path(request_path.parent / "report.json")
    command = [
        KLT, "sim", str(absolute_path(request_path)), "--wait-for-capacity", str(capacity_wait_s),
        "-o", str(absolute_path(outdir)), "--report-out", str(report_path), "--format", "json",
    ]
    print("submitting to the batch fleet: " + " ".join(command[:4]) + " ...", flush=True)
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    if not report_path.is_file():
        raise BatchError(
            f"klt sim exited {proc.returncode} without a report:\n{proc.stderr[-2000:]}\n{proc.stdout[-2000:]}"
        )
    report = json.loads(report_path.read_text())
    report["_klt_exit"] = proc.returncode
    return report


def collect(tb, points, decks: dict[str, str], units: dict, outdir: Path,
            log_dir: Path | None) -> list[PointResult]:
    """Turn the fleet's per-unit streams into :class:`PointResult` rows.

    ``units`` is the report's ``units[]`` by id: a unit the fleet never ran
    carries its diagnostic there (``batch_no_capacity`` and the like), which
    becomes the point's message.
    """
    results = []
    for point in points:
        unit_dir = outdir / point.corner_id
        stream = unit_dir / "stdout.bin"
        text = stream.read_text(errors="replace") if stream.is_file() else ""
        diagnostics = "; ".join(
            f"{d.get('code')}: {d.get('message')}" for d in units.get(point.corner_id, {}).get("diagnostics", [])
        )
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{point.corner_id}.log").write_text(text or "no stream returned from the fleet\n")
            shutil.copyfile(decks[point.corner_id], log_dir / f"{point.corner_id}.spice")
        measurements = parse_measurements(text)
        first_error = next((line.strip() for line in text.splitlines() if _ERROR_RE.match(line)), "")
        if not stream.is_file():
            status, message = "error", diagnostics or "the fleet returned no stream for this point"
        elif first_error:
            status, message = "failed", first_error
        elif any(n not in measurements for n in tb.measure):
            status, message = "failed", "measurements missing from the fleet's stream"
        elif stream.is_file() and not stream.with_name("stderr.bin").is_file():
            status, message = "failed", ""
        else:
            status, message = "ok", ""
        results.append(PointResult(
            point=point, status=status, measurements=measurements,
            missing=[n for n in tb.measure if n not in measurements], message=message,
            deck=f"{point.corner_id}.spice", log=f"{point.corner_id}.log",
            deck_path=log_dir / f"{point.corner_id}.spice" if log_dir else None,
            log_path=log_dir / f"{point.corner_id}.log" if log_dir else None,
        ))
    return results
