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

  python3 sim/tx-line-driver/campaign.py stage [--benches trim,trim_real]
  python3 sim/tx-line-driver/campaign.py submit <phase> [--resume]
  python3 sim/tx-line-driver/campaign.py codes
  python3 sim/tx-line-driver/campaign.py stage --benches mlt3,10baset,mlt3_real,10baset_real --codes _build/codes.json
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
import os
import re
import shutil
import subprocess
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
from measure.tx_grade import GUARD_FRAC, grade_trim, grade_unit  # noqa: E402

#: Bench -> experiment directory.  Each issue #48 bench (ideal reference currents)
#: has a twin that drives the same DUT from the real bias generator and bandgap
#: (sim/bias-tx-*, issue #65; issue #132 asks for the real generator over the grid).
BENCHES = {"mlt3": "tx-driver-mlt3", "10baset": "tx-driver-10baset", "trim": "tx-driver-trim",
           "mlt3_real": "bias-tx-mlt3", "10baset_real": "bias-tx-10baset", "trim_real": "bias-tx-trim"}
TRAFFIC = ("mlt3", "10baset")
BIASES = ("ideal", "real")
BUILD = HERE / "_build"
RECORDS = HERE / "records"
CAPACITY_WAIT_S = 600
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


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points() -> list[PvtPoint]:
    return default_pvt_grid("mos")


def unit_id(bench: str, point: PvtPoint) -> str:
    return f"{bench}_{point.corner_id}"


def codes_for(codes: dict | None, bias: str, corner: str) -> dict[str, int]:
    """The provisioned pair of ``corner`` under ``bias`` from ``codes`` (a flat
    corner map is the ideal bias's); the nominal code when nothing is provisioned."""
    table = (codes or {}).get(bias, codes if codes and "ideal" not in codes else {}) or {}
    return table.get(corner, {"100": 32, "10": 32})


def stage(codes: dict | None, benches: list[str] | None = None) -> Path:
    """Compose every deck of the phase into its stage directory and write the
    request.  ``benches`` names the benches to stage (default: all six); the
    controls ride with their bench.  Returns the request path."""
    pdk = pdk_mod.find_pdk(SIM)
    if pdk.variant != PDK_REL:
        raise SystemExit(f"the PDK found is {pdk.variant}, not {PDK_REL} as the request names")
    phase = phase_name(benches)
    stage_dir = BUILD / f"stage-{phase}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    stage_files: dict[str, Path] = {}
    decks, units = [], {}
    for bench, experiment in BENCHES.items():
        if benches and bench not in benches:
            continue
        tb = tb_mod.load(SIM / experiment / "testbench")
        for path in (tb.netlist, *tb.subckts):
            if path.name in stage_files:
                continue
            shutil.copyfile(path, stage_dir / path.name)
            stage_files[path.name] = path
        dut = next(path for path in tb.subckts if path.name == "tx_line_driver.spice")
        outputs = [] if is_trim(bench) else ["mdi.txt"]
        bias = bias_of(bench)
        for point in points():
            params = dict(tb.params)
            if not is_trim(bench):
                pair = codes_for(codes, bias, point.corner.name)
                params["code100"], params["code10"] = pair["100"], pair["10"]
            variant = dataclasses.replace(tb, params=params)
            uid = unit_id(bench, point)
            try:
                deck, _ = batch.relocate(runner.compose_deck(variant, pdk, point, num_threads=1), pdk,
                                         {str(path): name for name, path in stage_files.items()})
            except batch.BatchError as exc:
                raise SystemExit(f"{uid}: {exc}") from None
            (stage_dir / f"{uid}.spice").write_text(deck)
            units[uid] = {"bench": bench, "point": point.as_dict(), "params": params}
            decks.append({"id": uid, "deck": f"{stage_dir.name}/{uid}.spice", "outputs": outputs, "timeout_s": TIMEOUTS[bench]})
            if bias != "ideal" or (point.corner.name, point.temp_c, point.vdd) != CONTROL_POINT:
                continue
            for suffix, (fault_bench, fault) in CONTROLS.items():
                if fault_bench != bench:
                    continue
                faulted = deck
                if fault.startswith("p_current_"):
                    name = f"tx_line_driver_{suffix}.spice"
                    (stage_dir / name).write_text(faulted_dut(dut.read_text(), float(fault.split("_")[2])))
                    stage_files[name] = stage_dir / name
                    faulted = deck.replace('"tx_line_driver.spice"', f'"{name}"')
                else:
                    name = f"{tb.netlist.stem}_{suffix}.spice"
                    (stage_dir / name).write_text(faulted_fragment(bench, fault, tb.netlist.read_text()))
                    stage_files[name] = stage_dir / name
                    faulted = deck.replace(f'"{tb.netlist.name}"', f'"{name}"')
                if faulted == deck:
                    raise SystemExit(f"{bench} {fault}: the deck did not name the file to fault")
                fuid = f"{uid}_{suffix}"
                (stage_dir / f"{fuid}.spice").write_text(faulted)
                units[fuid] = {"bench": bench, "point": point.as_dict(), "params": params, "fault": fault, "baseline": uid}
                decks.append({"id": fuid, "deck": f"{stage_dir.name}/{fuid}.spice", "outputs": outputs, "timeout_s": TIMEOUTS[bench]})
    request = {"backend": "batch", "models": {"pdk": PDK_REL}, "decks": decks,
               "options": {"timeout_s": max(TIMEOUTS.values()), "max_workers": POOL, "ngspice_init": ["set num_threads=1"]},
               "batch": {"job_timeout_s": JOB_TIMEOUT_S}}
    request_path = BUILD / f"{phase}.request.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / f"units-{phase}.json").write_text(json.dumps(units, indent=1) + "\n")
    return request_path


