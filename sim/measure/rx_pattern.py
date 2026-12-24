"""Stimulus patterns of the receive front end benches (issue #55): the line
levels a deck launches, built on the golden line-coding model, and the
trapezoidal source that launches them.

Both the bench generator (``sim/rx-front-end/gen_benches.py``) and the
grader (``sim/measure/rx_eye.py``) call :func:`scrambled_mlt3`, so the
sequence a deck launches and the sequence its slicer outputs are compared
against come from one definition.

* **Scrambled IDLE into MLT-3.** ``n_bits`` /I/ bits leave the 11-bit
  side-stream scrambler from its reset state (all ones), NRZI from level 0
  and MLT-3 from state 0 (``verification/pcs_line_model.py``). The scrambler
  period is 2047 bits, but one period of scrambled IDLE holds 1023 ones, so
  the NRZI level toggles and the MLT-3 state advances by three every period:
  the *levels* repeat only after 8188 bits. A deck that scores one 2047-bit
  period therefore launches the pattern twice and scores the second one.
* **Edges.** Every level change is a linear ramp of ``EDGE_NS`` centred on
  the UI boundary, 5 ns for the 8 ns UI (4.0 ns from 10 % to 90 % of the
  step; spec section 4.4 asks for 3-5 ns MLT-3 edges).
* **10BASE-TX Manchester.** Bit 1 is + then -, bit 0 is - then + (either
  sense), 50 ns half-bits, 10 ns linear edges (row 15's bound is 25 ns).
"""

from __future__ import annotations

import sys
from pathlib import Path

VERIFICATION = Path(__file__).resolve().parents[2] / "verification"
if str(VERIFICATION) not in sys.path:
    sys.path.insert(0, str(VERIFICATION))

import pcs_line_model as line  # noqa: E402

#: 100BASE-TX unit interval and launch edge, in ns (spec sections 2.4 and 4.4).
UI_NS = 8.0
EDGE_NS = 5.0
#: One period of the 11-bit scrambler, in bits.
SCRAMBLER_PERIOD = 2047
#: The scored window is one scrambler period; the deck launches the pattern
#: twice and scores the second copy, so the first is the settling time.
SCORED_BITS = SCRAMBLER_PERIOD
LAUNCHED_BITS = 2 * SCRAMBLER_PERIOD
#: The first UI starts here: 16 ns of silence after t = 0.
T0_NS = 16.0
#: 10BASE-TX: one data bit and the launch edge, in ns; the pattern bytes.
BIT10_NS = 100.0
EDGE10_NS = 10.0
MANCHESTER_BYTES = (0xFF, 0x00, 0x55, 0x01)
T0_10_NS = 100.0


def scrambled_mlt3(n_bits: int) -> list[int]:
    """Pin-convention line levels (+1, 0, -1) of ``n_bits`` of /I/ groups from
    the reset state: scramble, then MLT-3 on the scrambled bits (an NRZI
    level change is a scrambled 1), each started at its reset."""
    scrambled, _ = line.scramble([1] * n_bits, line.SCRAMBLER_RESET_STATE)
    levels, _ = line.mlt3_encode(scrambled, line.MLT3_RESET_STATE)
    return levels


def manchester_levels(repeats: int) -> list[int]:
    """Half-bit levels of the Manchester pattern, ``repeats`` times through
    ``MANCHESTER_BYTES``, MSB first: bit 1 is +1 then -1, bit 0 is -1 then +1."""
    levels: list[int] = []
    for _ in range(repeats):
        for byte in MANCHESTER_BYTES:
            for k in range(7, -1, -1):
                bit = (byte >> k) & 1
                levels += [1 if bit else -1, -1 if bit else 1]
    return levels


def trapezoid(levels: list[int], ui_ns: float, edge_ns: float, t0_ns: float) -> list[tuple[float, int]]:
    """``(time in ns, level)`` breakpoints: the source sits at 0 until the
    first UI, then every change of level is a linear ramp of ``edge_ns``
    centred on the UI boundary. The last point holds the final level."""
    points: list[tuple[float, int]] = [(0.0, 0)]
    previous = 0
    end = t0_ns
    for k, level in enumerate(levels):
        start = t0_ns + k * ui_ns
        end = start + ui_ns
        if level != previous:
            points.append((start - edge_ns / 2, previous))
            points.append((start + edge_ns / 2, level))
            previous = level
    points.append((end + 2 * ui_ns, previous))
    return points


def ui_time(k: int, t0_ns: float = T0_NS, ui_ns: float = UI_NS) -> float:
    """Start time, in ns, of UI ``k`` at the launch plane."""
    return t0_ns + k * ui_ns


def pattern_window(latency_ns: float = 0.0, margin_ns: float = 24.0, n_bits: int = LAUNCHED_BITS,
                   t0_ns: float = T0_NS, ui_ns: float = UI_NS) -> tuple[float, float]:
    """``(tstart, tstop)`` in ns of the transient: the simulator keeps output
    from ``margin_ns`` before the scored copy opens at the pins (the launch
    time plus the channel's ``latency_ns``) until two UIs after the launched
    pattern ends there. Everything before ``tstart`` is still simulated; it
    is the settling time."""
    opened = t0_ns + (n_bits - SCORED_BITS) * ui_ns
    return opened - margin_ns + latency_ns, t0_ns + n_bits * ui_ns + 2 * ui_ns + latency_ns


def pwl(name: str, nodes: str, points: list[tuple[float, int]], amplitude: str, per_line: int = 6) -> list[str]:
    """A PWL voltage source across ``nodes`` whose levels are ``amplitude``
    (a parameter name) times the pattern's +1 / -1, as netlist lines with
    ``+`` continuations."""

    def value(level: int) -> str:
        return "0" if level == 0 else f"{{{amplitude}}}" if level > 0 else f"{{-1*{amplitude}}}"

    tokens: list[str] = []
    for t, level in points:
        tokens += [f"{t:g}n", value(level)]
    chunks = [" ".join(tokens[i:i + 2 * per_line]) for i in range(0, len(tokens), 2 * per_line)]
    return [f"{name} {nodes} PWL({chunks[0]}"] + [f"+ {chunk}" for chunk in chunks[1:]] + ["+)"]


__all__ = ["UI_NS", "EDGE_NS", "SCRAMBLER_PERIOD", "SCORED_BITS", "LAUNCHED_BITS", "T0_NS", "BIT10_NS",
           "EDGE10_NS", "MANCHESTER_BYTES", "T0_10_NS", "scrambled_mlt3", "manchester_levels", "trapezoid",
           "ui_time", "pattern_window", "pwl"]
