#!/usr/bin/env python3
"""The loaded receive front end at the reset and provisioned reference codes over M81 (issue #155).

The campaign's `rx` group ran the loaded RX benches at `ff` and `ss` with the
provisioned reference code, and the reset code 0 (all five trim gates low, the
state before the host writes a code) at tt / 27 C / 3.30 V alone. Four
provisioned DC/AC units timed out. The campaign gives no sample counts for
those sweeps. In a local trace at code 0, tt / 27 C / 3.30 V, ngspice used
the end of a 10 us transient for 173 of 1001 samples when DC stepping failed.
This check stages, per M81 point:

  reset-dc    `bias-rx-ac` as committed, rtrim = 0
  reset-ramp  the same bench with the sweep replaced by a 200 us ramp of the
              same input in one transient, rtrim = 0
  reset-term  `bias-rx-term` in both terminal modes, rtrim = 0
  prov-ramp   the ramp bench at the process case's provisioned code

and, at the four points that timed out, `bias-rx-ac-ideal` as committed
(`ideal-dc`) and with the ramp (`ideal-ramp`). 413 units in all.

The ramp reads the same thresholds, equalizer levels and slicer rails as the
sweep, at 5 mV/us. Every real-bias deck other than `reset-dc` widens ngspice's
transient-op fallback from 10 us to 500 us, so an operating point that DC
stepping cannot find starts from a settled generator. The solver's log is kept
with each unit and its fallbacks are counted. Real-bias DC/AC decks also print
the generator's receive output `irx` (the front end's diode-connected input
device), the `ibias` node and the three tail devices' saturation voltages.
These benches have no pass threshold: the record is a characterization and
scores no spec row.

  python3 sim/bias-gen/rx_check.py stage [--ramps-only]
  python3 sim/bias-gen/rx_check.py submit [--resume]
  python3 sim/bias-gen/rx_check.py attach
  python3 sim/bias-gen/rx_check.py collect [--note TEXT]
  python3 sim/bias-gen/rx_check.py recheck <record.json>
  python3 sim/bias-gen/rx_check.py local <unit-id>
  python3 sim/bias-gen/rx_check.py probe <unit-id>
  python3 sim/bias-gen/rx_check.py trace <unit-id>
  python3 sim/bias-gen/rx_check.py retrace <trace-record.json>

``stage --ramps-only`` submits only the 166 ramp decks on the next launch.
Collection and replay take the unchanged sweeps and the terminal units from
the original fleet record, checking the sweeps against the same plan and the
terminal units against the fragment that launch ran: it drove the boost
selects at 1 V (issue #224), which a new launch does not.
``local`` runs one staged unit on this host (a debug point, never a grid).
``probe`` limits a local ramp diagnostic to its zero-input op and ac.
``trace`` runs one staged committed-sweep unit on this host with one added
line that writes the sweep out, and records which samples the solver replaced
by a transient operating point and what the sweep reads without them. It is a
local diagnostic of one unit: it counts nothing and is no fleet execution.
``retrace`` repeats that reading from a committed trace record alone.
``attach`` collects the jobs of a launch whose client was interrupted, by the
launch's shard map. It launches nothing, and it sets the interrupted tree
aside, where ``submit --resume`` would run the unfinished shards again.
``collect`` counts a unit only on the worker's receipt of the staged deck and
keeps that receipt, the scalars' text and the solver's log in the record.
``recheck`` rebuilds the plan, repeats the receipt match and reproduces the
Markdown from the committed record and any referenced prior archive.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from itertools import pairwise
from pathlib import Path

import campaign as c
import recommit10_check as r10
from harness import batch, report, runner
from harness import testbench as tb_mod
from measure.reference_trim import RTRIM_RESET

BUILD = c.BUILD / "rxcheck"
STAGE = BUILD / "stage"
REQUEST = "rx.request.json"
OUTPUTS = [batch.SCALARS]
UNIT_TIMEOUT_S = 900
#: A sweep that converges sample to sample is short. One that steps at every
#: sample does not finish in either bound, so the shorter one frees its slot.
SWEEP_TIMEOUT_S = 420
MAX_UNITS = 40
SHARD_MAP = "batch-shards.json"
AC, TERM, IDEAL = "bias-rx-ac", "bias-rx-term", "bias-rx-ac-ideal"
#: The provisioned DC/AC units the campaign's fleet record lists as timed out.
TIMED_OUT = ("ss_27c_2.97v", "ss_27c_3.30v", "ss_27c_3.63v", "tt_27c_3.30v")
#: ngspice's transient-op fallback: noopiter, gminsteps, srcsteps, tstep, tstop,
#: supramp. Only tstop differs from the default ``1 1 1 100n 10u 0``.
SETTLED_OPTRAN = "optran 1 1 1 100n 500u 0"
SWEEP = "dc Vd -0.5 0.5 0.001"
SWEEP_SOURCE = "Vd vd 0 0 ac 1"
RAMP_US = 200
# A PWL on the source during op or ac can drive its initial value even with
# dc 0 when ngspice falls back to a transient op. Install it only for tran.
ALTER_RAMP = f"alter @vd[pwl] = [ 0 -0.5 {RAMP_US}u 0.5 ]"
RAMP_INPUTS = {"vd_before_ac": "op1.v(vd)", "vd_final_op": "v(vd)",
               "vd_min": "vecmin(tran1.v(vd))", "vd_max": "vecmax(tran1.v(vd))"}
RAMP = [f"tran 20n {RAMP_US}u", "let deq = v(eqp00)-v(eqn00)",
        "meas tran th_sp_in_v FIND v(vd) WHEN v(sp00)=1.65 RISE=1",
        "meas tran th_sn_in_v FIND v(vd) WHEN v(sn00)=1.65 FALL=1",
        "meas tran eq_at_th_sp_v FIND deq WHEN v(sp00)=1.65 RISE=1",
        "meas tran eq_at_th_sn_v FIND deq WHEN v(sn00)=1.65 FALL=1",
        "meas tran sp_high_v MAX v(sp00)", "meas tran sp_low_v MIN v(sp00)",
        "meas tran sn_high_v MAX v(sn00)", "meas tran sn_low_v MIN v(sn00)",
        "meas tran eq_p3 FIND deq WHEN v(vd)=0.3 RISE=1", "meas tran eq_m3 FIND deq WHEN v(vd)=-0.3 RISE=1",
        "meas tran eq_cm FIND v(eqp00) WHEN v(vd)=0 RISE=1"]
# Only for replay of the superseded decks.
ORIGINAL_ID = "20270101-173554-f5c5fe0"
ORIGINAL = c.RECORDS / f"{ORIGINAL_ID}-rx-reset.json"
ORIGINAL_RAMP = "Vd vd 0 dc 0 ac 1 pwl(0 -0.5 200u 0.5)"
#: The terminal bench of that launch drove a boost select set to 1 at 1 V, not
#: AVDD (issue #224). ``(committed line, the line it ran)``: what turns the
#: bench back into the fragment the archived terminal receipts name.
ORIGINAL_TERM = (("* code_b1 / code_b0 (the instance's boost code, as bits: 1 drives the select to AVDD, 0 to ground).",
                  "* code_b1 / code_b0 (the instance's boost code)."),
                 ("Vb1 b1 0 {vdd_val*code_b1}", "Vb1 b1 0 {code_b1}"),
                 ("Vb0 b0 0 {vdd_val*code_b0}", "Vb0 b0 0 {code_b0}"))
#: The one record that carried those terminal units before their summary had to
#: say so; `recheck` reproduces its Markdown as published.
UNLABELLED_ID = "20270101-211737-742af76"
#: Read from the real-bias DC/AC decks' final operating point, beside the bench's own scalars.
REAL_EXTRA = {"irx_a": "@m.xd00.xmbn.m0[id]", "v_ibias": "v(ibias_00)",
              "vdsat_fol": "@m.xd00.xmtfp.m0[vdsat]", "vdsat_eq": "@m.xd00.xmteq.m0[vdsat]",
              "vdsat_slicer": "@m.xd00.xslp.xmtsp.m0[vdsat]"}
TERM_END_S = 16608e-9
GROUPS = ("reset-dc", "reset-ramp", "reset-term-m0", "reset-term-m1", "prov-ramp", "ideal-dc", "ideal-ramp")


def planned(refs: dict) -> dict[str, dict]:
    """``unit id -> {group, experiment, variant, point, params}``, a point's units together."""
    out = {}

    def add(group: str, point, experiment: str, variant: str, params: dict) -> None:
        out[f"{group}_{point.corner_id}"] = {"group": group, "experiment": experiment, "variant": variant,
                                             "point": point, "params": params}

    for point in c.points():
        add("reset-dc", point, AC, "dc", {"rtrim": RTRIM_RESET})
        add("reset-ramp", point, AC, "ramp", {"rtrim": RTRIM_RESET})
        for mode in ("0", "1"):
            add(f"reset-term-m{mode}", point, TERM, "term", {"mode10": mode, "rtrim": RTRIM_RESET})
        add("prov-ramp", point, AC, "ramp", {"rtrim": refs[point.corner.name]["code"]})
        if point.corner_id in TIMED_OUT:
            add("ideal-dc", point, IDEAL, "dc", {})
            add("ideal-ramp", point, IDEAL, "ramp", {})
    return out