def submit(phase: str, resume: bool = False) -> int:
    cmd = ["klt", "sim", str(BUILD / f"{phase}.request.json"), "--backend", "batch", "--wait-for-capacity", str(CAPACITY_WAIT_S),
           "--max-units-per-job", str(DECKS_PER_JOB), "--max-concurrent-jobs", str(MAX_CONCURRENT_JOBS),
           "--format", "json", "-o", str(BUILD / f"fleet-{phase}"), "--report-out", str(BUILD / f"fleet-report-{phase}.json"),
           *(["--resume"] if resume else [])]
    transcript = BUILD / f"transcript-{phase}.log"
    with open(transcript, "a") as fh:
        done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=fh, text=True, cwd=REPO, check=False)
    (BUILD / f"stdout-{phase}.json").write_text(done.stdout)
    print(f"klt sim {phase} exit {done.returncode}; transcript {transcript}")
    return done.returncode


def phase_of(uid: str) -> str:
    """The phase whose unit list names ``uid`` (the pre-phase request name if none does)."""
    for units_path in sorted(BUILD.glob("units-*.json")):
        if uid in json.loads(units_path.read_text()):
            return units_path.name[len("units-"):-len(".json")]
    return "tx-line-driver"


def run_local(uid: str, phase: str | None = None) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    return batch.run_local(BUILD / f"{phase or phase_of(uid)}.request.json", uid, cwd=REPO)


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def fmt(x, digits: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{digits}g}"


def e(x) -> str:
    return "n/a" if x is None else f"{1e9 * x:.2f}"


def load_units() -> tuple[dict[str, dict], dict[str, dict]]:
    """Every unit of every staged phase, graded.  A fleet unit lands in
    _build/fleet-<phase>/<id>; a `local` debug point in _build/local-<id>/<id>."""
    units: dict[str, dict] = {}
    fleets: dict[str, dict] = {}
    for units_path in sorted(BUILD.glob("units-*.json")):
        phase = units_path.name[len("units-"):-len(".json")]
        report_path = BUILD / f"fleet-report-{phase}.json"
        fleet = json.loads(report_path.read_text()) if report_path.exists() else {}
        fleets[phase] = fleet
        status_by_id = {u["id"]: u["status"] for u in fleet.get("units", [])}
        for uid, meta in json.loads(units_path.read_text()).items():
            bench = meta["bench"]
            fleet_dir, local_dir = BUILD / f"fleet-{phase}" / uid, BUILD / f"local-{uid}" / uid
            unit_dir = next((d for d in (fleet_dir, local_dir) if (d / "stdout.bin").exists()), fleet_dir)
            local = unit_dir == local_dir
            if local:
                status_by_id[uid] = f"local ({json.loads((unit_dir.parent / 'report.json').read_text())['units'][0]['status']})"
            stdout = unit_dir / "stdout.bin"
            text = stdout.read_bytes().decode("utf-8", errors="replace") if stdout.exists() else ""
            measurements = runner.parse_measurements(text)
            point = meta["point"]
            res = {"bench": bench, "bias": bias_of(bench), "phase": phase,
                   "point": {"corner": point["corner"], "temp_c": point["temp_c"], "vdd": point["vdd"]},
                   "code": meta["params"].get("code100" if base(bench) == "mlt3" else "code10") if not is_trim(bench) else None,
                   "measurements": measurements, "status": status_by_id.get(uid, "missing"),
                   "where": str(unit_dir.relative_to(REPO))}
            if meta.get("fault"):
                res["fault"], res["baseline"] = meta["fault"], meta["baseline"]
            if not stdout.exists():
                units[uid] = res
                continue
            # A unit that ran and yielded nothing to grade is reported, never dropped.
            if not measurements or (not is_trim(bench) and not (unit_dir / "mdi.txt").exists()):
                res["ungraded"] = "ran but produced no gradable measurements"
            elif is_trim(bench):
                res["trim"] = {mode: v.as_dict() for mode, v in grade_trim(measurements).items()}
            else:
                res.update(grade_unit(base(bench), unit_dir, measurements))
                res["measurements"] = measurements
            units[uid] = res
    return units, fleets


