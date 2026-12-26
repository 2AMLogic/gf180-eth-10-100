"""Grade every unit of the squelch campaign and write the append-only record
(``python3 sim/rx-squelch/campaign.py collect``)."""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import campaign as c
import grade as grading
import stimuli as st

from harness import batch, report, runner

#: DR-0001 D10 limits (V): 6 V gate-to-node, drain bias, junction reverse; 3.3 V gate.
LIM_GATE6, LIM_DS6, LIM_GATE3, LIM_FWD = 6.0, 6.6, 3.63, 0.3
LOW_MV, HIGH_MV = 0.300, 0.585
CASE_GROUPS = {"sub-threshold 300 mV": "sub", "valid Manchester": "data", "25 ns noise": "noise",
               "link pulses": "nlp", "control (squelch disabled)": "control"}


def load_report(local: bool) -> tuple[dict, dict]:
    """The fleet's report, or, with ``local``, the single debug units run on
    this host (``campaign.py local``)."""
    if not local:
        receipt = c.read_receipt(c.BUILD / "submit.json")
        job = receipt["job_id"]
        fleet = c.read_job_report(c.OUT / job / "report.json", job)
        fleet["refused_launches"] = receipt.get("refused_launches", [])
        fleet["staged_sha256"] = receipt.get("staged_sha256")
        if "attempt" in receipt:
            netlist = c.request_for(receipt).parent / "stage" / "eth_rx_squelch.spice"
            fleet["dut_sha256_16"] = hashlib.sha256(netlist.read_bytes()).hexdigest()[:16]
        return fleet, {u["id"]: u for u in fleet.get("units") or []}
    units, env = {}, {}
    for path in sorted(c.BUILD.glob("local-*/report.json")):
        one = json.loads(path.read_text())
        env = one.get("environment", {})
        units.update({u["id"]: u for u in one.get("units") or []})
    return {"environment": env, "local": True}, units


def parse_draws(text: str) -> dict[str, list[float]]:
    """The ``print tp`` / ``tn`` / ``td`` tables of an mc unit's stdout."""
    out: dict[str, dict[int, float]] = {}
    name = None
    for line in text.splitlines():
        header = re.match(r"Index\s+(t[pnd])\s*$", line)
        if header:
            name = header[1]
            continue
        row = re.match(r"(\d+)\t\s*([-+0-9.eE]+)", line)
        if row and name:
            out.setdefault(name, {})[int(row[1])] = float(row[2])
    return {k: [v[i] for i in sorted(v)] for k, v in out.items()}


