#!/usr/bin/env python3
"""Pump headroom of the clock multiplier at the lock points (DR-0005 L1, DR-0002 M4).

  python3 sim/clk-mult/headroom.py run        # compose, run on the batch fleet, write the record
  python3 sim/clk-mult/headroom.py collect    # write the record from a run that already returned

One DC deck per MOS lock point: the design's own bias entry (50 uA into IREF)
and held-on copies of the pump's source and sink at control voltages from
0.9 V to VDD - 0.2 V, the upper control limit of DR-0002 M4. Each copy reports
its delivered current and, for the source mirror and its switch and for the
sink, |VDS| against |VDSAT|. The limit holds at a point when the source mirror
is still in saturation at VDD - 0.2 V.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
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


def fragment() -> str:
    lines = ["* pump headroom -- held-on source and sink copies of pll_cp at stepped control voltages",
             "* The copies take the design's own mirror nodes: NB the diode of the bias entry, PB the PMOS mirror gate.",
             "Iunit 0 nb 50u", "MBN nb nb 0 0 nfet_03v3 w=20u l=1u", "XB nb pb vdd 0 pll_bias"]
    for k, vctl in enumerate(STEPS):
        value = "{vdd_val-0.2}" if vctl is None else repr(vctl)
        lines += [f"Vcup{k} cup{k} ctl{k} 0", f"Vcdn{k} cdn{k} ctl{k} 0", f"Vctl{k} ctl{k} 0 {value}",
                  f"Xpup{k} vdd 0 nb pb cup{k} vdd 0 pll_cp", f"Xpdn{k} 0 vdd nb pb cdn{k} vdd 0 pll_cp"]
    return "\n".join(lines) + "\n"


def manifest() -> dict:
    measure, analyses = {}, ["op"]
    for k in range(len(STEPS)):
        for name, expr in (
                (f"i_up{k}", f"i(Vcup{k})"), (f"i_dn{k}", f"-i(Vcdn{k})"),
                (f"src_vds{k}", f"abs(@m.xpup{k}.mpl[vds])"), (f"src_vdsat{k}", f"abs(@m.xpup{k}.mpl[vdsat])"),
                (f"sw_vds{k}", f"abs(@m.xpup{k}.mps[vds])"), (f"sw_vdsat{k}", f"abs(@m.xpup{k}.mps[vdsat])"),
                (f"snk_vds{k}", f"abs(@m.xpdn{k}.mnl[vds])"), (f"snk_vdsat{k}", f"abs(@m.xpdn{k}.mnl[vdsat])"),
                (f"snksw_vds{k}", f"abs(@m.xpdn{k}.mns[vds])"), (f"snksw_vdsat{k}", f"abs(@m.xpdn{k}.mns[vdsat])")):
            analyses.append(f"let {name} = {expr}")
            measure[name] = name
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
    spec = manifest()
    decks, units = [], []
    BUILD.mkdir(parents=True, exist_ok=True)
    for corner, temp, vdd, ref, _ in POINTS:
        point = PvtPoint(CORNERS[corner], float(temp), float(vdd))
        tb = replace(bench, name="clk-mult-headroom", netlist=BUILD / f"{point.corner_id}.spice",
                     netlist_bytes=fragment().encode(), analyses=tuple(spec["analyses"]),
                     measure=spec["measure"], checks={}, options=("method=gear",),
                     subckts=(bench.subckts[pll],), subckt_bytes=(bench.captured_subckts()[pll],), manifest_bytes=None)
        deck = runner.compose_deck(tb, pdk, point, num_threads=1)
        deck, _ = batch.relocate(deck, pdk, {str(tb.netlist): tb.netlist.name, str(tb.subckts[0]): "pll.spice"})
        (BUILD / tb.netlist.name).write_bytes(tb.netlist_bytes)
        (BUILD / "pll.spice").write_bytes(tb.subckt_bytes[0])
        path = BUILD / f"{point.corner_id}.deck.spice"
        path.write_text(deck)
        decks.append({"id": point.corner_id, "deck": path.name, "timeout_s": 300})
        units.append((point, ref, vdd))
    request = {"backend": "batch", "models": batch.request_models(pdk), "decks": decks,
               "options": {"max_workers": 4, "require_pdk_match": True}, "batch": {"job_timeout_s": 900}}
    request_path = BUILD / "headroom.request.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    cmd = ["klt", "sim", str(request_path), "--backend", "batch", "--wait-for-capacity", "600",
           "--format", "json", "-o", str(BUILD / "out"), "--report-out", str(BUILD / "report.json")]
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO, check=False)
    (BUILD / "transcript.log").write_text(done.stderr)
    (BUILD / "stdout.json").write_text(done.stdout)
    print(f"klt sim exit {done.returncode}; see {BUILD}")
    return collect(units)


def lock_points() -> list[tuple[PvtPoint, str, float]]:
    return [(PvtPoint(CORNERS[corner], float(temp), float(vdd)), ref, float(vdd))
            for corner, temp, vdd, ref, _ in POINTS]


def collect(units=None) -> int:
    """Write the record from the staged request and the returned report."""
    report_path, request_path = BUILD / "report.json", BUILD / "headroom.request.json"
    if not report_path.is_file() or not request_path.is_file():
        print("no returned report: run first")
        return 1
    units = units or lock_points()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    pll_sha256 = hashlib.sha256((BUILD / "pll.spice").read_bytes()).hexdigest()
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
        text_path = BUILD / "out" / unit["id"] / "stdout.bin"
        verdict, message = batch.unit_verdict(unit)
        values = runner.parse_measurements(text_path.read_text(errors="replace")) if verdict == "ok" and text_path.is_file() else {}
        if verdict == "ok" and not verified:
            verdict, message = "unverified", "worker PDK stamp or toolchain differs from the pinned submission"
        rows[unit["id"]] = {"status": verdict, "message": message, "measurements": values,
                            "seconds": unit.get("duration_s")}
    identifier = report.format_record_id(head[:7], dt.datetime.now(dt.timezone.utc))
    lines = [f"# {identifier} -- pump headroom of the clock multiplier at its lock points (DR-0005 L1, DR-0002 M4)", "",
             "**Status**: " + ("pass" if all(r["status"] == "ok" for r in rows.values()) and len(rows) == len(POINTS) else "fail"),
             "**Experiment**: clk-mult-headroom", "**Claim**: None. DC operating points of held-on pump copies on the schematic netlist.", "",
             f"- Submitted DUT revision: `{head}`; `pll.spice` SHA-256: `{pll_sha256}`.",
             f"- Request SHA-256: `{batch.request_identity(request_path)}`.",
             f"- Fleet job: `{job}`, ngspice-{fleet.get('environment', {}).get('engine_version')}.",
             f"- Worker PDK: {(workers[0].get('pdk') or {}).get('stamp_text', 'not reported') if workers else 'not reported'}; "
             f"SOURCES SHA-256: {next(iter(stamp)) if stamp else 'not reported'} against the expected `{expected_stamp}`.", "",
             "Held-on copies of the pump's source (MPL, the mirror, switched by MPS) and sink (MNL, switched by MNS) "
             "at the design's own bias from an ideal 50 uA. A mirror is in saturation while |VDS| exceeds |VDSAT| "
             "(ngspice's operating-point `vdsat`). The M4 upper control limit holds at a point when the source "
             "mirror is in saturation at VDD - 0.2 V.", "",
             "| point | control (V) | I up (µA) | I dn (µA) | source \\|VDS\\| / \\|VDSAT\\| (V) | source switch \\|VDS\\| / \\|VDSAT\\| (V) | "
             "sink \\|VDS\\| / \\|VDSAT\\| (V) | source in saturation |", "|" + "---|" * 8]
    for point, ref, vdd in units:
        row = rows.get(point.corner_id) or {"status": "missing", "measurements": {}}
        m = row["measurements"]
        if row["status"] != "ok":
            lines.append(f"| {point.corner_id} | — | — | — | — | — | — | {row['status']}: {row.get('message', '')} |")
            continue
        for k, vctl in enumerate(STEPS):
            control = vdd - 0.2 if vctl is None else vctl
            try:
                src = m[f"src_vds{k}"] / m[f"src_vdsat{k}"]
                sw = m[f"sw_vds{k}"] / m[f"sw_vdsat{k}"]
                snk = m[f"snk_vds{k}"] / m[f"snk_vdsat{k}"]
                sat = "yes" if m[f"src_vds{k}"] > m[f"src_vdsat{k}"] else "**no**"
                lines.append(f"| {point.corner_id} | {control:.2f}{', M4 limit' if vctl is None else ''} | "
                             f"{m[f'i_up{k}'] * 1e6:.3f} | {m[f'i_dn{k}'] * 1e6:.3f} | "
                             f"{m[f'src_vds{k}']:.3f} / {m[f'src_vdsat{k}']:.3f} ({src:.2f}) | "
                             f"{m[f'sw_vds{k}']:.3f} / {m[f'sw_vdsat{k}']:.3f} ({sw:.2f}) | "
                             f"{m[f'snk_vds{k}']:.3f} / {m[f'snk_vdsat{k}']:.3f} ({snk:.2f}) | {sat} |")
            except (KeyError, ZeroDivisionError) as exc:
                lines.append(f"| {point.corner_id} | {control:.2f} | — | — | — | — | — | missing {exc} |")
    records = SIM / "clk-mult-lock" / "records"
    records.mkdir(parents=True, exist_ok=True)
    with (records / f"{identifier}-headroom.md").open("x") as out:
        out.write("\n".join(lines) + "\n")
    with (records / f"{identifier}-headroom.json").open("x") as out:
        out.write(json.dumps({"job_id": job, "head": head, "pll_sha256": pll_sha256, "units": rows,
                              "steps": list(STEPS)}, indent=1, default=str) + "\n")
    print(f"wrote {records / (identifier + '-headroom.md')}")
    print("\n".join(line for line in lines if line.startswith("|")))
    return 0


def main(argv: list[str]) -> int:
    command, *args = argv or ["run"]
    if command == "run":
        return run()
    if command == "collect":
        return collect()
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
