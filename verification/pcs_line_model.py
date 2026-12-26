"""Golden model of the 100BASE-TX line-coding chain (IEEE 802.3 Clause 24 /
ANSI X3.263 TP-PMD): 4B/5B framing, the 11-bit side-stream scrambler, NRZI
and MLT-3, on the transmit side and on the receive side.

Written from the coding rules as plain functions over bit lists, with no
clocks, no strobes and no pipeline stages, and sharing no structure with
``rtl/eth_100basetx_line.v``, so a bench that compares the RTL against it
catches the RTL's mistakes rather than a shared one. The 4B/5B table is
``pcs_code_groups.py``; everything downstream of it is defined here. Pure
standard library: importable inside and outside the simulator.

Conventions, fixed here so a bit-exact comparison is reproducible:

* **Serial order.** A code group leaves in Clause 24 table order: /J/
  (``11000``) goes out as 1, 1, 0, 0, 0. A frame is /J/, /K/, the data code
  groups of its nibbles in transmission order, /T/, then /R/; /I/ fills the
  time between frames. /S/ and /H/ are code groups with no place in a frame.
* **Scrambler.** A side-stream 11-bit register for x^11 + x^9 + 1, stepped
  once per transmitted bit, IDLE included. Read as ``r10..r0`` (``r0`` the
  most recently shifted in), the scrambler output is ``r10 ^ r8``, a bit is
  XORed with the output taken before the step, and the step moves every bit
  up one place and feeds ``r10 ^ r8`` into ``r0``. Reset loads all ones
  (``0x7FF``), so the first bit after reset is XORed with 0.
* **NRZI.** A scrambled 1 toggles the level and a 0 holds it; the level is 0
  at reset.
* **MLT-3.** Every NRZI transition advances a four-state cycle -- 0 (heading
  positive), +1, 0 (heading negative), -1 -- so the line steps only between
  0 and +1 or 0 and -1, never straight from +1 to -1. Reset is the first
  state, level 0. A level is written as 2 bits: ``00`` is 0, ``01`` is +1
  and ``11`` is -1.
* **Receiver synchronisation.** The line decoder reads a level change as 1
  and a held level as 0, from a reset level of 0. Until the descrambler
  locks, it forms its register from the last 11 bits received, inverted
  (during IDLE the scrambled bit is the scrambler output inverted), and
  counts the bits that then descramble to 1; 22 in a row -- two register
  lengths -- declare lock, after which the register free-runs. That takes
  11 + 22 bits, well inside the 88-bit window the target spec cites for
  row 22. While hunting for /J/ /K/, a fresh run of scrambled IDLE in a
  different phase drops lock and restarts acquisition. After a coding error,
  the same evidence ends the damaged frame even if the group grid slipped.
  Only /T/ /R/ completes the stream successfully. Bad groups raise an error without
  losing alignment; IDLE without an end delimiter terminates with an error.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import pcs_code_groups as code

SCRAMBLER_BITS = 11
#: The scrambler register after reset: all ones.
SCRAMBLER_RESET_STATE = (1 << SCRAMBLER_BITS) - 1
NRZI_RESET_LEVEL = 0
MLT3_RESET_STATE = 0
#: MLT-3 cycle position -> line level.
MLT3_LEVEL = {0: 0, 1: 1, 2: 0, 3: -1}
#: line level -> the 2-bit encoding used on the RTL's ports.
LEVEL_CODE = {0: 0b00, 1: 0b01, -1: 0b11}
GROUP_BITS = 5
#: bits of history the descrambler needs before it will vouch for a bit
HISTORY_BITS = SCRAMBLER_BITS
#: consecutive bits descrambling to 1 that declare descrambler lock
LOCK_RUN_BITS = 22
#: the synchronisation window the target spec's row 22 cites
SYNC_WINDOW_BITS = 88
#: the minimum interpacket gap: 96 bit times at 100 Mb/s is 24 code groups
MIN_IPG_GROUPS = 24

SSD = ("J", "K")
ESD = ("T", "R")
#: the start delimiter as it leaves the transmitter, oldest bit first
SSD_BITS = [1, 1, 0, 0, 0, 1, 0, 0, 0, 1]


@dataclass(frozen=True)
class Group:
    """A raw 5-bit code group, for streams that are not legal traffic."""

    value: int

    def __post_init__(self):
        if not isinstance(self.value, int) or isinstance(self.value, bool) or not 0 <= self.value <= 31:
            raise ValueError(f"a code group is an integer in 0..31, got {self.value!r}")


Symbol = int | str | Group


def symbol_bits(symbol: Symbol) -> list[int]:
    """The serial bits of one symbol, first to leave: a data nibble, a named
    control group (``"I"``, ``"J"``, ...) or a raw :class:`Group`."""
    if isinstance(symbol, Group):
        group = symbol.value
    elif isinstance(symbol, str):
        group = code.CONTROL_CODES[symbol]
    else:
        group = code.encode(symbol)
    return [(group >> shift) & 1 for shift in reversed(range(GROUP_BITS))]


def frame_symbols(nibbles) -> list[Symbol]:
    """A frame as the transmitter sends it: /J/, /K/, the nibbles, /T/, /R/."""
    return [*SSD, *nibbles, *ESD]


def byte_nibbles(data) -> list[int]:
    """Bytes as the nibbles of a frame, low nibble first (the MII order)."""
    return [nibble for byte in data for nibble in (byte & 0xF, byte >> 4)]


def lfsr_output(state: int) -> int:
    """The scrambler output ``r10 ^ r8`` of a register ``state`` (``r0`` = bit 0)."""
    return ((state >> 10) ^ (state >> 8)) & 1


def lfsr_step(state: int) -> int:
    """The register after one shift: up by one (``r0`` is the newest bit),
    ``r10 ^ r8`` into ``r0``."""
    return ((state << 1) & ((1 << SCRAMBLER_BITS) - 1)) | lfsr_output(state)


def _check_bits(bits) -> list[int]:
    bits = list(bits)
    if any(bit not in (0, 1) for bit in bits):
        raise ValueError("bits must be 0 or 1")
    return bits


def scramble(bits, state: int = SCRAMBLER_RESET_STATE) -> tuple[list[int], int]:
    """XOR each bit with the scrambler output and step: the side-stream
    scrambler. Returns the scrambled bits and the final register."""
    out = []
    for bit in _check_bits(bits):
        out.append(bit ^ lfsr_output(state))
        state = lfsr_step(state)
    return out, state


def descramble(bits, state: int) -> tuple[list[int], int]:
    """The same XOR against a register already in step with the transmitter
    (the operation is its own inverse); :class:`Descrambler` is the part that
    finds that register."""
    return scramble(bits, state)


def scrambled_idle(bit_count: int, state: int = SCRAMBLER_RESET_STATE) -> list[int]:
    """``bit_count`` bits of /I/ code groups, scrambled."""
    if bit_count % GROUP_BITS:
        raise ValueError("idle is sent in whole code groups")
    return scramble([1] * bit_count, state)[0]


def nrzi_encode(bits, level: int = NRZI_RESET_LEVEL) -> tuple[list[int], int]:
    """NRZI levels after each bit: a 1 toggles the level, a 0 holds it."""
    if level not in (0, 1):
        raise ValueError(f"the NRZI level is 0 or 1, got {level!r}")
    levels = []
    for bit in _check_bits(bits):
        if bit:
            level ^= 1
        levels.append(level)
    return levels, level


def mlt3_encode(bits, state: int = MLT3_RESET_STATE) -> tuple[list[int], int]:
    """Line levels after each bit: a 1 advances the cycle 0, +1, 0, -1; a 0
    holds the level. Returns the levels and the final cycle position."""
    if state not in MLT3_LEVEL:
        raise ValueError(f"an MLT-3 state is 0..3, got {state!r}")
    levels = []
    for bit in _check_bits(bits):
        if bit:
            state = (state + 1) % len(MLT3_LEVEL)
        levels.append(MLT3_LEVEL[state])
    return levels, state


def line_decode(levels, previous_level: int = 0) -> list[int]:
    """The line decoder: a level change is a 1 and a held level a 0, the
    level before the first being the decoder's reset level (0)."""
    bits = []
    for level in levels:
        if level not in LEVEL_CODE:
            raise ValueError(f"a line level is -1, 0 or 1, got {level!r}")
        bits.append(int(level != previous_level))
        previous_level = level
    return bits


