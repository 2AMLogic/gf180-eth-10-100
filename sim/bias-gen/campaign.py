#!/usr/bin/env python3
"""Stage, run and grade the bias generator campaign (issue #65).

  stage    compose one deck per unit (sim/harness/runner.compose_deck, relocated
           by sim/harness/batch.relocate) and one `klt sim` request per group
  submit   `klt sim <request> --backend batch --wait-for-capacity 600`
  collect  grade every unit and write the append-only record under records/
  local    one unit on this host (a debug point, never a grid)

Groups: `bias` (the four generator benches over M81), `trim` (the 64-code sweep
with the real and with the ideal bias over M81), `traffic` (the real-bias TX
traffic benches over M81 on the held codes; TX codes from --codes), `typ` (the
ideal-bias TX traffic and the RX benches, real and ideal, at tt / 27 C /
3.30 V, the real ones at the provisioned reference code; the RX benches again
at the reset code 0), and `rx` (the loaded RX and its ideal controls over the
nine temperature/supply points each at ff and ss).

  python3 sim/bias-gen/campaign.py stage [--codes codes.json] [--rcodes rcodes.json]
  python3 sim/bias-gen/campaign.py submit bias|trim|traffic|typ|rx [--only bias-gen-op,...]
  python3 sim/bias-gen/campaign.py rcodes [--also DIR] [--from-record FILE]
  python3 sim/bias-gen/campaign.py codes [--also DIR] [--from-record FILE]
  python3 sim/bias-gen/campaign.py collect [--also DIR] [--from-record FILE] [--note TEXT]
  python3 sim/bias-gen/campaign.py local <unit-id>

The reference trim (issue #155): the op bench runs all 32 reference codes as
operating points beside its two mode points, so its 27 C / 3.30 V unit of each
process case is that case's calibration sweep; `rcodes` reads them (the
fleet's units first, else a local debug unit, which the record then labels
`local`) into _build/rcodes.json. Every real-bias unit carries its process
case's code, held over temperature and supply as spec section 6.3 holds the
TX codes. Omitting --rcodes selects reset code 0 for calibration. A supplied map
must cover all nine cases. The export binds codes from verified fleet sweeps
to their bias netlist, bandgap and worker model set.

`submit --only` launches the named experiments of a group alone (issue #132:
the generator's op bench over M81, with the other benches left as not run);
the units stay planned, so the record counts them as missing, not as passed.

Each launch writes its report and outputs to its own directory (`--resume`
reuses the last one), and `collect` reads only the group's latest launch: the
request must still be the one submitted, the report must name only its units,
the report and the unit's receipt must both show a completed run of the staged
deck with the includes captured at `stage`, the values must come from declared
outputs that the receipt hashes, and the benches and netlists must be the ones
staged. Anything else is listed as having no measurements, with why.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import os
import re
import shutil
import sys
import uuid
from collections import Counter
from decimal import Decimal
from pathlib import Path

PDK_VARIANT = "gf180mcuD"
os.environ.setdefault("GF180_PDK_PATH", str(Path.home() / ".ciel" / PDK_VARIANT))

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import batch, report, runner, toolchain  # noqa: E402
from harness.batch import worker_pdk  # noqa: E402
from harness import pdk as pdk_mod  # noqa: E402
from harness import testbench as tb_mod  # noqa: E402
from harness.corners import PvtPoint, default_pvt_grid, resolve_corners  # noqa: E402
from measure import tx_waveform as tw  # noqa: E402
from measure.reference_trim import (  # noqa: E402
    RECOMMITS, RT_BITS, RTRIM_RESET, SHUNT_VOLTAGE_LIMITS, STARTUP_END_US,
    REFERENCE_NETLISTS, calibration_issue, deck_sections, read_rcodes, reference_inputs, reference_text, rtrim_of,
)
from measure.tx_grade import grade_trim, grade_unit, not_ready  # noqa: E402

BUILD = HERE / "_build"
STAGE = BUILD / "stage"
RECORDS = HERE / "records"
#: (per-unit timeout s, decks per fleet job). A job runs its decks in waves of
#: POOL; the whole-job bound is stated, so klt does not take the serial sum. Few
#: large jobs: a launch per 9 decks ran into the fleet's instance cap.
GROUPS = {"bias": (380, 54), "trim": (380, 27), "traffic": (600, 27), "typ": (1500, 10), "rx": (900, 24)}
#: The real-bias TX traffic benches over M81 (rows 9 and 14 with the generator).
M81_TRAFFIC = {"mlt3": "bias-tx-mlt3", "10baset": "bias-tx-10baset"}
TRAFFIC_MODE = {"mlt3": "100", "10baset": "10"}
DEFAULT_AMPLITUDE_CODE = 32
#: When the start-up bench applies the reference code (sim/bias-gen/gen_benches.py).
COMMIT_S = 200e-6
#: The reference trim (issue #155): the unit current's target through iref100
#: (48 units).
I_REF100_NOM = 2.4e-3
POOL = 8
JOB_TIMEOUT_S = 3600
MAX_CONCURRENT_JOBS = 6
BIAS_BENCHES = ("bias-gen-op", "bias-gen-startup", "bias-gen-dead", "bias-gen-eq")
BIAS_DC_NETLISTS = (*REFERENCE_NETLISTS, "design/netlist/tx_line_driver.spice", "design/netlist/eth_rx_fe.spice")
TRIM_BENCHES = {"real": "bias-tx-trim", "ideal": "tx-driver-trim"}
TRAFFIC = {"mlt3": {"real": "bias-tx-mlt3", "ideal": "tx-driver-mlt3"},
           "10baset": {"real": "bias-tx-10baset", "ideal": "tx-driver-10baset"}}
OUTPUTS = {"bias-gen-eq": ["eq.txt"], "bias-tx-mlt3": ["mdi.txt"], "tx-driver-mlt3": ["mdi.txt"],
           "bias-tx-10baset": ["mdi.txt"], "tx-driver-10baset": ["mdi.txt"]}
TYP = ("tt", 27.0, 3.3)
RX_CORNERS = ("ff", "ss")
RX_TAIL_KEYS = ("i_tail_fol", "i_tail_eq", "i_tail_slicer")
RX_AC_KEYS = ("v_st", "eq_out_cm_v", "gain11_62m5mhz_db", "th_sp_in_v", "th_sn_in_v")
RX_TERM_KEYS = ("rxp_min", "st_min", "st_max")
#: DR-0001 D11's allowance for reference and bias.
ALLOWANCE_W = 1e-3
#: The widest reference spread the six-bit ladder admits (DR-0006, Context).
LADDER_SPREAD_MAX = (0.6 + 63 * 0.016) / 1.4


def points() -> list[PvtPoint]:
    return default_pvt_grid("m81")


def typ_point() -> PvtPoint:
    return PvtPoint(resolve_corners([TYP[0]])[0], TYP[1], TYP[2])


def rx_plan(group: str, point: PvtPoint, code: int) -> list[tuple[str, str, str, PvtPoint, dict]]:
    planned = []
    for suffix in ("", "-ideal"):
        ref = {"rtrim": code} if not suffix else {}
        ac, term = f"bias-rx-ac{suffix}", f"bias-rx-term{suffix}"
        planned.append((group, f"{ac}_{point.corner_id}", ac, point, ref))
        for mode in ("0", "1"):
            planned.append((group, f"{term}-m{mode}_{point.corner_id}", term, point, {"mode10": mode, **ref}))
    return planned


def plan(codes: dict | None, rcodes: dict | None = None) -> list[tuple[str, str, str, PvtPoint, dict]]:
    """``(group, unit id, experiment, point, parameter overrides)``.

    Every real-bias unit carries its process case's reference code.
    """
    out = []
    for point in points():
        code = RTRIM_RESET if rcodes is None else rtrim_of(rcodes, point.corner.name)
        out += [("bias", f"{b}_{point.corner_id}", b, point, {"rtrim": code}) for b in BIAS_BENCHES]
        out += [("trim", f"{TRIM_BENCHES['real']}_{point.corner_id}", TRIM_BENCHES["real"], point, {"rtrim": code}),
                ("trim", f"{TRIM_BENCHES['ideal']}_{point.corner_id}", TRIM_BENCHES["ideal"], point, {})]
        for bench, exp in M81_TRAFFIC.items():
            mode = TRAFFIC_MODE[bench]
            amplitude = amplitude_code(codes, "real", point.corner.name, mode, default=DEFAULT_AMPLITUDE_CODE)
            over = {} if amplitude is None else amplitude_words(codes, "real", point.corner.name, mode, amplitude)
            out.append(("traffic", f"{exp}_{point.corner_id}", exp, point, {**over, "rtrim": code}))
        if point.corner.name in RX_CORNERS:
            out.extend(rx_plan("rx", point, code))
    point = typ_point()
    code = RTRIM_RESET if rcodes is None else rtrim_of(rcodes, TYP[0])
    for bench, pair_ in TRAFFIC.items():  # the ideal-bias twin at tt, for the typical-corner table
        exp, mode = pair_["ideal"], TRAFFIC_MODE[bench]
        # A mode whose sweep selected no code still runs, at midscale; the
        # record labels it "default amplitude, calibration unverified".
        amplitude = amplitude_code(codes, "ideal", TYP[0], mode, default=DEFAULT_AMPLITUDE_CODE)
        over = amplitude_words(codes, "ideal", TYP[0], mode, DEFAULT_AMPLITUDE_CODE if amplitude is None else amplitude)
        out.append(("typ", f"{exp}_{point.corner_id}", exp, point, over))
    out.extend(rx_plan("typ", point, code))
    if code != RTRIM_RESET:  # the same RX benches at the reset code, before the host writes it
        out.append(("typ", f"bias-rx-ac-reset_{point.corner_id}", "bias-rx-ac", point, {"rtrim": RTRIM_RESET}))
        for mode in ("0", "1"):
            out.append(("typ", f"bias-rx-term-reset-m{mode}_{point.corner_id}", "bias-rx-term", point, {"mode10": mode, "rtrim": RTRIM_RESET}))
    return out


def amplitude_code(codes: dict | None, bias: str, corner: str, mode: str, *, default: int | None = None) -> int | None:
    """One mode's amplitude code: ``default`` when the corner has no entry, None
    when its sweep selected no code or the entry is not a 6-bit integer."""
    table = (codes or {}).get(bias, {})
    if not isinstance(table, dict):
        return None
    if corner not in table:
        return default
    pair = table[corner]
    code = pair.get(mode) if isinstance(pair, dict) else None
    return code if type(code) is int and 0 <= code <= 63 else None


def calibrated_pair(codes: dict | None, bias: str, corner: str) -> dict[str, int] | None:
    """Both amplitude words the host commits (spec section 6.3), or None unless both qualified."""
    pair = {f"code{mode}": amplitude_code(codes, bias, corner, mode) for mode in ("100", "10")}
    return None if None in pair.values() else pair


def amplitude_words(codes: dict | None, bias: str, corner: str, mode: str, active: int) -> dict[str, int]:
    """A traffic bench's two words: the committed pair when it exists, else a
    single-mode diagnostic of ``active`` with the parked word at 0."""
    return calibrated_pair(codes, bias, corner) or {"code100": 0, "code10": 0, f"code{mode}": active}


def pinned_pdk(sim_dir: Path = SIM) -> pdk_mod.Pdk:
    """Rebuild relocated deck keys offline, without consulting a host installation."""
    config = read_json(sim_dir / "pdk.json")
    return pdk_mod.Pdk(config["name"], Path("/pinned") / PDK_VARIANT, PDK_VARIANT, "pinned",
                       config["model_lib"], config["design_include"],
                       sources_snapshot=toolchain.load_pins(sim_dir)["pdk_version"])


def staging_pdk() -> pdk_mod.Pdk:
    """Pin the process variant as well as SOURCES, which several variants share."""
    pdk = pdk_mod.find_pdk(SIM)
    if pdk.variant != PDK_VARIANT:
        raise SystemExit(f"the PDK found is {pdk.variant}, expected {PDK_VARIANT}")
    return batch.pin_pdk_sources(pdk)


def stage(codes: dict | None, rcodes: dict | None = None) -> None:
    pdk = staging_pdk()
    planned = plan(codes, rcodes)
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    models = batch.request_models(pdk)
    files: dict[str, Path] = {}
    decks: dict[str, list] = {g: [] for g in GROUPS}
    units, benches = {}, {}
    for group, uid, exp, point, over in planned:
        if exp not in benches:
            benches[exp] = tb_mod.load(SIM / exp / "testbench")
        tb = benches[exp]
        sources = dict(zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True))
        for path, data in sources.items():
            if path.name not in files:
                (STAGE / path.name).write_bytes(data)
                files[path.name] = path
            elif (STAGE / path.name).read_bytes() != data:
                raise SystemExit(f"two different inputs are both named {path.name}")
        variant = dataclasses.replace(tb, params={**tb.params, **over})
        if group == "rx" and exp.startswith("bias-rx-term"):
            variant = dataclasses.replace(variant, measure={**variant.measure, "transient_end": "vecmax(time)"})
        deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(variant, pdk, point, num_threads=1), variant.measure),
                                        pdk, {str(path): name for name, path in files.items()})
        (STAGE / f"{uid}.spice").write_text(deck)
        digests = {path: hashlib.sha256(data).hexdigest() for path, data in sources.items()}
        digests[SIM / exp / "testbench" / "tb.json"] = tb.manifest_sha256
        units[uid] = {"group": group, "experiment": exp, "point": point.as_dict(), "params": dict(variant.params),
                      "deck_sha256": file_sha256(STAGE / f"{uid}.spice"),
                      "includes": {name: digests[files[name]] for name in included},
                      "inputs": {os.path.relpath(path, REPO): digest for path, digest in digests.items()}}
        decks[group].append({"id": uid, "deck": f"stage/{uid}.spice", "outputs": outputs_of(exp),
                             "timeout_s": GROUPS[group][0]})
    for group, items in decks.items():
        (BUILD / f"{group}.request.json").write_text(json.dumps(group_request(group, items, models), indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print({g: len(v) for g, v in decks.items()})


def outputs_of(experiment: str) -> list[str]:
    """The files a unit of ``experiment`` declares, so that its receipt hashes them."""
    return [batch.SCALARS, *OUTPUTS.get(experiment, [])]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def group_request(group: str, items: list[dict], models: dict) -> dict:
    """One `klt sim` request for a group's decks.

    The fleet worker must carry the PDK stamp of the staging host, so that the
    library the record quotes is the one simulated.

    No ``options.threads_per_worker``: every deck pins its own
    ``set num_threads=1`` (compose_deck), and the option needs a fleet
    runner the published image (klt 0.10.0) predates, so under the client's
    default version check the submit is refused before launch
    (``batch_runner_feature_unsupported``).
    """
    return {"backend": "batch", "models": models, "decks": items,
            "options": {"timeout_s": GROUPS[group][0], "max_workers": POOL, "require_pdk_match": True},
            "batch": {"job_timeout_s": JOB_TIMEOUT_S}}


def only_request(group: str, only: tuple[str, ...], build: Path = BUILD) -> Path:
    """The group's staged request cut down to the decks of the named experiments.

    Every name must be an experiment of this group. The full request and
    ``units.json`` stay as staged, so the record still counts every unit of the
    group; the cut request is written beside it, one file per selection.
    """
    units = json.loads((build / "units.json").read_text())
    full = json.loads((build / f"{group}.request.json").read_text())
    if not only or not all(only):
        raise SystemExit("--only needs a comma-separated list of experiment names, none empty")
    unknown = set(only) - {units[d["id"]]["experiment"] for d in full["decks"]}
    if unknown:
        raise SystemExit(f"no {group} unit of {', '.join(sorted(unknown))}")
    cut = {**full, "decks": [d for d in full["decks"] if units[d["id"]]["experiment"] in only]}
    path = build / f"{group}-only-{'+'.join(sorted(set(only)))}.request.json"
    path.write_text(json.dumps(cut, indent=1) + "\n")
    return path


def read_json(path: Path) -> dict:
    """A JSON object, or ``{}`` when there is none to read."""
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def submit(group: str, resume: bool, only: tuple[str, ...] | None = None) -> int:
    request = BUILD / f"{group}.request.json" if only is None else only_request(group, only, BUILD)
    launch = {"request": request.name, "request_sha256": batch.request_identity(request)}
    launch_path = BUILD / f"launch-{group}.json"
    if resume:
        last = read_json(launch_path)
        if any(last.get(k) != v for k, v in launch.items()) or not last.get("run"):
            raise SystemExit(f"refusing --resume: the {group} request is not the one last launched")
        launch = last
    else:
        launch["run"] = f"run-{group}-{uuid.uuid4().hex}"  # never shared, even by overlapping submits
    run = BUILD / launch["run"]
    run.mkdir(parents=True, exist_ok=True)
    launch_path.write_text(json.dumps(launch) + "\n")
    code, _ = batch.run_fleet(
        request, REPO, outdir=run / "out", report_path=run / "report.json",
        transcript=run / "transcript.log", stdout_path=run / "stdout.json",
        job_flags=("--max-units-per-job", str(GROUPS[group][1]), "--max-concurrent-jobs", str(MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])),
        append=True, announce=False)
    print(f"klt sim {group}{' (' + ', '.join(only) + ')' if only else ''} exit {code}; {run}")
    return code


def current_launch(group: str) -> tuple[dict, Path]:
    """The report of the group's latest launch and that launch's output tree.

    The report is ``{}`` unless the launched request and its decks are still the
    ones on disk and the report names no unit outside that request.
    """
    launch = read_json(BUILD / f"launch-{group}.json")
    request = BUILD / str(launch.get("request"))
    run = BUILD / str(launch.get("run"))
    if not launch.get("run") or not request.is_file() or batch.request_identity(request) != launch.get("request_sha256"):
        return {}, run / "out"
    found = read_json(run / "report.json")
    selected = {d.get("id") for d in read_json(request).get("decks") or []}
    if any(u.get("id") not in selected for u in found.get("units") or []):
        return {}, run / "out"
    return found, run / "out"


def run_local(uid: str) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    return batch.run_grouped_local(BUILD, uid, cwd=REPO, drop_pdk_match=True)


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def equilibria(path: Path) -> list[float]:
    """vfb values where the forcing source's current changes sign."""
    rows = [tuple(map(float, line.split()[:2])) for line in path.read_text().splitlines() if line.strip()]
    return [x1 - y1 * (x1 - x0) / (y1 - y0) for (x0, y0), (x1, y1) in zip(rows, rows[1:]) if (y0 > 0) != (y1 > 0)]


