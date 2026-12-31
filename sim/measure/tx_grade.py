"""Grade one TX unit's outputs into the rows its record tabulates.

Both campaigns that collect TX units -- ``sim/tx-line-driver/campaign.py``
and ``sim/bias-gen/campaign.py`` -- do it with the two functions here, so a
unit driven by the real bias generator and its ideal-bias twin are graded
alike. :func:`grade_unit` takes a traffic unit's directory and its scalar
measurements (an MLT-3 trace: rows 9, 11 and 12; a 10BASE-TX trace: row 14)
and :func:`grade_trim` the measurements of a 64-code trim sweep (row 10);
:data:`GUARD_FRAC` is the provisioning guard band (spec section 6.3) the
sweep's code is chosen with. The measuring and the limits are
:mod:`measure.tx_waveform`'s. A campaign script is a command whose import
runs it, so nothing is imported from one: both campaigns import this module.

Pure standard library, like every module here.
"""

from __future__ import annotations

from pathlib import Path

from . import tx_waveform as tw

#: Provisioning guard band (spec section 6.3): the fraction of each half-window
#: reserved for voltage and temperature drift when the code is chosen.
GUARD_FRAC = 0.4

#: Bench timing, shared by the generator (sim/tx-line-driver/gen_benches.py)
#: and both campaigns: TX enable, and the extra wait the real bias generator
#: gets before it.
T_EN_NS = 200.0
STARTUP_NS = {"ideal": 0.0, "real": 5000.0}
#: Candidate wait from the end of the mode edge to TX enable in the real bench.
SPEED_WAIT_NS = 2100


#: (level, UIs) -- MLT-3 runs with holds of 3 to 5 UI for the row 9 sampling
#: rule (third UI of a hold of at least three UI) and 1-2 UI short levels.
MLT3_RUNS = [(0, 4), (1, 4), (0, 1), (-1, 3), (0, 2), (1, 1), (0, 1), (-1, 1), (0, 3), (1, 5),
             (0, 1), (-1, 4), (0, 2), (1, 2), (0, 1), (-1, 3), (0, 3), (1, 3), (0, 1), (-1, 1),
             (0, 2), (1, 4), (0, 1), (-1, 2)]
UI = 8.0
T_PATTERN = 240.0


def switch_times(pattern_start: float = T_PATTERN) -> tuple[list[float], list[float]]:
    """The MLT-3 pattern's times (ns) at which a sink switches on (the level
    leaves 0) and off (the level returns to 0)."""
    on, off, t, level = [], [], pattern_start, 0
    for lvl, n in MLT3_RUNS:
        if lvl != level:
            if level:
                off.append(t)
            if lvl:
                on.append(t)
            level = lvl
        t += n * UI
    return on, off


def not_ready(measurements: dict[str, float], mode: str) -> list[str]:
    """Why the ``mode`` reference was not ready at TX enable (spec section 6.3);
    a missing measurement is a reason too."""
    out = []
    for name, low, high in ((f"ready{mode}_min_error", 0.0, 0.01), (f"ready{mode}_max_error", 0.0, 0.01),
                            (f"ready{mode}_late", 1e-6, float("inf"))):
        value = measurements.get(name)
        if value is None or not low <= value <= high:
            out.append(f"{name}={value}")
    return out