def codes_of(units: dict[str, dict]) -> dict:
    """{bias: {corner: {"100": code, "10": code}}} from the 27 C / 3.30 V sweeps."""
    codes: dict = {b: {} for b in BIASES}
    for res in units.values():
        p = res["point"]
        if is_trim(res["bench"]) and "trim" in res and "fault" not in res and p["temp_c"] == 27 and abs(p["vdd"] - 3.3) < 1e-9:
            codes[res["bias"]][p["corner"]] = {mode: v["code"] for mode, v in res["trim"].items()}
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


def misses(res: dict) -> list[tuple[str, str, str, str, str]]:
    """(row, what, measured, bound, size) for every miss of one graded unit, with the size of the miss."""
    out = []
    if "trim" in res:
        for mode, v in res["trim"].items():
            if not v["monotonic"]:
                out.append((f"row 10 mode {mode}", "monotonicity", "not monotonic", "monotonic", "--"))
            for what, frac, bound in (("range below nominal", v["range_low_frac"], 0.4), ("range above nominal", v["range_high_frac"], 0.4)):
                if frac < bound:
                    out.append((f"row 10 mode {mode}", what, f"{100 * frac:.1f} %", f">= {100 * bound:g} %", f"{100 * (bound - frac):.1f} % short"))
            if v["largest_step_frac"] > 0.016:
                out.append((f"row 10 mode {mode}", "largest step", f"{100 * v['largest_step_frac']:.2f} %", "<= 1.6 %", f"{100 * (v['largest_step_frac'] - 0.016):.2f} % over"))
    if "row9" in res:
        r9, r11, r12 = res["row9"], res["row11"], res["row12"]
        if not r9["passed"]:
            lo = 0.95 - min(r9["peak_pos"], r9["peak_neg"])
            hi = max(r9["peak_pos"], r9["peak_neg"]) - 1.05
            size = lo if lo >= hi else -hi
            out.append(("row 9", "peak", f"{fmt(r9['peak_pos'])} / {fmt(r9['peak_neg'])} V", "0.95-1.05 V", f"{1e3 * abs(size):.0f} mV {'under' if size > 0 else 'over'}"))
        if not r11["passed"]:
            d = r11["symmetry_pct"] - 100
            out.append(("row 11", "symmetry", f"{fmt(r11['symmetry_pct'])} %", "98-102 %", f"{abs(d) - 2:.2f} % beyond"))
        if not r12["passed"]:
            edges = [x for x in (r12["rise_min"], r12["rise_max"], r12["fall_min"], r12["fall_max"]) if x is not None]
            slow = max(edges) - 5e-9 if edges else 0
            fast = 3e-9 - min(edges) if edges else 0
            mis = r12["mismatch"] - 0.5e-9 if r12["mismatch"] is not None else 0
            what = []
            if slow > 0:
                what.append(f"slowest edge {1e9 * max(edges):.2f} ns, {1e9 * slow:.2f} ns over 5 ns")
            if fast > 0:
                what.append(f"fastest edge {1e9 * min(edges):.2f} ns, {1e9 * fast:.2f} ns under 3 ns")
            if mis > 0:
                what.append(f"mismatch {1e9 * r12['mismatch']:.2f} ns, {1e9 * mis:.2f} ns over 0.5 ns")
            out.append(("row 12", "rise / fall / mismatch", "; ".join(what), "3-5 ns, <= 0.5 ns", "; ".join(what)))
    if "row14" in res and not res["row14"]["passed"]:
        r14 = res["row14"]
        peaks = [x for x in (r14["peak_pos"], r14["peak_neg"]) if x is not None]
        lo = 2.2 - min(peaks) if peaks else 0
        hi = max(peaks) - 2.8 if peaks else 0
        size = lo if lo >= hi else -hi
        out.append(("row 14", "half-bit peak", f"{fmt(r14['peak_pos'])} / {fmt(r14['peak_neg'])} V", "2.2-2.8 V",
                    f"{1e3 * abs(size):.0f} mV {'under' if size > 0 else 'over'}" + ("" if r14["n_pulses"] else "; no link pulse scored")))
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


