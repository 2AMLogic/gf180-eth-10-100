"""Continuous-time ideal MLT-3 source for the digital CDR (times in ns)."""

import math
import random
import zlib
from array import array
from dataclasses import dataclass

import pcs_line_model as pcs

SEED = 20261226
PHASES = 8
IDLE_UI = 400
PAYLOAD_BYTES = 1400
GAP_UI = pcs.MIN_IPG_GROUPS * 5
# A 64-byte frame plus 7 bytes of preamble/SFD after /J/K/, then /T/R/.
PROBE_END = IDLE_UI + 71 * 10 + 20
JITTER_START = PROBE_END + 20  # allow the last delimiter to reach the decoder
FRAME_UI = (PAYLOAD_BYTES + 18 + 7) * 10 + 20
VALID, EOP, IN_FRAME = 0x10, 0x20, 0x40


def frame(payload):
    """Return data nibbles in wire order. /J/K/ replace preamble byte one."""
    header = bytes.fromhex("020000000001 020000000002 88b5")
    packet = header + payload
    fcs = zlib.crc32(packet).to_bytes(4, "little")
    return pcs.byte_nibbles(b"\x55" * 6 + b"\xd5" + packet + fcs)


@dataclass
class Source:
    period: float
    times: array
    levels: bytearray
    events: bytearray
    frames: int

    def words(self):
        """Sample the held waveform at 8*w + k ns. Right continuous at ties.

        Package all eight two-bit samples before clocking the digital logic.
        t[i] is the left edge of UI i even when the level did not change.
        """
        i = 0
        level = 0
        for start in range(0, math.ceil(self.times[-1]), PHASES):
            word = 0
            for k in range(PHASES):
                if i < len(self.levels) and self.times[i] <= start + k:
                    level = self.levels[i]
                    i += 1
                word |= level << (2 * k)
            yield word


def source(ppm, offset, hz=0, amplitude=0.7, acquire_only=False):
    """An unbroken scrambler stream, with a clean acquisition and probe frame."""
    period = 8 / (1 + ppm * 1e-6)
    omega = math.tau * hz * 1e-9
    rng = random.Random(SEED)
    symbols = []
    events = bytearray()

    def idle(ui):
        symbols.extend(["I"] * (ui // 5))
        events.extend(bytes(ui))

    def send(payload):
        data = frame(payload)
        symbols.extend(pcs.frame_symbols(data))
        # A code group completes at its fifth bit. In-frame from the end
        # of /K/ to just before the end of /R/, EOP at the end of /T/.
        events.extend(bytes(9))
        events.append(IN_FRAME)
        for nibble in data:
            events.extend([IN_FRAME] * 4)
            events.append(IN_FRAME | VALID | nibble)
        events.extend([IN_FRAME] * 4 + [IN_FRAME | EOP] + [IN_FRAME] * 4 + [0])

    idle(IDLE_UI)
    send(rng.randbytes(46))
    assert len(events) == PROBE_END
    idle(GAP_UI)
    frames = 0
    if not acquire_only:
        need_ui = math.ceil(10e9 / (hz * period)) if hz else 0
        while frames * PAYLOAD_BYTES * 8 < 2**15 or frames * (FRAME_UI + GAP_UI) < need_ui:
            for payload in (
                rng.randbytes(PAYLOAD_BYTES),
                bytes(PAYLOAD_BYTES),
                b"\x55" * PAYLOAD_BYTES,
            ):
                send(payload)
                idle(GAP_UI)
                frames += 1

    bits = [bit for s in symbols for bit in pcs.symbol_bits(s)]
    scrambled, _ = pcs.scramble(bits, pcs.SCRAMBLER_RESET_STATE)
    levels, _ = pcs.mlt3_encode(scrambled)
    assert len(levels) == len(events)
    # Compute every boundary from its ordinal. No rounding of the 0.8 ps/UI
    # drift to a simulator time step, including during the 10 ms runs.
    times = array(
        "d",
        (
            offset
            + i * period
            + (
                amplitude * math.sin(omega * (i - JITTER_START) * period)
                if i >= JITTER_START
                else 0
            )
            for i in range(len(levels) + 1)
        ),
    )
    return Source(period, times, bytearray(map(pcs.level_code, levels)), events, frames)