def point_issue(uid: str, point: dict, expected: dict[str, dict]) -> str | None:
    """A unit's name is no evidence of its corner: its PVT must be the resolved campaign point's."""
    corner_id = point.get("corner_id")
    if not corner_id or point != expected.get(corner_id) or not uid.endswith(f"_{corner_id}"):
        return "process sections, temperature or supply do not match the resolved campaign point"
    return None


def deck_issue(deck: str, point: dict) -> str | None:
    """The staged deck must simulate the point it is filed under (a sabotaged build keeps the names)."""
    lines = set(deck.splitlines())
    pvt = {f".temp {point['temp_c']!r}", f".param temp_c={point['temp_c']!r}", f".param vdd_val={point['vdd']!r}"}
    if deck_sections(deck) != point["corner_sections"] or not pvt <= lines:
        return "staged deck's process sections, temperature or supply differ from its campaign point"
    return None


def verified_outputs(uid: str, meta: dict, tree: Path, reported: dict | None, stage: Path, outputs: list[str]) -> dict[str, bytes]:
    """Read the bytes attested by both this run's report and the staged unit's receipt."""
    receipt = read_json(tree / "unit.json")
    try:
        key, result = receipt["key"], receipt["result"]
        for entry in (reported, result):
            status, why = batch.unit_verdict(entry)
            if status != "ok":
                raise ValueError(why)
            if entry.get("missing_outputs") != []:
                raise ValueError("report or receipt does not confirm zero missing outputs")
        for entry in (reported, result, key):
            if not isinstance(entry.get("outputs"), list) or sorted(entry["outputs"]) != sorted(outputs):
                raise ValueError("report or receipt does not list the required outputs")
        deck = stage / f"{uid}.spice"
        digests = {file_sha256(deck), meta["deck_sha256"], key["deck_sha256"], result["deck_sha256"], reported["deck_sha256"]}
        if len(digests) != 1 or {uid} != {result["id"], reported["id"]} or key["deck"] != deck.name:
            raise ValueError("receipt or report is not of the staged deck")
        # A previous attempt can leave a perfectly good receipt for the same deck.
        # klt adds fields (e.g. resumed) to the report, but retains the run's result.
        if any(reported.get(k) != v for k, v in result.items() if k != "outputs"):
            raise ValueError("receipt and report describe different executions")
        if key["includes"] != meta["includes"] or any(file_sha256(deck.parent / name) != digest for name, digest in meta["includes"].items()):
            raise ValueError("the simulated includes are not the netlists captured at `stage`")
        expected = {point.corner_id: point.as_dict() for point in points()}
        if issue := point_issue(uid, meta["point"], expected) or deck_issue(deck.read_text(), meta["point"]):
            raise ValueError(issue)
        data = {name: (tree / name).read_bytes() for name in outputs}
        if any(hashlib.sha256(raw).hexdigest() != receipt["output_sha256"][name] for name, raw in data.items()):
            raise ValueError("an output does not match its recorded digest")
        return data
    except (KeyError, TypeError, AttributeError, OSError) as exc:
        raise ValueError(f"no usable receipt: {type(exc).__name__}: {exc}") from exc


def verified_scalars(uid: str, meta: dict, tree: Path, reported: dict) -> str:
    """Scalar output of a verified run whose bench and netlists still match this checkout."""
    data = verified_outputs(uid, meta, tree, reported, BUILD / "stage", outputs_of(meta["experiment"]))
    try:
        if any(file_sha256(REPO / name) != digest for name, digest in meta["inputs"].items()):
            raise ValueError("bench or netlist changed since `stage`")
        return data[batch.SCALARS].decode(errors="replace")
    except (KeyError, TypeError, AttributeError, OSError) as exc:
        raise ValueError(f"no usable receipt: {type(exc).__name__}: {exc}") from exc


def followup_stamp(request: Path) -> str:
    """Only a request pinned to the campaign variant can qualify a follow-up."""
    models = read_json(request).get("models") or {}
    stamp = (models.get("pdk_expect") or {}).get("stamp_sha256")
    if models.get("pdk") != PDK_VARIANT or not stamp:
        raise SystemExit(f"{request}: expected {PDK_VARIANT} and a pinned model stamp")
    return stamp


def worker_stamp(pdk: dict | None) -> str | None:
    """A SOURCES hash alone cannot distinguish gf180mcuC from gf180mcuD."""
    return pdk.get("stamp_sha256") if pdk and pdk.get("variant") == PDK_VARIANT else None


def followup_source(path: Path, stamp: str) -> tuple[str, dict]:
    """Read and hash the same source snapshot. Its bias jobs supplied the OP and equilibrium units."""
    raw = path.read_bytes()
    record = json.loads(raw)
    if record.get("record_id") != path.stem:
        raise SystemExit(f"{path}: source record ID mismatch")
    jobs = [record.get("jobs", {}).get("bias", {})]
    jobs.extend(job for job in record.get("extra_builds", []) if job.get("group") == "bias")
    for job in jobs:
        # The calibration build also retains individual shards. Its summary
        # grouped workers by SOURCES alone, so check their variants directly.
        workers = [job.get("worker_pdk")]
        if remote := job.get("remote"):
            workers.extend(((shard.get("remote") or shard).get("worker_environment") or {}).get("pdk")
                           for shard in remote.get("shards") or [remote])
        if any(worker_stamp(worker) != stamp for worker in workers):
            raise SystemExit(f"{path}: bias worker does not match {PDK_VARIANT} and the requested model stamp")
    return hashlib.sha256(raw).hexdigest(), record["units"]


def verified_check_outputs(uid: str, meta: dict, found: dict, stamp: str, build: Path, outputs: list[str]) -> dict[str, bytes]:
    """Verify a follow-up check against its request's PDK and its returned receipt."""
    rows = [u for u in found.get("units") or [] if u.get("id") == uid]
    if len(rows) != 1:
        raise ValueError("expected exactly one report entry for the unit")
    if not stamp or unit_stamp(found, uid) != stamp:
        raise ValueError(f"worker PDK variant or stamp is missing or differs from the {PDK_VARIANT} request")
    return verified_outputs(uid, meta, build / "out" / uid, rows[0], build / "stage", outputs)


def unit_shard(report_: dict, uid: str) -> dict:
    shards = ((report_.get("environment") or {}).get("remote") or {}).get("shards") or []
    matches = [shard for shard in shards if uid in (shard.get("unit_ids") or [])]
    return matches[0] if len(matches) == 1 else {}


def unit_job(report_: dict, uid: str) -> str | None:
    """The fleet job that ran this unit, by the same shard rule as its stamp."""
    remote = (report_.get("environment") or {}).get("remote") or {}
    if "shards" in remote or remote.get("split"):
        remote = unit_shard(report_, uid)
    return remote.get("job_id")


#: What a worker's receipt records of one execution, and the stamp klt adds on collection.
RECEIPT_FIELDS = ("key", "result", "output_sha256", "worker_pdk")
STREAMS = ("stdout.bin", "stderr.bin")


def stream_text(path: Path) -> str | None:
    """A collected solver log as text, or ``None`` when there is none to read as such."""
    try:
        return path.read_bytes().decode()
    except (OSError, ValueError):
        return None


def execution_evidence(uid: str, found: dict, build: Path, data: dict[str, bytes], *, keep_streams: bool = False) -> dict:
    """Keep what ties a verified follow-up unit to one fleet execution.

    ``data`` is what :func:`verified_check_outputs` returned. The receipt
    hashes the deck, the includes and each output, so with the output text
    beside it a committed record can be rechecked without the fleet
    (:func:`archived_execution_issue`). This runner's receipt does not hash
    the two streams: their digests are of the collected copies only, and
    ``keep_streams`` keeps that text for a check that reads the solver's log.
    """
    tree = build / "out" / uid
    receipt = read_json(tree / "unit.json")
    job = unit_job(found, uid)
    if not job:
        raise ValueError("the report does not name the fleet job of this unit")
    streams = {name: file_sha256(tree / name) if (tree / name).is_file() else None for name in STREAMS}
    return {"job_id": job, "receipt": {k: receipt[k] for k in RECEIPT_FIELDS if k in receipt},
            "collected_streams_sha256": streams,
            **({"streams": {name: stream_text(tree / name) for name in STREAMS}} if keep_streams else {}),
            "outputs": {name: raw.decode() for name, raw in data.items()}}


def archived_execution_issue(uid: str, unit: dict, stamp: str, outputs: list[str]) -> str | None:
    """Why an archived unit's receipt does not cover its archived outputs and deck, or ``None``."""
    try:
        execution = unit["execution"]
        receipt, texts = execution["receipt"], execution["outputs"]
        key, result = receipt["key"], receipt["result"]
        status, why = batch.unit_verdict(result)
        if status != "ok" or result["missing_outputs"] != [] or result["id"] != uid:
            return why or "the receipt is not of a completed run of this unit"
        if not re.fullmatch(r"klt-sim-[0-9a-f]+", str(execution["job_id"])):
            return "no fleet job"
        if not sorted(texts) == sorted(key["outputs"]) == sorted(result["outputs"]) == sorted(receipt["output_sha256"]) == sorted(outputs):
            return "the receipt and the archive do not hold the same outputs"
        if {unit["deck_sha256"], key["deck_sha256"], result["deck_sha256"]} != {unit["deck_sha256"]} or key["deck"] != f"{uid}.spice":
            return "the receipt is not of the recorded deck"
        if key["includes"] != unit["includes"]:
            return "the receipt is not of the recorded includes"
        if any(hashlib.sha256(text.encode()).hexdigest() != receipt["output_sha256"][name] for name, text in texts.items()):
            return "an archived output does not match the receipt's digest"
        if not stamp or worker_stamp(receipt.get("worker_pdk")) != stamp:
            return f"the receipt's worker is not {PDK_VARIANT} at the recorded model stamp"
        for name, text in execution.get("streams", {}).items():
            if text is not None and hashlib.sha256(text.encode()).hexdigest() != execution["collected_streams_sha256"][name]:
                return "an archived solver log does not match its collected digest"
        expected = {point.corner_id: point.as_dict() for point in points()}
        return point_issue(uid, unit["point"], expected)
    except (KeyError, TypeError, AttributeError) as exc:
        return f"no usable archived receipt: {type(exc).__name__}: {exc}"


def attach_followup(request: Path, build: Path, job: str, max_units: int) -> int:
    """Collect a finished fleet job of a staged follow-up request. Launches nothing.

    Without the submit's own receipt klt compares the job's deck ids with the
    request's and nothing of their content, so this alone does not tie a
    result to a staged deck: ``collect`` does, through the worker's receipt.
    An existing tree is kept, never overlaid with another execution's files.
    """
    if not re.fullmatch(r"klt-sim-[0-9a-f]+", job):
        raise SystemExit("attach needs the fleet job id, klt-sim-<hex>")
    if (build / "out").exists() or (build / "report.json").exists():
        raise SystemExit(f"refusing to attach over an existing run: move {build / 'out'} and {build / 'report.json'} aside first")
    code, _ = batch.run_fleet(
        request, REPO, outdir=build / "out", report_path=build / "report.json",
        transcript=build / "transcript.log", stdout_path=build / "stdout.json",
        job_flags=("--max-units-per-job", str(max_units), "--attach", job), append=True)
    return code


