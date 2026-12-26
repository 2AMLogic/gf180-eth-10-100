"""Grade the signal-detect campaign's units and write the append-only record
(``campaign.py collect``; issue #67).

A transient unit brings home one integer per time point (two bits per
instance: dp low, dn low). Those hit intervals are replayed into
rtl/eth_signal_detect.v by cosim_tb.v under Icarus, so every time in the
record is the RTL's own, not an arithmetic estimate. A unit that did not run
is listed as pending and counts as neither a pass nor a failure.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import campaign as c

#: Spec row 18 bounds.
ASSERT_MAX_NS, RELEASE_MAX_NS = 1_000_000.0, 350_000.0
#: 0.20 to 0.50 Vpp differential, as volts differential peak.
WINDOW_LO_V, WINDOW_HI_V = 0.10, 0.25
#: The capture flop is not credited with a hit narrower than this where
#: sd has to assert; rejection cases replay every hit.
MIN_HIT_NS = 1.0
CLK_NS, WINDOW_NS = 20.0, 1280.0
#: Stimulus positions relative to the RTL's window boundaries.
OFFSETS = [k * 80.0 + 5.0 * (k % 4) for k in range(16)]
PULSE_OFFSETS = [0.0, 325.0, 650.0, 1215.0]
TB = c.BUILD / "cosim.vvp"
#: ``(group, uid)`` -> the unit directory whose outputs went into the record.
GRADED: dict[tuple[str, str], Path] = {}


sha = c.sha


# -- units --------------------------------------------------------------------

def unit_dir(group: str, uid: str) -> Path | None:
    """A completed, undamaged unit for the staged deck and the detector being
    recorded; a copy that fails either falls through to the next."""
    deck = c.BUILD / "stage" / group / f"{uid}.spice"
    if not deck.is_file():
        return None
    text = deck.read_text()
    # A deck that writes a trace owes all of it, up to its own tran stop time.
    trace = "code.txt" if "wrdata code.txt" in text else None
    stop_ns = float(re.search(r"^tran \S+ (\S+)n\b", text, re.M)[1]) if trace else None
    for where in ("fleet", "local"):
        for record in sorted((c.BUILD / where / group).rglob(f"{uid}/unit.json")):
            try:
                names = json.loads(record.read_text())["key"]["inputs"]
                inputs = {name: sha(deck.parent / name) for name in names}
            except (OSError, ValueError, KeyError, TypeError):
                continue
            inputs[c.DUT.name] = sha(c.DUT)
            if c.verified_unit(record, sha(deck), inputs, trace, stop_ns):
                GRADED[group, uid] = record.parent
                return record.parent
    return None


def staged_arrival(deck: Path) -> float | None:
    """When the IDLE deck's own pin PWL first exceeds 50 mV, in ns, rounded up
    to the line run's 1 ns sample. For decks staged without a manifest: a line
    waveform found later need not be the one they were built from."""
    body = re.search(r"^Va pa na PWL\((.*?)\)", deck.read_text(), re.M | re.S)[1]
    tokens = re.sub(r"^\+", "", body, flags=re.M).split()
    last = None
    for t, v in zip((float(x.rstrip("n")) for x in tokens[::2]), map(float, tokens[1::2])):
        if abs(v) > 0.05:
            if last is not None:
                ta, va = last
                t = ta + (t - ta) * ((0.05 if v > 0 else -0.05) - va) / (v - va)
            return float(math.ceil(t - 1e-6))
        last = (t, v)
    return None


def hits(path: Path, count: int) -> tuple[list[list[list[tuple[float, float]]]], float]:
    """``[instance][polarity] -> [(start ns, end ns)]`` and the run's end."""
    out = [[[], []] for _ in range(count)]
    opened: dict[tuple[int, int], float] = {}
    previous, t = 0, 0.0
    with open(path) as fh:
        for line in fh:
            a, b = line.split()[:2]
            t, code = float(a) * 1e9, int(round(float(b)))
            if code == previous:
                continue
            for i in range(count):
                for pol in (0, 1):
                    bit = 1 << (2 * i + pol)
                    if (code ^ previous) & bit:
                        if code & bit:
                            opened[i, pol] = t
                        else:
                            out[i][pol].append((opened.pop((i, pol)), t))
            previous = code
    for (i, pol), start in opened.items():
        out[i][pol].append((start, t))
    return out, t


