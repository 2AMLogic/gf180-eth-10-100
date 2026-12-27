"""The line waveforms by frequency response (issue #67).

The section 4.4 launch, channel and magnetics are linear, so the pin voltage
is the launch waveform through the netlist's transfer function: one ``.ac``
run of the ``line`` deck (seconds) and an FFT, against a transient of the
100 m ladder that costs about a minute of one core per 0.3 us on a loaded
host. ``campaign.py linear`` writes idle100's pin.txt this way. It first
reproduces the pulse_direct transient by the same route and refuses to go on
if the two differ by more than CHECK_TOL_V, then reports the difference from
the pulse_100m transient.
"""

from __future__ import annotations

import cmath
import json
import re
import subprocess

import campaign as c

#: 1 ns samples; 65.5 us holds the 26 us run and the transformer's droop tail.
N, DT_NS = 1 << 16, 1.0
#: 1 % of the 2.8 V pulse. Set after seeing 19.5 mV on the direct pulse: the
#: 1 ns gear transient itself is that far out (11.1 and 9.7 mV at 0.25 and
#: 0.05 ns maximum steps). Empirical and provisional: fitted to that one
#: observation, so it will not catch a new drift of the same size.
CHECK_TOL_V = 0.028


def fft(x: list[complex], sign: int = -1) -> list[complex]:
    n = len(x)
    if n == 1:
        return x
    even, odd = fft(x[0::2], sign), fft(x[1::2], sign)
    tw = [cmath.exp(sign * 2j * cmath.pi * k / n) * odd[k] for k in range(n // 2)]
    return [e + t for e, t in zip(even, tw)] + [e - t for e, t in zip(even, tw)]


def transfer(deck: str, work) -> list[complex]:
    """H(k / (N DT)) for k = 0 .. N/2 from the source to v(rxp) - v(rxn)."""
    deck = re.sub(r"Vin in 0 PWL\([^)]*\)", "Vin in 0 DC 0 AC 1", deck, flags=re.S)
    f1 = 1e9 / (N * DT_NS)
    control = (f".control\nset wr_singlescale\nset numdgt=8\nac lin {N // 2} {f1:.10g} {f1 * (N // 2):.10g}\n"
               "let vd = v(rxp)-v(rxn)\nwrdata h.txt vd\necho DONE\n.endc\n.end\n")
    (work / "h.txt").unlink(missing_ok=True)
    (work / "ac.spice").write_text(deck.split(".options", 1)[0] + control)
    subprocess.run(["ngspice", "-b", "ac.spice"], cwd=work, check=True, capture_output=True)
    rows = [ln.split() for ln in (work / "h.txt").read_text().splitlines()]
    assert len(rows) == N // 2
    # The transformer passes no DC.
    return [0j] + [complex(float(r[1]), float(r[2])) for r in rows]


def respond(h: list[complex], pwl: list[tuple[float, float]], stop_ns: float) -> list[float]:
    x, j = [], 0
    for i in range(N):
        t = i * DT_NS
        while j + 1 < len(pwl) and pwl[j + 1][0] <= t:
            j += 1
        if j + 1 == len(pwl) or t <= pwl[0][0]:
            x.append(pwl[j][1])
        else:
            (ta, va), (tb, vb) = pwl[j], pwl[j + 1]
            x.append(va + (vb - va) * (t - ta) / (tb - ta))
    spectrum = fft([complex(v) for v in x])
    half = [spectrum[k] * h[k] for k in range(N // 2 + 1)]
    full = half + [v.conjugate() for v in half[N // 2 - 1:0:-1]]
    return [v.real / N for v in fft(full, 1)][:int(stop_ns / DT_NS) + 1]


def difference(h: list[complex], uid: str, stop_ns: float) -> tuple[float, float, str]:
    """Worst difference and transient peak, V, of one line pulse by the two
    routes, and the digest of the transient compared: the manifest names that
    one, not whatever a later lookup would select."""
    got = respond(h, c.line_stimuli()[uid][0], stop_ns)
    points, info = c.line_input(uid)
    want = [(t, v) for t, v in points if t <= stop_ns]
    return max(abs(v - got[round(t / DT_NS)]) for t, v in want), max(abs(v) for _, v in want), info["sha256"]


def run() -> None:
    stimuli = c.line_stimuli()
    decks = c.line_decks()
    work = c.BUILD / "linear"
    work.mkdir(parents=True, exist_ok=True)
    # Written last: a run that stops part way leaves nothing line_input accepts.
    manifest = work / "manifest.json"
    manifest.unlink(missing_ok=True)
    inputs = c.linear_inputs()
    for name in c.MODELS:
        (work / name).write_text((c.SIM / "models" / name).read_text())
    # The pipeline check: with no channel the transient has no dispersion to
    # accumulate, so the two routes must agree.
    direct, peak, direct_sha = difference(transfer(decks["pulse_direct"][0], work), "pulse_direct", 8000.0)
    print(f"pulse_direct: transient peak {peak:.4f} V, worst difference {direct * 1000:.2f} mV")
    if direct > CHECK_TOL_V:
        raise SystemExit("the frequency-response route does not reproduce the direct transient")
    h = transfer(decks["pulse_100m"][0], work)
    ladder, peak100, ladder_sha = difference(h, "pulse_100m", c.PULSE_LINE_STOP_NS)
    print(f"pulse_100m: transient peak {peak100:.4f} V, worst difference {ladder * 1000:.2f} mV")
    wave = respond(h, stimuli["idle100"][0], c.IDLE100_STOP_NS)
    (work / "pin.txt").write_text("".join(f"{i * DT_NS * 1e-9:.9e} {v:.6e}\n" for i, v in enumerate(wave)))
    manifest.write_text(json.dumps({
        "inputs": inputs, "pin_sha256": c.sha(work / "pin.txt"),
        "pulse_check": [f"{direct * 1000:.2f}", f"{peak:.4f}", f"{ladder * 1000:.0f}", f"{peak100:.4f}"],
        "pulse_reference_sha256": {"pulse_direct": direct_sha, "pulse_100m": ladder_sha},
    }, indent=2) + "\n")
