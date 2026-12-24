#!/usr/bin/env python3
"""Stage, run and grade the TX line driver benches (issue #48).

The harness composes the decks (sim/harness/runner.compose_deck: the same
tb.json, fragment, PDK sections and PVT parameters a local `run` would use);
this script only adds what the fleet needs and what the benches grade:

  stage    compose one deck per PVT point per bench into sim/tx-line-driver/_build/
           and write the `klt sim` deck-list request beside them. The decks'
           includes are rewritten for transport: PDK files become
           $PDK_ROOT/gf180mcuD/... and every repo file is staged by basename.
  submit   `klt sim <request> --backend batch --wait-for-capacity 600` (the
           batch fleet; never a local ngspice grid on a dispatch host).
  collect  parse each unit's measurements, grade the waveforms with
           sim/measure/tx_waveform.py and write the append-only record under
           sim/tx-line-driver/records/.

  python3 sim/tx-line-driver/campaign.py stage [--codes codes.json]
  python3 sim/tx-line-driver/campaign.py submit
  python3 sim/tx-line-driver/campaign.py collect [--note "Supersedes ... because ..."]
  python3 sim/tx-line-driver/campaign.py local <unit-id>   # one debug point

`codes.json` maps "<corner>": {"100": code, "10": code} -- the codes
provisioned per process corner at 27 C / 3.30 V by `collect` of the trim
sweep (spec section 6.3); without it the traffic benches run the nominal
code 32.

`--benches trim` stages and submits one bench alone (the trim sweep first,
then the traffic benches with its codes).  Two negative controls ride with
the traffic submission (issue #54): the tt / 27 C / 3.30 V unit of each
bench with one fault planted -- a 5 % smaller sink current on the positive
side (every 100-mode p sink scaled), and the 100-mode trim bit 5 held at 1
-- each graded against the unfaulted unit of the same bench and point.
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

from harness import pdk as pdk_mod  # noqa: E402
from harness import report, runner, testbench as tb_mod  # noqa: E402
from harness.corners import Corner, PvtPoint, resolve_corners, supply_points  # noqa: E402
from measure import tx_waveform as tw  # noqa: E402

BENCHES = {"mlt3": "tx-driver-mlt3", "10baset": "tx-driver-10baset", "trim": "tx-driver-trim"}
BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
RECORDS = HERE / "records"
CAPACITY_WAIT_S = 600
UNIT_TIMEOUT_S = 200
#: Decks per fleet job: 17 x 200 s + 120 s fits the fleet's 3600 s whole-job ceiling.
DECKS_PER_JOB = 17
#: Provisioning guard band (spec section 6.3): the fraction of each half-window
#: reserved for voltage and temperature drift when the code is chosen.
GUARD_FRAC = 0.4
PDK_REL = "gf180mcuD"
#: Threshold voltage of the 6 V NMOS unit (W=50u L=2u) at tt / 27 C, from the
#: model's operating-point `vth`: the sinks' saturation margin is reported
#: against it (VDS min minus VGS max minus VTH), a screen, not a row.
NFET06_VTH0 = 0.70
#: The benches' ideal reference currents (sim/tx-line-driver/gen_benches.py).
I_REF100, I_REF10 = "2.4 mA", "6.0 mA"
#: The negative controls: unit-id suffix -> (bench, fault).
CONTROLS = {"p95": ("mlt3", "p_current_0.95"), "stuck5": ("trim", "stuck_bit_100_5")}
CONTROL_POINT = ("tt", 27.0, 3.3)


def faulted_dut(text: str, scale: float) -> str:
    """The DUT netlist with every 100-mode positive-side sink scaled by
    ``scale``: the offset bank's ``m`` and the six trim banks' ``cnt``.  Seven
    lines must change, or the netlist is not the one this knows."""
    text = text.replace("\n+", " ")
    out, n = re.subn(r"^(XMoff100p .*) m=36$", rf"\g<1> m={36 * scale:g}", text, flags=re.MULTILINE)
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


def corners() -> list[Corner]:
    return resolve_corners(["mos"])


def points() -> list[PvtPoint]:
    out = []
    for corner in corners():
        for temp in (-40.0, 27.0, 125.0):
            for vdd in supply_points(3.3, 0.1):
                out.append(PvtPoint(corner, temp, vdd))
    return out


def unit_id(bench: str, point: PvtPoint) -> str:
    return f"{bench}_{point.corner_id}"


def transport_deck(deck: str, pdk, stage_files: dict[str, Path]) -> str:
    """Rewrite the composed deck's absolute includes for the fleet: PDK files
    under $PDK_ROOT, every other include by its staged basename."""
    pdk_root = Path(pdk.path).parent

    def rewrite(match: re.Match) -> str:
        directive, path = match.group(1), match.group(2)
        target = Path(path)
        if target.is_relative_to(pdk_root):
            rel = target.relative_to(pdk_root).as_posix()
            if not rel.startswith(PDK_REL + "/"):
                raise SystemExit(f"{target} is under the PDK root but not {PDK_REL}")
            return f'{directive} "$PDK_ROOT/{rel}"'
        if target.name not in stage_files or stage_files[target.name] != target:
            raise SystemExit(f"{target} is neither a PDK file nor a staged input")
        return f'{directive} "{target.name}"'

    text = re.sub(r'^(\.(?:include|lib)\s+)"([^"]+)"', rewrite, deck, flags=re.MULTILINE)
    absolute = re.findall(r'"(/[^"]*)"', text)
    if absolute:
        raise SystemExit(f"deck still names absolute paths: {absolute}")
    return text


def stage(codes: dict[str, dict[str, int]] | None, benches: list[str] | None = None) -> tuple[Path, Path]:
    """Compose every deck into STAGE and write the request. Returns both paths.
    ``benches`` names the benches to stage (default: all three); the controls
    ride with their bench."""
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    pdk = pdk_mod.find_pdk(SIM)
    stage_files: dict[str, Path] = {}
    decks, units = [], {}
    for bench, experiment in BENCHES.items():
        if benches and bench not in benches:
            continue
        tb = tb_mod.load(SIM / experiment / "testbench")
        for path in (tb.netlist, *tb.subckts):
            if path.name in stage_files:
                continue
            shutil.copyfile(path, STAGE / path.name)
            stage_files[path.name] = path
        dut = next(path for path in tb.subckts if path.name == "tx_line_driver.spice")
        outputs = [] if bench == "trim" else ["mdi.txt"]
        for point in points():
            params = dict(tb.params)
            if bench != "trim":
                pair = (codes or {}).get(point.corner.name, {"100": 32, "10": 32})
                params["code100"], params["code10"] = pair["100"], pair["10"]
            variant = dataclasses.replace(tb, params=params)
            deck = transport_deck(runner.compose_deck(variant, pdk, point, num_threads=1), pdk, stage_files)
            uid = unit_id(bench, point)
            (STAGE / f"{uid}.spice").write_text(deck)
            units[uid] = {"bench": bench, "point": point.as_dict(), "params": params}
            decks.append({"id": uid, "deck": f"stage/{uid}.spice", "outputs": outputs, "timeout_s": UNIT_TIMEOUT_S})
            if (point.corner.name, point.temp_c, point.vdd) != CONTROL_POINT:
                continue
            for suffix, (fault_bench, fault) in CONTROLS.items():
                if fault_bench != bench:
                    continue
                faulted = deck
                if fault.startswith("p_current_"):
                    name = f"tx_line_driver_{suffix}.spice"
                    (STAGE / name).write_text(faulted_dut(dut.read_text(), float(fault.split("_")[2])))
                    stage_files[name] = STAGE / name
                    faulted = deck.replace('"tx_line_driver.spice"', f'"{name}"')
                else:
                    name = f"{tb.netlist.stem}_{suffix}.spice"
                    (STAGE / name).write_text(faulted_fragment(bench, fault, tb.netlist.read_text()))
                    stage_files[name] = STAGE / name
                    faulted = deck.replace(f'"{tb.netlist.name}"', f'"{name}"')
                if faulted == deck:
                    raise SystemExit(f"{bench} {fault}: the deck did not name the file to fault")
                fuid = f"{uid}_{suffix}"
                (STAGE / f"{fuid}.spice").write_text(faulted)
                units[fuid] = {"bench": bench, "point": point.as_dict(), "params": params, "fault": fault, "baseline": uid}
                decks.append({"id": fuid, "deck": f"stage/{fuid}.spice", "outputs": outputs, "timeout_s": UNIT_TIMEOUT_S})
    request = {"backend": "batch", "models": {"pdk": PDK_REL}, "decks": decks,
               "options": {"timeout_s": UNIT_TIMEOUT_S, "threads_per_worker": 1}}
    request_path = BUILD / "tx-line-driver.request.json"
    request_path.write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    return request_path, STAGE


def submit(request_path: Path) -> int:
    cmd = ["klt", "sim", str(request_path), "--backend", "batch", "--wait-for-capacity", str(CAPACITY_WAIT_S),
           "--max-units-per-job", str(DECKS_PER_JOB), "--format", "json", "-o", str(OUT),
           "--report-out", str(BUILD / "fleet-report.json")]
    transcript = BUILD / "fleet-transcript.log"
    with open(transcript, "w") as fh:
        done = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=fh, text=True, cwd=REPO, check=False)
    (BUILD / "fleet-stdout.json").write_text(done.stdout)
    print(f"klt sim exit {done.returncode}; transcript {transcript}")
    return done.returncode


def run_local(uid: str) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    request = json.loads((BUILD / "tx-line-driver.request.json").read_text())
    request["decks"] = [d for d in request["decks"] if d["id"] == uid]
    if not request["decks"]:
        raise SystemExit(f"no unit {uid!r}")
    request["decks"][0]["deck"] = f"stage/{uid}.spice"
    request["backend"] = "local"
    one = BUILD / f"local-{uid}.request.json"
    one.write_text(json.dumps(request))
    out = BUILD / f"local-{uid}"
    env = dict(os.environ, KLT_SIM_MAX_WORKERS="1", PDK_ROOT=str(pdk_mod.find_pdk(SIM).path.parent))
    done = subprocess.run(["klt", "sim", str(one), "--backend", "local", "--format", "json", "-o", str(out),
                           "--report-out", str(out / "report.json")], capture_output=True, text=True, cwd=REPO, env=env, check=False)
    print(f"klt sim exit {done.returncode}")
    try:
        rep = json.loads(done.stdout)
        for u in rep.get("units", []):
            print(u["id"], u["status"], u.get("exit_code"), u.get("duration_s"), u.get("diagnostics"))
    except ValueError:
        print(done.stderr[-2000:])
    return done.returncode


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def load_wave(unit_dir: Path) -> tuple[list[float], list[float]]:
    return tw.load_wrdata(unit_dir / "mdi.txt", 1)


def grade_unit(bench: str, unit_dir: Path, measurements: dict[str, float]) -> dict:
    """One unit's graded result: scalars, the row verdicts, first emission."""
    result: dict = {"measurements": measurements}
    if bench == "mlt3":
        limits = tw.Limits.load()
        t, v = load_wave(unit_dir)
        metrics = tw.measure(t, v, levels=limits.levels, band=limits.band, low_pct=limits.low_pct,
                             high_pct=limits.high_pct, ui=limits.ui_s, hold_uis=limits.hold_uis)
        verdict = tw.grade(metrics, limits)
        first = metrics.holds[0] if metrics.holds else None
        result.update({
            "row9": {"passed": not [f for f in verdict.failures if f.startswith(f"row {limits.row('peak')}")],
                     "failures": [f for f in verdict.failures if f.startswith(f"row {limits.row('peak')}")],
                     "peak_pos": metrics.peak_pos, "peak_neg": metrics.peak_neg,
                     "holds": [{"t": h.t_sample, "v": h.value} for h in metrics.holds]},
            "row11": {"passed": not [f for f in verdict.failures if f.startswith(f"row {limits.row('symmetry')}")],
                      "failures": [f for f in verdict.failures if f.startswith(f"row {limits.row('symmetry')}")],
                      "symmetry_pct": metrics.symmetry_pct},
            "row12": {"passed": not [f for f in verdict.failures if f.startswith(f"row {limits.row('rise_fall')}")],
                      "failures": [f for f in verdict.failures if f.startswith(f"row {limits.row('rise_fall')}")],
                      "rise_min": min(metrics.rises, default=None), "rise_max": max(metrics.rises, default=None),
                      "fall_min": min(metrics.falls, default=None), "fall_max": max(metrics.falls, default=None),
                      "mismatch": metrics.edge_mismatch},
            "first_emission": None if first is None else {"t": first.t_sample, "peak": abs(first.value),
                                                          "in_window": limits.peak_min_v <= abs(first.value) <= limits.peak_max_v},
            "limits_status": verdict.limits_status,
        })
    elif bench == "10baset":
        limits = tw.Limits10.load()
        t, v = load_wave(unit_dir)
        verdict = tw.grade_waveform_10baset(t, v, limits)
        m = verdict.metrics
        first = m.all_samples[0] if m.all_samples else None
        result.update({
            "row14": {"passed": verdict.passed, "failures": verdict.failures, "peak_pos": m.peak_pos,
                      "peak_neg": m.peak_neg, "n_halfbits": len(m.halfbits), "n_pulses": len(m.pulses),
                      "pulse": "none scored" if not m.pulses else ", ".join(f"{h.value:.4g} V" for h in m.pulses),
                      "pulse_samples": [{"t": h.t_sample, "v": h.value, "width": h.duration} for h in m.pulses],
                      "worst": m.worst},
            "first_emission": None if first is None else {"t": first.t_sample, "peak": abs(first.value),
                                                          "in_window": limits.peak_min_v <= abs(first.value) <= limits.peak_max_v},
            "limits_status": verdict.limits_status,
        })
    return result


