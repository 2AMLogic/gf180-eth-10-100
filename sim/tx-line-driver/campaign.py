#!/usr/bin/env python3
"""Stage, run and grade the TX line driver benches (issue #48; issue #132).

The harness composes the decks (sim/harness/runner.compose_deck: the same
tb.json, fragment, PDK sections and PVT parameters a local `run` would use);
this script only adds what the fleet needs and what the benches grade:

  stage    compose one deck per PVT point per bench into sim/tx-line-driver/_build/
           and write the `klt sim` deck-list request beside them. The decks'
           includes are relocated for transport (sim/harness/batch.relocate):
           PDK files become $PDK_ROOT/gf180mcuD/... and every repo file is
           staged by basename.  The phase (the `--benches` subset) names the
           request, the unit list and the stage directory, so a trim phase and
           a traffic phase can be submitted separately and collected together.
  submit   `klt sim <request> --backend batch --wait-for-capacity 600` (the
           batch fleet; never a local ngspice grid on a dispatch host).
  codes    grade the trim sweeps and write _build/codes.json: per bias
           (ideal, real) and process corner, the code provisioned at 27 C /
           3.30 V (spec section 6.3), which the traffic phase then holds.
  collect  parse each unit's measurements, grade them with
           sim/measure/tx_grade.py (the grader sim/bias-gen/campaign.py
           shares; it measures with sim/measure/tx_waveform.py) and write the
           append-only record under sim/tx-line-driver/records/ from every
           phase that ran.

  rcodes=sim/bias-gen/_build/rcodes.json
  python3 sim/tx-line-driver/campaign.py stage --benches trim,trim_real --rcodes "$rcodes"
  python3 sim/tx-line-driver/campaign.py submit <phase> [--resume]
  python3 sim/tx-line-driver/campaign.py codes
  python3 sim/tx-line-driver/campaign.py stage --benches mlt3,10baset,mlt3_real,10baset_real --codes sim/tx-line-driver/_build/codes.json --rcodes "$rcodes"
  python3 sim/tx-line-driver/campaign.py submit <phase>
  python3 sim/tx-line-driver/campaign.py collect [--note "Supersedes ... because ..."]
  python3 sim/tx-line-driver/campaign.py local <unit-id> [<phase>]   # one debug point

Six benches: the three issue #48 benches with IDEAL reference currents
(`trim`, `mlt3`, `10baset`) and their twins on the REAL bias generator and
bandgap (`*_real`, sim/bias-tx-*; issue #65), the same DUT and the same
grader, so the record attributes the amplitude spread between the generator
and the driver (issue #132).

`codes.json` maps bias -> "<corner>": {"100": code, "10": code} (a flat
corner -> pair map is read as the ideal bias's).
`rcodes.json` from the bias campaign binds the reference code to the measured
bias generator, bandgap and worker PDK. Legacy code maps can stage diagnostics.

Two negative controls ride with the ideal benches (issue #54): the tt / 27 C
/ 3.30 V unit with one fault planted -- a 5 % smaller sink current on the
positive side (every 100-mode p sink scaled) in the MLT-3 bench, and the
100-mode trim bit 5 held at 1 in the trim sweep -- each graded against the
unfaulted unit of the same bench and point.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path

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
from harness.corners import PvtPoint, default_pvt_grid  # noqa: E402
from measure.reference_trim import calibration_issue, deck_sections, read_rcodes, reference_text, rtrim_of  # noqa: E402
from measure.tx_grade import GUARD_FRAC, STARTUP_NS, T_PATTERN, UI, grade_trim, grade_unit
from measure.tx_grade import switch_times as pattern_switch_times
from measure import tx_waveform as tw  # noqa: E402

#: Bench -> experiment directory.  Each issue #48 bench (ideal reference currents)
#: has a twin that drives the same DUT from the real bias generator and bandgap
#: (sim/bias-tx-*, issue #65; issue #132 asks for the real generator over the grid).
BENCHES = {"mlt3": "tx-driver-mlt3", "10baset": "tx-driver-10baset", "trim": "tx-driver-trim",
           "mlt3_real": "bias-tx-mlt3", "10baset_real": "bias-tx-10baset", "trim_real": "bias-tx-trim"}
TRAFFIC = ("mlt3", "10baset")
BIASES = ("ideal", "real")
BUILD = HERE / "_build"
RECORDS = HERE / "records"
#: Per-unit wall-clock budget by bench (s).  A real-bias deck carries the bandgap
#: and the generator: the trim sweep took 87 s at tt against 23 s ideal.
TIMEOUTS = {"trim": 150, "mlt3": 150, "10baset": 60, "trim_real": 300, "mlt3_real": 300, "10baset_real": 150}
#: Decks per fleet job and the job's worker pool.  The fleet's shared vCPU budget
#: admits a launch only as a whole instance (16 vCPU), so one job of 91 decks on
#: 8 workers asks for a sixth of what six jobs of 18 would and still fits the
#: 3600 s whole-job ceiling: the trim phase's budgets sum to 20,250 s, 2,530 s a
#: worker.  (The first submission of issue #132 as six shards was refused for
#: the shared budget at every launch.)
DECKS_PER_JOB = 91
POOL = 8
JOB_TIMEOUT_S = 3600
MAX_CONCURRENT_JOBS = 2
PDK_REL = "gf180mcuD"
#: Threshold voltage of the 6 V NMOS unit (W=50u L=2u) at tt / 27 C, from the
#: model's operating-point `vth`: the sinks' saturation margin is reported
#: against it (VDS min minus VGS max minus VTH), a screen, not a row.
NFET06_VTH0 = 0.70
#: The ideal benches' reference currents (sim/tx-line-driver/gen_benches.py).
I_REF100, I_REF10 = "2.4 mA", "6.0 mA"
#: The offset bank's unit count (design/gen_tx_line_driver.py OFFSET_UNITS):
#: the sink current per unit is the offset bank's current over it, and the
#: p95 control scales this bank.
OFFSET_UNITS = 36
#: The negative controls: unit-id suffix -> (bench, fault).
CONTROLS = {"p95": ("mlt3", "p_current_0.95"), "stuck5": ("trim", "stuck_bit_100_5")}
CONTROL_POINT = ("tt", 27.0, 3.3)
#: The output sinks the trim sweep probes per code (gen_benches.SINKS), and
#: DR-0001 D10's gate ceiling of the 6 V devices: a parked sink's gate sits at
#: vss, so its VGD is minus the floating end of the center-tapped primary.
SINK_TAGS = ("100p", "100n", "10p", "10n")
GATE_CEILING_V = 6.0


def base(bench: str) -> str:
    """The issue #48 bench a real-bias twin belongs to."""
    return bench.removesuffix("_real")


def is_trim(bench: str) -> bool:
    return base(bench) == "trim"


def bias_of(bench: str) -> str:
    """'real' for a real-bias bench, 'ideal' otherwise."""
    return "real" if bench.endswith("_real") else "ideal"


def phase_name(benches: list[str]) -> str:
    return "+".join(benches) if benches else "all"


def faulted_dut(text: str, scale: float) -> str:
    """The DUT netlist with every 100-mode positive-side sink scaled by
    ``scale``: the offset bank's ``m`` and the six trim banks' ``cnt``.  Seven
    lines must change, or the netlist is not the one this knows."""
    text = text.replace("\n+", " ")
    out, n = re.subn(rf"^(XMoff100p .*) m={OFFSET_UNITS}$", rf"\g<1> m={OFFSET_UNITS * scale:g}", text, flags=re.MULTILINE)
    out, k = re.subn(r"^(XB100p[0-5] .*)cnt=(\d+)$", lambda m: f"{m.group(1)}cnt={int(m.group(2)) * scale:g}", out, flags=re.MULTILINE)
    if (n, k) != (1, 6):
        raise SystemExit(f"p_current fault: expected the offset bank and six trim banks, changed {n} and {k}")
    return out


def faulted_fragment(bench: str, fault: str, text: str) -> str:
    """The bench fragment with ``fault`` planted.  A stuck trim bit is a bench
    fault (the trim word is the bench's input): the bit's decoder is replaced
    by a constant at vdd_val."""
    if fault != "stuck_bit_100_5":
        raise SystemExit(f"no bench fault {fault!r}")
    out, n = re.subn(r"^Btb100_5 t100_5 0 V=.*$", "Btb100_5 t100_5 0 V='{vdd_val}'", text, flags=re.MULTILINE)
    if n != 1:
        raise SystemExit(f"{fault}: expected one decoder line for t100_5, changed {n}")
    return out


SCALARS, with_scalars = batch.SCALARS, batch.with_scalars


def outputs_of(bench: str) -> list[str]:
    return [SCALARS] if is_trim(bench) else [SCALARS, "mdi.txt"]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points() -> list[PvtPoint]:
    return default_pvt_grid("mos")


def unit_id(bench: str, point: PvtPoint) -> str:
    return f"{bench}_{point.corner_id}"


def codes_for(codes: dict | None, bias: str, corner: str) -> dict[str, int] | None:
    """The provisioned pair of ``corner`` under ``bias`` from ``codes`` (a flat
    corner map is the ideal bias's); the nominal code when nothing is provisioned."""
    if codes is None:
        return {"100": 32, "10": 32}
    table = codes.get(bias, codes if bias == "ideal" and not set(BIASES) & codes.keys() else {})
    pair = table.get(corner, {}) if isinstance(table, dict) else {}
    if not isinstance(pair, dict) or any(type(pair.get(mode)) is not int or not 0 <= pair[mode] <= 63 for mode in ("100", "10")):
        return None
    return pair