def unit_stamp(report_: dict, uid: str) -> str | None:
    """Only the worker that ran this unit can attest its model set.

    klt merges cached results into a resume report without their original
    environments. Even unanimous stamps belong only to the newly run units.
    """
    env = report_.get("environment") or {}
    remote = env.get("remote") or {}
    if (uid in ((env.get("resume") or {}).get("resumed_ids") or [])
            or any(u.get("id") == uid and u.get("resumed") for u in report_.get("units") or [])):
        return None
    if "shards" in remote or remote.get("split"):
        shard = unit_shard(report_, uid)
        remote = shard.get("remote") or shard
    elif "unit_ids" in remote and uid not in (remote["unit_ids"] or []):
        return None
    return worker_stamp((remote.get("worker_environment") or {}).get("pdk"))


def grade_reference_sweep(res: dict, m: dict) -> None:
    """Set the unit's 32-code reference sweep, or why it has none, from its scalars."""
    if why_not := incomplete(m, [f"{k}_{c}" for k in ("r100", "rrx") for c in range(2 ** RT_BITS)]):
        res["rtrim_sweep_error"] = why_not
        return
    sweep = [m[f"r100_{c}"] for c in range(2 ** RT_BITS)]
    res["rtrim_sweep"] = {"i100": sweep, "irx": [m[f"rrx_{c}"] for c in range(2 ** RT_BITS)],
                          "monotonic": all(a < b for a, b in zip(sweep, sweep[1:])),
                          "code": best_rtrim(sweep), "i100_at_code": sweep[best_rtrim(sweep)]}


def grade_amplitude_sweep(res: dict, m: dict, *, rounded: bool = False) -> None:
    """Grade a complete sweep. Legacy rounded inputs must establish each verdict."""
    if res["experiment"] == TRIM_BENCHES["real"] and (late := not_ready(m, "100") + not_ready(m, "10")):
        res["trim_error"] = "reference not ready at TX enable: " + ", ".join(late)
        return
    grades = grade_trim(m)
    if rounded:
        uncertain = rounded_trim_issues(res["experiment"], m, grades)
        if uncertain:
            res["trim_precision_errors"] = uncertain
            grades = {mode: verdict for mode, verdict in grades.items() if mode not in uncertain}
    res["trim"] = {mode: verdict.as_dict() for mode, verdict in grades.items()}


def rounded_bounds(value: float) -> tuple[float, float]:
    """Enclose inputs that the old record writer could round to ``value`` with .5g."""
    if value == 0 or not math.isfinite(value):
        return value, value
    half = 0.5 * 10.0 ** (Decimal(str(value)).adjusted() - 4)
    return math.nextafter(value - half, -math.inf), math.nextafter(value + half, math.inf)


def magnitude_bounds(low: float, high: float) -> tuple[float, float]:
    return (0.0 if low <= 0 <= high else min(abs(low), abs(high)), max(abs(low), abs(high)))


def trim_precision_issue(m: dict, mode: str, verdict: tw.VerdictTrim) -> str | None:
    """Can the legacy precision establish the replay's screen and provisioning code?"""
    limits = verdict.limits
    nominal, tolerance = limits.nominal(mode), limits.tolerance
    peaks = {s: [rounded_bounds(abs(m[f"c{mode}_{c}_{s}"])) for c in range(64)] for s in ("pos", "neg")}
    steps = []
    for bounds in peaks.values():
        for (lo_a, hi_a), (lo_b, hi_b) in zip(bounds, bounds[1:]):
            if (lo_b < hi_a - tolerance) != (hi_b < lo_a - tolerance):
                return "monotonicity"
            steps.append(magnitude_bounds(lo_b - hi_a, hi_b - lo_a))
    if (max(lo for lo, _ in steps) / nominal > limits.step_frac + tolerance) != (
            max(hi for _, hi in steps) / nominal > limits.step_frac + tolerance):
        return "largest step"
    cutoff = limits.range_frac - tolerance
    for end in (0, 63):
        def passes(edge: int) -> bool:
            ratios = [bounds[end][edge] / nominal for bounds in peaks.values()]
            span = 1 - max(ratios) if end == 0 else min(ratios) - 1
            return span >= cutoff

        if passes(0) != passes(1):
            return "correction range"

    lo, hi = limits.window(mode)
    guard = verdict.guard_frac * (hi - lo) / 2
    lo, hi = lo + guard, hi - guard
    possible = {}
    for code, ((pl, ph), (nl, nh)) in enumerate(zip(peaks["pos"], peaks["neg"])):
        if ph < lo or pl > hi or nh < lo or nl > hi:
            continue
        distance = magnitude_bounds((pl + nl) / 2 - nominal, (ph + nh) / 2 - nominal)
        possible[code] = distance
        if code == verdict.code and not (lo <= pl <= ph <= hi and lo <= nl <= nh <= hi):
            return "provisioning window"
    if verdict.code is None:
        return "provisioning window" if possible else None
    worst = (possible[verdict.code][1], verdict.code)
    if any((best, code) < worst for code, (best, _) in possible.items() if code != verdict.code):
        return "provisioning code selection"
    return None


def rounded_trim_issues(experiment: str, m: dict, grades: dict[str, tw.VerdictTrim]) -> dict[str, str]:
    if experiment == TRIM_BENCHES["real"]:
        ready = {k: rounded_bounds(v) for k, v in m.items() if k.startswith("ready")}
        for edge in (0, 1):
            bound = {k: v[edge] for k, v in ready.items()}
            if not_ready(bound, "100") or not_ready(bound, "10"):
                return dict.fromkeys(grades, "reference readiness")
    return {mode: why for mode, v in grades.items() if (why := trim_precision_issue(m, mode, v))}


def load_units() -> dict[str, dict]:
    launches = {group: current_launch(group) for group in GROUPS}
    units = {}
    for uid, meta in json.loads((BUILD / "units.json").read_text()).items():
        report_, outdir = launches[meta["group"]]
        fleet = next((u for u in report_.get("units") or [] if u.get("id") == uid), None)
        local_dir = BUILD / f"local-{uid}"
        local = next((u for u in read_json(local_dir / "report.json").get("units") or [] if u.get("id") == uid), None)
        where, m, status, stamp = None, {}, "missing", None
        if fleet is None:
            shard_state = unit_shard(report_, uid).get("state")
            if shard_state and shard_state != "collected":
                status = f"fleet shard {shard_state}"
        for reported, tree, is_local in ((fleet, outdir / uid, False), (local, local_dir / uid, True)):
            if reported is None:
                continue
            try:
                m = runner.parse_measurements(verified_scalars(uid, meta, tree, reported))
            except ValueError as exc:
                status = f"{'local' if is_local else 'fleet'} rejected: {exc}"
                continue
            where, status = tree, "local" if is_local else "pass"
            if not is_local:
                stamp = unit_stamp(report_, uid)
            break
        res = {**{k: v for k, v in meta.items() if k not in ("inputs", "includes")}, "status": status, "pdk_stamp": stamp, "measurements": m,
               "reference_inputs": reference_inputs(meta["inputs"])}
        exp = meta["experiment"]
        if exp in BIAS_BENCHES:
            res["bias_dc_inputs"] = {name: meta["inputs"][name] for name in BIAS_DC_NETLISTS if name in meta["inputs"]}
        if m and exp == "bias-gen-op":
            grade_reference_sweep(res, m)
        if m and exp == "bias-gen-eq" and (where / "eq.txt").exists():
            res["equilibria_v"] = equilibria(where / "eq.txt")
        if m and meta["group"] == "rx":
            if exp.startswith("bias-rx-term"):
                error = stopped_short(stop_time_s(exp), m) or incomplete(m, RX_TERM_KEYS)
            else:
                error = incomplete(m, RX_AC_KEYS if exp.endswith("-ideal") else (*RX_AC_KEYS, *RX_TAIL_KEYS))
            if error:
                res["rx_error"] = error
        if m and exp in TRIM_BENCHES.values():
            res["trim_scalars_full_precision"] = True
            res["requested_stop_s"] = stop_time_s(exp)
            if short := stopped_short(res["requested_stop_s"], m):
                res["unfinished"] = res["trim_error"] = short
            elif why_not := incomplete(m, [f"c{mode}_{c}_{s}" for mode in ("100", "10") for c in range(64) for s in ("pos", "neg")]):
                res["trim_error"] = why_not
            else:
                grade_amplitude_sweep(res, m)
        for bench, pair in TRAFFIC.items():
            bias = next((b for b, e in pair.items() if e == exp), None)
            if bias and m:
                try:
                    if why_not := unfinished(exp, where, m):
                        res["traffic_error"] = why_not
                    else:
                        res.update(grade_unit(bench, where, m, bias=bias))
                except tw.WaveformError as exc:
                    res["traffic_error"] = str(exc)
                res["measurements"] = m
        units[uid] = res
    return units


def transient_stop_s(analyses: list[str]) -> float:
    """The trim, traffic and RX terminal benches specify one stop time in ns."""
    command, = (line for line in analyses if line.startswith("tran "))
    stop = command.split()[2]
    if not stop.endswith("n"):
        raise ValueError("expected a transient stop time in ns")
    return float(stop[:-1]) * 1e-9


def stop_time_s(experiment: str) -> float:
    return transient_stop_s(tb_mod.load(SIM / experiment / "testbench").analyses)


def stopped_short(stop: float, measurements: dict) -> str | None:
    """Why the reported end time does not show the requested transient finished, else None.

    A run cut short can still report every scalar, a ``min`` over a window
    reading only the part that was simulated.
    """
    end = measurements.get("transient_end")
    if not isinstance(end, (int, float)) or not math.isfinite(end) or end < stop - 1e-12:
        return f"transient stopped before the requested end ({stop:.4g} s)"
    return None


def unfinished(experiment: str, unit_dir: Path, measurements: dict) -> str | None:
    """Why a traffic run cannot be graded: it stopped short of its requested end, else None."""
    stop = stop_time_s(experiment)
    if why_not := stopped_short(stop, measurements):
        return why_not
    t, _ = tw.load_wrdata(unit_dir / "mdi.txt", 1)
    if t[-1] < stop - 1e-12:
        return f"MDI waveform stopped before the requested end ({stop:.4g} s)"
    return None


def incomplete(measurements: dict, names: list[str]) -> str | None:
    """Why a sweep cannot be graded: its missing or non-finite scalars, else None."""
    bad = [n for n in names if not isinstance(measurements.get(n), (int, float)) or not math.isfinite(measurements[n])]
    if not bad:
        return None
    return f"{len(bad)} of {len(names)} sweep scalars missing or not finite ({', '.join(bad[:3])}{', ...' if len(bad) > 3 else ''})"


def best_rtrim(sweep: list[float]) -> int:
    """The code whose iref100 is nearest the nominal unit current x 48 (the
    lower code when two are equally near), or 0 for an empty sweep."""
    if not sweep:
        return RTRIM_RESET
    return min(range(len(sweep)), key=lambda c: (abs(sweep[c] - I_REF100_NOM), c))


def calibration_sweeps(units: dict[str, dict]) -> dict[str, dict]:
    """Choose the source before grading so a failed fleet sweep stays visible."""
    selected = {}
    for u in units.values():
        p = u["point"]
        if u["experiment"] != "bias-gen-op" or "rtrim_sweep" not in u or (p["temp_c"], p["vdd"]) != TYP[1:]:
            continue
        corner = p["corner"]
        if corner not in selected or selected[corner].get("status") == "local":
            selected[corner] = u
    return selected


def rtrim_codes(units: dict[str, dict]) -> dict:
    """Only monotonic calibration sweeps qualify."""
    return {corner: u["rtrim_sweep"]["code"] for corner, u in calibration_sweeps(units).items()
            if u["rtrim_sweep"]["monotonic"]}


def pinned(unit: dict) -> bool:
    """A fleet unit on the model set the campaign expects (``merge_builds`` records it).

    Anything else, an unknown stamp included, is a diagnostic: it supplies no
    code and no count.
    """
    stamp = unit.get("pdk_stamp")
    return bool(unit.get("status") == "pass" and stamp and stamp == unit.get("expected_stamp"))


def verified_references(units: dict[str, dict]) -> dict[str, dict]:
    """The calibration each process case can qualify a real-bias run with.

    Only a monotonic fleet sweep on the campaign's PDK stamp with both reference
    netlist digests qualifies. ``rtrim_codes`` also selects codes from local or
    unstamped sweeps; those may be tabulated but never counted.
    """
    out = {}
    for corner, op in calibration_sweeps(units).items():
        inputs = op.get("reference_inputs") or {}
        if (op["rtrim_sweep"]["monotonic"] and pinned(op)
                and len(inputs) == len(REFERENCE_NETLISTS)):
            out[corner] = {"code": op["rtrim_sweep"]["code"], "source": cid(op),
                           "pdk_stamp": op["pdk_stamp"], "inputs": inputs}
    return out


def reference_matches(unit: dict, references: dict[str, dict]) -> bool:
    """The unit ran the calibrated code, netlists and worker PDK of its process case."""
    ref = references.get(unit["point"]["corner"])
    return bool(ref and unit.get("params", {}).get("rtrim") == ref["code"]
                and unit.get("pdk_stamp") == ref["pdk_stamp"]
                and unit.get("reference_inputs") == ref["inputs"])


def reference_calibration(units: dict[str, dict], models: dict) -> dict:
    """Export provenance only when all nominal sweeps attest to the same inputs."""
    codes = rtrim_codes(units)
    if len(codes) != len(resolve_corners(["m81"])):
        raise SystemExit(f"calibration incomplete: {len(codes)} process cases have a monotonic sweep")
    sweeps = list(calibration_sweeps(units).values())
    inputs = sweeps[0].get("reference_inputs", {})
    stamp = models.get("pdk_expect", {}).get("stamp_sha256")
    sections = {u["point"]["corner"]: u["point"].get("corner_sections") for u in sweeps}
    resolved = {c.name: list(c.sections) for c in resolve_corners(["m81"])}
    calibration = {"codes": codes, "sections": sections, "inputs": inputs, "models": models}
    if (calibration_issue(calibration, inputs, models) or sections != resolved
            or any(u["status"] != "pass" or u.get("pdk_stamp") != stamp
                   or u.get("reference_inputs") != inputs for u in sweeps)):
        print("note: reference codes lack a common verified fleet calibration and are diagnostic", file=sys.stderr)
        return codes
    return calibration


