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
import sys
from pathlib import Path

import campaign as c

VGD_MODES = ("100", "10")
#: The issue #149 cases.
TOP_CODES = (60, 61, 62, 63)
TOP_CORNER, TOP_VDD = "ff", 3.63


def vgd(m: dict, mode: str, code: int) -> dict[str, float]:
    """Every output sink's VGD at one code of one mode's sweep, the parked bank's included."""
    return {tag: m[f"vgd{mode}_{tag}_c{code}"] for tag in c.SINK_TAGS}


def beyond(m: dict, mode: str) -> list[int]:
    return [code for code in range(64) if any(abs(v) > c.GATE_CEILING_V for v in vgd(m, mode, code).values())]


def ranges(codes: list[int]) -> str:
    out: list[list[int]] = []
    for code in codes:
        if out and code == out[-1][1] + 1:
            out[-1][1] = code
        else:
            out.append([code, code])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def text(record: dict) -> str:
    units = record["units"]
    references = c.verified_references(units)
    L = [f"# Bias generator -- row 10 and output-sink VGD by point ({record['record_id']})", "",
         f"Derived from `{record['record_id']}.json` by `sim/bias-gen/row10_report.py`. Schematic evidence; scores no spec row. "
         "Both polarities of all 64 codes of both modes are in that JSON.", "",
         "## Held reference code, current and row 10 verdict", "",
         "`code` is the held reference code; `iref100` / `iref10` are the operating-point currents at it. Each verdict cell is "
         "`result (range below / above, %; largest step, %)` under `grade_trim` into the nominal load. `not counted` means the unit "
         "is absent, ungraded, without a verified worker stamp or (real bias) off the verified calibration.", "",
         "| point | code | iref100, mA | iref10, mA | real 100 | real 10 | ideal 100 | ideal 10 |", "|---|---|---|---|---|---|---|---|"]
    tally = {bias: [0, 0] for bias in c.TRIM_BENCHES}
    issues = []
    for point in c.points():
        pid = point.corner_id
        op = units.get(f"bias-gen-op_{pid}", {})
        m = op.get("measurements", {})
        code = op.get("params", {}).get("rtrim", "n/a")
        current = lambda key: f"{1e3 * m[key]:.4g}" if key in m else "n/a"  # noqa: E731
        cells = []
        for bias, exp in c.TRIM_BENCHES.items():
            u = units.get(f"{exp}_{pid}", {})
            for mode in VGD_MODES:
                v = u.get("trim", {}).get(mode)
                if v is None or not c.counts_for_row10(u, references):
                    cells.append("not counted")
                    issues.append(f"- {pid}, {bias}, mode {mode}: not counted ({u.get('trim_error') or u.get('status', 'absent')}).")
                    continue
                tally[bias][0] += v["passed"]
                tally[bias][1] += 1
                cells.append(f"{'pass' if v['passed'] else 'FAIL'} ({100 * v['range_low_frac']:.1f} / {100 * v['range_high_frac']:.1f}; "
                             f"{100 * v['largest_step_frac']:.2f})")
                if not v["passed"]:
                    issues.append(f"- {pid}, {bias}, mode {mode}: **FAIL** ({'; '.join(v['failures'])}); cause not established here.")
        L.append(f"| {pid} | {code} | {current('i100_m100')} | {current('i10_m10')} | " + " | ".join(cells) + " |")
    L += ["", f"Point-modes counted: real {tally['real'][0]} of {tally['real'][1]} pass (162 planned); "
              f"ideal {tally['ideal'][0]} of {tally['ideal'][1]} pass (162 planned).",
          "", "## Failed or uncounted results", "", *(issues or ["None."])]

    sweeps = {(bias, point.corner_id): units.get(f"{exp}_{point.corner_id}", {}).get("measurements") or {}
              for bias, exp in c.TRIM_BENCHES.items() for point in c.points()}
    complete = {k: m for k, m in sweeps.items()
                if all(f"vgd{mode}_{tag}_c{code}" in m for mode in VGD_MODES for tag in c.SINK_TAGS for code in range(64))}
    L += ["", f"## Output-sink VGD at the trim extremes (DR-0001 D10, {c.GATE_CEILING_V:g} V gate ceiling)", "",
          f"Lowest VGD of the four sinks over the complete sweeps, split into the sinks of the swept mode (driven) and of the "
          f"other mode (parked). {len(complete)} of {len(sweeps)} sweeps are complete.", "",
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
          f"Codes at which any sink's |VGD| exceeds {c.GATE_CEILING_V:g} V.", "",
          "| bias | point | 100 mode codes | 10 mode codes | lowest VGD, V |", "|---|---|---|---|---|"]
    found = 0
    for (bias, pid), m in complete.items():
        over = {mode: beyond(m, mode) for mode in VGD_MODES}
        if any(over.values()):
            found += 1
            low = min(v for mode in VGD_MODES for code in range(64) for v in vgd(m, mode, code).values())
            L.append(f"| {bias} | {pid} | {ranges(over['100']) or 'none'} | {ranges(over['10']) or 'none'} | {low:+.4f} |")
    if not found:
        L.append("| none | | | | |")
    L += ["", f"{found} of {len(complete)} complete sweeps have an excursion.",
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
    stamp = c.campaign_models()["pdk_expect"]["stamp_sha256"]
    for unit in record["units"].values():
        unit["expected_stamp"] = stamp
    out = source.with_name(f"{record['record_id']}-row10-points.md")
    if len(sys.argv) > 2:
        out = Path(sys.argv[2])
    if out.exists():
        raise SystemExit(f"{out} exists; records are append-only")
    out.write_text(text(record))
    print(f"wrote {out}")
