#!/usr/bin/env python3
"""Stage, run and grade the 10BASE-T squelch bench (issue #66).

  python3 sim/rx-squelch/campaign.py stage
  python3 sim/rx-squelch/campaign.py submit          # one request to the batch fleet, never a local grid
  python3 sim/rx-squelch/campaign.py local <unit-id> # one debug unit
  python3 sim/rx-squelch/campaign.py collect         # grade and write the record
  python3 sim/rx-squelch/campaign.py collect --local # record single local units (partial)

Units: `tran_<pvt>` and `mc_<pvt>` at the 45 M45 points and the res_ff /
res_ss passive corners (the threshold string and the loads are on-chip
resistors, spec section 2.1).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / "gf180mcuD"))

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(HERE))

from harness import batch, pdk as pdk_mod, runner, testbench as tb_mod  # noqa: E402
from harness.corners import PvtPoint, resolve_corners, supply_points  # noqa: E402

import grade as grading  # noqa: E402

BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
RECORDS = HERE / "records"
PDK = "gf180mcuD"
#: Seconds klt sim keeps retrying a capacity refusal (the fleet is shared).
CAPACITY_WAIT_S = "1800"
#: Units run at once on the instance (the fleet default is cpu_count // 8).
WORKERS = 8
#: group -> (experiment, output files, per-unit timeout s)
GROUPS = {"tran": ("rx-squelch-tran", ["code.txt"], 900), "mc": ("rx-squelch-mc", [], 900)}


def points() -> list[PvtPoint]:
    return [PvtPoint(corner, temp, vdd)
            for corner in resolve_corners(["mos", "res_ff", "res_ss"])
            for temp in (-40.0, 27.0, 125.0) for vdd in supply_points(3.3, 0.1)]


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
    (BUILD / "all.request.json").write_text(json.dumps(request, indent=1) + "\n")


def submit() -> int:
    cmd = ["klt", "sim", str(BUILD / "all.request.json"), "--backend", "batch",
           "--wait-for-capacity", CAPACITY_WAIT_S, "--format", "json", "-o", str(OUT),
           "--report-out", str(BUILD / "report.json")]
    with open(BUILD / "transcript.log", "w") as fh:
        done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=fh, text=True, cwd=REPO, check=False)
    (BUILD / "stdout.json").write_text(done.stdout)
    print(f"klt sim exit {done.returncode}", flush=True)
    return done.returncode


def local(uid: str) -> int:
    """One unit on this host (a debug probe, never a grid)."""
    group = uid.split("_")[0]
    request = json.loads((BUILD / "all.request.json").read_text())
    request["decks"] = [d for d in request["decks"] if d["id"] == uid]
    request["backend"] = "local"
    request.pop("batch")
    request["options"].pop("require_pdk_match")
    path = BUILD / f"local-{uid}.request.json"
    path.write_text(json.dumps(request))
    out = BUILD / f"local-{uid}"
    env = dict(os.environ, KLT_SIM_MAX_WORKERS="1", OMP_NUM_THREADS="1",
               PDK_ROOT=str(pdk_mod.find_pdk(SIM).path.parent))
    done = subprocess.run(["klt", "sim", str(path), "--backend", "local", "--format", "json", "-o", str(out),
                           "--report-out", str(out / "report.json")], capture_output=True, text=True,
                          cwd=REPO, env=env, check=False)
    print(f"klt sim exit {done.returncode}")
    if not done.stdout.strip():
        print(done.stderr[-2000:])
        return done.returncode
    for unit in json.loads(done.stdout).get("units", []):
        print(unit["id"], unit["status"], unit.get("exit_code"), unit.get("duration_s"), unit.get("diagnostics"))
    return done.returncode


def find_unit(uid: str, name: str, local: bool = False) -> Path | None:
    root = BUILD / f"local-{uid}" if local else OUT
    found = sorted(root.rglob(f"{uid}/{name}"))
    return found[-1] if found else None


def main(argv: list[str]) -> int:
    command, *args = argv or ["stage"]
    if command == "stage":
        stage()
        return 0
    if command == "submit":
        return submit()
    if command == "local":
        return local(args[0])
    if command == "collect":
        import record
        return record.collect("--local" in args)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
