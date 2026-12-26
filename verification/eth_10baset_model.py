"""Golden model of the 10BASE-T digital line side: Manchester coding, the
preamble and start frame delimiter, the start-of-idle, normal link pulses,
link integrity, jabber and the Manchester decoder.

Written as functions over bit lists, a cell-level schedule builder for the
transmitter and a per-cycle rule for the link monitor, with no counters,
phase registers or state machines in the RTL's shape, and sharing no
structure with ``rtl/eth_10baset.v``, so a bench that compares the RTL
against it catches the RTL's mistakes rather than a shared one. Pure
standard library: importable inside and outside the simulator.

Sources for the rules, fixed here so a bit-exact comparison is reviewable.
The target spec was not read against IEEE 802.3 (its header's convention):
a value marked **confirm** is taken from a public datasheet or is an
engineering choice and must be checked against the standard before it is
cited as the standard's.

* **Timing base.** ``Params`` carries the timers in nanoseconds and the
  clock period; a 10 Mb/s half bit is 50 ns and a bit 100 ns.
* **Manchester order** (the IEEE 802.3 convention; issue #45 found it
  reversed here, in the RTL and so in the bench that shares it). A 1 is
  low for the first half of its bit and high for the second; a 0 is high
  then low: the complement of the bit, then the bit. Sources: Microchip
  application note AN2371, "Manchester Encoder Using USART and CCL on
  ATtiny817", section 2.2 "IEEE 802.3 Convention" ("a bit value of "1" is
  a transition from "0" to "1" and a bit value of "0" is a transition from
  "1" to "0""); R. Forster, "Manchester encoding: Opposing definitions
  resolved", Engineering Science & Education Journal 9(6), 2000, DOI
  10.1049/esej:20000609, on the two incompatible definitions, a rising
  edge at the middle of the bit meaning 1 or meaning 0, which it resolves;
  only its abstract was read. The standard's own clause was not read: the
  clause number issue #45 cites for the encoder, 7.3.1.1, is unconfirmed.
  The level between frames is 0.
* **Preamble and SFD** (IEEE 802.3 Clause 14, **confirm**; the bit pattern is
  the Ethernet frame's). Seven bytes of 0x55 then the SFD 0xD5, sent least
  significant bit first as Ethernet sends every byte: 62 bits alternating
  from 1, then 1, 1. The decoder accepts the SFD once at least
  ``min_preamble_bits`` alternating bits have gone before (**confirm**).
* **Start of idle** (DP83848C SNLS266E AC timing requirements T2.16.1 and
  T2.16.2: end of packet high time 250 to 300 ns, with a 0 and a 1 ending
  bit; **confirm** against the standard's TP_IDL). The last bit's cell is
  sent whole, then ``eop_high_ns`` (250 ns) of high: 300 ns of high after a
  1, whose second half is already high, and 250 ns after a 0.
* **Normal link pulses** (target spec section 6.4; DP83848C SNLS266E
  section 6.5.1.3.5 and T2.21.1, T2.21.2; DP83822 SNLS505H section 6.17).
  100 ns wide, every 16 ms, with the spec's 16 ms +- 8 ms period; sent
  only while nothing is transmitted, counted from the bit cell in which the
  transmitter went idle.
* **Jabber** (DP83848C SNLS266E section 6.5.1.3.6 and T2.20.1, T2.20.2;
  DP83822 SNLS505H section 6.19 and 7.4.5.3; **confirm**). A transmission
  active for the activation time (85 ms in the DP83848C, 100 ms in the
  DP83822; 85 ms here) is cut off. "Once disabled by the Jabber function,
  the transmitter stays disabled for the entire time that the ... transmit
  enable is asserted. This signal has to be deasserted for approximately
  500 ms (the unjab time) before the Jabber function re-enables the transmit
  outputs": so the release time runs from the last cycle that asserted
  ``tx_valid``, and a request during the release time restarts it and is not
  sent. The flag is a level for the whole interval.
* **Link pulses to link up** (DP83848C SNLS266E section 6.3.3, LED
  interface; **confirm**). "A 10 Mb/s Link is established as a result of
  the reception of at least seven consecutive normal Link Pulses or the
  reception of a valid 10BASE-T packet."
* **Link failure** (target spec section 6.4: a 50 to 150 ms link-failure
  window). The link is declared lost ``link_fail_ns`` after the last link
  pulse or the last carrier cycle of a frame; 64 ms, inside the window.
  The pulse count restarts with the loss.
* **Link pulse recognition** (**confirm**). An isolated high of
  ``nlp_detect_min_ns`` to ``nlp_detect_max_ns`` followed by
  ``nlp_quiet_ns`` without a transition. A preamble's 100 ns high is
  followed by another transition within 100 ns and the 250 ns start-of-idle
  is too long, so neither counts.
* **Decoder** (**confirm**). A transition starts a preamble hunt and is
  taken for the mid-bit transition of the first cell, whose first half is
  the level before it: the first preamble bit is a 1, low then high, so a
  frame first moves at the middle of that bit. A hunt at a rising edge
  opens with that 1; one at a falling edge opens with a 0, which no
  preamble starts with, and fails silently. Cells (0, 1) and (1, 0) are
  1 and 0, (1, 1) is the start-of-idle that ends a
  frame and (0, 0) a violation that abandons it with an error. The first
  preamble bit is 1, the bits alternate, and the first 1 that follows a 1
  is the SFD. A preamble that fails raises no error. After a frame or a
  violation the hunt resumes at the next transition.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

HALF_BIT_NS = 50
BIT_NS = 2 * HALF_BIT_NS
PREAMBLE_BYTE = 0x55
PREAMBLE_BYTES = 7
SFD_BYTE = 0xD5
#: preamble and SFD together, in bits
PREAMBLE_SFD_BITS = (PREAMBLE_BYTES + 1) * 8

DEFAULTS = dict(
    clk_period_ns=10,
    nlp_width_ns=100,
    nlp_period_ns=16_000_000,
    link_fail_ns=64_000_000,
    jabber_cutoff_ns=85_000_000,
    jabber_release_ns=500_000_000,
    eop_high_ns=250,
    nlp_detect_min_ns=50,
    nlp_detect_max_ns=200,
    nlp_quiet_ns=2000,
    link_pulses_to_up=7,
    min_preamble_bits=56,
)


@dataclass(frozen=True)
class Params:
    """The timers and counts of the block, as its parameters give them."""

    clk_period_ns: int = DEFAULTS["clk_period_ns"]
    nlp_width_ns: int = DEFAULTS["nlp_width_ns"]
    nlp_period_ns: int = DEFAULTS["nlp_period_ns"]
    link_fail_ns: int = DEFAULTS["link_fail_ns"]
    jabber_cutoff_ns: int = DEFAULTS["jabber_cutoff_ns"]
    jabber_release_ns: int = DEFAULTS["jabber_release_ns"]
    eop_high_ns: int = DEFAULTS["eop_high_ns"]
    nlp_detect_min_ns: int = DEFAULTS["nlp_detect_min_ns"]
    nlp_detect_max_ns: int = DEFAULTS["nlp_detect_max_ns"]
    nlp_quiet_ns: int = DEFAULTS["nlp_quiet_ns"]
    link_pulses_to_up: int = DEFAULTS["link_pulses_to_up"]
    min_preamble_bits: int = DEFAULTS["min_preamble_bits"]

    def __post_init__(self):
        period = self.clk_period_ns
        if not isinstance(period, int) or period <= 0 or HALF_BIT_NS % period or HALF_BIT_NS // period < 5:
            raise ValueError(f"the clock period must divide {HALF_BIT_NS} ns into at least 5 cycles, got {period!r}")
        for name in ("nlp_width_ns", "link_fail_ns", "jabber_cutoff_ns", "jabber_release_ns",
                     "nlp_detect_min_ns", "nlp_detect_max_ns", "nlp_quiet_ns"):
            value = getattr(self, name)
            if not isinstance(value, int) or value <= 0 or value % period:
                raise ValueError(f"{name} must be a positive multiple of the clock period, got {value!r}")
        if self.nlp_width_ns > BIT_NS:
            raise ValueError("a link pulse is at most one bit time")
        if self.nlp_detect_min_ns >= self.nlp_detect_max_ns:
            raise ValueError("the link pulse width window is empty")
        if self.nlp_period_ns % BIT_NS or self.eop_high_ns % HALF_BIT_NS:
            raise ValueError("the link pulse period must be a multiple of 100 ns and the end-of-packet high of 50 ns")
        if self.link_pulses_to_up < 1 or not 1 <= self.min_preamble_bits <= PREAMBLE_SFD_BITS - 2:
            raise ValueError("at least one link pulse and a preamble length from 1 to 62 bits are needed")

    @property
    def half_bit_cycles(self) -> int:
        return HALF_BIT_NS // self.clk_period_ns

    @property
    def bit_cycles(self) -> int:
        return BIT_NS // self.clk_period_ns

    @property
    def nlp_period_cells(self) -> int:
        return self.nlp_period_ns // BIT_NS

    def cycles(self, nanoseconds: int) -> int:
        return nanoseconds // self.clk_period_ns


def byte_bits(byte: int) -> list[int]:
    """A byte as Ethernet sends it: least significant bit first."""
    if not isinstance(byte, int) or not 0 <= byte <= 0xFF:
        raise ValueError(f"a byte, got {byte!r}")
    return [(byte >> shift) & 1 for shift in range(8)]


def preamble_sfd_bits() -> list[int]:
    """The preamble and SFD in wire order: 62 bits alternating from 1, then 1, 1."""
    bits = []
    for _ in range(PREAMBLE_BYTES):
        bits += byte_bits(PREAMBLE_BYTE)
    return bits + byte_bits(SFD_BYTE)


def manchester(bits) -> list[int]:
    """Half-bit levels of ``bits``, IEEE 802.3 order: a 1 is 0 then 1, a 0 is 1 then 0."""
    levels = []
    for bit in bits:
        if bit not in (0, 1):
            raise ValueError(f"a bit is 0 or 1, got {bit!r}")
        levels += [1 - bit, bit]
    return levels


def eop_high_half_bits(params: Params = Params()) -> int:
    return params.eop_high_ns // HALF_BIT_NS


def encode_frame(payload, params: Params = Params()) -> list[int]:
    """Half-bit levels of a frame from its first cell to the end of the
    start-of-idle: preamble, SFD, the payload bits, then the high. The
    first half bit is low, the idle level, so the frame first moves 50 ns
    in, at the middle of its first preamble bit."""
    return manchester(preamble_sfd_bits() + list(payload)) + [1] * eop_high_half_bits(params)


@dataclass(frozen=True)
class Frame:
    """A frame the decoder took off the line.

    ``start`` is the half-bit index of the transition that started its
    preamble hunt (the half bit after it) and ``stop`` the index after
    its last cell; ``end`` is
    ``eop`` at a start-of-idle, ``error`` at a violation (the frame is
    abandoned) and ``open`` where the stream ends inside it.
    """

    bits: tuple[int, ...]
    end: str
    start: int
    stop: int


def _cell(half_bits, index):
    if index + 1 >= len(half_bits):
        return None
    return (half_bits[index], half_bits[index + 1])


def _parse_at(half_bits, start, min_preamble_bits):
    """Try the frame whose hunt starts at the transition into half-bit
    ``start``: the frame and the index the hunt resumes from.

    The transition is taken for the first cell's mid-bit transition, so
    the first cell is the half bit before it, then it, and the cells follow
    from there every two half bits.
    """
    index = start - 1
    previous = None
    count = 0
    while True:
        cell = _cell(half_bits, index)
        if cell is None:
            return None, len(half_bits)
        if cell == (0, 1):
            bit = 1
        elif cell == (1, 0):
            bit = 0
        else:
            return None, index + 2
        if previous is None:
            if bit != 1:
                return None, index + 2
        elif bit == previous:
            if bit == 1 and count >= min_preamble_bits:
                index += 2
                break
            return None, index + 2
        previous = bit
        count += 1
        index += 2
    bits = []
    while True:
        cell = _cell(half_bits, index)
        if cell is None:
            return Frame(tuple(bits), "open", start, len(half_bits)), len(half_bits)
        if cell == (1, 0) or cell == (0, 1):
            bits.append(cell[1])
        else:
            return Frame(tuple(bits), "eop" if cell == (1, 1) else "error", start, index + 2), index + 2
        index += 2


def decode_stream(half_bits, min_preamble_bits=DEFAULTS["min_preamble_bits"]) -> list[Frame]:
    """Every frame in a stream of half-bit levels, in order.

    A hunt starts at each transition in turn; a frame is the preamble,
    SFD and data the rules above accept, ended by the start-of-idle or a
    violation, and the hunt resumes after it. Levels between frames that
    do not parse are silent.
    """
    half_bits = [int(level) for level in half_bits]
    if not 1 <= min_preamble_bits <= PREAMBLE_SFD_BITS - 2:
        raise ValueError(f"the preamble length is 1 to 62 bits, got {min_preamble_bits!r}")
    frames = []
    index = 1    # a hunt starts at a transition, and the earliest is into half-bit 1
    while index + 1 < len(half_bits):
        if half_bits[index - 1] == half_bits[index]:
            index += 1
            continue
        frame, index = _parse_at(half_bits, index, min_preamble_bits)
        if frame is not None:
            frames.append(frame)
    return frames


class TxStep(NamedTuple):
    """The transmitter in one clock cycle: the line level, the driver's enable, the jabber flag."""

    level: int
    en: int
    jabber: int


