#!/usr/bin/env python3
"""Stage, run and grade the receive front end channel benches (issue #55).

The harness composes the decks (sim/harness/runner.compose_deck: the same
tb.json, fragment, PDK sections and PVT parameters a local `run` would use);
this script only adds what the fleet needs and what the benches grade:

  stage    compose one deck per unit into sim/rx-front-end/_build/stage/ and
           write one `klt sim` deck-list request per group beside them
           (`line`, `full`, `ac`, `term`, and `replay` with its
           `nominal` subset once the line group's pin
           waveforms are in). The decks' includes are relocated for
           transport (sim/harness/batch.relocate): PDK files become
           $PDK_ROOT/gf180mcuD/... and every repo file is staged by basename.
  submit   `klt sim <request> --backend batch --wait-for-capacity 600`: the
           batch fleet, never a local ngspice grid on a dispatch host.
           `--resume` re-launches only the shards a capacity refusal left
           unlaunched (the shard map under _build/fleet/ is retained); an
           earlier launch's report and transcript are kept beside the new
           ones (``<stem>.attempt<k>.<ext>``) and the record lists every launch.
           A resume refused for capacity leaves the units graded under the
           earlier report of the same request; any other launch without a
           report grades nothing from an earlier one.
  attach   collect what finished fleet jobs of a group's request ran into
           _build/ (`klt sim <request> --attach <job id>`: nothing is staged,
           uploaded or launched) and write their reports, merged, as the
           group's, so that a host with an empty _build/ grades the fleet's
           own trees of an earlier launch, or resumes past them. A job is
           attached with the decks it was submitted with; one that did not
           finish is skipped, since attaching waits for it.
  collect  grade every unit under _build/ and write the append-only record
           under sim/rx-front-end/records/. A unit tree is graded only when
           klt's ``unit.json`` in it names that unit, its deck and the includes
           staged now (by SHA-256), those still equal the checked-out files
           they were staged from in this checkout (as do its manifest and, for
           a replay, the line waveform), the run succeeded, its outputs are
           the recorded ones and every declared measurement is there: a ``_build/`` left from another netlist grades
           nothing, and the record says so. The fleet launches and a local
           debug point are each judged on their own report and tree.
  rerender write a superseding record from a committed record's graded units
           (a wording or formatting fix; no simulation, no re-grading).
  local    one debug point locally (allowed: a single unit, never a grid).

  python3 sim/rx-front-end/campaign.py stage
  python3 sim/rx-front-end/campaign.py submit <group> ... [--resume]
  python3 sim/rx-front-end/campaign.py attach <group> <job id> ...
  python3 sim/rx-front-end/campaign.py collect [--note "..."]
  python3 sim/rx-front-end/campaign.py local <unit-id>

Units (the line benches do not contain the DUT, so a design change does not
re-run them on an unchanged channel), in two stages because a 100 m deck with the channel in it costs half
an hour of one core: `line0` / `line50` / `line100` drive the launch through
the channel (none, 50 m, 100 m) and the DUT's RX magnetics once, with a fixed
capacitor for the DUT's gate loading, and bring the differential pin voltage
home as `pin.txt` (rx-fe-line-*); the channel, magnetics and termination are
linear and independent of the PVT point, so `r<len>m_<pvt>` replay that
waveform (scaled to the launch level, rx-fe-replay) into the front end at
every PVT point, with the four boost codes and one sabotaged instance in the
deck, and at tt / 27 C / 3.30 V also at 0.95 and 1.05 V peak and 50 m.
`full0m_tt` / `full100m_tt` keep the channel and the DUT in one deck
(rx-fe-direct, rx-fe-chan) at tt / 27 C / 3.30 V and are the check of the
replay. `ac_<pvt>` is the 45-point equalizer AC grid (rx-fe-ac-grid, the #49
bench's fragment); `term100_<pvt>` / `term10_<pvt>` the section 6.6 RX fixture
at 3.63 V with the 1.05 V MLT-3 and the 2.80 V Manchester launch.
"""

from __future__ import annotations

import argparse
import ast
import dataclasses
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

#: The pinned open_pdks build (sim/toolchain.json) sits beside the fleet's on
#: this host under ~/.ciel; the harness resolves it by this override first.
os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / "gf180mcuD"))

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import batch  # noqa: E402
from harness import pdk as pdk_mod  # noqa: E402
from harness import report, runner, testbench as tb_mod  # noqa: E402
from harness.corners import PvtPoint, default_pvt_grid, resolve_corners  # noqa: E402
from measure import rx_eye as eye  # noqa: E402
from measure import rx_pattern as pat  # noqa: E402

sys.path.insert(0, str(HERE))
import gen_benches as gen  # noqa: E402

#: The generator's bytes as imported: what composes the replay decks.
GEN_BYTES = Path(gen.__file__).read_bytes()

EXPERIMENTS = {"line": None, "full": None, "ac": "rx-fe-ac-grid", "term": "rx-fe-terminal", "replay": "rx-fe-replay"}
LINE_EXPERIMENTS = {0: "rx-fe-line-direct", 50: "rx-fe-line-chan", 100: "rx-fe-line-chan"}
FULL_EXPERIMENTS = {0: "rx-fe-direct", 100: "rx-fe-chan"}
LENGTHS = (0, 100)
BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
#: Per-job reports, streams and logs of ``attach``, kept beside the merged one.
ATTACH = BUILD / "attach"
RECORDS = HERE / "records"
#: klt's refusal to attach a job to a request that does not name exactly the
#: decks the job was submitted with; its message lists them.
ATTACH_MISMATCH = "attach_request_mismatch"
RAN_DECKS = re.compile(r"ran decks (\[[^\]]*\]) but this request declares")
#: Refusals the fleet makes before it admits anything, after the capacity wait.
CAPACITY_REFUSALS = ("batch_no_capacity", "batch_concurrency_cap")
#: klt's code for a launch it gave up confirming: not a refusal, since the job may still start.
LAUNCH_UNKNOWN = "batch_launch_unknown"
#: What the record says of a launch whose passed units all left trees of
#: another staging (``collect`` grades none of them); ``launch`` keeps the
#: summary of the launch itself.
ANOTHER_STAGING = {"status": "another staging"}
#: The refusal of a launch that stopped while waiting for capacity, before
#: the fleet gave it a verdict.
NO_VERDICT = "the launch ended without a verdict while waiting for capacity"
#: The refusal of a launch the fleet admitted (at least in part) whose outcome
#: was never reported.
UNKNOWN_OUTCOME = "the fleet admitted the launch and its outcome is unknown"
UNCONFIRMED = "the launch ended before its admission was confirmed"
#: The refusal of a launch that was submitted and left nothing that says how it went.
UNRECORDED = "the launch was submitted and its outcome was not recorded"
#: What the record says of a launch whose report file cannot be read.
UNREADABLE = {"status": "unreadable report"}
#: A transcript line showing that something of a launch was admitted.
ADMISSION = re.compile(
    r"^klt sim: shards [1-9]\d*/\d+ launched\b"
    r"|^klt(?: sim)?: batch job \S+ (?:state=|launched;|no readable status\.json)"
    r"|^klt sim: batch job \S+: (?:running|interrupted|done|failed|timeout)\b",
    re.MULTILINE,
)
#: Per-unit engine timeouts, s, by group. The whole-job bound is stated
#: separately (JOB_TIMEOUT_S) so a job may hold more units than the serial
#: bound of these would allow.
TIMEOUTS = {"line": 3300, "full": 3300, "ac": 120, "term": 600, "replay": 900}
#: The fleet's whole-job ceiling is 3600 s (sim profile); a stated bound under it.
JOB_TIMEOUT_S = 3500
#: Decks per fleet job by group. A job's units run concurrently on its
#: instance, in waves of the worker pool. The line group (the DUT-independent
#: line benches) and the full group (the two decks with the DUT in them) are
#: submitted separately; the replay grid runs 16 decks per job.
UNITS_PER_JOB = {"line": 2, "full": 2, "ac": 45, "term": 30, "replay": 16}
MAX_CONCURRENT_JOBS = {"line": 2, "full": 1, "ac": 1, "term": 1, "replay": 6}
#: The replay decks at tt / 27 C / 3.30 V, shippable alone as one job
#: (`submit nominal`): they decide the sequence criterion, and one instance is
#: granted when the six of the whole replay grid are not.
NOMINAL = "nominal"
#: Beside the staged decks: staged basename -> the file it was copied from,
#: relative to the checkout, so that a copied ``_build/`` is checked against
#: the checkout that collects it.
SOURCES = "sources.json"
#: Beside them: unit id -> what determines its deck (the manifest and bench
#: files by SHA-256, for a replay the line waveform too) and the measurements
#: a gradable run of it prints.
INPUTS = "inputs.json"
# Measurement staged into every terminal deck: the last time point simulated.
END_TIME = "t_end"
#: The DUT netlist the record hashes.
DUT = "design/netlist/eth_rx_fe.spice"
#: Worker-pool size staged per group. Without it the fleet worker's pool is
#: cpu_count // 8 -- two units at a time on the fleet's 16-vCPU instances --
#: so the 95-deck replay grid states the eight physical cores instead.
POOL = {"replay": 8}
PDK_REL = "gf180mcuD"
#: Launch peaks at tt / 27 C / 3.30 V (spec section 4.4 endpoints) and the
#: intermediate channel length, also at that point.
EXTRA_AMPS = (0.95, 1.05)
INTERMEDIATE_LEN_M = 50
#: Latency search for the grader, ns: the channel's delay is 5.35 ns per
#: metre; the search runs from 20 ns below it to 40 ns above.
NOMINAL_POINT = ("tt", 27.0, 3.3)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points() -> list[PvtPoint]:
    return default_pvt_grid("mos")


def nominal(point: PvtPoint) -> bool:
    return point.corner.name == NOMINAL_POINT[0] and point.temp_c == NOMINAL_POINT[1] and abs(point.vdd - NOMINAL_POINT[2]) < 1e-9


def nominal_unit(meta: dict) -> bool:
    point = meta["point"]
    return nominal(PvtPoint(resolve_corners([point["corner"]])[0], point["temp_c"], point["vdd"]))


def units() -> dict[str, dict]:
    """Every unit of the campaign: id -> group, experiment, PVT point, params, outputs."""
    grid = points()
    nominal_point = next(p for p in grid if nominal(p))
    out: dict[str, dict] = {}

    def add(uid: str, group: str, experiment: str | None, point: PvtPoint, params: dict | None = None,
            outputs: list[str] | None = None, **meta):
        out[uid] = {"group": group, "experiment": experiment, "point": point.as_dict(), "params": params or {},
                    "outputs": outputs or [], **meta}

    for len_m, experiment in LINE_EXPERIMENTS.items():
        params = {"len_m": str(len_m)} if len_m else {}
        add(f"line{len_m}", "line", experiment, nominal_point, params, ["pin.txt"], len_m=len_m, amp=1.0)
    for len_m, experiment in FULL_EXPERIMENTS.items():
        params = {"len_m": str(len_m)} if len_m else {}
        add(f"full{len_m}m_tt", "full", experiment, nominal_point, params, ["eye.txt"], len_m=len_m, amp=1.0, full=True)
    for p in grid:
        add(f"ac_{p.corner_id}", "ac", EXPERIMENTS["ac"], p)
        if abs(p.vdd - 3.63) < 1e-9:
            add(f"term100_{p.corner_id}", "term", EXPERIMENTS["term"], p, {"mode10": "0"}, mode10=0, launch="1.05 V peak MLT-3")
            add(f"term10_{p.corner_id}", "term", EXPERIMENTS["term"], p, {"mode10": "1"}, mode10=1, launch="2.80 V peak Manchester")
    for p in grid:
        for len_m in LENGTHS:
            add(f"r{len_m}m_{p.corner_id}", "replay", EXPERIMENTS["replay"], p, {"len_m": str(len_m)}, ["eye.txt"], len_m=len_m, amp=1.0)
        if nominal(p):
            for amp in EXTRA_AMPS:
                tag = f"a{amp:.2f}".replace(".", "p")
                for len_m in LENGTHS:
                    add(f"r{len_m}m_{p.corner_id}_{tag}", "replay", EXPERIMENTS["replay"], p, {"len_m": str(len_m), "amp": f"{amp:g}"}, ["eye.txt"],
                        len_m=len_m, amp=amp)
            add(f"r{INTERMEDIATE_LEN_M}m_{p.corner_id}", "replay", EXPERIMENTS["replay"], p, {"len_m": str(INTERMEDIATE_LEN_M)}, ["eye.txt"],
                len_m=INTERMEDIATE_LEN_M, amp=1.0)
    return out


def replay_dir(len_m: float, amp: float) -> Path:
    return BUILD / "replay" / f"l{len_m:g}_a{amp:.2f}".replace(".", "p") / "testbench"


class LineWaveform(NamedTuple):
    samples: list[tuple[float, float]]
    sha256: str


def check_grid(uid: str, name: str, times: list[float]) -> None:
    """Require the whole 1 ns output grid that the staged deck of ``uid``
    requests. With a ``tstart`` above zero ngspice's first interpolated sample
    is one step after it, so that one may be absent."""
    match = re.search(r"^\s*tran[ \t]+1n[ \t]+(\S+)n(?:[ \t]+(\S+)n)?\s*$", (STAGE / f"{uid}.spice").read_text(), re.MULTILINE)
    if match is None:
        raise eye.WaveformError(f"{uid}: no 1 ns transient analysis in the staged deck")
    stop_ns, start_ns = float(match[1]), float(match[2] or 0)
    first = times[0] * 1e9 if times else math.inf
    offset = round(first - start_ns) if math.isfinite(first) else -1
    if (offset not in ((0, 1) if start_ns else (0,)) or len(times) != round(stop_ns - start_ns) - offset + 1
            or any(abs(t * 1e9 - start_ns - offset - i) > 1e-3 for i, t in enumerate(times))):
        raise eye.WaveformError(f"{uid}: expected one {name} sample per ns from {start_ns:g} through {stop_ns:g} ns")


def parse_line_waveform(uid: str, tree: Path, data: bytes) -> list[tuple[float, float]]:
    """The pin trace of a line unit, on the grid its staged deck requests."""
    times, columns = eye.parse_wrdata(data.decode(), 1, tree / "pin.txt")
    check_grid(uid, "pin", times)
    return [(t * 1e9, v) for t, v in zip(times, columns[0])]


