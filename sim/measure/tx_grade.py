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


def grade_unit(bench: str, unit_dir: Path, measurements: dict[str, float]) -> dict:
    """One unit's graded result: scalars, the row verdicts, first emission."""
    result: dict = {"measurements": measurements}
    if bench == "mlt3":
        limits = tw.Limits.load()
        t, v = tw.load_wrdata(unit_dir / "mdi.txt", 1)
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
        t, v = tw.load_wrdata(unit_dir / "mdi.txt", 1)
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