def codes_of(units: dict[str, dict]) -> dict:
    """{"real"|"ideal": {corner: {"100": code, "10": code}}} from the 27 C / 3.30 V
    fleet sweeps; a real-bias sweep must be at the selected reference code."""
    codes: dict = {}
    references = verified_references(units)
    for bias, exp in TRIM_BENCHES.items():
        for u in units.values():
            p = u["point"]
            if (u["experiment"] == exp and u.get("trim") and p["temp_c"] == 27 and abs(p["vdd"] - 3.3) < 1e-9
                    and counts_for_row10(u, references)):
                codes.setdefault(bias, {})[p["corner"]] = {mode: v["code"] for mode, v in u["trim"].items()}
    return codes


def windows() -> dict[str, tuple[float, float]]:
    a, b = tw.Limits.load(), tw.Limits10.load()
    return {"100": (a.peak_min_v, a.peak_max_v), "10": (b.peak_min_v, b.peak_max_v)}


def calibrated(units: dict[str, dict], codes: dict) -> list[dict]:
    """Every M81 point and mode: the peaks at the process corner's 27 C / 3.30 V code.

    A sweep that does not count (local, or real bias off the selected reference)
    keeps its peaks as ``diagnostic``, with no pass or fail. So does a mode whose
    own code qualified while the other speed's did not: a board without the pair
    stays disabled (spec section 6.3), so there is no provisioned pass.
    """
    out = []
    references = verified_references(units)
    win = windows()
    for point in points():
        for mode in ("100", "10"):
            row = {"corner": point.corner.name, "temp_c": point.temp_c, "vdd": point.vdd, "mode": mode}
            for bias, exp in TRIM_BENCHES.items():
                u = units.get(f"{exp}_{point.corner_id}", {})
                code = codes.get(bias, {}).get(point.corner.name, {}).get(mode, "missing")
                if mode not in u.get("trim", {}) or code == "missing":
                    row[bias] = {"result": "not run"}
                elif code is None:
                    row[bias] = {"result": "FAIL", "why": "no code qualifies at 27 C / 3.30 V"}
                else:
                    pos, neg = (abs(u["measurements"][f"c{mode}_{code}_{s}"]) for s in ("pos", "neg"))
                    ok = all(win[mode][0] <= x <= win[mode][1] for x in (pos, neg))
                    paired = calibrated_pair(codes, bias, point.corner.name) is not None
                    result = ("pass" if ok else "FAIL") if paired and counts_for_row10(u, references) else "diagnostic"
                    row[bias] = {"result": result, "code": code, "pos": pos, "neg": neg}
                    if not paired:
                        row[bias]["why"] = "provisioning failed: no qualified code pair"
            out.append(row)
    return out


def cid(u: dict) -> str:
    return u["point"]["corner_id"]


def spread(units: list[dict], key: str, scale: float) -> str:
    vals = [(u["measurements"][key] * scale, cid(u)) for u in units if key in u["measurements"]]
    if not vals:
        return "n/a | n/a | n/a"
    typ = next((u["measurements"][key] * scale for u in units if (u["point"]["corner"], u["point"]["temp_c"], u["point"]["vdd"]) == TYP and key in u["measurements"]), None)
    lo, hi = min(vals), max(vals)
    return f"{lo[0]:.4g} ({lo[1]}) | {'n/a' if typ is None else f'{typ:.4g}'} | {hi[0]:.4g} ({hi[1]})"


def output_ratio(port: str) -> int:
    """The ``m`` of the netlist's cascode that feeds ``port``: its output in units."""
    text = (REPO / "design/netlist/bias_gen.spice").read_text().replace("\n+", " ")
    return int(re.search(rf"^XMPc\w* {port} \S+ \S+ \S+ .*?\bm=(\d+)", text, re.M)[1])


def rref_ohm(m: dict, mode: str) -> float | None:
    """The reference resistor the loop shows through one output of an op unit.

    The live output is ``m`` unit copies of the master, the master carries
    ``vfb / RREF`` with the 0 V probe open, so ``RREF = m vfb / I_out``.
    """
    ratio, i_name = {"100": (output_ratio("iref100"), "i100"), "10": (output_ratio("iref10"), "i10")}[mode]
    i, v = m.get(f"{i_name}_m{mode}"), m.get(f"vfb_m{mode}")
    return None if not i or v is None else ratio * v / i


def sheet_resistance(section: str) -> float | None:
    """``rsh_ppolyf_u`` of a resistor ``.lib`` section of the model library."""
    try:
        lib = pdk_mod.find_pdk(SIM).model_lib.read_text()
    except (pdk_mod.PdkNotFound, pdk_mod.PdkConfigError, OSError):
        return None
    m = re.search(rf"^\.lib {section}\n(.*?)^\.endl {section}", lib, re.M | re.S)
    rsh = re.search(r"^\.param rsh_ppolyf_u=(\d+)", m[1], re.M) if m else None
    return float(rsh[1]) if rsh else None


def library_matches(op: list[dict]) -> bool:
    """Whether this host's library carries the stamp of every worker behind ``op``."""
    stamps = {u.get("pdk_stamp") for u in op if u.get("status") != "local"}
    if not stamps:
        return True
    try:
        models = batch.request_models(pdk_mod.find_pdk(SIM))
        return stamps == {models["pdk_expect"]["stamp_sha256"]}
    except (pdk_mod.PdkNotFound, pdk_mod.PdkConfigError, batch.BatchError):
        return False


def attribution(have: list[dict]) -> str:
    """The row 10 diagnosis, drawn only from an op bench that supports it.

    Each mode needs every supply-temperature point of each corner, a closed loop,
    a steady reference voltage, and a spread that the inferred ``RREF`` carries.
    """
    mos, res, both = ("tt", "fs", "sf"), ("res_ff", "tt", "res_ss"), ("ff", "tt", "ss")
    corners = dict.fromkeys((*mos, *res, *both))
    why = None
    for mode, live in (("100", "i100"), ("10", "i10")):
        keys = [f"{k}_m{mode}" for k in (live, "vfb", "vref")]
        vals: dict[str, dict] = {c: {} for c in corners}
        for u in have:
            p, m = u["point"], u["measurements"]
            if p["corner"] in vals and all(k in m for k in keys):
                vals[p["corner"]][p["temp_c"], p["vdd"]] = (*(m[k] for k in keys), rref_ohm(m, mode))
        every = [x for at in vals.values() for x in at.values()]
        if any(len(at) < 9 for at in vals.values()):
            why = "the tt, fs, sf, ff, ss, res_ff and res_ss corners are not all complete"
        elif any(i <= 0 or vfb <= 0 for i, vfb, _, _ in every):
            why = "an output current or vfb is not positive"
        elif any(abs(vfb - vref) >= 1e-3 for _, vfb, vref, _ in every):
            why = "the loop is not shown to close (|vfb - vref| under 1 mV) at every point"
        else:
            def ratio(names: tuple[str, ...], column: int) -> float:
                xs = [x[column] for c in names for x in vals[c].values()]
                return max(xs) / min(xs)

            if ratio(tuple(corners), 1) > 1.05:
                why = "the reference voltage moves by more than 5 %, so the spread is not the resistor's alone"
            elif not (ratio(mos, 0) <= LADDER_SPREAD_MAX < ratio(res, 0) and ratio(both, 0) > LADDER_SPREAD_MAX):
                why = f"the resistor alone does not exceed the {LADDER_SPREAD_MAX:.4g}x bound while the MOS families stay within it"
            elif not (ratio(mos, 3) <= LADDER_SPREAD_MAX < ratio(res, 3) and ratio(both, 3) > LADDER_SPREAD_MAX):
                why = "the inferred RREF does not carry the spread"
        if why:
            return f"No attribution of the row 10 misses is drawn from this record: {why} (mode {mode})."
    return ("Against row 10 of the TX line driver: a 64-code ladder graded around nominal (reaching 0.6 to 1.4 of nominal, "
            "no step above 1.6 %) admits a unit-current spread of at most (63 + 0.6 S) / (1.4 S) with S >= 62.5 units at nominal, "
            f"that is {LADDER_SPREAD_MAX:.4g}x, whatever its offset, unit size or weighting; a reference spanning more than that cannot be trimmed "
            "to row 10 at both ends. On this record, in both modes, the reference voltage holds, the resistor alone exceeds the "
            "bound and the MOS families alone do not, so the real-bias row 10 misses at the driver's ff and ss points (records "
            "20261228-050549-b92b164, 20261228-064555-67f11b7) are the reference resistor's, not a ladder sizing.")


def resistor_lines(op: list[dict]) -> list[str]:
    """Per corner: the output currents, the resistor behind them and the loop's error."""
    have = [u for u in op if "i100_m100" in u["measurements"] and "vfb_m100" in u["measurements"]]
    if not have:
        return []
    by_corner: dict[str, list[dict]] = {}
    for u in have:
        by_corner.setdefault(u["point"]["corner"], []).append(u)
    rng = lambda xs: f"{min(xs):.3g} / {max(xs):.3g}" if xs else "n/a"  # noqa: E731
    num = lambda x, scale=1.0: "n/a" if x is None else f"{x * scale:.4g}"  # noqa: E731
    at_typ = lambda c: next((u for u in by_corner.get(c, []) if (u["point"]["temp_c"], u["point"]["vdd"]) == TYP[1:]), None)  # noqa: E731
    L = ["", "## The reference resistor behind the output currents (issue #132)", "",
         "The loop forces vfb to vref across RREF, so every output is `ratio x vref / RREF` as exactly as the loop closes. "
         "`RREF` here is `ratio x vfb / I_out` per point, the live output's units over the master's current, with the units "
         f"read from the netlist's cascodes (iref100 {output_ratio('iref100')}, iref10 {output_ratio('iref10')}). "
         "`vfb - vref` is the loop's residual error and `gain` its DC loop gain, over the nine temperature-supply points.", "",
         "| corner | iref100 at 27 C / 3.30 V, mA | iref10, mA | RREF from iref100, kohm min / max | RREF from iref10 | |vfb - vref| max, mV | gain min, dB |",
         "|---|---|---|---|---|---|---|"]
    for corner in [c.name for c in resolve_corners(["m81"])]:
        us = by_corner.get(corner, [])
        if not us:
            L.append(f"| {corner} | not run | | | | | |")
            continue
        typ = (at_typ(corner) or {}).get("measurements", {})
        r100 = [r / 1e3 for u in us if (r := rref_ohm(u["measurements"], "100")) is not None]
        r10 = [r / 1e3 for u in us if (r := rref_ohm(u["measurements"], "10")) is not None]
        err = [abs(u["measurements"][f"vfb_m{mode}"] - u["measurements"][f"vref_m{mode}"]) for u in us for mode in ("100", "10")
               if f"vref_m{mode}" in u["measurements"] and f"vfb_m{mode}" in u["measurements"]]
        gain = [u["measurements"][f"dcg_m{mode}"] for u in us for mode in ("100", "10") if f"dcg_m{mode}" in u["measurements"]]
        L.append(f"| {corner} | {num(typ.get('i100_m100'), 1e3)} | {num(typ.get('i10_m10'), 1e3)} | "
                 f"{rng(r100)} | {rng(r10)} | {num(max(err, default=None), 1e3)} | {num(min(gain, default=None))} |")
    for key, scale, unit in (("i100_m100", 1e3, "mA"), ("i10_m10", 1e3, "mA"), ("irx_m100", 1e6, "uA")):
        vals = [(u["measurements"][key] * scale, cid(u)) for u in have if key in u["measurements"]]
        if vals:
            lo, hi = min(vals), max(vals)
            ratio = f"{hi[0] / lo[0]:.3g}x" if lo[0] > 0 else "no ratio (not positive)"
            L.append(f"- `{key.split('_')[0]}` spans {lo[0]:.4g} {unit} ({lo[1]}) to {hi[0]:.4g} {unit} ({hi[1]}) over {len(vals)} points: {ratio}.")
    matched = library_matches(have)
    rsh = {s: sheet_resistance(s) if matched else None for s in ("res_ff", "res_typical", "res_ss")}
    said = " / ".join("n/a" if rsh[s] is None else f"{rsh[s]:g}" for s in rsh)

    def span(corners: list[str]) -> str:
        vals = [u["measurements"]["i100_m100"] for u in have if u["point"]["corner"] in corners]
        if not vals:
            return "not run"
        return f"{len(vals)} points, {max(vals) / min(vals):.3g}x" if min(vals) > 0 else f"{len(vals)} points, no ratio"

    def at(corner: str, mode: str) -> str:
        r = None if at_typ(corner) is None else rref_ohm(at_typ(corner)["measurements"], mode)
        return "not run" if r is None else f"{r / 1e3:.3g}"

    both = [(rref_ohm(u["measurements"], "100"), rref_ohm(u["measurements"], "10")) for u in have]
    same = max((abs(a / b - 1) for a, b in both if a and b), default=None)
    agree = "iref10 not compared" if same is None else f"from iref10 the same within {100 * same:.3g} %"
    L += ["", "Corner sections (harness.corners): `ff` and `ss` carry the library's `res_ff` / `res_ss` resistor section "
          f"(`rsh_ppolyf_u` {said} ohm/sq at ff / typical / ss, {pdk_mod.find_pdk(SIM).model_lib.name if all(rsh.values()) else 'not read' if matched else 'not read: no library here matches the worker stamp'}); "
          "`res_ff` / `res_ss` carry it with the MOS families typical; `fs`, `sf` skew the MOS families only. iref100 spans: "
          f"MOS alone (tt, fs, sf): {span(['tt', 'fs', 'sf'])}; resistor alone (res_ff, tt, res_ss): {span(['res_ff', 'tt', 'res_ss'])}; "
          f"both (ff, tt, ss): {span(['ff', 'tt', 'ss'])}.",
          f"RREF at 27 C / 3.30 V reads {at('ff', '100')} / {at('tt', '100')} / {at('ss', '100')} kohm at ff / tt / ss and "
          f"{at('res_ff', '100')} / {at('res_ss', '100')} kohm at res_ff / res_ss ({agree}).",
          "", attribution(have)]
    return L


def removal_claim(units: dict[str, dict], ratio: float, mono: bool) -> str:
    """What a held-code reference spread says about the baseline row 10 misses. Removal is claimed only when the real-bias sweeps that missed ran, at the held code, and passed."""
    if ratio > LADDER_SPREAD_MAX:
        return f"That is still outside the {LADDER_SPREAD_MAX:.4g}x the 64-code ladder admits."
    inside = f"That is inside the {LADDER_SPREAD_MAX:.4g}x the 64-code ladder admits"
    if not mono:
        return f"{inside}, but not every process case selects a code, so no removal of the row 10 misses is claimed."
    codes, pending, failed = verified_references(units), [], []
    for corner in ("ff", "ss"):
        ran = [u for u in units.values() if u["experiment"] == TRIM_BENCHES["real"] and u["point"]["corner"] == corner
               and "trim" in u and counts_for_row10(u, codes)]
        verdicts = [u["trim"][mode]["passed"] for u in ran for mode in ("100", "10") if mode in u["trim"]]
        if not all(verdicts):
            failed.append(corner)
        elif len(verdicts) < 2 * len({(p.temp_c, p.vdd) for p in points()}):
            pending.append(corner)
    if failed:
        return f"{inside}, but the real-bias row 10 sweeps still miss at {' and '.join(failed)}, so the misses are not removed."
    if pending:
        return f"{inside}, so the reference spread no longer precludes row 10 at ff and ss; the real-bias sweeps at {' and '.join(pending)} are pending and no removal of the misses is claimed."
    return f"{inside}, and the real-bias row 10 sweeps at ff and ss pass at every point, so the misses are removed by the reference, not by a ladder change."