def bench(tb, unit: dict, *, original: bool = False):
    """The committed bench as this unit runs it."""
    exp, variant = unit["experiment"], unit["variant"]
    analyses, measure = list(tb.analyses), dict(tb.measure)
    if variant == "ramp":
        at = analyses.index(SWEEP)
        swept = [a.split()[2] for a in analyses[at + 2:-1] if a.startswith("meas dc ")]
        if analyses[at + 1] != RAMP[1] or analyses[-1] != "op" or swept != [a.split()[2] for a in RAMP[2:]]:
            raise SystemExit(f"the {exp} bench no longer measures what the ramp replaces")
        measure = {name: expr.replace("dc1.", "tran1.") for name, expr in measure.items()}
        measure["ramp_end"] = "vecmax(tran1.time)"
        if original:
            analyses = [*analyses[:at], *RAMP, "op"]
        else:
            # reset reloads the committed zero-input source before the final op.
            analyses = [*analyses[:at], ALTER_RAMP, *RAMP, "reset", *optran(unit), "op"]
            measure.update(RAMP_INPUTS)
            measure["eq_out_cm_v"] = "(v(eqp00)+v(eqn00))/2"
    elif variant == "term":
        measure["transient_end"] = "vecmax(time)"
    if exp == AC:
        measure.update(REAL_EXTRA)
    if optran(unit):
        analyses = [*optran(unit), *analyses]
    return dataclasses.replace(tb, params={**tb.params, **unit["params"]}, analyses=analyses, measure=measure, checks={})


def optran(unit: dict) -> list[str]:
    """The committed sweep and the ideal-current controls keep the solver's defaults."""
    return [] if unit["experiment"] == IDEAL or unit["variant"] == "dc" else [SETTLED_OPTRAN]


def original_term(fragment: bytes) -> bytes:
    """The terminal fragment as the original launch ran it."""
    lines = fragment.decode().split("\n")
    for now, then in ORIGINAL_TERM:
        if lines.count(now) != 1:
            raise SystemExit("the terminal bench's boost selects are not as expected")
        lines[lines.index(now)] = then
    return "\n".join(lines).encode()


def check_deck(uid: str, meta: dict, deck: str) -> None:
    """The deck is the variant, fragment and reference code its unit is filed under."""
    lines = [line.strip() for line in deck.splitlines()]
    ramp = meta["variant"] == "ramp"
    code = meta["params"].get("rtrim")
    isolated = ramp and "vd_before_ac" in meta["scalars"]
    if ([x for x in lines if x.split()[:1] == ["optran"]] != optran(meta) * (2 if isolated else 1)
            or [x for x in lines if x.startswith("alter ")] != ([ALTER_RAMP] if isolated else [])
            or lines.count("reset") != int(isolated)
            or f'.include "{meta["fragment"]}"' not in lines or meta["fragment"] not in meta["includes"]
            or (RAMP[0] in lines) != ramp or (SWEEP in lines) != (meta["variant"] == "dc")
            or re.findall(r"(?im)^\.param rtrim=(.*)$", deck) != ([] if code is None else [str(code)])):
        raise ValueError(f"{uid} deck is not its unit's variant, fragment and reference code")


def build(pdk, digest: str, refs: dict, stage_dir: Path | None = None, *, sim_dir: Path | None = None,
          original: bool = False, carried_term: bool = False) -> dict[str, dict]:
    """Compose every unit's relocated deck; write it and its includes when ``stage_dir`` is given.
    ``carried_term`` plans the terminal units as the original launch ran them."""
    benches, files, blobs, units = {}, {}, {}, {}
    for uid, unit in planned(refs).items():
        exp = unit["experiment"]
        if exp not in benches:
            benches[exp] = tb = tb_mod.load((sim_dir or c.SIM) / exp / "testbench")
            for path, data in zip((tb.netlist, *tb.subckts), (tb.captured_netlist(), *tb.captured_subckts()), strict=True):
                if carried_term and exp == TERM and path == tb.netlist:
                    data = original_term(data)
                if blobs.setdefault(path.name, data) != data:
                    raise SystemExit(f"two different inputs are both named {path.name}")
                files[str(path)] = path.name
            if exp in (AC, IDEAL) and tb.captured_netlist().decode().splitlines().count(SWEEP_SOURCE) != 1:
                raise SystemExit("the bench fragment's differential source is not as expected")
        tb = benches[exp]
        variant = bench(tb, unit, original=original)
        deck, included = batch.relocate(batch.with_scalars(
            runner.compose_deck(variant, pdk, unit["point"], num_threads=1), variant.measure), pdk, files)
        mine = tb.netlist.name
        if original and unit["variant"] == "ramp":
            committed, mine = mine, f"{tb.netlist.stem}_ramp.spice"
            blobs[mine] = blobs[committed].replace(SWEEP_SOURCE.encode(), ORIGINAL_RAMP.encode())
            deck = deck.replace(f'"{committed}"', f'"{mine}"')
            included = [mine if name == committed else name for name in included]
        meta = {"group": unit["group"], "experiment": exp, "variant": unit["variant"], "fragment": mine,
                "point": unit["point"].as_dict(), "params": dict(unit["params"]), "scalars": list(variant.measure),
                "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(),
                "includes": {name: hashlib.sha256(blobs[name]).hexdigest() for name in included}}
        if unit["group"] == "prov-ramp":
            ref = refs[unit["point"].corner.name]
            meta.update(source_sha256=digest, source_unit=f"bias-gen-op_{ref['source']}")
            r10.check_calibration(uid, meta, digest, refs, deck=deck)
        check_deck(uid, meta, deck)
        units[uid] = meta
        if stage_dir is not None:
            (stage_dir / f"{uid}.spice").write_text(deck)
    if stage_dir is not None:
        for name, data in blobs.items():
            (stage_dir / name).write_bytes(data)
    return units


def timeout_of(meta: dict) -> int:
    return SWEEP_TIMEOUT_S if meta["group"] == "reset-dc" else UNIT_TIMEOUT_S


