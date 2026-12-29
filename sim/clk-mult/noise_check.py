#!/usr/bin/env python3
"""Check that the jitter bench's noise sources inject the density asked of them.

  python3 sim/clk-mult/noise_check.py [--record]

For each MOS lock point the exact source lines of the jitter deck
(``gen_tb.noise_sources``) drive four resistively loaded ports, no transistor
in the circuit, and the spectrum of the port voltages is estimated by averaged
periodograms at three frequencies: near 0.6 to 1.2 MHz (flicker dominated),
10 MHz and 98 MHz (thermal dominated). Each is compared with the requested
thermal density plus the flicker power law. One small run per point, on this
host. ``--record`` writes an append-only record under sim/clk-mult-jitter.
"""

from __future__ import annotations

import cmath
import datetime as dt
import math
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM))

from harness import report, runner  # noqa: E402


def _module(name: str, path: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen_tb = _module("clk_mult_gen_tb_check", HERE / "gen_tb.py")

N = 2 ** 18                 # 100 ps samples per port: 26.2 us
SEED = gen_tb.JIT_SEED
#: (periodogram length, bins): the estimate is the mean over segments, ports and bins.
BANDS = ((16384, (1, 2)), (1024, (1,)), (1024, (10,)))


def port_samples(ref: str, directory: Path) -> list[list[float]]:
    """Each port's injected current, one sample per NT hold (mid-hold)."""
    sources = gen_tb.noise_sources(gen_tb.white_sigma(gen_tb.S_TH_LOCK[ref]),
                                   gen_tb.flicker_weights(*gen_tb.S_FL_LOCK[ref]))
    deck = directory / "noise.spice"
    deck.write_text("\n".join([
        "* jitter noise sources into four ports of 1 ohm a side",
        *[f"R{k} ph{k} 0 1" for k in range(8)], *sources, f".options seed={SEED}",
        ".control", f"tran 50p {(N + 2) * gen_tb.JIT_NT} 0 50p", "linearize", "set wr_singlescale",
        "set numdgt=8", "wrdata samples " + " ".join(f"v(ph{k},ph{k + 4})" for k in range(4)),
        ".endc", ".end"]) + "\n")
    done = subprocess.run([runner.NGSPICE, "-b", str(deck)], cwd=directory, capture_output=True,
                          text=True, check=False)
    if done.returncode or not (directory / "samples").is_file():
        raise SystemExit(done.stdout[-3000:] + done.stderr[-3000:])
    lines = (directory / "samples").read_text().splitlines()
    # a differential drive sees the two 1 ohm loads in series
    rows = [[float(x) / 2 for x in line.split()[1:]] for line in lines[3:3 + 2 * N:2]]
    if len(rows) != N:
        raise SystemExit(f"short capture: {len(rows)} of {N} samples")
    return [list(channel) for channel in zip(*rows)]


def estimate(channels: list[list[float]], length: int, bins: tuple) -> float:
    """One-sided density in A^2/Hz, averaged over segments, ports and ``bins``."""
    found = []
    for k in bins:
        twiddles = [cmath.exp(-2j * math.pi * k * i / length) for i in range(length)]
        for channel in channels:
            for start in range(0, len(channel), length):
                c = sum(v * w for v, w in zip(channel[start:start + length], twiddles))
                found.append(2 * gen_tb.JIT_NT / length * abs(c) ** 2)
    return sum(found) / len(found)


def requested(ref: str, length: int, bins: tuple) -> float:
    """Thermal plus the flicker power law, with the sample-and-hold droop."""
    s_1m, s_100m = gen_tb.S_FL_LOCK[ref]
    alpha = gen_tb.flicker_alpha(s_1m, s_100m)
    values = []
    for k in bins:
        f = k / (length * gen_tb.JIT_NT)
        x = math.pi * f * gen_tb.JIT_NT
        values.append((gen_tb.S_TH_LOCK[ref] + s_1m * (f / 1e6) ** -alpha) * (math.sin(x) / x) ** 2)
    return sum(values) / len(values)


def check(ref: str) -> list[tuple[float, float, float]]:
    """``(frequency, requested, measured)`` per band."""
    with tempfile.TemporaryDirectory() as tmp:
        channels = port_samples(ref, Path(tmp))
    return [(sum(bins) / len(bins) / (length * gen_tb.JIT_NT), requested(ref, length, bins),
             estimate(channels, length, bins)) for length, bins in BANDS]


def main(argv: list[str]) -> int:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SIM.parent, text=True).strip()
    identifier = report.format_record_id(head[:7], dt.datetime.now(dt.timezone.utc)) + "-injection"
    lines = [f"# {identifier} -- injected noise density against the requested one", "",
             "**Status**: {status}", "**Experiment**: clk-mult-jitter (source check)",
             "**Claim**: None.", "",
             f"- `python3 sim/clk-mult/noise_check.py`, {runner.ngspice_version().split(' :')[0]}, seed {SEED}, "
             f"revision `{head}`, one local run per point. No device models are involved.",
             f"- Requested: the densities of noise record `{gen_tb.NOISE_RECORD}` as gen_tb.py holds them, "
             "thermal plus `S_fl(1 MHz) (f/1 MHz)^-alpha`, times the 100 ps sample-and-hold's sinc^2.",
             f"- Measured: averaged periodograms of {N} samples on each of four ports. The statistical "
             "standard error is about 9 % in the lowest band and 3 % in the others; pass is within 20 %.", "",
             "| point | frequency (MHz) | requested (A^2/Hz) | measured (A^2/Hz) | measured / requested |",
             "|---|---|---|---|---|"]
    ok = True
    for _, _, _, ref, _ in gen_tb.LOCK_POINTS[:4]:
        for f, want, got in check(ref):
            ok &= abs(got / want - 1) < 0.2
            lines.append(f"| {ref} | {f / 1e6:.3g} | {want:.4g} | {got:.4g} | {got / want:.3f} |")
    text = "\n".join(lines).replace("{status}", "pass" if ok else "fail") + "\n"
    print(text)
    if "--record" in argv:
        records = SIM / "clk-mult-jitter" / "records"
        with (records / f"{identifier}.md").open("x") as out:
            out.write(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