def level_code(level: int) -> int:
    """The 2-bit port encoding of a line level."""
    return LEVEL_CODE[level]


@dataclass(frozen=True)
class LineStep:
    """The transmit chain's state after one bit."""

    bit: int          #: the code-group bit entering the scrambler
    scrambled: int    #: that bit after the scrambler
    nrzi_level: int   #: the NRZI level after the bit
    mlt3_state: int   #: the MLT-3 cycle position after the bit
    level: int        #: the line level after the bit

    @property
    def level_code(self) -> int:
        return LEVEL_CODE[self.level]


class Transmitter:
    """The transmit chain as a queue of bits: 4B/5B, scrambler, NRZI, MLT-3.
    ``send_*`` appends; :meth:`step` and :meth:`drain` consume. The three
    stages are initialisable independently, so a receiver can be driven from
    a transmitter in a different scrambler phase and at another line level."""

    def __init__(
        self,
        *,
        scrambler_state: int = SCRAMBLER_RESET_STATE,
        nrzi_level: int = NRZI_RESET_LEVEL,
        mlt3_state: int = MLT3_RESET_STATE,
    ):
        if not 0 <= scrambler_state < (1 << SCRAMBLER_BITS):
            raise ValueError(f"the scrambler state is an {SCRAMBLER_BITS}-bit value, got {scrambler_state!r}")
        if nrzi_level not in (0, 1) or mlt3_state not in MLT3_LEVEL:
            raise ValueError("the NRZI level must be 0 or 1 and the MLT-3 state 0..3")
        self.scrambler_state = scrambler_state
        self.nrzi_level = nrzi_level
        self.mlt3_state = mlt3_state
        self.pending: deque[int] = deque()

    def send_symbols(self, symbols) -> None:
        for symbol in symbols:
            self.pending.extend(symbol_bits(symbol))

    def send_frame(self, nibbles) -> None:
        self.send_symbols(frame_symbols(nibbles))

    def send_idle(self, groups: int = 1) -> None:
        self.send_symbols(["I"] * groups)

    def step(self) -> LineStep:
        """Take one bit down the chain and return the resulting state: the
        MLT-3 stage advances on an NRZI level change, as on the line."""
        bit = self.pending.popleft()
        scrambled = bit ^ lfsr_output(self.scrambler_state)
        self.scrambler_state = lfsr_step(self.scrambler_state)
        previous_level = self.nrzi_level
        if scrambled:
            self.nrzi_level ^= 1
        if self.nrzi_level != previous_level:
            self.mlt3_state = (self.mlt3_state + 1) % len(MLT3_LEVEL)
        return LineStep(bit, scrambled, self.nrzi_level, self.mlt3_state, MLT3_LEVEL[self.mlt3_state])

    def drain(self) -> list[LineStep]:
        """Every queued bit, in transmission order."""
        steps = []
        while self.pending:
            steps.append(self.step())
        return steps


