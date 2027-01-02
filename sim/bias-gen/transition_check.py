#!/usr/bin/env python3
"""Every reference-code transition in both speed modes over M81 (issue #155).

The start-up bench times six end-to-end steps. This check is that bench's
circuit with the speed mode held from the supply ramp and one code transition
every 5 us. Two walks per mode and PVT point:

  pairs  the first commit from reset (0 to the process case's code at 200 us),
         then all 992 ordered pairs of codes once each, as one closed walk.
         Every bit switches together on a 1 ps edge.
  edges  the first commit, then 0 <-> 31, 15 <-> 16, 10 <-> 21 and 0 <-> 28
         with slower edges and with the bits skewed against each other.

Per transition it reports the time from the first switching bit to the last entry into
+/-1 % of the live output's settled value (iref100 or iref10), that value, the
current's maximum and minimum, and the lowest voltage any shunt's drain or
source reaches. Per unit it records the signed extrema of every shunt terminal
over the whole waveform. It measures the reference current only, not the MDI.
The first commit's code is from the verified calibration sweeps in
20270101-002943-56f239b.json, as in recommit10_check.py.

  python3 sim/bias-gen/transition_check.py stage
  python3 sim/bias-gen/transition_check.py submit [--resume]
  python3 sim/bias-gen/transition_check.py collect [--note TEXT]
  python3 sim/bias-gen/transition_check.py recheck <record.json>
  python3 sim/bias-gen/transition_check.py local <unit-id>

``collect`` keeps each counted unit's receipt and outputs in the record, and
``recheck`` repeats the receipt match and the derivation at the recorded
revision. ``local`` runs one staged unit on this host (a debug point).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import campaign as c
import recommit10_check as r10
from harness import batch, report, runner, toolchain
from harness import testbench as tb_mod
from measure.reference_trim import RT_BITS, SHUNT_VOLTAGE_LIMITS

BUILD = c.BUILD / "transitions"
STAGE = BUILD / "stage"
REQUEST = "transitions.request.json"
EXPERIMENT, FRAGMENT = r10.EXPERIMENT, r10.FRAGMENT
CODES = 2 ** RT_BITS
#: The first commit, as in the start-up bench, then one transition per segment.
COMMIT_US, SEGMENT_US = 200, 5
#: Where in a segment the settled value is read. The window of every other
#: measurement of the segment ends here.
SETTLED_US = 4.9
BAND = 0.01
#: The mode pin from the supply ramp on: low, or following the supply.
MODES = {"100": "Vm mode10 0 0", "10": "Vm mode10 0 PWL(0 0 10u {vdd_val})"}
LIVE = {"100": "i(vi100)", "10": "i(vi10)"}
KINDS = ("pairs", "edges")
FAST_EDGE_S = 1e-12
EDGES_S = (1e-9, 10e-9)
# Span of the five bit slots. Only slots whose bit switches produce an edge.
SKEWS_S = (1e-9, 10e-9, 100e-9)
#: Walked both ways with every variant: all five bits one way, the carry into
#: the top bit (four bits against one), alternate bits against each other, and
#: the top three bits alone, whose release drives the shunt nodes lowest.
VARIED = ((0, 31), (15, 16), (10, 21), (0, 28))
TABLE = "transitions.txt"
COLUMNS = ("settle_s", "settled_a", "max_a", "min_a", "node_min_v")
#: What a table cell holds when its measurement did not run.
MISSING = -9.0
OUTPUTS = [batch.SCALARS, TABLE]
#: DR-0001 D10's screen on a shunt's drain and source against its grounded body.
JUNCTION_V = SHUNT_VOLTAGE_LIMITS["vdb"][0]
EXTREMA = r10.EXTREMA
SCALAR_NAMES = ["f0", "f0_early", "rtpre", "transient_end"]
UNIT_TIMEOUT_S = 900
MAX_UNITS = 27
# Its immutable summaries rank times from slot zero, even when that bit did not switch.
SLOT_TIMED_RECORD = "20270101-092425-b0ed219"
# The filed archive also preserves the complete input plan for shallow checkouts.
SLOT_TIMED_SHA256 = "bd5a16f8a93d96252985496826294ce0b0f9a46ab59bd86e4346dd873394b167"
#: Earlier records of the same netlist that timed one of these transitions
#: over 100 us segments: (record, unit prefix, scalar, step time in s, mode, kind of transition).
EARLIER = (("20270101-002943-56f239b.json", "bias-gen-startup_", "tc100", 200e-6, "100", "first"),
           ("20270101-070534-2d702f7-recommit10.json", "recommit10_", "rc", 700e-6, "10", (0, 31)))


@dataclasses.dataclass(frozen=True)
class Step:
    """The PWL delays are measured from the segment start, including any idle slots."""
    code: int
    edge_s: float = FAST_EDGE_S
    delays_s: tuple[float, ...] = (0.0,) * RT_BITS
    label: str = "1 ps edge"
    #: One of the `edges` walk's variants, not a step that only moves to the next pair.
    varied: bool = False
    #: First and last switching bit in a ripple. Other stimuli start at the segment boundary.
    ripple_bits: tuple[int, int] | None = None

    @property
    def first_edge_s(self) -> float:
        return self.delays_s[self.ripple_bits[0]] if self.ripple_bits else 0.0

    @property
    def last_edge_s(self) -> float:
        return self.delays_s[self.ripple_bits[1]] if self.ripple_bits else max(self.delays_s)


def closed_walk() -> list[int]:
    """Codes from 0 back to 0 that take every ordered pair of distinct codes exactly once."""
    unused = {a: [b for b in range(CODES) if b != a] for a in range(CODES)}
    stack, walk = [0], []
    while stack:
        if unused[stack[-1]]:
            stack.append(unused[stack[-1]].pop())
        else:
            walk.append(stack.pop())
    return walk[::-1]


def pair_steps(code: int) -> list[Step]:
    """The first commit to ``code``, then the closed walk entered at ``code``."""
    walk = closed_walk()[:-1]
    at = walk.index(code)
    return [Step(code), *(Step(b) for b in [*walk[at + 1:], *walk[:at + 1]])]


def ripple(b: int, slots: tuple[float, ...], bits: list[int] | range) -> Step:
    """Keep the fleet's PWL slots, but time and name only the edges that occur."""
    first, last = min(bits, key=slots.__getitem__), max(bits, key=slots.__getitem__)
    skew = slots[last] - slots[first]
    label = f"bit {first} first, bit {last} {1e9 * skew:g} ns late"
    return Step(b, delays_s=slots, ripple_bits=(first, last), label=label, varied=True)


