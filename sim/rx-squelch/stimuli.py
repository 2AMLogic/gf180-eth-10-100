"""Direct-pin stimuli and measurement levels for the 10BASE-T squelch bench
(spec row 19, section 4.4), shared by the deck generator and the grader.

Stimulus levels are differential peak volts, v(rxp) - v(rxn), applied at the RX pins
with the channel and magnetics bypassed. Edge times are 0-100 % of a linear
ramp centred on the nominal transition, so EDGE_SLOW (31.25 ns) is the 25 ns
10-90 % limit of spec row 15.
"""

from __future__ import annotations

# Half the minimum AVDD (2.97 V). Read every DC transfer curve at the same output voltage.
MC_OUTPUT_CROSSING_V = 1.485

EDGE_SHARP, EDGE_FAST, EDGE_SLOW = 1.0, 5.0, 31.25
HALF_BIT_NS = 50.0
#: Where every frame or first pulse starts, ns.
START_NS = 500.0
TSTOP_NS = 11600.0

#: 64 preamble/SFD bits as rtl/eth_10baset.v sends them: 62 alternating from 1, then 1 1.
PREAMBLE = [1 if (i % 2 == 0 or i >= 62) else 0 for i in range(64)]
PAYLOAD = [(0xF00FA53C >> (31 - i)) & 1 for i in range(32)]
#: Start-of-idle: the line stays high this long after the last bit.
TP_IDL_NS = 250.0

#: (name, kind, amplitude V, edge ns, sign). Instance k of the deck is CASES[k].
CASES = [
    ("sub300_pos", "sub", 0.300, EDGE_FAST, 1),
    ("sub300_neg", "sub", 0.300, EDGE_FAST, -1),
    ("data585_pos", "data", 0.585, EDGE_FAST, 1),
    ("data585_neg", "data", 0.585, EDGE_FAST, -1),
    ("data585_pos_slow", "data", 0.585, EDGE_SLOW, 1),
    ("data585_neg_slow", "data", 0.585, EDGE_SLOW, -1),
    ("data2800_pos", "data", 2.800, EDGE_FAST, 1),
    ("data2800_neg", "data", 2.800, EDGE_FAST, -1),
    ("noise25", "noise", 0.585, None, None),
    ("nlp", "nlp", None, None, 1),
    ("control_nosquelch", "control", 0.300, EDGE_FAST, 1),
]
#: Isolated noise pulses: (sign, edge ns), 25 ns wide at half amplitude.
NOISE = [(1, EDGE_SHARP), (-1, EDGE_SHARP), (1, EDGE_FAST), (-1, EDGE_FAST)]
NOISE_WIDTH_NS = 25.0
#: Normal link pulses: (amplitude V, edge ns), 100 ns wide at half amplitude.
NLP = [(0.585, EDGE_FAST), (2.800, EDGE_FAST), (0.585, EDGE_SLOW), (2.800, EDGE_SLOW)]
NLP_WIDTH_NS = 100.0
PULSE_SPACING_NS = 2500.0


def frame_levels() -> list[int]:
    """The line level (+1 / -1) of every half bit in IEEE 802.3 order."""
    out = []
    for bit in PREAMBLE + PAYLOAD:
        out += [-1, 1] if bit else [1, -1]
    return out


def _steps(steps: list[tuple[float, float, float]]) -> list[tuple[float, float]]:
    """PWL points from ``(transition time, new level, edge)`` steps off a 0 V line."""
    points = [(0.0, 0.0)]
    level = 0.0
    for t, new, edge in steps:
        if new == level:
            continue
        points += [(t - edge / 2, level), (t + edge / 2, new)]
        level = new
    return points


def waveform(name: str) -> list[tuple[float, float]]:
    """The differential PWL of one case, ``(ns, V)``."""
    _, kind, amp, edge, sign = next(c for c in CASES if c[0] == name)
    steps: list[tuple[float, float, float]] = []
    if kind in ("sub", "data", "control"):
        levels = frame_levels()
        for i, level in enumerate(levels):
            steps.append((START_NS + i * HALF_BIT_NS, sign * amp * level, edge))
        end = START_NS + len(levels) * HALF_BIT_NS
        steps.append((end, sign * amp, edge))
        steps.append((end + TP_IDL_NS, 0.0, edge))
    else:
        pulses = [(s * amp, e, NOISE_WIDTH_NS) for s, e in NOISE] if kind == "noise" else [
            (a, e, NLP_WIDTH_NS) for a, e in NLP]
        for i, (a, e, width) in enumerate(pulses):
            t = START_NS + i * PULSE_SPACING_NS
            steps += [(t, a, e), (t + width, 0.0, e)]
    return _steps(steps)