def grade_trim(measurements: dict[str, float]) -> dict[str, tw.VerdictTrim]:
    limits = tw.LimitsTrim.load()
    out = {}
    for mode in ("100", "10"):
        sweep = tw.TrimSweep(mode, [measurements[f"c{mode}_{c}_pos"] for c in range(64)],
                             [measurements[f"c{mode}_{c}_neg"] for c in range(64)])
        out[mode] = tw.grade_trim(sweep, limits, guard_frac=GUARD_FRAC)
    return out


def fmt(x, digits: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{digits}g}"


def fleet_summary(fleet: dict) -> dict | None:
    """The portable part of a fleet report: unit counts and the distinct shard
    errors. ``None`` when no grid was submitted from this tree."""
    if not fleet:
        return None
    shards = fleet.get("environment", {}).get("remote", {}).get("shards", [])
    return {"status": fleet.get("status"), "submitted": fleet.get("unit_count"), "passed": fleet.get("passed"),
            "errored": fleet.get("errored"), "timed_out": fleet.get("timed_out"),
            "shards": [{"job_id": sh.get("job_id"), "state": sh.get("state"),
                        "error": sh.get("remote", {}).get("error")} for sh in shards]}


def grid_lines(summary: dict | None, units: dict[str, dict]) -> list[str]:
    """Status of the fleet grid and of the local debug points, kept apart."""
    if summary is None:
        grid = "not submitted for this record. The 45-point grid is pending, not passed."
    else:
        errors = [sh["error"] for sh in summary["shards"] if sh["error"]]
        refused = sum("shared vCPU budget exceeded" in e for e in errors)
        grid = (f"{summary['status']}: {summary['submitted']} submitted / {summary['passed']} passed / "
                f"{summary['errored']} errored / {summary['timed_out']} timed out; "
                f"{len(errors)} of {len(summary['shards'])} shards reported an error, "
                f"{refused} of them the shared vCPU budget")
    local = sum(res["status"].startswith("local") for res in units.values())
    return [f"- **Fleet grid**: {grid}",
            f"- **Units tabulated below**: {len(units)}, of which {local} are single local debug points"]