#: The slow-corner loss and its cause, from single local debug points of the
#: pre-fix DUT (sha256 c847e3ea, records 20261224-140729 and -141917) and of
#: this one, probed at the first +1 hold of the MLT-3 bench (sim/tx-line-driver/
#: gen_benches.py pre_driver; the pre-fix points were probed with the same
#: expressions).  (corner, T, VDD): before -> after.
DIAGNOSIS = [
    ("tt", "27", "3.30", "1.454", "1.418", "0.77 / 0.95", "11.5 of 12.6", "0.560", "1.454", "1.458", "1.52 / 0.47", "12.7 of 12.7", "0.617"),
    ("ss", "125", "2.97", "1.686", "1.462", "0.51 / 1.14", "7.9 of 12.0", "0.384", "1.686", "1.678", "0.99 / 0.57", "12.4 of 12.6", "0.596"),
    ("ff", "-40", "3.63", "1.253", "1.257", "1.28 / 0.80", "12.6 of 12.7", "0.628", "1.253", "1.263", "2.01 / 0.39", "13.0 of 12.8", "0.635"),
]


def diagnosis_lines(units: dict[str, dict]) -> list[str]:
    lines = [
        "", "## The slow-corner loss and its cause (issue #132)", "",
        "The sinks' current per unit is the pre-driver's pull-up current over the clamp's unit count: the ramp of each sink-gate node stops where the diode clamp takes all the current the PMOS mirror (MPcs, a copy of MPbn, which the NMOS mirror of the reference diode MNsr drives) delivers, and the sinks sit on the same gate voltage as the clamp.  The amplitude is a ratio of the reference current only as exactly as MPcs copies MNsr, and MPcs does that only in saturation: its drain sits one pull-up switch (MPu) drop above the gate node, and the reference VGS is highest exactly where the supply is lowest.  Node voltages at the first +1 hold, before (DUT sha256 c847e3ea, the records of 20261224) and after (this DUT):", "",
        "| corner | T | VDD | before: reference VGS | clamp | MPcs VSD / vdsat | MPcs current, of MNsr's | sink mA per unit | after: reference VGS | clamp | MPcs VSD / vdsat | MPcs current, of MNsr's | sink mA per unit |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in DIAGNOSIS:
        c, t, v, b_ref, b_g, b_ps, b_i, b_u, a_ref, a_g, a_ps, a_i, a_u = row
        lines.append(f"| {c} | {t} C | {v} V | {b_ref} V | {b_g} V | {b_ps} V | {b_i} mA | {b_u} | {a_ref} V | {a_g} V | {a_ps} V | {a_i} mA | {a_u} |")
    lines += ["",
              "Before: at ss / 125 C / 2.97 V the reference VGS rises to 1.69 V and MPcs's vdsat to 1.14 V, while the 1.0 V drop of the 120 um MPu leaves MPcs 0.51 V: in triode it delivered 7.9 of the 12.0 mA MNsr copied, the clamp stopped at 1.46 V, 225 mV under the reference, and the sinks carried 0.38 instead of 0.6 mA per unit.  The unit current thus spanned 1.6x between ss / 125 C / 2.97 V and ff / -40 C / 3.63 V, where row 10's +/-40 % at every point with steps <= 1.6 % allows about 1.15x, and the code held from 27 C read 0.75 V and 1.86 V at the slow corner.  The NMOS mirror of the reference (MNsr) and the sinks' own saturation were not the cause: MNsr copied 12.0 of 12.0 mA there and the sinks stayed 1.6 V into saturation.",
              "",
              "After: MPbn and MPcs are 2400 um (600) and MPu 720 um (120), so vdsat is 0.57 V at that point, the switch drops 0.30 V and MPcs stays 0.99 V in saturation; the clamp lands within 10 mV of the reference at the three points and the unit current within 7 % (the rest is the sinks' channel-length modulation against the reference diode's lower VDS).  The 10BASE-TX pass devices are 2.5x wider (the 10BASE-TX banks carry 2.5x the gate charge at the same pull-up current), so the 10BASE-TX sink gates settle with the 100BASE-TX ones: at ss / 125 C / 2.97 V their tail behind the pass devices' RC was 12 ns, the trim sweep's top codes read 2 % low at its 50 ns sample and the 25 ns 10BASE-TX sample 2.5 % low.",
              "",
              "The same probes over the grid below (the MLT-3 benches, the ``pon`` pre-driver at the first +1 hold; the real-bias twins carry them too):", "",
              "| corner | T | VDD | bias | reference VGS | clamp | clamp - reference | MPcs VSD at the hold | VSD - vdsat at the hold | MPcs current | of MNsr's | sink mA per unit |",
              "|---|---|---|---|---|---|---|---|---|---|---|",
              ]
    for bench in ("mlt3", "mlt3_real"):
        for uid, res in sorted_units(units, bench):
            m, pt = res["measurements"], res["point"]
            g = lambda k: m.get(f"pdp_{k}")  # noqa: E731
            if g("iref") is None:
                continue
            ratio = "n/a" if not g("i_mnsr") else f"{100 * g('i_pcs') / g('i_mnsr'):.1f} %"
            per_unit = "n/a" if not g("i_off") else f"{1e3 * g('i_off') / OFFSET_UNITS:.3f}"
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {fmt(g('iref'))} V | {fmt(g('g'))} V | {1e3 * (g('g') - g('iref')):+.1f} mV | "
                         f"{fmt(pt['vdd'] - g('ps'))} V | {fmt(g('pcs_margin'))} V | {fmt(1e3 * g('i_pcs'))} mA | {ratio} | {per_unit} |")
    return lines