def events(on, off, offset: float, path: Path) -> None:
    edges: list[tuple[int, int, int]] = []
    for bit, spans in enumerate((on[0], on[1], off[0], off[1])):
        for start, end in spans:
            a = round((start + offset) * 1000)
            edges += [(a, bit, 1), (max(round((end + offset) * 1000), a + 1), bit, -1)]
    edges.sort()
    depth, lines, i = [0, 0, 0, 0], [], 0
    while i < len(edges):
        t = edges[i][0]
        while i < len(edges) and edges[i][0] == t:
            depth[edges[i][1]] += edges[i][2]
            i += 1
        lines.append(f"{t} {sum(1 << b for b in range(4) if depth[b] > 0)}\n")
    path.write_text("".join(lines))


def cosim(tag: str, on, off, stop_ns: float, offset: float) -> list[tuple[float, int]]:
    """``[(time ns relative to the stimulus, sd)]`` changes of sd."""
    path = c.BUILD / "events" / f"{tag}_{offset:g}.txt"
    events(on, off, offset, path)
    done = subprocess.run(["vvp", "-n", str(TB), f"+events={path}", f"+stop={round((stop_ns + offset) * 1000)}"],
                          capture_output=True, text=True, check=True)
    path.unlink()
    lines = [ln.split() for ln in done.stdout.splitlines()]
    if not any(ln and ln[0] == "END" for ln in lines):
        raise RuntimeError(f"{tag}: the replay did not reach its end: {done.stdout[-300:]}")
    changes = [(int(t) / 1000 - offset, int(v)) for _, t, v in (ln for ln in lines if ln and ln[0] == "SD")
               if v in "01"]
    # Reset's sd = 0 is where sd starts, not a change of it.
    while changes and changes[0][1] == 0:
        changes.pop(0)
    return changes


def wide(spans):
    return [[s for s in pol if s[1] - s[0] >= MIN_HIT_NS] for pol in spans]


def max_gap(spans, start: float, end: float) -> float:
    last, worst = start, 0.0
    for a, b in sorted(spans[0] + spans[1]):
        if b < start or a > end:
            continue
        worst, last = max(worst, a - last), max(last, b)
    return max(worst, end - last)


def timed(tag: str, on, off, stop_ns: float, t0: float, step: float | None) -> dict:
    """Assert time from ``t0`` and, with a ``step``, release time from it: the
    worst over the stimulus positions, and whether sd moved only as intended."""
    asserts, releases, clean = [], [], True
    for offset in OFFSETS:
        log = cosim(tag, wide(on), wide(off), stop_ns, offset)
        want = [1] if step is None else [1, 0]
        clean &= [v for _, v in log] == want
        if log and log[0][1] == 1:
            asserts.append(log[0][0] - t0)
        if step is not None and len(log) > 1:
            releases.append(log[1][0] - step)
    full = len(asserts) == len(OFFSETS) and (step is None or len(releases) == len(OFFSETS))
    return {"assert_ns": max(asserts) if asserts else None, "release_ns": max(releases) if releases else None,
            "clean": clean, "complete": full}


def grade_idle(pid: str, t0: float | None) -> dict | None:
    unit = unit_dir("dut", f"idle_{pid}")
    if unit is None:
        return None
    if t0 is None:
        raise ValueError(f"idle_{pid}: cannot time assertion without the valid IDLE arrival at the pins")
    spans, end = hits(unit / "code.txt", 2)
    r = timed(f"idle_{pid}", spans[0], spans[1], end, t0, None)
    r["max_gap_ns"] = max_gap(wide(spans[0]), t0 + 100, end)
    r["pass"] = r["complete"] and r["clean"] and r["assert_ns"] <= ASSERT_MAX_NS
    return r


def grade_step(pid: str) -> dict | None:
    unit = unit_dir("pins", f"step_{pid}")
    if unit is None:
        return None
    spans, end = hits(unit / "code.txt", 2)
    r = timed(f"step_{pid}", spans[0], spans[1], end, c.pat.T0_NS, c.STEP_NS)
    r["hits_after_step"] = sum(1 for pol in spans[1] for a, _ in pol if a > c.STEP_NS + 20)
    r["assert_pass"] = r["assert_ns"] is not None and r["assert_ns"] <= ASSERT_MAX_NS
    r["release_pass"] = r["release_ns"] is not None and r["release_ns"] <= RELEASE_MAX_NS and r["clean"] and r["complete"]
    return r


