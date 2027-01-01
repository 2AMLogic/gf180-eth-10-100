#!/usr/bin/env python3
"""Per-point row 10 and output-sink VGD tables of one campaign record (issue #155).

Reads the record's JSON and writes ``<record-id>-row10-points.md`` beside it.
It grades nothing anew: verdicts are the record's ``grade_trim`` results,
counted by the campaign's rule, and VGD values are the sweep's own scalars.
Both polarities of all 64 codes of both modes are in the record's JSON
(``units.<id>.measurements.c<mode>_<code>_<pos|neg>``).

  python3 sim/bias-gen/row10_report.py sim/bias-gen/records/<record-id>.json
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import campaign as c

VGD_MODES = ("100", "10")
#: The issue #149 cases.
TOP_CODES = (60, 61, 62, 63)
TOP_CORNER, TOP_VDD = "ff", 3.63
VGD_NAMES = [f"vgd{mode}_{tag}_c{code}" for mode in VGD_MODES for tag in c.SINK_TAGS for code in range(64)]


def vgd(m: dict, mode: str, code: int) -> dict[str, float]:
    """Every output sink's VGD at one code of one mode's sweep, the parked bank's included."""
    return {tag: value for tag in c.SINK_TAGS
            if isinstance(value := m.get(f"vgd{mode}_{tag}_c{code}"), (int, float)) and math.isfinite(value)}


def beyond(m: dict, mode: str) -> list[int]:
    return [code for code in range(64) if any(v < -c.GATE_CEILING_V for v in vgd(m, mode, code).values())]


def ranges(codes: list[int]) -> str:
    out: list[list[int]] = []
    for code in codes:
        if out and code == out[-1][1] + 1:
            out[-1][1] = code
        else:
            out.append([code, code])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def provenance_issue(unit: dict) -> str | None:
    if not unit:
        return "unit absent"
    if not unit.get("expected_stamp"):
        return "missing archived expected PDK stamp"
    if not c.pinned(unit):
        return "fleet status or worker stamp does not match the archived campaign"
    return None


def verified_trim(unit: dict, experiment: str, point: dict, references: dict) -> bool:
    return (unit.get("experiment") == experiment and unit.get("point") == point
            and c.counts_for_row10(unit, references))


def held_reference(point: dict, units: dict, references: dict) -> tuple[list[str], str | None]:
    """Join the real sweep to the startup samples at the same calibrated code and full PVT."""
    pid = point["corner_id"]
    real = c.TRIM_BENCHES["real"]
    trim = units.get(f"{real}_{pid}", {})
    if not verified_trim(trim, real, point, references):
        return ["n/a"] * 3, "real sweep lacks matching PVT or verified reference calibration"
    code = str(trim["params"]["rtrim"])
    startup = units.get(f"bias-gen-startup_{pid}", {})
    m = startup.get("measurements") or {}
    if (startup.get("point") != point or startup.get("experiment") != "bias-gen-startup"
            or not c.pinned(startup) or not c.reference_matches(startup, references)):
        return [code, "n/a", "n/a"], "startup lacks matching PVT or verified reference calibration"
    if (c.incomplete(m, ["f100", "f10", "transient_end"])
            or m["transient_end"] < c.STARTUP_END_US * 1e-6 - 1e-12):
        return [code, "n/a", "n/a"], "held-code startup measurements incomplete"
    return [code, f"{1e3 * m['f100']:.4g}", f"{1e3 * m['f10']:.4g}"], None