IDLE = TxStep(0, 0, 0)


def transmit(drive, params: Params = Params()) -> list[TxStep]:
    """The transmitter's output for every cycle of ``drive``.

    ``drive[k]`` is the ``(tx_valid, tx_bit)`` the clock edge that starts
    cycle ``k`` samples. Bit cells start at cycles that are multiples of
    the bit period, counting from the reset, and the frame the MAC offers
    is the cells whose starting edge sees ``tx_valid``: the preamble and
    SFD, then those bits, then the start-of-idle. Link pulses fill the
    idle cells on schedule, and the jabber rule cuts a frame off and holds
    the line idle for the release time. The result is the schedule read
    out cycle by cycle.
    """
    bit_cycles, half_cycles = params.bit_cycles, params.half_bit_cycles
    drive = [(int(valid), int(bit)) for valid, bit in drive]
    for valid, _ in drive:
        if valid not in (0, 1):
            raise ValueError("tx_valid is a flag")
    count = len(drive)
    out = [IDLE] * count
    period = params.nlp_period_cells
    width = params.cycles(params.nlp_width_ns)
    cutoff = params.cycles(params.jabber_cutoff_ns)
    release_cycles = params.cycles(params.jabber_release_ns)
    preamble = preamble_sfd_bits()

    def fill(first, last, step):
        for cycle in range(max(first, 0), min(last, count)):
            out[cycle] = step

    def cells(first, bits, limit):
        for offset, bit in enumerate(bits):
            cell = first + offset * bit_cycles
            fill(cell, min(cell + half_cycles, limit), TxStep(1 - bit, 1, 0))
            fill(cell + half_cycles, min(cell + bit_cycles, limit), TxStep(bit, 1, 0))

    cell, idle_from = 0, 0
    while cell * bit_cycles < count:
        if not drive[cell * bit_cycles][0]:
            if cell > idle_from and (cell - idle_from) % period == 0:
                fill(cell * bit_cycles, cell * bit_cycles + width, TxStep(1, 1, 0))
            cell += 1
            continue
        first = cell * bit_cycles
        data = 0
        while (cell + len(preamble) + data) * bit_cycles < count and drive[(cell + len(preamble) + data) * bit_cycles][0]:
            data += 1
        bits = preamble + [drive[(cell + len(preamble) + j) * bit_cycles][1] for j in range(data)]
        idle_at = first + len(bits) * bit_cycles
        cut_at = first + cutoff
        if cut_at <= idle_at:
            cells(first, bits, cut_at)
            last_request, released = cut_at, None
            for edge in range(cut_at + 1, count):
                if drive[edge][0]:
                    last_request = edge
                elif edge == last_request + release_cycles:
                    released = edge
                    break
            if released is None:
                fill(cut_at, count, TxStep(0, 0, 1))
                break
            fill(cut_at, released, TxStep(0, 0, 1))
            idle_from = released // bit_cycles
            cell = idle_from + 1
            continue
        cells(first, bits, count)
        high_end = idle_at + eop_high_half_bits(params) * half_cycles
        fill(idle_at, high_end, TxStep(1, 1, 0))
        idle_from = (high_end - 1) // bit_cycles
        fill(high_end, (idle_from + 1) * bit_cycles, IDLE)
        cell = idle_from + 1
    return out


def link_timeline(link_pulses, sfd_cycles, carrier_cycles, span, params: Params = Params()) -> list[tuple[int, int]]:
    """The ``(cycle, value)`` changes of ``link_up`` over ``span`` cycles.

    ``link_pulses`` are the cycles in which a link pulse is recognized,
    ``sfd_cycles`` the cycles in which an SFD is decoded and
    ``carrier_cycles`` the cycles of receive carrier. The link comes up at
    the ``link_pulses_to_up``-th pulse since it last went down, or at an
    SFD, and goes down ``link_fail_ns`` after the last of these.
    """
    pulses = set(link_pulses)
    activity = pulses | set(sfd_cycles) | set(carrier_cycles)
    needed = params.link_pulses_to_up
    fail = params.cycles(params.link_fail_ns)
    changes = []
    up, seen, last = False, 0, None
    for cycle in range(span):
        if cycle in pulses:
            seen = min(seen + 1, needed)
        if cycle in sfd_cycles:
            seen = needed
        if cycle in activity:
            last = cycle
        value = up
        if seen >= needed:
            value = True
        if up and cycle == last + fail + 1:
            value = False
            seen = 0
        if value != up:
            changes.append((cycle, int(value)))
            up = value
    return changes