def stage(codes: dict | None, benches: list[str] | None = None, rcodes: dict | None = None) -> Path:
    """Compose every deck of the phase into its stage directory and write the
    request.  ``benches`` names the benches to stage (default: all six); the
    controls ride with their bench.  Returns the request path."""
    pdk = pdk_mod.find_pdk(SIM)
    if pdk.variant != PDK_REL:
        raise SystemExit(f"the PDK found is {pdk.variant}, not {PDK_REL} as the request names")
    grid = points()
    reference = {}
    models = {"pdk": PDK_REL}
    if any(bias_of(b) == "real" for b in benches or BENCHES):
        if rcodes is None:
            raise SystemExit("real-bias benches require --rcodes from sim/bias-gen/campaign.py rcodes")
        corners = {p.corner.name for p in grid}
        reference = {corner: rtrim_of(rcodes, corner) for corner in sorted(corners)}
        pdk = batch.pin_pdk_sources(pdk)
        models = batch.request_models(pdk)
    phase = phase_name(benches)
    stage_dir = BUILD / f"stage-{phase}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    stage_files: dict[str, Path] = {}
    decks, units = [], {}
    staged_benches = {}
    for bench, experiment in BENCHES.items():
        if benches and bench not in benches:
            continue
        tb = tb_mod.load(SIM / experiment / "testbench")
        files = dict(zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True))
        staged_benches[bench] = {
            "files": {str(path.relative_to(REPO)): hashlib.sha256(data).hexdigest() for path, data in files.items()},
            "manifest_sha256": tb.manifest_sha256,
            "measure": list(tb.measure),
            "checks": tb.checks,
            "stop_s": float(next(x.split()[2].removesuffix("n") for x in tb.analyses if x.startswith("tran "))) * 1e-9,
        }
        for path, data in files.items():
            if path.name in stage_files and (stage_dir / path.name).read_bytes() != data:
                raise SystemExit(f"conflicting staged input {path.name}")
            (stage_dir / path.name).write_bytes(data)
            stage_files[path.name] = path
        dut = next(path for path in tb.subckts if path.name == "tx_line_driver.spice")
        outputs = outputs_of(bench)
        bias = bias_of(bench)
        if bias == "real":
            staged_benches[bench]["reference_calibration"] = rcodes
        for point in grid:
            uid = unit_id(bench, point)
            params = dict(tb.params)
            if bias == "real":
                params["rtrim"] = reference[point.corner.name]
            meta = {"bench": bench, "point": point.as_dict(), "params": params}
            units[uid] = meta
            if not is_trim(bench):
                pair = codes_for(codes, bias, point.corner.name)
                if pair is None:
                    meta["unprovisioned"] = True
                    continue
                params["code100"], params["code10"] = pair["100"], pair["10"]
                meta["provisioned"] = codes is not None
            variant = dataclasses.replace(tb, params=params)
            try:
                deck, _ = batch.relocate(with_scalars(runner.compose_deck(variant, pdk, point, num_threads=1), tb.measure), pdk,
                                         {str(path): name for name, path in stage_files.items()})
            except batch.BatchError as exc:
                raise SystemExit(f"{uid}: {exc}") from None
            (stage_dir / f"{uid}.spice").write_text(deck)
            decks.append({"id": uid, "deck": f"{stage_dir.name}/{uid}.spice", "outputs": outputs, "timeout_s": TIMEOUTS[bench]})
            if bias != "ideal" or (point.corner.name, point.temp_c, point.vdd) != CONTROL_POINT:
                continue
            for suffix, (fault_bench, fault) in CONTROLS.items():
                if fault_bench != bench:
                    continue
                faulted = deck
                if fault.startswith("p_current_"):
                    name = f"tx_line_driver_{suffix}.spice"
                    (stage_dir / name).write_text(faulted_dut(files[dut].decode(), float(fault.split("_")[2])))
                    stage_files[name] = stage_dir / name
                    faulted = deck.replace('"tx_line_driver.spice"', f'"{name}"')
                else:
                    name = f"{tb.netlist.stem}_{suffix}.spice"
                    (stage_dir / name).write_text(faulted_fragment(bench, fault, tb.captured_netlist().decode()))
                    stage_files[name] = stage_dir / name
                    faulted = deck.replace(f'"{tb.netlist.name}"', f'"{name}"')
                if faulted == deck:
                    raise SystemExit(f"{bench} {fault}: the deck did not name the file to fault")
                fuid = f"{uid}_{suffix}"
                (stage_dir / f"{fuid}.spice").write_text(faulted)
                units[fuid] = {**meta, "fault": fault, "baseline": uid}
                decks.append({"id": fuid, "deck": f"{stage_dir.name}/{fuid}.spice", "outputs": outputs, "timeout_s": TIMEOUTS[bench]})
    for deck in decks:
        meta = units[deck["id"]]
        path = BUILD / deck["deck"]
        meta["deck_sha256"] = sha256_file(path)
        includes = [match[1].strip("\"'") for match in batch._SPICE_INCLUDE.finditer(path.read_text())]
        meta["includes"] = {name: sha256_file(stage_dir / name) for name in includes if not name.startswith("$PDK_ROOT/")}
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": max(TIMEOUTS.values()), "max_workers": POOL, "ngspice_init": ["set num_threads=1"]},
               "batch": {"job_timeout_s": JOB_TIMEOUT_S, "capacity_wait_s": 600}}
    if reference:
        request["options"]["require_pdk_match"] = True
    request_path = BUILD / f"{phase}.request.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / f"inputs-{phase}.json").write_text(json.dumps(staged_benches, indent=1) + "\n")
    (BUILD / f"units-{phase}.json").write_text(json.dumps(units, indent=1) + "\n")
    return request_path


def submit(phase: str, resume: bool = False) -> int:
    request_path = BUILD / f"{phase}.request.json"
    identity = batch.request_identity(request_path)
    launch_path = BUILD / f"launch-{phase}.json"
    if resume and read_json(launch_path).get("request_sha256") != identity:
        raise SystemExit("Refusing resume: staged inputs no longer match the previous launch")
    report_path = BUILD / f"fleet-report-{phase}.json"
    old_report_sha = sha256_file(report_path) if report_path.is_file() else None
    launch = {"request_sha256": identity}
    launch_path.write_text(json.dumps(launch) + "\n")
    code, said = batch.run_fleet(
        request_path, REPO, outdir=BUILD / f"fleet-{phase}", report_path=report_path,
        transcript=BUILD / f"transcript-{phase}.log", stdout_path=BUILD / f"stdout-{phase}.json",
        job_flags=("--max-units-per-job", str(DECKS_PER_JOB), "--max-concurrent-jobs", str(MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])),
        label=phase, append=True)
    errors = re.findall(r'"message": ("[^"\n]*")', said)
    launch["exit_code"] = code
    if report_path.is_file():
        digest = sha256_file(report_path)
        if digest != old_report_sha or code == 0 or resume:
            launch["report_sha256"] = digest
    if code and errors:
        launch["error"] = json.loads(errors[-1])
    launch_path.write_text(json.dumps(launch) + "\n")
    return code


def phase_of(uid: str) -> str:
    """The phase whose unit list names ``uid`` (the pre-phase request name if none does)."""
    for units_path in sorted(BUILD.glob("units-*.json")):
        if uid in json.loads(units_path.read_text()):
            return units_path.name[len("units-"):-len(".json")]
    return "tx-line-driver"


def run_local(uid: str, phase: str | None = None) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    return batch.run_local(BUILD / f"{phase or phase_of(uid)}.request.json", uid, cwd=REPO, drop_pdk_match=True)


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def fmt(x, digits: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{digits}g}"


def e(x) -> str:
    return "n/a" if x is None else f"{1e9 * x:.2f}"


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def successful(unit: dict) -> bool:
    return (unit.get("status") == "pass" and unit.get("exit_code") == 0
            and unit.get("timed_out") is False and not unit.get("missing_outputs")
            and not unit.get("stdout_partial"))


class Ungradable(ValueError):
    """The output cannot provide evidence for this staged input."""


def check_failures(checks: dict, measurements: dict) -> dict:
    """Use the same signed min/max limits that generated the manifest."""
    failures = {}
    for name, limits in checks.items():
        value = measurements.get(name)
        if value is None or not math.isfinite(value) or not limits.get("min", -math.inf) <= value <= limits.get("max", math.inf):
            failures[name] = {"value": value, "min": limits.get("min"), "max": limits.get("max")}
    return failures


def is_terminal(name: str) -> bool:
    # The second form is the trim sweep's per-code minimum over one output's
    # fixed and bank sinks: vgd<sweep>_<output>_c<code>.
    return re.fullmatch(r"(?:.+_v(?:gs|gd|gb|ds|db|sb)|v(?:gs|gd|gb|ds|db|sb)(?:100|10)[pn])_(?:min|max)"
                        r"|vgd(?:100|10)_(?:100|10)[pn]_c\d+", name) is not None