def counts_for_row10(unit: dict, references: dict) -> bool:
    """A fleet unit on the campaign's model set and, with the real bias, one that
    matches its process case's verified calibration."""
    if not pinned(unit):
        return False
    if unit["experiment"] != TRIM_BENCHES["real"]:
        return True
    return reference_matches(unit, references)


def rtrim_lines(op: list[dict], units: dict[str, dict]) -> list[str]:
    """The reference trim (issue #155): each process case's 32-code sweep at
    27 C / 3.30 V, the code it selects, and the current held at that code."""
    selected = calibration_sweeps(units)
    cal = list(selected.values())
    bad = [f"- Incomplete reference sweep, {uid}: {u['rtrim_sweep_error']}." for uid, u in units.items() if "rtrim_sweep_error" in u]
    if not cal:
        return ["", "## Reference trim (issue #155)", "", "No calibration sweep returned measurements.", *bad]
    local = [cid(u) for u in cal if u["status"] == "local"]
    L = ["", "## Reference trim (issue #155)", "",
         f"design/bias_gen.sch: RREF is an 18.4 kohm base in series with five ppolyf_u segments (437.5 ohm x 1 / 2 / 4 / 8 / 16) each shorted by an NMOS on its `rtrim` bit, so the current rises monotonically with the code. The code is the one whose iref100 at 27 C / 3.30 V is nearest {1e3 * I_REF100_NOM:g} mA (the lower code when two are equally near); it is held over temperature and supply. `residual` is the current at that code against nominal; `reset` is iref100 at code 0, before the host writes the code.", "",
         "| corner | sweep at 27 C / 3.30 V: iref100 at code 0 / 31, mA | monotonic | code | iref100 at code, mA | residual, % | irx at code, uA | iref100 at reset (code 0), mA | held iref100 over the 9 points, mA |",
         "|---|---|---|---|---|---|---|---|---|"]
    corners = [c.name for c in resolve_corners(["m81"])]
    codes = rtrim_codes(units)
    held_currents, held_bad = [], []
    for corner in corners:
        u = selected.get(corner)
        if u is None:
            L.append(f"| {corner} | not run | | | | | | | |")
            continue
        sw = u["rtrim_sweep"]
        code = codes.get(corner)
        at_held = [x for x in op if x["point"]["corner"] == corner and "i100_m100" in x["measurements"]
                   and code is not None and x.get("params", {}).get("rtrim") == code]
        for x in at_held:
            value = x["measurements"]["i100_m100"]
            if not (math.isfinite(value) and value > 0):
                held_bad.append(f"{cid(x)} ({value:.4g} A)")
        held = sorted(v for x in at_held if math.isfinite(v := x["measurements"]["i100_m100"]))
        held_currents.extend(held)
        held_s = f"{1e3 * held[0]:.4g} / {1e3 * held[-1]:.4g}" if held else "n/a"
        at_code = ["n/a"] * 4 if code is None else [
            str(code), f"{1e3 * sw['i100'][code]:.4g}", f"{100 * (sw['i100'][code] / I_REF100_NOM - 1):+.2g}", f"{1e6 * sw['irx'][code]:.4g}"]
        L.append(f"| {corner} | {1e3 * sw['i100'][0]:.4g} / {1e3 * sw['i100'][-1]:.4g} | {'yes' if sw['monotonic'] else 'NO'} | {' | '.join(at_code)} | "
                 f"{1e3 * sw['i100'][RTRIM_RESET]:.4g} | {held_s} |")
    mono = all(u["rtrim_sweep"]["monotonic"] for u in cal)
    resid = [100 * (u["rtrim_sweep"]["i100_at_code"] / I_REF100_NOM - 1) for u in cal if u["point"]["corner"] in corners and u["rtrim_sweep"]["monotonic"]]
    spans = f"the residual after the code spans {min(resid):+.3g} % to {max(resid):+.3g} %" if resid else "no case selects a code"
    L.append(f"\nSweeps: {len(cal)} of {len(corners)} process cases ran; {'all monotonic' if mono else 'NOT all monotonic'}; {spans}.")
    if local:
        L.append(f"- **Sweeps taken from local debug units** ({', '.join(local)}): single-unit runs on the dispatch host, not the fleet; they are not fleet evidence.")
    if held_bad:
        L += ["", f"Held-code iref100 is not a positive finite current at {', '.join(held_bad)}: no spread is computed and no removal of the row 10 misses is claimed."]
    elif held_currents:
        ratio = max(held_currents) / min(held_currents)
        L += ["", f"With the code held, iref100 spans {1e3 * min(held_currents):.4g} to {1e3 * max(held_currents):.4g} mA over {len(held_currents)} M81 points ({ratio:.3g}x; the untrimmed generator of record 20261228-121401-f816ac9 spanned 1.53x). "
              + removal_claim(units, ratio, mono)]
    return L + (["", *bad] if bad else [])


def row10_lines(by, units: dict[str, dict]) -> list[str]:
    """Row 10 verdicts, real against ideal: per corner the points that pass and every miss with its size."""
    L = ["", "### Row 10 verdicts (monotonic, range >= 40 % each way, step <= 1.6 %)", "",
         "| corner | mode | real: pass / run | ideal: pass / run | real: worst range below / above, % | real: largest step, % | real misses | ideal misses |", "|---|---|---|---|---|---|---|---|"]
    references = verified_references(units)
    graded = lambda exp: [u for u in by(exp) if u.get("trim")]  # noqa: E731
    counted = lambda exp: [u for u in graded(exp) if counts_for_row10(u, references)]  # noqa: E731
    for corner in [c.name for c in resolve_corners(["m81"])]:
        for mode in ("100", "10"):
            cells, miss = [], {bias: [] for bias in TRIM_BENCHES}
            for bias, exp in TRIM_BENCHES.items():
                vs = [(u["point"], u["trim"][mode]) for u in counted(exp)
                      if u["point"]["corner"] == corner and mode in u["trim"]]
                cells.append(f"{sum(v['passed'] for _, v in vs)} / {len(vs)}")
                miss[bias] = [f"{pnt['temp_c']:g} C / {pnt['vdd']:g} V ({'; '.join(v['failures'])})"
                              for pnt, v in vs if not v["passed"]]
            worst = [u["trim"][mode] for u in counted(TRIM_BENCHES["real"])
                     if u["point"]["corner"] == corner and mode in u["trim"]]
            L.append(f"| {corner} | {mode} | {cells[0]} | {cells[1]} | "
                     + (f"{100 * min(v['range_low_frac'] for v in worst):.1f} / {100 * min(v['range_high_frac'] for v in worst):.1f} | {100 * max(v['largest_step_frac'] for v in worst):.2f} | " if worst else "n/a | n/a | ")
                     + " | ".join("; ".join(miss[b]) or ("none" if counted_n else "not run")
                                  for b, counted_n in zip(TRIM_BENCHES, (int(c.split(" / ")[1]) for c in cells))) + " |")
    total = {b: (sum(v["passed"] for u in counted(e) for v in u["trim"].values()),
                 sum(len(u["trim"]) for u in counted(e))) for b, e in TRIM_BENCHES.items()}
    L += ["", f"Point-modes: real {total['real'][0]} of {total['real'][1]} pass, ideal {total['ideal'][0]} of {total['ideal'][1]} pass. The baseline misses stay in record 20261228-084333-d2f2dca: real 54 of 90, ideal 90 of 90, on TX DUT 49bcee59 with the untrimmed generator 0ebe47e0."]
    why = lambda u: ("local debug" if u["status"] == "local" else  # noqa: E731
                     "fleet, reference code unverified" if pinned(u) else "fleet, model set unverified")
    diagnostic = [f"| {bias} | {cid(u)} | {why(u)} | "
                  + " | ".join(("pass" if u["trim"][m]["passed"] else "FAIL") if m in u["trim"] else "ungraded"
                               for m in ("100", "10")) + " |"
                  for bias, exp in TRIM_BENCHES.items() for u in graded(exp) if not counts_for_row10(u, references)]
    if diagnostic:
        L += ["", "Row 10 sweeps outside the counts (diagnostic only; they neither count as coverage nor support a removal claim):", "",
              "| bias | point | source | 100 mode | 10 mode |", "|---|---|---|---|---|", *diagnostic]
    bad = [f"- Amplitude sweep not graded, {cid(u)} ({bias}): {u['trim_error']}."
           for bias, exp in TRIM_BENCHES.items() for u in by(exp) if "trim_error" in u]
    bad += [f"- Amplitude sweep not regraded, {cid(u)} ({bias}, {mode}): archived scalar precision cannot establish {reason}."
            for bias, exp in TRIM_BENCHES.items() for u in by(exp) for mode, reason in u.get("trim_precision_errors", {}).items()]
    return L + (["", *bad] if bad else [])


#: The four output sinks; a parked bank shares the pins, so every code of
#: either mode's sweep is read on all of them.
SINK_TAGS = ("100p", "100n", "10p", "10n")
#: DR-0001 D10's gate ceiling of the 6 V output sinks, and the sweep codes
#: read at its extremes (issue #149: codes 60 to 63 at ff).
GATE_CEILING_V = 6.0
EXTREME_CODES = (0, 32, 63)


def terminal_lines(units: dict[str, dict]) -> list[str]:
    """The output sinks' VGD at the trim sweep's extremes, real against ideal (row 26; issue #149).

    Read from the sweep's own VGD scalars, so a unit whose amplitude is not
    graded, or whose codes are not the calibrated ones, still shows excursions.
    """
    rows = [u for u in units.values() if u["experiment"] in TRIM_BENCHES.values() and u.get("measurements")]
    if not rows:
        return []
    names = [f"vgd{mode}_{tag}_c{c}" for mode in ("100", "10") for tag in SINK_TAGS for c in range(64)]
    L = ["", "## Output sink VGD at the trim extremes (row 26 screen, DR-0001 D10; issue #149)", "",
         f"Per corner and setup, the point with the lowest sink VGD over the sweep: that minimum, the code that first takes a sink beyond the {GATE_CEILING_V:g} V gate ceiling (`none` when no code does; the ceiling itself is allowed; `incomplete` when no sweep ran to its requested end with every scalar, so nothing is cleared), and VGD at codes "
         + ", ".join(str(c) for c in EXTREME_CODES) + " of each mode's sweep. Each value is the lowest of all four output sinks, the parked bank included. `setup` names the source of the units and, for real bias, their reference code.", "",
         "| corner | bias | setup | worst point | VGD min over the sweep, V | first code beyond | 100 mode: VGD at codes 0 / 32 / 63, V | 10 mode: VGD at codes 0 / 32 / 63, V |", "|---|---|---|---|---|---|---|---|"]
    references = verified_references(units)

    def setup(u: dict) -> str:
        source = "local debug" if u.get("status") == "local" else "fleet"
        if u["experiment"] != TRIM_BENCHES["real"]:
            return source
        code = u.get("params", {}).get("rtrim")
        held = reference_matches(u, references)
        return f"{source}, rtrim {'unavailable' if code is None else code} ({'verified calibration' if held else 'calibration unverified'})"

    def worst(u: dict, mode: str) -> list[float]:
        return [min(u["measurements"][f"vgd{mode}_{tag}_c{c}"] for tag in SINK_TAGS) for c in range(64)]

    for corner in [c.name for c in resolve_corners(["m81"])]:
        for bias, exp in TRIM_BENCHES.items():
            groups: dict[str, list] = {}
            for u in rows:
                if (u["experiment"] == exp and u["point"]["corner"] == corner and "unfinished" not in u
                        and not incomplete(u["measurements"], names)):
                    groups.setdefault(setup(u), []).append(u)
            if not groups:
                ran = any(u["experiment"] == exp and u["point"]["corner"] == corner for u in rows)
                L.append(f"| {corner} | {bias} | {'incomplete' if ran else 'not run'} | | | | | |")
            for label, us in sorted(groups.items()):
                u = min(us, key=lambda u: min(min(worst(u, "100")), min(worst(u, "10"))))
                low = {mode: worst(u, mode) for mode in ("100", "10")}
                first = {mode: next((c for c, v in enumerate(low[mode]) if v < -GATE_CEILING_V), None) for mode in low}
                pnt = f"{u['point']['temp_c']:g} C / {u['point']['vdd']:g} V"
                at = " | ".join(" / ".join(f"{low[mode][c]:.3f}" for c in EXTREME_CODES) for mode in ("100", "10"))
                L.append(f"| {corner} | {bias} | {label} | {pnt} | {min(min(v) for v in low.values()):.4f} | "
                         f"{', '.join(f'{m}: ' + ('none' if first[m] is None else str(first[m])) for m in first)} | {at} |")
    bad = []
    for u in rows:
        if not (why := u.get("unfinished") or incomplete(u["measurements"], names)):
            continue
        bad.append(f"- Sink VGD incomplete, {cid(u)}: {why}.")
        for mode in ("100", "10"):
            for tag in SINK_TAGS:
                over = [(v, c) for c in range(64)
                        if isinstance(v := u["measurements"].get(f"vgd{mode}_{tag}_c{c}"), (int, float)) and v < -GATE_CEILING_V]
                if over:
                    v, c = min(over)
                    bad.append(f"- **Beyond the {GATE_CEILING_V:g} V gate ceiling**, {cid(u)} ({setup(u)}): {mode} mode sweep, sink {tag}, "
                               f"{len(over)} codes, lowest {v:.6f} V at code {c}.")
    return L + (["", *bad] if bad else [])


def traffic_reference_codes(units: dict[str, dict]) -> dict[str, dict]:
    """Verified calibrations that the real-bias nominal amplitude sweep also matches."""
    verified = verified_references(units)
    return {corner: ref for corner, ref in verified.items()
            if reference_matches(units.get(f"{TRIM_BENCHES['real']}_{ref['source']}", {"point": {"corner": corner}}), verified)}


def traffic_codes_match(unit: dict, mode: str, bias: str, codes: dict, references: dict) -> bool:
    """Both committed amplitude codes and, for real bias, the reference code match calibration."""
    corner = unit["point"]["corner"]
    pair = calibrated_pair(codes, bias, corner)
    params = unit.get("params", {})
    return (pair is not None and all(params.get(k) == v for k, v in pair.items())
            and (bias == "ideal" or reference_matches(unit, references)))