def variants(a: int, b: int) -> list[Step]:
    """The step from ``a`` to ``b`` on each edge and each skew."""
    rising = [k for k in range(RT_BITS) if not a >> k & 1 and b >> k & 1]
    falling = [k for k in range(RT_BITS) if a >> k & 1 and not b >> k & 1]
    steps = [Step(b, varied=True), *(Step(b, edge_s=e, label=f"{1e9 * e:g} ns edge", varied=True) for e in EDGES_S)]
    for skew in SKEWS_S:
        ns = f"{1e9 * skew:g} ns"
        if rising and falling:
            orders = ((f"rising bits {ns} late", rising), (f"falling bits {ns} late", falling))
            steps += [Step(b, delays_s=tuple(skew if k in late else 0.0 for k in range(RT_BITS)), label=label, varied=True)
                      for label, late in orders]
        else:
            slots = tuple(k * skew / (RT_BITS - 1) for k in range(RT_BITS))
            bits = rising or falling
            steps += [ripple(b, slots, bits), ripple(b, slots[::-1], bits)]
    return steps


def edge_steps(code: int) -> list[Step]:
    """The first commit, then each varied pair both ways on every variant."""
    steps, held = [Step(code)], code
    for a, b in VARIED:
        if held != a:
            steps.append(Step(a))
        for there, back in zip(variants(a, b), variants(b, a), strict=True):
            steps += [there, back]
        held = a
    return steps


STEPS = {"pairs": pair_steps, "edges": edge_steps}


def times_us(steps: list[Step]) -> list[int]:
    return [COMMIT_US + SEGMENT_US * k for k in range(len(steps))]


def transitions(steps: list[Step]) -> list[tuple[int, int]]:
    """``(from, to)`` of each step, the first from the reset code."""
    return list(zip([c.RTRIM_RESET, *(s.code for s in steps)], (s.code for s in steps)))


def sources(steps: list[Step]) -> list[str]:
    """One PWL source per bit: low through the ramp, then each step's edge at its delay."""
    lines = []
    for k in range(RT_BITS):
        points, held = ["0 0"], 0
        for at, step in zip(times_us(steps), steps, strict=True):
            new = step.code >> k & 1
            if new != held:
                start = at + 1e6 * step.delays_s[k]
                level = {0: "0", 1: "{vdd_val}"}
                points.append(f"{start:.6f}u {level[held]} {start + 1e6 * step.edge_s:.6f}u {level[new]}")
                held = new
        # continuation lines: a walk of 993 steps is one long source
        rows = [" ".join(points[i:i + 8]) for i in range(0, len(points), 8)]
        lines += [f"Vrt{k} rt{k} 0 PWL({rows[0]}", *(f"+ {row}" for row in rows[1:]), "+ )"]
    return lines


def fragment(text: str, mode: str, steps: list[Step]) -> str:
    """The start-up fragment with the mode held from the ramp and the walk on the code bits."""
    kept, dropped, modes = [], 0, 0
    for line in text.splitlines():
        if re.match(r"Vrt\d rt\d 0 PWL\(", line):
            dropped += 1
        elif line.startswith("Vm mode10 0 "):
            modes += 1
            kept.append(MODES[mode])
        elif not line.startswith(("* the reference code is 0", "* then recommits")):
            kept.append(line)
    if dropped != RT_BITS or modes != 1:
        raise SystemExit("the start-up fragment's mode or reference-code sources are not as expected")
    return "\n".join([*kept, f"* reference code 0 through the ramp, committed at {COMMIT_US} us, then one step every {SEGMENT_US} us",
                      *sources(steps)]) + "\n"


def absolute_entry(k: int, at: int, read: str) -> list[str]:
    """Only for rebuilding the original fleet decks, which interpolated absolute error."""
    return [f"let o = (time lt {at}u) + (time ge {at}u)*(abs(c-rf{k})-{BAND}*rf{k})",
            f"meas tran rc{k} when o=0 cross=last from={at - 1}u to={read}"]


def signed_entry(k: int, at: int, read: str) -> list[str]:
    """Interpolate the last return through either band boundary on the signed trace.

    The last outside sample selects the boundary. Its neighbour can be on the
    opposite side of the target, so taking magnitudes before interpolation
    would delay the crossing. Index zero precedes every commit.
    """
    return [f"let err = c-rf{k}",
            f"let n = vecmax(vector(length(time))*(time ge {at}u)*(time lt {read})*(abs(err) gt {BAND}*rf{k}))",
            "if n > 0",
            f"let boundary = (2*(err[n] gt 0)-1)*{BAND}*rf{k}",
            f"let rc{k} = time[n]+(time[n+1]-time[n])*(boundary-err[n])/(err[n+1]-err[n])",
            "else",
            f"let rc{k} = {at}e-6",
            "end"]