def _history_state(history) -> int:
    """The register a descrambler forms from the bits it has received so
    far, newest last: bit ``k`` is that bit's complement, and a bit not yet
    received counts as 0 (the register's reset value)."""
    state = 0
    for position, bit in enumerate(reversed(history)):
        state |= (bit ^ 1) << position
    if len(history) < SCRAMBLER_BITS:
        state |= ((1 << SCRAMBLER_BITS) - 1) & ~((1 << len(history)) - 1)
    return state


class Descrambler:
    """The receive scrambler with its synchronisation rule.

    Unlocked, the register for each bit is formed from the preceding 11 bits
    received, inverted; a bit that then descrambles to 1 is "idle-consistent"
    (a scrambled /I/ bit always is), and ``LOCK_RUN_BITS`` of those in a row
    declare lock. The register it locks on is formed from the 11 bits ending
    with the one that declared lock. It free-runs during frames. During the
    delimiter hunt or after a coding error, another idle-consistent run that
    implies a different phase drops lock and starts a fresh acquisition.
    """

    def __init__(self, initial_state: int = 0):
        if not 0 <= initial_state < (1 << SCRAMBLER_BITS):
            raise ValueError(f"the scrambler state is an {SCRAMBLER_BITS}-bit value, got {initial_state!r}")
        self.initial_state = initial_state
        self.state = initial_state
        self.history: deque[int] = deque(maxlen=HISTORY_BITS)
        self.run = 0
        self.locked = False

    def feed(self, bit: int, *, hunting: bool = False) -> tuple[int, bool]:
        """Return the descrambled bit and the lock status after receiving it.

        During the delimiter hunt, check the received history for evidence of
        a different scrambler phase.
        """
        if bit not in (0, 1):
            raise ValueError(f"a bit is 0 or 1, got {bit!r}")
        if not self.locked:
            self.state = _history_state(self.history)
        descrambled = bit ^ lfsr_output(self.state)

        # During /I/, the received bits obey the same recurrence as the
        # scrambler sequence with one constant term for the inverted bits.
        idle_consistent = (
            len(self.history) == HISTORY_BITS
            and bit == (1 ^ self.history[0] ^ self.history[2])
        )
        self.history.append(bit)
        self.run = min(self.run + 1, LOCK_RUN_BITS) if idle_consistent else 0
        if self.locked:
            self.state = lfsr_step(self.state)
            if hunting and self.run == LOCK_RUN_BITS and self.state != _history_state(self.history):
                self.locked = False
                self.run = 0
        elif self.run == LOCK_RUN_BITS:
            self.locked = True
            self.state = _history_state(self.history)
        return descrambled, self.locked


