"""The line pattern of the row 15 edge and jitter bench (issue #133): what
``rtl/eth_10baset.v`` transmits, taken from the RTL itself.

The encoder is run in Icarus (``encoder_tb.v`` beside this file) and its
two-level symbol is read back as it changes; the SPICE decks drive the line
driver with that stream and nothing else. There is no second Manchester
generator between the RTL and the driver: ``sim/tx-line-driver/gen_benches.py``
has one (``manchester_levels``, which also sends a 1 as + then -), and it is
not used here. The golden model ``verification/eth_10baset_model.py``,
deliberately unlike the RTL, gives the half-bit levels the stream is checked
against and the nominal half-bit grid the crossings are measured on.

Four frames of the row's 1024 payload bits -- all-zero, all-one, alternating
and a seeded pseudorandom word -- each behind the encoder's own preamble,
SFD and start-of-idle; and, apart from them, the two link pulses the RTLs
send while idle: a fast link pulse, the first of a burst of
``rtl/eth_autoneg.v``, and a normal link pulse of ``rtl/eth_10baset.v``.
Their timers are the blocks'; only the two idle periods are shortened for
the bench, at compile time, so the pulses come early. The pulse widths
(100 ns) are not touched.

Pure standard library; Icarus (``iverilog``, ``vvp``) is needed to run the
encoder, not to import this module.
"""

from __future__ import annotations

import random
from itertools import groupby
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RTL = REPO / "rtl"
VERIFICATION = REPO / "verification"
if str(VERIFICATION) not in sys.path:
    sys.path.insert(0, str(VERIFICATION))

import eth_10baset_model as model  # noqa: E402

#: The bench's clock and the half bit it divides (encoder_tb.v, eth_10baset.v).
CLK_NS = 10
HALF_BIT_NS = model.HALF_BIT_NS
#: encoder_tb.v: the posedge that starts cycle 0, ns.
T0_NS = 30
#: Cycles of tx_valid low before the frame is offered (200 ns of idle).
IDLE_CYCLES = 20
#: Cycles of idle kept after the encoder releases the line (300 ns).
TAIL_CYCLES = 30
#: The row's payload: 1024 bits, for each of the four patterns.
PAYLOAD_BITS = 1024
#: The seed of the pseudorandom payload.
PRBS_SEED = 20261228
PATTERNS = ("zero", "one", "alt", "prbs")
PATTERN_WORDS = {"zero": "all-zero", "one": "all-one", "alt": "alternating", "prbs": "pseudorandom"}
#: The link pulse bench: the two idle periods, shortened (ns). The widths are
#: the blocks' own: NLP_WIDTH_NS 100 and FLP_WIDTH_NS 100.
NLP_PERIOD_NS = 2_000
BREAK_LINK_NS = 200
LINK_CYCLES = 320

SOURCES = (HERE / "encoder_tb.v", RTL / "eth_10baset.v", RTL / "eth_autoneg.v")


def payload(pattern: str) -> list[int]:
    """The 1024 payload bits of one pattern, in the order the MAC offers them."""
    if pattern == "zero":
        return [0] * PAYLOAD_BITS
    if pattern == "one":
        return [1] * PAYLOAD_BITS
    if pattern == "alt":
        return [index % 2 for index in range(PAYLOAD_BITS)]
    if pattern == "prbs":
        rng = random.Random(PRBS_SEED)
        return [rng.randrange(2) for _ in range(PAYLOAD_BITS)]
    raise ValueError(f"unknown pattern {pattern!r}; known: {', '.join(PATTERNS)}")


def build(directory: Path, *, nlp_period_ns: int | None = None, break_link_ns: int | None = None) -> Path:
    """Compile the encoder bench into ``directory`` and return its ``vvp``.

    The two link pulse timers are overridden at compile time when given."""
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / ("link.vvp" if nlp_period_ns is not None else "frame.vvp")
    overrides = []
    if nlp_period_ns is not None:
        overrides += [f"-Pencoder_tb.NLP_PERIOD_NS={nlp_period_ns}", f"-Pencoder_tb.BREAK_LINK_NS={break_link_ns}"]
    subprocess.run(["iverilog", "-g2012", "-s", "encoder_tb", "-o", str(out), *overrides, *map(str, SOURCES)],
                   check=True)
    return out