def bench(tb, mode: str, steps: list[Step], *, legacy_abs: bool = False):
    """Time every step of the walk, and keep the start-up bench's shunt extrema."""
    times = times_us(steps)
    keep = [a for a in tb.analyses if re.match(r"(meas tran \S+ \S+ rt\d_|let rt\d_)", a)]
    nodes = [f"v(xb.rt{k})" for k in range(RT_BITS)]
    analyses = ["set measdgt=9", f"tran 0.1u {times[-1] + SEGMENT_US}u", f"let c = {LIVE[mode]}",
                f"meas tran f0_early find c at={COMMIT_US - 50}u", f"meas tran f0 find c at={COMMIT_US - 1}u",
                "let rts = " + "+".join(f"v(rt{k})" for k in range(RT_BITS)),
                f"meas tran rtpre max rts from=0 to={COMMIT_US - 0.1}u",
                # the lowest drain or source of the five shunts, sample by sample
                f"let low = {nodes[0]}", *(f"let low = 0.5*(low+{n}-abs(low-{n}))" for n in nodes[1:])]
    entry = absolute_entry if legacy_abs else signed_entry
    for k, at in enumerate(times):
        read = f"{at + SETTLED_US:g}u"
        analyses += [f"meas tran rf{k} find c at={read}",
                     *entry(k, at, read),
                     f"meas tran rp{k} max c from={at}u to={read}",
                     f"meas tran rn{k} min c from={at}u to={read}",
                     f"meas tran lo{k} min low from={at}u to={read}"]
    cells = {"settle_s": "tran1.rc{k}-{at}e-6", "settled_a": "tran1.rf{k}", "max_a": "tran1.rp{k}",
             "min_a": "tran1.rn{k}", "node_min_v": "tran1.lo{k}"}
    # One row per step in a plot of its own, whose first vector is the scale wrdata writes first.
    analyses += [*keep, "setplot new", *(f"let {name} = vector({len(steps)})*0{MISSING:+g}" for name in COLUMNS)]
    analyses += [f"let {name}[{k}] = {cells[name].format(k=k, at=at)}" for k, at in enumerate(times) for name in COLUMNS]
    analyses += ["set wr_singlescale", "set numdgt=5", f"wrdata {TABLE} " + " ".join(COLUMNS[1:]), "set numdgt=10", "setplot tran1"]
    measure = {n: f"tran1.{n}" for n in (*SCALAR_NAMES[:-1], *EXTREMA)}
    measure["transient_end"] = "vecmax(tran1.time)"
    return dataclasses.replace(tb, analyses=analyses, measure=measure, checks={})


def unit_id(kind: str, mode: str, corner_id: str) -> str:
    return f"tr-{kind}-{mode}_{corner_id}"


def plan(pdk, digest: str, refs: dict, stage: Path | None = None, *, sim_dir: Path | None = None,
         legacy_abs: bool = False) -> dict:
    """Compose the expected units independently of units.json, optionally writing their inputs."""
    tb = tb_mod.load((sim_dir or c.SIM) / EXPERIMENT / "testbench")
    source = tb.captured_netlist().decode()
    files = {str(path): path.name for path in (tb.netlist, *tb.subckts)}
    hashes = {}
    for path, data in zip(tb.subckts, tb.captured_subckts(), strict=True):
        hashes[path.name] = hashlib.sha256(data).hexdigest()
        if stage is not None:
            (stage / path.name).write_bytes(data)
    units, variants_by_name = {}, {}
    for point in c.points():
        ref = refs[point.corner.name]
        params = {"rtrim": ref["code"]}
        # pairs and edges alternate so every fleet shard gets the same mix of long and short decks
        for mode in MODES:
            for kind in KINDS:
                mine = f"tr_{kind}_{mode}_c{ref['code']}.spice"
                if mine not in variants_by_name:
                    steps = STEPS[kind](ref["code"])
                    walk = fragment(source, mode, steps).encode()
                    hashes[mine] = hashlib.sha256(walk).hexdigest()
                    if stage is not None:
                        (stage / mine).write_bytes(walk)
                    variants_by_name[mine] = bench(tb, mode, steps, legacy_abs=legacy_abs)
                variant = variants_by_name[mine]
                name = unit_id(kind, mode, point.corner_id)
                deck, included = batch.relocate(batch.with_scalars(runner.compose_deck(
                    dataclasses.replace(variant, params={**variant.params, **params}), pdk, point, num_threads=1),
                    variant.measure), pdk, files)
                if deck.count(f'"{FRAGMENT}"') != 1:
                    raise SystemExit("the composed deck no longer includes the bench fragment as expected")
                deck = deck.replace(f'"{FRAGMENT}"', f'"{mine}"')
                if stage is not None:
                    (stage / f"{name}.spice").write_text(deck)
                included = [mine if x == FRAGMENT else x for x in included]
                units[name] = {"point": point.as_dict(), "params": params, "kind": kind, "mode": mode,
                               "source_sha256": digest, "source_unit": f"bias-gen-op_{ref['source']}",
                               "deck_sha256": hashlib.sha256(deck.encode()).hexdigest(),
                               "includes": {x: hashes[x] for x in included}}
                r10.check_calibration(name, units[name], digest, refs, deck=deck)
    return units


def expected_units(stamp: str, *, sim_dir: Path | None = None, legacy_abs: bool = False) -> tuple[str, dict]:
    """Rebuild the receipt keys offline. Relocation removes the local PDK path."""
    source = sim_dir / "bias-gen" / "records" / r10.SOURCE.name if sim_dir else r10.SOURCE
    sim_dir = sim_dir or c.SIM
    digest, refs = r10.calibration(stamp, source=source)
    pdk = c.pinned_pdk(sim_dir)
    return digest, plan(pdk, digest, refs, sim_dir=sim_dir, legacy_abs=legacy_abs)