def traffic_setup(unit: dict, mode: str, bias: str, codes: dict, references: dict) -> str:
    if not unit.get("measurements"):
        return "not run"
    params = unit.get("params", {})
    amplitude = params.get(f"code{mode}")
    settings = f"amplitude code {amplitude}" if amplitude is not None else "amplitude code unavailable"
    other = "10" if mode == "100" else "100"
    settings += f", parked code{other} {params.get(f'code{other}', 'unavailable')}"
    if bias == "real":
        reference = params.get("rtrim")
        settings += f", rtrim {reference}" if reference is not None else ", rtrim unavailable"
    source = "local debug" if unit["status"] == "local" else "fleet"
    if traffic_codes_match(unit, mode, bias, codes, references):
        return f"{settings} ({source}, calibrated codes)"
    calibrated_code = amplitude_code(codes, bias, unit["point"]["corner"], mode)
    calibration = "calibration unverified"
    if calibrated_code is None and amplitude == DEFAULT_AMPLITUDE_CODE:
        calibration = f"default amplitude, {calibration}"
    return f"{settings} ({source}, {calibration})"


def traffic_lines(units: dict[str, dict], codes: dict, references: dict) -> list[str]:
    """The real-bias traffic benches over M81 on the held codes: rows 9, 11, 12 and 14 per corner."""
    rows = [u for u in units.values() if u["experiment"] in M81_TRAFFIC.values() and u.get("measurements")]
    bad = [f"- Traffic unit not graded, {cid(u)} ({u['experiment']}): {u['traffic_error']}."
           for u in units.values() if "traffic_error" in u]
    bad = ["", *bad] if bad else []
    if not rows:
        return ["", "## Rows 9, 11, 12 and 14 with the real bias generator on the held codes over M81", "", "No traffic unit returned measurements.", *bad]
    L = ["", "## Rows 9, 11, 12 and 14 with the real bias generator on the held codes over M81", "",
         "Pass counts cover fleet units whose two TX amplitude codes (active and parked) and reference code match the process case's 27 C / 3.30 V calibration. Each miss lists its failures.", "",
         "| bench | corner | row | pass / run | misses |", "|---|---|---|---|---|"]
    diagnostic = []
    for bench, exp in M81_TRAFFIC.items():
        mode = TRAFFIC_MODE[bench]
        held = []
        for u in rows:
            if u["experiment"] != exp:
                continue
            if u["status"] == "pass" and traffic_codes_match(u, mode, "real", codes, references):
                held.append(u)
            else:
                diagnostic.append(f"| {bench} | {cid(u)} | {traffic_setup(u, mode, 'real', codes, references)} |")
        for row in (("row9", "row11", "row12") if bench == "mlt3" else ("row14",)):
            for corner in [c.name for c in resolve_corners(["m81"])]:
                us = [u for u in held if u["point"]["corner"] == corner and row in u]
                miss = [f"{u['point']['temp_c']:g} C / {u['point']['vdd']:g} V ({'; '.join(u[row]['failures'])})" for u in us if not u[row]["passed"]]
                L.append(f"| {bench} | {corner} | {row} | {sum(u[row]['passed'] for u in us)} / {len(us)} | {'; '.join(miss) if miss else 'none'} |")
    if diagnostic:
        L += ["", "Traffic outside the held-code fleet counts:", "",
              "| bench | point | measured setup |", "|---|---|---|", *diagnostic]
    return L + bad


def speed_change_lines(units: dict[str, dict], codes: dict, references: dict) -> list[str]:
    """Report first loaded-MDI emissions separately from steady-speed traffic."""
    candidates = [u for u in units.values() if u["experiment"] in M81_TRAFFIC.values()
                  and "speed_wait_ns" in u.get("params", {})]
    if not candidates:
        return []
    lines = ["", "### First emission after a speed change with all trim codes held", "",
             "The wait runs from the end of the mode-select edge to TX enable. The grade includes"
             " the first emission, the pre-enable reference check and the ±10 mV inhibited MDI screen.", "",
             "| direction | wait, ns | fleet passed / graded / planned | fleet first peak, V | local first peak, V (debug) |",
             "|---|---|---|---|---|"]
    for bench, exp in M81_TRAFFIC.items():
        direction, row = ("10 → 100", "row9") if bench == "mlt3" else ("100 → 10", "row14")
        planned = [u for u in candidates if u["experiment"] == exp]
        for wait in sorted({u["params"]["speed_wait_ns"] for u in planned}):
            group = [u for u in planned if u["params"]["speed_wait_ns"] == wait]
            fleet = [u for u in group if u["status"] == "pass" and row in u
                     and traffic_codes_match(u, TRAFFIC_MODE[bench], "real", codes, references)]
            peaks = [u["first_emission"]["peak"] for u in fleet if u.get("first_emission")]
            measured = f"{min(peaks):.6g}–{max(peaks):.6g}" if peaks else "n/a"
            local = [f"{cid(u)}: {u['first_emission']['peak']:.6g} ({'pass' if u[row]['passed'] else 'FAIL'})"
                     for u in group if u["status"] == "local" and u.get("first_emission") and row in u]
            lines.append(f"| {direction} | {wait:g} | {sum(u[row]['passed'] for u in fleet)} / {len(fleet)} / {len(group)} | "
                         f"{measured} | {', '.join(local) or 'n/a'} |")
    return lines


def shunt_lines(startup: list[dict]) -> list[str]:
    """Screen signed shunt voltage extrema only on complete startup waveforms."""
    lines = ["", "### Reference-trim shunt voltages (DR-0001 D10)", "",
             "Signed min / max in V across start-up, both speed changes and every recommit.",
             "The 6 V NMOS screen is ±6.0 V from gate to any terminal, ±6.6 V drain to source, and −0.3 to +6.6 V from drain or source to bulk.",
             "Junction current and duration qualification remain open.", ""]
    limits = {f"rt{k}_{term}_{bound}": bounds for k in range(RT_BITS)
              for term, bounds in SHUNT_VOLTAGE_LIMITS.items() for bound in ("min", "max")}
    complete, issues = [], []
    passed = {"fleet": 0, "local debug": 0}
    for unit in startup:
        m = unit["measurements"]
        if not m:
            continue
        source = "local debug" if unit["status"] == "local" else "fleet"
        point = f"{cid(unit)} (rtrim {unit.get('params', {}).get('rtrim', 'unknown')}, {source})"
        if why := incomplete(m, ["transient_end", *limits]):
            issues.append(f"- {point}: ungraded, {why}.")
            continue
        if m["transient_end"] < STARTUP_END_US * 1e-6 - 1e-12:
            issues.append(f"- {point}: ungraded, transient stopped before {STARTUP_END_US} us.")
            continue
        complete.append(m)
        misses = [f"`{name}` = {m[name]:+.7f} V" for name, (lo, hi) in limits.items() if not lo <= m[name] <= hi]
        if misses:
            issues.append(f"- {point}: **FAIL** ({', '.join(misses)}).")
        else:
            passed[source] += 1
    lines.append(f"Complete voltage screens: {len(complete)}. Within limits: {passed['fleet']} fleet, {passed['local debug']} local debug.")
    if complete:
        lines += ["", "| shunt | VGS | VGD | VGB | VDS | VDB | VSB |", "|---|---|---|---|---|---|---|"]
        for k in range(RT_BITS):
            cells = [f"{min(m[f'rt{k}_{term}_min'] for m in complete):+.7f} / {max(m[f'rt{k}_{term}_max'] for m in complete):+.7f}"
                     for term in SHUNT_VOLTAGE_LIMITS]
            lines.append(f"| MNrt{k} | " + " | ".join(cells) + " |")
    return lines + (["", *issues] if issues else [])


def final_current_errors(unit: dict, op: list[dict], samples: dict[str, tuple[str, str | None]]) -> dict[str, float]:
    """Relative errors against the same PVT, DC loads, pinned PDK and applied code."""
    inputs = unit.get("bias_dc_inputs", {})
    stamp = unit.get("pdk_stamp")
    code = unit.get("params", {}).get("rtrim")
    if (set(inputs) != set(BIAS_DC_NETLISTS) or not all(inputs.values()) or not stamp or stamp != unit.get("expected_stamp")
            or type(code) is not int or not 0 <= code < 2 ** RT_BITS):
        return {}
    matching = [u for u in op if u["point"] == unit["point"] and u.get("pdk_stamp") == stamp
                and u.get("bias_dc_inputs") == inputs]
    errors = {}
    for sample, (dc_name, sweep_prefix) in samples.items():
        measured = unit["measurements"].get(sample)
        if measured is None or not math.isfinite(measured):
            continue
        direct = [u["measurements"].get(dc_name) for u in matching if u.get("params", {}).get("rtrim") == code]
        swept = [u["measurements"].get(f"{sweep_prefix}_{code}") for u in matching] if sweep_prefix else []
        reference = next((i for i in (*direct, *swept) if i is not None and math.isfinite(i) and i > 0), None)
        if reference is not None:
            errors[sample] = abs(measured / reference - 1)
    return errors


