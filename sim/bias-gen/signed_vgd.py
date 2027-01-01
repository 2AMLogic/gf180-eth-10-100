#!/usr/bin/env python3
"""Bound signed output-sink VGD from the two archived M81 trim sweeps (#155).

Run at the revision of this check with the source history available. Prints
Markdown to stdout. No new simulation, installation of the PDK or fleet access
is needed. The per-code minima are over groups of seven sinks. The whole-
transient gate and drain extrema also give a separate bound on each device.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math

import campaign as c
import recommit10_check as r10
import row10_report as row
from harness import batch, runner, testbench

SOURCE = c.RECORDS / "20270101-033940-702f662.json"
SHA256 = "a8c0e3e68d5a0520685e468f3df039b9d6a057afd46363c46fe55114933158be"


def interval(m: dict, name: str) -> tuple[float, float]:
    keys = [f"{name}_min", f"{name}_max"]
    if issue := c.incomplete(m, keys):
        raise ValueError(issue)
    lo, hi = (m[k] for k in keys)
    if lo > hi:
        raise ValueError(f"inverted {name} extrema")
    return lo, hi


def limits(m: dict, tag: str) -> dict[str, tuple[float, float]]:
    """Each bank gate is also its selector's drain. All seven drains share the pin."""
    devices = {f"Moff{tag}": interval(m, f"vgd{tag}")}
    dmin, dmax = interval(m, f"vdb{tag}")
    for bit in range(6):
        gmin, gmax = interval(m, f"cell{tag}{bit}_vdb")
        devices[f"B{tag}{bit}.Mbank"] = (gmin - dmax, gmax - dmin)
    return devices


def checked_sweep(unit: dict, exp: str, point, refs: dict, tb, pdk) -> dict:
    if not row.verified_trim(unit, exp, point.as_dict(), refs) or not unit.get("trim_scalars_full_precision"):
        raise ValueError("missing full-precision fleet sweep at the expected PVT, stamp and calibration")
    params = {"rtrim": refs[point.corner.name]["code"]} if exp == c.TRIM_BENCHES["real"] else {}
    files = {str(path): path.name for path in (tb.netlist, *tb.subckts)}
    deck = runner.compose_deck(dataclasses.replace(tb, params=params), pdk, point, num_threads=1)
    deck, _ = batch.relocate(batch.with_scalars(deck, tb.measure), pdk, files)
    if unit["params"] != params or hashlib.sha256(deck.encode()).hexdigest() != unit["deck_sha256"]:
        raise ValueError("deck does not match the archived sweep")
    m = unit["measurements"]
    if "unfinished" in unit or c.stopped_short(c.transient_stop_s(tb.analyses), m):
        raise ValueError("incomplete transient")
    if issue := c.incomplete(m, row.VGD_NAMES):
        raise ValueError(issue)
    return m


def sweeps() -> tuple[dict, str, str]:
    """Use the campaign's archived-input checks and rebuild each relocated deck."""
    if c.file_sha256(SOURCE) != SHA256:
        raise ValueError("trim archive changed")
    units = c.units_from_record(SOURCE)
    pdk = c.pinned_pdk()
    stamp = units[f"bias-gen-op_{c.typ_point().corner_id}"]["expected_stamp"]
    digest, refs = r10.calibration(stamp)
    if digest != "081019b71befdb33bd852ea3350eb94f0710e0dd1cc92f248412bf39d179dab5" or refs != c.verified_references(units):
        raise ValueError("the calibration differs from the original nominal sweeps")
    data = {}
    for bias, exp in c.TRIM_BENCHES.items():
        tb = testbench.load(c.SIM / exp / "testbench")
        for point in c.points():
            uid = f"{exp}_{point.corner_id}"
            unit = units[uid]
            if unit["pdk_stamp"] != stamp:
                raise ValueError(f"{uid} has a different PDK stamp")
            data[bias, point.corner_id] = checked_sweep(unit, exp, point, refs, tb, pdk)
    return data, digest, stamp


def upper(value: float) -> str:
    """Round a reported upper bound outwards."""
    return f"{math.ceil(value * 10000) / 10000:+.4f}"


