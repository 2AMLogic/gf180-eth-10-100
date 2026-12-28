#!/usr/bin/env python3
"""Stage, run and grade the row 15 edge and jitter bench (issue #133).

  stage    compose one deck per unit (sim/harness/runner.compose_deck,
           relocated by sim/harness/batch.relocate) and the `klt sim` request
  submit   `klt sim <request> --backend batch --wait-for-capacity 600`
  collect  grade every unit with sim/measure/tx_waveform.py's row 15 grader
           and write the append-only record under records/
  local    one unit on this host (a debug point, never a grid)

Units: the five benches of sim/tx-edge-10baset/gen_benches.py (a frame of
each of the four 1024-bit payloads, and the link pulses) at five M45 points
-- tt / 27 C / 3.30 V, ff / -40 C / 3.63 V, ss / 125 C / 2.97 V, fs / 27 C /
3.30 V and sf / 27 C / 3.30 V -- each with the 10-mode trim code its process
corner was provisioned at 27 C / 3.30 V. At tt / 27 C / 3.30 V three more
beside them: the pseudorandom frame with every rising MDI edge delayed 6 ns
in the stimulus (the control: the same grader must call it a miss and find
about 6 ns more jitter), and the pseudorandom frame and the link pulses run
with the time step halved (no reported result may move by more than the
tolerance the record states). The other 40 points of M45 are not run.

  python3 sim/tx-edge-10baset/campaign.py stage
  python3 sim/tx-edge-10baset/campaign.py submit
  python3 sim/tx-edge-10baset/campaign.py collect [--note TEXT]
  python3 sim/tx-edge-10baset/campaign.py local <unit-id>
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import importlib.util
import json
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
sys.path.insert(0, str(HERE))

import stimulus as st  # noqa: E402

# Other campaigns have a gen_benches.py too (and sim/tests/test_rx_front_end.py
# imports one by that name): load this one under its own name.
_gb_spec = importlib.util.spec_from_file_location("tx_edge_gen_benches", HERE / "gen_benches.py")
gb = importlib.util.module_from_spec(_gb_spec)
_gb_spec.loader.exec_module(gb)
from harness import batch, report, runner  # noqa: E402
from harness import pdk as pdk_mod  # noqa: E402
from harness import testbench as tb_mod  # noqa: E402
from harness.corners import PvtPoint, resolve_corners  # noqa: E402
from measure import tx_waveform as tw  # noqa: E402

BUILD = HERE / "_build"
STAGE = BUILD / "stage"
OUT = BUILD / "fleet"
RECORDS = HERE / "records"
#: (per-unit timeout s, decks per fleet job, decks run at once on a job's
#: instance). A frame of 1024 bits takes about 80 s here; the timeout is
#: 15x that. 16 decks in two waves of 8 x 1200 s fit the 3600 s whole-job bound.
UNIT_TIMEOUT_S, DECKS_PER_JOB, POOL = 1200, 16, 8
JOB_TIMEOUT_S = 3600
MAX_CONCURRENT_JOBS = 2
#: The five M45 points: nominal, the fast and the slow extreme, and the two
#: mixed process corners at nominal temperature and supply, where the
#: pre-driver's CMOS edges are skewed one way and its sinks the other.
POINTS = (("tt", 27.0, 3.3), ("ff", -40.0, 3.63), ("ss", 125.0, 2.97), ("fs", 27.0, 3.3), ("sf", 27.0, 3.3))
#: The row 10 trim record of the DUT this screen drives. Its IDEAL-bias codes
#: are used (the benches drive an ideal reference current): the 10-mode code
#: provisioned per process corner at 27 C / 3.30 V. ``stage`` refuses a record
#: taken on another DUT.
TRIM_RECORD = SIM / "tx-line-driver" / "records" / "20261228-084333-d2f2dca.json"
TRIM = json.loads(TRIM_RECORD.read_text())
CODES = {corner: pair["10"] for corner, pair in TRIM["codes"]["ideal"].items()}
TRIM_RECORD_NAME = str(TRIM_RECORD.relative_to(REPO))
DUT = REPO / "design" / "netlist" / "tx_line_driver.spice"
#: DUT edits since the trim record that cannot move a simulated result, as
#: (current, at the trim record): the PDK's 3.3 V- and 6.0 V-area 1 kohm poly
#: resistor subcircuits differ in name only (the layout marker is Dualgate).
SAME_MODEL_RENAMES = ((b" ppolyf_u_1k_6p0 ", b" ppolyf_u_1k "),)
CONTROL_POINT = ("tt", 27.0, 3.3)
#: The control: the pseudorandom frame with every rising MDI edge delayed.
CONTROL_BENCH, CONTROL_FAULT, RISE_DELAY_NS = "prbs", "rise6", 6.0
#: The tt units re-run with the time step halved.
HALF_STEP = ("prbs", "link")
#: What no reported result may move by when the time step is halved.
DT_TOLERANCE_S = 0.5e-9
PEAK_TOLERANCE_V = 0.01
PDK_REL = "gf180mcuD"
#: The benches' ideal 10BASE-TX reference current (sim/tx-line-driver/gen_benches.py).
I_REF10 = "6.0 mA"
#: Threshold voltage of the 6 V NMOS unit (W=50u L=2u) at tt / 27 C, for the
#: saturation screen of the row 26 table (sim/tx-line-driver/campaign.py).
NFET06_VTH0 = 0.70
NS = 1e-9


def point(spec: tuple[str, float, float]) -> PvtPoint:
    return PvtPoint(resolve_corners([spec[0]])[0], spec[1], spec[2])


def uid(bench: str, pt: PvtPoint) -> str:
    return f"edge_{bench}_{pt.corner_id}"


def plan() -> list[tuple[str, str, PvtPoint, dict]]:
    """``(unit id, bench, point, extras)`` of every unit, in order."""
    out = [(uid(bench, point(p)), bench, point(p), {}) for bench in gb.BENCHES for p in POINTS]
    base = point(CONTROL_POINT)
    out += [(f"{uid(bench, base)}_dt", bench, base, {"dt": True, "baseline": uid(bench, base)}) for bench in HALF_STEP]
    out.append((f"{uid(CONTROL_BENCH, base)}_{CONTROL_FAULT}", CONTROL_BENCH, base,
                {"fault": CONTROL_FAULT, "baseline": uid(CONTROL_BENCH, base)}))
    return out


def halved_step(analyses: list[str]) -> list[str]:
    """The analyses with the transient's step (tstep and tmax) halved."""
    out = []
    for line in analyses:
        parts = line.split()
        if parts[0] != "tran":
            out.append(line)
            continue
        tstep, tstop, tstart, tmax = parts[1:]
        out.append(f"tran {float(tstep.rstrip('n')) / 2:g}n {tstop} {tstart} {float(tmax.rstrip('n')) / 2:g}n")
    return out


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trim_applies() -> bool:
    """Whether the trim record's codes were taken on this DUT, or on one that
    differs from it only by ``SAME_MODEL_RENAMES``."""
    data = DUT.read_bytes()
    for current, at_trim in SAME_MODEL_RENAMES:
        data = data.replace(current, at_trim)
    return hashlib.sha256(data).hexdigest() == TRIM["dut_sha256"]