def archived_plan(commit: str, stamp: str) -> tuple[str, dict]:
    """Recover the original 324 input keys without Git history or live circuit files."""
    # Never take expected keys from the caller's unchecked archive. The original
    # record contains the staged metadata alongside each execution and summary.
    raw = (Path(__file__).parent / "records" / f"{SLOT_TIMED_RECORD}-transitions.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SLOT_TIMED_SHA256:
        raise ValueError("the archived transition input snapshot has changed")
    snapshot = json.loads(raw)
    digest, _ = r10.calibration(stamp)
    if snapshot["git"]["commit"] != commit or snapshot["source_sha256"] != digest:
        raise ValueError("the archived input snapshot does not match the revision and calibration")
    keys = ("point", "params", "kind", "mode", "source_sha256", "source_unit", "deck_sha256", "includes")
    ids = (unit_id(kind, mode, p.corner_id) for p in c.points() for mode in MODES for kind in KINDS)
    return digest, {uid: {k: snapshot["units"][uid][k] for k in keys} for uid in ids}


def recorded_plan(record: dict) -> tuple[str, dict]:
    """Read only data files at the recorded commit. Never run code from that revision."""
    git, rid = record["git"], record["record_id"]
    commit, stamp = git["commit"], record["stamp_sha256"]
    if (not re.fullmatch(r"[0-9a-f]{40}", commit) or git["short"] != commit[:7]
            or not report.RECORD_ID_RE.fullmatch(rid) or not rid.endswith("-" + commit[:7])):
        raise ValueError("record ID and Git revision must identify the same pinned commit")
    bench_dir = f"sim/{EXPERIMENT}/testbench"
    files = (*c.BIAS_DC_NETLISTS, f"{bench_dir}/tb.json", f"{bench_dir}/{FRAGMENT}",
             "sim/pdk.json", "sim/toolchain.json", f"sim/bias-gen/records/{r10.SOURCE.name}")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        for name in files:
            blob = report.git_blob(c.REPO, commit, name)
            if blob is None:
                if rid == SLOT_TIMED_RECORD:
                    return archived_plan(commit, stamp)
                raise ValueError(f"{name} unavailable at {commit}")
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blob)
        return expected_units(stamp, sim_dir=root / "sim", legacy_abs=rid == SLOT_TIMED_RECORD)


def check_inputs(uid: str, meta: dict, expected: dict) -> None:
    """The deck selects the live current and the walk. Neither can be relabelled."""
    if uid not in expected:
        raise ValueError("unexpected transition unit ID")
    if not isinstance(meta, dict):
        raise TypeError("expected transition unit metadata")
    for key, value in expected[uid].items():
        if meta.get(key) != value:
            raise ValueError(f"{key} differs from the calibrated transition plan")


def stage() -> None:
    pdk = c.staging_pdk()
    models = batch.request_models(pdk)
    digest, refs = r10.calibration(models["pdk_expect"]["stamp_sha256"])
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    units = plan(pdk, digest, refs, STAGE)
    decks = [{"id": name, "deck": f"stage/{name}.spice", "outputs": OUTPUTS, "timeout_s": UNIT_TIMEOUT_S} for name in units]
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


# ---------------------------------------------------------------------------
# reading one unit
# ---------------------------------------------------------------------------

def table(text: str, rows: int) -> list[dict]:
    """The per-step table of a finished walk, or ``ValueError``."""
    out = []
    for line in text.splitlines():
        if line.strip():
            cells = [float(x) for x in line.split()]
            if len(cells) != len(COLUMNS) or not all(math.isfinite(x) for x in cells):
                raise ValueError("a table row is not five finite values")
            if MISSING in cells:
                raise ValueError(f"step {len(out)} has a measurement that did not run")
            row = dict(zip(COLUMNS, cells, strict=True))
            if row["settled_a"] <= 0:
                raise ValueError(f"step {len(out)} needs a positive settled_a")
            out.append(row)
    if len(out) != rows:
        raise ValueError(f"{len(out)} table rows for {rows} steps")
    return out


def scalars(text: str, steps: list[Step]) -> dict:
    """Every required scalar of a transient that ran to its end, or ``ValueError``."""
    m = runner.parse_measurements(text)
    if why_not := c.incomplete(m, [*SCALAR_NAMES, *EXTREMA]):
        raise ValueError(why_not)
    if m["transient_end"] < (COMMIT_US + SEGMENT_US * len(steps)) * 1e-6 - 1e-12:
        raise ValueError("transient stopped short")
    if m["f0_early"] <= 0:
        raise ValueError("the reset current f0_early must be positive")
    if m["rtpre"] > 1e-6 or abs(m["f0"] / m["f0_early"] - 1) > 1e-4:
        raise ValueError("the reset state had not settled at code 0 before the first commit")
    return m


def overshoot(row: dict, start_a: float) -> tuple[float, float]:
    """How far the current went beyond both its start and its settled value, as fractions of the latter."""
    return ((row["max_a"] - max(start_a, row["settled_a"])) / row["settled_a"],
            (min(start_a, row["settled_a"]) - row["min_a"]) / row["settled_a"])


def derive(meta: dict, outputs: dict[str, str], *, legacy_slots: bool = False) -> dict:
    """What the record reports of one unit, from its two output texts."""
    steps = STEPS[meta["kind"]](meta["params"]["rtrim"])
    if legacy_slots:
        # Only for comparing the original archive's summaries. Its renderer
        # treated even the unused slots as edges, with the same PWL sources.
        steps = [ripple(s.code, s.delays_s, range(RT_BITS)) if s.ripple_bits else s for s in steps]
    m = scalars(outputs[batch.SCALARS], steps)
    rows = table(outputs[TABLE], len(steps))
    start = [m["f0"], *(row["settled_a"] for row in rows)]
    arrivals: dict[int, list[float]] = {}
    for step, row in zip(steps, rows, strict=True):
        # wrdata subtracts the segment boundary, even if the first slots were idle.
        # In the report both the crossing and the last edge are relative to the first edge.
        row["settle_s"] -= step.first_edge_s
        row["last_edge_s"] = step.last_edge_s - step.first_edge_s
        arrivals.setdefault(step.code, []).append(row["settled_a"])
    least, where = r10.margin(m)
    return {"f0_a": m["f0"], "extrema": {n: m[n] for n in EXTREMA}, "d10_margin_v": least, "d10_margin_at": where,
            "d10_misses": r10.misses(m),
            # the same code reached from every other one: how much the settled value depends on where it came from
            "arrival_spread": max(max(v) / min(v) - 1 for v in arrivals.values()),
            "steps": [{"from": a, "to": b, "label": step.label, "varied": step.varied, **row,
                       "over": over, "under": under}
                      for (a, b), step, row, begin in zip(transitions(steps), steps, rows, start)
                      for over, under in [overshoot(row, begin)]]}