def grade_neg(pid: str) -> dict | None:
    """0.18 Vpp never asserts; the forced-low threshold must (the control)."""
    unit = unit_dir("pins", f"neg_{pid}")
    if unit is None:
        return None
    spans, end = hits(unit / "code.txt", 2)
    normal, sab = spans
    # The hit stream of the simulated window, repeated out to the 2 ms hold.
    repeat = int(c.NEG_HOLD_NS / end) + 1
    held = [[(a + k * end, b + k * end) for k in range(repeat) for a, b in pol] for pol in normal]
    log = cosim(f"neg_{pid}", held, held, c.NEG_HOLD_NS, 0.0)
    control = cosim(f"sab_{pid}", wide(sab), wide(sab), end, 0.0)
    r = {"hits": len(normal[0]) + len(normal[1]), "simulated_ns": end, "asserted": any(v for _, v in log),
         "control_hits": len(sab[0]) + len(sab[1]), "control_asserted": any(v for _, v in control)}
    r["pass"] = not r["asserted"] and r["control_asserted"]
    return r


def grade_pulse(pid: str) -> dict | None:
    unit = unit_dir("dut", f"pulse_{pid}")
    if unit is None:
        return None
    spans, _ = hits(unit / "code.txt", len(c.PULSE_CASES))
    out = {}
    for i, (sign, path) in enumerate(c.PULSE_CASES):
        # A hit can open a few ns before its nominal launch time (edge centring).
        per_pulse = [[[(a - at, b - at) for a, b in pol if at - 100 <= a < at - 100 + c.PULSE_SPACING_NS]
                      for pol in spans[i]] for at in c.PULSE_TIMES]
        counts = [len(p[0]) + len(p[1]) for p in per_pulse]
        lasts = [max((b for pol in p for _, b in pol), default=0.0) for p in per_pulse]
        # Every hit of any of the three responses: the widest reading of one pulse.
        one = [sorted(s for p in per_pulse for s in p[pol]) for pol in (0, 1)]
        for kind, times in (("nlp", c.NLP_TIMES), ("flp", [1000.0 + c.PULSE_SPACING_NS * k for k in range(33)])):
            train = [[(at + a, at + b) for at in times for a, b in one[pol]] for pol in (0, 1)]
            stop = times[-1] + c.PULSE_SPACING_NS
            asserted = any(v for off in PULSE_OFFSETS
                           for _, v in cosim(f"{kind}_{pid}_{i}", train, train, stop, off))
            out[f"{kind}{'+' if sign > 0 else '-'}_{path}"] = {
                "asserted": asserted, "hits_per_pulse": min(counts),
                "hit_span_ns": max(lasts) - min((a for pol in one for a, _ in pol), default=0.0),
                "pulse_to_pulse_last_hit_spread_ns": max(lasts) - min(lasts)}
    # A case with no hit at all would pass without testing anything: flagged.
    return {"cases": out, "pass": not any(v["asserted"] for v in out.values()),
            "seen": all(v["hits_per_pulse"] > 0 for v in out.values())}


def stats(values: list[float]) -> dict:
    n, mean = len(values), statistics.fmean(values)
    sd = statistics.stdev(values)
    m2, m3, m4 = (statistics.fmean((v - mean) ** k for v in values) for k in (2, 3, 4))
    return {"n": n, "mean": mean, "sd": sd, "min": min(values), "max": max(values),
            "lo3": mean - 3 * sd, "hi3": mean + 3 * sd, "skew": m3 / m2 ** 1.5, "excess_kurtosis": m4 / m2 ** 2 - 3}


THRESHOLDS = ("on_p", "on_n", "off_p", "off_n")


def th_rows(uid: str) -> list[list[float]] | None:
    unit = unit_dir("mc", uid)
    if unit is None:
        return None
    rows = []
    for line in (unit / "stdout.bin").read_text(errors="replace").splitlines():
        parts = line.split()
        if parts[:1] == ["TH"]:
            rows.append([abs(float(x)) for x in parts[2:6]])
    return rows