def line_waveform(uid: str, expected_digest: str | None = None) -> LineWaveform | None:
    """Select a line stimulus and its identity from the same verified bytes."""
    fleet, _, attempt = load_fleet("line")
    history = launch_history("line", (fleet, attempt)) if fleet else earlier_reports("line")
    listed = next((u for launch in history for u in launch.report.get("units", []) if u["id"] == uid), None)
    for tree in unit_trees(uid, "line"):
        local = tree.parent.name == f"local-{uid}"
        if fleet == UNREADABLE and not local:
            continue
        receipt = staged_receipt(uid, tree)
        if not receipt or batch.unit_verdict(receipt.get("result"))[0] != "ok":
            continue
        # The receipt can supply an input waveform independently of a launch
        # summary. A launch that lists the unit holds it to the same checks
        # as a graded one, those of the launch that ran it included.
        unit = reported_unit(uid, tree, receipt, {uid: listed})
        if unit is not None and batch.unit_verdict(unit)[0] != "ok":
            continue
        rows = [unit]
        try:
            if not local and unit is None:
                check_worker_pdk(receipt, launch_pin("line", attempt))
            elif not local:
                rows += check_execution(receipt, execution(history, uid, receipt))
            verified_stdout(tree, receipt, *rows)
            data = verified_output(tree, receipt, "pin.txt")
            digest = receipt["output_sha256"]["pin.txt"]
            if expected_digest is None or expected_digest == digest:
                return LineWaveform(parse_line_waveform(uid, tree, data), digest)
        except (Ungradable, OSError, ValueError):
            continue
    return None


def repo_path(path: Path) -> str:
    return os.path.relpath(Path(path).resolve(), REPO.resolve())


def stage() -> dict[str, Path]:
    """Compose every deck whose inputs exist into STAGE and write one request
    per group. The replay group needs the line group's pin waveforms, so it
    is staged once they are in (`stage` again after `submit line`); those
    waveforms are read from the line benches' trees once the line decks are
    staged, since a tree counts only when it ran the deck staged for it."""
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(SIM))
    if pdk.variant != PDK_REL:
        raise SystemExit(f"the PDK found is {pdk.variant}, not {PDK_REL} as the request names")
    # A group omitted by this staging keeps no submit-ready request.
    for group in (*EXPERIMENTS, NOMINAL):
        (BUILD / f"{group}.request.json").unlink(missing_ok=True)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    stage_files: dict[str, Path] = {}
    decks: dict[str, list] = {group: [] for group in EXPERIMENTS}
    loaded = {}
    captured: dict[str, bytes] = {}
    inputs: dict[str, dict] = {}
    ordered = sorted(units().items())
    waves: dict[int, LineWaveform | None] = {}
    for uid, meta in [i for i in ordered if i[1]["group"] != "replay"] + [i for i in ordered if i[1]["group"] == "replay"]:
        experiment = meta["experiment"]
        if experiment is None:
            experiment = LINE_EXPERIMENTS[meta["len_m"]] if not meta.get("full") else FULL_EXPERIMENTS[meta["len_m"]]
        if meta["group"] == "replay":
            if not waves:
                waves = {len_m: line_waveform(f"line{len_m}") for len_m in (0, INTERMEDIATE_LEN_M, 100)}
            wave = waves[meta["len_m"]]
            if wave is None:
                continue
            directory = replay_dir(meta["len_m"], meta["amp"])
            if directory not in loaded:
                gen.write_replay(directory, wave.samples, meta["len_m"], meta["amp"])
        else:
            directory = SIM / experiment / "testbench"
        if directory not in loaded:
            tb = tb_mod.load(directory)
            # The bytes the testbench was validated against, never a later
            # read: the hashes below are of the same bytes.
            for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
                if captured.setdefault(path.name, data) != data:
                    raise SystemExit(f"{path.name} changed during staging; run `stage` again")
                if path.name not in stage_files:
                    (STAGE / path.name).write_bytes(data)
                    stage_files[path.name] = path
            loaded[directory] = tb
        tb = loaded[directory]
        point = PvtPoint(resolve_corners([meta["point"]["corner"]])[0], meta["point"]["temp_c"], meta["point"]["vdd"])
        params = {k: v for k, v in {**tb.params, **meta["params"]}.items() if k in tb.params or k in meta["params"]}
        # The terminal grading reduces whole vectors, so its decks also report
        # how far the transient got.
        measure = {**tb.measure, END_TIME: "vecmax(time)"} if meta["group"] == "term" else tb.measure
        variant = dataclasses.replace(tb, params=params, measure=measure)
        try:
            deck, _ = batch.relocate(runner.compose_deck(variant, pdk, point, num_threads=1), pdk,
                                     {str(path): name for name, path in stage_files.items()})
        except batch.BatchError as exc:
            raise SystemExit(f"{uid}: {exc}") from None
        # Written as decks are, so that the replay waveforms read below can
        # check the line decks' inputs against their sources.
        (STAGE / SOURCES).write_text(json.dumps({name: repo_path(path) for name, path in stage_files.items()}, indent=1) + "\n")
        files = {tb.directory / tb_mod.MANIFEST_NAME: tb.captured_manifest()}
        files |= {path: captured[path.name] for path in (tb.netlist, *tb.subckts)}
        entry = {"measure": sorted(variant.measure)}
        if meta["group"] == "replay":
            # The replay bench drives the pins and has no MDI, yet declares its
            # extrema: ngspice prints none at 0 m, so they cannot be required.
            entry["measure"] = [m for m in entry["measure"] if not m.startswith("mdi_")]
            files[HERE / "gen_benches.py"] = GEN_BYTES
            line = f"line{meta['len_m']}"
            entry["line"] = {"unit": line, "pin_sha256": wave.sha256}
        inputs[uid] = entry | {"files": {repo_path(f): hashlib.sha256(data).hexdigest() for f, data in files.items()}}
        (STAGE / INPUTS).write_text(json.dumps(inputs, indent=1) + "\n")
        (STAGE / f"{uid}.spice").write_text(deck)
        decks[meta["group"]].append({"id": uid, "deck": f"stage/{uid}.spice", "outputs": list(meta["outputs"]),
                                     "timeout_s": TIMEOUTS[meta["group"]]})
    requests = {}
    for group, entries in decks.items():
        if not entries:
            continue
        options = {"timeout_s": TIMEOUTS[group], "threads_per_worker": 1, "require_pdk_match": True}
        if group in POOL:
            options["max_workers"] = POOL[group]
        request = {"backend": "batch", "models": batch.request_models(pdk), "decks": entries, "options": options,
                   "batch": {"job_timeout_s": JOB_TIMEOUT_S}}
        requests[group] = BUILD / f"{group}.request.json"
        requests[group].write_text(json.dumps(request, indent=1) + "\n")
        if group == "replay":
            at_nominal = [uid for uid, meta in units().items() if meta["group"] == group and nominal_unit(meta)]
            one_job = {**request, "decks": [d for d in entries if d["id"] in at_nominal]}
            if one_job["decks"]:
                requests[NOMINAL] = BUILD / f"{NOMINAL}.request.json"
                requests[NOMINAL].write_text(json.dumps(one_job, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units(), indent=1) + "\n")
    return requests


def rotate(group: str) -> int:
    """Set an earlier launch's report, stdout, transcript and identity of ``group`` aside
    as ``<stem>.attempt<k>.<ext>``, one ``k`` per launch (oldest first), so
    that a re-launch keeps them for the record."""
    files = ((f"{group}-report", ".json"), (f"{group}-stdout", ".json"), (f"{group}-transcript", ".log"),
             (f"{group}-launch", ".json"))
    k = 1
    while any((BUILD / f"{stem}.attempt{k}{ext}").exists() for stem, ext in files):
        k += 1
    for stem, ext in files:
        src = BUILD / f"{stem}{ext}"
        if src.exists():
            src.rename(BUILD / f"{stem}.attempt{k}{ext}")
    return k


request_identity = batch.request_identity


def check_request(path: Path) -> None:
    """Refuse a request that is absent or names a deck that is not staged."""
    try:
        decks = [BUILD / d["deck"] for d in json.loads(path.read_text())["decks"]]
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit(f"no usable request at {path}; run `stage` first") from None
    missing = [d.name for d in decks if not d.is_file()]
    if missing or not decks:
        raise SystemExit(f"{path.name} names {len(missing)} deck(s) that are not staged; run `stage` again")


def submit(group: str, resume: bool = False) -> int:
    request_path = BUILD / f"{group}.request.json"
    check_request(request_path)
    rotate(group)
    launch = {"resume": resume, "request_sha256": request_identity(request_path), "pdk_stamp": pinned_pdk(group)}
    (BUILD / f"{group}-launch.json").write_text(json.dumps(launch) + "\n")
    transcript = BUILD / f"{group}-transcript.log"
    code, _ = batch.run_fleet(
        request_path, REPO, outdir=OUT / group, report_path=BUILD / f"{group}-report.json",
        transcript=transcript, stdout_path=BUILD / f"{group}-stdout.json",
        job_flags=("--max-units-per-job", str(UNITS_PER_JOB.get(group, 16)),
                   "--max-concurrent-jobs", str(MAX_CONCURRENT_JOBS.get(group, 1)),
                   *(["--resume"] if resume else [])),
        announce=False)
    print(f"{group}: klt sim exit {code}; transcript {transcript}", flush=True)
    return code


def run_local(uid: str) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    return batch.run_grouped_local(BUILD, uid, cwd=REPO, drop_pdk_match=True)


# ---------------------------------------------------------------------------
# attaching to what the fleet already ran
# ---------------------------------------------------------------------------