def read_unit(uid: str, meta: dict, found: dict, stamp: str, expected: dict) -> dict:
    """The derived results and execution of one verified fleet unit, or ``ValueError``."""
    check_inputs(uid, meta, expected)
    data = c.verified_check_outputs(uid, meta, found, stamp, BUILD, OUTPUTS)
    execution = c.execution_evidence(uid, found, BUILD, data)
    if issue := c.archived_execution_issue(uid, {**meta, "execution": execution}, stamp, OUTPUTS):
        raise ValueError(issue)
    return {"results": derive(meta, execution["outputs"]), "execution": execution}


def recheck(path: Path) -> list[str]:
    """Match archived executions to the calibrated plan and reproduce the summaries as filed."""
    record = json.loads(path.read_text())
    stamp = record.get("stamp_sha256")
    try:
        digest, expected = recorded_plan(record)
    except (ValueError, KeyError, TypeError, OSError, SystemExit, toolchain.PinsError, batch.BatchError) as exc:
        return [f"cannot verify the recorded transition inputs: {exc}"]
    if record.get("source_record") != r10.SOURCE.name or record.get("source_sha256") != digest:
        return ["the record does not match the calibration source"]
    if record.get("pdk_variant") != c.PDK_VARIANT:
        return [f"expected {c.PDK_VARIANT} as the recorded PDK variant"]
    legacy = record.get("record_id") == SLOT_TIMED_RECORD
    units = record.get("units")
    if not isinstance(units, dict):
        return ["expected an archive of transition units"]
    problems = [f"{uid}: unexpected transition unit ID" for uid in sorted(units.keys() - expected.keys())]
    for uid in expected:
        if uid not in units:
            problems.append(f"{uid}: missing planned unit")
            continue
        unit = units[uid]
        status = unit.get("status") if isinstance(unit, dict) else None
        if status != "pass":
            if not isinstance(status, str) or not re.fullmatch(r"rejected:\s*\S.*", status, re.DOTALL):
                problems.append(f"{uid}: expected pass or an explicit rejection reason")
            continue
        issue = c.archived_execution_issue(uid, unit, stamp, OUTPUTS)
        if not issue:
            try:
                check_inputs(uid, unit, expected)
                if summary(derive(unit, unit["execution"]["outputs"], legacy_slots=legacy)) != unit["summary"]:
                    issue = "the archived outputs do not give the recorded summary"
            except (ValueError, KeyError, TypeError) as exc:
                issue = f"{type(exc).__name__}: {exc}"
        if issue:
            problems.append(f"{uid}: {issue}")
    return problems


def worst(steps: list[dict], key: str, sign: int = 1) -> dict:
    return max(steps, key=lambda s: sign * s[key])


def summary(results: dict) -> dict:
    """The unit's figures the record's tables quote; the per-step rows stay in the archived output."""
    steps = results["steps"]
    later = steps[1:]
    pick = lambda s, key: {"from": s["from"], "to": s["to"], "label": s["label"], key: s[key]}  # noqa: E731
    return {"f0_a": results["f0_a"], "first_commit": steps[0],
            "slowest": pick(worst(later, "settle_s"), "settle_s"), "over": pick(worst(later, "over"), "over"),
            "under": pick(worst(later, "under"), "under"), "node_min": pick(worst(steps, "node_min_v", -1), "node_min_v"),
            "below_screen": sum(s["node_min_v"] < JUNCTION_V for s in steps),
            "arrival_spread": results["arrival_spread"], "d10_margin_v": results["d10_margin_v"],
            "d10_margin_at": results["d10_margin_at"], "d10_misses": results["d10_misses"], "extrema": results["extrema"]}


# ---------------------------------------------------------------------------
# the record
# ---------------------------------------------------------------------------

def us(seconds: float) -> str:
    return f"{1e6 * seconds:.4f}"


def pair(s: dict) -> str:
    return f"{s['from']} to {s['to']}"


def opposing(a: int, b: int) -> bool:
    """Some bits rise while others fall."""
    return bool(~a & b) and bool(a & ~b)


