#!/usr/bin/env python3
"""Pump headroom of the clock multiplier at the lock points (DR-0005 L1, DR-0002 M4).

  python3 sim/clk-mult/headroom.py run        # compose, run on the batch fleet, write the record
  python3 sim/clk-mult/headroom.py collect    # write the record from a run that already returned

One DC deck per MOS lock point: the design's own bias entry (50 uA into IREF)
and held-on copies of the pump's source and sink at control voltages from
0.9 V to VDD - 0.2 V, the upper control limit of DR-0002 M4. Each copy reports
its delivered current and, for the source mirror, the source pair's output
transistor, the sink pair's output transistor and the sink mirror, |VDS|
against |VDSAT|. The limit holds at a point when, at VDD - 0.2 V, the source
mirror is still in saturation and both halves deliver within PLATEAU_TOL of
their current at 1.5 V.

Each ``run`` has its own directory holding the request, the DUT and their
digests, and only the report written there is collected. The record passes, and
the command exits 0, when the run exited 0, every point returned every reading,
both halves deliver with the right polarity and the M4 limit holds everywhere.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import batch, pdk as pdk_mod, report, runner, testbench as tb_mod, toolchain  # noqa: E402
from harness.corners import CORNERS, PvtPoint  # noqa: E402

import importlib.util  # noqa: E402


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen_tb = _module("clk_mult_gen_tb_headroom", HERE / "gen_tb.py")
campaign = _module("clk_mult_campaign_headroom", HERE / "campaign.py")

BUILD = campaign.BUILD / "headroom"
POINTS = gen_tb.LOCK_POINTS[:4]          # the four MOS points; the passive corners share tt devices
STEPS = (0.9, 1.2, 1.5, 1.8, 2.1, None)  # None: VDD - 0.2 V, the M4 upper limit
REFERENCE_STEP = 2                       # the 1.5 V row a plateau is referred to
PLATEAU_TOL = 0.10                       # delivered current within this of the 1.5 V value


def controls(vdd: float) -> list[float]:
    """The stepped control voltages of a point: the fixed steps, then VDD - 0.2 V."""
    return [round(vdd - 0.2, 9) if vctl is None else vctl for vctl in STEPS]


def fragment(vdd: float) -> str:
    lines = ["* pump headroom -- one held-on pair of pll_cp copies, stepped up the control range",
             "* The copies take the design's own mirror nodes: NB the diode of the bias entry, PB the PMOS mirror gate.",
             "* The control voltage rises from step to step with each operating point solved from the one before,",
             "* as the loop's control node rises, so the copies stay in their delivering state.",
             "Vdd vdd 0 {vdd_val}", "Iunit 0 nb 50u", "MBN nb nb 0 0 nfet_03v3 w=20u l=1u",
             "XB nb pb vdd 0 pll_bias",
             f"Vctl ctl 0 {controls(vdd)[0]!r}", "Vcup cup ctl 0", "Vcdn cdn ctl 0",
             "Xpup vdd 0 nb pb cup vdd 0 pll_cp", "Xpdn 0 vdd nb pb cdn vdd 0 pll_cp",
             "* an idle copy, both halves turned to the dummy node, as between pulses in the loop",
             "Vci ci ctl 0", "Xidle 0 0 nb pb ci vdd 0 pll_cp"]
    return "\n".join(lines) + "\n"


#: One reading per operating point: both delivered currents and, for the
#: source mirror (MPL), the source pair's output transistor (MPU), the sink
#: pair's output transistor (MNU) and the sink mirror (MNS), |VDS| and |VDSAT|.
READINGS = (
    ("i_up", "i(Vcup)"), ("i_dn", "-i(Vcdn)"),
    ("src_vds", "abs(@m.xpup.mpl[vds])"), ("src_vdsat", "abs(@m.xpup.mpl[vdsat])"),
    ("srcsw_vds", "abs(@m.xpup.mpu[vds])"), ("srcsw_vdsat", "abs(@m.xpup.mpu[vdsat])"),
    ("snksw_vds", "abs(@m.xpdn.mnu[vds])"), ("snksw_vdsat", "abs(@m.xpdn.mnu[vdsat])"),
    ("snk_vds", "abs(@m.xpdn.mns[vds])"), ("snk_vdsat", "abs(@m.xpdn.mns[vdsat])"),
    ("dm_err", "v(xidle.dm)-v(ci)"))


def manifest(vdd: float) -> dict:
    """``op`` at every control voltage, each solved from the previous one; the
    readings of step ``k`` are kept in that step's plot (``op{k + 1}``) and
    copied under their step's name into the last plot for the export."""
    steps = controls(vdd)
    measure, analyses = {}, []
    for k, control in enumerate(steps):
        if k:
            analyses.append(f"alter vctl dc = {control!r}")
        analyses.append("op")
        analyses += [f"let {name} = {expr}" for name, expr in READINGS]
    for k in range(len(steps)):
        for name, _ in READINGS:
            analyses.append(f"let {name}{k} = op{k + 1}.{name}")
            measure[f"{name}{k}"] = f"{name}{k}"
    return {"analyses": analyses, "measure": measure}