def matching_result(uid: str, meta: dict, tree: Path, phase: str, reported: dict) -> dict:
    """Require a successful receipt and a successful report for the same deck,
    includes, and output. A stale local debug tree cannot lend another stage
    its measurements, even when its unit ID is identical."""
    receipt = read_json(tree / "unit.json")
    try:
        key, result = receipt["key"], receipt["result"]
        stage = BUILD / f"stage-{phase}"
        digest = meta["deck_sha256"]
        if not (successful(result) and successful(reported)):
            raise Ungradable("simulator failed, timed out or has missing outputs")
        if (result["id"] != uid or reported["id"] != uid or key["deck"] != f"{uid}.spice"
                or key["deck_sha256"] != digest or result["deck_sha256"] != digest
                or reported["deck_sha256"] != digest or sha256_file(stage / key["deck"]) != digest
                or key["includes"] != meta["includes"]):
            raise Ungradable("receipt/report do not match the staged deck and includes")
        if any(sha256_file(stage / name) != value for name, value in meta["includes"].items()):
            raise Ungradable("staged include changed")
        for stream in ("stdout", "stderr"):
            path = tree / f"{stream}.bin"
            for source in (reported, result):
                if source.get(f"{stream}_sha256") and sha256_file(path) != source[f"{stream}_sha256"]:
                    raise Ungradable(f"{stream} does not match its digest")
        # The graded scalars and waveform are declared outputs, hashed at execution.
        for name in outputs_of(meta["bench"]):
            if sha256_file(tree / name) != receipt["output_sha256"][name]:
                raise Ungradable(f"{name} does not match its receipt")
    except (KeyError, OSError, TypeError) as exc:
        raise Ungradable(f"missing result provenance or output: {exc}") from exc
    return receipt


def reference_issue(meta: dict, inputs: dict, models: dict, worker_stamp: str | None, deck: Path) -> str | None:
    calibration = inputs.get("reference_calibration") or {}
    if issue := calibration_issue(calibration, inputs["files"], models):
        return issue
    corner = meta["point"]["corner"]
    code = calibration["codes"].get(corner)
    text = deck.read_text()
    if type(code) is not int or meta["params"]["rtrim"] != code or f".param rtrim={code}" not in text.splitlines():
        return "staged reference code differs from calibration"
    sections = calibration["sections"].get(corner)
    if not sections or meta["point"].get("corner_sections") != sections or deck_sections(text) != sections:
        return "staged process sections differ from calibration"
    if worker_stamp != models["pdk_expect"]["stamp_sha256"]:
        return "the run did not attest to the calibration's fleet PDK stamp"
    return None


def grade_candidate(meta: dict, inputs: dict, tree: Path) -> dict:
    """Every expected scalar must be finite and the transient must finish."""
    measurements = runner.parse_measurements((tree / SCALARS).read_text(errors="replace"))
    missing = [name for name in inputs["measure"] if name not in measurements or not math.isfinite(measurements[name])]
    if missing:
        raise Ungradable(f"{len(missing)} missing/nonfinite measurements: {', '.join(missing[:5])}")
    if measurements["transient_end"] < inputs["stop_s"] - 1e-12:
        raise Ungradable("transient stopped before the requested end")
    terminal_checks = {name: bounds for name, bounds in inputs["checks"].items() if is_terminal(name)}
    if not terminal_checks:
        raise Ungradable("no terminal checks in the staged manifest")
    failures = check_failures(inputs["checks"], measurements)
    if any(name.startswith("ready") for name in failures):
        raise Ungradable("reference not ready at TX enable: " + ", ".join(f"{name}={failures[name]['value']}" for name in failures if name.startswith("ready")))
    result = {"measurements": measurements, "check_failures": failures,
              "row26": {"passed": not any(is_terminal(name) for name in failures),
                        "failures": {name: v for name, v in failures.items() if is_terminal(name)}}}
    if is_trim(meta["bench"]):
        result["trim"] = {mode: v.as_dict() for mode, v in grade_trim(measurements).items()}
    else:
        t, _ = tw.load_wrdata(tree / "mdi.txt", 1)
        if t[-1] < inputs["stop_s"] - 1e-12:
            raise Ungradable("MDI waveform stopped before the requested end")
        result.update(grade_unit(base(meta["bench"]), tree, measurements, bias=bias_of(meta["bench"])))
    return result


def load_units() -> tuple[dict[str, dict], dict[str, dict]]:
    """Grade successful, current, complete units, preserving failures and
    making local diagnostics distinguishable from fleet evidence."""
    units: dict[str, dict] = {}
    fleets: dict[str, dict] = {}
    for units_path in sorted(BUILD.glob("units-*.json")):
        phase = units_path.name[len("units-"):-len(".json")]
        launch = read_json(BUILD / f"launch-{phase}.json")
        request = BUILD / f"{phase}.request.json"
        identity = batch.request_identity(request)
        models = read_json(request).get("models", {})
        report_path = BUILD / f"fleet-report-{phase}.json"
        fleet = {}
        if (launch.get("request_sha256") == identity and report_path.is_file()
                and launch.get("report_sha256") == sha256_file(report_path)):
            fleet = read_json(report_path)
        if not fleet and launch.get("request_sha256") == identity and launch.get("exit_code"):
            fleet = {"status": "launch failed", "error": launch.get("error", "klt sim exited " + str(launch["exit_code"]))}
        fleets[phase] = fleet
        worker_stamp = (batch.worker_pdk(fleet) or {}).get("stamp_sha256")
        reported_by_id = {u["id"]: u for u in fleet.get("units", [])}
        staged = read_json(BUILD / f"inputs-{phase}.json")
        for uid, meta in read_json(units_path).items():
            bench, point = meta["bench"], meta["point"]
            res = {"bench": bench, "bias": bias_of(bench), "phase": phase,
                   "point": {k: point[k] for k in ("corner", "temp_c", "vdd")},
                   "code": meta["params"].get("code100" if base(bench) == "mlt3" else "code10") if not is_trim(bench) else None,
                   "params": meta["params"], "provisioned": meta.get("provisioned", False),
                   "measurements": {}, "status": "missing", "graded": False}
            if meta.get("fault"):
                res.update(fault=meta["fault"], baseline=meta["baseline"])
            inputs = staged.get(bench, {})
            try:
                manifest = SIM / BENCHES[bench] / "testbench/tb.json"
                if (sha256_file(manifest) != inputs["manifest_sha256"]
                        or any(sha256_file(REPO / name) != digest for name, digest in inputs["files"].items())):
                    raise Ungradable("current DUT or bench differs from staged inputs")
                if res["bias"] == "real" and "rtrim" not in res["params"]:
                    raise Ungradable("missing reference trim: restage with --rcodes")
                if meta.get("unprovisioned"):
                    raise Ungradable("no qualified code pair at nominal PVT")
                trees = ((BUILD / f"fleet-{phase}" / uid, reported_by_id.get(uid, {}), False),
                         (BUILD / f"local-{uid}" / uid, {}, True))
                errors = []
                for tree, reported, local in trees:
                    if local:
                        reported = next((u for u in read_json(tree.parent / "report.json").get("units", []) if u.get("id") == uid), {})
                    if not reported and not (tree / "stdout.bin").exists():
                        continue
                    status = reported.get("status", "missing report")
                    res["status"] = f"local ({status})" if local else status
                    try:
                        matching_result(uid, meta, tree, phase, reported)
                        grade = grade_candidate(meta, inputs, tree)
                        issue = None
                        if res["bias"] == "real":
                            deck = BUILD / f"stage-{phase}" / f"{uid}.spice"
                            issue = reference_issue(meta, inputs, models, None if local else worker_stamp, deck)
                    except (Ungradable, OSError, ValueError, KeyError, IndexError) as exc:
                        errors.append(f"{'local' if local else 'fleet'}: {exc}")
                        continue
                    res.update(grade, graded=True, status="local (pass)" if local else "pass",
                               where=str(tree.relative_to(BUILD)), input_sha256=meta["deck_sha256"])
                    if issue:
                        res["reference_issue"] = issue
                    elif res["bias"] == "real":
                        res["reference_pdk_stamp"] = worker_stamp
                    break
                if not res["graded"]:
                    raise Ungradable("; ".join(errors) or "no successful unit report")
            except (Ungradable, KeyError, OSError, TypeError) as exc:
                res["ungraded"] = str(exc)
            # Prefer qualified measurements when overlapping phases include a diagnostic.
            old = units.get(uid)
            if old is None or evidence_rank(res) > evidence_rank(old):
                units[uid] = res
    check_references(units)
    codes = codes_of(units)
    for res in units.values():
        if not is_trim(res["bench"]) and res["provisioned"]:
            pair = codes_for(codes, res["bias"], res["point"]["corner"])
            if pair is None or any(res["params"].get(f"code{mode}") != pair[mode] for mode in ("100", "10")):
                res["provisioned"] = False
                res["code_issue"] = "staged pair differs from qualified nominal sweep"
    return units, fleets


def evidence_rank(unit: dict) -> tuple[bool, bool, bool, bool]:
    return (unit["graded"] and "reference_issue" not in unit,
            unit["provisioned"], unit["graded"], unit["status"] == "pass")


def check_references(units: dict[str, dict]) -> None:
    # Separate phases can be staged with different calibration files.
    # Never qualify a traffic run against a sweep at a different reference.
    held = {}
    for res in units.values():
        if res["bias"] == "real" and res.get("reference_pdk_stamp"):
            corner = res["point"]["corner"]
            code = res["params"]["rtrim"]
            stamp = res["reference_pdk_stamp"]
            previous_code, previous_stamp = held.setdefault(corner, (code, stamp))
            if previous_code != code:
                raise SystemExit(f"conflicting reference codes for {corner}: restage real-bias phases with the same --rcodes")
            if previous_stamp != stamp:
                raise SystemExit(f"conflicting reference calibration models for {corner}: restage real-bias phases against the same PDK")


def codes_of(units: dict[str, dict]) -> dict:
    """{bias: {corner: {"100": code, "10": code}}} from the 27 C / 3.30 V sweeps."""
    codes: dict = {b: {} for b in BIASES}
    for res in units.values():
        p = res["point"]
        if (is_trim(res["bench"]) and eligible(res) and res.get("row26", {}).get("passed")
                and "trim" in res
                and p["temp_c"] == 27 and abs(p["vdd"] - 3.3) < 1e-9):
            pair = {mode: v["code"] for mode, v in res["trim"].items()}
            if all(type(pair.get(mode)) is int and 0 <= pair[mode] <= 63 for mode in ("100", "10")):
                codes[res["bias"]][p["corner"]] = pair
    return codes