def pairs_lines(good: dict, mode: str) -> list[str]:
    """All 992 recommits and the first commit of one mode over the verified points."""
    units = {u: v for u, v in good.items() if v["kind"] == "pairs" and v["mode"] == mode}
    if not units:
        return ["No verified unit."]
    point = lambda u: units[u]["point"]["corner_id"]  # noqa: E731
    every = [(s, u) for u, v in units.items() for s in v["results"]["steps"]]
    first = [(v["results"]["steps"][0], u) for u, v in units.items()]
    recommits = [(s, u) for u, v in units.items() for s in v["results"]["steps"][1:]]
    repeat = [(s, u) for s, u in recommits if s["from"] == c.RTRIM_RESET and s["to"] == units[u]["params"]["rtrim"]]
    groups = (("first commit from reset, 0 to the process case's code", first),
              ("the same step again as a recommit", repeat),
              ("recommits, all bits one way (422 pairs)", [(s, u) for s, u in recommits if not opposing(s["from"], s["to"])]),
              ("recommits, bits both ways (570 pairs)", [(s, u) for s, u in recommits if opposing(s["from"], s["to"])]),
              ("every recommit (992 pairs)", recommits))
    lines = [f"{len(units)} of 81 points verified, {len(recommits)} recommits and {len(first)} first commits timed.", "",
             "| transitions | count | longest time into +/-1 %, us (transition, point) | largest overshoot, % (transition, point) | largest undershoot, % (transition, point) |",
             "|---|---|---|---|---|"]
    for name, group in groups:
        slow, over, under = (max(group, key=lambda x: x[0][k]) for k in ("settle_s", "over", "under"))
        lines.append(f"| {name} | {len(group)} | {us(slow[0]['settle_s'])} ({pair(slow[0])}, {point(slow[1])}) | "
                     f"{100 * over[0]['over']:.3f} ({pair(over[0])}, {point(over[1])}) | "
                     f"{100 * under[0]['under']:.3f} ({pair(under[0])}, {point(under[1])}) |")
    low = min(every, key=lambda x: x[0]["node_min_v"])
    spread = max(units, key=lambda u: units[u]["results"]["arrival_spread"])
    below = [(s, u) for s, u in every if s["node_min_v"] < JUNCTION_V]
    lines += ["", "Overshoot is the current's maximum above the larger of its start and settled values, and undershoot its minimum "
              "below the smaller, both as a fraction of the settled value.", "",
              f"- Lowest shunt drain or source during a transition: {low[0]['node_min_v']:+.4f} V ({pair(low[0])}, {point(low[1])}), "
              f"against the {JUNCTION_V:+g} V screen.",
              f"- Below that screen: {len(below)} of {len(every)} timed transitions, in {len({pair(s) for s, _ in below})} distinct "
              f"transitions at {len({u for _, u in below})} of {len(units)} points"
              + (f". The first commit is among them at {sum(s is units[u]['results']['steps'][0] for s, u in below)} points." if below else "."),
              *([f"- By transition: " + ", ".join(f"{name} at {n} points" for name, n in Counter(pair(s) for s, _ in below).most_common()) + "."]
                if below else []),
              "- Lowest by supply: " + "; ".join(
                  f"{vdd:.2f} V, {s['node_min_v']:+.4f} V ({pair(s)}, {point(u)})"
                  for vdd in sorted({units[u]["point"]["vdd"] for u in units})
                  for s, u in [min(((s, u) for s, u in every if units[u]["point"]["vdd"] == vdd), key=lambda x: x[0]["node_min_v"])]) + ".",
              f"- Settled current by origin: a code reached from each of the other 31 reads the same within "
              f"{1e6 * units[spread]['results']['arrival_spread']:.0f} ppm at every point (largest at {point(spread)}), "
              f"so {SETTLED_US} us is long enough to read it."]
    code = lambda u: units[u]["params"]["rtrim"]  # noqa: E731
    named = [(f"{a} to {b}", lambda s, u, a=a, b=b: (s["from"], s["to"]) == (a, b)) for a, b in ((15, 16), (16, 15), (0, 31), (31, 0))]
    named += [("the process case's code to 31", lambda s, u: (s["from"], s["to"]) == (code(u), CODES - 1)),
              ("31 to the process case's code", lambda s, u: (s["from"], s["to"]) == (CODES - 1, code(u))),
              ("the process case's code to 0", lambda s, u: (s["from"], s["to"]) == (code(u), c.RTRIM_RESET)),
              ("the process case's code to the next code up", lambda s, u: (s["from"], s["to"]) == (code(u), code(u) + 1)),
              ("the process case's code to the next code down", lambda s, u: (s["from"], s["to"]) == (code(u), code(u) - 1))]
    lines += ["", "| recommit | shortest, us (point) | longest, us (point) |", "|---|---|---|"]
    for name, wanted in named:
        got = sorted((s["settle_s"], point(u)) for s, u in recommits if wanted(s, u))
        if got:
            lines.append(f"| {name} | {us(got[0][0])} ({got[0][1]}) | {us(got[-1][0])} ({got[-1][1]}) |")
    ranked = sorted(((max((s["settle_s"], point(u)) for s, u in recommits if (s["from"], s["to"]) == key), key)
                     for key in {(s["from"], s["to"]) for s, _ in recommits}), reverse=True)
    lines += ["", "The ten slowest recommits, by their longest time over the points:", "",
              "| transition | longest, us (point) |", "|---|---|",
              *(f"| {a} to {b} | {us(t)} ({where}) |" for (t, where), (a, b) in ranked[:10])]
    return lines


def matrix_lines(good: dict, mode: str, key: str, worse, scale: float) -> list[str]:
    """Each ordered pair's worst value of ``key`` over the verified points, as a from-by-to table."""
    found: dict[tuple[int, int], float] = {}
    for v in good.values():
        if v["kind"] == "pairs" and v["mode"] == mode:
            for s in v["results"]["steps"][1:]:
                at = (s["from"], s["to"])
                found[at] = worse(found.get(at, s[key]), s[key])
    if not found:
        return []
    lines = ["| from \\ to | " + " | ".join(map(str, range(CODES))) + " |", "|---|" + "---|" * CODES]
    for a in range(CODES):
        lines.append(f"| **{a}** | " + " | ".join("" if a == b else f"{scale * found[a, b]:.0f}" for b in range(CODES)) + " |")
    return lines