def run() -> int:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    pdk = batch.pin_pdk_sources(pdk_mod.find_pdk(SIM))
    pins = toolchain.load_pins(SIM)
    drifts = toolchain.check(pdk.version, runner.ngspice_version(), sys.version.split()[0], pins)
    if drifts:
        raise SystemExit(toolchain.format_drifts(drifts))
    bench = campaign.pinned_testbench("clk-mult-lock", head)
    pll = next(i for i, path in enumerate(bench.subckts) if path.name == "pll.spice")
    decks = []
    BUILD.mkdir(parents=True, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix="run-", dir=BUILD))
    # named before submission: a failed run is never replaced by an older one
    (BUILD / "latest").write_text(attempt.name)
    for corner, temp, vdd, ref, _ in POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        spec = manifest(float(vdd))
        tb = replace(bench, name="clk-mult-headroom", netlist=attempt / f"{point.corner_id}.spice",
                     netlist_bytes=fragment(float(vdd)).encode(), analyses=tuple(spec["analyses"]),
                     measure=spec["measure"], checks={}, options=("method=gear",),
                     subckts=(bench.subckts[pll],), subckt_bytes=(bench.captured_subckts()[pll],), manifest_bytes=None)
        deck = runner.compose_deck(tb, pdk, point, num_threads=1)
        deck, _ = batch.relocate(deck, pdk, {str(tb.netlist): tb.netlist.name, str(tb.subckts[0]): "pll.spice"})
        (attempt / tb.netlist.name).write_bytes(tb.netlist_bytes)
        (attempt / "pll.spice").write_bytes(tb.subckt_bytes[0])
        path = attempt / f"{point.corner_id}.deck.spice"
        path.write_text(deck)
        decks.append({"id": point.corner_id, "deck": path.name, "timeout_s": 300})
    request = {"backend": "batch", "models": batch.request_models(pdk), "decks": decks,
               "options": {"max_workers": 4, "require_pdk_match": True}, "batch": {"job_timeout_s": 900}}
    request_path = attempt / "headroom.request.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    frozen = {"head": head, "request_sha256": batch.request_identity(request_path),
              "pll_sha256": hashlib.sha256((attempt / "pll.spice").read_bytes()).hexdigest()}
    (attempt / "frozen.json").write_text(json.dumps(frozen) + "\n")
    cmd = ["klt", "sim", str(request_path), "--backend", "batch", "--wait-for-capacity", "600",
           "--format", "json", "-o", str(attempt / "out"), "--report-out", str(attempt / "report.json")]
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO, check=False)
    (attempt / "transcript.log").write_text(done.stderr)
    (attempt / "stdout.json").write_text(done.stdout)
    (attempt / "exit").write_text(f"{done.returncode}\n")
    print(f"klt sim exit {done.returncode}; see {attempt}")
    return collect(attempt)


def lock_points() -> list[tuple[PvtPoint, str, float]]:
    return [(PvtPoint(CORNERS[corner], float(temp), float(vdd)), ref, float(vdd))
            for corner, temp, vdd, ref, _ in POINTS]


def delivers_on_plateau(m: dict, k: int) -> bool:
    """Both halves deliver (positive: UP sources, DN sinks) at step ``k`` within
    PLATEAU_TOL of their current on the reference row."""
    return all(m[f"{name}{k}"] > 0 and m[f"{name}{REFERENCE_STEP}"] > 0
               and abs(m[f"{name}{k}"] - m[f"{name}{REFERENCE_STEP}"]) <= PLATEAU_TOL * m[f"{name}{REFERENCE_STEP}"]
               for name in ("i_up", "i_dn"))