def stage() -> Path:
    """Compose every deck into STAGE and write the request and the unit index."""
    pdk = pdk_mod.find_pdk(SIM)
    if pdk.variant != PDK_REL:
        raise SystemExit(f"the PDK found is {pdk.variant}, not {PDK_REL} as the request names")
    if not trim_applies():
        raise SystemExit(f"{TRIM_RECORD_NAME} was taken on another DUT: its trim codes do not apply")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    files: dict[str, Path] = {}
    benches = {}
    for bench, experiment in gb.BENCHES.items():
        tb = tb_mod.load(SIM / experiment / "testbench")
        # The committed fragment must be what the RTL transmits now: a bench
        # edited by hand, or an encoder changed since, stops here.
        if st.parse_fragment(tb.captured_netlist().decode()) != gb.pattern(bench)[0]:
            raise SystemExit(f"{experiment}: the committed fragment is not the encoder's output; run gen_benches.py")
        benches[bench] = tb
        for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
            if path.name not in files:
                (STAGE / path.name).write_bytes(data)
                files[path.name] = path
            elif (STAGE / path.name).read_bytes() != data:
                raise SystemExit(f"conflicting staged inputs named {path.name}")
    decks, units = [], {}
    for unit, bench, pt, extra in plan():
        tb = benches[bench]
        variant = dataclasses.replace(tb, params={**tb.params, "code10": CODES[pt.corner.name]})
        analyses = variant.analyses
        if extra.get("dt"):
            variant = dataclasses.replace(variant, analyses=halved_step(analyses))
        deck = batch.with_scalars(runner.compose_deck(variant, pdk, pt, num_threads=1), tb.measure)
        if extra.get("fault") == CONTROL_FAULT:
            pon, non = st.sources(gb.pattern(bench)[0], rise_delay_ns=RISE_DELAY_NS)
            lines = [st.pwl("Vpon", "pon", pon) if line.startswith("Vpon ") else
                     st.pwl("Vnon", "non", non) if line.startswith("Vnon ") else line for line in tb.captured_netlist().decode().splitlines()]
            name = f"{tb.netlist.stem}_{CONTROL_FAULT}.spice"
            (STAGE / name).write_text("\n".join(lines) + "\n")
            files[name] = STAGE / name
            if f'"{tb.include_path}"' not in deck:
                raise SystemExit(f"{unit}: the deck does not include the fragment by its path")
            deck = deck.replace(f'"{tb.include_path}"', f'"{STAGE / name}"')
        try:
            deck, included = batch.relocate(deck, pdk, {str(path): name for name, path in files.items()})
        except batch.BatchError as exc:
            raise SystemExit(f"{unit}: {exc}") from None
        deck_path = STAGE / f"{unit}.spice"
        deck_path.write_text(deck)
        tran = next(line for line in variant.analyses if line.startswith("tran ")).split()
        units[unit] = {"bench": bench, "experiment": gb.BENCHES[bench], "point": pt.as_dict(), "params": dict(variant.params),
                       "dt_ns": float(tran[1].rstrip("n")), "deck_sha256": sha256_file(deck_path),
                       "includes": {name: sha256_file(STAGE / name) for name in included},
                       "fragment_sha256": tb.netlist_sha256, **extra}
        decks.append({"id": unit, "deck": f"stage/{unit}.spice", "outputs": ["mdi.txt", batch.SCALARS], "timeout_s": UNIT_TIMEOUT_S})
    request = {"backend": "batch", "models": {"pdk": PDK_REL}, "decks": decks,
               # No ``options.threads_per_worker``: the fleet runner image (klt 0.10.0) predates it and
               # refuses the submit; the decks pin ngspice to one thread through ``ngspice_init`` instead.
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": POOL, "ngspice_init": ["set num_threads=1"]},
               "batch": {"job_timeout_s": JOB_TIMEOUT_S}}
    path = BUILD / "tx-edge-10baset.request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    return path


def submit(request_path: Path) -> int:
    code, _ = batch.run_fleet(
        request_path, REPO, outdir=OUT, report_path=BUILD / "fleet-report.json",
        transcript=BUILD / "fleet-transcript.log", stdout_path=BUILD / "fleet-stdout.json",
        job_flags=("--max-units-per-job", str(DECKS_PER_JOB), "--max-concurrent-jobs", str(MAX_CONCURRENT_JOBS)))
    return code


def run_local(unit: str) -> int:
    """One debug point locally (allowed: a single unit, never a grid)."""
    return batch.run_local(BUILD / "tx-edge-10baset.request.json", unit, cwd=REPO)


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