def codes_text(codes: dict | None) -> str:
    """The provisioned codes line of the record."""
    codes = codes or {}
    parts = [f"{bias}: " + ", ".join(f"{corner} {v['100']}/{v['10']}" for corner, v in sorted(table.items()))
             for bias, table in codes.items() if table]
    return ("per bias and process corner (100 / 10 mode), provisioned at 27 C / 3.30 V by `codes` and held (" + "; ".join(parts) + ")"
            if parts else "nominal code 32 in both modes and biases (nothing provisioned yet)")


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
             f"- **Bias**: IDEAL reference currents ({I_REF100} into iref100, {I_REF10} into iref10, one live per mode; gen_benches.py) in `trim`, `mlt3`, `10baset`; REAL (design/netlist/bias_gen.spice sha256 {sha('design/netlist/bias_gen.spice')} on the pinned bandgap design/netlist/bandgap_top.inc.spice sha256 {sha('design/netlist/bandgap_top.inc.spice')}, untrimmed, bandgap code 32; sim/bias-gen/gen_benches.py) in the `*_real` twins",
             f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
             f"- **Trim codes**: {codes_text(codes)}",
             f"- **Provisioning guard band**: {GUARD_FRAC:g} of each half-window (rows 9 and 14) reserved for drift",
             ]
    lines += diagnosis_lines(units)
    # ---- row 10 ---------------------------------------------------------------------------
    lines += ["", "## Row 10 -- trim sweep (all 64 codes, both modes, into the section 4.2 load), ideal against real bias", "",
              "Per point and mode: monotonic, range below / above nominal, largest step, the code provisioned at 27 C / 3.30 V for the corner, the code this point's own sweep would choose (extra information: it does not score rows 9 or 14), and the verdict.  The real-bias sweep's mode-10 phase starts 2 us later than the ideal one's (the generator settles after the mode switch).", "",
              "| corner | T | VDD | mode | ideal: monotonic | range below / above | largest step | code 27 C / 3.30 V | code here | verdict | real: monotonic | range below / above | largest step | code 27 C / 3.30 V | code here | verdict |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    real = {uid: res for uid, res in units.items() if res["bench"] == "trim_real"}
    for uid, res in sorted_units(units, "trim"):
        pt = res["point"]
        twin = real.get(uid.replace("trim_", "trim_real_", 1), {})
        for mode in ("100", "10"):
            v = res.get("trim", {}).get(mode)
            w = twin.get("trim", {}).get(mode)
            cell = lambda x, here: "--" if x is None else (f"{'yes' if x['monotonic'] else 'NO'} | {100 * x['range_low_frac']:.1f} % / {100 * x['range_high_frac']:.1f} % | {100 * x['largest_step_frac']:.2f} % | {'--' if held is None else held} | {'--' if x['code'] is None else x['code']} | {'pass' if x['passed'] else 'FAIL'}")  # noqa: E731
            held = codes.get("ideal", {}).get(pt["corner"], {}).get(mode)
            held_real = codes.get("real", {}).get(pt["corner"], {}).get(mode)
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode} | {cell(v, held)} | {cell(w, held_real)} |")
    # ---- rows 9, 11, 12 -------------------------------------------------------------------
    lines += ["", "## Rows 9, 11, 12 -- 100BASE-TX MLT-3 traffic at the held code, 45 points, ideal against real bias", "",
              "The code is the corner's 27 C / 3.30 V code of the same bias.", "",
              "| corner | T | VDD | bias | code | +1 peak | -1 peak | sym | rise min/max | fall min/max | mismatch | first emission | row 9 | row 11 | row 12 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for bench in ("mlt3", "mlt3_real"):
        for uid, res in sorted_units(units, bench):
            if "row9" not in res:
                continue
            pt, r9, r11, r12, fe = res["point"], res["row9"], res["row11"], res["row12"], res["first_emission"]
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {res['code']} | {fmt(r9['peak_pos'])} | {fmt(r9['peak_neg'])} | "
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
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['bias']} | {res['code']} | {fmt(r14['peak_pos'])} | {fmt(r14['peak_neg'])} | "
                         f"{r14['n_halfbits']} | {r14['pulse']} | "
                         f"{'n/a' if fe is None else fmt(fe['peak']) + ' V' + ('' if fe['in_window'] else ' OUT')} | {'pass' if r14['passed'] else 'FAIL'} |")
    lines += attribution_lines(units)
    lines += row26_lines(units)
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
    graded = {(res["point"]["corner"], res["point"]["temp_c"], res["point"]["vdd"]) for res in units.values() if res["measurements"]}
    per_bench = {bench: len({(res["point"]["corner"], res["point"]["temp_c"], res["point"]["vdd"]) for res in units.values() if res["bench"] == bench and res["measurements"]})
                 for bench in BENCHES}
    lines += ["", "## Misses on rows 9-12 and 14, with their size", "",
              ("None." if not miss_lines else "| row | unit | check | measured | bound | size |\n|---|---|---|---|---|---|\n" + "\n".join(miss_lines)), "",
              "Points with measurements, of 45: " + ", ".join(f"{b} {n}" for b, n in per_bench.items()) +
              ("" if len(graded) == 45 and all(n == 45 for n in per_bench.values()) else
               f". **INCOMPLETE: {len(graded)} of 45 points have any measurement, and not every bench covers all 45; the rest of the grid is pending, not passed, and no row is scored from a partial grid.**"), ""]
    fails = []
    for uid, res in units.items():
        if "ungraded" in res:
            fails.append(f"- {uid}: {res['ungraded']} ({res['status']})")
        for row in ("row9", "row11", "row12", "row14"):
            if row in res and not res[row]["passed"]:
                fails.append(f"- {uid}: {row}: " + "; ".join(res[row]["failures"][:3]))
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
              "- Row 12: the edges scale with the sinks' gate overdrive (the ramp charges from threshold to the reference VGS at a current that is a ratio of the reference), so they are shortest at the fast cold corner and longest at the slow hot one; the mismatch is graded and reported over the grid, not waived.",
              "- Row 13 (jitter), row 15 (10BASE-TX edge and jitter screening), row 16, row 23 and row 27: no bench in this record.",
              "- Row 26: fault and power-sequencing cases of section 6.6 (open, shorted, +/-20 % line-side load; reset and power-up ordering) -- normal traffic and the trim sweep only here -- and the bit cells are probed for bit 5 of each mode's p side, not all 24.",
              "- FLP: not scored (an NLP is); the Clause 14 waveform mask and fixture are not modelled.",
              "- The bias generator's own spread over the resistor and MIM corners (M81), its start-up and its supply rejection: out of this record's grid (sim/bias-gen/records).",
              ""]
    RECORDS.mkdir(parents=True, exist_ok=True)
    md = RECORDS / f"{record_id}.md"
    md.write_text("\n".join(lines))
    js = RECORDS / f"{record_id}.json"
    slim = {}
    for uid, res in units.items():
        r = {k: v for k, v in res.items() if k != "measurements"}
        r["measurements"] = {k: float(f"{v:.5g}") for k, v in res["measurements"].items()}
        if "row9" in r:
            r["row9"] = {**r["row9"], "holds": r["row9"]["holds"][:4]}
        if "row14" in r:
            r["row14"] = {**r["row14"], "pulse_samples": r["row14"]["pulse_samples"][:2]}
        slim[uid] = r
    js.write_text(json.dumps({"record_id": record_id, "git": git, "note": note, "guard_frac": GUARD_FRAC, "codes": codes,
                              "fleets": {p: {"status": f.get("status"), "remote": (f.get("environment") or {}).get("remote"),
                                             "summary": fleet_summary(f)} for p, f in fleets.items()},
                              "units": slim}, indent=1, default=str) + "\n")
    return md