def lock_index(bits, initial_state: int = 0) -> int | None:
    """The index of the bit at which a :class:`Descrambler` started from
    ``initial_state`` declares lock on ``bits``, or ``None`` if it never does."""
    descrambler = Descrambler(initial_state)
    for index, bit in enumerate(bits):
        if descrambler.feed(bit)[1]:
            return index
    return None


@dataclass(frozen=True)
class StreamError:
    """A rejected group or a loss of alignment inside a frame."""

    index: int   #: the bit index at which the error was detected
    group: int | None   #: the 5-bit group, or None on loss of alignment
    reason: str


@dataclass(frozen=True)
class BitEvent:
    """The receiver's output registers at one bit index: the three pulses are
    zero except where a code group completes or a loss of lock ends a frame;
    ``in_frame`` is the receiver's frame status after the bit."""

    valid: int = 0
    nibble: int = 0
    eop: int = 0
    error: int = 0
    in_frame: int = 0
    locked: int = 0


@dataclass(frozen=True)
class ParseResult:
    """What :func:`parse_stream` makes of a received bit stream."""

    frames: tuple[tuple[int, ...], ...]      #: data nibbles of intact frames
    errors: tuple[StreamError, ...]          #: receive errors, in order
    lock_index: int | None                   #: bit index of the first descrambler lock
    events: tuple[BitEvent, ...]             #: receiver outputs, one per bit index


