"""Grade one transient unit of the squelch bench: the comparator outputs of
code.txt replayed through the RTL (squelch_tb.v) at all ten clock phases."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import stimuli as st

HERE = Path(__file__).resolve().parent
RTL = HERE.parent.parent / "rtl"
N = len(st.CASES)
PHASES = range(10)
CLK_NS = 10
#: Search range for the data output's constant latency, ns.
LATENCY_NS = range(300, 701)
#: eth_10baset's link pulse detect window, ns.
NLP_WINDOW_NS = (50, 200)


#: The replay's Verilog, in compile order: the bench, the qualifier, the receiver.
SOURCES = (HERE / "squelch_tb.v", RTL / "eth_10baset_squelch.v", RTL / "eth_10baset.v")


def build(directory: Path) -> Path:
    out = directory / "squelch_tb.vvp"
    subprocess.run(["iverilog", "-g2012", "-o", str(out), *map(str, SOURCES)], check=True)
    return out


def load_codes(path: Path) -> list[int]:
    codes = []
    for i, line in enumerate(path.read_text().split("\n")):
        fields = line.split()
        if not fields:
            continue
        t_ns = float(fields[0]) * 1e9
        if abs(t_ns - i) > 0.01:
            raise ValueError(f"{path}: row {i} is at {t_ns} ns, not on the 1 ns grid")
        value = float(fields[1])
        if abs(value - round(value)) > 0.01:
            raise ValueError(f"{path}: row {i} holds a non-integer code {value}")
        codes.append(round(value))
    if len(codes) != int(st.TSTOP_NS) + 1:
        raise ValueError(f"{path}: {len(codes)} rows, expected {int(st.TSTOP_NS) + 1}")
    return codes


def pulses(codes: list[int], inst: int, bit: int) -> list[tuple[int, int]]:
    """``(rise ns, width ns)`` of every high of one raw comparator output."""
    out, start = [], None
    for t, code in enumerate(codes):
        high = (code >> (3 * inst + bit)) & 1
        if high and start is None:
            start = t
        elif not high and start is not None:
            out.append((start, t - start))
            start = None
    if start is not None:
        out.append((start, len(codes) - start))
    return out


def replay(vvp: Path, codes: list[int], directory: Path) -> dict:
    samples = directory / "samples.mem"
    samples.write_text("".join(f"{c:0{3 * N}b}\n" for c in codes))
    done = subprocess.run(["vvp", "-n", str(vvp), f"+samples={samples}"], capture_output=True, text=True, check=True)
    runs = {(p, k): {"S": [], "B": [], "E": [], "X": []} for p in PHASES for k in range(N)}
    for line in done.stdout.splitlines():
        kind, *rest = line.split()
        if kind not in ("S", "B", "E", "X"):
            continue
        phase, inst, cycle = (int(x) for x in rest[:3])
        runs[(phase, inst)][kind].append((phase + CLK_NS * cycle, *rest[3:]))
    return runs


def series(events: list, index: int) -> list[tuple[int, int]]:
    """``(start ns, end ns)`` of every high of output ``index`` (0 carrier, 1 link, 2 data)."""
    out, start = [], None
    for event in events:
        t, high = event[0], event[1 + index] == "1"
        if high and start is None:
            start = t
        elif not high and start is not None:
            out.append((start, t))
            start = None
    if start is not None:
        out.append((start, int(st.TSTOP_NS)))
    return out


def data_mismatches(highs: list[tuple[int, int]], sign: int) -> tuple[int, int]:
    """Fewest half bits whose mid-point level differs from the launched one,
    over one constant latency; returns ``(mismatches, latency ns)``.

    The mid-point of half bit ``i`` sampled at latency ``l`` falls in an
    interval ``(a, b)`` of ``highs`` exactly when ``l`` is in
    ``[a - t_i, b - t_i)``, so the highs at every latency are a sweep of
    those ranges (a difference count per wanted level) instead of one
    lookup per sample."""
    want = [int(level * sign > 0) for level in st.frame_levels()]
    spans: list[list[int]] = []
    for a, b in sorted(highs):
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    lo, hi = LATENCY_NS[0], LATENCY_NS[-1] + 1
    diff = [[0] * (hi - lo + 1) for _ in range(2)]
    for i, w in enumerate(want):
        t = st.START_NS + i * st.HALF_BIT_NS + st.HALF_BIT_NS / 2
        for a, b in spans:
            start, end = max(a - t, lo), min(b - t, hi)
            if start < end:
                diff[w][int(start) - lo] += 1
                diff[w][int(end) - lo] -= 1
    ones, seen = sum(want), [0, 0]
    wrong = []
    for k in range(hi - lo):
        for level in range(2):
            seen[level] += diff[level][k]
        wrong.append(ones - seen[1] + seen[0])
    fewest = min(wrong)
    latencies = [lo + k for k, n in enumerate(wrong) if n == fewest]
    return fewest, latencies[len(latencies) // 2]


def grade_case(inst: int, codes: list[int], runs: dict) -> dict:
    name, kind, amp, edge, sign = st.CASES[inst]
    raw_pos, raw_neg = pulses(codes, inst, 0), pulses(codes, inst, 1)
    out: dict = {"case": name, "kind": kind, "raw_pos_pulses": len(raw_pos), "raw_neg_pulses": len(raw_neg),
                 "raw_max_width_ns": max((w for _, w in raw_pos + raw_neg), default=0)}
    failures: list[str] = []
    stats = {"carrier_phases": 0, "link_phases": 0, "data_phases": 0, "worst_mismatch": 0,
             "carrier_on_ns_max": None, "link_width_ns": [], "data_width_ns": [], "link_counts": set()}
    for phase in PHASES:
        run = runs[(phase, inst)]
        carrier, link, data = (series(run["S"], i) for i in range(3))
        stats["carrier_phases"] += bool(carrier)
        stats["link_phases"] += bool(link)
        stats["data_phases"] += bool(data)
        if kind in ("sub", "noise", "control"):
            for label, highs in (("carrier", carrier), ("link pulse", link), ("data", data)):
                if highs:
                    failures.append(f"phase {phase}: {label} active {len(highs)} time(s)")
            if run["B"]:
                failures.append(f"phase {phase}: eth_10baset delivered bits")
        elif kind == "data":
            end = st.START_NS + len(st.frame_levels()) * st.HALF_BIT_NS
            wrong, latency = data_mismatches(data, sign)
            stats["worst_mismatch"] = max(stats["worst_mismatch"], wrong)
            stats.setdefault("latency_ns", []).append(latency)
            if wrong:
                failures.append(f"phase {phase}: {wrong} of {len(st.frame_levels())} half bits wrong on rx_data")
            if len(carrier) != 1 or carrier[0][1] < end:
                failures.append(f"phase {phase}: carrier not one interval covering the frame: {carrier}")
            else:
                on = carrier[0][0] - st.START_NS
                stats["carrier_on_ns_max"] = max(on, stats["carrier_on_ns_max"] or 0)
                stats.setdefault("carrier_off_after_ns", []).append(carrier[0][1] - end)
            if sign > 0:
                bits = [int(b) for _, b in run["B"]]
                if bits != st.PAYLOAD or len(run["E"]) != 1 or run["X"]:
                    failures.append(f"phase {phase}: eth_10baset got {len(bits)} bits "
                                    f"({sum(a != b for a, b in zip(bits, st.PAYLOAD))} differ), "
                                    f"{len(run['E'])} eop, {len(run['X'])} error")
        elif kind == "nlp":
            if carrier:
                failures.append(f"phase {phase}: carrier on link pulses")
            for i in range(len(st.NLP)):
                t0 = st.START_NS + i * st.PULSE_SPACING_NS
                for key, highs in (("link_width_ns", link), ("data_width_ns", data)):
                    here = [(a, b) for a, b in highs if t0 <= a < t0 + st.PULSE_SPACING_NS]
                    stats["link_counts"].add(len(here))
                    if len(here) != 1:
                        failures.append(f"phase {phase}: pulse {i}: {len(here)} {key.split('_')[0]} pulses")
                    for a, b in here:
                        stats[key].append(b - a)
                        if not NLP_WINDOW_NS[0] <= b - a <= NLP_WINDOW_NS[1]:
                            failures.append(f"phase {phase}: pulse {i}: {key} = {b - a}")
            if len(link) != len(st.NLP) or len(data) != len(st.NLP):
                failures.append(f"phase {phase}: {len(link)} link and {len(data)} data highs for {len(st.NLP)} pulses")
    for key in ("link_width_ns", "data_width_ns", "latency_ns", "carrier_off_after_ns"):
        values = stats.get(key)
        stats[key] = [min(values), max(values)] if values else None
    stats["link_counts"] = sorted(stats["link_counts"])
    out.update(stats)
    out["failures"] = failures
    out["pass"] = not failures
    return out


def grade(code_path: Path, vvp: Path) -> list[dict]:
    codes = load_codes(code_path)
    with tempfile.TemporaryDirectory() as tmp:
        runs = replay(vvp, codes, Path(tmp))
    return [grade_case(k, codes, runs) for k in range(N)]