def stage(ramps_only: bool = False) -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    digest, refs = r10.calibration(models["pdk_expect"]["stamp_sha256"])
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    units = build(pdk, digest, refs, STAGE)
    if ramps_only:
        units = {uid: u for uid, u in units.items() if u["variant"] == "ramp"}
    decks = [{"id": uid, "deck": f"stage/{uid}.spice", "outputs": OUTPUTS, "timeout_s": timeout_of(meta)}
             for uid, meta in units.items()]
    request = {"backend": "batch", "models": models, "decks": decks,
               "options": {"timeout_s": UNIT_TIMEOUT_S, "max_workers": c.POOL, "require_pdk_match": True},
               "batch": {"job_timeout_s": c.JOB_TIMEOUT_S}}
    (BUILD / REQUEST).write_text(json.dumps(request, indent=1) + "\n")
    (BUILD / "units.json").write_text(json.dumps(units, indent=1) + "\n")
    print(f"{len(decks)} decks")


def submit(resume: bool) -> int:
    code, _ = batch.run_fleet(
        BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS),
                   *(["--resume"] if resume else [])), append=True)
    return code


def attach() -> int:
    """Collect the last launch's fleet jobs by its shard map, after a client that was interrupted.

    Launches nothing: ``klt sim --attach <batch-shards.json>`` waits for the
    jobs the launch already started. The interrupted client's tree and report
    are set aside, never overlaid, and the jobs are collected into a fresh one.
    """
    if not (BUILD / "out" / SHARD_MAP).is_file():
        raise SystemExit(f"nothing to attach: {BUILD / 'out' / SHARD_MAP} does not exist")
    attempt = 1 + len(list(BUILD.glob("out.attempt*")))
    aside = BUILD / f"out.attempt{attempt}"
    (BUILD / "out").rename(aside)
    for name in ("report.json", "stdout.json"):
        if (BUILD / name).exists():
            (BUILD / name).rename(BUILD / f"{Path(name).stem}.attempt{attempt}.json")
    code, _ = batch.run_fleet(
        BUILD / REQUEST, c.REPO, outdir=BUILD / "out", report_path=BUILD / "report.json",
        transcript=BUILD / "transcript.log", stdout_path=BUILD / "stdout.json",
        job_flags=("--max-units-per-job", str(MAX_UNITS), "--max-concurrent-jobs", str(c.MAX_CONCURRENT_JOBS),
                   "--attach", str(aside / SHARD_MAP)), append=True)
    return code


# ---------------------------------------------------------------------------
# reading one unit
# ---------------------------------------------------------------------------

def sweep_derived(meta: dict) -> list[str]:
    """Scalars read off the sweep or the ramp: a slicer that never switches leaves its threshold out."""
    return [name for name in meta["scalars"] if name.startswith(("th_", "eq_at_th_"))]


def scalars(meta: dict, text: str) -> dict:
    """Every scalar of a run that reached its end (``None`` for an unmeasured threshold), or ``ValueError``."""
    m = runner.parse_measurements(text)
    optional = sweep_derived(meta)
    if why_not := c.incomplete(m, [name for name in meta["scalars"] if name not in optional]):
        raise ValueError(why_not)
    if meta["variant"] == "term" and m["transient_end"] < TERM_END_S - 1e-12:
        raise ValueError("transient stopped short")
    if meta["variant"] == "ramp" and m["ramp_end"] < RAMP_US * 1e-6 - 1e-12:
        raise ValueError("ramp stopped short")
    if "vd_before_ac" in meta["scalars"]:
        if m["vd_before_ac"] != 0 or m["vd_final_op"] != 0:
            raise ValueError("nonzero differential input at an operating point")
        if abs(m["vd_min"] + 0.5) > 1e-9 or abs(m["vd_max"] - 0.5) > 1e-9:
            raise ValueError("ramp did not span -0.5 to +0.5 V")
    return {name: m.get(name) if not c.incomplete(m, [name]) else None for name in meta["scalars"]}


def solver_counts(streams: dict) -> dict:
    """Stepping failures and transient operating points in the solver's log (``None``: no log to read)."""
    if (not isinstance(streams, dict) or set(streams) != set(c.STREAMS)
            or not all(isinstance(text, str) for text in streams.values()) or not streams["stdout.bin"]):
        return {"stepping_failures": None, "transient_ops": None}
    log = "\n".join(streams.values())
    return {"stepping_failures": log.count("stepping failed"), "transient_ops": log.count("Transient op started")}


def verified_counts(uid: str, unit: dict, stamp: str) -> dict:
    """Use the same receipt, output and solver stream checks at collection and replay."""
    if issue := c.archived_execution_issue(uid, unit, stamp, OUTPUTS):
        raise ValueError(issue)
    counts = solver_counts(unit["execution"].get("streams"))
    if counts["transient_ops"] is None:
        raise ValueError("no solver log was collected, so its operating points cannot be classified")
    return counts


def read_unit(uid: str, meta: dict, found: dict, stamp: str) -> dict:
    """The scalars, solver counts and execution of one verified fleet unit, or ``ValueError``."""
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    check_deck(uid, meta, (STAGE / f"{uid}.spice").read_text())
    execution = c.execution_evidence(uid, found, BUILD, data, keep_streams=True)
    counts = verified_counts(uid, {**meta, "execution": execution}, stamp)
    return {"measurements": scalars(meta, execution["outputs"][batch.SCALARS]), **counts, "execution": execution}


def expected_units(stamp: str, *, original: bool = False, carried_term: bool = False) -> tuple[str, dict, dict]:
    """Rebuild the plan offline, beside the source record's units. Relocation removes the local PDK path."""
    digest, refs = r10.calibration(stamp)
    return digest, build(c.pinned_pdk(), digest, refs, original=original, carried_term=carried_term), c.followup_source(r10.SOURCE, stamp)[1]


def op_bench_irx(source: dict, meta: dict, stamp: str) -> float | None:
    """`irx` at this unit's point and code in DC, from the source record's verified op bench."""
    op = source.get(f"bias-gen-op_{meta['point']['corner_id']}", {})
    grade = {}
    c.grade_reference_sweep(grade, op.get("measurements") or {})
    if (op.get("status") != "pass" or op.get("pdk_stamp") != stamp or op.get("point") != meta["point"]
            or "rtrim_sweep" not in grade or grade["rtrim_sweep"] != op.get("rtrim_sweep")):
        return None
    return grade["rtrim_sweep"]["irx"][meta["params"]["rtrim"]]


def partial_counts(uid: str) -> str:
    """What a unit that did not finish left in its collected log. No receipt covers it."""
    counts = solver_counts({name: c.stream_text(BUILD / "out" / uid / name) for name in c.STREAMS})
    if counts["transient_ops"] is None:
        return ""
    return f" (collected partial log: {counts['transient_ops']} transient operating points, {counts['stepping_failures']} stepping failures)"


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

def cell(value, scale: float = 1.0, spec: str = ".4g") -> str:
    return "n/a" if value is None else format(scale * value, spec)


def good(units: dict, group: str) -> dict[str, dict]:
    """``corner id -> unit`` for the verified units of a group."""
    return {u["point"]["corner_id"]: u for u in units.values() if u["group"] == group and u["status"] == "pass"}


def clean(unit: dict) -> bool:
    return unit["transient_ops"] == 0


def ratio(m: dict, key: str):
    return m[key] / m["irx_a"]