def grade_mc(pid: str) -> dict:
    nominal, draws = th_rows(f"dc_{pid}"), th_rows(f"mc_{pid}")
    out: dict = {"nominal": dict(zip(THRESHOLDS, nominal[0])) if nominal else None, "mc": None}
    if draws:
        good = [r for r in draws if all(x == x for x in r)]
        s = {name: stats([r[i] for r in good]) for i, name in enumerate(THRESHOLDS)}
        out["mc"] = {"draws": len(draws), "unmeasured": len(draws) - len(good), "stats": s,
                     "lo3": min(v["lo3"] for v in s.values()), "hi3": max(v["hi3"] for v in s.values())}
        out["mc"]["pass"] = (len(good) == c.MC_DRAWS and out["mc"]["lo3"] > WINDOW_LO_V
                             and out["mc"]["hi3"] < WINDOW_HI_V)
    return out


def grade_term(pid: str) -> dict | None:
    unit = unit_dir("pins", f"term_{pid}")
    if unit is None:
        return None
    out, bad = {}, []
    for line in (unit / "stdout.bin").read_text(errors="replace").splitlines():
        parts = line.split()
        if parts[:1] != ["TERM"]:
            continue
        tag, term, lo, hi = parts[1], parts[2], float(parts[3]), float(parts[4])
        six = tag in ("mfp", "mfn")
        drain = 6.6 if six else 3.63
        if term in ("vbs", "vbd"):
            ok = hi <= 0.3 and lo >= -drain
        else:
            limit = (6.0 if six else 3.63) if term in ("vgs", "vgd", "vgb") else drain
            ok = -limit <= lo and hi <= limit
        out[f"{tag}.{term}"] = (lo, hi)
        if not ok:
            bad.append(f"{tag}.{term}")
    return {"extrema": out, "violations": bad, "pass": not bad and len(out) == 6 * len(c.TERMINALS)}


# -- record -------------------------------------------------------------------

def tally(results: list, key: str = "pass") -> str:
    ran = [r for r in results if r is not None]
    passed = sum(bool(r[key]) for r in ran)
    return f"{passed} of {len(ran)} run pass, {len(ran) - passed} fail, {len(results) - len(ran)} pending"


def us(x) -> str:
    return "pending" if x is None else f"{x / 1000:.1f}"


def mv(x) -> str:
    return "pending" if x is None else f"{x * 1000:.0f}"


def fleet_jobs(group: str) -> list[str]:
    path = c.BUILD / f"{group}-transcript.log"
    if not path.exists():
        return []
    return sorted({w for w in path.read_text().split() if w.startswith("klt-sim-") and w[8:].isalnum()})


def span(values, f=us) -> str:
    vals = [v for v in values if v is not None]
    return f"{f(min(vals))} to {f(max(vals))}" if vals else "pending"


def select_line_units(line_inputs: dict) -> None:
    """Add to ``GRADED`` the line units whose waveform the DUT decks were staged
    from: the manifest names the backend and the bytes."""
    for uid, info in line_inputs.items():
        for record in sorted((c.BUILD / info["source"] / "line").rglob(f"{uid}/unit.json")):
            pin = record.parent / "pin.txt"
            if pin.is_file() and sha(pin) == info["sha256"]:
                GRADED["line", uid] = record.parent
                break


def backend(directory: Path) -> str:
    return directory.relative_to(c.BUILD).parts[0]


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def fleet_environment(group: str) -> dict[str, set]:
    """Worker and client stamps from the group's last batch report."""
    out = {k: set() for k in ("pdk", "worker_klt", "client_klt", "instances")}
    remote = (load(c.BUILD / f"{group}-report.json").get("environment") or {}).get("remote") or {}
    for shard in [remote, *(remote.get("shards") or [])]:
        inner = shard if shard is remote else (shard.get("remote") or {})
        inner = inner if isinstance(inner, dict) else {}
        if inner.get("client_klt_version"):
            out["client_klt"].add(inner["client_klt_version"])
        pdk = (shard.get("worker_pdk") or (shard.get("worker_environment") or {}).get("pdk")
               or (inner.get("worker_environment") or {}).get("pdk"))
        if not pdk:
            continue
        out["pdk"].add(f"{pdk.get('variant') or c.PDK}, {pdk.get('stamp_text')}")
        for key, field in (("instances", "instance_type"), ("worker_klt", "runner_klt_version")):
            if shard.get(field) or inner.get(field):
                out[key].add(shard.get(field) or inner.get(field))
    return out