def klt_json(*args: str) -> tuple[int, dict | None, str]:
    """``(exit, stdout read as a JSON object, stderr)`` of one ``klt`` command."""
    done = subprocess.run([batch.KLT, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=REPO, check=False)
    try:
        out = json.loads(done.stdout)
    except ValueError:
        return done.returncode, None, done.stderr
    return done.returncode, out if isinstance(out, dict) else None, done.stderr


def job_status(job_id: str) -> dict:
    """What the fleet says of a job (``klt sim --job-status``); its error
    envelope when klt refused to say."""
    return klt_json("sim", "--job-status", job_id, "--format", "json")[1] or {}


def ran_decks(message: str) -> list[str] | None:
    """The deck ids klt names when it refuses to attach a job to a request
    declaring other decks, in the job's order; None when it names none."""
    match = RAN_DECKS.search(message)
    if match is None:
        return None
    try:
        decks = ast.literal_eval(match[1])
    except (ValueError, SyntaxError):
        return None
    return decks if isinstance(decks, list) and all(isinstance(d, str) for d in decks) else None


def attach_job(group: str, job_id: str, request: Path) -> tuple[dict | None, int, dict]:
    """Collect one job's unit trees into the group's with ``klt sim --attach``
    (nothing staged, uploaded or launched): its deck report or None, klt's
    exit, and klt's error envelope, or {}. klt may write that envelope to the
    report path, alone or as well; it is no deck report."""
    report = ATTACH / f"{group}-{job_id}-report.json"
    report.unlink(missing_ok=True)
    done = subprocess.run([batch.KLT, "sim", str(request), "--backend", "batch", "--attach", job_id, "--format", "json",
                           "-o", str(OUT / group), "--report-out", str(report)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=REPO, check=False)
    (ATTACH / f"{group}-{job_id}-stdout.json").write_text(done.stdout or "")
    (ATTACH / f"{group}-{job_id}.log").write_text(done.stderr or "")
    found = read_report(report)
    error = batch.error_envelope(report.read_text(errors="replace") if report.exists() else "", "")
    return (found if found and isinstance(found.get("units"), list) else None, done.returncode,
            error or batch.error_envelope(done.stdout or "", done.stderr or ""))


def jobs_of(report: dict) -> list[tuple[dict, list[dict]]]:
    """``(remote block, units)`` of every job a deck report collected by
    attaching holds, oldest first: one entry per shard of a merged report,
    or the report's own remote block with all its units for one job's."""
    remote = (report.get("environment") or {}).get("remote") or {}
    by_id = {u["id"]: u for u in report.get("units", [])}
    shards = remote.get("shards") or []
    if not shards:
        return [(remote, list(by_id.values()))]
    return [(sh, [by_id[uid] for uid in sh.get("unit_ids", []) if uid in by_id]) for sh in shards]


def merge_jobs(results: list[tuple[dict, list[dict]]], order: list[str]) -> dict:
    """One deck report from the jobs an attach collected. The units stand in
    request order, and a unit two jobs list is the later job's, whose tree
    is the one on disk; the counts are taken over those units, and every job
    keeps its own shard entry with the units it ran. Each unit names the job
    its entry came from, which a later merge keeps."""
    units: dict[str, dict] = {}
    shards: dict[str, dict] = {}
    for remote, job_units in results:
        units.update({u["id"]: {"job_id": remote.get("job_id"), **u} for u in job_units})
        shards.setdefault(remote.get("job_id"), {}).update({**remote, "unit_ids": [u["id"] for u in job_units]})
    listed = sorted(units, key=lambda uid: order.index(uid) if uid in order else len(order))
    counts = {s: sum(units[uid]["status"] == s for uid in listed) for s in ("pass", "error", "timeout")}
    return {"schema_version": 1, "mode": "decks", "status": "error" if counts["error"] or counts["timeout"] else "pass",
            "unit_count": len(listed), "passed": counts["pass"], "errored": counts["error"], "timed_out": counts["timeout"],
            "units": [units[uid] for uid in listed],
            "environment": {"remote": {"split": len(shards) > 1, "shard_count": len(shards), "attached": [j for j in shards if j],
                                       "shards": list(shards.values())}}}


def attach(group: str, job_ids: list[str]) -> int:
    """Collect what finished fleet jobs ran for ``group`` and make their merged
    report the group's latest launch. Each job is attached with the decks it
    was submitted with: the group's request when it names exactly those, else
    a copy of it with the job's decks, which klt's own refusal of the whole
    request names. A job the fleet has not finished is skipped without
    waiting for it. A job's trees are graded as any other: on their own
    receipt, outputs and report. An earlier attach of the same request is
    carried into the merged report, so a later `attach` adds its jobs to it;
    nothing is written as a launch unless a job came back. Returns the worst
    `klt` exit."""
    request_path = BUILD / f"{group}.request.json"
    check_request(request_path)
    request = json.loads(request_path.read_text())
    decks = {d["id"]: d for d in request["decks"]}
    identity = request_identity(request_path)
    results: list[tuple[dict, list[dict]]] = []
    current = read_report(BUILD / f"{group}-report.json")
    if current and launch_identity(group).get("attach") and launch_identity(group).get("request_sha256") == identity:
        results = jobs_of(current)
    carried = len(results)
    ATTACH.mkdir(parents=True, exist_ok=True)
    (OUT / group).mkdir(parents=True, exist_ok=True)
    transcript, worst, came_back = [], 0, 0
    for job_id in job_ids:
        status = job_status(job_id)
        if status.get("state") != "done":
            why = (status.get("error") or {}).get("code") or status.get("state") or "no status"
            transcript.append(f"attach {job_id}: skipped, {why}")
            continue
        used, whole = request_path, True
        while True:
            report, code, error = attach_job(group, job_id, used)
            ran = ran_decks(error.get("message", "")) if error.get("code") == ATTACH_MISMATCH else None
            if not whole or ran is None or not set(ran) <= set(decks):
                break
            # The job was one shard of the request: attach it with its decks.
            whole = False
            used = BUILD / f"{group}.{job_id}.request.json"
            used.write_text(json.dumps({**request, "decks": [decks[uid] for uid in ran]}, indent=1) + "\n")
        worst = max(worst, code)
        if report is None:
            transcript.append(f"attach {job_id}: klt sim exit {code}, no report" + (f" ({error.get('code')})" if error.get("code") else ""))
            continue
        results += jobs_of(report)
        came_back += 1
        transcript.append(f"attach {job_id}: {[u['id'] for u in report['units']]}; klt sim exit {code}")
    for line in transcript:
        print(line, flush=True)
    if came_back < len(job_ids):
        worst = worst or 1
    if len(results) == carried:
        return worst
    rotate(group)
    attached = merge_jobs(results, [d["id"] for d in request["decks"]])
    (BUILD / f"{group}-report.json").write_text(json.dumps(attached, indent=1) + "\n")
    (BUILD / f"{group}-transcript.log").write_text("\n".join(transcript) + "\n")
    (BUILD / f"{group}-launch.json").write_text(json.dumps({"resume": False, "request_sha256": identity, "pdk_stamp": pinned_pdk(group),
                                                            "attach": attached["environment"]["remote"]["attached"]}) + "\n")
    print(f"{group}: {len(results)} job(s) in the report {BUILD / (group + '-report.json')}", flush=True)
    return worst


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def fmt(x, digits: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{digits}g}"


def fmt_ns(x) -> str:
    """A latency in ns, whole: it was found on the 1 ns grid."""
    return "n/a" if x is None else f"{x:.0f}"


def errors_cell(s: dict) -> str:
    """One code's sequence result: the count, and where it is not zero the
    wrong UIs per launched level (p / z / n)."""
    if not s["errors"]:
        return "0"
    by_level = s["errors_by_level"]
    return f"{s['errors']} (p {by_level['1']}, z {by_level['0']}, n {by_level['-1']})"


fleet_summary = batch.fleet_summary


def refusal(*paths: Path) -> dict | None:
    """The error envelope of a fleet launch that left no units (``klt sim``
    exits 1), with the number of launch attempts, read from that launch's
    report path, stdout file and transcript (last). An outcome klt calls
    unknown outranks any other, and only a launch without an envelope is
    judged on how its transcript ends."""
    texts = [path.read_text(errors="replace") if path.exists() else "" for path in paths]
    log = texts[-1]
    errors = [error for text in texts if (error := batch.error_envelope(text, ""))]
    error = next((e for e in errors if e.get("code") == LAUNCH_UNKNOWN), errors[0] if errors else None)
    if error is None:
        message = interrupted_outcome(log)
        if message is None:
            return None
        error = {"message": message}
    return {"status": "refused", "code": error.get("code"), "limit": error.get("limit"), "message": error.get("message"),
            "launch_attempts": log.count("waiting for capacity"), "capacity_wait_s": batch.CAPACITY_WAIT_S,
            **({"admitted": True} if ADMISSION.search(log) else {})}


def interrupted_outcome(log: str) -> str | None:
    """A reported launch is conclusive. Otherwise use the last launch or wait event."""
    if ADMISSION.search(log) or LAUNCH_UNKNOWN in log:
        return UNKNOWN_OUTCOME
    for line in reversed(log.splitlines()):
        if "waiting for capacity" in line:
            counts = re.search(r"(\d+) of (\d+) shards pending, (\d+) waiting", line)
            if counts is None and "shard" not in line:
                return NO_VERDICT
            if counts and counts[1] == counts[2] == counts[3]:
                return NO_VERDICT
            return UNCONFIRMED
        if re.match(r"^klt sim: (?:shards \d+/\d+ launched|batch job \S+: submitted)", line):
            return UNCONFIRMED
    return None


def attempts(group: str) -> list[int]:
    """The numbers of a group's earlier launches, oldest first (``rotate``).
    A refused launch leaves no report, so any of its files counts."""
    found = set()
    for path in BUILD.glob(f"{group}-*.attempt*.*"):
        match = re.fullmatch(rf"{re.escape(group)}-(?:report|stdout|transcript|launch)\.attempt(\d+)\.(?:json|log)", path.name)
        if match:
            found.add(int(match[1]))
    return sorted(found)


def launch_file(group: str, stem: str, attempt: int | None, ext: str = ".json") -> Path:
    """A file of the latest launch (``attempt`` None) or of an earlier one."""
    return BUILD / (f"{group}-{stem}{ext}" if attempt is None else f"{group}-{stem}.attempt{attempt}{ext}")


def launch_identity(group: str, attempt: int | None = None) -> dict:
    """How a launch was submitted; empty when that was not recorded."""
    try:
        identity = json.loads(launch_file(group, "launch", attempt).read_text())
    except (OSError, ValueError):
        return {}
    return identity if isinstance(identity, dict) else {}


def attached_jobs(group: str, attempt: int | None = None) -> list[str]:
    """The fleet jobs a launch collected by attaching (``attach``) instead of launching."""
    jobs = launch_identity(group, attempt).get("attach")
    return [job for job in jobs if isinstance(job, str)] if isinstance(jobs, list) else []


def launch_refusal(group: str, attempt: int | None = None) -> dict | None:
    outcome = refusal(launch_file(group, "report", attempt), launch_file(group, "stdout", attempt), launch_file(group, "transcript", attempt, ".log"))
    if outcome is None and launch_file(group, "launch", attempt).exists() and not has_report(launch_file(group, "report", attempt)):
        return {"status": "refused", "code": None, "limit": None, "message": UNRECORDED,
                "launch_attempts": 0, "capacity_wait_s": batch.CAPACITY_WAIT_S}
    return outcome


def read_report(path: Path) -> dict | None:
    """A fleet report; None when the file does not hold a whole one."""
    try:
        fleet = json.loads(path.read_text())
        if not isinstance(fleet, dict) or not all(isinstance(u, dict) and "id" in u for u in fleet.get("units", [])):
            return None
    except (OSError, ValueError, TypeError):
        return None
    return fleet


def has_report(path: Path) -> bool:
    """Whether a launch left a report. ``klt`` may write its refusal to the
    report path too: that error envelope is the refusal, not a report."""
    fleet = read_report(path)
    return path.exists() and not (fleet is not None and "units" not in fleet and isinstance(fleet.get("error"), dict))


def capacity_refused_resume(group: str, request: str, attempt: int | None = None) -> bool:
    """Whether a launch was a ``--resume`` of ``request`` that left no report
    for the fleet's sake -- refused for capacity, or ended without a verdict
    while waiting for it -- the case that leaves an older report standing."""
    identity = launch_identity(group, attempt)
    if not (identity.get("resume") is True and identity.get("request_sha256") == request):
        return False
    outcome = launch_refusal(group, attempt) or {}
    return outcome.get("code") in CAPACITY_REFUSALS or outcome.get("message") == NO_VERDICT


def load_fleet(group: str) -> tuple[dict, dict, int | None]:
    """``(report envelope or {}, unit id -> status, attempt)`` of the launch a
    group's units are graded under: the current report. A ``--resume`` refused
    for capacity writes none; its units then stay under the newest earlier
    report of the same request, reached through such refusals only, and
    ``attempt`` is that launch's number. Any other launch without a report
    inherits nothing. A status is worth grading only with the tree that earned
    it: :func:`select_tree` admits only a tree that ran the decks staged now."""
    path, attempt = BUILD / f"{group}-report.json", None
    if not has_report(path):
        request = launch_identity(group).get("request_sha256")
        if request is None or not capacity_refused_resume(group, request):
            return {}, {}, None
        for k in reversed(attempts(group)):
            report_k = launch_file(group, "report", k)
            if has_report(report_k):
                recorded = launch_identity(group, k).get("request_sha256")
                # A damaged report that may be of this request is still the
                # predecessor: its unreadable outcome carries forward.
                if recorded == request or (recorded is None and read_report(report_k) is None):
                    path, attempt = report_k, k
                break
            if not capacity_refused_resume(group, request, k):
                break
        if attempt is None:
            return {}, {}, None
    fleet = read_report(path)
    if fleet is None:
        return UNREADABLE, {}, attempt
    return fleet, {u["id"]: u for u in fleet.get("units", [])}, attempt


def earlier_launches(group: str, upto: int | None = None) -> list[dict | None]:
    """The summaries of a group's earlier launches, oldest first, up to but not
    including attempt ``upto`` when given (the launch the units are graded
    under)."""
    out = []
    for k in attempts(group):
        if upto is not None and k >= upto:
            break
        report = launch_file(group, "report", k)
        if has_report(report):
            fleet = read_report(report)
            out.append(UNREADABLE if fleet is None else fleet_summary(fleet))
        else:
            out.append(launch_refusal(group, k))
    return out


def later_refusals(group: str, attempt: int | None) -> list[dict | None]:
    """The refused resumes after the launch the units are graded under
    (``attempt``), oldest first and ending with the latest one."""
    if attempt is None:
        return []
    return [launch_refusal(group, k) for k in attempts(group) if k > attempt] + [launch_refusal(group)]


def fleet_line(s: dict | None) -> str:
    """One fleet launch, as the record states it."""
    if s is None or not s.get("status"):
        return "not submitted for this record."
    if s.get("status") == UNREADABLE["status"]:
        return ("UNREADABLE REPORT -- the launch's report file is damaged: nothing is credited on its word, "
                "and its outcome is unknown.")
    if s.get("status") == ANOTHER_STAGING["status"]:
        return ("NOT GRADED -- the unit trees on disk ran another staging of the decks (the netlist or a bench changed since they ran), "
                "so nothing of this launch is graded and the group's points are pending, not passed."
                + (f" The launch itself: {fleet_line(s['launch'])}" if s.get("launch") else ""))
    if s.get("status") == "refused" and not s.get("code"):
        return (f"LAUNCH FAILED -- {s.get('message')}: no report came back; nothing from this launch is graded and "
                "its points are pending, not passed.")
    if s.get("status") == "refused" and s.get("code") == LAUNCH_UNKNOWN:
        job = re.search(r"klt-sim-[0-9a-f]+", s.get("message") or "")
        return (f"OUTCOME UNKNOWN -- `{LAUNCH_UNKNOWN}`: the fleet did not confirm the launch in time and it may have started"
                + (f" as job {job[0]}" if job else "") + "; no report came back and nothing from this launch is graded.")
    if s.get("status") == "refused" and (s["code"] not in CAPACITY_REFUSALS or s.get("admitted")):
        return (f"LAUNCH FAILED -- `{s['code']}`: {s.get('message')}: no deck report came back, and this error does not say that nothing ran; "
                "nothing from this launch is graded and its points are pending, not passed.")
    if s.get("status") == "refused":
        tail = (s.get("message") or "").partition("(capacity wait budget")[2]
        message = "capacity wait budget" + (tail[:-1] if tail.endswith(")") else tail)
        return (f"REFUSED -- `{s.get('code')}` ({s.get('limit')}): every launch was refused ({message}); "
                "nothing ran on the fleet and the group's points are pending, not passed.")
    shards = s.get("shards") or []
    errors = [sh["error"] for sh in shards if sh.get("error")]
    refused = sum("vCPU budget" in e or "no capacity" in e or "instance cap" in e for e in errors)
    return (f"{s['status']}: {s['submitted']} submitted / {s['passed']} passed / {s['errored']} errored / {s['timed_out']} timed out; "
            f"{len(errors)} of {len(shards)} shard(s) reported an error, {refused} of them a capacity refusal"
            + (f"; jobs {', '.join(str(sh['job_id']) for sh in shards)}" if shards else "") + ".")


def unit_trees(uid: str, group: str) -> list[Path]:
    """Where a unit's tree may be, in order of authority: the group's own fleet
    launch, for a replay deck the one-job launch of the nominal decks, then a
    local debug point's ``_build/local-<uid>/<uid>``."""
    shipped = [OUT / group / uid] + ([OUT / NOMINAL / uid] if group == "replay" else [])
    return [*shipped, BUILD / f"local-{uid}" / uid]


class Receipt(dict):
    """klt's ``unit.json``, with the SHA-256 of the bytes it was parsed from,
    for a replay the line stimulus its staging names, and the fleet job that
    ran it with the PDK stamp it was held to, once :func:`select_tree` has
    established them. Selection reads the file once; what the record says of
    the run comes from this object."""
    sha256: str | None = None
    line: dict | None = None
    job_id: str | None = None
    pin: str | None = None


def read_receipt(tree: Path) -> Receipt:
    """klt's ``unit.json`` in a tree; empty when absent or unreadable."""
    try:
        data = (tree / "unit.json").read_bytes()
        record = json.loads(data)
    except (OSError, ValueError):
        return Receipt()
    receipt = Receipt(record if isinstance(record, dict) else {})
    receipt.sha256 = hashlib.sha256(data).hexdigest()
    return receipt


def staged_receipt(uid: str, tree: Path, dut_sha256: str | None = None) -> Receipt:
    """Return the receipt if its unit, deck and inputs match this staging and
    checkout. DUT-dependent candidates must also name the pinned DUT digest."""
    record, name = read_receipt(tree), f"{uid}.spice"
    deck = STAGE / name
    try:
        key, result = record["key"], record["result"]
        includes = dict(key["includes"])
        if result["id"] != uid or key["deck"] != name or key["deck_sha256"] != sha256_file(deck):
            return Receipt()
        sources = json.loads((STAGE / SOURCES).read_text())
        inputs = json.loads((STAGE / INPUTS).read_text())[uid]
        if any(os.path.isabs(f) for f in (*sources.values(), *inputs["files"])):
            return Receipt()
        if dut_sha256 is not None:
            dut_name = Path(DUT).name
            if sources.get(dut_name) != DUT or includes.get(dut_name) != dut_sha256:
                return Receipt()
        if any(sha256_file(REPO / f) != digest for f, digest in inputs["files"].items()):
            return Receipt()
        line = inputs.get("line")
        if line:
            if uid.startswith("line") or not isinstance(line["pin_sha256"], str):
                return Receipt()
            if line_waveform(line["unit"], line["pin_sha256"]) is None:
                return Receipt()
        targets = (t.strip("\"'") for t in batch._SPICE_INCLUDE.findall(deck.read_text()))
        if not {t for t in targets if not t.startswith(("$", "/"))} <= set(includes):
            return Receipt()
        if any(sha256_file(STAGE / n) != digest or sha256_file(REPO / sources[n]) != digest for n, digest in includes.items()):
            return Receipt()
        record.line = line
        return record
    except (OSError, ValueError, KeyError, TypeError):
        return Receipt()


def verified_output(tree: Path, receipt: dict, name: str) -> bytes:
    """Read an output once and check those bytes against the receipt."""
    data = (tree / name).read_bytes()
    digests = receipt.get("output_sha256")
    if not isinstance(digests, dict) or hashlib.sha256(data).hexdigest() != digests.get(name):
        raise Ungradable(f"{name} does not match its recorded digest")
    return data


def verified_stdout(tree: Path, receipt: dict, *units: dict | None) -> bytes:
    """Read the streams once and check those bytes against every digest klt
    recorded for them, in the receipt and in the launches' reports. Records from
    before klt wrote stream digests carry none. Returns stdout, the bytes the
    measurements are read from."""
    streams = {}
    for stream in ("stdout", "stderr"):
        recorded = {d for record in (receipt.get("result"), *units) if (d := (record or {}).get(f"{stream}_sha256")) is not None}
        path = tree / f"{stream}.bin"
        streams[stream] = path.read_bytes() if recorded or stream == "stdout" else b""
        if recorded - {hashlib.sha256(streams[stream]).hexdigest()}:
            raise Ungradable(f"{stream}.bin does not match its recorded digest")
    return streams["stdout"]


def reported_unit(uid: str, tree: Path, receipt: dict, fleet_units: dict) -> dict | None:
    """The unit from this candidate's own launch with a matching deck identity."""
    if tree.parent.name == f"local-{uid}":
        try:
            unit = json.loads((tree.parent / "report.json").read_text())["units"][0]
        except (OSError, KeyError, IndexError, TypeError, ValueError):
            return None
    else:
        unit = fleet_units.get(uid)
    if not isinstance(unit, dict) or unit.get("id") != uid:
        return None
    if unit.get("deck_sha256") not in (None, receipt["key"]["deck_sha256"]):
        return None
    return unit


class Ungradable(Exception):
    """A complete tree whose results cannot be graded."""


def check_stop_time(uid: str, t_end: float) -> None:
    """Require the transient of ``uid`` to have reached the stop time its staged
    deck requests. An interrupted ngspice analysis exits zero and still prints
    every measurement, over the part it simulated."""
    match = re.search(r"^\s*tran[ \t]+\S+[ \t]+(\S+)n\s*$", (STAGE / f"{uid}.spice").read_text(), re.MULTILINE)
    if match is None:
        raise Ungradable("no transient stop time in the staged deck")
    if not t_end * 1e9 >= float(match[1]) - 1e-3:
        raise Ungradable(f"transient stopped at {t_end * 1e9:g} ns of the requested {float(match[1]):g} ns")


def check_histories(m: dict[str, float]) -> None:
    """Require every reduced device current to hold one value per time point.
    A current ngspice was not told to save keeps its last value only, and
    its extrema then read as that one point."""
    points = m.get(gen.TIME_POINTS)
    short = [f"{gen.CURRENT_HISTORIES[name]}: {fmt(m.get(name))}" for name in gen.CURRENT_HISTORIES if m.get(name) != points]
    if points is None or short:
        raise Ungradable(f"device current histories do not cover the {fmt(points, 9)} time points ({'; '.join(short[:3])})")


def grade_tree(uid: str, meta: dict, tree: Path, measurements: dict[str, float],
               outputs: dict[str, bytes], checks: dict) -> dict:
    """What a unit's entry takes from a complete tree. Raises
    :class:`Ungradable` unless every measurement its bench declares is there
    and the group's grading accepts them and the waveform."""
    try:
        if not measurements:
            raise Ungradable("ran but produced no gradable measurements")
        absent = sorted(set(json.loads((STAGE / INPUTS).read_text())[uid]["measure"]) - set(measurements))
        if absent:
            raise Ungradable(f"{len(absent)} declared measurement(s) missing from the stream ({', '.join(absent[:3])})")
        result = {"measurements": measurements}
        if meta["group"] == "ac":
            result["ac"] = ac_row(measurements)
        elif meta["group"] == "term":
            if END_TIME not in measurements:
                raise Ungradable("no evidence that the transient reached its stop time")
            check_stop_time(uid, measurements[END_TIME])
            check_histories(measurements)
            result["terminal"] = term_row(measurements, checks)
        elif meta["group"] == "line":
            parse_line_waveform(uid, tree, outputs["pin.txt"])
        elif meta["group"] == "replay" or meta.get("full"):
            result["transient"] = grade_transient(meta, tree, outputs["eye.txt"])
        return result
    except eye.WaveformError as exc:
        raise Ungradable(f"waveform: {exc}") from None
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise Ungradable(f"grading failed: {type(exc).__name__}: {exc}") from None


def select_tree(uid: str, meta: dict, reports: dict[str, dict], checks: dict,
                dut_sha256: str | None, histories: dict[str, list[Launch]] | None = None) -> tuple[Path | None, dict | None, dict]:
    """Return the first gradable candidate with its own report and evidence:
    the measurements, the grades and the ``receipt`` they were verified against.
    If all fail, prefer the diagnostic from a completed run, then a reported run.
    The evidence's ``candidates`` says of every tree with a stream, by the name
    of its launch's directory, whether it ran the decks staged now.
    ``histories`` holds each group's :func:`launch_history` (default: read here)."""
    failures = []
    trees = [(tree, staged_receipt(uid, tree, dut_sha256)) for tree in unit_trees(uid, meta["group"]) if (tree / "stdout.bin").exists()]
    candidates = {tree.parent.name: bool(receipt) for tree, receipt in trees}
    for tree, receipt in trees:
        if not receipt:
            continue
        group = tree.parent.name
        local = group == f"local-{uid}"
        run = None if local else execution(launch_history(group) if histories is None else histories.get(group, []), uid, receipt)
        if run is not None:
            receipt.job_id, receipt.pin = run.job_id, run.pin_for(receipt)
        unit = reported_unit(uid, tree, receipt, reports.get(tree.parent.name, {}))
        status, reason = batch.unit_verdict(unit)
        if status == "ok":
            status, reason = batch.unit_verdict(receipt.get("result"))
        measurements = {}
        try:
            stdout = verified_stdout(tree, receipt, unit, *(row for row, _ in (run.rows if run else ())))
            measurements = runner.parse_measurements(stdout.decode("utf-8", errors="replace"))
            if status == "ok":
                if not local:
                    check_execution(receipt, run)
                outputs = {name: verified_output(tree, receipt, name) for name in meta["outputs"]}
                evidence = grade_tree(uid, meta, tree, measurements, outputs, checks)
                return tree, unit, {**evidence, "receipt": receipt, "candidates": candidates}
        except (Ungradable, OSError) as exc:
            reason = str(exc)
        priority = (status == "ok", unit is not None)
        failures.append((priority, tree, unit, {"ungraded": reason, "measurements": measurements, "receipt": receipt, "candidates": candidates}))
    if not failures:
        return None, None, {"candidates": candidates}
    _, tree, unit, evidence = max(failures, key=lambda failure: failure[0])
    return tree, unit, evidence


class Launch(NamedTuple):
    """A fleet launch's report and the PDK stamp it pinned its workers to."""
    report: dict
    pin: str | None


class Execution(NamedTuple):
    """The run behind a receipt: its fleet job, and what every launch that
    answers for it reported and pinned, newest first. The last ran the unit;
    those before it kept its tree without running it."""
    job_id: str
    rows: list[tuple[dict, str | None]]

    def pin_for(self, receipt: dict) -> str | None:
        """The stamp to hold the worker to: the first it does not match, else
        that of the launch that ran it."""
        ran = (receipt.get("worker_pdk") or {}).get("stamp_sha256")
        return next((pin for _, pin in self.rows if pin != ran), self.rows[-1][1])


def earlier_reports(group: str, before: int | None = None) -> list[Launch]:
    """The reported launches of a group before attempt ``before`` (default: all
    the earlier ones), newest first. A damaged report ends the list: what ran
    before it may have been run again by that launch."""
    found = []
    for k in reversed(attempts(group)):
        path = launch_file(group, "report", k)
        if (before is not None and k >= before) or not has_report(path):
            continue
        earlier = read_report(path)
        if earlier is None:
            break
        found.append(Launch(earlier, launch_pin(group, k)))
    return found


def launch_history(group: str, graded: tuple[dict, int | None] | None = None) -> list[Launch]:
    """The launch a group's units are graded under (``graded``: its report and
    attempt, default :func:`load_fleet`'s), then those before it, newest first;
    empty when that launch left no readable report."""
    if graded is None:
        fleet, _, attempt = load_fleet(group)
    else:
        fleet, attempt = graded
    if not fleet or fleet == UNREADABLE:
        return []
    return [Launch(fleet, launch_pin(group, attempt)), *earlier_reports(group, attempt)]


def execution(history: list[Launch], uid: str, receipt: dict) -> Execution | None:
    """The run of the unit whose ``receipt`` is on disk: that of the newest
    launch in ``history`` that ran it. A resume lists the units it kept without
    running them, so those belong to an earlier launch. None when no single job
    that lists the unit is named, or the launch reported another run than the
    receipt's."""
    rows: list[tuple[dict, str | None]] = []
    for fleet, pin in history:
        environment = fleet.get("environment") or {}
        remote = environment.get("remote") or {}
        shards = remote.get("shards") or []
        unit = next((u for u in fleet.get("units", []) if u["id"] == uid), None)
        if unit is None:
            continue
        rows.append((unit, pin))
        ran = [sh.get("job_id") for sh in shards if uid in (sh.get("unit_ids") or [])]
        kept = unit.get("resumed") is True or uid in ((environment.get("resume") or {}).get("resumed_ids") or [])
        if kept and not ran:
            continue
        # klt adds fields to the report's entry but keeps the run's result.
        if (unit.get("deck_sha256") not in (None, receipt["key"]["deck_sha256"])
                or any(k in unit and unit[k] != v for k, v in receipt["result"].items() if k != "outputs")):
            return None
        jobs = ran if shards else [remote.get("job_id")]
        job = unit["job_id"] if "job_id" in unit else jobs[0] if len(jobs) == 1 else None
        return Execution(job, rows) if isinstance(job, str) and job.strip() and job in jobs else None
    return None


def check_execution(receipt: dict, run: Execution | None) -> list[dict]:
    """Require the run behind a receipt to be known, and every launch that
    answers for it to have reported it complete on the PDK that launch pinned:
    a resume that kept the tree does not clear what the launch that ran it
    said. Returns those launches' entries of the unit, whose stream digests
    :func:`verified_stdout` checks."""
    if run is None:
        raise Ungradable("the fleet job that ran it cannot be established from the launch reports")
    for row, pin in run.rows:
        status, reason = batch.unit_verdict(row)
        if status != "ok":
            raise Ungradable(f"{reason}, as reported by {'the launch that ran it' if row is run.rows[-1][0] else 'a launch that kept it'}")
        check_worker_pdk(receipt, pin)
    return [row for row, _ in run.rows]


def pinned_pdk(group: str) -> str | None:
    """The PDK stamp the group's staged request pins the fleet workers to;
    None unless the request names the campaign's PDK variant."""
    try:
        models = json.loads((BUILD / f"{group}.request.json").read_text())["models"]
        return models["pdk_expect"]["stamp_sha256"] if models["pdk"] == PDK_REL else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def launch_pin(group: str, attempt: int | None = None) -> str | None:
    """The PDK stamp a launch pinned its workers to: as ``submit`` or ``attach``
    recorded it, else the staged request's when the launch recorded that it
    submitted that request. A launch whose identity is lost has no pin."""
    identity = launch_identity(group, attempt)
    if "pdk_stamp" in identity:
        return identity["pdk_stamp"]
    request = BUILD / f"{group}.request.json"
    if request.exists() and identity.get("request_sha256") == request_identity(request):
        return pinned_pdk(group)
    return None


def check_worker_pdk(receipt: dict, pinned: str | None) -> None:
    """Require a fleet unit to have run on the PDK its launch pinned. The
    installed variants share one SOURCES stamp, so the variant counts too."""
    worker = receipt.get("worker_pdk") or {}
    ran = worker.get("stamp_sha256")
    if worker.get("variant") != PDK_REL:
        raise Ungradable(f"worker PDK variant {worker.get('variant') or 'not stated'} is not {PDK_REL}")
    if not pinned or ran != pinned:
        raise Ungradable(f"worker PDK stamp {ran or 'not stated'} is not the one the launch pinned ({pinned or 'none'})")


def provenance(uid: str, tree: Path, receipt: Receipt, pinned: str | None) -> dict:
    """What identifies the run behind a unit: its fleet job, klt's receipt and
    the deck, inputs, outputs and worker PDK that receipt names, and for a
    replay the line waveform its stimulus was written from. ``receipt`` is the
    one the unit was selected on; the file is not read again."""
    local = tree.parent.name == f"local-{uid}"
    return {"job_id": receipt.job_id, "receipt_sha256": receipt.sha256,
            "deck_sha256": receipt["key"]["deck_sha256"], "includes": receipt["key"]["includes"],
            "output_sha256": receipt.get("output_sha256"), "worker_pdk": receipt.get("worker_pdk"),
            "pinned_pdk_stamp": None if local else pinned, **({"stimulus": receipt.line} if receipt.line else {})}


def ac_row(m: dict[str, float]) -> dict:
    gains = {code: {f: m.get(f"gain{code}_{f}_db") for f in ("1mhz", "31m25mhz", "62m5mhz")} for code in ("00", "01", "10", "11")}
    return {"gains_db": gains,
            "boost_db": {code: {f: m.get(f"boost{code}_{f}_db") for f in ("31m25mhz", "62m5mhz")} for code in ("01", "10", "11")},
            "shortfall_db": {code: {f: m.get(f"shortfall{code}_{f}_db") for f in ("31m25mhz", "62m5mhz")} for code in ("01", "10", "11")},
            "thresholds": {"sp_in_v": m.get("th_sp_in_v"), "sn_in_v": m.get("th_sn_in_v"),
                           "sp_eq_v": m.get("eq_at_th_sp_v"), "sn_eq_v": m.get("eq_at_th_sn_v"), "eq_out_cm_v": m.get("eq_out_cm_v"),
                           "v_fp": m.get("v_fp"), "v_st": m.get("v_st")}}


def search_ns(len_m: float) -> tuple[float, float]:
    delay = 5.35 * len_m
    return delay - 20.0, delay + 40.0


def staged_control_code(uid: str) -> str:
    """The boost code the staged deck gives its swapped-reference instance."""
    bits = dict(re.findall(r"^\.param sab_(b[01])=([01])$", (STAGE / f"{uid}.spice").read_text(), re.MULTILINE))
    return bits["b1"] + bits["b0"]


def control_reference(transient: dict) -> tuple[str, int]:
    """The control instance's boost code, and the errors of the instance that
    has the same code and the right reference."""
    code = transient["control"]["code"]
    return code, transient["codes"][code]["sequence"]["errors"]


def grade_transient(meta: dict, unit: Path, waveform: bytes) -> dict:
    names = [f"d{tag}" for tag in ("00", "01", "10", "11", "x")] + [f"vd{tag}" for tag in ("00", "01", "10", "11")]
    times, columns = eye.parse_wrdata(waveform.decode(), len(names), unit / "eye.txt")
    check_grid(unit.name, "eye", times)
    vdd = meta["point"]["vdd"]
    levels = pat.scrambled_mlt3(pat.LAUNCHED_BITS)[pat.SCORED_BITS:]
    result = eye.grade_unit(times, dict(zip(names, columns)), levels, vdd, search_ns(meta["len_m"]),
                            t0_s=(pat.T0_NS + pat.SCORED_BITS * pat.UI_NS) * 1e-9)
    result["control"]["code"] = staged_control_code(unit.name)
    result["window_ns"] = [times[0] * 1e9, times[-1] * 1e9]
    return result


def term_row(m: dict[str, float], checks: dict) -> dict:
    failures = []
    for name, spec in checks.items():
        value = m.get(name)
        if value is None:
            failures.append(f"{name}: not measured")
            continue
        if "max" in spec and value > spec["max"]:
            failures.append(f"{name}: {value:.4g} > {spec['max']:g}")
        if "min" in spec and value < spec["min"]:
            failures.append(f"{name}: {value:.4g} < {spec['min']:g}")
    return {"within_limits": not failures, "failures": failures,
            "devices": {tag: {term: [m.get(f"{term}_{tag}_min"), m.get(f"{term}_{tag}_max")] for term in ("vgs", "vgd", "vgb", "vds", "vbs", "vbd")}
                        for tag in ("mfp", "mfn", "mep", "men")},
            "pin_p_v": [m.get("vpin_p_min"), m.get("vpin_p_max")], "pin_n_v": [m.get("vpin_n_min"), m.get("vpin_n_max")],
            "mdi_v": [m.get("mdi_min"), m.get("mdi_max")],
            "i_max_a": {k: m.get(f"i_{k}_max") for k in ("mfp", "mfn", "mep", "men")},
            # Row 26's excursion record of the equalizer pair (issue #64): each drain's
            # largest rise above AVDD, the time it spends above at all and past the
            # generator's floor, and its drain-body and source-body diode currents.
            "excursion": {tag: {"over_v": m.get(f"over_{tag}_max_v"), "over_ns": m.get(f"over_{tag}_ns"),
                                "stress_ns": m.get(f"over_{tag}_stress_ns"),
                                "ijbd_a": [m.get(f"ijbd_{tag}_min_a"), m.get(f"ijbd_{tag}_max_a")],
                                "ijbs_a": [m.get(f"ijbs_{tag}_min_a"), m.get(f"ijbs_{tag}_max_a")]}
                          for tag in ("mep", "men")}}


def collect(note: str | None = None) -> int:
    """Grade every unit and write the record."""
    dut_sha256 = sha256_file(REPO / DUT)
    all_units = json.loads((BUILD / "units.json").read_text())
    checks = tb_mod.load(SIM / EXPERIMENTS["term"] / "testbench").checks
    fleets: dict[str, dict | None] = {}
    results: dict[str, dict] = {}
    reports: dict[str, dict] = {}
    graded: dict[str, int | None] = {}
    histories: dict[str, list[Launch]] = {}
    current: dict[str, dict[str, bool]] = {}
    pins: dict[str, str | None] = {}
    refused_since: dict[str, list[dict | None]] = {}
    # The grid's launches, then the one-job launch of the nominal replay decks.
    for group in (*EXPERIMENTS, NOMINAL):
        fleet, reports[group], graded[group] = load_fleet(group)
        histories[group] = launch_history(group, (fleet, graded[group]))
        pins[group] = launch_pin(group, graded[group])
        fleets[group] = UNREADABLE if fleet == UNREADABLE else fleet_summary(fleet) or launch_refusal(group)
        refused_since[group] = later_refusals(group, graded[group])
    for uid, meta in sorted(all_units.items()):
        group = meta["group"]
        expected_dut = None if group == "line" else dut_sha256
        unit, run, evidence = select_tree(uid, meta, reports, checks, expected_dut, histories)
        candidates = evidence.pop("candidates")
        for name, is_current in candidates.items():
            current.setdefault(name, {})[uid] = is_current
        entry = {"group": group, "point": meta["point"], "len_m": meta.get("len_m"), "amp": meta.get("amp", 1.0),
                 "mode10": meta.get("mode10"), "full": bool(meta.get("full")), "status": "missing", "where": None, "measurements": {}}
        if unit is None:
            if candidates:
                entry["tree"] = "another staging"
            results[uid] = entry
            continue
        entry["where"] = str(unit.relative_to(REPO))
        receipt = evidence.pop("receipt")
        entry["provenance"] = provenance(uid, unit, receipt, receipt.pin if receipt.job_id else pins.get(unit.parent.name))
        if unit.parent.name == f"local-{uid}":
            entry["status"] = f"local ({(run or {}).get('status', 'unknown')})"
        elif run is not None:
            entry["status"] = f"{run.get('status')} (exit {run.get('exit_code')})"
        if run is not None and run.get("duration_s") is not None:
            entry["duration_s"] = run["duration_s"]
        entry.update(evidence)
        results[uid] = entry
    # A launch may have passed on the fleet and still grade nothing here, when
    # every tree it passed ran another staging of the decks, as selection saw them.
    for name, by_id in reports.items():
        ran = [is_current for u, is_current in current.get(name, {}).items() if by_id.get(u, {}).get("status") == "pass"]
        if ran and not any(ran):
            fleets[name] = {**ANOTHER_STAGING, "launch": fleets[name]}
    md = write_record(fleets, results, note, dut_sha256=dut_sha256, graded=graded, refused_since=refused_since)
    print(f"wrote {md}")
    return 0


def rerender(record_id: str, note: str | None = None) -> int:
    """Write a superseding record from a committed record's graded units, for a
    change to what the record says, not to what was simulated: nothing is
    re-graded, and the older record is left as it is."""
    old = json.loads((RECORDS / f"{record_id}.json").read_text())
    # Records from before the control's code was kept: the 0 m full deck ran it
    # at 00 and every other deck at 11.
    for unit in old["units"].values():
        if "transient" in unit:
            unit["transient"]["control"].setdefault("code", "00" if unit.get("full") and not unit["len_m"] else "11")
    dut_sha256 = sha256_file(REPO / DUT)
    if old["dut_sha256_16"] != dut_sha256[:16]:
        sys.exit(f"{record_id} graded a different DUT netlist; it cannot be re-rendered on this one")
    # The fleet lines (earlier launches included) are facts of the launches,
    # whose transcripts are host-local: carried over as the older record states them.
    fleet_lines = [line for line in (RECORDS / f"{record_id}.md").read_text().splitlines()
                   if line.startswith(("- **Fleet grid", "  - latest launch", "  - later launch", "  - earlier launch", "  - earlier attach", "  - no launch"))]
    supersedes = (f"Supersedes {record_id}: re-rendered from its graded units (graded at git {old['git']['commit'][:12]}), "
                  "with no new simulation and no re-grading.")
    md = write_record(old["fleets"], old["units"], " ".join(filter(None, [supersedes, note, "Its note: " + old["note"] if old["note"] else None])),
                      fleet_lines, dut_sha256=dut_sha256)
    print(f"wrote {md}")
    return 0


def write_record(fleets: dict[str, dict | None], results: dict[str, dict], note: str | None = None,
                 fleet_lines: list[str] | None = None, *, dut_sha256: str, graded: dict[str, int | None] | None = None,
                 refused_since: dict[str, list[dict | None]] | None = None) -> Path:
    git = report.git_provenance(REPO)
    when = dt.datetime.now(dt.timezone.utc)
    record_id = report.format_record_id(git["short"], when)
    dut = dut_sha256[:16]
    lines = [f"# RX front end through the channel -- schematic evidence ({record_id})", "",
             *([f"- **Note**: {note}"] if note else []),
             "- **Evidence class**: schematic (pre-layout) -- scores no spec row (spec section 2.3); **row 17 is not claimed**. The spec and the limits are `proposed`.",
             f"- **DUT**: design/netlist/eth_rx_fe.spice (klt netlist --block export of design/eth_rx_fe.sch), sha256 {dut}",
             "- **Bias**: IDEAL 50 uA into each instance's ibias port, mirrored into the tails by the DUT; the bias generator is left out",
             f"- **Reference**: every bench gives every instance an IDEAL vrefp / vrefn pair tracking its own equalizer output common mode at +/- {gen.VTH} V ({gen.THRESHOLD_MV} mV across); the threshold generator is out of scope",
             f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}", ""]
    for group, name in () if fleet_lines is not None else (("line", "line benches"), ("full", "full decks"), ("replay", "replay transient grid"), ("ac", "AC grid"), ("term", "terminal voltages"),
                        (NOMINAL, "nominal-point replay decks in one job")):
        lines.append(f"- **Fleet grid ({name})**: {fleet_line(fleets.get(group))}")
        # The launch the units are graded under: the current one, or the
        # earlier report a refused resume reaches back to.
        under = (graded or {}).get(group)
        if attached_jobs(group, under):
            lines.append(f"  - no launch: the trees are those of the fleet's finished jobs {', '.join(attached_jobs(group, under))}, collected with `klt sim --attach`; "
                         "each is graded on its own receipt, outputs and its job's report.")
        since = (refused_since or {}).get(group) or []
        for k, refused in enumerate(since, 1):
            which = "latest" if k == len(since) else "later"
            lines.append(f"  - {which} launch, a resume: {fleet_line(refused)} Its units are graded under the launch above, the one it meant to complete.")
        # Only a resume builds on what an earlier launch left behind.
        stands = (fleets.get(group) or {}).get("status") != ANOTHER_STAGING["status"]
        kept = (" The launch above kept its finished units and re-ran what it lost."
                if since or (stands and launch_identity(group).get("resume") and has_report(BUILD / f"{group}-report.json")) else " No unit is graded from it.")
        for k, earlier in enumerate(earlier_launches(group, (graded or {}).get(group)), 1):
            what = "attach" if attached_jobs(group, k) else "launch"
            lines.append(f"  - earlier {what} {k}: {fleet_line(earlier)}{kept}")
    lines += fleet_lines or []
    local = sorted(uid for uid, r in results.items() if r["status"].startswith("local"))
    lines += [f"- **Units graded**: {sum('ungraded' not in r and r['status'] != 'missing' for r in results.values())} of {len(results)}; "
              f"{len(local)} single local debug point(s)" + (f" ({', '.join(local)})" if local else ""), ""]
    lines += summary_section(results)
    lines += ["## Method", "",
              f"- Stimulus: {pat.LAUNCHED_BITS} bits of scrambled IDLE from the scrambler's reset state (seed 0x7FF, all ones), 8 ns UI, "
              f"{pat.EDGE_NS:g} ns linear launch edges ({0.8 * pat.EDGE_NS:g} ns from 10 % to 90 %); the scored window is bits {pat.SCORED_BITS} to {pat.LAUNCHED_BITS - 1} "
              f"(one 2047-bit scrambler period; the MLT-3 levels themselves repeat only after 8188 bits), so the first {pat.SCORED_BITS} UI = "
              f"{pat.SCORED_BITS * pat.UI_NS / 1000:g} us are the settling time. The DC operating point is solved at t = 0 (no UIC).",
              "- Launch: the spec section 4.4 Thevenin source (100 ohm differential), loaded peak `amp` at the far-end MDI, into the section 4.4 Cat 5 channel "
              "(`len_m`; 0 m connects the source straight to the RX transformer) and the DUT's RX transformer and 49.9 ohm pair at nominal values.",
              "- Two stages, because a deck with the 100 m channel in it costs about half an hour of one core: the **line bench** (rx-fe-line-*) drives that launch through "
              "the channel and the DUT's magnetics once per length (they are linear and independent of the PVT point; a fixed 100 fF per pin stands in for the followers' "
              "gate loading) and brings v(rxp) - v(rxn) home on a 1 ns grid; the **replay bench** (rx-fe-replay) drives that waveform, scaled to the launch level, across the "
              "DUT's pins at every PVT point. The **full decks** keep the channel, the magnetics and the DUT in one simulation at tt / 27 C / 3.30 V and are the check of the replay.",
              "- Numerics: ngspice-47, KLU, Gear, abstol 1e-10, the default trtol of 7 and a 1 ns maximum step. The channel's response is not converged at looser trtol: "
              "on a 1 us probe of the 100 m deck, trtol 20 and 50 change the first edge's peak at the slicer input by 14 % and 45 %, while trtol 3 or a 0.5 ns maximum step move it by under 0.1 %.",
              "- Each deck holds five instances of the DUT: boost codes 00 (flat), 01, 10, 11 and one control instance whose reference pair is swapped.",
              "- Best phase: the latency is found by correlating the launched levels with the flat code's slicer input (1 ns steps around the channel delay), "
              "then one fixed sampling phase is chosen per run and per instance from the eight 1 ns phases of the UI, with the launched sequence known (no CDR). "
              "The sequence check compares the decoded slicer outputs (`sp` high = +1 at the pins, `sn` high = -1) with the launched level at every scored UI.",
              "- Eye: the differential slicer input v(eqp) - v(eqn) sampled at every scored UI on a 0.25 ns phase grid; eye height = the smaller opening between "
              "adjacent levels at the best phase, normalised to the outer-level amplitude A = (mean -1 level - mean +1 level) / 2; eye width = the contiguous "
              f"phase interval around the best phase on which the height stays positive; slicing margin = the worst distance of a scored sample to the slicer thresholds +/- {gen.THRESHOLD_MV} mV at the best phase for it; slicing width = the interval on which every UI clears them.", ""]
    lines += replay_section(results) + ac_section(results) + eye_section(results) + sequence_section(results) + one_fixed_setting(results) + control_section(results) + terminal_section(results)
    lines += margin_section(results) + provenance_section(results, dut_sha256)
    lines += ["## Failures", ""] + (failures(results) or ["None."])
    lines += ["", "## Still missing for row 17 and row 26", "",
              "- The 45-point grid here is M45 (five MOS corners x three temperatures x three supplies), not row 17's M81: res_ff, res_ss, mimcap_ff and mimcap_ss "
              "are not run (the harness registers res_ff / res_ss but no passive-only MIM corner; its global ff / ss bundles do select the mimcap sections).",
              "- No 200-draw mismatch Monte Carlo, no noise, no BER estimate (spec section 6.1), no CDR and no recovered phase: the sampling phase is a genie-aided best phase.",
              "- Interim evidence only: one 2047-UI period per pattern (section 6.2 asks for at least 2^14 UI), scrambled IDLE only, no frames.",
              "- Ideal bias currents and an ideal tracking threshold reference stand in for the bias and threshold generators; the magnetics and termination are nominal.",
              "- Row 26: the TX fixture, fault and reset cases, the NLP / FLP templates and the magnetics / termination sweeps are not in this record, "
              "and the junction currents recorded are the equalizer pair's (issue #64), not the followers' or the TX driver's.", ""]
    if sha256_file(REPO / DUT) != dut_sha256:
        raise SystemExit("DUT changed during collection; retry with a stable checkout")
    RECORDS.mkdir(parents=True, exist_ok=True)
    md = RECORDS / f"{record_id}.md"
    md.write_text("\n".join(lines))
    js = RECORDS / f"{record_id}.json"
    js.write_text(json.dumps({"record_id": record_id, "git": git, "note": note, "dut_sha256_16": dut, "fleets": fleets,
                              "units": {uid: {k: v for k, v in r.items() if k != "transient" or True} for uid, r in results.items()}},
                             indent=1, default=str) + "\n")
    return md


def by_group(results: dict[str, dict], group: str) -> list[tuple[str, dict]]:
    return [(uid, r) for uid, r in sorted(results.items()) if r["group"] == group]


def pvt(point: dict) -> str:
    return f"{point['corner']} | {point['temp_c']:g} C | {point['vdd']:g} V"


def ac_section(results: dict[str, dict]) -> list[str]:
    out = ["## Equalizer AC response over the 45-point grid (next to the 100 m channel loss it must correct)", "",
           "Gain is the differential output at `eqp` / `eqn` per volt of differential input at the pins, from the #49 bench's fragment. The channel loses 1.9, 11.0 and 16.0 dB at 1, 31.25 and 62.5 MHz; "
           "the loss differences against 1 MHz are 9.1 and 14.1 dB. Boost = a code's tilt (31.25 or 62.5 MHz against 1 MHz) minus the flat code's own tilt; shortfall = loss difference - boost.", "",
           "| corner | T | VDD | gain 00 @ 1 / 31.25 / 62.5 MHz (dB) | gain 01 | gain 10 | gain 11 | boost 01 / 10 / 11 @ 31.25 MHz | boost @ 62.5 MHz | shortfall 10 / 11 @ 31.25 MHz | shortfall 11 @ 62.5 MHz | eq out CM (V) | thresholds +sp / -sn at pins (mV) | DC switching point sp / sn at slicer input v(eqp)-v(eqn) (mV) |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    stats = {"boost10_31": [], "boost11_31": [], "boost11_62": []}
    missing = [r for _, r in by_group(results, "ac") if "ac" not in r]
    if missing:
        out.append(f"**{len(missing)} of the 45 points were not run** ({missing[0]['status'].split(' ')[0]}; see the fleet lines above). The table holds the points that ran.")
        out.append("")
    for uid, r in by_group(results, "ac"):
        if "ac" not in r:
            continue
        a = r["ac"]
        g = a["gains_db"]
        cell = lambda code: " / ".join(fmt(g[code][f], 3) for f in ("1mhz", "31m25mhz", "62m5mhz"))  # noqa: E731
        b = a["boost_db"]
        s = a["shortfall_db"]
        t = a["thresholds"]
        for key, code, f in (("boost10_31", "10", "31m25mhz"), ("boost11_31", "11", "31m25mhz"), ("boost11_62", "11", "62m5mhz")):
            if b[code][f] is not None:
                stats[key].append(b[code][f])
        out.append(f"| {pvt(r['point'])} | {cell('00')} | {cell('01')} | {cell('10')} | {cell('11')} | "
                   f"{' / '.join(fmt(b[c]['31m25mhz'], 2) for c in ('01', '10', '11'))} | {' / '.join(fmt(b[c]['62m5mhz'], 2) for c in ('01', '10', '11'))} | "
                   f"{fmt(s['10']['31m25mhz'], 2)} / {fmt(s['11']['31m25mhz'], 2)} | {fmt(s['11']['62m5mhz'], 2)} | {fmt(t['eq_out_cm_v'], 3)} | "
                   f"{fmt(1e3 * t['sp_in_v'], 4) if t['sp_in_v'] is not None else 'n/a'} / {fmt(1e3 * t['sn_in_v'], 4) if t['sn_in_v'] is not None else 'n/a'} | "
                   f"{fmt(1e3 * t['sp_eq_v'], 4) if t['sp_eq_v'] is not None else 'n/a'} / {fmt(1e3 * t['sn_eq_v'], 4) if t['sn_eq_v'] is not None else 'n/a'} |")
    out += ["", "Boost ranges over the grid: " + "; ".join(f"{k}: {fmt(min(v), 2)} to {fmt(max(v), 2)} dB over {len(v)} points" if v else f"{k}: no data" for k, v in stats.items()) + ".", ""]
    return out


def transient_decks(results: dict[str, dict], len_m: float | None = None, amp: float | None = None) -> list[tuple[str, dict]]:
    """The replay units, by channel length and launch peak."""
    return [(uid, r) for uid, r in sorted(results.items()) if r["group"] == "replay"
            and (len_m is None or r.get("len_m") == len_m) and (amp is None or abs(r.get("amp", 1.0) - amp) < 1e-9)]


def full_decks(results: dict[str, dict], len_m: float) -> list[tuple[str, dict]]:
    return [(uid, r) for uid, r in sorted(results.items()) if r.get("full") and r.get("len_m") == len_m]


def point_of(r: dict) -> PvtPoint:
    return PvtPoint(resolve_corners([r["point"]["corner"]])[0], r["point"]["temp_c"], r["point"]["vdd"])


def nominal_only(decks: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    return [(uid, r) for uid, r in decks if nominal(point_of(r))]


def graded_decks(results: dict[str, dict], len_m: float, amp: float = 1.0) -> list[tuple[str, dict]]:
    """The graded replay decks at ``len_m`` and the 1.00 V launch (``amp``)."""
    return [(uid, r) for uid, r in transient_decks(results, len_m) if abs(r.get("amp", 1.0) - amp) < 1e-9 and "transient" in r]


def length_stats(results: dict[str, dict], len_m: float, with_full: bool = False) -> dict:
    """What the graded replay decks at ``len_m`` (1.00 V peak) show beside
    the per-code pass counts: the wrong UIs in total and at the zero level,
    the fewest errors of a code, the largest eye of a boosted code and the
    slicing margins at the slicer thresholds. With ``with_full`` the
    full decks stand in when no replay deck at ``len_m`` is graded."""
    decks = graded_decks(results, len_m)
    if with_full and not decks:
        decks = [(uid, r) for uid, r in full_decks(results, len_m) if "transient" in r]
    rows = [(uid, code, r["transient"]["codes"][code]) for uid, r in decks for code in EYE_CODES]
    fewest = min(rows, key=lambda row: row[2]["sequence"]["errors"]) if rows else None
    boosted = [row[2]["eye"] for row in rows if row[1] != "00"]
    biggest = max(boosted, key=lambda e: e["height_mv"]) if boosted else None
    margins = [row[2]["eye"]["margin_v"] for row in rows]
    errors = sum(row[2]["sequence"]["errors"] for row in rows)
    return {"n": len(decks), "counts": {c: sum(r["transient"]["codes"][c]["sequence"]["errors"] == 0 for _, r in decks) for c in EYE_CODES},
            "errors": errors, "zero_errors": sum(row[2]["sequence"]["errors_by_level"]["0"] for row in rows),
            "fewest": (fewest[2]["sequence"]["errors"], fewest[1], fewest[0]) if fewest else None,
            "eye": (biggest["height_mv"], biggest["height_norm"]) if biggest else None,
            "positive": sum(m > 0 for m in margins), "margins": len(margins), "tightest_margin_v": min((m for m in margins if m > 0), default=max(margins, default=None))}


def zero_share(stats: dict) -> int:
    """The share, in percent, of a length's wrong UIs that are zero-level UIs."""
    return round(1e2 * stats["zero_errors"] / stats["errors"]) if stats["errors"] else 0


def nominal_deck(results: dict[str, dict], len_m: float) -> dict | None:
    """The graded 1.00 V replay deck at ``len_m`` and tt / 27 C / 3.30 V."""
    return next((r for _, r in nominal_only(graded_decks(results, len_m))), None)


def summary_section(results: dict[str, dict]) -> list[str]:
    """The record's findings, each counted from the units above, never typed in."""
    out = []
    ac = [r["ac"] for _, r in by_group(results, "ac") if "ac" in r]
    if ac:
        boost = lambda code, f: [a["boost_db"][code][f] for a in ac if a["boost_db"][code][f] is not None]  # noqa: E731
        b10, b11, b11h = boost("10", "31m25mhz"), boost("11", "31m25mhz"), boost("11", "62m5mhz")
        out.append(f"- **Equalizer AC ({len(ac)} of 45 points)**: boost over the flat code at 31.25 MHz is {fmt(min(b10), 2)} to {fmt(max(b10), 2)} dB for code 10 "
                   f"and {fmt(min(b11), 2)} to {fmt(max(b11), 2)} dB for code 11, against the 9.1 dB more the 100 m channel loses there than at 1 MHz; "
                   f"at 62.5 MHz code 11 gives {fmt(min(b11h), 2)} to {fmt(max(b11h), 2)} dB against 14.1 dB.")
    flat = length_stats(results, 0)
    if flat["n"]:
        ends = {amp: next((r["transient"]["codes"]["00"]["sequence"]["errors"] for _, r in graded_decks(results, 0, amp)), None) for amp in EXTRA_AMPS}
        c = flat["counts"]
        out.append(f"- **0 m, 1.00 V peak ({flat['n']} of 45 points)**: code 00 (flat) matches the launched sequence at {c['00']} points, codes 01 / 10 / 11 at "
                   f"{c['01']} / {c['10']} / {c['11']}. "
                   + (f"At the launch endpoints (tt / 27 C / 3.30 V) code 00 makes {ends[0.95]} errors at 0.95 V and {ends[1.05]} at 1.05 V."
                      if None not in ends.values() else "The 0 m launch endpoints (0.95 and 1.05 V) were not run."))
    far = length_stats(results, 100)
    if far["n"]:
        c = far["counts"]
        out.append(f"- **100 m, 1.00 V peak ({far['n']} of 45 points)**: codes 00 / 01 / 10 / 11 match the launched sequence at {c['00']} / {c['01']} / {c['10']} / {c['11']} points; "
                   f"the fewest errors are {far['fewest'][0]} of 2047 (code {far['fewest'][1]}, deck {far['fewest'][2]}), and {zero_share(far)} % of the wrong UIs are zero-level UIs. "
                   + (f"The largest eye between adjacent levels behind a boosted code is {fmt(far['eye'][0], 4)} mV ({fmt(far['eye'][1], 3)} of the outer amplitude), "
                      f"while {far['positive']} of {far['margins']} code-points have a positive slicing margin at the +/- {gen.THRESHOLD_MV} mV thresholds "
                      f"({'the tightest of those' if far['positive'] else 'the closest'}, {1e3 * far['tightest_margin_v']:.0f} mV)."
                      if far["eye"] else "No boosted code opens the eye."))
    inter = [r for _, r in graded_decks(results, INTERMEDIATE_LEN_M)]
    if inter:
        r = inter[0]
        out.append(f"- **{INTERMEDIATE_LEN_M} m, 1.00 V peak (tt / 27 C / 3.30 V)**: errors of codes 00 / 01 / 10 / 11 are "
                   + " / ".join(str(r["transient"]["codes"][c]["sequence"]["errors"]) for c in EYE_CODES) + ".")
    a0, a100 = nominal_deck(results, 0), nominal_deck(results, 100)
    if a0 and a100:
        norm = lambda r, c: r["transient"]["codes"][c]["eye"]["height_norm"]  # noqa: E731
        out.append(f"- **Negative controls (tt / 27 C / 3.30 V, 1.00 V peak)**: at 100 m the bypassed equalizer (code 00) leaves {fmt(norm(a100, '00'), 3)} of the outer amplitude between adjacent levels "
                   f"against {fmt(norm(a100, '01'), 3)} and {fmt(norm(a100, '10'), 3)} for codes 01 and 10, and {fmt(norm(a0, '00'), 3)} for code 00 at 0 m.")
    dc = next((r["ac"]["thresholds"] for _, r in by_group(results, "ac") if "ac" in r and nominal(point_of(r))
               and r["ac"].get("thresholds", {}).get("sp_eq_v") is not None), None)
    if dc:
        out.append(f"- **Margin against the DC switching point (tt / 27 C / 3.30 V)**: slicing margins are measured to the ideal +/- {gen.THRESHOLD_MV} mV, "
                   f"while `sp` switches at {fmt(1e3 * dc['sp_eq_v'], 4)} mV in v(eqp) - v(eqn) at DC because the equalizer inverts. "
                   f"A positive margin smaller than the difference in magnitudes ({fmt(abs(abs(1e3 * dc['sp_eq_v']) - float(gen.THRESHOLD_MV)), 2)} mV) does not by itself clear the switching point.")
    controls = [(uid, r) for uid, r in results.items() if "transient" in r]
    if controls:
        strong = sum(r["transient"]["control"]["errors"] > control_reference(r["transient"])[1] for _, r in controls)
        out.append(f"- **Threshold control**: {strong} of {len(controls)} decks with a transient have more errors from the swapped reference than from the same boost code with the right one"
                   + ("." if strong == len(controls) else "; every other deck is listed under Failures."))
    for mode, launch in ((0, "1.05 V peak MLT-3"), (1, "2.80 V peak Manchester")):
        units_here = [r for _, r in by_group(results, "term") if r.get("mode10") == mode and "terminal" in r]
        if units_here:
            bad = sorted({f.split(":")[0] for r in units_here if not r["terminal"]["within_limits"] for f in r["terminal"]["failures"]})
            out.append(f"- **Terminal voltages at 3.63 V, {launch}**: {sum(r['terminal']['within_limits'] for r in units_here)} of {len(units_here)} points are inside the D10 limits"
                       + (f"; the others fail on {', '.join(bad)} (see the table)." if bad else "."))
    return ["## Summary", ""] + out + [""] if out else ["## Summary", ""]




EYE_CODES = ("00", "01", "10", "11")


def replay_section(results: dict[str, dict]) -> list[str]:
    out = ["## Check of the replay: the full decks (channel, magnetics and DUT in one simulation) against the replayed pin waveform, tt / 27 C / 3.30 V", "",
           "Per code: the eye height at the best phase, the eye width (the phase interval with both eyes open), the slicing margin to the +/- "
           f"{gen.THRESHOLD_MV} mV thresholds at its own best phase, the sequence errors of 2047 and the timing margin of the decoded sequence.", "",
           "| length | deck | latency (ns) | pin P min / max (V) | " + " | ".join(f"code {c}: eye mV / width ns / slicing mV / errors / timing ns" for c in EYE_CODES) + " | control errors |",
           "|---|---|---|---|---|---|---|---|---|"]
    for len_m in (0, 100):
        rows = []
        for uid, r in full_decks(results, len_m):
            rows.append(("full", r))
        for uid, r in nominal_only(transient_decks(results, len_m)):
            if abs(r.get("amp", 1.0) - 1.0) < 1e-9:
                rows.append(("replay", r))
        if not rows:
            out.append(f"| {len_m} m | (no deck) | " + " | ".join(["--"] * 7) + " |")
        for kind, r in rows:
            m = r["measurements"]
            head = f"| {len_m} m | {kind} ({r['status']}) | "
            if "transient" not in r:
                out.append(head + " | ".join(["--"] * 7) + " |")
                continue
            cells = [fmt_ns(r["transient"]["latency_ns"]), f"{fmt(m.get('vpin_p_min'), 4)} / {fmt(m.get('vpin_p_max'), 4)}"]
            for c in EYE_CODES:
                e, s = r["transient"]["codes"][c]["eye"], r["transient"]["codes"][c]["sequence"]
                cells.append(f"{fmt(e['height_mv'], 4)} / {fmt(e['eye_width_ns'], 2)} / {fmt(1e3 * e['margin_v'], 3)} / {s['errors']} / {fmt(s['timing_margin_ns'], 2)}")
            cells.append(str(r["transient"]["control"]["errors"]))
            out.append(head + " | ".join(cells) + " |")
    out += ["", "Line benches (what the replay drives):", "",
            "| length | status | launch realized at the far end (V peak) | pin P min / max (V) | pin N min / max (V) |", "|---|---|---|---|---|"]
    for len_m in (0, INTERMEDIATE_LEN_M, 100):
        r = results.get(f"line{len_m}")
        if r is None:
            continue
        if "ungraded" in r or r["status"] == "missing":
            reason = r.get("ungraded") or r.get("tree") or r["status"]
            out.append(f"| {len_m} m | {reason} | -- | -- | -- |")
            continue
        m = r["measurements"]
        peak = min(m["mdi_max"], -m["mdi_min"]) if "mdi_max" in m and "mdi_min" in m else None
        out.append(f"| {len_m} m | {r['status']} | {fmt(peak, 4)} | {fmt(m.get('vpin_p_min'), 4)} / {fmt(m.get('vpin_p_max'), 4)} | {fmt(m.get('vpin_n_min'), 4)} / {fmt(m.get('vpin_n_max'), 4)} |")
    return out + [""]


def eye_section(results: dict[str, dict]) -> list[str]:
    out = ["## Eye at the slicer input (tt / 27 C / 3.30 V; codes 00 flat, 01, 10, 11)", "",
           "Height in mV differential at the best phase and normalised to the outer-level amplitude A; width is the phase interval with both eyes open; the slicing margin is the worst "
           f"distance of a scored sample to the +/- {gen.THRESHOLD_MV} mV slicer thresholds, at its own best phase (with the eye height there).", "",
           "| length | launch peak (V) | code | latency (ns) | best eye phase in UI (ns) | eye height (mV) | A (mV) | height / A | eye width (ns) | slicing margin (mV) | slicing width (ns) | levels P / Z / N (mV) |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for len_m in LENGTHS:
        decks = transient_decks(results, len_m)
        for amp in (*EXTRA_AMPS, 1.0):
            for uid, r in nominal_only(decks):
                if abs(r.get("amp", 1.0) - amp) > 1e-9:
                    continue
                if "transient" not in r:
                    out.append(f"| {len_m} m | {amp:g} | (deck {r['status']} {r.get('ungraded', '')}) | " + " | ".join(["--"] * 10) + " |")
                    continue
                for code in EYE_CODES:
                    e = r["transient"]["codes"][code]["eye"]
                    lv = e["levels_v"]
                    out.append(f"| {len_m} m | {amp:g} | {code} | {fmt_ns(r['transient']['latency_ns'])} | {fmt(e['phase_rel_ns'], 2)} | {fmt(e['height_mv'], 4)} | "
                               f"{fmt(1e3 * e['amplitude_v'], 4)} | {fmt(e['height_norm'], 3)} | {fmt(e['eye_width_ns'], 2)} | {fmt(1e3 * e['margin_v'], 3)} | "
                               f"{fmt(e['slicing_width_ns'], 2)} | {fmt(1e3 * lv['p'], 0)} / {fmt(1e3 * lv['z'], 0)} / {fmt(1e3 * lv['n'], 0)} |")
    out += ["", "Intermediate length (tt / 27 C / 3.30 V, 1.00 V peak):", "",
            "| length | code | eye height (mV) | height / A | eye width (ns) | slicing margin (mV) | sequence errors |", "|---|---|---|---|---|---|---|"]
    for uid, r in nominal_only(transient_decks(results, INTERMEDIATE_LEN_M)):
        if "transient" not in r:
            out.append(f"| {INTERMEDIATE_LEN_M} m | (deck {r['status']}) | " + " | ".join(["--"] * 5) + " |")
            continue
        for code in EYE_CODES:
            e = r["transient"]["codes"][code]
            out.append(f"| {INTERMEDIATE_LEN_M} m | {code} | {fmt(e['eye']['height_mv'], 4)} | {fmt(e['eye']['height_norm'], 3)} | {fmt(e['eye']['eye_width_ns'], 2)} | "
                       f"{fmt(1e3 * e['eye']['margin_v'], 3)} | {e['sequence']['errors']} |")
    return out + [""]


def sequence_section(results: dict[str, dict]) -> list[str]:
    out = ["## Sequence check over the 45-point grid (slicer outputs against the launched MLT-3, best phase, 1.00 V peak)", "",
           "Errors are scored UIs (of 2047) whose decoded slicer output differs from the launched level; the timing margin is the smallest distance from a sample to a "
           "slicer transition (half a UI at most). A deck that did not complete is reported as such, never dropped.", ""]
    for len_m in LENGTHS:
        out += [f"### {len_m} m", "",
                "| corner | T | VDD | latency (ns) | errors 00 | margin ns | errors 01 | margin ns | errors 10 | margin ns | errors 11 | margin ns | codes with zero errors |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        passing = {c: 0 for c in EYE_CODES}
        counted = 0
        for uid, r in transient_decks(results, len_m):
            if abs(r.get("amp", 1.0) - 1.0) > 1e-9:
                continue
            if "transient" not in r:
                out.append(f"| {pvt(r['point'])} | **{r['status']}** {r.get('ungraded', '')} | " + " | ".join(["--"] * 10) + " |")
                continue
            counted += 1
            cells = []
            for code in EYE_CODES:
                s = r["transient"]["codes"][code]["sequence"]
                passing[code] += s["errors"] == 0
                cells += [errors_cell(s), fmt(s["timing_margin_ns"], 2)]
            ok = [code for code in EYE_CODES if r["transient"]["codes"][code]["sequence"]["errors"] == 0]
            out.append(f"| {pvt(r['point'])} | {fmt_ns(r['transient']['latency_ns'])} | " + " | ".join(cells) + f" | {', '.join(ok) or 'none'} |")
        out += ["", f"Zero-error points per code at {len_m} m: " + ", ".join(f"{c}: {n} of {counted}" for c, n in passing.items()) + "."]
    out += [""] + supply_section(results)
    out += ["### Launch endpoints at tt / 27 C / 3.30 V", "",
            "| length | launch peak (V) | errors 00 / 01 / 10 / 11 |", "|---|---|---|"]
    for len_m in LENGTHS:
        for amp in EXTRA_AMPS:
            for uid, r in nominal_only(transient_decks(results, len_m)):
                if abs(r.get("amp", 1.0) - amp) > 1e-9:
                    continue
                if "transient" not in r:
                    out.append(f"| {len_m} m | {amp:g} | deck {r['status']} |")
                    continue
                out.append(f"| {len_m} m | {amp:g} | " + " / ".join(str(r["transient"]["codes"][c]["sequence"]["errors"]) for c in EYE_CODES) + " |")
    return out + [""]


def supply_section(results: dict[str, dict]) -> list[str]:
    decks = [r for _, r in graded_decks(results, 100)]
    if not decks:
        return []
    out = ["### 100 m replay by supply", "",
           "Each graded 1.00 V-peak point counts once. The last column requires zero sequence errors and a positive analog slicing margin from the same boost code. "
           "The decoded sequence and the slicer-input margin each use their own best phase.", "",
           "| supply | graded points | any code with zero errors | same code with zero errors and positive slicing margin |",
           "|---|---|---|---|"]
    for vdd in sorted({r["point"]["vdd"] for r in decks}):
        zero_error_margins = [
            [code["eye"]["margin_v"] for code in r["transient"]["codes"].values() if code["sequence"]["errors"] == 0]
            for r in decks if r["point"]["vdd"] == vdd
        ]
        zero_errors = sum(bool(margins) for margins in zero_error_margins)
        positive_margin = sum(any(margin > 0 for margin in margins) for margins in zero_error_margins)
        out.append(f"| {vdd:.2f} V | {len(zero_error_margins)} | {zero_errors} | {positive_margin} |")
    return out + [""]


def margin_section(results: dict[str, dict]) -> list[str]:
    """Every graded transient deck's errors and slicing margin side by side,
    each with the phase it was taken at, and the codes that have both zero
    errors and a positive margin."""
    decks = [(uid, r) for uid, r in sorted(results.items()) if "transient" in r]
    if not decks:
        return []
    out = ["## Errors and slicing margin of every transient deck", "",
           "Each code cell is: wrong UIs / scored UIs @ the sampling phase of the sequence check, then the slicing margin in mV @ its own phase. "
           "Phases are in ns within the 8 ns UI; the two are chosen separately (Method: best phase), with the launched sequence known and no CDR. "
           "The last column names the codes with zero errors and a positive margin.", "",
           "| unit | deck | length | launch peak (V) | " + " | ".join(f"code {c}" for c in EYE_CODES) + " | zero errors and positive margin |",
           "|---|---|---|---|" + "---|" * (len(EYE_CODES) + 1)]
    # A phase a rounding error short of the whole UI is phase 0.
    phase = lambda ns: fmt(None if ns is None else round(ns, 3) % pat.UI_NS, 3)  # noqa: E731
    for uid, r in decks:
        cells, both = [], []
        for c in EYE_CODES:
            s, e = r["transient"]["codes"][c]["sequence"], r["transient"]["codes"][c]["eye"]
            cells.append(f"{s['errors']} / {s.get('uis', 'n/a')} @ {phase(s.get('phase_ns'))}; {1e3 * e['margin_v']:.1f} @ {phase(e.get('margin_phase_ns'))}")
            if s["errors"] == 0 and e["margin_v"] > 0:
                both.append(c)
        out.append(f"| {uid} | {'full' if r.get('full') else 'replay'} | {r['len_m']:g} m | {r.get('amp', 1.0):g} | " + " | ".join(cells) + f" | {', '.join(both) or 'none'} |")
    return out + [""]


def provenance_section(results: dict[str, dict], dut_sha256: str) -> list[str]:
    """Each expected unit's completion status and the run it was graded from."""
    known = {uid: r["provenance"] for uid, r in sorted(results.items()) if r.get("provenance")}
    if not known:
        return []
    out = ["## Identities, provenance and completion", "",
           f"- **DUT**: {DUT}, sha256 {dut_sha256}; every unit graded from a deck with the DUT in it ran exactly this file (its receipt's include digest)."]
    stamps: dict[tuple, int] = {}
    for p in known.values():
        worker = p.get("worker_pdk") or {}
        key = (worker.get("variant"), worker.get("stamp_sha256"), p.get("pinned_pdk_stamp"))
        stamps[key] = stamps.get(key, 0) + 1
    for (variant, stamp, pinned), n in sorted(stamps.items(), key=str):
        verdict = (f"the request pinned {PDK_REL}, so none of them is graded" if pinned and variant != PDK_REL else
                   "the stamp the request pinned" if stamp and stamp == pinned else
                   f"the request pinned {pinned}, so none of them is graded" if pinned else "the request pinned none")
        out.append(f"- **Worker PDK** ({n} units): {variant or 'not stated'}, SOURCES stamp sha256 {stamp or 'not stated in the receipt'}; {verdict}.")
    benches = {name: digest for p in known.values() for name, digest in p["includes"].items() if name != Path(DUT).name}
    out += ["- **Bench files and models**, as the receipts name them: " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(benches.items())) + ".", ""]
    stimuli = {(r["len_m"], r["amp"], p["stimulus"]["unit"], p["stimulus"]["pin_sha256"], n, d)
               for uid, p in known.items() if "stimulus" in p for r in (results[uid],)
               for n, d in p["includes"].items() if n.startswith("rx_fe_replay")}
    if stimuli:
        out += ["Replay stimuli: the line unit whose `pin.txt` the replay was written from, and the staged fragment holding it with the five instances.", "",
                "| length | launch peak (V) | line unit | pin.txt sha256 | replay fragment | fragment sha256 |", "|---|---|---|---|---|---|"]
        out += [f"| {length:g} m | {amp:g} | {unit} | {pin} | {name} | {digest} |" for length, amp, unit, pin, name, digest in sorted(stimuli)] + [""]
    out += ["Every expected unit, with the first 16 digits of its staged deck's and its receipt's (`unit.json`) sha256; the full digests, and each output's, are in the JSON beside this record.", "",
            "| unit | group | completion | fleet job | deck sha256 | receipt sha256 |", "|---|---|---|---|---|---|"]
    for uid, r in sorted(results.items(), key=lambda item: (item[1]["group"], item[0])):
        p = known.get(uid)
        status = r["status"] + ("; " + (r.get("tree") or "not run") if r["status"] == "missing" else f"; not graded: {r['ungraded']}" if "ungraded" in r else "; graded")
        out.append(f"| {uid} | {r['group']} | {status} | "
                   + (f"{p['job_id'] or 'none'} | {p['deck_sha256'][:16]} | {p['receipt_sha256'][:16]} |" if p else "-- | -- | -- |"))
    return out + [""]


def one_fixed_setting(results: dict[str, dict]) -> list[str]:
    out = ["## Does one fixed equalizer setting cover 0 to 100 m?", ""]
    table = {}
    for len_m in LENGTHS:
        decks = graded_decks(results, len_m) or [(uid, r) for uid, r in full_decks(results, len_m) if "transient" in r]
        table[len_m] = {c: sum(r["transient"]["codes"][c]["sequence"]["errors"] == 0 for _, r in decks) for c in EYE_CODES}
        table[len_m]["_n"] = len(decks)
    inter = [(uid, r) for uid, r in nominal_only(transient_decks(results, INTERMEDIATE_LEN_M)) if "transient" in r]
    cover = [c for c in EYE_CODES if all(table[len_m][c] == table[len_m]["_n"] and table[len_m]["_n"] for len_m in LENGTHS)]
    out += ["At each endpoint length, a code covers the graded points if it decodes every scored UI in each 1.00 V-peak deck. The 50 m column shows the nominal replay.", ""]
    out += ["| code | 0 m: zero-error points | 100 m: zero-error points | 50 m (tt / 27 C / 3.30 V) |", "|---|---|---|---|"]
    for c in EYE_CODES:
        mid = next((r["transient"]["codes"][c]["sequence"]["errors"] for _, r in inter), None)
        out.append(f"| {c} | {table[0][c]} of {table[0]['_n']} | {table[100][c]} of {table[100]['_n']} | {'not run' if mid is None else f'{mid} errors'} |")
    out.append("")
    if not table[0]["_n"] or not table[100]["_n"]:
        out.append("Not decidable from this record: a length has no graded deck.")
    elif cover:
        codes = ", ".join(f"`{c}`" for c in cover)
        out.append(f"**Yes.** The sequence matches at every graded point at both endpoint lengths with {codes}.")
    else:
        maxima = []
        for len_m in LENGTHS:
            counts = table[len_m]
            best = max(counts[c] for c in EYE_CODES)
            codes = ", ".join(f"`{c}`" for c in EYE_CODES if counts[c] == best)
            maxima.append(f"At {len_m} m, the maximum is {best} of {counts['_n']} zero-error points ({codes}).")
        out.append("**No.** " + " ".join(maxima))
        covering = {len_m: [c for c in EYE_CODES if table[len_m][c] == table[len_m]["_n"]] for len_m in LENGTHS}
        if covering[0] and covering[100]:
            out.append("Two settings cover the two lengths on the points run (one per length); the adaptation loop that would choose between them is out of scope.")
        elif covering[0]:
            far = length_stats(results, 100, with_full=True)
            out.append("Every code has sequence errors at some graded 100 m points. "
                       f"At 100 m the boosted codes open the eye between adjacent levels to {fmt(far['eye'][0], 4)} mV at most ({fmt(far['eye'][1], 3)} of the outer amplitude), "
                       f"but {zero_share(far)} % of the wrong UIs are zero-level UIs and {far['positive']} of {far['margins']} code-points keep every scored UI clear of the +/- {gen.THRESHOLD_MV} mV thresholds "
                       "(a slicing margin above zero): the channel's ISI moves the zero level by more than the thresholds allow. The channel removes 9.1 dB more at 31.25 MHz than at 1 MHz and 14.1 dB more at 62.5 MHz (spec section 4.4); the equalizer "
                       "must put that back, and a single-pole shelf cannot follow a square-root loss (the AC table's shortfall at 62.5 MHz). The record does not say which change would close it.")
        else:
            out.append("Every code has sequence errors at some graded 0 m points.")
    return out + [""]


def control_section(results: dict[str, dict]) -> list[str]:
    out = ["## Negative controls", "", "### Equalizer bypassed (code 00, flat) against the boosted codes at 100 m", "",
           "Eye height normalised to the outer-level amplitude A, since a bypass changes the gain too. tt / 27 C / 3.30 V, 1.00 V peak.", "",
           "| length | code | eye height (mV) | A (mV) | height / A | eye width (ns) | sequence errors |", "|---|---|---|---|---|---|---|"]
    for len_m in LENGTHS:
        for uid, r in nominal_only(transient_decks(results, len_m)):
            if abs(r.get("amp", 1.0) - 1.0) > 1e-9 or "transient" not in r:
                continue
            for code in EYE_CODES:
                e, s = r["transient"]["codes"][code]["eye"], r["transient"]["codes"][code]["sequence"]
                out.append(f"| {len_m} m | {code} | {fmt(e['height_mv'], 4)} | {fmt(1e3 * e['amplitude_v'], 4)} | {fmt(e['height_norm'], 3)} | {fmt(e['eye_width_ns'], 2)} | {s['errors']} |")
    for kind, decks in (("full deck", [(u, r) for len_m in LENGTHS for u, r in full_decks(results, len_m)]),):
        for uid, r in decks:
            if "transient" not in r:
                continue
            for code in EYE_CODES:
                e, s = r["transient"]["codes"][code]["eye"], r["transient"]["codes"][code]["sequence"]
                out.append(f"| {r['len_m']:g} m ({kind}) | {code} | {fmt(e['height_mv'], 4)} | {fmt(1e3 * e['amplitude_v'], 4)} | {fmt(e['height_norm'], 3)} | {fmt(e['eye_width_ns'], 2)} | {s['errors']} |")
    out += ["", "### One threshold moved to the wrong side of a level (control instance: reference pair swapped)", "",
            f"The control instance in every deck has vrefp / vrefn swapped, so `sp` fires while v(eqp) - v(eqn) is below +{gen.THRESHOLD_MV} mV and `sn` while it is above -{gen.THRESHOLD_MV} mV: each threshold "
            "sits across the zero level. Its sequence comparison must fail wherever the same code with the right reference passes; the control code column is the code the deck gives it.", "",
            "| length | corner | T | VDD | control code | control errors | errors of the same code with the right reference | errors per phase (control) | verdict |", "|---|---|---|---|---|---|---|---|---|"]
    for len_m in LENGTHS:
        for uid, r in transient_decks(results, len_m):
            if "transient" not in r:
                continue
            c, (code, ref) = r["transient"]["control"], control_reference(r["transient"])
            verdict = "fails as required" if c["errors"] > ref else ("uninformative: the reference already fails" if ref else "CONTROL PASSES")
            amp = r.get("amp", 1.0)
            out.append(f"| {len_m} m{'' if abs(amp - 1.0) < 1e-9 else f' @ {amp:g} V peak'} | {pvt(r['point'])} | {code} | {c['errors']} | {ref} | {c['errors_by_phase']} | {verdict} |")
        for uid, r in full_decks(results, len_m):
            if "transient" not in r:
                continue
            c, (code, ref) = r["transient"]["control"], control_reference(r["transient"])
            verdict = "fails as required" if c["errors"] > ref else ("uninformative: the reference already fails" if ref else "CONTROL PASSES")
            out.append(f"| {len_m} m | {pvt(r['point'])} (full deck) | {code} | {c['errors']} | {ref} | {c['errors_by_phase']} | {verdict} |")
    return out + [""]


def terminal_section(results: dict[str, dict]) -> list[str]:
    out = ["## Signed terminal voltages on the section 6.6 short link at 3.63 V", "",
           "The far-end source calibrated to 1.05 V peak (100BASE-TX MLT-3) or 2.80 V peak (10BASE-TX Manchester), into a direct connection (an electrically short lossless "
           "100 ohm link) and the DUT's RX transformer and 49.9 ohm pair. Extrema over the whole run, per device: MFP / MFN are the 6 V followers whose gates are the pins, "
           "MEP / MEN the 3.3 V equalizer pair that receives the shifted signal (boost code 11). Limits (DR-0001 D10): |VGS|, |VGD|, |VGB| <= 6.0 V and |VDS| <= 6.6 V for the "
           "6 V devices, 3.63 V for the 3.3 V devices; no body junction forward-biased beyond 0.3 V. Ideal pin peaks: 4.16 V (1.05 V) and 5.03 V (2.80 V).", ""]
    for mode, launch in ((0, "100BASE-TX, 1.05 V peak MLT-3"), (1, "10BASE-TX, 2.80 V peak Manchester")):
        out += [f"### {launch}", "",
                "| corner | T | VDD | pin P min / max (V) | pin N min / max (V) | device | VGS min / max | VGD min / max | VGB min / max | VDS min / max | VBS min | VBD min | worst margin (V) | within limits |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        units_here = [r for _, r in by_group(results, "term") if r.get("mode10") == mode]
        missing = [r for r in units_here if "terminal" not in r]
        if missing:
            out.append(f"**{len(missing)} of the {len(units_here)} points at 3.63 V were not run** ({missing[0]['status'].split(' ')[0]}; see the fleet lines above). The table holds the points that ran.")
            out.append("")
        for uid, r in by_group(results, "term"):
            if r.get("mode10") != mode:
                continue
            if "terminal" not in r:
                continue
            t = r["terminal"]
            for tag, label in (("mfp", "MFP (6 V)"), ("mfn", "MFN (6 V)"), ("mep", "MEP (3.3 V)"), ("men", "MEN (3.3 V)")):
                d = t["devices"][tag]
                pair = lambda term: f"{fmt(d[term][0], 4)} / {fmt(d[term][1], 4)}"  # noqa: E731
                gate, drain = (6.0, 6.6) if tag in ("mfp", "mfn") else (3.63, 3.63)
                big = lambda term: max(abs(d[term][0] or 0), abs(d[term][1] or 0))  # noqa: E731
                margins = [gate - big("vgs"), gate - big("vgd"), gate - big("vgb"), drain - big("vds"), drain - big("vbs"), drain - big("vbd"),
                           0.3 - max(d["vbs"][1] or 0, d["vbd"][1] or 0)]
                fails = [f for f in t["failures"] if f.startswith(tuple(f"{term}_{tag}" for term in ("vgs", "vgd", "vgb", "vds", "vbs", "vbd")))]
                out.append(f"| {pvt(r['point'])} | {fmt(t['pin_p_v'][0], 4)} / {fmt(t['pin_p_v'][1], 4)} | {fmt(t['pin_n_v'][0], 4)} / {fmt(t['pin_n_v'][1], 4)} | {label} | "
                           f"{pair('vgs')} | {pair('vgd')} | {pair('vgb')} | {pair('vds')} | {fmt(d['vbs'][0], 4)} | {fmt(d['vbd'][0], 4)} | {fmt(min(margins), 3)} | "
                           f"{'yes' if not fails else 'NO: ' + '; '.join(fails)} |")
        out.append("")
    out += excursion_section(results)
    return out


def excursion_section(results: dict[str, dict]) -> list[str]:
    """Row 26's excursion duration and junction current of the equalizer pair
    (issue #64), per launch and point: how far each drain rose above AVDD (the
    D10 screen at this supply), for how long over the launch, and the extrema
    of its drain-body and source-body diode currents. The diode currents are
    ngspice's ``ibd`` / ``ibs``: the reverse leakage, not the displacement
    current that charges the junction capacitance during an edge."""
    out = ["### Excursions above AVDD and junction currents of the equalizer pair (row 26)", "",
           "The bleeds of issue #64 (750 kohm from each output to vss) hold the cut-off output below the rail; before them the superseded netlist's output "
           "rose up to 17 mV above AVDD at ss / -40 C on the 2.80 V launch. A drain above AVDD is past the D10 screen at this supply; the stress time "
           f"counts only rises past {gen.EXCURSION_FLOOR_V * 1e3:g} mV, the transient's own tolerance of the rail (reltol 1e-3 on 3.63 V), while the time at all "
           "counts any rise. The junction currents are the diode currents ngspice reports (negative in reverse bias): the picoamperes of leakage, "
           "not the displacement current through the junction capacitance that carries the feedthrough.", ""]
    rows = []
    for mode, launch in ((0, "1.05 V peak MLT-3"), (1, "2.80 V peak Manchester")):
        for uid, r in by_group(results, "term"):
            t = r.get("terminal") or {}
            if r.get("mode10") != mode or "excursion" not in t:
                continue
            for tag, label in (("mep", "MEP"), ("men", "MEN")):
                e = t["excursion"][tag]
                amps = lambda pair: "n/a" if pair[0] is None else f"{fmt(pair[0] * 1e12, 3)} / {fmt(pair[1] * 1e12, 3)}"  # noqa: E731
                over = "n/a" if e["over_v"] is None else f"{e['over_v'] * 1e3:.1f}"
                rows.append(f"| {launch} | {pvt(r['point'])} | {label} | {over} | "
                            f"{fmt(e['over_ns'], 2)} | {fmt(e['stress_ns'], 2)} | {amps(e['ijbd_a'])} | {amps(e['ijbs_a'])} |")
    if rows:
        out += ["| launch | corner | T | VDD | device | drain above AVDD, peak (mV) | time above AVDD (ns) | stress time past 4 mV (ns) | drain-body diode current min / max (pA) | source-body diode current min / max (pA) |",
                "|---|---|---|---|---|---|---|---|---|---|", *rows, ""]
    else:
        out += ["No terminal point ran.", ""]
    return out


def failures(results: dict[str, dict]) -> list[str]:
    out = []
    missing: dict[str, int] = {}
    for uid, r in sorted(results.items()):
        if r["status"] == "missing" and not r.get("tree"):
            missing[r["group"]] = missing.get(r["group"], 0) + 1
        elif "ungraded" in r:
            out.append(f"- {uid}: {r['ungraded']}")
        elif "terminal" in r and not r["terminal"]["within_limits"]:
            out.append(f"- {uid}: terminal limits: " + "; ".join(r["terminal"]["failures"][:4]))
        elif "transient" in r and r["group"] == "replay":
            bad = [f"{c}: {r['transient']['codes'][c]['sequence']['errors']}" for c in EYE_CODES if r["transient"]["codes"][c]["sequence"]["errors"]]
            if len(bad) == len(EYE_CODES):
                out.append(f"- {uid}: sequence fails in every code ({', '.join(bad)})")
        if "transient" in r and not r["transient"]["control"]["errors"]:
            out.append(f"- {uid}: the threshold control did NOT fail")
    if missing:
        out.append("- Not run (" + ", ".join(f"{g}: {n}" for g, n in sorted(missing.items())) + "): no complete fleet unit came back for these points (see the fleet lines above) and the grid was not run locally; these points are pending, not passed.")
    stale: dict[str, int] = {}
    for uid, r in sorted(results.items()):
        if r["status"] == "missing" and r.get("tree"):
            stale[r["group"]] = stale.get(r["group"], 0) + 1
    if stale:
        out.append("- Not graded from the trees on disk (" + ", ".join(f"{g}: {n}" for g, n in sorted(stale.items())) + "): those trees ran another staging of the decks (the netlist or a bench "
                    "changed since they ran); these points are pending, not passed.")
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "submit", "attach", "collect", "local", "units", "rerender"])
    ap.add_argument("--note", help="for `collect` / `rerender`: a line for the record")
    ap.add_argument("--resume", action="store_true", help="for `submit`: klt sim --resume, to re-launch the shards a capacity refusal left unlaunched")
    ap.add_argument("rest", nargs="*", help="groups for `submit`, the unit id for `local`, the record id for `rerender`, "
                                          "or for `attach` a group and the fleet job ids (`klt-sim-...`) to collect")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.command == "stage":
        requests = stage()
        for group, path in requests.items():
            print(f"{group}: {len(json.loads(path.read_text())['decks'])} decks; request {path}")
        return 0
    if args.command == "submit":
        groups = args.rest or [g for g in EXPERIMENTS if (BUILD / f"{g}.request.json").exists()]
        return max(submit(group, args.resume) for group in groups)
    if args.command == "attach":
        if len(args.rest) < 2:
            ap.error("attach takes a group and at least one fleet job id")
        return attach(args.rest[0], args.rest[1:])
    if args.command == "local":
        return run_local(args.rest[0])
    if args.command == "rerender":
        return rerender(args.rest[0], args.note)
    if args.command == "units":
        for uid, meta in sorted(units().items()):
            print(uid, meta["group"], meta["params"])
        return 0
    return collect(args.note)


if __name__ == "__main__":
    sys.exit(main())