#: (label, scale, value of a real-bias DC/AC unit's measurements)
AC_ROWS = (
    ("irx, µA", 1e6, lambda m: m["irx_a"]),
    ("ibias node, V", 1, lambda m: m["v_ibias"]),
    ("follower tail, µA", 1e6, lambda m: m["i_tail_fol"]),
    ("equalizer tail, µA", 1e6, lambda m: m["i_tail_eq"]),
    ("slicer tail, µA", 1e6, lambda m: m["i_tail_slicer"]),
    ("follower tail / irx", 1, lambda m: ratio(m, "i_tail_fol")),
    ("equalizer tail / irx", 1, lambda m: ratio(m, "i_tail_eq")),
    ("slicer tail / irx", 1, lambda m: ratio(m, "i_tail_slicer")),
    ("follower tail node less its saturation voltage, V", 1, lambda m: m["v_fp"] - m["vdsat_fol"]),
    ("equalizer tail node less its saturation voltage, V", 1, lambda m: m["v_st"] - m["vdsat_eq"]),
    ("slicer tail node less its saturation voltage, V", 1, lambda m: m["v_slicer_ns"] - m["vdsat_slicer"]),
    ("equalizer output common mode, V", 1, lambda m: m["eq_out_cm_v"]),
    ("equalizer DC gain, V/V", 1, lambda m: m["eq_gain_dc"]),
    ("gain, code 00 at 1 MHz, dB", 1, lambda m: m["gain00_1mhz_db"]),
    ("gain, code 11 at 31.25 MHz, dB", 1, lambda m: m["gain11_31m25mhz_db"]),
    ("gain, code 11 at 62.5 MHz, dB", 1, lambda m: m["gain11_62m5mhz_db"]),
    ("sp threshold at the pins, V", 1, lambda m: m["th_sp_in_v"]),
    ("sn threshold at the pins, V", 1, lambda m: m["th_sn_in_v"]),
)
TERM_ROWS = (("lowest RXP pin, V", "rxp_min"), ("equalizer tail node minimum, V", "st_min"),
             ("equalizer tail node maximum, V", "st_max"))
TERM_MODES = {"0": "100BASE-TX, 1.05 V peak", "1": "10BASE-T, 2.80 V peak"}
TAILS = (("follower", "i_tail_fol", "v_fp", "vdsat_fol"), ("equalizer", "i_tail_eq", "v_st", "vdsat_eq"),
         ("slicer", "i_tail_slicer", "v_slicer_ns", "vdsat_slicer"))
TYP_ID = "tt_27c_3.30v"
#: What the sweep and the ramp both read, with the unit of the difference.
METHOD_ROWS = (("sp threshold", "th_sp_in_v", 1e3, "mV"), ("sn threshold", "th_sn_in_v", 1e3, "mV"),
               ("equalizer output at the sp threshold", "eq_at_th_sp_v", 1e3, "mV"),
               ("equalizer output at the sn threshold", "eq_at_th_sn_v", 1e3, "mV"),
               ("slicer sp high rail", "sp_high_v", 1e3, "mV"), ("slicer sn high rail", "sn_high_v", 1e3, "mV"),
               ("equalizer DC gain", "eq_gain_dc", 1, "V/V"), ("equalizer output common mode", "eq_out_cm_v", 1e3, "mV"),
               ("gain, code 11 at 62.5 MHz", "gain11_62m5mhz_db", 1, "dB"))


def span_row(label: str, scale: float, values: dict[str, float | None]) -> str:
    """``min (point) | typical | max (point)`` over the points that measured it."""
    have = sorted((v, pvt) for pvt, v in values.items() if v is not None)
    if not have:
        return f"| {label} | n/a | n/a | n/a |"
    return (f"| {label} | {cell(have[0][0], scale)} ({have[0][1]}) | {cell(values.get(TYP_ID), scale)} | "
            f"{cell(have[-1][0], scale)} ({have[-1][1]}) |")


def summary_lines(title: str, ac: dict, terms: dict[str, dict]) -> list[str]:
    lines = ["", f"## {title}", "",
             f"{len(ac)} of 81 points from the ramp bench" + "".join(
                 f", {len(term)} of 81 from the {TERM_MODES[mode].split(',')[0]} terminal bench" for mode, term in terms.items()) + ".", "",
             "| quantity | minimum (point) | tt / 27 C / 3.30 V | maximum (point) |", "|---|---|---|---|"]
    for label, scale, value in AC_ROWS:
        lines.append(span_row(label, scale, {pvt: value(u["measurements"]) for pvt, u in ac.items()}))
    for mode, term in terms.items():
        for label, key in TERM_ROWS:
            lines.append(span_row(f"{TERM_MODES[mode]}: {label}", 1, {pvt: u["measurements"][key] for pvt, u in term.items()}))
    return lines