def attribution_lines(units: dict[str, dict]) -> list[str]:
    """The amplitude at the held code with the real bias against the ideal
    reference, point by point, and how much of the spread each accounts for."""
    L = ["", "## Amplitude spread at the held code: the bias generator against the driver (real against ideal)", "",
         "The mean of the two polarities at the held code (rows 9 and 14 tables above), real over ideal at the same point: the driver's current per unit is a ratio of the reference current, so that quotient is the real generator's output current against the ideal one.  The spreads below are max over min minus one across the points run; the driver's own is the ideal-referenced spread, the generator's is the spread of the quotient.  The trim sweep's mean step per code is the ladder's unit output, before the held code.", ""]
    for bench, mode, nom in (("mlt3", "100", 1.0), ("10baset", "10", 2.5)):
        ideal = {uid: res for uid, res in sorted_units(units, bench) if "row9" in res or "row14" in res}
        real = {uid: res for uid, res in sorted_units(units, bench + "_real") if "row9" in res or "row14" in res}
        amp = lambda r: (r["row9"]["peak_pos"] + r["row9"]["peak_neg"]) / 2 if "row9" in r else (r["row14"]["peak_pos"] + r["row14"]["peak_neg"]) / 2  # noqa: E731
        L += [f"### {'100BASE-TX (row 9)' if mode == '100' else '10BASE-TX (row 14)'}", "",
              "| corner | T | VDD | ideal V | real V | real / ideal |", "|---|---|---|---|---|---|"]
        quotients, amps_i, amps_r = [], [], []
        for uid, r in sorted(ideal.items()):
            w = real.get(uid.replace(bench + "_", bench + "_real_", 1))
            pt, a = r["point"], amp(r)
            amps_i.append((a, uid))
            if w is None:
                L.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {fmt(a)} | not run | -- |")
                continue
            b = amp(w)
            amps_r.append((b, uid))
            quotients.append((b / a, uid))
            L.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {fmt(a)} | {fmt(b)} | {100 * (b / a - 1):+.1f} % |")
        spread = lambda vals: "n/a" if not vals else f"{100 * (max(vals)[0] / min(vals)[0] - 1):.1f} % (max {max(vals)[1]}, min {min(vals)[1]})"  # noqa: E731
        window = (lambda a: 0.95 * nom <= a <= 1.05 * nom) if mode == "100" else (lambda a: 2.2 <= a <= 2.8)
        L += ["", f"- Ideal reference, amplitude at the held code over {len(amps_i)} points: {spread(amps_i)} around nominal {nom:g} V; "
              f"outside the window at {sum(1 for a, _ in amps_i if not window(a))} of them.",
              f"- Real bias, amplitude at its own held code over {len(amps_r)} points: {spread(amps_r)}; outside the window at {sum(1 for a, _ in amps_r if not window(a))} of them.",
              f"- Real over ideal at the same point: {spread(quotients)} -- the generator's share of the spread, on top of the driver's.",
              ""]
    # the ladder's unit output: the trim sweep's mean step, ideal against real
    L += ["### The ladder's unit output (the trim sweep's mean step per code), ideal against real", "",
          "| mode | bias | points | mean step, min | max | spread |", "|---|---|---|---|---|---|"]
    for bench in ("trim", "trim_real"):
        for mode in ("100", "10"):
            steps = [(64 * v["largest_step_frac"] / 63, uid) for uid, res in sorted_units(units, bench) if "trim" in res for m, v in res["trim"].items() if m == mode]
            if steps:
                lo, hi = min(steps), max(steps)
                L.append(f"| {mode} | {bias_of(bench)} | {len(steps)} | {100 * lo[0]:.2f} % ({lo[1]}) | {100 * hi[0]:.2f} % ({hi[1]}) | {hi[0] / lo[0] - 1:+.1%} |")
            else:
                L.append(f"| {mode} | {bias_of(bench)} | 0 | -- | -- | -- |")
    return L