def archived_stop_s(record: dict, experiment: str) -> float | None:
    """Older records pin the manifest by Git instead of saving the stop time."""
    git = record.get("git") or {}
    commit = git.get("commit") or ""
    if git.get("dirty") is not False or not re.fullmatch(r"[0-9a-f]{40}", commit):
        return None
    blob = c.report.git_blob(c.REPO, commit, f"sim/{experiment}/testbench/tb.json")
    if blob is None:
        return None
    try:
        return c.transient_stop_s(json.loads(blob)["analyses"])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def text(record: dict) -> str:
    units = record["units"]
    stamps = {u["expected_stamp"] for u in units.values() if u.get("expected_stamp")}
    if len(stamps) > 1:
        raise ValueError("conflicting archived expected PDK stamps")
    references = c.verified_references(units)
    L = [f"# Bias generator -- row 10 and output-sink VGD by point ({record['record_id']})", "",
         f"Derived from `{record['record_id']}.json` by `sim/bias-gen/row10_report.py`. Schematic evidence; scores no spec row. "
         "Both polarities of all 64 codes of both modes are in that JSON.", "",
         f"Archived expected PDK stamp `{next(iter(stamps), 'missing')}`. "
         f"{sum(not u.get('expected_stamp') for u in units.values())} units lack this provenance.", "",
         "## Held reference code, current and row 10 verdict", "",
         "`code` is the real trim sweep's verified reference code. Currents come from the matching "
         "`bias-gen-startup_<point>` unit at that code, using `f100` at 399 µs and `f10` at 499 µs. Each verdict cell is "
         "`result (range below / above, %; largest step, %)` under `grade_trim` into the nominal load. `not counted` means the unit "
         "is absent, ungraded, without a verified worker stamp or (real bias) off the verified calibration.", "",
         "| point | code | iref100, mA | iref10, mA | real 100 | real 10 | ideal 100 | ideal 10 |", "|---|---|---|---|---|---|---|---|"]
    tally = {bias: [0, 0] for bias in c.TRIM_BENCHES}
    issues = []
    for point in c.points():
        pid = point.corner_id
        held, why = held_reference(point.as_dict(), units, references)
        if why:
            issues.append(f"- {pid}, held reference: {why}.")
        cells = []
        for bias, exp in c.TRIM_BENCHES.items():
            u = units.get(f"{exp}_{pid}", {})
            for mode in VGD_MODES:
                v = u.get("trim", {}).get(mode)
                if v is None or not verified_trim(u, exp, point.as_dict(), references):
                    cells.append("not counted")
                    reason = provenance_issue(u) or u.get("trim_error") or "grade, PVT or calibration unavailable"
                    issues.append(f"- {pid}, {bias}, mode {mode}: not counted ({reason}).")
                    continue
                tally[bias][0] += v["passed"]
                tally[bias][1] += 1
                cells.append(f"{'pass' if v['passed'] else 'FAIL'} ({100 * v['range_low_frac']:.1f} / {100 * v['range_high_frac']:.1f}; "
                             f"{100 * v['largest_step_frac']:.2f})")
                if not v["passed"]:
                    issues.append(f"- {pid}, {bias}, mode {mode}: **FAIL** ({'; '.join(v['failures'])}); cause not established here.")
        L.append("| " + " | ".join([pid, *held, *cells]) + " |")
    L += ["", f"Point-modes counted: real {tally['real'][0]} of {tally['real'][1]} pass (162 planned); "
              f"ideal {tally['ideal'][0]} of {tally['ideal'][1]} pass (162 planned).",
          "", "## Failed or uncounted results", "", *(issues or ["None."])]

    sweeps, complete, legacy_stops = {}, {}, {}
    missing_stop = 0
    for bias, exp in c.TRIM_BENCHES.items():
        for point in c.points():
            key = bias, point.corner_id
            u = units.get(f"{exp}_{point.corner_id}", {})
            m = sweeps[key] = u.get("measurements") or {}
            if not verified_trim(u, exp, point.as_dict(), references):
                continue
            if "requested_stop_s" not in u and exp not in legacy_stops:
                legacy_stops[exp] = archived_stop_s(record, exp)
            stop = u.get("requested_stop_s", legacy_stops.get(exp))
            if type(stop) not in (int, float) or not math.isfinite(stop) or stop <= 0:
                missing_stop += 1
            elif "unfinished" not in u and not c.stopped_short(stop, m) and not c.incomplete(m, VGD_NAMES):
                complete[key] = m
    if missing_stop:
        L += ["", f"VGD coverage excludes {missing_stop} sweeps with no archived stop time. "
              "For older records the clean source commit must be available locally."]
    L += ["", f"## Output-sink VGD at the trim extremes (DR-0001 D10, {c.GATE_CEILING_V:g} V gate ceiling)", "",
          f"Lowest VGD of the four sinks over the complete sweeps, split into the sinks of the swept mode (driven) and of the "
          f"other mode (parked). {len(complete)} of {len(sweeps)} sweeps are verified, reached the requested transient end "
          "and have finite minima for every sink and code. The bench measures signed minima over devices and time. "
          "The positive VGD limit remains unmeasured.", "",
          "| bias | mode | code | driven: min VGD, V (point) | parked: min VGD, V (point) |", "|---|---|---|---|---|"]
    for bias in c.TRIM_BENCHES:
        for mode in VGD_MODES:
            for code in (0, 63):
                cells = []
                for driven in (True, False):
                    # a tag is "<mode><p|n>": driven when its mode is the swept one
                    values = [(v, pid) for (b, pid), m in complete.items() if b == bias
                              for tag, v in vgd(m, mode, code).items() if (tag[:-1] == mode) is driven]
                    cells.append(f"{min(values)[0]:+.4f} ({min(values)[1]})" if values else "n/a")
                L.append(f"| {bias} | {mode} | {code} | " + " | ".join(cells) + " |")
    L += ["", "### D10 excursions by code", "",
          f"All observed signed minima below −{c.GATE_CEILING_V:g} V, including measurements from incomplete sweeps.", "",
          "| bias | point | sweep | 100 mode codes | 10 mode codes | lowest VGD, V |", "|---|---|---|---|---|---|"]
    complete_over = partial_over = 0
    for (bias, pid), m in sweeps.items():
        over = {mode: beyond(m, mode) for mode in VGD_MODES}
        if any(over.values()):
            if (bias, pid) in complete:
                status = "complete"
                complete_over += 1
            else:
                status = "incomplete or unverified"
                partial_over += 1
            low = min(v for mode in VGD_MODES for code in range(64) for v in vgd(m, mode, code).values())
            L.append(f"| {bias} | {pid} | {status} | {ranges(over['100']) or 'none'} | {ranges(over['10']) or 'none'} | {low:+.4f} |")
    if not (complete_over or partial_over):
        L.append("| none observed | | | | | |")
    L += ["", f"{complete_over} of {len(complete)} complete sweeps cross the negative limit. "
          f"{len(sweeps) - len(complete)} sweeps lack full verified coverage, of which {partial_over} show a measured excursion.",
          "", f"### {TOP_CORNER} / {TOP_VDD} V, 10BASE-T codes {TOP_CODES[0]}-{TOP_CODES[-1]} (issue #149)", "",
          "| bias | point | code | " + " | ".join(c.SINK_TAGS) + " |", "|---|---|---|" + "---|" * len(c.SINK_TAGS)]
    for (bias, pid), m in complete.items():
        u = units[f"{c.TRIM_BENCHES[bias]}_{pid}"]["point"]
        if u["corner"] == TOP_CORNER and abs(u["vdd"] - TOP_VDD) < 1e-9:
            for code in TOP_CODES:
                L.append(f"| {bias} | {pid} | {code} | " + " | ".join(f"{vgd(m, '10', code)[tag]:+.4f}" for tag in c.SINK_TAGS) + " |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    source = Path(sys.argv[1])
    record = json.loads(source.read_text())
    out = source.with_name(f"{record['record_id']}-row10-points.md")
    if len(sys.argv) > 2:
        out = Path(sys.argv[2])
    table = text(record)
    try:
        with out.open("x") as stream:
            stream.write(table)
    except FileExistsError:
        raise SystemExit(f"{out} exists; records are append-only") from None
    print(f"wrote {out}")