def report(data: dict, digest: str, stamp: str) -> str:
    if data.keys() != {(bias, p.corner_id) for bias in c.TRIM_BENCHES for p in c.points()}:
        raise ValueError("need one complete sweep for each bias at every M81 point")
    bounds = {(bias, pid, tag): limits(m, tag) for (bias, pid), m in data.items() for tag in c.SINK_TAGS}
    lines = [
        "# Signed TX output-sink VGD over M81 (issues #155 and #149)", "",
        ("Schematic trim load only. This check scores no spec row. Reproduce with "
        "`python3 sim/bias-gen/signed_vgd.py` from the repository root with the source commits available."), "",
        (f"Reused {len(data)} of {2 * len(c.points())} planned fleet sweeps from "
        f"[{SOURCE.stem}]({SOURCE.stem}.md) ([scalars]({SOURCE.name}), SHA-256 `{SHA256}`). "
        "The trim jobs were `klt-sim-9591fc005ebe` (60 points per bias), `klt-sim-721545240c5d` (nine nominal) "
        "and `klt-sim-adde409c8361` (12 more). TX DUT `6830f9db`, bias DUT `29b0838c`. "
        "No new runs. The original collections checked reports, receipts, includes and scalar outputs. "
        "These legacy archives retain deck hashes and parsed values, so receipt verification is inherited "
        "and cannot be repeated from the JSON alone."), "",
        ("The replay checks the clean source revision's inputs against this checkout, rebuilds the relocated "
        "deck hashes and checks PVT, completion, worker stamps and all required extrema. "
        f"Worker gf180mcuD stamp `{stamp}`. The nominal [calibration]({r10.SOURCE.name}) "
        f"(SHA-256 `{digest}`) supplies one reference code per process case, held over supply and temperature. "
        "Both amplitude ladders sweep all 64 codes in both polarities."), "",
        "## Whole-transient check by device", "",
        ("The fixed sink has direct VGD extrema. On each side the six bank sinks and the fixed sink share "
        "the same output pin. Each selector drain is its bank sink's gate. Both VDB probes refer to VSS. "
        "Thus at every sample, including during mode changes, "
        "`min(cell_vdb) − max(pin_vdb) ≤ VGD ≤ max(cell_vdb) − min(pin_vdb)`. "
        "Extrema need not coincide. Each bound uses one side and one run only. "
        "The tables round bounds outwards to 0.1 mV. A bound outside ±6 V would require direct measurement. "
        "For example, B10n4.Mbank uses `cell10n4_vdb_max − vdb10n_min` for its upper bound."), "",
        "| Bias | Bank and side | Fixed min / max (V) | Bank lower bound (V) | Bank upper bound (V) |",
        "|---|---|---|---|---|",
    ]
    issues = []
    for bias in c.TRIM_BENCHES:
        for tag in c.SINK_TAGS:
            devices = [(lo, hi, pid, name) for (b, pid, t), group in bounds.items() if (b, t) == (bias, tag)
                       for name, (lo, hi) in group.items()]
            fixed = [(lo, hi) for lo, hi, _, name in devices if name.startswith("Moff")]
            bank = [(lo, hi, f"{name}, {pid}") for lo, hi, pid, name in devices if name.startswith("B")]
            low, _, at_lo = min(bank)
            _, high, at_hi = max(bank, key=lambda v: v[1])
            lines.append(f"| {bias} | {tag} | {min(fixed)[0]:+.4f} / {max(x[1] for x in fixed):+.4f} | "
                         f"{math.floor(low * 10000) / 10000:+.4f} ({at_lo}) | {upper(high)} ({at_hi}) |")
            for lo, hi, pid, name in devices:
                if lo < -c.GATE_CEILING_V or hi > c.GATE_CEILING_V:
                    what = "inconclusive bound" if name.startswith("B") else "measured excursion"
                    issues.append(f"- {bias}, {pid}, {name}, whole sweep, {what} [{lo:+.7g}, {hi:+.7g}] V")
    lines += ["", "## Signed screen at the trim endpoints", "",
              ("The minimum is measured per slot across the fixed sink and six cells on each side. "
              "The upper bound covers the entire transient, so it also applies to every slot on that bank. "
              "Driven denotes the swept bank, parked the other bank. Both include p and n."), "",
              "| Bias | Mode | Code | Bank | Measured min (V) | Upper bound (V) |",
              "|---|---|---|---|---|---|"]
    highs = {key: max(hi for _, hi in group.values()) for key, group in bounds.items()}
    for bias in c.TRIM_BENCHES:
        for mode in row.VGD_MODES:
            for code in (0, 63):
                for driven in (True, False):
                    tags = [t for t in c.SINK_TAGS if (t[:-1] == mode) == driven]
                    low, pid, tag = min((row.vgd(m, mode, code)[t], p, t)
                                        for (b, p), m in data.items() if b == bias for t in tags)
                    high = max(v for (b, _, t), v in highs.items() if b == bias and t in tags)
                    lines.append(f"| {bias} | {mode} | {code} | {'driven' if driven else 'parked'} | "
                                 f"{low:+.4f} ({tag}, {pid}) | {upper(high)} |")
    lines += ["", "## ff at 3.63 V, 10BASE-T (issue #149)", "",
              "Each cell gives measured minimum / upper bound in volts.", "",
              "| Bias | PVT | Code | " + " | ".join(c.SINK_TAGS) + " |", "|---|---|---|---|---|---|---|"]
    top = {p.corner_id for p in c.points() if p.corner.name == row.TOP_CORNER and p.vdd == row.TOP_VDD}
    for (bias, pid), m in data.items():
        if pid in top:
            for code in row.TOP_CODES:
                cells = [f"{v:+.4f} / {upper(highs[bias, pid, tag])}" for tag, v in row.vgd(m, "10", code).items()]
                lines.append(f"| {bias} | {pid} | {code} | " + " | ".join(cells) + " |")
        for mode in row.VGD_MODES:
            for code in row.beyond(m, mode):
                for tag, v in row.vgd(m, mode, code).items():
                    if v < -c.GATE_CEILING_V:
                        issues.append(f"- {bias}, {pid}, mode {mode}, code {code}, {tag} group minimum {v:+.7g} V")
    lines += ["", "## Excursions and unresolved bounds", "",
              *(issues or [(f"None across {sum(map(len, bounds.values()))} device-sweeps and all 64 codes of both modes. "
                            "No missing or rejected inputs. Faults, production loads, mismatch and extraction remain open.")]), ""]
    return "\n".join(lines)


if __name__ == "__main__":
    print(report(*sweeps()), end="")