def launches_of(bench: str) -> list[float]:
    """The times, in seconds, at which a bench's stream enables the driver:
    a frame's start, or each link pulse's launch."""
    steps = st.parse_fragment((SIM / gb.BENCHES[bench] / "testbench" / f"{gb.BENCHES[bench].replace('-', '_')}.spice").read_text())
    return [steps[0][0] * NS] + [t * NS for (_, _, before), (t, _, en) in zip(steps, steps[1:]) if en and not before]


def schedule_of(bench: str) -> list[tuple[float, str]]:
    """The nominal edges a bench launches, in seconds, from its committed
    fragment: the grid its data crossings are measured against."""
    steps = st.parse_fragment((SIM / gb.BENCHES[bench] / "testbench" / f"{gb.BENCHES[bench].replace('-', '_')}.spice").read_text())
    return [(when * NS, kind) for when, kind in st.edges(steps)]


def stop_time(deck: str) -> float:
    """The end, in seconds, of the one transient a deck asks for."""
    stops = re.findall(r"(?m)^\s*tran\s+\S+\s+([0-9.]+)n(?:\s|$)", deck)
    if len(stops) != 1:
        raise ValueError("the deck does not request exactly one transient stop time in ns")
    return float(stops[0]) * NS


def grade(bench: str, mdi: Path, limits: tw.LimitsTiming, digest: str, stop_s: float) -> dict:
    """One unit's row 15 verdict from its MDI trace, which must reach ``stop_s``."""
    t, v = tw.load_wrdata(mdi, 1, expected_sha256=digest)
    # A simulator that stops early can still exit 0 with a well-formed trace.
    if t[-1] < stop_s - 1e-12:
        raise ValueError(f"MDI waveform stopped at {t[-1] / NS:.3f} ns, before the requested {stop_s / NS:.3f} ns")
    if bench == "link":
        # A trace that only goes up rests at its bottom level: the idle is
        # named as the middle of +/- the pulse peak.
        peak = max(v)
        return tw.grade_10baset_timing(tw.measure_pulse_timing(t, v, limits, levels=[-peak, peak]), limits).as_dict()
    return tw.grade_10baset_timing(tw.measure_frame_timing(t, v, limits, schedule_of(bench)), limits).as_dict()


def read_report(path: Path) -> dict:
    """An absent or unreadable simulator report supplies no passing units."""
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def verified_receipt(unit: str, meta: dict, tree: Path, reported: dict | None) -> dict:
    """Match the completed simulation to the staged deck, trim code and DUT."""
    receipt = json.loads((tree / "unit.json").read_text())
    key, result = receipt["key"], receipt["result"]
    deck = STAGE / f"{unit}.spice"
    data = deck.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    for entry in (reported, result):
        status, why = batch.unit_verdict(entry)
        if status != "ok" or entry.get("missing_outputs"):
            raise ValueError(why or "simulator reported missing outputs")
        if entry["id"] != unit or entry["deck_sha256"] != digest:
            raise ValueError("unit report does not match the staged deck")
    if key["deck"] != deck.name or key["deck_sha256"] != digest or meta.get("deck_sha256", digest) != digest:
        raise ValueError("unit receipt does not match the staged deck")

    deck_text = data.decode()
    code = meta["params"]["code10"]
    if code != CODES[meta["point"]["corner"]] or f".param code10={code}" not in deck_text.splitlines():
        raise ValueError("staged trim code differs from the deck or the provisioned code")
    includes = meta.get("includes")
    if includes is None:  # Older unit indexes recorded only the nominal fragment.
        names = (target.strip("\"'") for target in batch._SPICE_INCLUDE.findall(deck_text))
        includes = {name: sha256_file(STAGE / name) for name in names if not name.startswith("$PDK_ROOT/")}
    if includes != key["includes"] or any(sha256_file(STAGE / name) != value for name, value in includes.items()):
        raise ValueError("unit receipt does not match the staged includes")
    if includes.get(DUT.name) != sha256_file(DUT) or not trim_applies():
        raise ValueError("simulated DUT differs from the trim record or current netlist")
    fragment = SIM / meta["experiment"] / "testbench" / f"{meta['experiment'].replace('-', '_')}.spice"
    nominal = meta["fragment_sha256"]
    if sha256_file(fragment) != nominal or (not meta.get("fault") and includes.get(fragment.name) != nominal):
        raise ValueError("the grading stimulus differs from the staged fragment")
    return receipt


def verified_result(unit: str, meta: dict, tree: Path, reported: dict | None, limits: tw.LimitsTiming) -> dict:
    """Grade the waveform and read the measurements covered by the receipt."""
    receipt = verified_receipt(unit, meta, tree, reported)
    key = receipt["key"]
    outputs = receipt["output_sha256"]
    waveform_digest = outputs["mdi.txt"]
    if "mdi.txt" not in key["outputs"] or not isinstance(waveform_digest, str):
        raise ValueError("missing waveform in execution receipt")
    deck = (STAGE / f"{unit}.spice").read_text()  # the receipt's verified deck
    row15 = grade(meta["bench"], tree / "mdi.txt", limits, waveform_digest, stop_time(deck))
    verified = {"row15": row15, "deck_sha256": key["deck_sha256"], "includes": key["includes"], "mdi_sha256": waveform_digest}
    # Older workers do not hash stdout. The waveform can still be graded from
    # a legacy deck's receipt, but only a hashed stream can supply scalars.
    if batch.SCALARS in key["outputs"]:
        scalars = (tree / batch.SCALARS).read_bytes()
        if hashlib.sha256(scalars).hexdigest() != outputs[batch.SCALARS]:
            raise ValueError("scalar output does not match its execution receipt")
        verified["measurements"] = runner.parse_measurements(scalars.decode())
    elif stdout_digest := receipt["result"].get("stdout_sha256"):
        stdout = (tree / "stdout.bin").read_bytes()
        if hashlib.sha256(stdout).hexdigest() != stdout_digest or reported.get("stdout_sha256", stdout_digest) != stdout_digest:
            raise ValueError("stdout does not match its execution digest")
        verified["measurements"] = runner.parse_measurements(stdout.decode(errors="replace"))
    return verified