def record_text(record_id: str, units: dict[str, dict], cal: list[dict], codes: dict, git: dict, note: str | None) -> str:
    by = lambda exp: [u for u in units.values() if u["experiment"] == exp]  # noqa: E731
    op, st, dead, eq = (by(b) for b in BIAS_BENCHES)
    sha = lambda p: hashlib.sha256((REPO / p).read_bytes()).hexdigest()[:16]  # noqa: E731
    have = lambda group: [u for u in units.values() if u["group"] == group]  # noqa: E731
    L = [f"# Bias generator -- schematic evidence ({record_id})", ""]
    if note:
        L.append(f"- **Note**: {note}")
    covered = {exp: sum(bool(u["measurements"]) for u in by(exp)) for exp in (*BIAS_BENCHES, *TRIM_BENCHES.values())}
    n_points = len(points())
    if any(n != n_points for n in covered.values()):
        L.append(f"- **INCOMPLETE: this is not an M81 result.** Points with measurements, of {n_points}: "
                 + ", ".join(f"{e} {n}" for e, n in covered.items())
                 + ". Every minimum / maximum, count and worst case below covers only those points; the rest of the grid is pending, not passed.")
    L += [f"- **Units**: " + "; ".join(
        f"{g}: {sum(bool(u['measurements']) for u in have(g))} of {len(have(g))} returned measurements"
        f" ({sum(u['status'] == 'local' for u in have(g))} local)" for g in GROUPS),
          f"- **Reference trim** (rtrim in the staged decks by process case, 0 = reset): {reference_text(units)}",
          "- **Evidence class**: schematic (pre-layout); scores no spec row (spec section 2.3); spec and limits are `proposed`",
          f"- **DUT**: design/netlist/bias_gen.spice sha256 {sha('design/netlist/bias_gen.spice')}; reference design/netlist/bandgap_top.inc.spice sha256 {sha('design/netlist/bandgap_top.inc.spice')} (reuse.lock.json); TX {sha('design/netlist/tx_line_driver.spice')}; RX {sha('design/netlist/eth_rx_fe.spice')}",
          f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
          "- **Grid**: M81 (spec section 2.1); BJT and diode models follow the process corner (ff / ss) and are typical elsewhere",
          "- Not covered: mismatch Monte Carlo, extracted parasitics, supply noise / PSRR, load and magnetics tolerance.",
          "", f"## Output currents ({covered[BIAS_BENCHES[0]]} of {n_points} M81 points)", "",
          "| quantity | mode | min (corner) | tt / 27 C / 3.30 V | max (corner) |", "|---|---|---|---|---|"]
    for mode in ("100", "10"):
        live = "i100" if mode == "100" else "i10"
        for label, key, scale in ((f"into driver `iref{mode}`, mA", live, 1e3), ("into RX `ibias` (`irx`), uA", "irx", 1e6),
                                  ("off driver reference, uA", "i10" if mode == "100" else "i100", 1e6),
                                  ("RX follower tail (each), uA", "ifp", 1e6), ("RX equalizer tail, uA", "ieq", 1e6),
                                  ("RX slicer tail (each), uA", "isp", 1e6), ("generator + bandgap supply current, mA", "ibias", 1e3)):
            L.append(f"| {label} | {mode} | {spread(op, f'{key}_m{mode}', scale)} |")
    L += ["", "## Supply current against DR-0001 D11 (about 1 mW for reference and bias)", "",
          "The supply current includes the delivered reference currents, which the generator sources from its own supply. `overhead` is what is left after subtracting them.", "",
          "| mode | total mW, max | overhead mW, min / max | total against 1 mW |", "|---|---|---|---|"]
    for mode in ("100", "10"):
        total, over = [], []
        for u in op:
            m = u["measurements"]
            if not {f"{k}_m{mode}" for k in ("ibias", "i100", "i10", "irx")} <= m.keys():
                continue
            total.append(m[f"ibias_m{mode}"] * u["point"]["vdd"])
            over.append((m[f"ibias_m{mode}"] - m[f"i100_m{mode}"] - m[f"i10_m{mode}"] - m[f"irx_m{mode}"]) * u["point"]["vdd"])
        if total:
            L.append(f"| {mode} | {1e3 * max(total):.3g} | {1e3 * min(over):.3g} / {1e3 * max(over):.3g} | {max(total) / ALLOWANCE_W:.3g}x (over) |"
                     if max(total) > ALLOWANCE_W else f"| {mode} | {1e3 * max(total):.3g} | {1e3 * min(over):.3g} / {1e3 * max(over):.3g} | inside |")
    L += ["", "## Loop stability (stimulus between vfb and the OTA gate)", "",
          "| quantity | mode | min (corner) | tt / 27 C / 3.30 V | max (corner) |", "|---|---|---|---|---|"]
    for mode in ("100", "10"):
        for label, key, scale in (("phase margin, deg", "pm", 1), ("unity-gain frequency, MHz", "fu", 1e-6), ("DC loop gain, dB", "dcg", 1)):
            L.append(f"| {label} | {mode} | {spread(op, f'{key}_m{mode}', scale)} |")
    L += resistor_lines(op)
    L += rtrim_lines(op, units)
    L += ["", "## Start-up (10 us supply ramp, mode 100; switch to mode 10 at 400 us)", "",
          "The reference code is 0 through the supply ramp and the unit's code is applied at 200 us (the host's commit). Times are the last crossing into the +/-1 % band: around the reset-code current at 199 us, from the start of the ramp; around the current at 399 us, from the commit; around the current at 499 us, from the mode switch at 400 us. Recommits follow (selected code to 31 to 0 in 10BASE-T, then 0 to 31 to 0 to 31 in 100BASE-TX), each timed from its commit into the band around the live output at the end of its segment. The peak rows are over the first 500 us. Each recommit segment has its own current maximum and minimum and vfb maximum.", "",
          "| quantity | min (corner) | tt / 27 C / 3.30 V | max (corner) |", "|---|---|---|---|"]
    for u in st:
        if "t10" in u["measurements"]:
            u["measurements"]["t10_after"] = u["measurements"]["t10"] - 400e-6
        for name in ("tc100", "tcrx"):  # the commit itself when the current never left the band
            if name in u["measurements"]:
                u["measurements"][f"{name}_after"] = max(0.0, u["measurements"][name] - COMMIT_S)
        for k, (at, *_) in enumerate(RECOMMITS):
            if f"rc{k}" in u["measurements"]:
                u["measurements"][f"rc{k}_after"] = max(0.0, u["measurements"][f"rc{k}"] - at * 1e-6)
    for label, key, scale in (("iref100 settle at reset code, us", "t100", 1e6), ("irx settle at reset code, us", "trx", 1e6),
                              ("iref100 settle after commit, us", "tc100_after", 1e6), ("irx settle after commit, us", "tcrx_after", 1e6),
                              ("sum of the five bit gates before commit, max V", "rtpre", 1), ("iref10 settle after switch, us", "t10_after", 1e6),
                              *((f"iref{mode} settle after recommit to code {code} in {mode} mode, us", f"rc{k}_after", 1e6)
                                for k, (_, code, mode, _) in enumerate(RECOMMITS)),
                              ("iref100 peak, mA", "pk100", 1e3), ("iref10 peak, mA", "pk10", 1e3), ("irx peak, uA", "pkrx", 1e6), ("vfb peak, V", "pkfb", 1),
                              *((f"iref{mode} {what} after recommit to code {code} in {mode} mode, {unit}", f"{key}{k}", scale)
                                for k, (_, code, mode, _) in enumerate(RECOMMITS)
                                for key, what, unit, scale in (("rp", "maximum", "mA", 1e3), ("rn", "minimum", "mA", 1e3), ("vp", "vfb maximum", "V", 1)))):
        L.append(f"| {label} | {spread(st, key, scale)} |")
    startup_currents = {"f100": ("i100_m100", "r100"), "frx": ("irx_m100", "rrx"), "f10": ("i10_m10", None)}
    ran_startup = [u for u in st if u["measurements"]]
    startup_errors = [final_current_errors(u, op, startup_currents) for u in ran_startup]
    L += ["", "Final currents compared with DC at the applied reference code, matching PVT, netlists and worker PDK:"]
    for sample, label in (("f100", "iref100"), ("frx", "irx"), ("f10", "iref10")):
        errors = [e[sample] for e in startup_errors if sample in e]
        worst = f"; worst difference {100 * max(errors):.3g} %" if errors else ""
        L.append(f"- {label}: {len(errors)} of {len(ran_startup)} measured points compared{worst}. Points without a comparable DC current are ungraded.")
    unsettled = [cid(u) for u in ran_startup if not {"t100", "trx", "tc100", "tcrx", "t10", *(f"rc{k}" for k in range(len(RECOMMITS)))} <= u["measurements"].keys()]
    L.append(f"- Points without a settle time: {', '.join(unsettled) or 'none'} ({len(ran_startup)} of {len(st)} points ran).")
    L += shunt_lines(st)
    L += ["", "## Zero-current state", ""]
    n_eq = [(len(u["equilibria_v"]), cid(u), u["equilibria_v"]) for u in eq if "equilibria_v" in u]
    bad = [f"{c} ({n})" for n, c, _ in n_eq if n != 1]
    where = [v for n, _, vs in n_eq for v in vs]
    ran_dead = [u for u in dead if u["measurements"]]
    recovery = [(cid(u), final_current_errors(u, op, {"f100": startup_currents["f100"]}).get("f100"))
                for u in ran_dead]
    graded = [(point, error) for point, error in recovery if error is not None]
    recovered = sum(error <= 0.01 for _, error in graded)
    failed = sorted(point for point, error in graded if error > 0.01)
    ungraded = sorted(point for point, error in recovery if error is None)
    L += [f"- Forced-vfb sweep, 0 to 2 V: {len(n_eq)} points run; points with other than one equilibrium: {', '.join(bad) or 'none'}"
          + (f"; the equilibrium lies at {min(where):.4f} to {max(where):.4f} V (the sweep step is 5 mV)." if where else "."),
          f"- Released with the supply up from pbias = vcas = bandgap fb = VDD and vfb = vref = 0: {recovered} of {len(graded)} graded points reach the operating-point current within 1 % by 399 us."
          + (f" Not: {', '.join(failed)}." if failed else "")
          + (f" Ungraded (no settled current or no matching operating-point reference): {len(ungraded)} of {len(ran_dead)} points run ({', '.join(ungraded)})."
             if ungraded else ""),
          "", "## TX peak with the code calibrated at 27 C / 3.30 V per process corner (spec section 6.3)", "",
          f"Derived from 64-code trim sweeps, with real and ideal bias, simulated at {covered[TRIM_BENCHES['real']]} and {covered[TRIM_BENCHES['ideal']]} of {n_points} points (no point is interpolated): the code each corner's 27 C / 3.30 V sweep selects (closest to 1.00 / 2.50 V inside the guard-banded window) is held and the two polarities are read at it. Only fleet sweeps at the selected reference code supply a code or count; other peaks read at a code are marked `diagnostic`. The sweep drives 100 ns halves, not traffic. Windows: 0.95-1.05 V (100), 2.2-2.8 V (10). The staged reference codes appear under Reference trim above (issue #155). The bandgap stays at code 32. In the real-bias sweep the mode-10 phase starts 2 us later than in the issue #48 bench: the generator takes about 0.5 us to settle after the mode switch, and that bench reads the first 10BASE-TX code 100 ns after it.", "",
          "| corner | mode | code real | code ideal | real: inside / run | ideal: inside / run |", "|---|---|---|---|---|---|"]
    inside = lambda rows, b: f"{sum(r[b]['result'] == 'pass' for r in rows)} / {sum(r[b]['result'] in ('pass', 'FAIL') for r in rows)}"  # noqa: E731
    for corner in [c.name for c in resolve_corners(["m81"])]:
        for mode in ("100", "10"):
            rows = [r for r in cal if r["corner"] == corner and r["mode"] == mode]
            code = lambda b: codes.get(b, {}).get(corner, {}).get(mode, "not run")  # noqa: E731
            L.append(f"| {corner} | {mode} | {code('real')} | {code('ideal')} | {inside(rows, 'real')} | {inside(rows, 'ideal')} |")
    unpaired = [f"{corner} ({bias})" for bias in TRIM_BENCHES for corner, by_mode in codes.get(bias, {}).items()
                if calibrated_pair(codes, bias, corner) is None]
    if unpaired:
        L += ["", f"Provisioning failed, no qualified code pair: {', '.join(unpaired)}. Peaks read at the other speed's code are `diagnostic`, not provisioned passes."]
    L += ["", "| corner | T | VDD | mode | real +/- V | real | ideal +/- V | ideal |", "|---|---|---|---|---|---|---|---|"]
    missing = [r for r in cal if r["real"]["result"] == "not run" and r["ideal"]["result"] == "not run"]
    if missing:
        L.append(f"| _{len(missing)} point-mode rows not run_ | | | | | | | |")
    for r in cal:
        if r in missing:
            continue
        v = lambda b: f"{r[b]['pos']:.4g} / {r[b]['neg']:.4g}" if "pos" in r[b] else r[b].get("why", "--")  # noqa: E731
        L.append(f"| {r['corner']} | {r['temp_c']:g} C | {r['vdd']:g} V | {r['mode']} | {v('real')} | {r['real']['result']} | {v('ideal')} | {r['ideal']['result']} |")
    L += ["", "## Row 10 range, real against ideal bias (min over the points run of each corner's 9)", "",
          "| corner | mode | real: range below / above nominal, % | ideal | monotonic (real) |", "|---|---|---|---|---|"]
    references = verified_references(units)
    for corner in [c.name for c in resolve_corners(["m81"])]:
        for mode in ("100", "10"):
            cell, mono = [], "n/a"
            for bias, exp in TRIM_BENCHES.items():
                vs = [u["trim"][mode] for u in by(exp) if mode in u.get("trim", {})
                      and u["point"]["corner"] == corner and counts_for_row10(u, references)]
                cell.append(f"{100 * min(v['range_low_frac'] for v in vs):.1f} / {100 * min(v['range_high_frac'] for v in vs):.1f}" if vs else "n/a")
                if bias == "real" and vs:
                    mono = "yes" if all(v["monotonic"] for v in vs) else "NO"
            L.append(f"| {corner} | {mode} | {cell[0]} | {cell[1]} | {mono} |")
    L += row10_lines(by, units)
    L += terminal_lines(units)
    references = traffic_reference_codes(units)
    L += traffic_lines(units, codes, references)
    L += speed_change_lines(units, codes, references)
    L += typical_lines(units, codes, references)
    L += rx_lines(units)
    L += reset_lines(units)
    L += ["", "## Units with no measurements", ""]
    empty = [f"- {uid}: {u['status']}" for uid, u in units.items() if not u["measurements"]]
    if len(empty) > 20:
        empty = [f"- {len(empty)} units; each is listed with its status in the JSON beside this record."]
    L += (empty or ["None."]) + [""]
    rejected = Counter(reason for u in units.values() for reason in u.get("archive_rejections", ()))
    if rejected:
        L += ["## Rejected archived units", "",
              *(f"- {count} units: {reason}" for reason, count in rejected.items()), "",
              "The per-unit JSON retains these reasons alongside the current unit status and parameters.", ""]
    return "\n".join(L)


def reset_lines(units: dict[str, dict]) -> list[str]:
    """The RX benches at tt with the reference at the reset code (issue #155)."""
    point = typ_point().corner_id
    g = lambda x: "n/a" if x is None else f"{x:.4g}"  # noqa: E731
    get = lambda name: units.get(f"{name}_{point}", {})  # noqa: E731
    prov, reset = get("bias-rx-ac"), get("bias-rx-ac-reset")
    if not prov.get("measurements") and not reset.get("measurements"):
        return []
    sweep = calibration_sweeps(units).get(TYP[0], {}).get("rtrim_sweep")
    code = sweep["code"] if sweep and sweep["monotonic"] else None

    def split(reset_unit: dict, staged_unit: dict) -> tuple[dict, dict]:
        staged_code = staged_unit.get("params", {}).get("rtrim")
        if staged_code == RTRIM_RESET and not reset_unit.get("measurements"):
            reset_unit = staged_unit
        return reset_unit, staged_unit if code is not None and staged_code == code else {}

    irx = lambda c: "n/a" if sweep is None or c is None else f"{1e6 * sweep['irx'][c]:.2f}"  # noqa: E731
    reset, shown = split(reset, prov)
    provisioned = f"provisioned code {code}" if code is not None else "provisioned"
    L = ["", "## RX benches at the reset reference code (tt / 27 C / 3.30 V)", "",
         "The same RX dc/ac and terminal benches with the reference code at its reset value 0 (every segment in: the lowest current) against the provisioned tt code. `irx` is the generator's receive output at each.", "",
         f"| quantity | reset code 0 | {provisioned} |", "|---|---|---|"]
    keys = ("v_st", "v_fp", "v_slicer_ns", "eq_out_cm_v", "eq_gain_dc", "th_sp_in_v", "th_sn_in_v", "i_tail_fol", "i_tail_eq", "i_tail_slicer")
    L.append(f"| irx from the op bench's sweep, uA | {irx(RTRIM_RESET)} | {irx(code)} |")
    for key in keys:
        L.append(f"| {key} | {g(reset.get('measurements', {}).get(key))} | {g(shown.get('measurements', {}).get(key))} |")
    for mode, what in (("0", "100BASE-TX, 1.05 V peak"), ("1", "10BASE-T, 2.80 V peak")):
        r, p = split(get(f"bias-rx-term-reset-m{mode}"), get(f"bias-rx-term-m{mode}"))
        for key, label in (("rxp_min", "lowest RXP pin, V"), ("st_min", "equalizer tail minimum, V"), ("st_max", "equalizer tail maximum, V")):
            L.append(f"| {what}: {label} | {g(r.get('measurements', {}).get(key))} | {g(p.get('measurements', {}).get(key))} |")
    return L


def typical_lines(units: dict[str, dict], codes: dict, references: dict) -> list[str]:
    point = typ_point().corner_id
    get = lambda name: units.get(f"{name}_{point}", {})  # noqa: E731
    g = lambda x: "n/a" if x is None else f"{x:.4g}"  # noqa: E731
    L = ["", "## Typical corner (tt / 27 C / 3.30 V): TX traffic, real against ideal bias", "",
         "The setup rows give the codes used for each measurement and whether they match calibration. The pass or fail entries are grades for those measurements.", "",
         "| quantity | real | ideal |", "|---|---|---|"]
    mr, mi = get("bias-tx-mlt3"), get("tx-driver-mlt3")
    tr, ti = get("bias-tx-10baset"), get("tx-driver-10baset")
    for mode, real, ideal in (("100", mr, mi), ("10", tr, ti)):
        L.append(f"| {mode}: measured setup | {traffic_setup(real, mode, 'real', codes, references)} | "
                 f"{traffic_setup(ideal, mode, 'ideal', codes, references)} |")
    for label, pair, row, key, scale in (
            ("100: +1 peak, V", (mr, mi), "row9", "peak_pos", 1), ("100: -1 peak, V", (mr, mi), "row9", "peak_neg", 1),
            ("100: symmetry, %", (mr, mi), "row11", "symmetry_pct", 1), ("100: rise max, ns", (mr, mi), "row12", "rise_max", 1e9),
            ("100: fall max, ns", (mr, mi), "row12", "fall_max", 1e9), ("100: rise/fall mismatch, ns", (mr, mi), "row12", "mismatch", 1e9),
            ("10: + half-bit peak, V", (tr, ti), "row14", "peak_pos", 1), ("10: - half-bit peak, V", (tr, ti), "row14", "peak_neg", 1)):
        vals = [u.get(row, {}).get(key) for u in pair]
        L.append(f"| {label} | " + " | ".join(g(None if v is None else v * scale) for v in vals) + " |")
    for label, pair, row in (("row 9", (mr, mi), "row9"), ("row 11", (mr, mi), "row11"), ("row 12", (mr, mi), "row12"), ("row 14", (tr, ti), "row14")):
        L.append(f"| {label} | " + " | ".join("n/a" if row not in u else "pass" if u[row]["passed"] else "FAIL" for u in pair) + " |")
    L += ["", "## Typical corner: RX dc/ac and terminal benches, real against ideal bias", "",
          "`ideal` is the previous DUT netlist with current sources inside (sim/bias-gen/reference/). The equalizer tail minimum is the lowest v(st) of flat-or-boosted code b1 b0 = 11 over the terminal bench's transient.", "",
          "| quantity | real | ideal |", "|---|---|---|"]
    r, i = get("bias-rx-ac"), get("bias-rx-ac-ideal")
    for key, label in (("v_st", "equalizer tail node, V (DC, pins at VDD)"), ("v_fp", "follower output, V"), ("v_slicer_ns", "slicer tail node, V"),
                       ("eq_out_cm_v", "equalizer output CM, V"), ("eq_gain_dc", "equalizer DC gain, V/V"),
                       *((f"gain{c}_{f}_db", f"gain code {c} at {f}, dB") for c in ("00", "01", "10", "11") for f in ("1mhz", "31m25mhz", "62m5mhz")),
                       ("th_sp_in_v", "sp threshold at the pins, V"), ("th_sn_in_v", "sn threshold at the pins, V"),
                       ("i_tail_fol", "follower tail current, A"), ("i_tail_eq", "equalizer tail current, A"), ("i_tail_slicer", "slicer tail current, A")):
        L.append(f"| {label} | {g(r.get('measurements', {}).get(key))} | {g(i.get('measurements', {}).get(key))} |")
    for mode, what in (("0", "100BASE-TX, 1.05 V peak"), ("1", "10BASE-T, 2.80 V peak")):
        r, i = get(f"bias-rx-term-m{mode}"), get(f"bias-rx-term-ideal-m{mode}")
        for key, label in (("rxp_min", "lowest RXP pin, V"), ("st_min", "equalizer tail minimum, V"), ("st_max", "equalizer tail maximum, V")):
            L.append(f"| {what}: {label} | {g(r.get('measurements', {}).get(key))} | {g(i.get('measurements', {}).get(key))} |")
    return L