def local_environment(group: str, uid: str) -> dict[str, set]:
    """What ``campaign.py local`` left for this unit when it ran."""
    stage = c.BUILD / "stage" / group
    klt = (load(stage / f"local-{uid}-report.json").get("environment") or {}).get("klt_version")
    stamp = stage / f"local-{uid}-pdk.txt"
    return {"klt": {klt} if klt else set(), "pdk": {stamp.read_text().strip()} if stamp.is_file() else set()}


def replay_tool() -> str:
    """The collecting host's Icarus banner, or ``unknown`` if it cannot say.
    Attribution only: ``collect`` itself still fails without ``iverilog``."""
    try:
        run = subprocess.run(["iverilog", "-V"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return next(iter(run.stdout.splitlines()), "unknown")


def sources() -> dict:
    """What the graded units ran on. Copies that were not graded (stale, failed
    or duplicate) are history, not evidence, and contribute nothing. A field
    that no run-time report or stamp holds is ``unknown``; nothing is read from
    the collecting host's PDK."""
    sets = {"fleet": {k: set() for k in ("engine", "pdk", "worker_klt", "client_klt", "instances")},
            "local": {k: set() for k in ("engine", "klt", "pdk")}}
    graded = {"fleet": [], "local": []}
    for (group, uid), directory in sorted(GRADED.items()):
        where = backend(directory)
        if where not in sets:  # the linear route is no simulator unit
            continue
        graded[where].append(uid)
        found = fleet_environment(group) if where == "fleet" else local_environment(group, uid)
        engine = (load(directory / "unit.json").get("result") or {}).get("engine_version")
        found["engine"] = {str(engine)} if engine else set()
        for key, values in sets[where].items():
            values |= found[key] or {"unknown"}
    out = {where: {k: sorted(v) for k, v in d.items()} for where, d in sets.items()}
    out["graded"] = graded
    out["replay"] = replay_tool()
    return out


def provenance_lines(s: dict) -> list[str]:
    joined = lambda values: ", ".join(values) or "none"  # noqa: E731
    fleet, local, graded = s["fleet"], s["local"], s["graded"]
    lines = []
    if graded["fleet"]:
        lines.append(f"- Graded batch fleet units ({len(graded['fleet'])}): ngspice {joined(fleet['engine'])} on "
                     f"{joined(fleet['instances'])}; worker klt {joined(fleet['worker_klt'])}; client klt "
                     f"{joined(fleet['client_klt'])}; PDK {joined(fleet['pdk'])} (stamps from each group's last batch report).")
    if graded["local"]:
        lines.append(f"- Graded dispatch host units ({len(graded['local'])}: {', '.join(graded['local'])}): ngspice "
                     f"{joined(local['engine'])}; klt {joined(local['klt'])}; PDK {joined(local['pdk'])}.")
    return lines + [f"- The replay into the RTL ran under {s['replay']}."]


def pinned(group: str, uid: str, directory: Path) -> bool | None:
    """Whether the deck this unit ran sets one ngspice thread; None if the deck
    text is no longer at hand."""
    ran = (load(directory / "unit.json").get("key") or {}).get("deck_sha256")
    staged = c.BUILD / "stage" / group / f"{uid}.spice"
    texts = [staged.read_text()] if staged.is_file() else []
    if group == "line" and uid in c.line_decks():
        texts.append(c.line_decks()[uid][0])
    for text in texts:
        if hashlib.sha256(text.encode()).hexdigest() == ran:
            return "set num_threads=1" in text.splitlines()
    return None


def thread_description() -> str:
    """The thread pin, as found in the decks behind the graded units."""
    parts = []
    for label, groups in (("DUT-side (`mc`, `pins`, `dut`)", ("mc", "pins", "dut")), ("`line` stimulus", ("line",))):
        found = [pinned(g, u, d) for (g, u), d in sorted(GRADED.items()) if g in groups and backend(d) != "linear"]
        if not found:
            continue
        text = f"{found.count(True)} of {len(found)} graded {label} decks pin ngspice to one thread (`set num_threads=1`)"
        if None in found:
            text += f", {found.count(None)} with deck text not available to check"
        parts.append(text)
    return "- " + ("; ".join(parts) or "No graded deck to check for a thread pin") + "."


def line_description(inputs: dict) -> str:
    if not inputs:
        return "No line-input provenance was recorded at DUT staging."
    methods = {"fleet": "batch fleet transient", "local": "dispatch host transient",
               "linear": "dispatch host AC response convolved with the launch by FFT"}
    description = ". ".join(f"`{uid}` used the {methods[info['source']]}" for uid, info in inputs.items()) + "."
    if "pulse_check" in inputs["idle100"]:
        direct, peak, ladder, peak100 = inputs["idle100"]["pulse_check"]
        description += (f" Maximum differences against the reference pulse transients in the FFT cross-check were "
                        f"{direct} mV on {peak} V peak (direct) and {ladder} mV on {peak100} V peak (100 m).")
    return description


def collect(note: str) -> int:
    GRADED.clear()
    (c.BUILD / "events").mkdir(parents=True, exist_ok=True)
    subprocess.run(["iverilog", "-g2012", "-o", str(TB), str(c.HERE / "cosim_tb.v"), str(c.RTL)], check=True)
    manifest = c.BUILD / "stage" / "dut" / "line-inputs.json"
    line_inputs = json.loads(manifest.read_text()) if manifest.exists() else {}
    if line_inputs:
        t0 = line_inputs["idle100"]["arrival_ns"]
    else:
        # Older staged DUT decks have no manifest. Every IDLE deck of one
        # staging holds the same pin PWL.
        decks = sorted((c.BUILD / "stage" / "dut").glob("idle_*.spice"))
        t0 = staged_arrival(decks[0]) if decks else None
    select_line_units(line_inputs)
    pts = [p[0] for p in c.points()]
    with ThreadPoolExecutor(2) as pool:
        idle = dict(zip(pts, pool.map(lambda p: grade_idle(p, t0), pts)))
        step = dict(zip(pts, pool.map(grade_step, pts)))
        neg = dict(zip(pts, pool.map(grade_neg, pts)))
        pulse = dict(zip(pts, pool.map(grade_pulse, pts)))
    mc = {p: grade_mc(p) for p in pts}
    term = {p: grade_term(p) for p, _, _, v in c.points() if v == 3.63}

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=c.REPO, capture_output=True, text=True).stdout.strip()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    mcs = [mc[p]["mc"] for p in pts]
    noms = [mc[p]["nominal"] for p in pts]
    get = lambda d, k: [None if d[p] is None else d[p][k] for p in pts]  # noqa: E731

    md = [f"# 100BASE-TX signal detect over M45 (issue #67) -- {stamp}-{commit}", "",
          "**Schematic-level interim evidence (spec section 2.3). No extraction. No spec row is scored; row 18 is not claimed.**", ""]
    if note:
        md += [note, ""]
    md += ["## Summary", "", "| Case | Bound | Result | Range over the points run |", "|---|---|---|---|",
           f"| Assert, 0.95 V peak launch through 100 m | <= 1 ms | {tally(list(idle.values()))} | {span(get(idle, 'assert_ns'))} us |",
           f"| Assert, 0.50 Vpp IDLE at the pins | <= 1 ms | {tally(list(step.values()), 'assert_pass')} | {span(get(step, 'assert_ns'))} us |",
           f"| Release, step 0.50 to 0.19 Vpp | <= 350 us | {tally(list(step.values()), 'release_pass')} | {span(get(step, 'release_ns'))} us |",
           f"| NLP and FLP, 2.80 V peak, direct and 100 m, both polarities | never asserts | {tally(list(pulse.values()))} | -- |",
           f"| 0.18 Vpp IDLE (65.6 us analog, hit stream replayed to 2 ms); forced-low threshold asserts | never asserts; control asserts | {tally(list(neg.values()))} | -- |",
           f"| Threshold mean +/- 3 sigma, {c.MC_DRAWS} mismatch draws | 100 to 250 mV peak (0.20 to 0.50 Vpp) | {tally(mcs)} | "
           f"{span([m and m['lo3'] for m in mcs], mv)} mV low side, {span([m and m['hi3'] for m in mcs], mv)} mV high side |",
           f"| Terminal voltages at +/- 2.80 V, 3.63 V supply | DR-0001 D10 | {tally(list(term.values()))} | -- |", ""]
    for name in THRESHOLDS:
        md.append(f"Nominal (no mismatch) threshold `{name}`: {span([n and n[name] for n in noms], mv)} mV peak.")
    unseen = [p for p in pts if pulse[p] and not pulse[p]["seen"]]
    md += ["", f"Points where some link-pulse case produced no comparator hit at all: {len(unseen)}"
           + (f" ({', '.join(unseen)})." if unseen else "."), "",
           "## What was simulated", "",
           f"- DUT: `design/netlist/eth_sig_det.spice` (sha256 `{sha(c.DUT)}`), RTL `rtl/eth_signal_detect.v` (sha256 `{sha(c.RTL)}`), "
           "64-cycle windows at 50 MHz, 16 windows to assert and 16 to release.",
           f"- **Ideal placeholders** for the bias generator (issue #65): every current source in the DUT (four followers 100 uA each, two comparators 2 x 100 uA each) "
           f"and the threshold levels AVDD - {c.VTH_ON * 1000:.0f} mV (assert) and AVDD - {c.VTH_OFF * 1000:.0f} mV (release). Their error is not in any number here.",
           "- Passive corners are not run: the detector and its load hold no on-chip resistor or MIM capacitor, and the threshold is not a resistor ratio "
           "(the levels are ideal), so M45 is the whole matrix and no ratio-mismatch envelope applies. An on-chip reference would reopen both.",
           "- Sense point: the RX pins.",
           thread_description(),
           "- The pin waveforms come from the section 4 launch, channel and magnetics at nominal values with 100 fF per pin standing in for the DUT's gates "
           "(linear, no PVT dependence). " + line_description(line_inputs),
           f"- The direct-pin IDLE cases set the differential pin voltage with an ideal source across the 49.9 ohm pair (spec section 4.4, direct-pin stimulus), {c.pat.EDGE_NS:g} ns edges.",
           f"- Assert time runs from the first valid IDLE at the pins ({'pending' if t0 is None else f'{t0:.0f} ns'} for 100 m, {c.pat.T0_NS:g} ns direct) to sd, "
           f"release from the step at {c.STEP_NS / 1000:g} us. Each is the worst of {len(OFFSETS)} stimulus positions against the RTL's window boundaries. "
           "The RTL's sd selects which comparator pair (assert or release threshold) it sees; both were simulated side by side.",
           f"- Where sd has to assert, hits narrower than {MIN_HIT_NS:g} ns are dropped; rejection cases replay every hit.",
           "- Link pulses: 100 ns, 10 ns edges, no TP-PMD overshoot template. The analog run holds three pulses 62.5 us apart; NLP trains (3 pulses, 8 ms apart) and "
           "FLP bursts (33 pulses, 62.5 us apart) are composed in the replay from the union of the three responses. This rests on the detector holding no analog state across 62.5 us.",
           f"- 0.18 Vpp: the analog run holds one {c.NEG_STOP_NS / 1000:g} us window (a whole level period of scrambled IDLE); the replay repeats its hit stream to 2 ms. "
           "It is not a 2 ms transient.",
           "- Mismatch: `sw_stat_mismatch=1`, `sw_stat_global=0`, `set rndseed=k` then `reset` for draw k at every point, DC sweeps of the differential pin voltage "
           "in 2 mV steps, both polarities and both select states. Static thresholds: the dynamic effect of short pulses is in the transient cases only, without mismatch.",
           "- Not covered: noise, extraction, magnetics and termination tolerances, imbalance or common-mode interference on the pins, the far-end launch at 1.05 V through 100 m.",
           "- 10BASE-T Manchester data longer than the assert time will assert sd; row 18 asks only for link pulses to be ignored.", "",
           "## Per point", "",
           "Times in us, thresholds in mV differential peak.", "",
           "| Point | assert 100 m | assert 0.50 Vpp | release | max hit gap 100 m, ns | nominal on +/- | nominal off +/- | 3 sigma low | 3 sigma high | pulses | 0.18 Vpp / control | terminals |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in pts:
        i, s, n, q, m = idle[p], step[p], neg[p], pulse[p], mc[p]
        nom = m["nominal"]
        verdict = lambda r: "pending" if r is None else "pass" if r["pass"] else "FAIL"  # noqa: E731
        md.append(f"| {p} | {us(i and i['assert_ns'])} | {us(s and s['assert_ns'])} | {us(s and s['release_ns'])} | "
                  f"{'pending' if i is None else f'{i['max_gap_ns']:.0f}'} | "
                  f"{'pending' if nom is None else mv(nom['on_p']) + ' / ' + mv(nom['on_n'])} | "
                  f"{'pending' if nom is None else mv(nom['off_p']) + ' / ' + mv(nom['off_n'])} | "
                  f"{mv(m['mc'] and m['mc']['lo3'])} | {mv(m['mc'] and m['mc']['hi3'])} | {verdict(q)} | {verdict(n)} | "
                  f"{verdict(term[p]) if p in term else '--'} |")
    ran_term = [t for t in term.values() if t]
    if ran_term:
        md += ["", "## Terminal voltages at the highest input level", "",
               "Signed extrema over the 3.63 V points run; pins at 2.23 to 5.03 V. `mfp`/`mfn` are the 6 V pin followers, `x*` the 3.3 V comparator inputs they drive.", "",
               "| device.terminal | min, V | max, V |", "|---|---|---|"]
        md += [f"| {k} | {min(t['extrema'][k][0] for t in ran_term):.2f} | {max(t['extrema'][k][1] for t in ran_term):.2f} |"
               for k in ran_term[0]["extrema"]]
    for p in pts:
        if pulse[p] is None and mc[p]["mc"] is None:
            continue
        md += ["", f"## Detail at {p}", ""]
        if mc[p]["mc"]:
            md += [f"Mismatch, {mc[p]['mc']['draws']} draws ({mc[p]['mc']['unmeasured']} unmeasured), mV differential peak:", "",
                   "| threshold | mean | sd | min | max | mean - 3 sd | mean + 3 sd | skew | excess kurtosis |", "|---|---|---|---|---|---|---|---|---|"]
            md += [f"| {k} | " + " | ".join(f"{v[f] * 1000:.1f}" for f in ("mean", "sd", "min", "max", "lo3", "hi3"))
                   + f" | {v['skew']:.2f} | {v['excess_kurtosis']:.2f} |" for k, v in mc[p]["mc"]["stats"].items()]
        if pulse[p]:
            md += ["", "Link pulses, each a separate case:", "", "| case | comparator hits per pulse | span of one pulse's hits, ns | sd asserted |", "|---|---|---|---|"]
            md += [f"| {k} | {v['hits_per_pulse']} | {v['hit_span_ns']:.0f} | {'YES' if v['asserted'] else 'no'} |" for k, v in pulse[p]["cases"].items()]
        if len([q for q in pts if pulse[q] or mc[q]["mc"]]) > 3:
            md += ["", "Further points are in the JSON beside this file."]
            break
    env = sources()
    md += ["", "## Provenance", ""] + provenance_lines(env)
    md += ["", "## Runs", ""]
    for where, how in (("fleet", "batch fleet"), ("local", "dispatch host, one unit at a time")):
        # History: every result on disk, graded or not.
        done = sorted(f"{d.parent.name}" for g in ("line", "mc", "pins", "dut") for d in (c.BUILD / where / g).rglob("unit.json"))
        md.append(f"- Units with a result from the {how}, graded or not: {len(done)}{' (' + ', '.join(done) + ')' if 0 < len(done) <= 16 else ''}.")
    for group in ("line", "mc", "pins", "dut"):
        jobs = fleet_jobs(group)
        md.append(f"- `{group}`: batch job ids in the submission transcript (including failed attempts): {', '.join(jobs) if jobs else 'none'}.")
    md.append("")

    c.RECORDS.mkdir(exist_ok=True)
    base = c.RECORDS / f"{stamp}-{commit}"
    base.with_suffix(".md").write_text("\n".join(md))
    base.with_suffix(".json").write_text(json.dumps(
        {"issue": 67, "status": "schematic-level interim evidence; no spec row scored", "dut_sha256": sha(c.DUT),
         "rtl_sha256": sha(c.RTL), "note": note, "line_inputs": line_inputs, "idle100": idle, "step": step,
         "negative": neg, "pulse": pulse, "threshold": mc, "terminals": term, "environment": env}, indent=1) + "\n")
    print("\n".join(md[:30]))
    print(base.with_suffix(".md"))
    return 0