def write_codes(codes: dict) -> Path:
    path = BUILD / "codes.json"
    path.write_text(json.dumps(codes, indent=1) + "\n")
    return path


def sorted_units(units: dict[str, dict], bench: str) -> list[tuple[str, dict]]:
    out = [(uid, res) for uid, res in units.items() if res["bench"] == bench and "fault" not in res]
    return sorted(out, key=lambda kv: (kv[1]["point"]["corner"], kv[1]["point"]["temp_c"], kv[1]["point"]["vdd"]))


fleet_summary = batch.fleet_summary


def grid_lines(fleets: dict[str, dict], units: dict[str, dict]) -> list[str]:
    """Status of the fleet grid per phase, and of the local debug points, kept apart."""
    lines = [] if fleets else ["- **Fleet grid**: not submitted for this record. The 45-point grid is pending, not passed."]
    for phase, fleet in fleets.items():
        if fleet.get("status") == "launch failed":
            lines.append(f"- **Fleet grid ({phase})**: launch failed: {fleet.get('error')}; 0 verified fleet units, grid pending.")
            continue
        summary = fleet_summary(fleet)
        if summary is None:
            lines.append(f"- **Fleet grid ({phase})**: not submitted; pending, not passed")
            continue
        errors = [sh["error"] for sh in summary["shards"] if sh["error"]]
        refused = sum("shared vCPU budget exceeded" in e or "batch_no_capacity" in e for e in errors)
        jobs = ", ".join(str(sh["job_id"]) for sh in summary["shards"])
        lines.append(f"- **Fleet grid ({phase})**: {summary['status']}: {summary['submitted']} submitted / {summary['passed']} passed / "
                     f"{summary['errored']} errored / {summary['timed_out']} timed out; {len(errors)} of {len(summary['shards'])} shards "
                     f"reported an error, {refused} of them the fleet's capacity; jobs {jobs}")
    local = sum(res["status"].startswith("local") for res in units.values())
    lines.append(f"- **Units tabulated below**: {len(units)}, of which {local} are single local debug points")
    return lines


def amplitude_misses(row: str, samples: list[dict], low: float, high: float, label: str) -> list[tuple[str, str, str, str, str]]:
    """Report the individual offending holds and pulses, including their size."""
    rows = []
    for sample in samples:
        value = abs(sample["v"])
        if not low <= value <= high:
            under = value < low
            size = low - value if under else value - high
            rows.append((row, f"{label} at {e(sample['t'])} ns", f"{value:.6g} V",
                         f"{low:g}-{high:g} V", f"{1e3 * size:.3g} mV {'under' if under else 'over'}"))
    return rows


def misses(res: dict) -> list[tuple[str, str, str, str, str]]:
    """(row, what, measured, bound, size) for every miss of one graded unit."""
    out = []
    if not res.get("graded"):
        return out
    tolerance = tw.LimitsTrim.load().tolerance
    if "trim" in res:
        for mode, v in res["trim"].items():
            if not v["monotonic"]:
                m = res["measurements"]
                for polarity in ("pos", "neg"):
                    for code in range(1, 64):
                        previous, current = (abs(m[f"c{mode}_{c}_{polarity}"]) for c in (code - 1, code))
                        if current < previous - tolerance:
                            out.append((f"row 10 mode {mode}", f"{polarity} code {code} monotonicity", f"{current:.6g} V after {previous:.6g} V", "monotonic", f"{1e3*(previous-current):.3g} mV decrease"))
            for what, frac, bound in (("range below nominal", v["range_low_frac"], 0.4), ("range above nominal", v["range_high_frac"], 0.4)):
                if frac < bound:
                    out.append((f"row 10 mode {mode}", what, f"{100 * frac:.1f} %", f">= {100 * bound:g} %", f"{100 * (bound - frac):.1f} % short"))
            if v["largest_step_frac"] > 0.016:
                out.append((f"row 10 mode {mode}", "largest step", f"{100 * v['largest_step_frac']:.2f} %", "<= 1.6 %", f"{100 * (v['largest_step_frac'] - 0.016):.2f} % over"))
    if "row9" in res:
        r9, r11, r12 = res["row9"], res["row11"], res["row12"]
        if not r9["passed"]:
            details = amplitude_misses("row 9", r9["holds"], 0.95, 1.05, "hold")
            out.extend(details or [("row 9", "peak/trace", "unmeasured or incomplete", "both polarities", "see failures")])
        if not r11["passed"]:
            value = r11["symmetry_pct"]
            d = abs(value - 100) - 2 if value is not None else None
            out.append(("row 11", "symmetry", f"{fmt(value)} %", "98-102 %", f"{d:.2f} % beyond" if d is not None and d > 0 else "see failures"))
        if not r12["passed"]:
            details = []
            for edge in r12["edges"]:
                duration = edge["duration"]
                if not 3e-9 <= duration <= 5e-9:
                    under = duration < 3e-9
                    size = 3e-9 - duration if under else duration - 5e-9
                    direction = "rise" if edge["rising"] else "fall"
                    details.append(("row 12", f"{direction} at {e(edge['t'])} ns", f"{e(duration)} ns", "3-5 ns",
                                    f"{e(size)} ns {'under' if under else 'over'}"))
            mismatch = r12["mismatch"]
            if mismatch is not None and mismatch > 0.5e-9:
                details.append(("row 12", "edge mismatch", f"{e(mismatch)} ns", "<= 0.5 ns", f"{e(mismatch-0.5e-9)} ns over"))
            out.extend(details or [("row 12", "trace", "incomplete", "3-5 ns and mismatch <= 0.5 ns", "see failures")])
    if "row14" in res and not res["row14"]["passed"]:
        r14 = res["row14"]
        details = amplitude_misses("row 14", r14["halfbit_samples"], 2.2, 2.8, "half-bit")
        details += amplitude_misses("row 14", r14["pulse_samples"], 2.2, 2.8, "link pulse")
        out.extend(details)
        if r14["n_pulses"] != 1 or r14["n_halfbits"] != 64 or not details:
            out.append(("row 14", "pulse/trace", "unmeasured or incomplete", "data and NLP", "see failures"))
    return out


def control_lines(units: dict[str, dict]) -> list[str]:
    """One line per faulted unit: the check it plants its fault under, the
    baseline's verdict on it and the faulted unit's."""
    out = []
    for uid, res in units.items():
        fault = res.get("fault")
        if not fault:
            continue
        base_res = units.get(res["baseline"], {})
        if fault == "p_current_0.95":
            what, check, key = "every 100-mode p sink at 0.95x its current", "row 11 (symmetry 98-102 %)", "row11"
        else:
            what, check, key = "100-mode trim bit 5 held at 1", "row 10 monotonicity alone", "trim"
        if key not in res or key not in base_res:
            out.append(f"| {uid} | {what} | {check} | {res['status']} | {res['status']} | not graded (baseline {base_res.get('status', 'missing')}) |")
            continue
        if key == "trim":
            # Graded on monotonicity alone: a whole-row verdict could not
            # attribute a range failure to the fault.
            b, r = base_res[key]["100"], res[key]["100"]
            base_ok, fault_ok = b["monotonic"], r["monotonic"]
            btext = f"{'pass' if b['passed'] else 'FAIL'}, range {100 * b['range_low_frac']:.1f} % / {100 * b['range_high_frac']:.1f} %, monotonic {'yes' if b['monotonic'] else 'no'}"
            rtext = f"{'FAIL' if not r['passed'] else 'pass'}, range {100 * r['range_low_frac']:.1f} % / {100 * r['range_high_frac']:.1f} %, monotonic {'yes' if r['monotonic'] else 'NO'}"
        else:
            b, r = base_res[key], res[key]
            btext = f"{'pass' if b['passed'] else 'FAIL'}, {fmt(b['symmetry_pct'])} %"
            rtext = f"{'FAIL' if not r['passed'] else 'pass'}, {fmt(r['symmetry_pct'])} %"
            base_ok, fault_ok = b["passed"], r["passed"]
        shown = "yes" if base_ok and not fault_ok else ("NO: the baseline does not pass" if not base_ok else "NO: the fault is not caught")
        out.append(f"| {uid} | {what} | {check} | {btext} | {rtext} | {shown}: {'; '.join(r['failures'][:2]) or 'none'} |")
    return out


def report_mod_git() -> dict:
    return report.git_provenance(REPO)