def edges_lines(good: dict, mode: str) -> list[str]:
    """Each varied transition on each edge and skew, against the 1 ps step of the same walk."""
    units = {u: v for u, v in good.items() if v["kind"] == "edges" and v["mode"] == mode}
    if not units:
        return ["No verified unit."]
    point = lambda u: units[u]["point"]["corner_id"]  # noqa: E731
    keyed: dict[tuple[int, int, str], list[tuple[dict, str]]] = {}
    for u, v in units.items():
        for s in v["results"]["steps"]:
            if s["varied"]:
                keyed.setdefault((s["from"], s["to"], s["label"]), []).append((s, u))
    lines = [f"{len(units)} of 81 points verified. Times are the longest over those points.", "",
             "| transition | edge or skew | from the first bit's edge, us (point) | from the last bit's edge, us | largest overshoot, % | largest undershoot, % | lowest shunt node, V (point) | points below the screen |",
             "|---|---|---|---|---|---|---|---|"]
    for pair_ in VARIED:
        for a, b in (pair_, pair_[::-1]):
            for step in variants(a, b):
                got = keyed.get((a, b, step.label), [])
                if len(got) != len(units):
                    continue
                slow = max(got, key=lambda x: x[0]["settle_s"])
                low = min(got, key=lambda x: x[0]["node_min_v"])
                lines.append(
                    f"| {a} to {b} | {step.label} | {us(slow[0]['settle_s'])} ({point(slow[1])}) | "
                    f"{us(max(s['settle_s'] - s['last_edge_s'] for s, _ in got))} | {100 * max(s['over'] for s, _ in got):.3f} | "
                    f"{100 * max(s['under'] for s, _ in got):.3f} | {low[0]['node_min_v']:+.4f} ({point(low[1])}) | "
                    f"{sum(s['node_min_v'] < JUNCTION_V for s, _ in got)} |")
    return lines


def extrema_lines(good: dict) -> list[str]:
    lines = ["| shunt | " + " | ".join(t.upper() for t in SHUNT_VOLTAGE_LIMITS) + " |", "|---|" + "---|" * len(SHUNT_VOLTAGE_LIMITS)]
    for k in range(RT_BITS):
        lines.append(f"| MNrt{k} | " + " | ".join(
            f"{min(v['results']['extrema'][f'rt{k}_{t}_min'] for v in good.values()):+.4f} / "
            f"{max(v['results']['extrema'][f'rt{k}_{t}_max'] for v in good.values()):+.4f}" for t in SHUNT_VOLTAGE_LIMITS) + " |")
    bad = [f"- {u}: {', '.join(v['results']['d10_misses'])}" for u, v in good.items() if v["results"]["d10_misses"]]
    least = min(good.values(), key=lambda v: v["results"]["d10_margin_v"])
    lines += ["", "D10 limits, V: " + "; ".join(f"{t.upper()} {lo:+g} to {hi:+g}" for t, (lo, hi) in SHUNT_VOLTAGE_LIMITS.items()) + ".",
              "", f"Within the screen: {len(good) - len(bad)} of {len(good)} verified units. Smallest margin "
              f"{least['results']['d10_margin_v']:.4f} V ({least['results']['d10_margin_at']}, {least['kind']} walk, "
              f"{'10BASE-T' if least['mode'] == '10' else '100BASE-TX'}, {least['point']['corner_id']}).", *bad]
    return lines


def earlier_lines(good: dict) -> list[str]:
    """The transitions an earlier record timed over 100 us segments, against this check's 5 us ones."""
    lines = []
    for name, prefix, scalar, at, mode, which in EARLIER:
        try:
            old = json.loads((c.RECORDS / name).read_text())["units"]
        except (OSError, ValueError, KeyError):
            continue
        gaps = []
        for v in good.values():
            if v["kind"] == "pairs" and v["mode"] == mode:
                before = old.get(prefix + v["point"]["corner_id"], {}).get("measurements", {}).get(scalar)
                steps = v["results"]["steps"]
                now = [steps[0]] if which == "first" else [s for s in steps[1:] if (s["from"], s["to"]) == which]
                if before is not None and now:
                    gaps.append((abs(now[0]["settle_s"] - (before - at)), v["point"]["corner_id"]))
        if gaps:
            what = "first commit" if which == "first" else f"{which[0]} to {which[1]} recommit"
            lines.append(f"- {'10BASE-T' if mode == '10' else '100BASE-TX'} {what}: within {1e9 * max(gaps)[0]:.2f} ns of "
                         f"[`{Path(name).stem}`]({Path(name).stem}.md) at {len(gaps)} of {len(gaps)} shared points (largest at {max(gaps)[1]}).")
    return lines