def point_lines(title: str, ac: dict, terms: dict[str, dict]) -> list[str]:
    head = ["point", "code", "irx, µA", "follower / equalizer / slicer tails, µA", "equalizer tail / irx",
            "equalizer tail node / its saturation voltage, V", "equalizer output CM, V", "DC gain, V/V",
            "code 00 at 1 MHz / code 11 at 62.5 MHz, dB", "sp / sn thresholds, V",
            *(f"{TERM_MODES[mode].split(',')[0]}: RXP min / equalizer tail min / max, V" for mode in terms),
            "transient operating points (ramp" + "".join(f" / m{mode}" for mode in terms) + ")"]
    lines = ["", f"## {title}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for pvt in sorted({*ac, *(p for term in terms.values() for p in term)}, key=ORDER.index):
        u = ac.get(pvt)
        if u:
            m = u["measurements"]
            cells = [str(u["params"]["rtrim"]), cell(m["irx_a"], 1e6), " / ".join(cell(m[k], 1e6) for _, k, _, _ in TAILS),
                     cell(ratio(m, "i_tail_eq")), f"{cell(m['v_st'])} / {cell(m['vdsat_eq'])}", cell(m["eq_out_cm_v"]),
                     cell(m["eq_gain_dc"]), f"{cell(m['gain00_1mhz_db'])} / {cell(m['gain11_62m5mhz_db'])}",
                     f"{cell(m['th_sp_in_v'])} / {cell(m['th_sn_in_v'])}"]
        else:
            cells = ["n/a"] * 9
        for term in terms.values():
            t = term.get(pvt)
            cells.append(" / ".join(cell(t["measurements"][key]) for _, key in TERM_ROWS) if t else "n/a")
        cells.append(" / ".join("n/a" if x is None else str(x["transient_ops"]) for x in (u, *(term.get(pvt) for term in terms.values()))))
        lines.append(f"| {pvt} | " + " | ".join(cells) + " |")
    return lines


def method_lines(units: dict) -> list[str]:
    ramp, sweep, ideal_dc, ideal_ramp = (good(units, g) for g in ("reset-ramp", "reset-dc", "ideal-dc", "ideal-ramp"))
    pairs = {"real bias at code 0": [(pvt, sweep[pvt], ramp[pvt]) for pvt in sweep if clean(sweep[pvt]) and pvt in ramp and clean(ramp[pvt])],
             "ideal current": [(pvt, ideal_dc[pvt], ideal_ramp[pvt]) for pvt in ideal_dc if pvt in ideal_ramp]}
    lines = ["", "## The ramp against the committed sweep", "",
             ("Both read the same quantities. A pair is compared where the committed sweep verified with every sample found by DC "
             "stepping and the ramp verified with every operating point found by DC stepping, at the same point and code. "
             "The ideal-current pairs are the four points that timed out."), "",
             "| quantity | setup | points compared | largest difference | at |", "|---|---|---|---|---|"]
    for label, key, scale, unit in METHOD_ROWS:
        for setup, rows in pairs.items():
            diffs = sorted((abs(a["measurements"][key] - b["measurements"][key]), pvt) for pvt, a, b in rows
                           if a["measurements"].get(key) is not None and b["measurements"].get(key) is not None)
            lines.append(f"| {label} | {setup} | {len(diffs)} | " + (f"{cell(diffs[-1][0], scale, '.3g')} {unit} | {diffs[-1][1]} |" if diffs else "n/a | n/a |"))
    swapped = [(pvt, u) for pvt, u in sweep.items() if not clean(u)]
    lines += ["", (f"Committed sweeps that verified with at least one sample replaced by the end of a 10 us transient run: {len(swapped)}. "
              "Their sweep-derived values are not used in this record.")]
    if swapped:
        lines += ["", "| point | transient operating points | stepping failures | sweep: sp / sn thresholds, V | ramp: sp / sn thresholds, V |",
                  "|---|---|---|---|---|"]
        for pvt, u in sorted(swapped, key=lambda x: ORDER.index(x[0])):
            m, r = u["measurements"], (ramp[pvt]["measurements"] if pvt in ramp else {})
            lines.append(f"| {pvt} | {u['transient_ops']} | {u['stepping_failures']} | {cell(m['th_sp_in_v'])} / {cell(m['th_sn_in_v'])} | "
                         f"{cell(r.get('th_sp_in_v'))} / {cell(r.get('th_sn_in_v'))} |")
    return lines


def settled_lines(record: dict) -> list[str]:
    units = record["units"]
    comparison = ("A deck that starts from a 500 us transient run has settled if it returns the same current."
                  if record["record_id"] == ORIGINAL_ID else
                  "This checks the generator current. The two operating points' differential inputs are checked separately.")
    lines = ["", "## `irx` against the generator's op bench", "",
             f"The campaign's op bench measured `irx` at all 32 codes in DC at every M81 point ([`{record['source_record']}`]"
             f"({record['source_record']})). The loaded decks here read `irx` in the front end's input device at the same point and code. "
             + comparison, "",
             "| group | operating points | units compared | largest difference from the op bench, ppm | at |", "|---|---|---|---|---|"]
    for group in ("reset-ramp", "prov-ramp"):
        for label, keep in (("all from DC stepping", True), ("at least one from a 500 us transient run", False)):
            diffs = sorted((abs(u["measurements"]["irx_a"] / u["irx_op_a"] - 1), pvt) for pvt, u in good(units, group).items()
                           if clean(u) == keep and u.get("irx_op_a"))
            lines.append(f"| {group} | {label} | {len(diffs)} | " + (f"{cell(diffs[-1][0], 1e6, '.3g')} | {diffs[-1][1]} |" if diffs else "n/a | n/a |"))
    return lines


def headroom_lines(units: dict) -> list[str]:
    lines = ["", "## Tail devices out of saturation", "",
             ("A tail device whose drain sits below its saturation voltage at the operating point no longer mirrors `irx`. "
             "The nominal ratios to `irx` are 2 (follower, per side), 4.1 (equalizer) and 2 (slicer).")]
    for group, label in (("reset-ramp", "Reset code 0"), ("prov-ramp", "Provisioned code")):
        ok = good(units, group)
        rows, by_supply = [], Counter()
        for pvt, u in sorted(ok.items(), key=lambda x: ORDER.index(x[0])):
            m = u["measurements"]
            low = [tail for tail in TAILS if m[tail[2]] < m[tail[3]]]
            by_supply[u["point"]["vdd"]] += bool(low)
            for name, current, node, vdsat in low:
                rows.append(f"| {pvt} | {u['params']['rtrim']} | {name} | {cell(m[node])} | {cell(m[vdsat])} | {cell(m[current], 1e6)} | "
                            f"{cell(ratio(m, current))} | {cell(m['eq_out_cm_v'])} | {cell(m['gain11_62m5mhz_db'])} | "
                            f"{cell(m['th_sp_in_v'])} / {cell(m['th_sn_in_v'])} |")
        lines += ["", f"### {label}: {sum(by_supply.values())} of {len(ok)} points", ""]
        if rows:
            lines += ["By supply: " + ", ".join(f"{count} at {vdd:.2f} V" for vdd, count in sorted(by_supply.items())) + ".", "",
                      ("| point | code | tail | drain, V | saturation voltage, V | current, µA | current / irx | equalizer output CM, V | "
                      "code 11 at 62.5 MHz, dB | sp / sn thresholds, V |"), "|---|---|---|---|---|---|---|---|---|---|", *rows]
    return lines


def timed_out_lines(units: dict) -> list[str]:
    lines = ["", "## The four provisioned points that timed out in the campaign", "",
             ("| point | setup | irx, µA | follower / equalizer / slicer tails, µA | equalizer tail node, V | equalizer output CM, V | DC gain, V/V | "
             "code 11 at 31.25 / 62.5 MHz, dB | sp / sn thresholds, V | transient operating points |"), "|---|---|---|---|---|---|---|---|---|---|"]
    setups = (("prov-ramp", "provisioned code {code}, ramp"), ("reset-ramp", "reset code 0, ramp"),
              ("ideal-dc", "ideal current, committed sweep"), ("ideal-ramp", "ideal current, ramp"))
    for pvt in TIMED_OUT:
        for group, label in setups:
            u = good(units, group).get(pvt)
            if not u:
                lines.append(f"| {pvt} | {label.format(code='n/a')} | not verified | — | — | — | — | — | — | — |")
                continue
            m = u["measurements"]
            real = "irx_a" in m
            lines.append(
                f"| {pvt} | {label.format(code=u['params'].get('rtrim'))} | {cell(m['irx_a'], 1e6) if real else '—'} | "
                + (" / ".join(cell(m[k], 1e6) for _, k, _, _ in TAILS) if real else "—")
                + f" | {cell(m['v_st'])} | {cell(m['eq_out_cm_v'])} | {cell(m['eq_gain_dc'])} | "
                f"{cell(m['gain11_31m25mhz_db'])} / {cell(m['gain11_62m5mhz_db'])} | {cell(m['th_sp_in_v'])} / {cell(m['th_sn_in_v'])} | {u['transient_ops']} |")
    return lines


ORDER: list[str] = [point.corner_id for point in c.points()]
WHAT = {"reset-dc": "committed `bias-rx-ac`, code 0", "reset-ramp": "ramp bench, code 0",
        "reset-term-m0": "`bias-rx-term`, 100BASE-TX, code 0", "reset-term-m1": "`bias-rx-term`, 10BASE-T, code 0",
        "prov-ramp": "ramp bench, provisioned code", "ideal-dc": "committed `bias-rx-ac-ideal`", "ideal-ramp": "ideal-current ramp bench"}


def results(record: dict) -> str:
    """Render the complete plan, including any carried units."""
    units, git, stamp = record["units"], record["git"], record["stamp_sha256"]
    original = record["record_id"] == ORIGINAL_ID
    source = ORIGINAL_RAMP if original else ALTER_RAMP
    passed = [u for u in units.values() if u["status"] == "pass"]
    jobs = sorted({u["execution"]["job_id"] for u in passed})
    inputs = {name: sha for u in units.values() for name, sha in u["includes"].items()}
    lines = [
        f"# Loaded RX front end at the reset and provisioned reference codes over M81 ({record['record_id']})", "",
        "- **Issue**: #155. **Evidence class**: schematic (pre-layout); a characterization with no pass threshold; scores no spec row.",
        (f"- Git commit `{git['commit'][:12]}` ({'dirty' if git['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK `{record['pdk_variant']}` and model stamp `{stamp[:16]}`."),
        "- **Inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) + ".",
        "- **Fleet jobs**: " + (", ".join(jobs) or "none") + ".",
        (f"- **Units**: {len(passed)} of {len(units)} verified: the report row, the worker's receipt and the scalars are of one "
        "completed run of the staged deck and includes at the unit's PVT point. The JSON keeps each receipt, the scalars' text and "
        "the solver's log (`rx_check.py recheck`)."),
        *([f"- **Note**: {record['note']}"] if record.get("note") else []),
        f"- The provisioned codes come from [`{record['source_record']}`]({record['source_record']}) (SHA-256 `{record['source_sha256']}`).",
        (f"- The ramp bench replaces `{SWEEP}` with `{RAMP[0]}` on `{source}` (5 mV/us) and reads the same thresholds, levels and rails. "
        f"Every real-bias deck other than the committed sweep carries `{SETTLED_OPTRAN}`: where DC stepping fails, the operating point is "
        "the end of a 500 us transient run, not of ngspice's default 10 us. The last column below counts those runs from the solver's log."),
        "", "## Units and solver starts", "",
        "| group | what runs | planned | verified | every operating point from DC stepping | with a transient operating point | not verified |",
        "|---|---|---|---|---|---|---|"]
    if not original:
        lines.insert(2, "- The ramp is enabled only after AC. A reset restores the zero-input source before the final operating point. "
                     "Every verified ramp measured 0 V at both operating points and spanned −0.5 to +0.5 V in transient. "
                     "Output common mode is the mean of both outputs at the final operating point.")
    if "carried_sha256" in record:
        lines.insert(2, f"- This record supersedes the ramp results of [{ORIGINAL_ID}]({ORIGINAL.stem}.md). "
                     "Transient operating points could use the old ramp's −0.5 V start during DC and AC. "
                     f"The new JSON holds all ramp units. Sweeps and terminal units come from [{ORIGINAL.name}]({ORIGINAL.name}) "
                     f"(SHA-256 `{record['carried_sha256']}`). Counts below combine both launches.")
    label_terms = "carried_sha256" in record and record["record_id"] != UNLABELLED_ID
    if label_terms:
        count = sum(u["variant"] == "term" for u in units.values())
        lines.insert(3, f"- **The {count} carried terminal units are historical**: their `bias-rx-term` decks drove the high boost selects "
                     "of code 11 at 1 V, not AVDD (issue #224), and were not run again for this record. Every terminal value below is from those decks.")
    for group in GROUPS:
        mine = [u for u in units.values() if u["group"] == group]
        ok = [u for u in mine if u["status"] == "pass"]
        what = WHAT[group] + (", high boost selects at 1 V (historical)" if label_terms and mine and mine[0]["variant"] == "term" else "")
        lines.append(f"| {group} | {what} | {len(mine)} | {len(ok)} | {sum(clean(u) for u in ok)} | "
                     f"{sum(not clean(u) for u in ok)} | {len(mine) - len(ok)} |")
    lines += ["", "| temperature, C | planned | not verified | verified with a transient operating point |", "|---|---|---|---|"]
    for temp in sorted({u["point"]["temp_c"] for u in units.values()}):
        mine = [u for u in units.values() if u["point"]["temp_c"] == temp]
        lines.append(f"| {temp:g} | {len(mine)} | {sum(u['status'] != 'pass' for u in mine)} | "
                     f"{sum(u['status'] == 'pass' and not clean(u) for u in mine)} |")
    started = [(uid, u) for uid, u in units.items() if u["status"] == "pass" and not clean(u) and u["group"] != "reset-dc"]
    if started:
        lines += ["", "Ramp and terminal units with a 500 us transient operating point (count, stepping failures): "
                  + "; ".join(f"{uid} ({u['transient_ops']}, {u['stepping_failures']})" for uid, u in started) + "."]
    lines += settled_lines(record)
    lines += method_lines(units)
    lines += summary_lines("Reset code 0 over M81", good(units, "reset-ramp"),
                           {"0": good(units, "reset-term-m0"), "1": good(units, "reset-term-m1")})
    lines += summary_lines("Provisioned code over M81", good(units, "prov-ramp"), {})
    lines += headroom_lines(units)
    lines += timed_out_lines(units)
    lines += point_lines("Reset code 0: every point", good(units, "reset-ramp"),
                         {"0": good(units, "reset-term-m0"), "1": good(units, "reset-term-m1")})
    lines += point_lines("Provisioned code: every point", good(units, "prov-ramp"), {})
    rejected = [f"- {uid}: {u['status']}" for uid, u in units.items() if u["status"] != "pass"]
    if rejected:
        lines += ["", "## Not verified", "", *rejected]
    return "\n".join(lines) + "\n"


def complete_record(record: dict, expected: dict) -> dict:
    """Supply only unchanged non-ramp units from the pinned prior launch."""
    if "carried_sha256" not in record:
        return record
    if record["carried_sha256"] != c.file_sha256(ORIGINAL):
        raise ValueError("the carried fleet record has changed")
    prior = c.read_json(ORIGINAL)
    ramps = {uid for uid, u in expected.items() if u["variant"] == "ramp"}
    if (prior["stamp_sha256"] != record["stamp_sha256"] or prior["pdk_variant"] != record["pdk_variant"]
            or record["units"].keys() != ramps or prior["units"].keys() != expected.keys()):
        raise ValueError("the carried record and new ramps do not cover the plan")
    return {**record, "units": prior["units"] | record["units"]}


def collect(note: str | None = None) -> int:
    found = c.read_json(BUILD / "report.json")
    units = json.loads((BUILD / "units.json").read_text())
    stamp = c.followup_stamp(BUILD / REQUEST)
    digest, expected, source = expected_units(stamp)
    ramps_only = units.keys() == {uid for uid, u in expected.items() if u["variant"] == "ramp"}
    if ramps_only:
        # The terminal units come from the original launch, on the fragment it ran.
        expected = expected_units(stamp, carried_term=True)[1]
    if not ramps_only and units.keys() != expected.keys():
        raise SystemExit("the staged units are not this check's plan: stage again")
    for uid, meta in units.items():
        try:
            if meta != expected[uid]:
                raise ValueError("the staged unit is not the one this check plans")
            meta.update(status="pass", **read_unit(uid, meta, found, stamp))
            if meta["experiment"] == AC:
                meta["irx_op_a"] = op_bench_irx(source, meta, stamp)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            meta.update(status=f"rejected: {type(exc).__name__}: {exc}{partial_counts(uid)}", measurements={})
    git = report.git_provenance(c.REPO)
    record_id, bundle, md = c.reserve_record(git, "-rx-reset")
    record = {"record_id": record_id, "git": git, "note": note, "source_record": r10.SOURCE.name, "source_sha256": digest,
              "pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp, "units": units}
    if ramps_only:
        record["carried_sha256"] = c.file_sha256(ORIGINAL)
    complete = complete_record(record, expected)
    if problems := unit_issues(complete, expected, source):
        raise SystemExit("\n".join(problems))
    c.publish_record(bundle, md, results(complete), record)
    return 0


def recheck(path: Path) -> list[str]:
    """Problems with a committed record: its plan, its counted units' receipts, scalars and logs, and its Markdown."""
    record = json.loads(path.read_text())
    stamp = record.get("stamp_sha256")
    original = record.get("record_id") == ORIGINAL_ID
    digest, expected, source = expected_units(stamp, original=original, carried_term=original or "carried_sha256" in record)
    try:
        record = complete_record(record, expected)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return [str(exc)]
    if (record.get("source_sha256") != digest or record.get("source_record") != r10.SOURCE.name
            or record.get("pdk_variant") != c.PDK_VARIANT or record["units"].keys() != expected.keys()):
        return ["the record's plan is not this check's"]
    problems = unit_issues(record, expected, source)
    if not problems and results(record) != path.with_suffix(".md").read_text():
        problems.append("the Markdown is not what the record's units give")
    return problems


def unit_issues(record: dict, expected: dict, source: dict) -> list[str]:
    stamp = record["stamp_sha256"]
    problems = []
    for uid, unit in record["units"].items():
        issue = None
        if any(unit.get(key) != value for key, value in expected[uid].items()):
            issue = "the recorded deck, includes or parameters are not the plan's"
        elif unit.get("status") == "pass":
            try:
                counts = verified_counts(uid, unit, stamp)
                if scalars(unit, unit["execution"]["outputs"][batch.SCALARS]) != unit["measurements"]:
                    issue = "the archived scalars do not give the recorded measurements"
                elif any(unit[key] != value for key, value in counts.items()):
                    issue = "the archived solver log does not give the recorded counts"
                elif unit["experiment"] == AC and unit.get("irx_op_a") != op_bench_irx(source, unit, stamp):
                    issue = "the op bench's irx is not the source record's"
            except (ValueError, KeyError, TypeError) as exc:
                issue = str(exc)
        elif unit.get("measurements") or "execution" in unit:
            issue = "a unit that is not verified carries measurements"
        if issue:
            problems.append(f"{uid}: {issue}")
    return problems


# ---------------------------------------------------------------------------
# Local diagnostics, separate from counted fleet units
# ---------------------------------------------------------------------------

def probe_deck(deck: str) -> str:
    """Stop a ramp deck after AC. Capture device quantities while op1 is current."""
    prefix, marker, measurements = deck.partition(f"  {ALTER_RAMP}\n")
    if not marker:
        raise ValueError("expected a ramp deck with the zero-input source")
    op, ac = prefix.split("  ac lin ", 1)
    after_op, after_ac = [], []
    for name, expr in re.findall(r"^  let (m_\w+) = (.+)$", measurements, re.MULTILINE):
        if "tran1." in expr or name == "m_vd_final_op":
            continue
        target = after_ac if "ac1." in expr else after_op
        target.extend([f"  let {name} = {expr}\n", f"  print {name} >> {batch.SCALARS}\n"])
    return op + "".join(after_op) + "  ac lin " + ac + "".join(after_ac) + ".endc\n.end\n"


def probe(uid: str) -> int:
    """One local debug point. Keep it separate from both the complete deck and the fleet output."""
    request = c.read_json(BUILD / REQUEST)
    meta = c.read_json(BUILD / "units.json").get(uid)
    if not meta or meta["variant"] != "ramp" or meta != expected_units(c.followup_stamp(BUILD / REQUEST))[1][uid]:
        raise SystemExit("expected a staged ramp unit of this plan")
    deck = STAGE / f"{uid}.spice"
    work = BUILD / "probe" / "stage"
    work.mkdir(parents=True, exist_ok=True)
    copy_includes(meta, work)
    raw = deck.read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta["deck_sha256"]:
        raise SystemExit("staged ramp deck differs from the plan")
    (work / deck.name).write_text(probe_deck(raw.decode()))
    request["decks"] = [{"id": uid, "deck": f"stage/{deck.name}", "outputs": OUTPUTS, "timeout_s": timeout_of(meta)}]
    path = work.parent / REQUEST
    path.write_text(json.dumps(request))
    return batch.run_local(path, uid, cwd=c.REPO, drop_pdk_match=True)


def copy_includes(meta: dict, work: Path) -> None:
    for name, digest in meta["includes"].items():
        shutil.copy(STAGE / name, work / name)
        if c.file_sha256(work / name) != digest:
            raise SystemExit(f"include {name} differs from the planned input")


TRACE_AFTER = "  meas dc eq_cm FIND v(eqp00) AT=0\n"
TRACE_WRITE = "  wrdata sweep.txt v(sp00) v(sn00) deq\n"
TRACE_TIMEOUT_S = 3300
TRACE_READINGS = ("th_sp_in_v", "th_sn_in_v", "eq_gain_dc")
_LEVEL_RE = re.compile(r"meas dc th_sp_in_v WHEN v\(sp00\)=(\S+) RISE=1")
_VALUE_RE = re.compile(r"Reference value :\s*([-+]?\d\.\d+e[-+]\d+)")


def sweep_trace(log: str, sweep: str, level: float) -> dict:
    """Which samples of a committed sweep the solver substituted, and what the sweep reads with and without them.

    ngspice reports a sample's value once the sample is stored, at most every quarter second, so the value
    that follows a transient operating point is that sample's. ``ValueError`` when the log does not tie every
    transient operating point of the sweep to one sample.
    """
    rows = [[float(x) for x in line.split()] for line in sweep.splitlines() if line.strip()]
    vd, sp, sn, deq = ([row[i] for row in rows] for i in (0, 1, 3, 5))
    keys = [round(v, 6) for v in vd]
    parts = [part for part in log.split("Doing analysis") if re.search(r"^th_sp_in_v\s*=", part, re.MULTILINE)]
    if len(parts) != 1 or len(keys) < 3 or len(set(keys)) != len(keys) or keys != sorted(keys):
        raise ValueError("the log or the written sweep is not one swept analysis")
    body = parts[0].split("No. of Data Rows")[0]
    pieces = _VALUE_RE.split(body)
    substituted = set()
    for text, value in zip(pieces[0::2], pieces[1::2]):
        if (n := text.count("Transient op started")) > 1:
            raise ValueError("two transient operating points before one sample's value")
        if n:
            substituted.add(round(float(value), 6))
    if len(substituted) != body.count("Transient op started") or not substituted <= set(keys):
        raise ValueError("a transient operating point is not tied to one sweep sample")
    every = list(range(len(keys)))
    solved = [i for i in every if keys[i] not in substituted]

    def crossings(y: list[float], rising: bool, index: list[int]) -> list[float]:
        return [vd[a] + (level - y[a]) * (vd[b] - vd[a]) / (y[b] - y[a]) for a, b in pairwise(index)
                if (y[a] < level <= y[b] if rising else y[a] > level >= y[b])]

    def at(x: float, index: list[int]) -> float:
        below, above = max(i for i in index if vd[i] <= x + 1e-9), min(i for i in index if vd[i] >= x - 1e-9)
        if below == above:
            return deq[below]
        return deq[below] + (deq[above] - deq[below]) * (x - vd[below]) / (vd[above] - vd[below])

    def flipped(i: int) -> bool:
        below, above = max(j for j in solved if j < i), min(j for j in solved if j > i)
        return any((y[below] > level) == (y[above] > level) != (y[i] > level) for y in (sp, sn))

    edge = [i for i in every if keys[i] in substituted and (i < solved[0] or i > solved[-1])]
    reading = {}
    for name, index in (("all", every), ("dc_solved", solved)):
        up, down = crossings(sp, True, index), crossings(sn, False, index)
        reading[name] = {"th_sp_in_v": up[0] if up else None, "th_sn_in_v": down[0] if down else None,
                         "eq_gain_dc": (at(0.3, index) - at(-0.3, index)) / 0.6,
                         "sp_rises": len(up), "sn_falls": len(down)}
    return {"samples": len(keys), "level_v": level, "stepping_failures": body.count("stepping failed"),
            "substituted": sorted(substituted), "substituted_at_an_end": len(edge),
            "flipped": [keys[i] for i in every if keys[i] in substituted and i not in edge and flipped(i)],
            "readings": reading}


def trace_results(record: dict) -> str:
    """The Markdown of a trace record, from the record alone."""
    t, unit = record["trace"], record["unit"]
    rows = {"th_sp_in_v": "`sp` threshold, V", "th_sn_in_v": "`sn` threshold, V", "eq_gain_dc": "equalizer DC gain, V/V",
            "sp_rises": "rises of `sp` through the level", "sn_falls": "falls of `sn` through the level"}

    def shown(value) -> str:
        return "n/a" if value is None else str(value) if isinstance(value, int) else f"{value:+.5f}"

    lines = [f"# Sweep trace: `{record['unit_id']}`", "",
             f"Record `{record['record_id']}`, commit `{record['git']['short']}`"
             + (" (dirty tree)" if record["git"].get("dirty") else "") + ".", "",
             "**A local diagnostic of one unit. It is not a fleet execution, it counts no unit and it scores no row.**",
             f"It runs the staged deck of `{record['unit_id']}` (sha256 `{unit['deck_sha256']}`, the deck the fleet",
             f"was sent) on this host with one added line, `{TRACE_WRITE.strip()}`, after the deck's last sweep",
             f"measurement. Solver: {record['ngspice']}. The run took {record['duration_s']:.0f} s.", "",
             f"- The sweep has {t['samples']} samples. DC stepping failed {t['stepping_failures']} times, and the solver",
             f"  replaced {len(t['substituted'])} samples by the end of a transient operating point.",
             f"- {len(t['flipped'])} of those samples read a slicer output on the other side of {t['level_v']:g} V from",
             "  the nearest samples solved at DC on both sides, which agree with each other.",
             f"- {t['substituted_at_an_end']} substituted samples have no sample solved at DC on one side.", "",
             "| Reading | Every sample, as the deck measures | Samples solved at DC only | The deck's own scalar |",
             "|---|---|---|---|"]
    for key, label in rows.items():
        lines.append(f"| {label} | {shown(t['readings']['all'][key])} | {shown(t['readings']['dc_solved'][key])} | "
                     f"{shown(record['scalars'][key]) if key in record['scalars'] else ''} |")
    lines += ["", "The thresholds are the first rise of `sp` and the first fall of `sn` through the level, interpolated",
              "between neighbouring samples, as `meas ... WHEN` reads them. The gain is the equalizer output",
              "difference between +0.3 V and −0.3 V of input over 0.6 V. The log, the written sweep and the",
              "scalars are kept in the JSON beside this file.", ""]
    return "\n".join(lines)


def trace_issues(record: dict) -> list[str]:
    """Problems with a trace record: its readings, its agreement with the deck's scalars, and its Markdown."""
    problems = []
    try:
        if sweep_trace(record["log"], record["sweep"], record["trace"]["level_v"]) != record["trace"]:
            problems.append("the archived log and sweep do not give the recorded trace")
        measured = runner.parse_measurements(record["scalars_text"])
        if any(measured.get(name) != record["scalars"][name] for name in TRACE_READINGS):
            problems.append("the archived scalars are not the recorded ones")
        for name in TRACE_READINGS:
            if abs(record["trace"]["readings"]["all"][name] - record["scalars"][name]) > 2e-6:
                problems.append(f"{name}: every sample of the written sweep does not give the deck's scalar")
        for key, text in (("log_sha256", record["log"]), ("sweep_sha256", record["sweep"])):
            if hashlib.sha256(text.encode()).hexdigest() != record[key]:
                problems.append(f"{key} is not the archived text's")
    except (ValueError, KeyError, TypeError) as exc:
        problems.append(f"{type(exc).__name__}: {exc}")
    return problems


def trace(uid: str) -> int:
    """Run one staged committed-sweep unit here with its sweep written out, and record what was substituted."""
    git = report.git_provenance(c.REPO)
    units = json.loads((BUILD / "units.json").read_text())
    meta, deck = units.get(uid), (STAGE / f"{uid}.spice").read_text() if uid in units else ""
    if meta is None or meta["variant"] != "dc" or meta["experiment"] != AC:
        raise SystemExit(f"{uid!r} is not a staged committed-sweep unit of `{AC}`")
    if meta != expected_units(c.followup_stamp(BUILD / REQUEST))[1][uid]:
        raise SystemExit("the staged unit is not the one this check plans: stage again")
    check_deck(uid, meta, deck)
    level = _LEVEL_RE.search(deck)
    if hashlib.sha256(deck.encode()).hexdigest() != meta["deck_sha256"] or deck.count(TRACE_AFTER) != 1 or not level:
        raise SystemExit("the staged deck is not the planned one, or it no longer measures the sweep as expected")
    work = BUILD / f"trace-{uid}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    copy_includes(meta, work)
    root = batch.find_pdk().path.parent
    (work / "deck.spice").write_text(deck.replace(TRACE_AFTER, TRACE_AFTER + TRACE_WRITE).replace("$PDK_ROOT", str(root)))
    version = subprocess.run(["ngspice", "--version"], capture_output=True, text=True, check=False).stdout
    started = time.monotonic()
    with (work / "log.txt").open("w") as log:  # one stream, as the order of values and solver notes is the evidence
        code = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=work, stdout=log, stderr=subprocess.STDOUT,
                              timeout=TRACE_TIMEOUT_S, check=False).returncode
    duration = time.monotonic() - started
    if code:
        raise SystemExit(f"ngspice exit {code}: see {work / 'log.txt'}")
    log_text, sweep_text = (work / "log.txt").read_text(errors="replace"), (work / "sweep.txt").read_text()
    scalars_text = (work / batch.SCALARS).read_text()
    measured = scalars(meta, scalars_text)
    record_id, bundle, md = c.reserve_record(git, "-rx-sweep-trace")
    record = {"record_id": record_id, "git": git, "unit_id": uid, "unit": meta, "added_line": TRACE_WRITE.strip(),
              "ngspice": next((line.strip("* \n") for line in version.splitlines() if "ngspice-" in line), "unknown"),
              "duration_s": round(duration, 1), "scalars": {name: measured[name] for name in TRACE_READINGS},
              "trace": sweep_trace(log_text, sweep_text, float(level.group(1))),
              "log_sha256": hashlib.sha256(log_text.encode()).hexdigest(),
              "sweep_sha256": hashlib.sha256(sweep_text.encode()).hexdigest(),
              "scalars_text": scalars_text, "log": log_text, "sweep": sweep_text}
    if problems := trace_issues(record):
        raise SystemExit("\n".join(problems))
    c.publish_record(bundle, md, trace_results(record), record)
    return 0


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and args in ([], ["--ramps-only"]):
        stage(bool(args))
    elif command == "submit" and args in ([], ["--resume"]):
        sys.exit(submit(bool(args)))
    elif command == "attach" and not args:
        sys.exit(attach())
    elif command == "collect" and (not args or (len(args) == 2 and args[0] == "--note")):
        sys.exit(collect(*args[1:]))
    elif command == "recheck" and len(args) == 1:
        problems = recheck(Path(args[0]))
        print("\n".join(problems) or f"{args[0]}: every unit rechecks")
        if not problems and Path(args[0]).name == ORIGINAL.name:
            print("Historical replay only. See the zero-input correction for the withdrawn operating points and AC readings.")
        sys.exit(1 if problems else 0)
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    elif command == "probe" and len(args) == 1:
        sys.exit(probe(args[0]))
    elif command == "trace" and len(args) == 1:
        sys.exit(trace(args[0]))
    elif command == "retrace" and len(args) == 1:
        problems = trace_issues(json.loads(Path(args[0]).read_text()))
        if not problems and trace_results(json.loads(Path(args[0]).read_text())) != Path(args[0]).with_suffix(".md").read_text():
            problems.append("the Markdown is not what the record gives")
        print("\n".join(problems) or f"{args[0]}: the trace reproduces")
        sys.exit(1 if problems else 0)
    else:
        sys.exit(__doc__)