def corr(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / den


def terminal_extrema(m: dict) -> dict:
    """Worst terminal voltages of the pin-facing devices and the shifted nodes."""
    def worst(prefix: str) -> float:
        return max(abs(v) for k, v in m.items() if k.startswith(prefix))

    out = {"vgs": worst("vgs_"), "vgd": worst("vgd_"), "vds": worst("vds_"),
           "vsb_max": max(v for k, v in m.items() if k.startswith("vsb_") and k.endswith("_max")),
           "vsb_min": min(v for k, v in m.items() if k.startswith("vsb_") and k.endswith("_min")),
           "g2_max": max(v for k, v in m.items() if k.startswith(("g2a_", "g2b_"))),
           "pin_max": max(m["pin_max"], m["pin_n_max"]), "pin_min": min(m["pin_min"], m["pin_n_min"])}
    out["pass"] = (out["vgs"] <= LIM_GATE6 and out["vgd"] <= LIM_GATE6 and out["pin_max"] <= LIM_GATE6
                   and out["vds"] <= LIM_DS6 and out["vsb_min"] >= -LIM_FWD and out["vsb_max"] <= LIM_DS6
                   and out["g2_max"] <= LIM_GATE3)
    return out


def fleet_line(fleet: dict) -> str:
    if fleet.get("local"):
        return "Single-unit debug runs on the dispatch host."
    job = fleet["environment"]["remote"]["job_id"]
    line = (f"{fleet.get('status')}: {fleet.get('unit_count')} submitted / {fleet.get('passed')} passed / "
            f"{fleet.get('errored')} errored / {fleet.get('timed_out')} timed out; jobs {job}")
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
    fleet, by_id = load_report(local)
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
                text = stream.read_text(errors="replace")
                entry["measurements"] = runner.parse_measurements(text)
                if group == "mc":
                    entry["draws"] = parse_draws(text)
                    if any(len(entry["draws"].get(k, [])) != 200 for k in ("tp", "tn", "td")):
                        entry["status"], entry["message"] = "failed", "fewer than 200 draws in the stream"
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
                    codes = grading.load_codes(code)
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
    rid = report.format_record_id(git["short"], dt.datetime.now(dt.timezone.utc))
    netlist = c.REPO / "design/netlist/eth_rx_squelch.spice"
    dut = fleet.get("dut_sha256_16") or hashlib.sha256(netlist.read_bytes()).hexdigest()[:16]
    tran = {u: r for u, r in results.items() if r["group"] == "tran" and r["status"] == "ok"}
    mc = {u: r for u, r in results.items() if r["group"] == "mc" and r["status"] == "ok"}
    total = len(c.points())
    env = fleet.get("environment", {})

    head = [f"# 10BASE-T receive comparator with squelch -- schematic-level interim evidence ({rid})", "",
            "- **Evidence class**: schematic (pre-layout), interim -- **no spec row is scored** (spec section 2.3). The spec is `proposed`.",
            f"- **DUT**: design/netlist/eth_rx_squelch.spice (klt netlist --block export of design/eth_rx_squelch.sch), sha256 {dut}; rtl/eth_10baset_squelch.v",
            "- **Ideal elements**: the nine tail current sources inside the DUT (three per comparator, 100 uA each); the RX pins are driven by ideal voltage sources about AVDD (spec section 4.4 direct-pin rule: channel, magnetics and termination bypassed)",
            "- **Coding order**: the bench drives a 1 low then high and a 0 high then low, matching the receiver after #45. The earlier single-point record used the previous order.",
            f"- **Matrix requested**: M45 plus res_ff and res_ss at the nine temperature-supply points ({total} points): the threshold string and the loads are on-chip resistors. No MIM capacitor is in the block.",
            f"- **Git**: {git['commit'][:12]} ({'dirty' if git['dirty'] else 'clean'}) on {git['branch']}",
            f"- **Engine**: ngspice {env.get('engine_version')} on the batch fleet" if not fleet.get("local") else f"- **Engine**: ngspice {env.get('engine_version')}, local single units",
            f"- **Fleet** (one request, both groups): {fleet_line(fleet)}",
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

    stats = ["## Squelch threshold under mismatch (200 local-mismatch draws per point, DC, differential volts)", "",
             "| point | positive mean / sigma | 3 sigma range | negative mean / sigma | 3 sigma range | sample extrema (both signs) | data threshold mean +/- 3 sigma |",
             "|---|---|---|---|---|---|---|"]
    lows, highs, extrema, dlow, dhigh, outside = [], [], [], [], [], []
    for uid, r in sorted(mc.items()):
        m = r["measurements"]
        cells = []
        for k in ("tp", "tn"):
            lo, hi = m[f"{k}_mean"] - 3 * m[f"{k}_sigma"], m[f"{k}_mean"] + 3 * m[f"{k}_sigma"]
            lows.append(lo)
            highs.append(hi)
            if lo <= LOW_MV or hi >= HIGH_MV:
                outside.append(f"{uid} {k}")
            cells += [f"{m[k + '_mean']:.4f} / {m[k + '_sigma']:.4f}", f"{lo:.3f} to {hi:.3f}"]
        ex = (min(m["tp_min"], m["tn_min"]), max(m["tp_max"], m["tn_max"]))
        extrema += ex
        lo, hi = m["td_mean"] - 3 * m["td_sigma"], m["td_mean"] + 3 * m["td_sigma"]
        dlow.append(lo)
        dhigh.append(hi)
        stats.append(f"| {pvt(r['point'])} | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | {ex[0]:.3f} to {ex[1]:.3f} | {lo:.3f} to {hi:.3f} |")
    mc_ok = len(mc) == total and not outside
    mc_line = (f"**3-sigma squelch threshold over the {len(mc)} graded point(s) and both signs: {min(lows) * 1000:.0f} to {max(highs) * 1000:.0f} mV "
               f"({'inside' if not outside else 'NOT inside'} 300 to 585 mV)**; margins {(min(lows) - LOW_MV) * 1000:.0f} mV below and "
               f"{(HIGH_MV - max(highs)) * 1000:.0f} mV above. Sample extrema {min(extrema) * 1000:.0f} to {max(extrema) * 1000:.0f} mV. "
               f"Data (polarity) threshold, 3 sigma: {min(dlow) * 1000:.0f} to {max(dhigh) * 1000:.0f} mV.") if mc else "No MC unit graded."
    ref = "mc_tt_27c_3.30v"
    common = ""
    if ref in mc:
        rs = [] if len(mc) < 2 else [corr(mc[ref]["draws"]["tp"], r["draws"]["tp"]) for u, r in mc.items() if u != ref]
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
    term_line = f"{n_term} of {len(tran)} points inside the limits."
    terms += ["", term_line + " This is not the row 26 fixture: the magnetics and termination are bypassed, and junction currents are not recorded.", ""]

    loading = ["## Loading", "",
               "Added at each RX pin: the gates of three nfet_06v0 devices (W 8 um, L 1 um each, 24 um^2 of gate in all), beside the receive front end's followers. Row 16 return loss is not measured here (issue #68).", ""]

    overall = [f"| mismatch MC, 3 sigma inside 300 to 585 mV | {len(mc) - len({o.split()[0] for o in outside})} of {len(mc)} | {min(lows) * 1000:.0f} to {max(highs) * 1000:.0f} mV |" if mc else "| mismatch MC | 0 | not graded |",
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
              "- MC: DC sweep of the pin differential (2 mV step, interpolated), sw_stat_mismatch=1, sw_stat_global=0, setseed 1, 200 draws.",
              "- Reproduce: `python3 sim/rx-squelch/gen_benches.py`, then `campaign.py stage`, `submit`, `attach`, `collect` (or `local <unit>` and `collect --local`).", ""]

    c.RECORDS.mkdir(exist_ok=True)
    md = c.RECORDS / f"{rid}.md"
    md.write_text("\n".join(head + summary + detail + stats + terms + loading + method + table) + "\n")
    for r in results.values():
        if "draws" in r:
            r["draws"] = {k: [round(x, 5) for x in v] for k, v in r["draws"].items()}
    data = {"record_id": rid, "git": git, "dut_sha256_16": dut, "units": results}
    if not fleet.get("local"):
        data["fleet_job_id"] = fleet["environment"]["remote"]["job_id"]
        data["staged_sha256"] = fleet["staged_sha256"]
    (c.RECORDS / f"{rid}.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")
    with open(c.RECORDS / f"{rid}.codes.json.gz", "wb") as fh:
        fh.write(gzip.compress(json.dumps(codes_all, separators=(",", ":")).encode(), mtime=0))
    print(md)
    print(mc_line)
    print(term_line, "control ok" if control_ok else "CONTROL DID NOT FAIL")
    return 0 if len(tran) == total and len(mc) == total else 1