def point_lines(good: dict) -> list[str]:
    lines = ["| point | mode | code | first commit, us | slowest recommit, us (transition) | largest overshoot, % (transition) | "
             "largest undershoot, % (transition) | lowest shunt node, V (transition) | transitions below the screen | smallest D10 margin, V (at) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for v in good.values():
        if v["kind"] == "pairs":
            s = v["summary"]
            lines.append(
                f"| {v['point']['corner_id']} | {v['mode']} | {v['params']['rtrim']} | {us(s['first_commit']['settle_s'])} | "
                f"{us(s['slowest']['settle_s'])} ({pair(s['slowest'])}) | {100 * s['over']['over']:.3f} ({pair(s['over'])}) | "
                f"{100 * s['under']['under']:.3f} ({pair(s['under'])}) | {s['node_min']['node_min_v']:+.4f} ({pair(s['node_min'])}) | "
                f"{s['below_screen']} | {s['d10_margin_v']:.4f} ({s['d10_margin_at']}) |")
    return lines


def record_text(record_id: str, units: dict, git: dict, stamp: str, digest: str, jobs: list[str], note: str | None,
                unexpected: list[str] | None = None) -> str:
    good = {u: v for u, v in units.items() if v["status"] == "pass"}
    inputs = {n: d for v in good.values() for n, d in v["includes"].items() if not n.startswith("tr_")}
    walks = len({n for v in good.values() for n in v["includes"] if n.startswith("tr_")})
    lines = [
        f"# Bias generator -- every reference-code transition in both modes ({record_id})", "",
        "- **Issue**: #155. **Evidence class**: schematic; reference current and shunt terminals only, not the MDI; scores no spec row.",
        f"- Git commit `{git['commit'][:12]}` ({'dirty' if git['dirty'] else 'clean'}). "
        f"Each counted unit matched worker PDK `{c.PDK_VARIANT}` and model stamp `{stamp[:16]}`.",
        "- **Inputs** (sha256): " + "; ".join(f"{n} {d[:16]}" for n, d in sorted(inputs.items())) + f"; and {walks} generated walk fragments, hashed per unit in the JSON.",
        "- **Fleet jobs**: " + ", ".join(jobs) + ".",
        f"- **Units**: {len(good)} of {len(units)} verified: the report row, the worker's receipt and both outputs are of one "
        "completed run of the staged deck and includes at the unit's PVT point. The JSON keeps each receipt and the outputs' text "
        "(`transition_check.py recheck`).",
        *(["- **Incomplete grid.** Extrema below cover verified units only. See **Not verified** for the excluded points."]
          if len(good) < len(units) else []),
        ("- Junction counts apply to the solver settings of these decks. Near the screen, check convergence with tighter "
         "tolerances and smaller maximum timesteps before deciding which points fail."),
        *([f"- **Note**: {note}"] if note else []),
        f"- The first commit's code comes from [`{r10.SOURCE.name}`]({r10.SOURCE.name}) (SHA-256 `{digest}`).", "",
        "## The bench", "",
        f"The start-up bench's circuit and loads. The supply ramps in 10 us with every code bit low and the speed mode held from the ramp "
        f"(the mode pin low for 100BASE-TX, following the supply for 10BASE-T). The first commit is at {COMMIT_US} us and a further "
        f"transition follows every {SEGMENT_US} us. The raw table times from the segment start. We report time from the first changing "
        f"bit's edge to the last entry into +/-1 % of the live output's value {SETTLED_US} us into the segment. The `pairs` walk "
        f"takes each of the 992 ordered pairs of codes once, every bit switching together "
        f"on a 1 ps edge from an ideal source. The `edges` walk repeats {len(VARIED)} pairs with slower edges and with skewed bits.", ""]
    for mode, name in (("100", "100BASE-TX (iref100)"), ("10", "10BASE-T (iref10)")):
        lines += [f"## {name}: every pair of codes", "", *pairs_lines(good, mode), ""]
    if checks := earlier_lines(good):
        lines += ["## Against the earlier 100 us benches", "", *checks, ""]
    for mode, name in (("100", "100BASE-TX"), ("10", "10BASE-T")):
        lines += [f"## {name}: edge rate and bit skew", "", *edges_lines(good, mode), ""]
    if good:
        lines += ["## Shunt terminal extrema (DR-0001 D10), V", "",
                  "Signed minimum / maximum over the whole waveform of every verified unit: ramp, first commit and every transition of both walks.", "",
                  *extrema_lines(good), "", "## Per point", "", "From the `pairs` walk.", "", *point_lines(good), ""]
        for mode, name in (("100", "100BASE-TX"), ("10", "10BASE-T")):
            if table_ := matrix_lines(good, mode, "settle_s", max, 1e9):
                lines += [f"## {name}: longest time into +/-1 % of each pair over the points, ns", "", *table_, ""]
            if table_ := matrix_lines(good, mode, "node_min_v", min, 1e3):
                lines += [f"## {name}: lowest shunt drain or source of each pair over the points, mV", "",
                          f"The screen is {1e3 * JUNCTION_V:.0f} mV.", "", *table_, ""]
    rejected = [f"- {u}: {v['status']}" for u, v in units.items() if u not in good]
    if rejected:
        lines += ["## Not verified", "", *rejected, ""]
    if unexpected:
        lines += ["## Unexpected IDs in units.json (outside the plan)", "", *(f"- {uid}" for uid in unexpected), ""]
    return "\n".join(lines)


def collect(note: str | None = None) -> int:
    found = c.read_json(BUILD / "report.json")
    staged = json.loads((BUILD / "units.json").read_text())
    stamp = c.followup_stamp(BUILD / REQUEST)
    digest, expected = expected_units(stamp)
    unexpected = sorted(staged.keys() - expected.keys())
    units = {}
    for uid, planned in expected.items():
        if uid not in staged:
            units[uid] = {**planned, "status": "rejected: missing from units.json"}
            continue
        try:
            run = read_unit(uid, staged[uid], found, stamp, expected)
            units[uid] = {**planned, **run, "status": "pass", "summary": summary(run["results"])}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            units[uid] = {**planned, "status": f"rejected: {type(exc).__name__}: {exc}"}
    git = report.git_provenance(c.REPO)
    record_id, bundle, md = c.reserve_record(git, "-transitions")
    jobs = sorted({v["execution"]["job_id"] for v in units.values() if v["status"] == "pass"})
    text = record_text(record_id, units, git, stamp, digest, jobs, note, unexpected)
    # The per-step rows are the archived output's; the JSON keeps the summary and the output text.
    for meta in units.values():
        meta.pop("results", None)
    c.publish_record(bundle, md, text,
                     {"record_id": record_id, "git": git, "note": note, "source_record": r10.SOURCE.name,
                      "source_sha256": digest, "pdk_variant": c.PDK_VARIANT, "stamp_sha256": stamp,
                      "unexpected_units": unexpected, "units": units})
    return 0


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if command == "stage" and not args:
        stage()
    elif command == "submit" and args in ([], ["--resume"]):
        sys.exit(submit(bool(args)))
    elif command == "collect" and (not args or (len(args) == 2 and args[0] == "--note")):
        sys.exit(collect(*args[1:]))
    elif command == "recheck" and len(args) == 1:
        problems = recheck(Path(args[0]))
        print("\n".join(problems) or f"{args[0]}: the plan and all counted units recheck")
        sys.exit(1 if problems else 0)
    elif command == "local" and len(args) == 1:
        sys.exit(batch.run_local(BUILD / REQUEST, args[0], cwd=c.REPO, drop_pdk_match=True))
    else:
        sys.exit(__doc__)