def rx_lines(units: dict[str, dict]) -> list[str]:
    """Loaded receive-front-end measurements at ff and ss with matched controls."""
    L = ["", "## Loaded RX front end at ff and ss", "",
         "Each corner has nine temperature/supply points. The DC/AC bench and both terminal modes run with the held reference and an ideal-current control.",
         "These are characterizations without a pass/fail limit in these benches.", "",
         "| point | setup | follower / EQ / slicer tails, µA | EQ tail / output CM, V | code 11 gain at 62.5 MHz, dB | slicer thresholds, V | RX pin min / EQ tail min / max, V |",
         "|---|---|---|---|---|---|---|"]
    coverage = dict.fromkeys(RX_CORNERS, 0)
    references = verified_references(units)
    for uid, unit in units.items():
        if unit["group"] != "rx" or not unit.get("measurements"):
            continue
        corner = unit["point"]["corner"]
        code = unit["params"].get("rtrim")
        calibrated = reference_matches(unit, references)
        source = "local debug" if unit["status"] == "local" else "fleet"
        if code is not None and not calibrated:
            source += ", reference code unverified"
        setup = f"{'ideal' if code is None else f'rtrim {code}'} ({source})"
        if "rx_error" in unit:
            L.append(f"| {uid} | {setup}, incomplete: {unit['rx_error']} | — | — | — | — | — |")
            continue
        if pinned(unit) and (code is None or calibrated):
            coverage[corner] += 1
        m = unit["measurements"]
        if unit["experiment"].startswith("bias-rx-ac"):
            tails = "—" if code is None else " / ".join(f"{1e6 * m[key]:.4g}" for key in RX_TAIL_KEYS)
            L.append(f"| {uid} | {setup} | {tails} | {m['v_st']:.4g} / {m['eq_out_cm_v']:.4g} | "
                     f"{m['gain11_62m5mhz_db']:.4g} | {m['th_sp_in_v']:.4g} / {m['th_sn_in_v']:.4g} | — |")
        else:
            term = " / ".join(f"{m[key]:.4g}" for key in RX_TERM_KEYS)
            L.append(f"| {uid} | {setup} | — | — | — | — | {term} |")
    L += ["", "Complete fleet units at the held reference or with ideal current: "
          + ", ".join(f"{corner} {coverage[corner]} of {sum(p.corner.name == corner for p in points()) * 6}" for corner in RX_CORNERS) + "."]
    return L


def merge_units(units: dict[str, dict], incoming: dict[str, dict], *, archived: bool = False) -> None:
    """Keep the union of plans and the best measurement for an overlapping unit."""
    def quality(unit: dict) -> tuple[int, bool]:
        if not unit["measurements"]:
            return (0, unit["status"] != "missing")
        incomplete = any(key in unit for key in ("rtrim_sweep_error", "trim_error", "trim_precision_errors", "traffic_error", "rx_error"))
        return (1 if incomplete else 2, pinned(unit))

    for uid, unit in incoming.items():
        previous = units.get(uid)
        if previous is None:
            units[uid] = unit
            continue
        if archived:
            # Pending and rejected archive entries represent history. Prefer
            # current results at equal quality and keep the current plan.
            best = unit if unit["measurements"] and quality(unit) > quality(previous) else previous
        else:
            best = unit if quality(unit) >= quality(previous) else previous
        history = list(dict.fromkeys([*previous.get("archive_rejections", ()), *unit.get("archive_rejections", ())]))
        units[uid] = {**best, "archive_rejections": history} if history else best


#: What grades a measurement. A record keeps a sweep's scalars, so a sweep is
#: graded again when these change; it does not keep a traffic run's waveform.
GRADING = ("sim/measure/tx_grade.py", "sim/measure/tx_waveform.py", "sim/measure/reference_trim.py")
TRIM_GRADING = (*GRADING, "sim/limits/tx_trim.json")
TRAFFIC_GRADING = (*GRADING, "sim/limits/tx_waveform.json", "sim/limits/tx_10baset.json",
                   "sim/limits/tx_10baset_timing.json")


def measurement_inputs(experiment: str) -> list[str]:
    """The repo files that decide what a saved measurement of ``experiment`` means:
    its manifest, fragment and subcircuits, and for traffic its grading inputs."""
    bench = SIM / experiment / "testbench"
    manifest = read_json(bench / "tb.json")
    paths = [bench / "tb.json", *(bench / p for p in (manifest.get("netlist"), *manifest.get("subckts", [])) if p)]
    names = [os.path.relpath(os.path.normpath(p), REPO) for p in paths]
    if experiment in (e for pair in TRAFFIC.values() for e in pair.values()):
        names += TRAFFIC_GRADING
    return names


def units_from_record(path: Path) -> dict[str, dict]:
    """Reuse an earlier collection on the same DUT, including its calibration.

    An archived unit must match the resolved PVT and its measurement inputs to
    supply a code or coverage. A rejection is retained with its reason.
    """
    record = read_json(path)
    units = record.get("units")
    if not isinstance(units, dict) or not units:
        raise SystemExit(f"{path}: expected a bias-gen campaign record with units")
    git = record.get("git", {})
    commit = git.get("commit", "")
    if git.get("dirty") is not False or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit(f"{path}: reuse requires a clean, pinned source commit")
    inputs = {}
    for name in (*BIAS_DC_NETLISTS, "sim/models/transformer_ct.spice", "sim/models/ref_network.spice"):
        blob = report.git_blob(REPO, commit, name)
        if blob is None or blob != (REPO / name).read_bytes():
            raise SystemExit(f"{path}: archived DUT input {name} is unavailable or has changed")
        if name in BIAS_DC_NETLISTS:
            inputs[name] = hashlib.sha256(blob).hexdigest()
    same: dict[str, bool] = {}

    def unchanged(name: str) -> bool:
        if name not in same:
            blob = report.git_blob(REPO, commit, name)
            same[name] = blob is not None and (REPO / name).is_file() and blob == (REPO / name).read_bytes()
        return same[name]

    expected = {point.corner_id: point.as_dict() for point in points()}
    for uid, unit in units.items():
        if issue := point_issue(uid, unit.get("point", {}), expected):
            reason = issue
        elif stale := [name for name in measurement_inputs(unit["experiment"]) if not unchanged(name)]:
            reason = f"{', '.join(stale)} changed since the record"
        else:
            reason = None
        if reason:
            kept = ("group", "experiment", "point", "params", "deck_sha256", "reference_inputs", "pdk_stamp")
            units[uid] = {**{k: unit[k] for k in kept if k in unit}, "measurements": {},
                          "status": f"archived rejected: {reason}",
                          "archive_rejections": list(dict.fromkeys([*unit.get("archive_rejections", ()), reason]))}
            continue
        if not unit["measurements"] and unit["status"] != "missing" and not unit.get("archive_rejections"):
            unit["archive_rejections"] = [f"original collection: {unit['status']}"]
        if "rtrim_sweep" in unit:
            del unit["rtrim_sweep"]
            grade_reference_sweep(unit, unit["measurements"])
        # Keep the original grade while its grading inputs still match.
        if "trim" in unit and not all(map(unchanged, TRIM_GRADING)):
            unit.pop("trim")
            unit.pop("trim_precision_errors", None)
            grade_amplitude_sweep(unit, unit["measurements"], rounded=unit.get("trim_scalars_full_precision") is not True)
        if unit["experiment"] in BIAS_BENCHES and unit.get("reference_inputs") == reference_inputs(inputs):
            # Earlier clean records pinned the consumer netlists by Git, without
            # repeating their digests in every operating-point unit.
            unit.setdefault("bias_dc_inputs", inputs)
    return units


def campaign_models() -> dict:
    """The models the main build staged; with none staged (a saved record alone),
    those of this host's PDK."""
    return read_json(BUILD / "bias.request.json").get("models") or batch.request_models(pdk_mod.find_pdk(SIM))


def merge_builds(also: list[Path], from_record: Path | None = None) -> tuple[dict[str, dict], list[dict]]:
    """Merge a saved record and staged builds, each checked against its own receipts at collection."""
    global BUILD, STAGE
    main_build, main_stage = BUILD, STAGE
    stamp = campaign_models().get("pdk_expect", {}).get("stamp_sha256")

    def bind(found: dict[str, dict]) -> dict[str, dict]:
        for unit in found.values():
            unit["expected_stamp"] = stamp  # replaces whatever a saved record carried
        return found

    archive = bind(units_from_record(from_record)) if from_record is not None else {}
    units = {}
    launches = []
    try:
        for build in [main_build, *also]:
            BUILD = build.resolve()
            STAGE = BUILD / "stage"
            if from_record is not None and build == main_build and not (BUILD / "units.json").is_file():
                continue
            merge_units(units, bind(load_units()))
            if build != main_build:
                launches += [{"build": build.name, "group": g, "worker_pdk": worker_pdk(rep),
                              "remote": rep.get("environment", {}).get("remote", {})}
                             for g in GROUPS if (rep := current_launch(g)[0])]
    finally:
        BUILD, STAGE = main_build, main_stage
    merge_units(units, archive, archived=True)
    return units, launches


def reserve_record(git: dict, suffix: str = "") -> tuple[str, Path, Path]:
    """Claim a fresh bundle even if only one file of an older record survives."""
    rid, bundle = report.reserve_record_id(
        REPO, RECORDS.parent, git=git, companion_suffixes=(f"{suffix}.md", f"{suffix}.json"))
    return rid, bundle, RECORDS / f"{rid}{suffix}.md"


def publish_record(bundle: Path, md: Path, markdown: str, data: dict) -> None:
    """Publish complete files exclusively, with Markdown last as the completion marker."""
    md.parent.mkdir(parents=True, exist_ok=True)
    companion = md.with_suffix(".json")
    (bundle / companion.name).write_text(json.dumps(data, separators=(",", ":"), default=str) + "\n")
    (bundle / md.name).write_text(markdown)
    for path in (companion, md):
        draft = bundle / path.name
        path.hardlink_to(draft)
        draft.unlink()
    report.finalize_bundle(bundle)
    print(f"wrote {md}")


def collect(note: str | None, also: list[Path] = (), from_record: Path | None = None) -> int:
    units, extra_launches = merge_builds(list(also), from_record)
    if from_record is not None:
        note = "Earlier measurements carried forward from `" + from_record.name + "`." + (f" {note}" if note else "")
    codes = codes_of(units)
    cal = calibrated(units, codes)
    git = report.git_provenance(REPO)
    record_id, bundle, md = reserve_record(git)
    jobs = {}
    for group in GROUPS:
        rep = current_launch(group)[0]
        if rep:
            remote = rep.get("environment", {}).get("remote", {})
            jobs[group] = {"status": rep.get("status"), "request_sha256": read_json(BUILD / f"launch-{group}.json")["request_sha256"],
                           "worker_pdk": worker_pdk(rep), "shards": [
                {"job_id": s.get("job_id"), "state": s.get("state")}
                for s in remote.get("shards", [])]}
    publish_record(bundle, md, record_text(record_id, units, cal, codes, git, note),
                   {"record_id": record_id, "git": git, "note": note, "jobs": jobs, "extra_builds": extra_launches,
                    "source_record": from_record.name if from_record is not None else None,
                    "codes": codes, "calibrated": cal, "units": units})
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "submit", "collect", "codes", "rcodes", "local"])
    ap.add_argument("arg", nargs="?", help="group for `submit`, unit id for `local`")
    ap.add_argument("--codes", type=Path)
    ap.add_argument("--rcodes", type=Path)
    ap.add_argument("--only", help="submit: launch only these experiments of the group (comma-separated)")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--note")
    ap.add_argument("--also", type=Path, action="append", default=[],
                    help="collect, codes, rcodes: merge a separately staged build directory (repeatable)")
    ap.add_argument("--from-record", type=Path,
                    help="collect, codes, rcodes: carry forward units from a saved bias-gen JSON record")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.command == "stage":
        read = lambda path: json.loads(path.read_text()) if path else None  # noqa: E731
        stage(read(args.codes), read_rcodes(args.rcodes) if args.rcodes else None)
        return 0
    if args.command == "rcodes":
        units, _ = merge_builds(args.also, args.from_record)
        # Exports for a saved record attest to the campaign's model set
        # only if every selected fleet unit carries that same model stamp.
        rcodes = reference_calibration(units, campaign_models())
        (BUILD / "rcodes.json").write_text(json.dumps(rcodes, indent=1) + "\n")
        print(rcodes)
        return 0
    if args.command == "submit":
        only = None if args.only is None else tuple(x.strip() for x in args.only.split(","))
        if only is not None and args.arg not in GROUPS:
            raise SystemExit("--only names experiments of one group; give the group as the argument")
        return submit(args.arg, args.resume, only)
    if args.command == "local":
        return run_local(args.arg)
    if args.command == "codes":
        units, _ = merge_builds(args.also, args.from_record)
        codes = codes_of(units)
        (BUILD / "codes.json").write_text(json.dumps(codes, indent=1) + "\n")
        print(codes)
        return 0
    return collect(args.note, args.also, args.from_record)


if __name__ == "__main__":
    sys.exit(main())