def reported_unit(report: dict, unit: str) -> dict | None:
    entries = report.get("units")
    if not isinstance(entries, list):
        return None
    matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("id") == unit]
    return matches[0] if len(matches) == 1 else None


def load_units(limits: tw.LimitsTiming, fleet: dict | None = None) -> dict[str, dict]:
    """Use a verified fleet trace first, then a verified local debug trace."""
    if fleet is None:
        fleet = read_report(BUILD / "fleet-report.json")
    units = {}
    for unit, meta in json.loads((BUILD / "units.json").read_text()).items():
        local = BUILD / f"local-{unit}"
        local_report = read_report(local / "report.json")
        errors = []
        for tree, run, source in ((OUT / unit, fleet, "fleet"), (local / unit, local_report, "local")):
            reported = reported_unit(run, unit)
            if reported is None and not tree.is_dir():
                continue
            try:
                verified = verified_result(unit, meta, tree, reported, limits)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                errors.append(f"{source}: {exc}")
                continue
            units[unit] = {**meta, **verified, "where": os.path.relpath(tree, REPO),
                           "status": "local (pass)" if source == "local" else "pass"}
            break
        else:
            if errors:
                units[unit] = {**meta, "status": "ungraded", "ungraded": "; ".join(errors)}
    return units


# ---------------------------------------------------------------------------
# record
# ---------------------------------------------------------------------------

fleet_summary = batch.fleet_summary


def fmt(x, digits: int = 4) -> str:
    return "n/a" if x is None else f"{x:.{digits}g}"


def ns(x, digits: int = 3) -> str:
    """A time in seconds as nanoseconds; ``n/a`` when unmeasured."""
    return "n/a" if x is None else f"{x / NS:.{digits}f}"


def capacity_retries(fleet: dict) -> str:
    """The capacity passes the fleet's shards needed before launch, when it reports them."""
    passes = ((fleet.get("environment") or {}).get("remote") or {}).get("capacity_retry_passes")
    if not passes:
        return ""
    waited = [f"shard {k} {v} pass(es)" for k, v in sorted(passes.items()) if v]
    return "; capacity: " + (", ".join(waited) + " of the 600 s wait before launch (batch_no_capacity, shared vCPU budget)" if waited else "every shard launched at once")


def grid_lines(fleet: dict, summary: dict | None, units: dict[str, dict]) -> list[str]:
    """Status of the fleet grid and of the local debug points, kept apart."""
    if summary is None:
        grid = "not submitted for this record. The points below are pending, not passed."
    else:
        errors = [sh["error"] for sh in summary["shards"] if sh["error"]]
        refused = sum("shared vCPU budget exceeded" in e for e in errors)
        grid = (f"{summary['status']}: {summary['submitted']} submitted / {summary['passed']} passed / "
                f"{summary['errored']} errored / {summary['timed_out']} timed out; "
                f"{len(errors)} of {len(summary['shards'])} shard(s) reported an error, "
                f"{refused} of them the shared vCPU budget; "
                + ", ".join(f"job {sh['job_id']} {sh['state']}" for sh in summary["shards"] if sh["job_id"])
                + capacity_retries(fleet))
    local = sum(res["status"].startswith("local") for res in units.values())
    graded = sum("row15" in res for res in units.values())
    return [f"- **Fleet grid**: {grid}",
            f"- **Units**: {graded} of {len(plan())} graded; {local} are single local debug points; "
            f"{sum('ungraded' in res for res in units.values())} could not be graded"]


METHOD = [
    "## Method",
    "",
    "- **Pattern**. Each frame is what `rtl/eth_10baset.v` transmits for its payload -- the preamble, the SFD, the 1024 payload bits and the 250 ns start-of-idle -- read from the RTL run in Icarus (`stimulus.py`, `encoder_tb.v`) and driven on `pon` / `non` as 1 ns ramps at the clock edges the RTL schedules them on. There is no second Manchester generator: `tx-line-driver/gen_benches.py::manchester_levels`, which sends a 1 as + then -, is not used. Level 1 is the positive MDI level (`non`), level 0 the negative one (`pon`), idle both low with the driver enabled. The committed fragments are checked against the golden model `verification/eth_10baset_model.py` (`encode_frame`) in `sim/tests/test_tx_edge_10baset.py`.",
    "- **Crossings counted for jitter**. Every 50 % crossing of a half-bit-to-half-bit transition of the frame: every Manchester transition from the first preamble bit's mid-cell (50 ns into the frame) to the entry into the start-of-idle where the last payload bit is a 0 (all-zero and alternating frames; the all-one and pseudorandom frames end on a 1 whose second half is already high, so there is no edge there). These are full steps between the two levels and their 50 % is the idle level. Not counted: the frame's **enter** edge (idle to the first half bit, launched at the cell boundary: the first preamble bit is a 1, whose first half is the negative level, so the line moves there 50 ns before its first Manchester transition) and its **leave** edge (the start-of-idle's end back to idle). Both are half steps whose 50 % is at a quarter of the swing, not Manchester transitions; their 10 %-90 % times are measured, graded against the 25 ns bound and tabulated apart. A crossing whose 50 % is within 12.5 ns of its nominal time is the scheduled pattern's; a trace with the wrong number of crossings, or one farther out, is refused.",
    "- **Frequency offset**. The measured 50 % times are fitted, least squares, with the line `t = t0 + T g` against each crossing's half-bit index `g` (its nominal time's distance from the frame's start, in 50 ns units). `T` is the fitted half bit (its departure from 50 ns is the frequency offset, in ppm) and `t0` the pattern's fixed delay; the residual of each crossing is its jitter and the reported figure is max - min of the residuals over the counted crossings. The clock here is ideal, so `T` should be 50 ns: the same spread is reported with `T` held at 50 ns (only the offset removed) to show what the fit did. The rising and the falling crossings' mean residuals are given apart: their difference is duty-cycle distortion, which the peak-to-peak figure includes.",
    "- **Rise and fall**. Every edge's 10 %-90 % time between its own two levels (spec section 2.4): the data crossings (full step) and the enter and leave edges (half step), each graded against 25 ns. The row's verdict is over all of them.",
    "- **Link pulses**. From the RTLs' own output while idle, apart from the data: the first fast link pulse of `rtl/eth_autoneg.v` (the burst's first clock pulse; the break-link time shortened to 200 ns so it comes early, the 100 ns width untouched) and a normal link pulse of `rtl/eth_10baset.v` (its period shortened to 2 us). The idle is taken as the middle of +/- the pulse peak, since a trace that only goes up rests at its bottom level. Each pulse's 50 % entry time, width and two edge times are recorded; its peak is the row 14 quantity and is not graded here.",
    "- **Control and time step**. The control is the pseudorandom frame at tt / 27 C / 3.30 V with every rising MDI edge (the `non` side turning on, `pon` off) delayed 6 ns in the stimulus, graded against the unshifted schedule by the same grader. The time-step check re-runs the pseudorandom frame and the link pulses at tt / 27 C / 3.30 V with the transient's step halved; the tolerance is "
    f"{ns(DT_TOLERANCE_S, 1)} ns on every reported time and {1e3 * PEAK_TOLERANCE_V:g} mV on the pulse peak.",
    "",
]