def grade_unit(bench: str, unit_dir: Path, measurements: dict[str, float], *, bias: str | None) -> dict:
    """One unit's graded result: scalars, the row verdicts, first emission.
    Scoring starts at the TX enable of ``bias``'s bench. A real-bias unit
    whose reference was not ready then fails every row it grades. ``bias``
    None grades a bare trace that follows no bench schedule."""
    result: dict = {"measurements": measurements}
    t, v = tw.load_wrdata(unit_dir / "mdi.txt", 1)
    start_s = 0.0 if bias is None else (T_EN_NS + STARTUP_NS[bias]) * 1e-9
    # The pattern starts 40 ns after enable. Manchester's first and last
    # half-bits have no pair of interior crossings, so they are sampled at
    # their scheduled midpoints as well.
    boundary_samples = (start_s + 65e-9, start_s + 3215e-9) if bench == "10baset" and bias else ()
    first_index = next((i for i, when in enumerate(t) if when >= start_s), len(t))
    t, v = t[first_index:], v[first_index:]
    expected = [{"t": when, "v": tw._value_at(t, v, when)} for when in boundary_samples]
    if bench == "mlt3":
        limits = tw.Limits.load()
        metrics = tw.measure(t, v, levels=limits.levels, band=limits.band, low_pct=limits.low_pct,
                             high_pct=limits.high_pct, ui=limits.ui_s, hold_uis=limits.hold_uis)
        verdict = tw.grade(metrics, limits)
        holds = [h for h in metrics.holds if h.level != metrics.levels[len(metrics.levels) // 2]]
        first = holds[0] if holds else None
        structural = [f for f in verdict.failures if not f.startswith("row ")]
        def failures_for(row):
            return structural + [f for f in verdict.failures if f.startswith(f"row {limits.row(row)}:")]
        result.update({
            "row9": {"passed": not failures_for("peak"),
                     "failures": failures_for("peak"),
                     "peak_pos": metrics.peak_pos, "peak_neg": metrics.peak_neg,
                     "holds": [{"t": h.t_sample, "v": h.value} for h in holds]},
            "row11": {"passed": not failures_for("symmetry"),
                      "failures": failures_for("symmetry"),
                      "symmetry_pct": metrics.symmetry_pct},
            "row12": {"passed": not failures_for("rise_fall"),
                      "failures": failures_for("rise_fall"),
                      "rise_min": min(metrics.rises, default=None), "rise_max": max(metrics.rises, default=None),
                      "fall_min": min(metrics.falls, default=None), "fall_max": max(metrics.falls, default=None),
                      "mismatch": metrics.edge_mismatch,
                      "edges": [{"t": e.t_low, "duration": e.duration, "rising": e.rising} for e in metrics.edges]},
            "first_emission": None if first is None else {"t": first.t_sample, "peak": abs(first.value),
                                                          "in_window": limits.peak_min_v <= abs(first.value) <= limits.peak_max_v},
            "limits_status": verdict.limits_status,
        })
    elif bench == "10baset":
        limits = tw.Limits10.load()
        verdict = tw.grade_waveform_10baset(t, v, limits)
        m = verdict.metrics
        first = min(m.all_samples, key=lambda h: h.t_sample, default=None)
        for sample in expected:
            if not limits.peak_min_v <= abs(sample["v"]) <= limits.peak_max_v:
                verdict.failures.append(f"row 14: scheduled boundary half-bit {abs(sample['v']):.6g} V at {sample['t']:.9g} s outside [{limits.peak_min_v:g}, {limits.peak_max_v:g}] V")
        if expected and len(m.halfbits) + len(expected) != 64:
            verdict.failures.append(f"row 14: expected 64 data half-bits including boundary samples, found {len(m.halfbits) + len(expected)}")
        pos = [abs(h.value) for h in m.all_samples if h.level > 0]
        neg = [abs(h.value) for h in m.all_samples if h.level < 0]
        if expected:
            pos.append(abs(expected[0]["v"]))
            neg.append(abs(expected[-1]["v"]))
            if expected[0]["v"] <= 0 or expected[-1]["v"] >= 0:
                verdict.failures.append("row 14: first or last scheduled half-bit has the wrong polarity")
        result.update({
            "row14": {"passed": not verdict.failures, "failures": verdict.failures, "peak_pos": sum(pos)/len(pos) if pos else None,
                      "peak_neg": sum(neg)/len(neg) if neg else None, "n_halfbits": len(m.halfbits) + len(expected), "n_pulses": len(m.pulses),
                      "pulse": "none scored" if not m.pulses else ", ".join(f"{h.value:.4g} V" for h in m.pulses),
                      "halfbit_samples": expected + [{"t": h.t_sample, "v": h.value} for h in m.halfbits],
                      "pulse_samples": [{"t": h.t_sample, "v": h.value, "width": h.duration} for h in m.pulses],
                      "worst": max(pos + neg, default=None)},
            "first_emission": None if first is None else {"t": first.t_sample, "peak": abs(first.value),
                                                          "in_window": limits.peak_min_v <= abs(first.value) <= limits.peak_max_v},
            "limits_status": verdict.limits_status,
        })
        if expected:
            sample = expected[0]
            result["first_emission"] = {"t": sample["t"], "peak": abs(sample["v"]),
                                        "in_window": limits.peak_min_v <= abs(sample["v"]) <= limits.peak_max_v}
    if bias:
        _require_schedule(bench, result, start_s)
    if bias == "real":
        failures = []
        if reasons := not_ready(measurements, "100" if bench == "mlt3" else "10"):
            failures.append("reference not ready at TX enable: " + ", ".join(reasons))
        for name in ("mdi_dis_pos", "mdi_dis_neg"):
            value = measurements.get(name)
            if value is None or not -0.01 <= value <= 0.01:
                failures.append(f"MDI not verified within ±10 mV while TX inhibited: {name}={value}")
        if failures:
            for row in ("row9", "row11", "row12") if bench == "mlt3" else ("row14",):
                result[row]["passed"] = False
                result[row]["failures"].extend(failures)
    return result


def _require_schedule(bench: str, result: dict, start_s: float) -> None:
    """The scheduled emissions were all measured."""
    def fail(row: str, why: str) -> None:
        result[row]["passed"] = False
        result[row]["failures"].append(why)

    if bench == "mlt3":
        # The first nonzero hold follows four idle UIs.
        first = result["first_emission"]
        if first is None or not start_s + 72e-9 <= first["t"] <= start_s + 104e-9:
            fail("row9", "row 9: first scheduled nonzero hold was not measured")
            result["first_emission"] = None
        if len(result["row9"]["holds"]) != 7:
            fail("row9", "row 9: expected seven nonzero qualifying holds")
        if len(result["row12"]["edges"]) != 23:
            fail("row12", f"row 12: expected 23 pattern edges, measured {len(result['row12']['edges'])}")
    elif result["row14"]["n_pulses"] != 1:
        fail("row14", "row 14: expected one link pulse")


def grade_trim(measurements: dict[str, float]) -> dict[str, tw.VerdictTrim]:
    limits = tw.LimitsTrim.load()
    out = {}
    for mode in ("100", "10"):
        sweep = tw.TrimSweep(mode, [measurements[f"c{mode}_{c}_pos"] for c in range(64)],
                             [measurements[f"c{mode}_{c}_neg"] for c in range(64)])
        out[mode] = tw.grade_trim(sweep, limits, guard_frac=GUARD_FRAC)
    return out