def row26_lines(units: dict[str, dict]) -> list[str]:
    L = ["", "## Row 26 -- signed terminal voltages (DR-0001 D10): the output sinks", "",
         f"Extrema over the whole run of each unit (the disabled period adds none). Limits: |VGS|, |VGD| <= 6.0 V; |VDS| <= 6.6 V. Output compliance: VDS min minus (VGS max minus VTH), VTH = {NFET06_VTH0:g} V (the unit's tt / 27 C operating point); above 0 V the sink stays in saturation, and it is a screen, not a row. The trim sweep's lines cover the whole sweep, top codes included.", "",
         "| bench | bias | corner | T | VDD | device | VGS max | VGD max | VGD min | VDS max | VDS min | compliance | within limits |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    compliance = []
    for bench in ("mlt3", "mlt3_real", "10baset", "10baset_real", "trim", "trim_real"):
        mode = "100" if bench.startswith(("mlt3", "trim")) else "10" if bench.startswith("10baset") else None
        for uid, res in sorted_units(units, bench):
            if "ungraded" in res or f"vgs{'100' if bench.startswith(('mlt3', 'trim')) else '10'}p_max" not in res["measurements"]:
                continue
            pt, m = res["point"], res["measurements"]
            mode = "100" if bench.startswith(("mlt3", "trim")) else "10"
            for pol in ("p", "n"):
                g = lambda k: m.get(f"{k}{mode}{pol}_max", m.get(f"{k}{mode}{pol}_min"))  # noqa: E731
                vgd_max, vgd_min, vds_max, vds_min = g("vgd"), m.get(f"vgd{mode}{pol}_min"), g("vds"), m.get(f"vds{mode}{pol}_min")
                ok = (g("vgs") or 0) <= 6.0 and (vgd_max or 0) <= 6.0 and (vgd_min or 0) >= -6.0 and (vds_max or 0) <= 6.6 and (vds_min or 0) >= -0.3
                margin = None if vds_min is None or g("vgs") is None else vds_min - (g("vgs") - NFET06_VTH0)
                if margin is not None:
                    compliance.append((pt["vdd"], margin, uid, f"{mode}-mode {pol}"))
                L.append(f"| {base(bench)} | {res['bias']} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode}-mode {pol} sink | {fmt(g('vgs'))} | {fmt(vgd_max)} | {fmt(vgd_min)} | "
                         f"{fmt(vds_max)} | {fmt(vds_min)} | {fmt(margin)} V{' (negative: out of saturation)' if margin is not None and margin < 0 else ''} | {'yes' if ok else 'NO'} |")
    if compliance:
        L += ["", "Output compliance by supply (the smallest margin over the grid at each rail):", ""]
        for vdd in sorted({c[0] for c in compliance}):
            worst = min((c for c in compliance if c[0] == vdd), key=lambda c: c[1])
            L.append(f"- {vdd:g} V: {fmt(worst[1])} V ({worst[3]} sink, {worst[2]}); {sum(1 for c in compliance if c[0] == vdd and c[1] < 0)} of "
                     f"{sum(1 for c in compliance if c[0] == vdd)} sinks below 0 V")
    # ---- the 3.3 V devices and the 6 V devices at the reference nodes -------------------------
    L += ["", "### The pre-driver, the mode gates, the top-level mirror and one bit cell per mode", "",
          "Extrema over every traffic unit of both biases and both benches (the real bias moves the reference currents by a few per cent; the device voltages are the driver's own). Limits: 3.3 V devices |VGS|, |VGD|, |VGB|, |VDS| <= 3.63 V; the 6 V devices at the reference nodes (MNcs1, MNcs2, Mclamp, MNsr100, MNsr10) 6.0 V and 6.6 V; no drain 0.3 V into forward bias of its junction (an NMOS drain below its source, a PMOS drain above it). `pu` is the pull-up switch, `pcs` the pull-up current source, `clamp` the diode clamp, `pas` the mode pass devices, `pd<mode>` the mode pull-downs, `b*` the bit cell (bit 5, p side); p/n suffix the pre-driver.", "",
          "| device | VGS max / min | VGD max / min | VGB max / min | VDS max / min | drain-bulk, source-bulk (the forward extreme) | within limits | worst unit |", "|---|---|---|---|---|---|---|---|"]
    tags = sorted({k.rsplit("_", 2)[0] for res in units.values() if base(res["bench"]) in TRAFFIC and "measurements" in res
                   for k in res["measurements"] if re.search(r"_(vgs|vgd|vgb|vds|vdb|vsb)_(max|min)$", k) and not re.match(r"vg[ds]\d", k)})
    for tag in tags:
        ext: dict[str, tuple[float, str]] = {}
        for uid, res in units.items():
            if base(res["bench"]) not in TRAFFIC or "ungraded" in res:
                continue
            for k, v in res["measurements"].items():
                if k.startswith(tag + "_") and re.search(r"_(vgs|vgd|vgb|vds|vdb|vsb)_(max|min)$", k):
                    key = k[len(tag) + 1:]
                    if key not in ext or (key.endswith("max") and v > ext[key][0]) or (key.endswith("min") and v < ext[key][0]):
                        ext[key] = (v, uid)
        if not ext:
            continue
        six = tag.startswith(("ncs", "clamp", "mnsr"))
        pmos = re.fullmatch(r"(pd[12][pn]|pcs[pn]|pu[pn]|mpbn|mpmode|bpbn\d+)", tag) is not None
        lim, dlim = (6.0, 6.6) if six else (3.63, 3.63)
        pairs = lambda key: (f"{fmt(ext[key + '_max'][0])} / {fmt(ext[key + '_min'][0])}" if key + "_max" in ext else "--")  # noqa: E731
        # The junction extrema against the bulk: the lowest terminal of an NMOS, the highest of a PMOS.
        forward = ("vdb_max", "vsb_max") if pmos else ("vdb_min", "vsb_min")
        bad = [k for k, (v, _) in ext.items() if abs(v) > (dlim if k.startswith("vds") else lim) or k in forward and (v > 0.3 if pmos else v < -0.3)]
        worst = max(ext.values(), key=lambda t: abs(t[0]))[1]
        junction = " / ".join(fmt(ext[k][0]) if k in ext else "--" for k in forward)
        L.append(f"| {tag} | {pairs('vgs')} | {pairs('vgd')} | {pairs('vgb') if not six else '--'} | {pairs('vds')} | {junction} | {'yes' if not bad else 'NO: ' + ', '.join(bad)} | {worst} |")
    return L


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
        request = stage(json.loads(args.codes.read_text()) if args.codes else None, benches)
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