def run(vvp: Path, *plusargs: str, cycles: int) -> list[tuple[int, int, int]]:
    """``(t ns, level, en)`` at every change of the encoder's output, the
    first line being the first change after the reset. A failed run raises
    with what the simulator printed."""
    done = subprocess.run(["vvp", "-n", str(vvp), *[f"+{a}" for a in plusargs], f"+cycles={cycles}"],
                          capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"vvp exited {done.returncode}:\n{done.stdout}{done.stderr}")
    steps = []
    for line in done.stdout.splitlines():
        parts = line.split()
        if parts[:1] == ["T"]:
            steps.append((int(parts[1]), int(parts[2]), int(parts[3])))
    if not steps:
        raise RuntimeError("the encoder printed no output")
    if any(b[0] <= a[0] for a, b in zip(steps, steps[1:])) or any(e not in (0, 1) or l not in (0, 1) for _, l, e in steps):
        raise RuntimeError(f"the encoder's stream is not a sequence of changes: {steps[:5]}")
    return steps


def frame_cycles(bits: int) -> int:
    """Cycles to run for a frame of ``bits``: the idle, the cells, the
    start-of-idle's three and the tail."""
    return IDLE_CYCLES + (model.PREAMBLE_SFD_BITS + bits + 3) * model.BIT_NS // CLK_NS + TAIL_CYCLES


def encode_frame(bits, directory: Path | None = None) -> list[tuple[int, int, int]]:
    """The encoder's output for one frame of ``bits``: the line stays idle,
    then carries the preamble, the SFD, ``bits`` and the start-of-idle."""
    directory = Path(tempfile.mkdtemp(prefix="encoder-")) if directory is None else directory
    vvp = build(directory)
    path = directory / "payload.txt"
    path.write_text("".join(f"{b}\n" for b in bits))
    return run(vvp, "mode=frame", f"payload={path}", f"bits={len(bits)}", f"idle={IDLE_CYCLES}", cycles=frame_cycles(len(bits)))


def encode_link(directory: Path | None = None) -> list[tuple[int, int, int]]:
    """The encoder's output while idle: one fast link pulse, then one normal
    link pulse, then idle again."""
    directory = Path(tempfile.mkdtemp(prefix="encoder-")) if directory is None else directory
    vvp = build(directory, nlp_period_ns=NLP_PERIOD_NS, break_link_ns=BREAK_LINK_NS)
    return run(vvp, "mode=link", cycles=LINK_CYCLES)


def halfbits(bits, params: model.Params | None = None) -> list[int]:
    """The half-bit levels the golden model sends for a frame of ``bits``,
    from the first half bit the driver is enabled to the end of the
    start-of-idle."""
    return model.encode_frame(bits, params or model.Params())