def frame_rows(units: dict[str, dict], patterns=st.PATTERNS) -> list[str]:
    lines = ["## Row 15 -- the four payload frames at five M45 points", "",
             "Rise and fall are the 10 %-90 % times of the data crossings, min / max over the frame; jitter is the peak-to-peak spread of their 50 % crossings about the fitted grid; `T` is the fitted half bit against 50 ns. The row's verdict is over the data crossings' rise and fall and the jitter, and the enter and leave edges' times (next table).", "",
             "| pattern | corner | T | VDD | code | bits | crossings | rise min / max | fall min / max | jitter p-p | T err | jitter, T fixed | rise / fall mean resid | row 15 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in POINTS:
        for pattern in patterns:
            res = units.get(uid(pattern, point(p)))
            pt = point(p).as_dict()
            code = res["params"]["code10"] if res and "row15" in res else "--"
            head = f"| {st.PATTERN_WORDS[pattern]} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {code} | 1024 |"
            if not res or "row15" not in res:
                lines.append(f"{head} -- | -- | -- | -- | -- | -- | -- | not graded ({(res or {}).get('status', 'missing')}) |")
                continue
            v = res["row15"]
            m = v["metrics"]
            fit, centred, e = m["fit"], m["centred"], m["edges"]["data"]
            edges = f"{ns(e['rise_min_s'])} / {ns(e['rise_max_s'])} ns | {ns(e['fall_min_s'])} / {ns(e['fall_max_s'])} ns"
            if fit is None:
                lines.append(f"{head} {e['n']} | {edges} | not measured | -- | -- | -- | {'pass' if v['passed'] else 'FAIL'} |")
                continue
            lines.append(f"{head} {e['n']} | {edges} | {ns(fit['jitter_pp_s'])} ns | {fit['period_err_ppm']:+.3g} ppm | "
                         f"{ns(centred['jitter_pp_s'])} ns | {ns(fit['rise_mean_s'])} / {ns(fit['fall_mean_s'])} ns | "
                         f"{'pass' if v['passed'] else 'FAIL'} |")
    return lines


def idle_rows(units: dict[str, dict]) -> list[str]:
    lines = ["", "## The edges to and from idle", "",
             "The frame's enter edge (idle to the negative level, a fall) and its leave edge (the start-of-idle back to idle, a fall): their 10 %-90 % times over their own half steps, their 50 % crossings' offsets from the nominal launch times, and the row 15 bound on the edge times. Neither is in the jitter fit.", "",
             "| pattern | corner | T | VDD | enter 10-90 % | enter 50 % after its launch | leave 10-90 % | leave 50 % after its launch | within 25 ns |",
             "|---|---|---|---|---|---|---|---|---|"]
    for p in POINTS:
        for pattern in st.PATTERNS:
            res = units.get(uid(pattern, point(p)))
            if not res or "row15" not in res:
                continue
            pt, m = res["point"], res["row15"]["metrics"]
            enter, leave = m["edges"]["enter"], m["edges"]["leave"]
            head = f"| {st.PATTERN_WORDS[pattern]} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V |"
            if not enter["n"] or not leave["n"]:
                lines.append(f"{head} -- | -- | -- | -- | not found |")
                continue
            ok = enter["fall_max_s"] <= 25e-9 and leave["fall_max_s"] <= 25e-9
            lines.append(f"{head} {ns(enter['fall_max_s'])} ns | {ns(m['enter_skew_s'])} ns | {ns(leave['fall_max_s'])} ns | "
                         f"{ns(m['leave_skew_s'])} ns | {'yes' if ok else 'NO'} |")
    return lines


def link_rows(units: dict[str, dict]) -> list[str]:
    lines = ["", "## Link pulses, apart from the data", "",
             "FLP: the first pulse of a fast link pulse burst (rtl/eth_autoneg.v); NLP: a normal link pulse (rtl/eth_10baset.v). 50 % entry is the pulse's rising 50 % crossing after its nominal launch time; width is between the 50 % crossings of its two edges (nominal 100 ns); the edges are 10 %-90 % of the idle-to-peak step. The peak is the row 14 quantity, given for context and not graded here.", "",
             "| corner | T | VDD | code | pulse | 50 % entry after launch | width | rise 10-90 % | fall 10-90 % | peak | edges within 25 ns |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in POINTS:
        res = units.get(uid("link", point(p)))
        if not res:
            continue
        pt = point(p).as_dict()
        code = res["params"]["code10"] if "row15" in res else "--"
        head = f"| {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | {code} |"
        if "row15" not in res:
            lines.append(f"{head} FLP, NLP | -- | -- | -- | -- | -- | not graded ({res.get('status', 'missing')}) |")
            continue
        pulses = res["row15"]["metrics"]["pulses"]
        for name, pulse, launch in zip(("FLP", "NLP"), pulses, launches_of("link"), strict=False):
            ok = pulse["enter_s"] <= 25e-9 and pulse["leave_s"] <= 25e-9
            lines.append(f"{head} {name} | {ns(pulse['t_enter'] - launch)} ns | {ns(pulse['width'])} ns | {ns(pulse['enter_s'])} ns | "
                         f"{ns(pulse['leave_s'])} ns | {fmt(pulse['peak_v'])} V | {'yes' if ok else 'NO'} |")
        for name in ("FLP", "NLP")[len(pulses):]:
            lines.append(f"{head} {name} | -- | -- | -- | -- | -- | not scored |")
    return lines


def control_rows(units: dict[str, dict]) -> list[str]:
    base = point(CONTROL_POINT)
    b, c = units.get(uid(CONTROL_BENCH, base)), units.get(f"{uid(CONTROL_BENCH, base)}_{CONTROL_FAULT}")
    lines = ["", "## Control: every rising MDI edge delayed 6 ns in the stimulus", "",
             f"The {st.PATTERN_WORDS[CONTROL_BENCH]} frame at tt / 27 C / 3.30 V with the `non` side's turn-on and the `pon` side's turn-off (every rising MDI edge) moved {RISE_DELAY_NS:g} ns later in the PWL, graded by the same grader against the unshifted schedule. The rising crossings' residuals grow by the delay, the fitted line splits the difference between the two edge types, and the peak-to-peak figure must grow by about the delay and be called a miss.", "",
             "| unit | crossings | rise min / max | fall min / max | jitter p-p | rise / fall mean resid | row 15 |",
             "|---|---|---|---|---|---|---|"]
    for name, res in (("unshifted", b), ("rising edges +6 ns", c)):
        if not res or "row15" not in res or res["row15"]["metrics"]["fit"] is None:
            lines.append(f"| {name} | -- | -- | -- | -- | -- | not graded ({(res or {}).get('status', 'missing') or 'no fit'}) |")
            continue
        v, m = res["row15"], res["row15"]["metrics"]
        e, fit = m["edges"]["data"], m["fit"]
        lines.append(f"| {name} | {e['n']} | {ns(e['rise_min_s'])} / {ns(e['rise_max_s'])} ns | {ns(e['fall_min_s'])} / {ns(e['fall_max_s'])} ns | "
                     f"{ns(fit['jitter_pp_s'])} ns | {ns(fit['rise_mean_s'])} / {ns(fit['fall_mean_s'])} ns | "
                     f"{'pass' if v['passed'] else 'FAIL'}: {'; '.join(v['failures'][:2]) or 'none'} |")
    if b and c and "row15" in b and "row15" in c and b["row15"]["metrics"]["fit"] and c["row15"]["metrics"]["fit"]:
        jb, jc = b["row15"]["metrics"]["fit"]["jitter_pp_s"], c["row15"]["metrics"]["fit"]["jitter_pp_s"]
        fails = c["row15"]["failures"]
        caught = any("jitter" in f for f in fails)
        lines += ["", f"- Jitter {ns(jb)} ns unshifted, {ns(jc)} ns shifted: a difference of {ns(jc - jb)} ns against the {RISE_DELAY_NS:g} ns planted. "
                  f"The grader {'reports' if caught else 'does NOT report'} the shifted unit as a jitter miss"
                  + ("; its edge times stay inside the 25 ns bound, so the miss is the jitter alone." if not any("time" in f for f in fails) else ".")]
    return lines


def _times(v: dict) -> dict[str, float]:
    """Every time a frame unit reports, by name."""
    m, e = v["metrics"], v["metrics"]["edges"]
    out = {f"{kind} {name}": e[kind][name] for kind in ("data", "enter", "leave")
           for name in ("rise_min_s", "rise_max_s", "fall_min_s", "fall_max_s") if e[kind][name] is not None}
    if m["fit"]:
        out["data jitter p-p"] = m["fit"]["jitter_pp_s"]
    if m["centred"]:
        out["data jitter, T fixed"] = m["centred"]["jitter_pp_s"]
    return out


#: How the time-step table names a pulse's quantities (its entry is a rise and
#: its leave a fall: the pulses are positive).
PULSE_WORDS = {"t_enter": "50 % entry", "enter_s": "rise 10-90 %", "leave_s": "fall 10-90 %"}


def pretty(what: str) -> str:
    """A reported quantity's name for the table: ``data rise_min_s`` is
    ``data rise min``, ``NLP t_enter`` is ``NLP 50 % entry``."""
    head, _, last = what.rpartition(" ")
    return f"{head} {PULSE_WORDS.get(last, last.replace('_', ' ').removesuffix(' s'))}".strip()


def timestep_rows(units: dict[str, dict]) -> list[str]:
    base = point(CONTROL_POINT)
    lines = ["", "## Time step halved", "",
             f"The tt / 27 C / 3.30 V pseudorandom frame and link pulses re-run with the transient's step at {gb.DT_NS / 2:g} ns instead of {gb.DT_NS:g} ns. Tolerance: {ns(DT_TOLERANCE_S, 1)} ns on every time, {1e3 * PEAK_TOLERANCE_V:g} mV on a pulse peak.", "",
             "| unit | quantity | 0.5 ns step | 0.25 ns step | difference | within tolerance |",
             "|---|---|---|---|---|---|"]
    worst, bad, compared = 0.0, [], 0
    for bench in HALF_STEP:
        a, b = units.get(uid(bench, base)), units.get(f"{uid(bench, base)}_dt")
        if not a or not b or "row15" not in a or "row15" not in b:
            lines.append(f"| {bench} | -- | -- | -- | -- | not graded ({(a or {}).get('status', 'missing')} / {(b or {}).get('status', 'missing')}) |")
            continue
        if bench == "link":
            pairs = list(zip(("FLP", "NLP"), a["row15"]["metrics"]["pulses"], b["row15"]["metrics"]["pulses"], strict=False))
            rows = [(f"{name} {what}", pa[what], pb[what], False) for name, pa, pb in pairs for what in ("t_enter", "width", "enter_s", "leave_s")]
            rows += [(f"{name} peak", pa["peak_v"], pb["peak_v"], True) for name, pa, pb in pairs]
        else:
            ta, tb_ = _times(a["row15"]), _times(b["row15"])
            rows = [(what, ta[what], tb_[what], False) for what in ta if what in tb_]
        for what, x, y, volts in rows:
            tol, scale, unit = (PEAK_TOLERANCE_V, 1e3, " mV") if volts else (DT_TOLERANCE_S, 1 / NS, " ns")
            d = abs(y - x)
            compared += 1
            worst = max(worst, d / tol)
            if d > tol:
                bad.append(f"{bench} {what}")
            lines.append(f"| {bench} | {pretty(what)} | {x * scale:.4f}{unit} | {y * scale:.4f}{unit} | {(y - x) * scale:+.4f}{unit} | {'yes' if d <= tol else 'NO'} |")
    if not compared:
        lines += ["", "- Nothing compared: the step was not halved for a unit that also ran at the full step."]
    else:
        lines += ["", f"- {compared} reported quantities compared; the largest move is {worst:.2f}x its tolerance"
                  + (f"; outside: {', '.join(bad)}." if bad else "; every one within tolerance.")]
    return lines


def terminal_rows(units: dict[str, dict]) -> list[str]:
    lines = ["", "## Row 26 -- signed terminal voltages of the 10-mode sinks in this traffic (6 V devices at the pins)", "",
             f"Extrema over each unit's whole run. Limits: |VGS|, |VGD| <= 6.0 V; |VDS| <= 6.6 V. Output compliance: VDS min minus (VGS max minus VTH), VTH = {NFET06_VTH0:g} V (the unit's tt / 27 C operating point); a screen, not a row. Per bench, the sink with the least compliance over its ten sinks (five points, two polarities); the record of row 26 is not this one.", "",
             "| bench | corner | T | VDD | device | VGS max | VGD max | VGD min | VDS max | VDS min | compliance | within limits |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for bench in gb.BENCHES:
        worst = None
        for p in POINTS:
            res = units.get(uid(bench, point(p)))
            if not res or "measurements" not in res:
                continue
            m, pt = res["measurements"], res["point"]
            for pol in ("p", "n"):
                g = lambda k: m.get(f"{k}10{pol}_max")  # noqa: E731
                vgd_min, vds_min = m.get(f"vgd10{pol}_min"), m.get(f"vds10{pol}_min")
                if g("vgs") is None or g("vgd") is None or vgd_min is None or g("vds") is None or vds_min is None:
                    continue
                ok = g("vgs") <= 6.0 and g("vgd") <= 6.0 and vgd_min >= -6.0 and g("vds") <= 6.6 and vds_min >= -0.3
                margin = vds_min - (g("vgs") - NFET06_VTH0)
                if worst is None or margin < worst[0]:
                    worst = (margin, pt, pol, g("vgs"), g("vgd"), vgd_min, g("vds"), vds_min, ok)
        if worst:
            margin, pt, pol, vgs, vgd, vgd_min, vds, vds_min, ok = worst
            lines.append(f"| {bench} | {pt['corner']} | {pt['temp_c']:g} C | {pt['vdd']:g} V | 10-mode {pol} sink (least compliance of 10) | {fmt(vgs)} | {fmt(vgd)} | "
                         f"{fmt(vgd_min)} | {fmt(vds)} | {fmt(vds_min)} | {fmt(margin)} V | {'yes' if ok else 'NO'} |")
    return lines


def durations_line(fleet: dict) -> str:
    """How long the fleet's workers took per unit, when the report says."""
    frames = [u["duration_s"] for u in fleet.get("units") or [] if isinstance(u, dict) and u.get("duration_s")
              and isinstance(u.get("id"), str) and not u["id"].startswith("edge_link") and not u["id"].endswith("_dt")]
    if not frames:
        return ""
    return f" and took {min(frames):.0f} to {max(frames):.0f} s a frame unit on the fleet's workers (about 80 s on the dispatch host)"


def engine_line(env: dict, units: dict[str, dict], local: str) -> str:
    """What ran the decks: the fleet's engine when it reported one, else this
    host's for units that are all single local runs."""
    if env.get("engine_version"):
        return f"ngspice-{env['engine_version']} on the batch fleet ({env.get('mode') or 'batch'} mode)"
    if units and all(res["status"].startswith("local") for res in units.values()):
        return f"{local} on the dispatch host (every unit graded here is a single local debug run)"
    return "not reported by the fleet"


def write_record(fleet: dict, units: dict[str, dict], note: str | None = None) -> Path:
    git = report.git_provenance(REPO)
    when = dt.datetime.now(dt.timezone.utc)
    record_id = report.format_record_id(git["short"], when)
    summary = fleet_summary(fleet)
    env = fleet.get("environment", {})
    encoder, autoneg, tbv = REPO / "rtl/eth_10baset.v", REPO / "rtl/eth_autoneg.v", HERE / "encoder_tb.v"
    limits = tw.LimitsTiming.load()
    frame_ns = float(json.loads((SIM / gb.BENCHES["prbs"] / "testbench" / "tb.json").read_text())["analyses"][0].split()[2].rstrip("n"))
    lines = [f"# 10BASE-TX edge and jitter -- schematic evidence ({record_id})", "",
             *([f"- **Note**: {note}"] if note else []),
             *grid_lines(fleet, summary, units),
             "- **Evidence class**: schematic (pre-layout) -- scores no spec row (spec section 2.3); the spec and the limits are `proposed`",
             f"- **DUT**: design/netlist/tx_line_driver.spice (klt netlist --block export of design/tx_line_driver.sch), sha256 {TRIM['dut_sha256'][:16]}",
             f"- **Stimulus**: rtl/eth_10baset.v sha256 {sha256_file(encoder)[:16]} and, for the fast link pulse, rtl/eth_autoneg.v sha256 {sha256_file(autoneg)[:16]}, run in Icarus ({tbv.name} sha256 {sha256_file(tbv)[:16]}); the committed fragments are that output",
             f"- **Bias**: IDEAL reference current ({I_REF10} into iref10, mode10 high; sim/tx-line-driver/gen_benches.py header); the bias generator is not in this bench",
             f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
             f"- **Engine**: {engine_line(env, units, runner.ngspice_version() if shutil.which('ngspice') else 'ngspice')}",
             "- **Trim codes**: 10-mode, per process corner, provisioned at 27 C / 3.30 V: " + ", ".join(f"{c} {n}" for c, n in CODES.items()) + f" ({TRIM_RECORD_NAME}, ideal bias)",
             "- **Points**: " + "; ".join(f"{c} / {t:g} C / {v:g} V" for c, t, v in POINTS) + ". The other 40 points of M45 were not run.",
             f"- **Payload**: 1024 bits in each of the four patterns (all-zero, all-one, alternating, pseudorandom, seed {st.PRBS_SEED}), the row's length, not shortened: a frame is {frame_ns:g} ns of transient{durations_line(fleet)}; the time step is {gb.DT_NS:g} ns (tstep and tmax).",
             f"- **Bounds**: rise and fall <= {ns(limits.rise_max_s, 0)} ns, jitter <= {ns(limits.jitter_max_s, 0)} ns peak-to-peak (sim/limits/tx_10baset_timing.json, {limits.status}).",
             "",
             *METHOD,
             *frame_rows(units),
             *idle_rows(units),
             *link_rows(units),
             *control_rows(units),
             *timestep_rows(units),
             *terminal_rows(units)]
    dis = [max(abs(m["mdi_dis_pos"]), abs(m["mdi_dis_neg"])) for res in units.values()
           if (m := res.get("measurements")) and {"mdi_dis_pos", "mdi_dis_neg"} <= m.keys()]
    lines += ["", "## TX disabled (en low, before the first emission)", "",
              "Bound: |MDI| <= 10 mV (sim/tx-line-driver/records/20261224-140729-42e7d63.md). "
              + (f"Measured maximum {1e3 * max(dis):.3g} mV over {len(dis)} units." if dis else "Not measured."), ""]
    fails = []
    for u, res in sorted(units.items()):
        if "ungraded" in res:
            fails.append(f"- {u}: {res['ungraded']}")
        if "row15" in res and not res["row15"]["passed"]:
            what = "the control, as planted: " if res.get("fault") else ""
            fails.append(f"- {u}: {what}" + "; ".join(res["row15"]["failures"][:3]))
        for key, bound in (("mdi_dis_pos", ("max", 0.01)), ("mdi_dis_neg", ("min", -0.01)), ("vclamp_max", ("max", 3.63))):
            if key in res.get("measurements", {}) and not (res["measurements"][key] <= bound[1] if bound[0] == "max" else res["measurements"][key] >= bound[1]):
                fails.append(f"- {u}: {key} = {res['measurements'][key]:.4g} outside its bound")
    missing = [unit for unit, *_ in plan() if "row15" not in units.get(unit, {})]
    if missing:
        lines += ["", "## Units without a verified row 15 result", ""] + [f"- {u}: {(units.get(u) or {}).get('status', 'missing')}" for u in missing] + [""]
    lines += ["## Failures", ""] + (fails or ["None."])
    lines += ["", "## Still missing for the row", "",
              "- The other 40 points of M45; the real bias generator (the reference current is ideal here); any extracted netlist.",
              "- The clock's own jitter (out of this issue's scope): the pattern is scheduled on an ideal 100 MHz clock, so the measured jitter is the driver's.",
              "- The Clause 14 and 28 pulse templates and test fixtures: the link pulses are characterized (edges, width, peak), not scored against a template, and only the first pulse of a fast link pulse burst is captured (its 125 us spacing is not exercised).",
              "- The rest of M45 for the link pulses' width and edges.",
              "- The receiver's view of the frame's first half bit: the encoder drives it at the negative level, so the line moves at the cell boundary, 50 ns before the first Manchester transition (rtl/eth_10baset.v reads both as 0 through the squelch's polarity output).",
              ""]
    RECORDS.mkdir(parents=True, exist_ok=True)
    md = RECORDS / f"{record_id}.md"
    md.write_text("\n".join(lines))
    js = RECORDS / f"{record_id}.json"
    js.write_text(json.dumps({"record_id": record_id, "status": "incomplete" if missing else fleet.get("status"),
                              "remote": env.get("remote"), "git": git, "dut_sha256": TRIM["dut_sha256"], "trim_record": TRIM_RECORD_NAME,
                              "note": note, "points": POINTS, "codes": CODES, "rise_delay_ns": RISE_DELAY_NS,
                              "dt_tolerance_s": DT_TOLERANCE_S, "peak_tolerance_v": PEAK_TOLERANCE_V,
                              "units": units, "fleet": summary}, indent=1, default=str) + "\n")
    return md


def collect(note: str | None = None) -> int:
    """Grade every unit and write the record."""
    fleet = read_report(BUILD / "fleet-report.json")
    units = load_units(tw.LimitsTiming.load(), fleet)
    md = write_record(fleet, units, note)
    print(f"wrote {md}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "submit", "collect", "local"])
    ap.add_argument("--note", help="for `collect`: a line for the record, e.g. what it supersedes and why")
    ap.add_argument("unit", nargs="?", help="unit id for `local`")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    if args.command == "stage":
        request = stage()
        decks = len(json.loads(request.read_text())["decks"])
        print(f"staged {decks} decks in {STAGE}; request {request}")
        return 0
    if args.command == "submit":
        return submit(BUILD / "tx-edge-10baset.request.json")
    if args.command == "local":
        return run_local(args.unit)
    return collect(args.note)


if __name__ == "__main__":
    sys.exit(main())
