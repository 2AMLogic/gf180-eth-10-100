"""Grade every unit of the squelch campaign and write the append-only record
(``python3 sim/rx-squelch/campaign.py collect``)."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import campaign as c
import grade as grading
import stimuli as st

from harness import batch, report, runner, testbench as tb_mod

#: DR-0001 D10 limits (V): 6 V gate-to-node, drain bias, junction reverse; 3.3 V gate.
LIM_GATE6, LIM_DS6, LIM_GATE3, LIM_FWD = 6.0, 6.6, 3.63, 0.3
LOW_MV, HIGH_MV = 0.300, 0.585
#: Mismatch draws per mc unit (sim/rx-squelch/gen_benches.py), and the thresholds
#: each draw measures: positive and negative squelch, and the data polarity.
DRAWS = 200
THRESHOLDS = ("tp", "tn", "td")
RECORD_COMPANIONS = (".json", ".codes.json.gz")
CASE_GROUPS = {"sub-threshold 300 mV": "sub", "valid Manchester": "data", "25 ns noise": "noise",
               "link pulses": "nlp", "control (squelch disabled)": "control"}


def snapshot_hash(path: Path) -> str | None:
    """Hash a submitted input if it is still present in the local snapshot."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def load_report(local: bool) -> tuple[dict, dict]:
    """The fleet's report, or, with ``local``, the single debug units run on
    this host (``campaign.py local``)."""
    if not local:
        receipt = c.read_receipt(c.BUILD / "submit.json")
        job = receipt["job_id"]
        fleet = c.read_job_report(c.OUT / job / "report.json", job)
        fleet["refused_launches"] = receipt.get("refused_launches", [])
        fleet["capacity_refusals"] = receipt.get("capacity_refusals", 0)
        fleet["submit_s"] = receipt.get("submit_s")
        fleet["staged_sha256"] = receipt.get("staged_sha256")
        fleet["staged_deck"] = {}
        fleet["dut_sha256_16"] = None
        if "attempt" in receipt:
            request = c.request_for(receipt)
            try:
                decks = json.loads(request.read_text())["decks"]
            except FileNotFoundError:
                decks = []
            fleet["staged_deck"] = {d["id"]: str(request.parent / d["deck"]) for d in decks}
            netlist = request.parent / "stage" / "eth_rx_squelch.spice"
            if digest := snapshot_hash(netlist):
                fleet["dut_sha256_16"] = digest[:16]
        return fleet, {u["id"]: u for u in fleet.get("units") or []}
    units, env = {}, {}
    for path in sorted(c.BUILD.glob("local-*/report.json")):
        one = json.loads(path.read_text())
        env = one.get("environment", {})
        units.update({u["id"]: u for u in one.get("units") or []})
    return {"environment": env, "local": True}, units


def parse_draws(text: str) -> dict[str, list[float | None]]:
    """The threshold each draw's ``meas dc`` found, in draw order: ``tp``, ``tn``
    (``tneg`` negated here, to a positive magnitude) and ``td``.

    A measurement that found no crossing prints no line for its draw (ngspice:
    ``out of interval``), so that draw is ``None``. The ``print tp`` tables
    that end the stream are not read: a failed assignment leaves a table slot
    holding a placeholder, the draw's own index, which reads as tens of volts.
    """
    out: dict[str, list[float | None]] = {k: [] for k in THRESHOLDS}
    draws: list[dict[str, float]] = []
    for line in text.splitlines():
        if line.startswith("Doing analysis"):
            draws.append({})
        elif draws:
            found = re.match(r"(tpos|tneg|tdat)\s*=\s*([-+0-9.eE]+)", line)
            if found:
                draws[-1][found[1]] = float(found[2])
    for draw in draws:
        out["tp"].append(draw.get("tpos"))
        out["tn"].append(None if "tneg" not in draw else -draw["tneg"])
        out["td"].append(draw.get("tdat"))
    return out


def draw_stats(values: list[float | None]) -> dict:
    """Mean, sample sigma and extrema of a threshold over the draws that found one."""
    valid = [v for v in values if v is not None]
    return {"n": len(valid), "mean": statistics.mean(valid), "sigma": statistics.stdev(valid),
            "min": min(valid), "max": max(valid)}