def frame_halfbits(steps) -> list[int]:
    """The half-bit levels of a frame's ``(t, level, en)`` stream, as driven:
    one per 50 ns of the enabled stretch, a half bit keeping the level of
    the one before it when the stream does not change. The stretch must run
    whole half bits from its first enabled change to the release."""
    on = [i for i, (_, _, e) in enumerate(steps) if e]
    if not on:
        raise ValueError("the stream never enables the driver")
    start = steps[on[0]][0]
    end = next((t for t, _, e in steps[on[0]:] if not e), None)
    if end is None or (end - start) % HALF_BIT_NS:
        raise ValueError("the enabled stretch does not end on a half-bit boundary")
    levels = [None] * ((end - start) // HALF_BIT_NS)
    for t, level, en in steps[on[0]:]:
        if not en:
            break
        if (t - start) % HALF_BIT_NS:
            raise ValueError(f"level changes at {t} ns, not on a half-bit boundary")
        levels[(t - start) // HALF_BIT_NS] = level
    if levels[0] is None:
        raise ValueError("the first half-bit has no level")
    for i in range(1, len(levels)):
        if levels[i] is None:
            levels[i] = levels[i - 1]
    return levels


def edges(steps) -> list[tuple[int, str]]:
    """``(t ns, kind)`` of every edge a frame's stream launches: ``enter``
    (idle to the first half bit), ``data`` (one half bit to the next, the
    Manchester transitions) and ``leave`` (the start-of-idle to idle)."""
    levels = frame_halfbits(steps)
    on = next(i for i, (_, _, e) in enumerate(steps) if e)
    start, end = steps[on][0], steps[on][0] + len(levels) * HALF_BIT_NS
    out = [(start, "enter")]
    out += [(start + (i + 1) * HALF_BIT_NS, "data") for i, (a, b) in enumerate(zip(levels, levels[1:])) if a != b]
    return out + [(end, "leave")]


def sources(steps, *, rise_delay_ns: float = 0.0, t0_ns: float = 0.0) -> tuple[list, list]:
    """``(pon, non)`` segment lists -- ``(time ns, 1 or 0)`` per change, from
    0 -- for the driver's two polarity selects, each shifted by ``t0_ns``.

    The driver's positive MDI level is the ``non`` side (design/README.md:
    ``tx_10_level`` 1 is the positive level, so level 1 is ``non``, level 0
    is ``pon``; idle is both low). ``rise_delay_ns`` delays every transition
    on which the MDI voltage rises -- ``non`` turning on, ``pon`` turning
    off -- and no other: the grader's negative control, an edge-type shift
    of known size planted in the stimulus."""
    pon, non = [], []
    last_pon = last_non = 0
    for t, level, en in steps:
        new_pon, new_non = int(en and not level), int(en and level)
        if new_non > last_non or new_pon < last_pon:
            t = t + rise_delay_ns
        t += t0_ns
        if new_pon != last_pon:
            pon.append((t, new_pon))
        if new_non != last_non:
            non.append((t, new_non))
        last_pon, last_non = new_pon, new_non
    return pon, non


def parse_fragment(text: str) -> list[tuple[int, int, int]]:
    """The encoder's stream ``(t ns, level, en)`` as a committed fragment
    drives it, read back from its ``Vpon`` / ``Vnon`` PWL sources
    (:func:`sources` and :func:`pwl` written them): a change's time is the
    middle of its ramp, and level is ``non``, en is either select on. The
    stream must start idle at 0 and change only at whole nanoseconds."""
    points = {}
    for line in text.splitlines():
        if line.startswith(("Vpon pon ", "Vnon non ")):
            tokens = line[line.index("PWL(") + 4:line.rindex(")")].split()
            points[line.split()[0]] = [(float(x.rstrip("n")), int(y != "0")) for x, y in zip(tokens[::2], tokens[1::2], strict=True)]
    if set(points) != {"Vpon", "Vnon"}:
        raise ValueError(f"the fragment does not carry one Vpon and one Vnon PWL source: {sorted(points)}")
    changes = []
    for name in ("Vpon", "Vnon"):
        src = points[name]
        if src[0] != (0.0, 0):
            raise ValueError(f"{name} does not start at 0")
        for (ta, before), (tb, after) in zip(src, src[1:], strict=False):
            if after != before:
                when = (ta + tb) / 2
                if when != round(when):
                    raise ValueError(f"{name} changes at {when} ns, not on a nanosecond")
                changes.append((int(when), name, after))
    pon = non = 0
    steps = []
    for when, group in groupby(sorted(changes), key=lambda change: change[0]):
        for _, name, value in group:
            if name == "Vpon":
                pon = value
            else:
                non = value
        level, en = non, pon | non
        if not steps or (level, en) != steps[-1][1:]:
            steps.append((when, level, en))
    if not steps or steps[0][2] != 1:
        raise ValueError(f"the stream does not begin by enabling the driver: {steps[:2]}")
    return steps


def problems(text: str, bench: str) -> list[str]:
    """Why a committed fragment is not the pattern ``bench`` should drive,
    from its text alone (no Icarus): the half bits read back from its PWL
    against the golden model's, the polarity and the pulse widths. Empty
    when it is. A polarity swap (``pon`` / ``non`` exchanged) or the other
    Manchester order (a 1 as + then -) both change the half bits and are
    caught here."""
    out = []
    try:
        steps = parse_fragment(text)
    except ValueError as exc:
        return [str(exc)]
    if bench == "link":
        on = [i for i, (_, _, en) in enumerate(steps) if en]
        pulses = [(steps[i][0], steps[i + 1][0] - steps[i][0], steps[i][1]) for i in on]
        if len(pulses) != 2 or any(width != 100 or level != 1 for _, width, level in pulses):
            out.append(f"the link fragment does not drive two positive 100 ns pulses: {pulses}")
        return out
    try:
        levels = frame_halfbits(steps)
    except ValueError as exc:
        return [str(exc)]
    if levels != halfbits(payload(bench)):
        first = next((i for i, (a, b) in enumerate(zip(levels, halfbits(payload(bench)))) if a != b), None)
        out.append(f"the fragment's half bits are not the golden model's for the {bench} payload (first difference at half bit {first})")
    return out


def pwl(name: str, node: str, segments, edge_ns: float = 1.0) -> str:
    """A PWL voltage source of ``segments`` (``(time ns, level)`` changes
    from 0), each change a ramp of ``edge_ns`` centred on its time, at
    ``{vdd_val}`` for level 1. Times are written to 0.1 ns exactly (the
    ``:g`` of sim/tx-line-driver/gen_benches.py rounds above 100 us)."""
    pts = []
    last = 0
    for start, level in segments:
        if level != last:
            pts.append(f"{start - edge_ns / 2:.1f}n {'{vdd_val}' if last else '0'}")
            pts.append(f"{start + edge_ns / 2:.1f}n {'{vdd_val}' if level else '0'}")
            last = level
    return f"{name} {node} 0 PWL(0 0 {' '.join(pts)})"