def grade(rows: dict) -> list[str]:
    """Why the run does not pass: missing evidence, a wrong delivery polarity or
    a miss of the M4 upper control limit. Empty when every point passes."""
    problems = []
    last = len(STEPS) - 1
    for point, _, _ in lock_points():
        tag = point.corner_id
        row = rows.get(tag)
        if not row or row["status"] != "ok":
            problems.append(f"{tag}: no valid result ({row['status'] if row else 'missing'})")
            continue
        m = row["measurements"]
        missing = [f"{name}{k}" for name, _ in READINGS for k in range(len(STEPS))
                   if not math.isfinite(m.get(f"{name}{k}", math.nan))]
        if missing:
            problems.append(f"{tag}: {len(missing)} readings missing, first {missing[0]}")
            continue
        wrong = [k for k in range(len(STEPS)) if m[f"i_up{k}"] <= 0 or m[f"i_dn{k}"] <= 0]
        if wrong:
            problems.append(f"{tag}: wrong delivery polarity at step(s) {', '.join(map(str, wrong))}")
        if not (m[f"src_vds{last}"] > m[f"src_vdsat{last}"] > 0 and delivers_on_plateau(m, last)):
            problems.append(f"{tag}: M4 limit does not hold")
    return problems


def collect(attempt: Path | None = None) -> int:
    """Grade and record one run's own report; the latest run by default."""
    if attempt is None:
        pointer = BUILD / "latest"
        attempt = BUILD / pointer.read_text().strip() if pointer.is_file() else None
    names = ("report.json", "headroom.request.json", "frozen.json", "pll.spice", "exit")
    if attempt is None or not all((attempt / name).is_file() for name in names):
        print(f"no returned report for this run ({attempt}): nothing recorded")
        return 1
    report_path, request_path = attempt / "report.json", attempt / "headroom.request.json"
    frozen = json.loads((attempt / "frozen.json").read_text())
    head, pll_sha256 = frozen["head"], hashlib.sha256((attempt / "pll.spice").read_bytes()).hexdigest()
    if pll_sha256 != frozen["pll_sha256"] or batch.request_identity(request_path) != frozen["request_sha256"]:
        print(f"the request or DUT in {attempt} changed after submission: nothing recorded")
        return 1
    exit_code = int((attempt / "exit").read_text())
    units = lock_points()
    fleet = json.loads(report_path.read_text())
    remote = (fleet.get("environment") or {}).get("remote") or {}
    job = remote.get("job_id")
    expected_stamp = json.loads(request_path.read_text())["models"]["pdk_expect"]["stamp_sha256"]
    workers = campaign.shard_workers(fleet)
    stamp = {((w.get("pdk") or {}).get("stamp_sha256")) for w in workers}
    drifts = campaign.shard_drifts(fleet, toolchain.load_pins(SIM))
    verified = bool(workers) and stamp == {expected_stamp} and not drifts
    rows = {}
    for unit in fleet.get("units") or []:
        # the anchor directory is git-ignored, so the report names no repo path
        streams = [attempt / "out" / unit["id"] / name for name in ("stdout.bin", "stderr.bin")]
        captured = [p.read_text(errors="replace") for p in streams if p.is_file()]
        verdict, message = batch.unit_verdict(unit)
        if verdict == "ok":
            errors = campaign.diagnostics(captured, False)
            if errors or len(captured) != 2:
                verdict, message = "failed", "; ".join(errors[:5]) or "a captured stream is missing"
        values = runner.parse_measurements(captured[0]) if verdict == "ok" else {}
        if verdict == "ok" and not verified:
            verdict, message = "unverified", "worker PDK stamp or toolchain differs from the pinned submission"
        rows[unit["id"]] = {"status": verdict, "message": message, "measurements": values,
                            "seconds": unit.get("duration_s")}
    identifier = report.format_record_id(head[:7], dt.datetime.now(dt.timezone.utc))
    problems = grade(rows)
    if exit_code:
        problems.insert(0, f"klt sim exit {exit_code}")
    lines = [f"# {identifier} -- pump headroom of the clock multiplier at its lock points (DR-0005 L1, DR-0002 M4)", "",
             "**Status**: " + ("fail" if problems else "pass"),
             "**Experiment**: clk-mult-headroom", "**Claim**: None. DC operating points of held-on pump copies on the schematic netlist.", "",
             f"- Submitted DUT revision: `{head}`; `pll.spice` SHA-256: `{pll_sha256}`.",
             f"- Request SHA-256: `{batch.request_identity(request_path)}`.",
             f"- Fleet job: `{job}`, ngspice-{fleet.get('environment', {}).get('engine_version')}.",
             f"- Worker PDK: {(workers[0].get('pdk') or {}).get('stamp_text', 'not reported') if workers else 'not reported'}; "
             f"SOURCES SHA-256: {next(iter(stamp)) if stamp else 'not reported'} against the expected `{expected_stamp}`.", "",
             "Held-on copies of the current-steering pump's source half (MPL, the mirror, whose pair MPU "
             "delivers) and sink half (whose pair MNU delivers into MNS, the mirror) at the design's own bias "
             "from an ideal 50 uA. A device is in saturation while |VDS| exceeds |VDSAT| (ngspice's operating-point "
             "`vdsat`). The M4 upper control limit holds at a point when, at VDD - 0.2 V, the source mirror is in "
             f"saturation and both halves deliver within {PLATEAU_TOL:.0%} of their current at "
             f"{STEPS[REFERENCE_STEP]:g} V. A third, idle copy gives the error of the follower that holds "
             "the dummy node at the control voltage.", "",
             "| point | control (V) | I up (µA) | I dn (µA) | source mirror \\|VDS\\| / \\|VDSAT\\| (V) | "
             "source pair \\|VDS\\| / \\|VDSAT\\| (V) | sink pair \\|VDS\\| / \\|VDSAT\\| (V) | "
             "sink mirror \\|VDS\\| / \\|VDSAT\\| (V) | in saturation (source mirror, source pair, sink pair, sink mirror; "
             "a pair in its triode region is a closed switch) | "
             f"currents within {PLATEAU_TOL:.0%} of the {STEPS[REFERENCE_STEP]:g} V row; on the M4 limit row, whether the limit holds | "
             "idle dummy node minus control (mV) |",
             "|" + "---|" * 11]
    last = len(STEPS) - 1
    for point, ref, vdd in units:
        row = rows.get(point.corner_id) or {"status": "missing", "measurements": {}}
        m = row["measurements"]
        if row["status"] != "ok":
            lines.append(f"| {point.corner_id} | — | — | — | — | — | — | — | — | {row['status']}: {row.get('message', '')} |")
            continue
        for k, vctl in enumerate(STEPS):
            control = vdd - 0.2 if vctl is None else vctl
            try:
                pairs = [(m[f"{name}_vds{k}"], m[f"{name}_vdsat{k}"]) for name in ("src", "srcsw", "snksw", "snk")]
                # a pair's output transistor is a closed switch over most of the
                # range, so its triode region is not a loss; a mirror's is
                flags = ["yes" if vds > vdsat else label for (vds, vdsat), label in
                         zip(pairs, ("**no**", "triode", "triode", "**no**"))]
                up, dn = m[f"i_up{k}"], m[f"i_dn{k}"]
                plateau = delivers_on_plateau(m, k)
                cells = [f"{vds:.3f} / {vdsat:.3f} ({vds / vdsat:.2f})" for vds, vdsat in pairs]
                # the last row is the M4 upper control limit: it holds when the
                # source mirror is in saturation and both halves keep their plateau
                verdict = ('yes' if plateau else '**no**') if k != last else (
                    '**M4 limit holds**' if flags[0] == "yes" and plateau else '**M4 limit does not hold**')
                lines.append(f"| {point.corner_id} | {control:.2f}{', M4 limit' if vctl is None else ''} | "
                             f"{up * 1e6:.3f} | {dn * 1e6:.3f} | " + " | ".join(cells)
                             + f" | {', '.join(flags)} | {verdict} | {m[f'dm_err{k}'] * 1e3:+.1f} |")
            except (KeyError, ZeroDivisionError) as exc:
                lines.append(f"| {point.corner_id} | {control:.2f} | — | — | — | — | — | — | missing {exc} |")
    if problems:
        lines += ["", "## Why this run does not pass", "", *[f"- {p}" for p in problems]]
    records = SIM / "clk-mult-lock" / "records"
    records.mkdir(parents=True, exist_ok=True)
    with (records / f"{identifier}-headroom.md").open("x") as out:
        out.write("\n".join(lines) + "\n")
    with (records / f"{identifier}-headroom.json").open("x") as out:
        out.write(json.dumps({"job_id": job, "head": head, "pll_sha256": pll_sha256, "units": rows,
                              "steps": list(STEPS)}, indent=1, default=str) + "\n")
    print(f"wrote {records / (identifier + '-headroom.md')}")
    print("\n".join(line for line in lines if line.startswith("|")))
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    command, *args = argv or ["run"]
    if command == "run":
        return run()
    if command == "collect":
        return collect()
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