def corr(a: list[float | None], b: list[float | None]) -> float | None:
    """Correlation over the draws both points found; ``None`` if they share
    fewer than two, or either does not vary over them."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    ma, mb = (statistics.mean([p[i] for p in pairs]) for i in range(2))
    den = (sum((x - ma) ** 2 for x, _ in pairs) * sum((y - mb) ** 2 for _, y in pairs)) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in pairs) / den if den else None


def terminal_extrema(m: dict) -> dict:
    """Worst terminal voltages of the pin-facing devices and the shifted nodes."""
    def worst(prefix: str) -> float:
        return max(abs(v) for k, v in m.items() if k.startswith(prefix))

    out = {"vgs": worst("vgs_"), "vgd": worst("vgd_"), "vds": worst("vds_"),
           "vsb_max": max(v for k, v in m.items() if k.startswith("vsb_") and k.endswith("_max")),
           "vsb_min": min(v for k, v in m.items() if k.startswith("vsb_") and k.endswith("_min")),
           "g2_max": max(v for k, v in m.items() if k.startswith(("g2a_", "g2b_"))),
           "pin_max": max(m["pin_max"], m["pin_n_max"]), "pin_min": min(m["pin_min"], m["pin_n_min"])}
    over = [("max abs VGS", out["vgs"], LIM_GATE6), ("max abs VGD", out["vgd"], LIM_GATE6),
            ("pin max", out["pin_max"], LIM_GATE6), ("max abs VDS", out["vds"], LIM_DS6),
            ("VSB max", out["vsb_max"], LIM_DS6), ("max 3.3 V gate", out["g2_max"], LIM_GATE3)]
    out["violations"] = [f"{name} {value:.3f} V against {limit:g} V" for name, value, limit in over if value > limit]
    if out["vsb_min"] < -LIM_FWD:
        out["violations"].insert(0, f"VSB min {out['vsb_min']:.3f} V against {-LIM_FWD:g} V")
    out["pass"] = not out["violations"]
    return out


def fleet_line(fleet: dict) -> str:
    if fleet.get("local"):
        return "Single-unit debug runs on the dispatch host."
    job = fleet["environment"]["remote"]["job_id"]
    line = (f"{fleet.get('status')}: {fleet.get('unit_count')} submitted / {fleet.get('passed')} passed / "
            f"{fleet.get('errored')} errored / {fleet.get('timed_out')} timed out; jobs {job}")
    waited = fleet.get("capacity_refusals", 0)
    if waited:
        line += f" (admitted after {waited} capacity refusal(s) inside its submit, {fleet.get('submit_s')} s in all)"
    refused = []
    for r in fleet.get("refused_launches", []):
        wait = re.search(r"\((capacity wait budget of .*?)\)\s*$", r.get("message") or "")
        reason = r["code"] + (f", {r['limit']}" if r.get("limit") else "")
        if wait:
            reason += f"; {wait[1]}"
        refused.append(f"{r['job_id']} at {r['refused_at']} ({reason})")
    if refused:
        line += ". Earlier launches of this request that the fleet did not admit, so they ran nothing: " + "; ".join(refused)
    return line


def collect(local: bool = False) -> int:
    points = c.points()
    results, codes_all = {}, {}
    declared = {group: tb_mod.load(c.SIM / experiment / "testbench").measure
                for group, (experiment, _, _) in c.GROUPS.items()}
    fleet, by_id = load_report(local)
    staged_decks = fleet.get("staged_deck", {})
    with tempfile.TemporaryDirectory() as tmp:
        vvp = grading.build(Path(tmp))
        for group in c.GROUPS:
            for point in points:
                uid = f"{group}_{point.corner_id}"
                status, message = batch.unit_verdict(by_id.get(uid))
                entry = {"group": group, "point": point.as_dict(), "status": status, "message": message}
                results[uid] = entry
                if status != "ok":
                    continue
                root = c.BUILD / f"local-{uid}" if local else Path(fleet["outdir"])
                unit_dir = root / uid
                stream = unit_dir / "stdout.bin"
                if not local and by_id[uid].get("stdout") != f"{uid}/stdout.bin":
                    raise SystemExit(f"Report names an unexpected stdout for {uid}")
                if not stream.is_file():
                    raise SystemExit(f"Missing collected artifact: {stream}")
                if not local:
                    ran = by_id[uid].get("deck_sha256")
                    staged_deck = staged_decks.get(uid)
                    expected = None
                    if ran is not None and staged_deck is not None:
                        expected = snapshot_hash(Path(staged_deck))
                    if expected is not None and ran != expected:
                        entry["status"], entry["message"] = "failed", "ran a deck other than the staged one"
                        continue
                    entry["deck_bound"] = expected is not None
                text = stream.read_text(errors="replace")
                entry["measurements"] = runner.parse_measurements(text)
                absent = sorted(set(declared[group]) - set(entry["measurements"]))
                if absent:
                    entry["status"], entry["message"] = "failed", (
                        f"{len(absent)} declared measurement(s) missing from the stream ({', '.join(absent[:4])})")
                    continue
                if group == "mc":
                    entry["draws"] = parse_draws(text)
                    counts = sorted({len(v) for v in entry["draws"].values()})
                    if counts != [DRAWS]:
                        entry["status"], entry["message"] = "failed", f"{counts} draws in the stream, expected {DRAWS} of each threshold"
                        continue
                    entry["no_crossing"] = {k: [i for i, v in enumerate(v_) if v is None] for k, v_ in entry["draws"].items()}
                    entry["no_crossing"] = {k: v for k, v in entry["no_crossing"].items() if v}
                    thin = [k for k, v in entry["draws"].items() if DRAWS - len(entry["no_crossing"].get(k, [])) < 2]
                    if thin:
                        entry["status"], entry["message"] = "failed", f"a threshold found in fewer than 2 of {DRAWS} draws ({', '.join(thin)})"
                        continue
                    entry["thresholds"] = {k: draw_stats(v) for k, v in entry["draws"].items()}
                    # The deck's own table statistics include the placeholders (see parse_draws).
                    entry["measurements"] = {k: v for k, v in entry["measurements"].items()
                                             if not k.startswith(("tp_", "tn_", "td_"))}
                else:
                    code = unit_dir / "code.txt"
                    if not local and "code.txt" not in by_id[uid].get("outputs", []):
                        entry["status"], entry["message"] = "failed", "no code.txt in the fleet report"
                        continue
                    if not code.is_file():
                        if not local:
                            raise SystemExit(f"Missing collected artifact: {code}")
                        entry["status"], entry["message"] = "failed", "no code.txt"
                        continue
                    try:
                        codes = grading.load_codes(code)
                    except ValueError as exc:
                        # Fewer rows than the 1 ns grid holds: the transient stopped early.
                        entry["status"], entry["message"] = "failed", str(exc).replace(str(code), "code.txt")
                        continue
                    # run-length form: (ns, code) at every change
                    codes_all[uid] = [(t, v) for t, v in enumerate(codes) if t == 0 or v != codes[t - 1]]
                    entry["cases"] = grading.grade(code, vvp)
                    entry["terminals"] = terminal_extrema(entry["measurements"])
    return write(fleet, results, codes_all)


def pvt(p: dict) -> str:
    return f"{p['corner']} {p['temp_c']:g} C {p['vdd']:g} V"


def span(values) -> str:
    values = list(values)
    return f"{min(values):g} to {max(values):g}" if values else "n/a"


def write(fleet: dict, results: dict, codes_all: dict) -> int:
    git = report.git_provenance(c.REPO)
    rid, bundle = report.reserve_record_id(c.REPO, c.RECORDS.parent, git=git,
                                           companion_suffixes=RECORD_COMPANIONS)
    dut = fleet.get("dut_sha256_16")
    if fleet.get("local"):
        netlist = c.REPO / "design/netlist/eth_rx_squelch.spice"
        dut = hashlib.sha256(netlist.read_bytes()).hexdigest()[:16]
    dut_provenance = f"sha256 {dut}" if dut else "submitted netlist hash unavailable"
    tran = {u: r for u, r in results.items() if r["group"] == "tran" and r["status"] == "ok"}
    mc = {u: r for u, r in results.items() if r["group"] == "mc" and r["status"] == "ok"}
    total = len(c.points())
    env = fleet.get("environment", {})
    replay = {str(path.relative_to(c.REPO)): hashlib.sha256(path.read_bytes()).hexdigest()[:16]
              for path in grading.SOURCES}

    graded = [*tran.values(), *mc.values()]
    bound = sum(r.get("deck_bound", False) for r in graded)
    binding = ("not checked (local debug units)" if fleet.get("local") else
               f"{bound} of {len(graded)} graded units match the submitted deck hash. "
               f"Deck provenance is unavailable for {len(graded) - bound}.")

    head = [f"# 10BASE-T receive comparator with squelch -- schematic-level interim evidence ({rid})", "",
            "- **Evidence class**: schematic (pre-layout), interim -- **no spec row is scored** (spec section 2.3). The spec is `proposed`.",
            f"- **DUT**: design/netlist/eth_rx_squelch.spice (klt netlist --block export of design/eth_rx_squelch.sch), {dut_provenance}; rtl/eth_10baset_squelch.v",
            f"- **Replay**: {', '.join(f'{name} (sha256 {digest})' for name, digest in replay.items())} in Icarus",
            "- **Ideal elements**: the nine tail current sources inside the DUT (three per comparator, 100 uA each); the RX pins are driven by ideal voltage sources about AVDD (spec section 4.4 direct-pin rule: channel, magnetics and termination bypassed)",
            "- **Coding order**: the bench drives a 1 low then high and a 0 high then low, matching the receiver after #45. The earlier single-point record used the previous order.",
            f"- **Matrix requested**: M45 plus res_ff and res_ss at the nine temperature-supply points ({total} points): the threshold string and the loads are on-chip resistors. No MIM capacitor is in the block.",
            f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
            f"- **Engine**: ngspice {env.get('engine_version')} on the batch fleet" if not fleet.get("local") else f"- **Engine**: ngspice {env.get('engine_version')}, local single units",
            f"- **Fleet** (one request, both groups): {fleet_line(fleet)}",
            f"- **Deck binding**: {binding}",
            f"- **Units graded**: transient {len(tran)} of {total}, MC {len(mc)} of {total}", ""]

    summary = ["## Verdicts (this schematic evidence only)", "",
               "| check | points passing | notes |", "|---|---|---|"]
    if len(tran) < total or len(mc) < total:
        summary[1:1] = ["", f"**PARTIAL: {len(tran)} of {total} transient and {len(mc)} of {total} mismatch points graded. "
                        "Nothing below is an M45 result.**"]
    case_names = [k[0] for k in st.CASES]
    per_case = {}
    for i, name in enumerate(case_names):
        rows = [(u, r["cases"][i]) for u, r in sorted(tran.items())]
        passed = [u for u, k in rows if k["pass"]]
        per_case[name] = (passed, rows)
    for i, (name, kind, amp, edge, sign) in enumerate(st.CASES):
        passed, rows = per_case[name]
        failed = [(u, k) for u, k in rows if not k["pass"]]
        note = f"first failure {failed[0][0]}: {failed[0][1]['failures'][0]}" if failed else ""
        if kind == "control":
            note = "negative control: expected to FAIL at every point; " + note
        summary.append(f"| {name} | {len(passed)} of {len(rows)} | {note} |")
    control_ok = bool(tran) and not per_case["control_nosquelch"][0]

    detail = ["", "## Transient detail (over all graded points and the ten clock phases)", "",
              "| case | raw comparator pulses (pos / neg) | widest raw pulse (ns) | carrier on after frame start (ns, max) | data latency (ns) | carrier off after last bit (ns) |",
              "|---|---|---|---|---|---|"]
    for i, (name, kind, *_) in enumerate(st.CASES):
        ks = [r["cases"][i] for r in tran.values()]
        lat = [v for k in ks if k["latency_ns"] for v in k["latency_ns"]]
        off = [v for k in ks if k["carrier_off_after_ns"] for v in k["carrier_off_after_ns"]]
        on = [k["carrier_on_ns_max"] for k in ks if k["carrier_on_ns_max"] is not None]
        detail.append(f"| {name} | {span(k['raw_pos_pulses'] for k in ks)} / {span(k['raw_neg_pulses'] for k in ks)} "
                      f"| {span(k['raw_max_width_ns'] for k in ks)} | {max(on) if on else 'n/a'} | {span(lat)} | {span(off)} |")
    nlp = case_names.index("nlp")
    link = [v for r in tran.values() for v in (r["cases"][nlp]["link_width_ns"] or [])]
    data = [v for r in tran.values() for v in (r["cases"][nlp]["data_width_ns"] or [])]
    noise = case_names.index("noise25")
    detail += ["", f"- **Link pulses** (100 ns at 585 mV and 2.80 V, 5 ns and 31.25 ns edges): link_pulse width {span(link)} ns, rx_data width {span(data)} ns, against eth_10baset's 50 to 200 ns detect window.",
               f"- **25 ns noise** (both signs, 1 ns and 5 ns edges, 585 mV): widest comparator pulse {span(r['cases'][noise]['raw_max_width_ns'] for r in tran.values())} ns; the width filter rejects every pulse under 30 ns.",
               "- **Polarity**: for the inverted frames rx_data is the exact complement of the launched bits; eth_10baset does not decode a swapped pair (polarity correction is not part of this block), so its bit comparison is applied to the non-inverted frames only. The inverted ones are compared half bit by half bit at rx_data.",
               "- **Delay**: the outputs leave the RTL through a 48-cycle delay line, so carrier is decided before the frame's first half bit comes out; 'carrier on' and 'carrier off' are the edges of that gate.", ""]

    crossing = f"fixed {st.MC_OUTPUT_CROSSING_V:g} V comparator-output crossing"
    stats = ["## Squelch threshold under mismatch (200 local-mismatch draws per point, DC, differential volts)", "",
             f"The sweep measures the RX differential at the {crossing}. Negative squelch thresholds are tabulated as magnitudes. "
             "Mean, sigma and the extrema are taken over the draws whose measurement found a crossing in the +/-0.8 V sweep. "
             "A draw with none has no threshold inside it, and its point is graded outside 300 to 585 mV whatever the other draws say.", "",
             "| point | positive mean / sigma | 3 sigma range | negative mean / sigma | 3 sigma range | sample extrema (both signs) | draws with no crossing (pos / neg / data) | inside 300 to 585 mV | data threshold mean +/- 3 sigma |",
             "|---|---|---|---|---|---|---|---|---|"]
    lows, highs, extrema, dlow, dhigh = [], [], [], [], []
    outside: dict[str, str] = {}
    beyond: list[str] = []
    for uid, r in sorted(mc.items()):
        t, none = r["thresholds"], r["no_crossing"]
        cells, reasons = [], []
        for key, label in (("tp", "positive"), ("tn", "negative")):
            s = t[key]
            lo, hi = s["mean"] - 3 * s["sigma"], s["mean"] + 3 * s["sigma"]
            lows.append(lo)
            highs.append(hi)
            extrema += [s["min"], s["max"]]
            if lo <= LOW_MV or hi >= HIGH_MV:
                reasons.append(f"{label} 3 sigma range {lo:.3f} to {hi:.3f} V")
            if s["max"] >= HIGH_MV:
                beyond.append(f"{uid} {key} {s['max']:.3f} V")
            if s["min"] <= LOW_MV:
                beyond.append(f"{uid} {key} {s['min']:.3f} V")
            if none.get(key):
                reasons.append(f"{label}: {len(none[key])} of {DRAWS} draws with no crossing in the sweep")
            cells += [f"{s['mean']:.4f} / {s['sigma']:.4f}", f"{lo:.3f} to {hi:.3f}"]
        lo, hi = t["td"]["mean"] - 3 * t["td"]["sigma"], t["td"]["mean"] + 3 * t["td"]["sigma"]
        dlow.append(lo)
        dhigh.append(hi)
        if reasons:
            outside[uid] = "; ".join(reasons)
        stats.append(f"| {pvt(r['point'])} | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | "
                     f"{min(t['tp']['min'], t['tn']['min']):.3f} to {max(t['tp']['max'], t['tn']['max']):.3f} | "
                     f"{len(none.get('tp', []))} / {len(none.get('tn', []))} / {len(none.get('td', []))} | "
                     f"{'yes' if uid not in outside else 'NO: ' + outside[uid]} | {lo:.3f} to {hi:.3f} |")
    lost = [f"{u} {k} {len(v)}" for u, r in sorted(mc.items()) for k, v in r["no_crossing"].items()]
    if mc:
        mc_line = (f"**3-sigma squelch threshold over the draws that found a crossing at the {len(mc)} graded point(s), both signs: "
                   f"{min(lows) * 1000:.0f} to {max(highs) * 1000:.0f} mV**; inside 300 to 585 mV at {len(mc) - len(outside)} of {len(mc)} points"
                   + ("" if outside else f", margins {(min(lows) - LOW_MV) * 1000:.0f} mV below and {(HIGH_MV - max(highs)) * 1000:.0f} mV above")
                   + ("" if not outside or any("3 sigma" in v for v in outside.values())
                      else ", each only for draws with no crossing: their 3 sigma ranges are inside")
                   + f". Sample extrema {min(extrema) * 1000:.0f} to {max(extrema) * 1000:.0f} mV"
                   + ("; past the bounds: " + "; ".join(beyond) if beyond else "")
                   + (f". {sum(int(x.split()[2]) for x in lost)} of {len(mc) * len(THRESHOLDS) * DRAWS} measurements at "
                      f"{len({x.split()[0] for x in lost})} points found no crossing in the +/-0.8 V sweep ({', '.join(lost)}): "
                      "those samples have no threshold inside it, and this record does not say whether it lies beyond the sweep "
                      "or the comparator does not switch" if lost else "")
                   + f". Data (polarity) threshold, 3 sigma: {min(dlow) * 1000:.0f} to {max(dhigh) * 1000:.0f} mV.")
    else:
        mc_line = "No MC unit graded."
    ref = "mc_tt_27c_3.30v"
    common = ""
    if ref in mc:
        rs = [] if len(mc) < 2 else [corr(mc[ref]["draws"]["tp"], r["draws"]["tp"]) for u, r in mc.items() if u != ref]
        rs = [x for x in rs if x is not None]
        common = "" if not rs else (f"One seed per deck, so a draw is the same simulated unit at every point: the correlation of the positive "
                  f"threshold's draws with tt 27 C 3.30 V is {min(rs):.2f} to {max(rs):.2f} over the other points.")
    stats += ["", mc_line, "", common,
              "Normality of the tails was not tested beyond the extrema of 200 draws.",
              "The PDK resistor models set mis_r=0 and no foundry resistor-ratio envelope is available (spec section 2.2): the threshold is a ratio of string segments, so a ratio error of x % moves it by about x % (4 mV per 1 %). The row stays open for that bound.", ""]

    terms = ["## Terminal voltages at the highest input (2.80 V differential peak Manchester)", "",
             "Pin-facing devices: the signal and reference pairs (nfet_06v0) of the three comparators. Limits (DR-0001 D10): 6 V gate to node, 6.6 V |VDS| and junction reverse, 0.3 V junction forward, 3.63 V on the 3.3 V gates that receive the shifted signal.", "",
             "| point | pin min / max | max abs VGS | max abs VGD | max abs VDS | VSB min / max | max 3.3 V gate (drain nodes) | inside |",
             "|---|---|---|---|---|---|---|---|"]
    for uid, r in sorted(tran.items()):
        t = r["terminals"]
        terms.append(f"| {pvt(r['point'])} | {t['pin_min']:.3f} / {t['pin_max']:.3f} | {t['vgs']:.3f} | {t['vgd']:.3f} | {t['vds']:.3f} | "
                     f"{t['vsb_min']:.3f} / {t['vsb_max']:.3f} | {t['g2_max']:.3f} | {'yes' if t['pass'] else 'NO'} |")
    n_term = sum(r["terminals"]["pass"] for r in tran.values())
    over = "; ".join(f"{pvt(r['point'])} ({', '.join(r['terminals']['violations'])})" for r in tran.values()
                     if not r["terminals"]["pass"])
    term_line = f"{n_term} of {len(tran)} points inside the limits" + (f"; outside at {len(tran) - n_term}: {over}" if over else "") + "."
    terms += ["", term_line + " This is not the row 26 fixture: the magnetics and termination are bypassed, and junction currents are not recorded.", ""]

    loading = ["## Loading", "",
               "Added at each RX pin: the gates of three nfet_06v0 devices (W 8 um, L 1 um each, 24 um^2 of gate in all), beside the receive front end's followers. Row 16 return loss is not measured here (issue #68).", ""]

    overall = [f"| mismatch MC, 3 sigma inside 300 to 585 mV | {len(mc) - len(outside)} of {len(mc)} | {min(lows) * 1000:.0f} to {max(highs) * 1000:.0f} mV over draws reaching the {crossing}. "
               + ("See the table for the points outside." if outside else "Both squelch outputs crossed in every draw.") + " |" if mc else "| mismatch MC | 0 | not graded |",
               f"| negative control fails as it must | {'yes' if control_ok else 'NO'} | |",
               f"| terminal voltages | {n_term} of {len(tran)} | |", ""]
    summary += overall

    table = ["## Per-point transient verdicts", "", "| point | " + " | ".join(case_names) + " |",
             "|---|" + "---|" * len(case_names)]
    for uid, r in sorted(results.items()):
        if r["group"] != "tran" or r["status"] != "ok":
            continue
        cells = ["pass" if k["pass"] else "FAIL" for k in r["cases"]]
        table.append(f"| {pvt(r['point'])} | " + " | ".join(cells) + " |")
    bad = [f"- {u}: {r['status']}: {r['message']}" for u, r in sorted(results.items()) if r["status"] != "ok"]
    if bad and fleet.get("local"):
        table += ["", f"Not run: the other {len(bad)} units of the {2 * total} (the whole M45 and resistor-corner grid but tt 27 C 3.30 V)."]
    elif bad:
        table += ["", "Ungraded units:", "", *bad]

    method = ["## Method", "",
              f"- Transient: ngspice, KLU, Gear, abstol 1e-10, 1 ns output grid, {len(st.CASES)} instances of the DUT per deck (sim/rx-squelch/stimuli.py defines every waveform). Frame: 64 preamble/SFD bits and 32 payload bits at 10 Mb/s, then a 250 ns start-of-idle high. Edge times are 0-100 %: 5 ns, and 31.25 ns (25 ns 10-90 %, row 15's limit) for the slow cases.",
              "- Grading: each comparator output is thresholded at AVDD/2 on the 1 ns grid and replayed through rtl/eth_10baset_squelch.v and rtl/eth_10baset.v in Icarus at a 10 ns clock, once for each of the ten 1 ns clock phases. A case passes only if it passes at all ten. The raw comparator outputs are kept beside this record (run-length form).",
              "- Data check: rx_data sampled at the middle of every half bit, at one constant latency per run, against the launched level.",
              "- MC: DC sweep of the pin differential (2 mV step, interpolated), sw_stat_mismatch=1, sw_stat_global=0, setseed 1, 200 draws. "
              f"The input threshold is interpolated at the {crossing}. Half the minimum AVDD (2.97 V) gives one absolute output level for comparing DC transfer curves across supplies.",
              "- Reproduce: `python3 sim/rx-squelch/gen_benches.py`, then `campaign.py stage`, `submit`, `attach`, `collect` (or `local <unit>` and `collect --local`).", ""]

    for r in results.values():
        if "draws" in r:
            r["draws"] = {k: [None if x is None else round(x, 5) for x in v] for k, v in r["draws"].items()}
    data = {"record_id": rid, "git": git, "dut_sha256_16": dut, "replay_sha256_16": replay,
            "mc_output_crossing_v": st.MC_OUTPUT_CROSSING_V, "units": results}
    if not fleet.get("local"):
        data["fleet_job_id"] = fleet["environment"]["remote"]["job_id"]
        data["staged_sha256"] = fleet["staged_sha256"]
        data["capacity_refusals"] = fleet.get("capacity_refusals", 0)
    payloads = {
        f"{rid}.codes.json.gz": gzip.compress(json.dumps(codes_all, separators=(",", ":")).encode(), mtime=0),
        f"{rid}.json": (json.dumps(data, separators=(",", ":")) + "\n").encode(),
        f"{rid}.md": ("\n".join(head + summary + detail + stats + terms + loading + method + table) + "\n").encode(),
    }
    c.RECORDS.mkdir(exist_ok=True)
    for name, payload in payloads.items():
        (bundle / name).write_bytes(payload)
    # Publish complete files exclusively, with Markdown last as the finished record.
    for name in payloads:
        draft = bundle / name
        (c.RECORDS / name).hardlink_to(draft)
        draft.unlink()
    report.finalize_bundle(bundle)
    print(c.RECORDS / f"{rid}.md")
    print(mc_line)
    print(term_line, "control ok" if control_ok else "CONTROL DID NOT FAIL")
    return 0 if len(tran) == total and len(mc) == total else 1