def parse_stream(bits, initial_state: int = 0) -> ParseResult:
    """Run the receive chain over scrambled bits: the :class:`Descrambler`,
    then alignment on /J/ /K/, then 5-bit code groups decoded with the
    standard's table. Returns the frames, the rejected code groups, the lock
    index and the receiver's outputs at every bit index."""
    descrambler = Descrambler(initial_state)
    frames: list[tuple[int, ...]] = []
    errors: list[StreamError] = []
    events: list[BitEvent] = []
    window: deque[int] = deque(maxlen=len(SSD_BITS))
    nibbles: list[int] = []
    group: list[int] = []
    in_frame = False
    previous = None
    false_carrier = False
    expect_k_at = None
    corrupt = False
    lock = None
    for index, bit in enumerate(bits):
        was_locked = descrambler.locked
        can_reacquire = corrupt if in_frame else expect_k_at is None
        descrambled, locked = descrambler.feed(bit, hunting=can_reacquire)
        if locked and lock is None:
            lock = index
        if was_locked and locked:
            window.append(descrambled)
        else:
            window.clear()
        valid = eop = error = 0
        decoded = 0
        if in_frame and not locked:
            errors.append(StreamError(index, None, "scrambled IDLE in a different phase"))
            error, in_frame = 1, False
        elif not in_frame:
            if not locked:
                false_carrier, expect_k_at = False, None
            elif false_carrier:
                if list(window) == [1] * 10:
                    false_carrier = False
            elif expect_k_at == index:
                in_frame = list(window) == SSD_BITS
                false_carrier = not in_frame
                expect_k_at = None
                nibbles, group, previous, corrupt = [], [], None, False
            elif expect_k_at is None and window and window[-1] == 0 and 0 in list(window)[:-2]:
                # First pair of non-adjacent zeros in the last ten bits.
                # A legal /J/ ends exactly here. Otherwise ignore any SSD
                # embedded in this carrier event until ten idle bits.
                if list(window)[-5:] == symbol_bits("J"):
                    expect_k_at = index + GROUP_BITS
                else:
                    false_carrier = True
        else:
            group.append(descrambled)
            if len(group) == GROUP_BITS:
                code_group = int("".join(map(str, group)), 2)
                kind, value = code.decode(code_group)
                group = []
                if (previous, value) == ESD:
                    eop, in_frame = 1, False
                    if not corrupt:
                        frames.append(tuple(nibbles))
                    window.clear()
                elif previous == value == "I":
                    errors.append(StreamError(index, code_group, "IDLE without a complete end delimiter"))
                    error, in_frame = 1, False
                else:
                    if kind == "data":
                        nibbles.append(value)
                        valid, decoded = 1, value
                    if previous == "T":
                        errors.append(StreamError(index, code_group, "end delimiter is not /T/ /R/"))
                        error, corrupt = 1, True
                    elif kind != "data" and value != "T":
                        what = f"/{value}/" if kind == "control" else f"{code_group:05b}"
                        errors.append(StreamError(index, code_group, f"{what} inside a frame"))
                        error, corrupt = 1, True
                previous = value
        events.append(BitEvent(valid, decoded, eop, error, int(in_frame), int(locked)))
    return ParseResult(tuple(frames), tuple(errors), lock, tuple(events))


def steps_of(steps) -> list[tuple[int, int, int]]:
    """``(scrambled bit, NRZI level, MLT-3 level code)`` per bit for a list
    of :class:`LineStep`: the three transmit observables, in port terms."""
    return [(step.scrambled, step.nrzi_level, step.level_code) for step in steps]


__all__ = [
    "SCRAMBLER_BITS", "SCRAMBLER_RESET_STATE", "NRZI_RESET_LEVEL", "MLT3_RESET_STATE", "MLT3_LEVEL",
    "LEVEL_CODE", "GROUP_BITS", "HISTORY_BITS", "LOCK_RUN_BITS", "SYNC_WINDOW_BITS", "MIN_IPG_GROUPS",
    "SSD", "ESD", "SSD_BITS", "Group", "Symbol", "symbol_bits", "frame_symbols", "byte_nibbles",
    "lfsr_output", "lfsr_step", "scramble", "descramble", "scrambled_idle", "nrzi_encode", "mlt3_encode",
    "line_decode", "level_code", "LineStep", "Transmitter", "Descrambler", "lock_index", "StreamError",
    "BitEvent", "ParseResult", "parse_stream", "steps_of",
]