def diagnosis_lines(units: dict[str, dict]) -> list[str]:
    lines = [
        "", "## Pre-driver mirror and clamp (issue #132)", "",
        "Historical diagnosis: the pre-resize driver at ss / 125 C / 2.97 V had 0.51 V of MPcs VSD against 1.14 V of vdsat. "
        "See record 20261228-024313-44597cc for the original resize and its measured comparison with the earlier DUT. "
        "The following table is recomputed from each complete traffic unit of the present DUT at the first hold of pon in its active mode.", "",
        "| bench | corner | T | VDD | bias | reference VGS | clamp | clamp - reference | MPcs VSD at hold | VSD - vdsat | MPcs current | of MNsr's | sink mA per physical device |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for bench in ("mlt3", "mlt3_real", "10baset", "10baset_real"):
        for uid, res in sorted_units(units, bench):
            m, pt = res["measurements"], res["point"]
            g = lambda k: m.get(f"pdp_{k}")  # noqa: E731
            if not res.get("graded") or g("iref") is None:
                continue
            ratio = "n/a" if not g("i_mnsr") else f"{100 * g('i_pcs') / g('i_mnsr'):.1f} %"
            per_unit = "n/a" if not g("i_off") else f"{1e3 * g('i_off') / (OFFSET_UNITS if base(bench) == 'mlt3' else 2 * OFFSET_UNITS):.3f}"
            lines.append(f"| {bench} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {fmt(g('iref'))} V | {fmt(g('g'))} V | {1e3 * (g('g') - g('iref')):+.1f} mV | "
                         f"{fmt(pt['vdd'] - g('ps'))} V | {fmt(g('pcs_margin'))} V | {fmt(1e3 * g('i_pcs'))} mA | {ratio} | {per_unit} |")
    return lines


def switch_times(startup: float) -> tuple[list[float], list[float]]:
    """The stimulus transitions in ns, including the bias startup delay."""
    return pattern_switch_times(T_PATTERN + startup)


def match_edges(edges: list[dict], startup: float) -> tuple[list[dict], list[dict], list[str]]:
    """One-to-one match of the graded MDI edges to the stimulus transitions:
    each edge belongs to the latest transition at or before it (0.6 ns grace),
    within one 8 ns UI.  Returns the sink-on edges, the sink-off edges and a
    description of every edge or transition left unmatched."""
    on, off = switch_times(startup)
    events = sorted([(t, "on") for t in on] + [(t, "off") for t in off])
    found: dict[float, tuple[str, dict]] = {}
    unmatched = []
    for edge in edges:
        when = edge["t"] * 1e9
        last = max((ev for ev in events if ev[0] - 0.6 <= when), default=None)
        if last is None or when - last[0] >= UI or last[0] in found:
            unmatched.append(f"edge at {when:.3f} ns")
        else:
            found[last[0]] = (last[1], edge)
    unmatched += [f"sink-{kind} at {t:g} ns" for t, kind in events if t not in found]
    return ([v for k, v in found.values() if k == "on"], [v for k, v in found.values() if k == "off"], unmatched)


def mdi_on_off(res: dict, startup: float) -> tuple[str, str, list[str]]:
    """Mean duration (ns, count in brackets) of the MDI edges that switch a sink on and off."""
    ons, offs, unmatched = match_edges(res.get("row12", {}).get("edges", []), startup)
    mean = lambda es: f"{1e9 * sum(x['duration'] for x in es) / len(es):.2f} ({len(es)})" if es else "n/a"  # noqa: E731
    return mean(ons), mean(offs), unmatched


def gate_path_cells(measurements: dict, direction: str, code: int) -> list[str]:
    """p-side gate crossing times and successive node lags in ns."""
    prefix = f"drv_{direction}_p_"
    levels = ("lo", "hi") if direction == "on" else ("hi", "lo")

    def crossings(node: str, upstream: str | None = None) -> str:
        values = []
        for level in levels:
            end = measurements.get(f"{prefix}{node}_{level}")
            start = measurements.get(f"{prefix}{upstream}_{level}") if upstream else 0.0
            if start is None or end is None or min(start, end) < 0:
                values.append("n/a")
            else:
                values.append(f"{1e9 * (end - start):.2f}")
        return " / ".join(values)

    return [crossings("gp"), crossings("g100", "gp"), crossings("gb", "g100") if code else "n/a"]


def drive_lines(units: dict[str, dict]) -> list[str]:
    """Row 12 edge counts and gate-drive measurements from each graded MLT-3 unit."""
    head = "| bench | corner | T | VDD | bias |"
    on_rows = [head + " code | MDI on (ns) | MDI off (ns) | pull-up peak (mA) | pull-down peak (mA) | vgp at 0.5 / 1.0 V (ns) | vgp100 lag 0.5 / 1.0 V (ns) | bank gate lag 0.5 / 1.0 V (ns) |",
               "|---" * 13 + "|"]
    off_rows = [head + " vgp at 1.0 / 0.5 V (ns) | vgp100 lag 1.0 / 0.5 V (ns) | bank gate lag 1.0 / 0.5 V (ns) |",
                "|---" * 8 + "|"]
    unmatched_all = []
    count = 0
    for bench in ("mlt3", "mlt3_real"):
        for uid, res in sorted_units(units, bench):
            if not res.get("graded"):
                continue
            count += 1
            m, pt, code = res["measurements"], res["point"], res["code"]
            on, off, unmatched = mdi_on_off(res, STARTUP_NS[res["bias"]])
            unmatched_all.extend(f"{uid}: {event}" for event in unmatched)
            row = f"| {bench} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} |"
            peaks = [f"{1e3 * m[key]:.2f}" if key in m else "n/a" for key in ("drv_on_p_i", "drv_off_p_i")]
            on_cells = [str(code), on, off, *peaks, *gate_path_cells(m, "on", code)]
            on_rows.append(row + " " + " | ".join(on_cells) + " |")
            off_rows.append(row + " " + " | ".join(gate_path_cells(m, "off", code)) + " |")

    return ["", "## Row 12 attribution by gate-drive transition", "",
            "The MDI columns give the mean edge duration in ns and the number of edges in parentheses. "
            "The current columns give the p-side pull-up and pull-down peaks at the first turn-on and turn-off. "
            "The node columns time the first turn-on from the 1.4 V pon crossing. Each lag is relative to the preceding node at the same threshold. "
            "A missing crossing or an unselected bank at code 0 is marked n/a.", "",
            *on_rows, "",
            f"Graded MLT-3 units: {count}. Expected transitions per unit: 12 sink-on and 11 sink-off. "
            + "Unmatched edges or transitions: " + ("; ".join(unmatched_all) or "none") + ".", "",
            "At the first p-side turn-off, the same nodes fall through 1.0 V and 0.5 V.", "",
            *off_rows]


def codes_text(codes: dict | None) -> str:
    """The provisioned codes line of the record."""
    codes = codes or {}
    parts = [f"{bias}: " + ", ".join(f"{corner} {v['100']}/{v['10']}" for corner, v in sorted(table.items()))
             for bias, table in codes.items() if table]
    return ("per bias and process corner (100 / 10 mode), provisioned at 27 C / 3.30 V by `codes` and held (" + "; ".join(parts) + ")"
            if parts else "no qualified code pair yet (nominal-code diagnostics are labelled)")


def violation_metrics(res: dict) -> dict[str, tuple[float, float, str]]:
    """Comparable historical summary measurements and their distance outside
    the bound. Peak means are labelled because older JSON retained only
    some of the actual hold samples."""
    result = {}
    for row, low, high in (("row9", 0.95, 1.05), ("row14", 2.2, 2.8)):
        for pol in ("peak_pos", "peak_neg"):
            value = res.get(row, {}).get(pol)
            if value is not None:
                result[f"{row} {pol} mean"] = (value, max(0, low-value, value-high), "V")
    edges = res.get("row12", {})
    for name, value, low, high in (
        ("rise min", edges.get("rise_min"), 3e-9, 5e-9),
        ("fall min", edges.get("fall_min"), 3e-9, 5e-9),
        ("rise max", edges.get("rise_max"), 3e-9, 5e-9),
        ("fall max", edges.get("fall_max"), 3e-9, 5e-9),
        ("mismatch", edges.get("mismatch"), 0, 0.5e-9),
    ):
        if value is not None:
            result[f"row12 {name}"] = (1e9*value, 1e9*max(0, low-value, value-high), "ns")
    for mode, grade in res.get("trim", {}).items():
        for name, low, high in (("range_low_frac", 0.4, math.inf), ("range_high_frac", 0.4, math.inf),
                                ("largest_step_frac", 0, 0.016)):
            value = grade[name]
            result[f"row10 {mode} {name}"] = (100*value, 100*max(0, low-value, value-high), "%")
    return result


def comparison_lines(units: dict[str, dict]) -> list[str]:
    lines = ["", "## Worsened measured misses versus prior records", "",
             "Historical summaries use their own DUT and timing/code choices. Comparison is restricted to matched units with complete present measurements; older peak means do not measure worst holds.", "",
             "| prior record | unit | metric | old | new | increase in miss |", "|---|---|---|---|---|---|"]
    for record in ("20261224-140729-42e7d63", "20261224-141917-96a7ae2", "20261228-024313-44597cc", "20261228-064555-67f11b7"):
        previous = read_json(RECORDS / f"{record}.json").get("units", {})
        for uid, res in sorted(units.items()):
            if not eligible(res) or uid not in previous:
                continue
            old = violation_metrics(previous[uid])
            for metric, (new_value, new_miss, unit) in violation_metrics(res).items():
                if metric not in old:
                    continue
                old_value, old_miss, _ = old[metric]
                if new_miss > old_miss + 1e-6:
                    lines.append(f"| {record} | {uid} | {metric} | {fmt(old_value)} {unit} | {fmt(new_value)} {unit} | {fmt(new_miss-old_miss)} {unit} |")
    if len(lines) == 7:
        lines.append("| -- | -- | no matched worsening | -- | -- | -- |")
    return lines


def write_record(fleets: dict[str, dict], units: dict[str, dict], codes: dict | None, note: str | None = None) -> Path:
    codes = codes or {}
    git = report_mod_git()
    when = dt.datetime.now(dt.timezone.utc)
    record_id = report.format_record_id(git["short"], when)
    sha = lambda p: sha256_file(REPO / p)[:16]  # noqa: E731
    lines = [f"# TX line driver -- schematic evidence ({record_id})", "",
             *([f"- **Note**: {note}"] if note else []),
             *grid_lines(fleets, units),
             "- **Evidence class**: schematic (pre-layout) -- scores no spec row (spec section 2.3); the spec and the limits are `proposed`",
             f"- **DUT**: design/netlist/tx_line_driver.spice (klt netlist --block export of design/tx_line_driver.sch), sha256 {sha('design/netlist/tx_line_driver.spice')}",
             f"- **Bias**: IDEAL reference currents ({I_REF100} into iref100, {I_REF10} into iref10, one live per mode; gen_benches.py) in `trim`, `mlt3`, `10baset`; REAL (design/netlist/bias_gen.spice sha256 {sha('design/netlist/bias_gen.spice')} on the pinned bandgap design/netlist/bandgap_top.inc.spice sha256 {sha('design/netlist/bandgap_top.inc.spice')}, bandgap code 32; sim/bias-gen/gen_benches.py) in the `*_real` twins",
             f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
             f"- **Reference trim** (rtrim per process case in the real-bias decks, 0 = reset): {reference_text(units)}",
             f"- **Trim codes**: {codes_text(codes)}",
             f"- **Provisioning guard band**: {GUARD_FRAC:g} of each half-window (rows 9 and 14) reserved for drift",
             ]
    lines += diagnosis_lines(units)
    # ---- row 10 ---------------------------------------------------------------------------
    lines += ["", "## Row 10 -- trim sweep (all 64 codes, both modes, into the section 4.2 load), ideal against real bias", "",
              "Per point and mode: monotonic, range below / above nominal, largest step, the code provisioned at 27 C / 3.30 V for the corner, the code this point's own sweep would choose (extra information: it does not score rows 9 or 14), and the verdict.  Real-bias TX waits 5 us at startup plus 2 us after the trim mode switch; its active reference must be within 1% of the late current before enable.", "",
              "| corner | T | VDD | mode | ideal: monotonic | range below / above | largest step | code 27 C / 3.30 V | code here | verdict | real: monotonic | range below / above | largest step | code 27 C / 3.30 V | code here | verdict |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    real = {uid: res for uid, res in units.items() if res["bench"] == "trim_real"}
    for uid, res in sorted_units(units, "trim"):
        pt = res["point"]
        twin = real.get(uid.replace("trim_", "trim_real_", 1), {})
        for mode in ("100", "10"):
            v = res.get("trim", {}).get(mode)
            w = twin.get("trim", {}).get(mode)
            cell = lambda x, here: "-- | -- | -- | -- | -- | --" if x is None else (f"{'yes' if x['monotonic'] else 'NO'} | {100 * x['range_low_frac']:.1f} % / {100 * x['range_high_frac']:.1f} % | {100 * x['largest_step_frac']:.2f} % | {'--' if here is None else here} | {'--' if x['code'] is None else x['code']} | {'pass' if x['passed'] else 'FAIL'}")  # noqa: E731
            held = codes.get("ideal", {}).get(pt["corner"], {}).get(mode)
            held_real = codes.get("real", {}).get(pt["corner"], {}).get(mode) if eligible(twin) else None
            diagnostic = " (diagnostic)" if w and not eligible(twin) else ""
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode} | {cell(v, held)} | {cell(w, held_real)}{diagnostic} |")
    # ---- rows 9, 11, 12 -------------------------------------------------------------------
    lines += ["", "## Rows 9, 11, 12 -- 100BASE-TX MLT-3 traffic at the held code, 45 points, ideal against real bias", "",
              "A qualified code is the corner's 27 C / 3.30 V code of the same bias. Debug-only codes are labelled in the table.", "",
              "| corner | T | VDD | bias | code | +1 peak | -1 peak | sym | rise min/max | fall min/max | mismatch | first emission | row 9 | row 11 | row 12 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for bench in ("mlt3", "mlt3_real"):
        for uid, res in sorted_units(units, bench):
            if "row9" not in res:
                continue
            pt, r9, r11, r12, fe = res["point"], res["row9"], res["row11"], res["row12"], res["first_emission"]
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {res['code']} {'(debug)' if not eligible(res) else ''} | {fmt(r9['peak_pos'])} | {fmt(r9['peak_neg'])} | "
                         f"{fmt(r11['symmetry_pct'])} % | {e(r12['rise_min'])} / {e(r12['rise_max'])} ns | {e(r12['fall_min'])} / {e(r12['fall_max'])} ns | "
                         f"{e(r12['mismatch'])} ns | {'n/a' if fe is None else fmt(fe['peak']) + ' V' + ('' if fe['in_window'] else ' OUT')} | "
                         f"{'pass' if r9['passed'] else 'FAIL'} | {'pass' if r11['passed'] else 'FAIL'} | {'pass' if r12['passed'] else 'FAIL'} |")
    # ---- row 14 ---------------------------------------------------------------------------
    lines += ["", "## Row 14 -- 10BASE-TX Manchester data and NLP at the held code, 45 points, ideal against real bias", "",
              "A link pulse is one excursion from idle back to idle, sampled 50 ns into it; data half-bits are sampled 25 ns into each and are never pulses (grader of this record).", "",
              "| corner | T | VDD | bias | code | + half-bits | - half-bits | half-bits | NLP sample | first emission | row 14 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for bench in ("10baset", "10baset_real"):
        for uid, res in sorted_units(units, bench):
            if "row14" not in res:
                continue
            pt, r14, fe = res["point"], res["row14"], res["first_emission"]
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {res['code']} {'(debug)' if not eligible(res) else ''} | {fmt(r14['peak_pos'])} | {fmt(r14['peak_neg'])} | "
                         f"{r14['n_halfbits']} | {r14['pulse']} | "
                         f"{'n/a' if fe is None else fmt(fe['peak']) + ' V' + ('' if fe['in_window'] else ' OUT')} | {'pass' if r14['passed'] else 'FAIL'} |")
    lines += ["", "## Reference readiness (real bias)", "",
              "| unit | mode | pre-enable min / max (mA) | late (mA) | maximum relative error |",
              "|---|---|---|---|---|"]
    for uid, res in sorted(units.items()):
        if not res.get("graded") or res["bias"] != "real":
            continue
        m = res["measurements"]
        for mode in ("100", "10"):
            prefix = f"ready{mode}"
            if f"{prefix}_late" in m:
                lines.append(f"| {uid} | {mode} | {1e3*m[prefix+'_min']:.5g} / {1e3*m[prefix+'_max']:.5g} | {1e3*m[prefix+'_late']:.5g} | {100*max(m[prefix+'_min_error'],m[prefix+'_max_error']):.3g} % |")
    lines += attribution_lines(units)
    lines += drive_lines(units)
    lines += row26_lines(units)
    lines += code_attribution_lines(units, codes)
    lines += comparison_lines(units)
    # ---- disabled -------------------------------------------------------------------------
    dis = [(res["bias"], max(abs(res["measurements"].get("mdi_dis_pos", 0)), abs(res["measurements"].get("mdi_dis_neg", 0))))
           for res in units.values() if "mdi_dis_pos" in res["measurements"]]
    lines += ["", "## TX disabled (en low, before the first emission)", "",
              "Bound: |MDI| <= 10 mV. Reason: 30x below the 300 mV excursion the 10BASE-T receiver rejects (row 19) and far under the 0.20 Vpp signal-detect de-assert threshold (row 18), so a disabled driver cannot be taken for a link. "
              + (f"Measured maximum {1e3 * max(d for _, d in dis):.3g} mV over {len(dis)} units." if dis else "Not measured."), ""]
    # ---- controls -------------------------------------------------------------------------
    lines += ["", "## Negative controls (ideal bias, one fault planted at tt / 27 C / 3.30 V)", "",
              "Each faulted unit is graded beside the unfaulted unit of the same bench and point, its baseline. A control counts when the baseline passes the check and the faulted unit fails it.", "",
              "| control | fault | check | baseline | faulted | failure |", "|---|---|---|---|---|---|"]
    lines += control_lines(units)
    # ---- misses and failures ---------------------------------------------------------------
    miss_lines = []
    for uid, res in sorted(units.items()):
        for row, what, measured, bound, size in misses(res):
            miss_lines.append(f"| {row} | {uid} | {what} | {measured} | {bound} | {size} |")
    per_bench = {bench: sum(eligible(r) and r["status"] == "pass" for _, r in sorted_units(units, bench)) for bench in BENCHES}
    local_counts = {bench: sum(eligible(r) and r["status"].startswith("local") for _, r in sorted_units(units, bench)) for bench in BENCHES}
    lines += ["", "## Misses on rows 9-12 and 14, with their size", "",
              ("No measured misses." if not miss_lines else "| row | unit | check | measured | bound | size |\n|---|---|---|---|---|---|\n" + "\n".join(miss_lines)), "",
              "Complete qualified fleet points, of 45: " + ", ".join(f"{b} {n}" for b, n in per_bench.items()),
              "Complete qualified local diagnostic points: " + ", ".join(f"{b} {n}" for b, n in local_counts.items()),
              "" if all(n == 45 for n in per_bench.values()) else "**INCOMPLETE: the full fleet grid is pending. No spec row is scored from a partial grid.**", ""]
    fails = []
    for uid, res in units.items():
        if "ungraded" in res:
            fails.append(f"- {uid}: {res['ungraded']} ({res['status']})")
        if res.get("code_issue"):
            fails.append(f"- {uid}: {res['code_issue']}")
        if res.get("reference_issue"):
            fails.append(f"- {uid}: diagnostic reference code: {res['reference_issue']}")
        for row in ("row9", "row11", "row12", "row14"):
            if row in res and not res[row]["passed"]:
                fails.append(f"- {uid}: {row}: " + "; ".join(res[row]["failures"]))
        if "trim" in res:
            for mode, v in res["trim"].items():
                if not v["passed"]:
                    fails.append(f"- {uid}: row 10 mode {mode}: " + "; ".join(v["failures"][:3]))
    missing = [uid for uid, res in units.items() if not res["measurements"]]
    lines += ["## Failures", ""] + (fails or ["None."])
    if missing:
        lines += ["", "Units with no measurements (each with its status in the JSON beside this record): " + ", ".join(missing)]
    lines += ["", "## Still missing for each row", "",
              "- Rows 9, 10, 14: the extra 36 M81 points (res_ff, res_ss, mimcap_ff, mimcap_ss -- they matter once the bias generator's resistors exist), 200-draw mismatch Monte Carlo at every point, the section 4.2-4.3 load and transformer tolerance endpoints, and any extracted netlist. The real bias here is the generator and bandgap at the MOS corners with nominal resistors.",
              "- Row 11: mismatch Monte Carlo (the sink and reference units are drawn from the same corner here).",
              "- Row 12: the gate-drive path is tabulated above (issue #144); the measured misses, including changes versus previous driver sizes, remain open where listed.",
              "- Row 13 (jitter), row 15 (10BASE-TX edge and jitter screening), row 16, row 23 and row 27: no bench in this record.",
              "- Row 26: fault and power-sequencing cases of section 6.6 (open, shorted, +/-20 % line-side load; reset and power-up ordering) -- normal traffic and the trim sweep only here -- and the bit cells are probed for bit 5 of each mode's p side, not all 24.",
              "- FLP: not scored (an NLP is); the Clause 14 waveform mask and fixture are not modelled.",
              "- The bias generator's own spread over the resistor and MIM corners (M81), its start-up and its supply rejection: out of this record's grid (sim/bias-gen/records).",
              ""]
    RECORDS.mkdir(parents=True, exist_ok=True)
    md = RECORDS / f"{record_id}.md"
    js = RECORDS / f"{record_id}.json"
    if md.exists() or js.exists():
        raise FileExistsError(f"record {record_id} already exists; retry collection in a new second")
    md.write_text("\n".join(lines))
    js.write_text(json.dumps({"record_id": record_id, "git": git, "note": note, "guard_frac": GUARD_FRAC, "codes": codes,
                              "dut_sha256": sha256_file(REPO / "design/netlist/tx_line_driver.spice"),
                              "fleets": {p: {"status": f.get("status"), "error": f.get("error"), "remote": (f.get("environment") or {}).get("remote"),
                                             "summary": fleet_summary(f)} for p, f in fleets.items()},
                              "fleet_coverage": per_bench, "local_coverage": local_counts, "units": units}, indent=1, default=str, allow_nan=False) + "\n")
    return md


def mean_step(measurements: dict, mode: str, nominal: float) -> float:
    """Mean signed increase of the two polarity magnitudes per code."""
    return sum(abs(measurements[f"c{mode}_63_{pol}"]) - abs(measurements[f"c{mode}_0_{pol}"])
               for pol in ("pos", "neg")) / (2 * 63 * nominal)


def eligible(res: dict) -> bool:
    """A completed normal unit with a qualified code for traffic."""
    return (res.get("graded", False) and "fault" not in res
            and (res.get("bias") != "real" or bool(res.get("reference_pdk_stamp")))
            and (is_trim(res["bench"]) or res.get("provisioned", False)))


def attribution_lines(units: dict[str, dict]) -> list[str]:
    """Use equal-code trim data for decomposition and individual traffic
    verdicts for held-code yield. The latter includes trim compensation."""
    lines = ["", "## Bias contribution at the same trim code", "",
             "Compare mean polarity magnitudes at code 32 in both sweeps. At a matched PVT point their quotient estimates the real generator's amplitude contribution with the same ladder selection. Spread is max/min minus one over measured points.", ""]
    for mode, nom in (("100", 1.0), ("10", 2.5)):
        lines += [f"### {mode} mode", "", "| corner | T | VDD | code | ideal V | real V | real / ideal |", "|---|---|---|---|---|---|---|"]
        ideal_amps, real_amps, ratios = [], [], []
        for uid, res in sorted_units(units, "trim"):
            twin = units.get(uid.replace("trim_", "trim_real_", 1), {})
            if not eligible(res) or not eligible(twin):
                continue
            def amplitude(r):
                return sum(abs(r["measurements"][f"c{mode}_32_{pol}"]) for pol in ("pos", "neg")) / 2
            a, b = amplitude(res), amplitude(twin)
            pt = res["point"]
            ideal_amps.append(a)
            real_amps.append(b)
            if a > 0:
                ratios.append(b / a)
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | 32 | {fmt(a)} | {fmt(b)} | {fmt(b/a) if a else 'n/a'} |")
        def spread(values):
            return f"{100*(max(values)/min(values)-1):.2f} %" if len(values) > 1 and min(values) > 0 else "n/a"
        lines += ["", f"Matched points: {len(ideal_amps)} of 45. Ideal spread {spread(ideal_amps)}; real spread {spread(real_amps)}; quotient spread {spread(ratios)}.", ""]
    lines += ["### The ladder's actual mean step per code", "",
              "| mode | bias | complete points | mean step, min | max | spread |", "|---|---|---|---|---|---|"]
    for bench in ("trim", "trim_real"):
        for mode, nom in (("100", 1.0), ("10", 2.5)):
            steps = [(mean_step(res["measurements"], mode, nom), uid) for uid, res in sorted_units(units, bench) if eligible(res)]
            if steps:
                lo, hi = min(steps), max(steps)
                ratio = f"{100 * (hi[0] / lo[0] - 1):.1f} %" if lo[0] > 0 else "n/a"
                lines.append(f"| {mode} | {bias_of(bench)} | {len(steps)} | {100*lo[0]:.2f} % ({lo[1]}) | {100*hi[0]:.2f} % ({hi[1]}) | {ratio} |")
            else:
                lines.append(f"| {mode} | {bias_of(bench)} | 0 | -- | -- | -- |")
    lines += ["", "### Held-code verdicts (including trim compensation)", "",
              "| bench | eligible units | pass | fail |", "|---|---|---|---|"]
    for bench in ("mlt3", "mlt3_real", "10baset", "10baset_real"):
        row = "row9" if base(bench) == "mlt3" else "row14"
        results = [r[row] for _, r in sorted_units(units, bench) if eligible(r) and row in r]
        passed = sum(r["passed"] for r in results)
        lines.append(f"| {bench} | {len(results)} | {passed} | {len(results)-passed} |")
    return lines


def row26_lines(units: dict[str, dict]) -> list[str]:
    """Render only complete terminal sets and use the manifest verdicts."""
    lines = ["", "## Row 26 -- signed terminal voltages (DR-0001 D10)", "",
             "Thin oxide gate and drain ceiling 3.63 V; thick oxide gate ceiling 6.0 V and drain screen 6.6 V. Junctions use explicit device polarity against bulk, including both source and drain extrema. The output compliance estimate uses VDS min minus (VGS max minus VTH), with VTH = 0.70 V; it is a screening estimate.", "",
             "| unit | device | VGS max/min | VGD max/min | VGB max/min | VDS max/min | VDB max/min | VSB max/min | compliance | limits |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    compliance = []
    ext = {}
    terminal_kinds = ("vgs", "vgd", "vgb", "vds", "vdb", "vsb")
    for uid, res in sorted(units.items()):
        if not res.get("graded") or "fault" in res or "row26" not in res:
            continue
        m, failures = res["measurements"], res["row26"]["failures"]
        modes = ("100", "10") if is_trim(res["bench"]) else (("100",) if base(res["bench"]) == "mlt3" else ("10",))
        for mode in modes:
            for pol in ("p", "n"):
                fields = {k: [f"{k}{mode}{pol}_{e}" for e in ("max", "min")] for k in terminal_kinds}
                names = [n for pair in fields.values() for n in pair]
                if not all(n in m for n in names):
                    lines.append(f"| {uid} | {mode} {pol} sink | -- | -- | -- | -- | -- | -- | -- | incomplete |")
                    continue
                values = [" / ".join(fmt(m[n]) for n in fields[k]) for k in terminal_kinds]
                margin = m[f"vds{mode}{pol}_min"] - (m[f"vgs{mode}{pol}_max"] - NFET06_VTH0)
                compliance.append((res["point"]["vdd"], margin, uid, f"{mode} {pol}"))
                lines.append(f"| {uid} | {mode} {pol} sink | " + " | ".join(values) + f" | {fmt(margin)} V | " + ("FAIL" if set(names) & failures.keys()
                             or any(re.fullmatch(rf"vgd(?:100|10)_{mode}{pol}_c\d+", n) for n in failures) else "within limits") + " |")
        for name, value in m.items():
            if is_terminal(name) and re.search(r"_v(?:gs|gd|gb|ds|db|sb)_(max|min)$", name):
                if name not in ext or (name.endswith("_max") and value > ext[name][0]) or (name.endswith("_min") and value < ext[name][0]):
                    ext[name] = (value, uid)
    if compliance:
        lines += ["", "Smallest screened compliance at each measured rail:", ""]
        for vdd in sorted({c[0] for c in compliance}):
            group = [c for c in compliance if c[0] == vdd]
            worst = min(group, key=lambda c: c[1])
            lines.append(f"- {vdd:g} V: {fmt(worst[1])} V ({worst[3]}, {worst[2]}); {sum(c[1]<0 for c in group)} of {len(group)} below zero.")
    lines += ["", "### Pre-driver, mode switches, mirrors and representative bit cells", "",
              "Signed extrema across complete traffic and trim units, with verdicts from the same generated manifest bounds. Wider grid and any unprobed devices remain pending.", "",
              "| device | VGS max/min | VGD max/min | VGB max/min | VDS max/min | VDB max/min | VSB max/min | limits |",
              "|---|---|---|---|---|---|---|---|"]
    all_failures = {name for r in units.values() if r.get("graded") and "fault" not in r for name in r.get("row26", {}).get("failures", {})}
    tags = sorted({name.rsplit("_", 2)[0] for name in ext})
    for tag in tags:
        fields = {k: [f"{tag}_{k}_{e}" for e in ("max", "min")] for k in terminal_kinds}
        names = [n for pair in fields.values() for n in pair]
        if not all(n in ext for n in names):
            lines.append(f"| {tag} | -- | -- | -- | -- | -- | -- | incomplete |")
            continue
        values = [" / ".join(fmt(ext[n][0]) for n in fields[k]) for k in terminal_kinds]
        bad = sorted(set(names) & all_failures)
        lines.append(f"| {tag} | " + " | ".join(values) + " | " + (", ".join(bad) if bad else "within limits") + " |")
    if not tags:
        lines += ["", "No complete device terminal set was measured."]
    lines += ["", "Per-unit terminal verdicts and other manifest check failures:", "",
              "| unit | result | failed measurement | value | lower | upper |", "|---|---|---|---|---|---|"]
    for uid, r in sorted(units.items()):
        if not r.get("graded") or "fault" in r or "row26" not in r:
            continue
        if not r["check_failures"]:
            lines.append(f"| {uid} | within recorded limits | -- | -- | -- | -- |")
        for name, failure in sorted(r["check_failures"].items()):
            lines.append(f"| {uid} | FAIL | {name} | {fmt(failure['value'])} | {fmt(failure['min'])} | {fmt(failure['max'])} |")
    return lines


def worst_vgd(res: dict, mode: str, code: int) -> float | None:
    """The most negative signed VGD over the four output sinks at ``code``
    of the ``mode`` sweep; None unless every sink was probed."""
    m = res.get("measurements", {})
    values = [m.get(f"vgd{mode}_{tag}_c{code}") for tag in SINK_TAGS]
    return min(values) if all(v is not None for v in values) else None


def first_code_under(res: dict, mode: str, ceiling: float) -> int | None:
    """The lowest code of the ``mode`` sweep at which any sink's VGD passes
    the gate ceiling, None when none does."""
    for code in range(64):
        value = worst_vgd(res, mode, code)
        if value is not None and value < -ceiling:
            return code
    return None


def code_cell(res: dict, mode: str, held: int | None, vdd: float) -> str:
    """Held code, worst VGD at it and at code 63, the first code past the
    ceiling, and the floating end's peak and steady state at code 63."""
    if not res.get("graded") or worst_vgd(res, mode, 0) is None:
        return "-- | -- | -- | -- | -- | --"
    m = res["measurements"]
    at_held = worst_vgd(res, mode, held) if held is not None else None
    mdi = m[f"c{mode}_63_pos"]
    steady = vdd + mdi / 2
    return (f"{'--' if held is None else held} | {'--' if at_held is None else fmt(at_held)} V | {fmt(worst_vgd(res, mode, 63))} V | "
            f"{'none' if (c := first_code_under(res, mode, GATE_CEILING_V)) is None else c} | {fmt(m[f'vpk{mode}_c63'])} V | {fmt(steady)} V")


def code_attribution_lines(units: dict[str, dict], codes: dict) -> list[str]:
    """Attribute a row 26 excursion of the trim sweep to its code (issue
    #142).  The per-code probes give every sink's VGD minimum over each
    code's slot and the pin's peak; the steady-state floating end follows
    DR-0001 D8 (VDD plus half the MDI), so the peak over it is the switching
    overshoot, and the three contributions -- reference current, trim code
    and load swing -- can be read apart."""
    lines = ["", "## Row 26 by trim code -- attribution of the sink VGD excursion (issue #142)", "",
             "From the trim sweep's per-code probes: the signed VGD minimum over every output sink (fixed offset and trim bank) over each code's 200 ns slot (the parked mode's sinks included: their gates sit at vss while the other mode drives the shared pins), and the pin's peak over the slot. "
             "The floating end of the center-tapped primary settles at VDD + |MDI| / 2 (DR-0001 D8: I_pin = 2 |V_MDI| (1/R_back + n^2/R_load), so the rise is I_pin x 12.5 ohm = |V_MDI| / 2); a parked sink's gate is at vss, so its VGD is minus the floating end. "
             "\"Peak at 63\" is the largest floating-end voltage over the slot, \"steady at 63\" the D8 value at the sampled MDI; their difference is the switching overshoot. "
             "\"First code\" is the lowest code at which any sink's VGD passes the 6.0 V gate ceiling. Held code: the corner's 27 C / 3.30 V code of the bias.", "",
             "| corner | T | VDD | mode | ideal: held | VGD at held | VGD at 63 | first code | peak at 63 | steady at 63 | real: held | VGD at held | VGD at 63 | first code | peak at 63 | steady at 63 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    real = {uid: res for uid, res in units.items() if res["bench"] == "trim_real"}
    for uid, res in sorted_units(units, "trim"):
        pt = res["point"]
        twin = real.get(uid.replace("trim_", "trim_real_", 1), {})
        for mode in ("100", "10"):
            held = codes.get("ideal", {}).get(pt["corner"], {}).get(mode)
            held_real = codes.get("real", {}).get(pt["corner"], {}).get(mode) if eligible(twin) else None
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode} | {code_cell(res, mode, held, pt['vdd'])} | {code_cell(twin, mode, held_real, pt['vdd'])} |")
    lines += ["", "### What the codes say", ""]
    for bias, bench in (("ideal", "trim"), ("real", "trim_real")):
        for mode in ("100", "10"):
            swept = [(uid, r) for uid, r in sorted_units(units, bench) if r.get("graded") and worst_vgd(r, mode, 0) is not None]
            if not swept:
                lines.append(f"- {bias}, {mode} mode: no complete per-code sweep.")
                continue
            over = [(uid, c, worst_vgd(r, mode, c)) for uid, r in swept for c in [first_code_under(r, mode, GATE_CEILING_V)] if c is not None]
            worst63 = min((worst_vgd(r, mode, 63), uid) for uid, r in swept)
            held_of = codes.get(bias, {})
            at_held = [(worst_vgd(r, mode, held_of.get(r["point"]["corner"], {}).get(mode)), uid) for uid, r in swept
                       if eligible(r) and held_of.get(r["point"]["corner"], {}).get(mode) is not None]
            held_text = (f"at the held code of each corner the worst VGD is {fmt(min(at_held)[0])} V ({min(at_held)[1]}), "
                         f"{1e3 * abs(GATE_CEILING_V + min(at_held)[0]):.0f} mV {'inside' if min(at_held)[0] >= -GATE_CEILING_V else 'beyond'} the ceiling"
                         if at_held else "no held code")
            over_text = (f"the ceiling is passed at {len(over)} of {len(swept)} points, from code {min(c for _, c, _ in over)} ({', '.join(sorted({u for u, _, _ in over}))}); "
                         f"at those first codes the worst VGD is {fmt(min(v for _, _, v in over))} V; " if over else "no point passes the ceiling at any code; ")
            lines.append(f"- {bias}, {mode} mode, {len(swept)} points: {over_text}at code 63 the worst VGD is {fmt(worst63[0])} V ({worst63[1]}); {held_text}.")
    lines += ["", "The three contributions, read from the table: the real generator's unit current against the ideal one is the quotient of the two VGD at the same code (the ratio the \"Bias contribution\" section tabulates at code 32); "
              "the code scales it as (36 + code) units, so the held code and code 63 differ by (36 + 63) / (36 + held); "
              "and the load swing is the D8 term, |MDI| / 2, the same for both biases, plus the switching overshoot that is the peak over the steady value.", ""]
    return lines


def collect(note: str | None = None) -> int:
    """Grade every unit of every phase and write the record."""
    units, fleets = load_units()
    codes = codes_of(units)
    if any(codes.values()):
        print(f"provisioned codes (27 C / 3.30 V) -> {write_codes(codes)}: {codes}")
    md = write_record(fleets, units, codes, note)
    print(f"wrote {md}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "submit", "codes", "collect", "local"])
    ap.add_argument("target", nargs="?", help="phase for `submit`, unit id for `local`")
    ap.add_argument("phase", nargs="?", help="for `local`: the phase to find the unit in (default: the one that staged it)")
    ap.add_argument("--rcodes", type=Path, help="reference codes from bias-gen/campaign.py rcodes, required for *_real")
    ap.add_argument("--codes", type=Path, help="per-bias, per-corner provisioned codes (from `codes`)")
    ap.add_argument("--benches", help="for `stage`: a comma-separated subset of the benches (default: all six)")
    ap.add_argument("--note", help="for `collect`: a line for the record, e.g. what it supersedes and why")
    ap.add_argument("--resume", action="store_true", help="for `submit`: resume the phase's own output directory")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.command == "stage":
        benches = args.benches.split(",") if args.benches else None
        if benches and set(benches) - set(BENCHES):
            raise SystemExit(f"unknown bench in --benches {args.benches!r}; known: {', '.join(BENCHES)}")
        request = stage(json.loads(args.codes.read_text()) if args.codes else None, benches,
                        read_rcodes(args.rcodes) if args.rcodes else None)
        print(f"staged {len(json.loads(request.read_text())['decks'])} decks for phase {request.stem.removesuffix('.request')}; request {request}")
        return 0
    if args.command == "submit":
        return submit(args.target, args.resume)
    if args.command == "local":
        return run_local(args.target, args.phase)
    if args.command == "codes":
        codes = codes_of(load_units()[0])
        print(f"{write_codes(codes)}: {codes}")
        return 0
    return collect(args.note)


if __name__ == "__main__":
    sys.exit(main())