def write_record(fleet: dict, units: dict[str, dict], codes_path: Path | None, note: str | None = None) -> Path:
    git = report_mod_git()
    when = dt.datetime.now(dt.timezone.utc)
    record_id = report.format_record_id(git["short"], when)
    status = fleet.get("status")
    env = fleet.get("environment", {})
    remote = env.get("remote", {})
    summary = fleet_summary(fleet)
    lines = [f"# TX line driver -- schematic evidence ({record_id})", "",
             *([f"- **Note**: {note}"] if note else []),
             *grid_lines(summary, units),
             f"- **Evidence class**: schematic (pre-layout) -- scores no spec row (spec section 2.3); the spec and the limits are `proposed`",
             f"- **DUT**: design/netlist/tx_line_driver.spice (klt netlist --block export of design/tx_line_driver.sch), sha256 {sha256_file(REPO / 'design/netlist/tx_line_driver.spice')[:16]}",
             f"- **Bias**: IDEAL reference currents ({I_REF100} into iref100, {I_REF10} into iref10, one live per mode; gen_benches.py); the bias generator is out of scope",
             f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
             f"- **Trim codes**: {'per-corner provisioned codes from ' + str(codes_path) if codes_path else 'nominal code 32 in both modes'}",
             f"- **Provisioning guard band**: {GUARD_FRAC:g} of each half-window (rows 9 and 14) reserved for drift",
             "", "## Row 10 -- trim sweep (all 64 codes, both modes, into the section 4.2 load)", "",
             "| corner | T | VDD | mode | monotonic | range below / above nominal | largest step | code (27 C / 3.30 V) | verdict |", "|---|---|---|---|---|---|---|---|---|"]
    for uid, res in sorted(units.items()):
        if not uid.startswith("trim_") or "fault" in res:
            continue
        pt = res["point"]
        for mode, v in res["trim"].items():
            lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode} | {'yes' if v['monotonic'] else 'NO'} | "
                         f"{100 * v['range_low_frac']:.1f} % / {100 * v['range_high_frac']:.1f} % | {100 * v['largest_step_frac']:.2f} % | "
                         f"{'--' if v['code'] is None else v['code']} | {'pass' if v['passed'] else 'FAIL'} |")
    lines += ["", "## Rows 9, 11, 12 -- 100BASE-TX MLT-3 traffic (45-point grid)", "",
              "| corner | T | VDD | code | +1 peak | -1 peak | sym | rise min/max | fall min/max | mismatch | first emission | row 9 | row 11 | row 12 |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for uid, res in sorted(units.items()):
        if not uid.startswith("mlt3_") or "row9" not in res or "fault" in res:
            continue
        pt, r9, r11, r12, fe = res["point"], res["row9"], res["row11"], res["row12"], res["first_emission"]
        e = lambda x: f"{1e9 * x:.2f}" if x is not None else "n/a"  # noqa: E731
        lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['code']} | {fmt(r9['peak_pos'])} | {fmt(r9['peak_neg'])} | "
                     f"{fmt(r11['symmetry_pct'])} % | {e(r12['rise_min'])} / {e(r12['rise_max'])} ns | {e(r12['fall_min'])} / {e(r12['fall_max'])} ns | "
                     f"{e(r12['mismatch'])} ns | {'n/a' if fe is None else fmt(fe['peak']) + ' V' + ('' if fe['in_window'] else ' OUT')} | "
                     f"{'pass' if r9['passed'] else 'FAIL'} | {'pass' if r11['passed'] else 'FAIL'} | {'pass' if r12['passed'] else 'FAIL'} |")
    lines += ["", "## Row 14 -- 10BASE-TX Manchester data and NLP", "",
              "A link pulse is one excursion from idle back to idle, sampled 50 ns into it; data half-bits are sampled 25 ns into each and are never pulses (grader of this record).", "",
              "| corner | T | VDD | code | + half-bits | - half-bits | half-bits | NLP sample | first emission | row 14 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for uid, res in sorted(units.items()):
        if not uid.startswith("10baset_") or "row14" not in res or "fault" in res:
            continue
        pt, r14, fe = res["point"], res["row14"], res["first_emission"]
        lines.append(f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {res['code']} | {fmt(r14['peak_pos'])} | {fmt(r14['peak_neg'])} | "
                     f"{r14['n_halfbits']} | {r14['pulse']} | "
                     f"{'n/a' if fe is None else fmt(fe['peak']) + ' V' + ('' if fe['in_window'] else ' OUT')} | {'pass' if r14['passed'] else 'FAIL'} |")
    lines += ["", "## Row 26 -- signed terminal voltages in normal traffic (6 V devices at the pins)", "",
              f"Extrema over the whole run of each unit (the disabled period adds none). Limits: |VGS|, |VGD| <= 6.0 V; |VDS| <= 6.6 V. Output compliance: VDS min minus (VGS max minus VTH), VTH = {NFET06_VTH0:g} V (the unit's tt / 27 C operating point); above 0 V the sink stays in saturation, and it is a screen, not a row.", "",
              "| bench | corner | T | VDD | device | VGS max | VGD max | VGD min | VDS max | VDS min | compliance | within limits |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    compliance = []
    for uid, res in sorted(units.items()):
        if uid.startswith("trim_") or "ungraded" in res or "fault" in res:
            continue
        pt, m = res["point"], res["measurements"]
        mode = "100" if uid.startswith("mlt3_") else "10"
        for pol, pin in (("p", "p"), ("n", "n")):
            g = lambda k: m.get(f"{k}{mode}{pol}_max", m.get(f"{k}{mode}{pol}_min"))  # noqa: E731
            vgd_max, vgd_min, vds_max, vds_min = g("vgd"), m.get(f"vgd{mode}{pol}_min"), g("vds"), m.get(f"vds{mode}{pol}_min")
            ok = (g("vgs") or 0) <= 6.0 and (vgd_max or 0) <= 6.0 and (vgd_min or 0) >= -6.0 and (vds_max or 0) <= 6.6 and (vds_min or 0) >= -0.3
            vds_min = m.get(f"vds{mode}{pol}_min")
            margin = None if vds_min is None or g("vgs") is None else vds_min - (g("vgs") - NFET06_VTH0)
            if margin is not None:
                compliance.append((pt["vdd"], margin, uid, f"{mode}-mode {pol}"))
            lines.append(f"| {uid.split('_')[0]} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {mode}-mode {pol} sink | {fmt(g('vgs'))} | {fmt(vgd_max)} | {fmt(vgd_min)} | "
                         f"{fmt(vds_max)} | {fmt(vds_min)} | {fmt(margin)} V{' (negative: out of saturation)' if margin is not None and margin < 0 else ''} | {'yes' if ok else 'NO'} |")
    if compliance:
        lines += ["", "Output compliance by supply (the smallest margin over the grid at each rail):", ""]
        for vdd in sorted({c[0] for c in compliance}):
            worst = min((c for c in compliance if c[0] == vdd), key=lambda c: c[1])
            lines.append(f"- {vdd:g} V: {fmt(worst[1])} V ({worst[3]} sink, {worst[2]}); {sum(1 for c in compliance if c[0] == vdd and c[1] < 0)} of "
                         f"{sum(1 for c in compliance if c[0] == vdd)} sinks below 0 V")
    dis = [(uid, max(abs(res["measurements"].get("mdi_dis_pos", 0)), abs(res["measurements"].get("mdi_dis_neg", 0))))
           for uid, res in units.items() if "mdi_dis_pos" in res["measurements"]]
    lines += ["", "## TX disabled (en low, before the first emission)", "",
              f"Bound: |MDI| <= 10 mV. Reason: 30x below the 300 mV excursion the 10BASE-T receiver rejects (row 19) and far under the 0.20 Vpp signal-detect de-assert threshold (row 18), so a disabled driver cannot be taken for a link. "
              + (f"Measured maximum {1e3 * max(d for _, d in dis):.3g} mV over {len(dis)} units." if dis else "Not measured."), ""]
    lines += ["", "## Negative controls (one fault planted at tt / 27 C / 3.30 V)", "",
              "Each faulted unit is graded beside the unfaulted unit of the same bench and point, its baseline. A control counts when the baseline passes the check and the faulted unit fails it.", "",
              "| control | fault | check | baseline | faulted | failure |", "|---|---|---|---|---|---|"]
    lines += control_lines(units)
    fails = []
    for uid, res in units.items():
        if "ungraded" in res:
            fails.append(f"- {uid}: {res['ungraded']}")
        for row in ("row9", "row11", "row12", "row14"):
            if row in res and not res[row]["passed"]:
                fails.append(f"- {uid}: {row}: " + "; ".join(res[row]["failures"][:3]))
        if "trim" in res:
            for mode, v in res["trim"].items():
                if not v["passed"]:
                    fails.append(f"- {uid}: row 10 mode {mode}: " + "; ".join(v["failures"][:3]))
    lines += ["## Failures", ""] + (fails or ["None."])
    lines += ["", "## Still missing for each row", "",
              "- Rows 9, 10, 14: the extra 36 M81 points (res_ff, res_ss, mimcap_ff, mimcap_ss -- they matter once the bias generator's resistors exist), 200-draw mismatch Monte Carlo at every point, the section 4.2-4.3 load and transformer tolerance endpoints, and any extracted netlist.",
              "- Row 11: mismatch Monte Carlo (the sink and reference units are drawn from the same corner here).",
              "- Row 12: the turn-on ends in the clamp's knee and the turn-off is a linear ramp; the pre-driver is sized to match them (issue #54) and the mismatch is graded and reported over the grid, not waived.",
              "- Row 13 (jitter), row 15 (10BASE-TX edge and jitter screening), row 16, row 23 and row 27: no bench in this record.",
              "- Row 26: fault and power-sequencing cases of section 6.6 (open, shorted, +/-20 % line-side load; reset and power-up ordering) -- normal traffic only here -- and the pre-driver's 3.3 V devices are not tabulated.",
              "- FLP: not scored (an NLP is); the Clause 14 waveform mask and fixture are not modelled.",
              "- The bias generator: an ideal reference current stands in, so process spread enters only through the mirror ratio.",
              ""]
    RECORDS.mkdir(parents=True, exist_ok=True)
    md = RECORDS / f"{record_id}.md"
    md.write_text("\n".join(lines))
    js = RECORDS / f"{record_id}.json"
    js.write_text(json.dumps({"record_id": record_id, "status": status, "remote": remote, "git": git, "note": note,
                              "guard_frac": GUARD_FRAC, "units": units, "fleet": summary},
                             indent=1, default=str) + "\n")
    return md


def control_lines(units: dict[str, dict]) -> list[str]:
    """One line per faulted unit: the check it plants its fault under, the
    baseline's verdict on it and the faulted unit's."""
    out = []
    for uid, res in units.items():
        fault = res.get("fault")
        if not fault:
            continue
        base = units.get(res["baseline"], {})
        if fault == "p_current_0.95":
            what, check, key = "every 100-mode p sink at 0.95x its current", "row 11 (symmetry 98-102 %)", "row11"
        else:
            what, check, key = "100-mode trim bit 5 held at 1", "row 10 monotonicity alone", "trim"
        if key not in res or key not in base:
            out.append(f"| {uid} | {what} | {check} | {res['status']} | {res['status']} | not graded (baseline {base.get('status', 'missing')}) |")
            continue
        if key == "trim":
            # Graded on monotonicity alone: the unfaulted ladder does not meet
            # the row 10 range (record 20261224-140729), so a whole-row verdict
            # could not attribute the failure to the fault.
            b, r = base[key]["100"], res[key]["100"]
            base_ok, fault_ok = b["monotonic"], r["monotonic"]
            btext = f"{'pass' if b['passed'] else 'FAIL'}, range {100 * b['range_low_frac']:.1f} % / {100 * b['range_high_frac']:.1f} %, monotonic {'yes' if b['monotonic'] else 'no'}"
            rtext = f"{'FAIL' if not r['passed'] else 'pass'}, range {100 * r['range_low_frac']:.1f} % / {100 * r['range_high_frac']:.1f} %, monotonic {'yes' if r['monotonic'] else 'NO'}"
        else:
            b, r = base[key], res[key]
            btext = f"{'pass' if b['passed'] else 'FAIL'}, {fmt(b['symmetry_pct'])} %"
            rtext = f"{'FAIL' if not r['passed'] else 'pass'}, {fmt(r['symmetry_pct'])} %"
            base_ok, fault_ok = b["passed"], r["passed"]
        shown = "yes" if base_ok and not fault_ok else ("NO: the baseline does not pass" if not base_ok else "NO: the fault is not caught")
        out.append(f"| {uid} | {what} | {check} | {btext} | {rtext} | {shown}: {'; '.join(r['failures'][:2]) or 'none'} |")
    return out


def report_mod_git() -> dict:
    return report.git_provenance(REPO)


def collect(codes_path: Path | None, note: str | None = None) -> int:
    """Grade every unit under OUT and write the record."""
    report_path = BUILD / "fleet-report.json"
    fleet = json.loads(report_path.read_text()) if report_path.exists() else {}
    status_by_id = {u["id"]: u["status"] for u in fleet.get("units", [])}
    units: dict[str, dict] = {}
    for uid, meta in json.loads((BUILD / "units.json").read_text()).items():
        bench = meta["bench"]
        # A fleet unit lands in OUT/<id>; a `local` debug point in _build/local-<id>/<id>.
        unit_dir = next((d for d in (OUT / uid, BUILD / f"local-{uid}" / uid) if (d / "stdout.bin").exists()), OUT / uid)
        if unit_dir.parent.name == f"local-{uid}":
            local = json.loads((unit_dir.parent / "report.json").read_text())
            status_by_id[uid] = f"local ({local['units'][0]['status']})"
        stdout = unit_dir / "stdout.bin"
        text = stdout.read_bytes().decode("utf-8", errors="replace") if stdout.exists() else ""
        measurements = runner.parse_measurements(text)
        point = meta["point"]
        res = {"bench": bench, "point": {"corner": point["corner"], "temp_c": point["temp_c"], "vdd": point["vdd"]},
               "code": meta["params"].get("code100" if bench == "mlt3" else "code10"),
               "measurements": measurements, "status": status_by_id.get(uid, "missing"), "where": str(unit_dir.relative_to(REPO))}
        if meta.get("fault"):
            res["fault"], res["baseline"] = meta["fault"], meta["baseline"]
        if not stdout.exists():
            continue
        # A unit that ran and yielded nothing to grade is reported, never dropped.
        if not measurements or (bench != "trim" and not (unit_dir / "mdi.txt").exists()):
            res["ungraded"] = "ran but produced no gradable measurements"
        elif bench == "trim":
            res["trim"] = {mode: v.as_dict() for mode, v in grade_trim(measurements).items()}
        else:
            res.update(grade_unit(bench, unit_dir, measurements))
        units[uid] = res
    md = write_record(fleet, units, codes_path, note)
    print(f"wrote {md}")
    codes = {}
    for uid, res in units.items():
        if uid.startswith("trim_") and "trim" in res and res["point"]["temp_c"] == 27 and abs(res["point"]["vdd"] - 3.3) < 1e-9:
            codes[res["point"]["corner"]] = {mode: v["code"] for mode, v in res["trim"].items()}
    if codes:
        (BUILD / "codes.json").write_text(json.dumps(codes, indent=1) + "\n")
        print(f"provisioned codes (27 C / 3.30 V) -> {BUILD / 'codes.json'}: {codes}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "submit", "collect", "local"])
    ap.add_argument("--codes", type=Path, help="per-corner provisioned codes (from collect)")
    ap.add_argument("--benches", help="for `stage`: a comma-separated subset of mlt3,10baset,trim")
    ap.add_argument("--note", help="for `collect`: a line for the record, e.g. what it supersedes and why")
    ap.add_argument("unit", nargs="?", help="unit id for `local`")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.command == "stage":
        codes = json.loads(args.codes.read_text()) if args.codes else None
        benches = args.benches.split(",") if args.benches else None
        if benches and set(benches) - set(BENCHES):
            raise SystemExit(f"unknown bench in --benches {args.benches!r}; known: {', '.join(BENCHES)}")
        request, stage_dir = stage(codes, benches)
        print(f"staged {len(json.loads(request.read_text())['decks'])} decks in {stage_dir}; request {request}")
        return 0
    if args.command == "submit":
        return submit(BUILD / "tx-line-driver.request.json")
    if args.command == "local":
        return run_local(args.unit)
    return collect(args.codes, args.note)


if __name__ == "__main__":
    sys.exit(main())
