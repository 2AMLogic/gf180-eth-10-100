"""Golden model of IEEE 802.3 Clause 28 auto-negotiation: the link code
word, the fast link pulse (FLP) burst, the receiver's acceptance windows,
the match rules behind the acknowledge, priority resolution and parallel
detection.

Written as functions over pulse-time lists and word lists, with no
counters, shift registers or state machine in the RTL's shape, and sharing
no structure with ``rtl/eth_autoneg.v``, so a bench that compares the RTL
against it catches the RTL's mistakes rather than a shared one. Pure
standard library: importable inside and outside the simulator.

Sources for the rules, fixed here so a comparison is reviewable. The target
spec was not read against IEEE 802.3 (its header's convention): a value
marked **confirm** is taken from a public source, is recalled from the
standard without one, or is an engineering choice, and must be checked
against the standard before it is cited as the standard's.

Numbered tests below refer to UNH-IOL's *Clause 28 Auto-Negotiation State
Machine Base Page Exchange Test Suite*, v6.4.
https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/State_Machine_Suite/IEEE802.3_CL28_BPE_TestPlan_rev6.4.pdf

* **Timing base.** ``Params`` carries the timers in nanoseconds and the
  clock period, 20 ns: the spec's 50 MHz REF_CLK (row 8), provisionally.
  At the defaults a pulse is 5 cycles, a pulse position 3125, the clock
  pulse spacing 6250 and the burst period 800000.
* **Burst** (target spec section 6.4: 100 ns nominal pulse width, 125 us
  clock-pulse spacing +- 14 us with data pulses at 62.5 us, 17 to 33 pulses
  per burst, 16 ms +- 8 ms burst period). 33 pulse positions 62.5 us
  apart: 17 clock pulses with a data position between each pair, a pulse
  there for a 1 (UNH-IOL, "Clause 28 Auto-Negotiation" knowledge base:
  "17 ... positions corresponding to clock pulses and the 16 ... positions
  corresponding to data pulses"). The burst period is taken from the start
  of one burst to the start of the next.
* **Link code word** (Wikipedia, "Autonegotiation"; the register 4 layout of
  DP83848C SNLS266E and DP83822 SNLS505H; **confirm**). Data bit Dn is bit
  n of register 4 and D0 follows the first clock pulse: D4:D0 the selector
  (00001 for IEEE 802.3), D5 10BASE-T, D6 10BASE-T full duplex, D7
  100BASE-TX, D8 100BASE-TX full duplex, D13 remote fault, D14 acknowledge,
  D15 next page. The block sends bits 13:0 of its advertisement, the
  acknowledge bit of its own, and next page 0: a burst of its own has 17 to
  32 pulses, and 33 only arrive from a partner that sets next page.
* **Receive windows.** Clock pulse to clock pulse 111 to 139 us (the spec's
  125 us +- 14 us), both ends included. Clock pulse to data pulse 55.5 to
  69.5 us: section 6.4 gives the 62.5 us position and no tolerance; half
  the clock tolerance is used (UNH-IOL, as above: "the time between pulse
  positions is 62.5 us +- 7 us, and therefore 125 us +- 14 us between each
  clock pulse"; **confirm**). The standard's receiver is recalled to use
  wider detection timers than these transmit tolerances; accepting only the
  transmit windows is this block's choice (**confirm**). Intervals are
  measured in whole clock cycles between pulse starts.
* **A burst that is not a word** (**confirm**). A pulse outside both
  windows, a second data pulse in one interval, a pulse within the clock
  window's end of the 17th clock pulse, and a burst that ends with any
  number of clock pulses but 17 are rejected. After a pulse that breaks a
  window the receiver discards pulses until the line has been quiet for
  longer than the clock window's end. A normal link pulse is a burst of
  one clock pulse: rejected.
* **Acknowledge** (target spec section 6.4: acknowledge after three
  identical link code words; UNH-IOL, as above: "at least 3 complete,
  consecutive and consistent FLP bursts (ignoring the acknowledge bit)";
  **confirm** for the rest). ``ability match``: three consecutive words
  equal in every bit but D14; the block then sends D14 = 1. ``acknowledge
  match``: three consecutive words equal in every bit with D14 set.
  ``consistency match``: the word of the acknowledge match equals the word
  of the ability match, D14 aside. A rejected burst between two words
  breaks a run (**confirm**). UNH-IOL test 28.2.4 (p. 23) counts 6 to 8
  additional FLP bursts sent with D14 set after entry to COMPLETE ACKNOWLEDGE.
  The project selects ``ack_bursts`` = 8. The three received words that
  establish the match precede this count. A consistency failure restarts
  the exchange.
* **Priority** (DP83848C SNLS266E, "Auto-Negotiation Priority Resolution":
  100BASE-TX full duplex, 100BASE-TX half duplex, 10BASE-T full duplex,
  10BASE-T half duplex, highest first; **confirm**). The mode is the
  highest one both words hold. Words whose selector fields differ have no
  mode in common (**confirm**).
* **Parallel detection** (DP83848C SNLS266E, "Auto-Negotiation Parallel
  Detection": a partner without auto-negotiation is detected from its link
  signal, half duplex is assumed and bits 5 and 7 of the link partner
  ability register reflect the detected technology; **confirm**). With one
  technology's link ready after the wait time the partner's word is taken
  to be that technology's half duplex bit alone, 0x0080 or 0x0020, and the
  mode is resolved against the advertisement like any other, without a
  selector to compare: no link when that half duplex mode is not advertised
  (**confirm**). Both ready is a fault; neither is no detection.
* **Arbitration timers.** Section 6.4 gives none of them. Break link
  1.5 s (the standard's break_link_timer is 1200 to 1500 ms as quoted in
  the IEEE 802.3cg presentation mccarthy_3cg_01b_0519; DP83848C SNLS266E,
  "Auto-Negotiation Restart": about 1500 ms). All project defaults below
  and the break link time remain **confirm**.

  * ``autoneg_wait_ns`` = 750 ms. UNH-IOL test 28.3.2 (p. 46) gives 500 to
    1000 ms for a single link to remain ready in parallel detection.
    The block samples the 10/100 link-ready inputs at the end of the wait.
  * ``link_fail_inhibit_ns`` = 800 ms. UNH-IOL test 28.1.6 (p. 12,
    results a and b) gives 750 to 1000 ms for both 10BASE-T and 100BASE-TX
    to report link ready after resolution. The block restarts on expiry
    in LINK_CHECK if the resolved link is still down.
  * ``rx_idle_ns`` = 64 ms. The block breaks a match run after four
    nominal 16 ms burst periods without a valid word. UNH-IOL test
    28.2.11 (p. 35) gives 50 to 150 ms for ``nlp_test_max_timer``, from
    the end of one FLP burst to the start of the next. The previously
    recalled 50 to 75 ms range has no support in that test. Timing from
    the last decoded word and choosing four periods are project decisions.
* **Returning from the fault and from a wait without a ready link**
  (**confirm**, an engineering choice). After a parallel detection fault
  the block stays silent for the break link time and tries again; a word
  received during the wait returns it to ability detect.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

CLOCK_PULSES = 17
DATA_BITS = 16
#: pulse positions of a burst: a data position between each pair of clock pulses
POSITIONS = CLOCK_PULSES + DATA_BITS

SELECTOR_MASK = 0x001F
SELECTOR_802_3 = 0x0001
T10_HALF = 1 << 5
T10_FULL = 1 << 6
TX_HALF = 1 << 7
TX_FULL = 1 << 8
REMOTE_FAULT = 1 << 13
ACK = 1 << 14
NEXT_PAGE = 1 << 15
#: the bits of register 4 that go on the wire as they are
ADVERTISED_MASK = 0x3FFF
#: eth_mdio.v forces bit 12 of register 5 to 0
PARTNER_REGISTER_MASK = 0xEFFF

DEFAULTS = dict(
    clk_period_ns=20,
    flp_width_ns=100,
    flp_position_ns=62_500,
    flp_burst_ns=16_000_000,
    rx_clock_min_ns=111_000,
    rx_clock_max_ns=139_000,
    rx_data_min_ns=55_500,
    rx_data_max_ns=69_500,
    rx_idle_ns=64_000_000,
    break_link_ns=1_500_000_000,
    autoneg_wait_ns=750_000_000,
    link_fail_inhibit_ns=800_000_000,
    ack_bursts=8,
)
TIMERS = tuple(name for name in DEFAULTS if name.endswith("_ns") and name != "clk_period_ns")


class Mode(NamedTuple):
    """A technology and duplex: what the block enables."""

    speed: int          #: 10 or 100, in Mb/s
    full_duplex: bool


#: the modes, highest priority first, each with its technology ability bit
PRIORITY = (
    (Mode(100, True), TX_FULL),
    (Mode(100, False), TX_HALF),
    (Mode(10, True), T10_FULL),
    (Mode(10, False), T10_HALF),
)
#: what parallel detection reports as the partner's word, by speed
PARALLEL_WORD = {100: TX_HALF, 10: T10_HALF}
FAULT = "fault"


@dataclass(frozen=True)
class Params:
    """The timers of the block in nanoseconds, as its parameters give them."""

    clk_period_ns: int = DEFAULTS["clk_period_ns"]
    flp_width_ns: int = DEFAULTS["flp_width_ns"]
    flp_position_ns: int = DEFAULTS["flp_position_ns"]
    flp_burst_ns: int = DEFAULTS["flp_burst_ns"]
    rx_clock_min_ns: int = DEFAULTS["rx_clock_min_ns"]
    rx_clock_max_ns: int = DEFAULTS["rx_clock_max_ns"]
    rx_data_min_ns: int = DEFAULTS["rx_data_min_ns"]
    rx_data_max_ns: int = DEFAULTS["rx_data_max_ns"]
    rx_idle_ns: int = DEFAULTS["rx_idle_ns"]
    break_link_ns: int = DEFAULTS["break_link_ns"]
    autoneg_wait_ns: int = DEFAULTS["autoneg_wait_ns"]
    link_fail_inhibit_ns: int = DEFAULTS["link_fail_inhibit_ns"]
    ack_bursts: int = DEFAULTS["ack_bursts"]

    def __post_init__(self):
        period = self.clk_period_ns
        if not isinstance(period, int) or isinstance(period, bool) or period <= 0:
            raise ValueError(f"the clock period must be a positive number of nanoseconds, got {period!r}")
        for name in TIMERS:
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0 or value % period:
                raise ValueError(f"{name} must be a positive multiple of the clock period, got {value!r}")
        if self.flp_width_ns >= self.flp_position_ns:
            raise ValueError("a pulse must end before the next pulse position")
        if self.flp_burst_ns % self.flp_position_ns or self.flp_burst_ns // self.flp_position_ns <= POSITIONS:
            raise ValueError(f"the burst period must be a whole number of pulse positions, more than {POSITIONS}")
        if not self.rx_data_min_ns <= self.rx_data_max_ns < self.rx_clock_min_ns <= self.rx_clock_max_ns:
            raise ValueError("the data window must lie below the clock window and neither may be empty")
        if not self.rx_data_min_ns <= self.flp_position_ns <= self.rx_data_max_ns:
            raise ValueError("the pulse position must lie inside the data window")
        if not self.rx_clock_min_ns <= 2 * self.flp_position_ns <= self.rx_clock_max_ns:
            raise ValueError("the clock pulse spacing must lie inside the clock window")
        if self.rx_idle_ns <= self.flp_burst_ns:
            raise ValueError("the idle time must be longer than a burst period")
        if not isinstance(self.ack_bursts, int) or isinstance(self.ack_bursts, bool) or self.ack_bursts < 1:
            raise ValueError(f"at least one acknowledge burst is needed, got {self.ack_bursts!r}")

    def cycles(self, name: str) -> int:
        """A timer in clock cycles."""
        return getattr(self, name) // self.clk_period_ns

    @property
    def clock_spacing_ns(self) -> int:
        """Clock pulse to clock pulse: two pulse positions."""
        return 2 * self.flp_position_ns

    @property
    def burst_length_ns(self) -> int:
        """First pulse start to last pulse start of a burst."""
        return (POSITIONS - 1) * self.flp_position_ns


def data_bits(word: int) -> list[int]:
    """The 16 data bits of a link code word in wire order: D0 first."""
    return [(word >> index) & 1 for index in range(DATA_BITS)]


def word_of(bits) -> int:
    """The link code word of 16 data bits in wire order."""
    bits = list(bits)
    if len(bits) != DATA_BITS or any(bit not in (0, 1) for bit in bits):
        raise ValueError(f"a link code word is {DATA_BITS} bits, got {bits!r}")
    return sum(bit << index for index, bit in enumerate(bits))


def transmitted_word(advertisement: int, ack: bool) -> int:
    """What the block sends for register 4: bits 13:0 as they are, its own
    acknowledge bit, and next page 0."""
    return (advertisement & ADVERTISED_MASK) | (ACK if ack else 0)


def pulse_count(word: int) -> int:
    """Pulses in the burst of ``word``: 17 clock pulses and one per 1."""
    return CLOCK_PULSES + sum(data_bits(word))


def spaced_burst(word: int, clock_gaps, data_gaps) -> list[int]:
    """Pulse start times of a burst of ``word`` from its first pulse, with
    clock pulse k + 1 ``clock_gaps[k]`` after clock pulse k and the data
    pulse of bit k, when it is 1, ``data_gaps[k]`` after clock pulse k."""
    clock_gaps, data_gaps = list(clock_gaps), list(data_gaps)
    if len(clock_gaps) != DATA_BITS or len(data_gaps) != DATA_BITS:
        raise ValueError(f"a burst has {DATA_BITS} clock intervals")
    times, clock = [0], 0
    for bit, clock_gap, data_gap in zip(data_bits(word), clock_gaps, data_gaps):
        if bit:
            times.append(clock + data_gap)
        clock += clock_gap
        times.append(clock)
    return times


def burst_pulses(word: int, params: Params) -> list[int]:
    """Pulse start times of the block's own burst of ``word``, in
    nanoseconds from its first pulse: every pulse on its position."""
    return spaced_burst(word, [params.clock_spacing_ns] * DATA_BITS, [params.flp_position_ns] * DATA_BITS)


def split_bursts(times, quiet: int) -> list[list[int]]:
    """``times`` cut into bursts wherever two pulses are more than ``quiet``
    apart."""
    bursts: list[list[int]] = []
    for time in times:
        if bursts and time - bursts[-1][-1] <= quiet:
            bursts[-1].append(time)
        else:
            bursts.append([time])
    return bursts


def received(pulse_times, params: Params) -> list[int | None]:
    """What the receiver makes of pulses starting at ``pulse_times`` (clock
    cycles, ascending): one entry per burst it ends, the link code word or
    ``None`` for a rejected burst, in order."""
    clock_low, clock_high = params.cycles("rx_clock_min_ns"), params.cycles("rx_clock_max_ns")
    data_low, data_high = params.cycles("rx_data_min_ns"), params.cycles("rx_data_max_ns")
    times = list(pulse_times)
    if any(later <= earlier for earlier, later in zip(times, times[1:])):
        raise ValueError("pulse times must ascend")
    results: list[int | None] = []
    index = 0
    while index < len(times):
        clock = times[index]          # the last clock pulse
        bits: list[int] = []
        data_pulse = broken = False
        index += 1
        while index < len(times) and times[index] - clock <= clock_high:
            gap = times[index] - clock
            more = len(bits) < DATA_BITS      # the 17th clock pulse has not come
            if more and data_low <= gap <= data_high and not data_pulse:
                data_pulse = True
            elif more and clock_low <= gap <= clock_high:
                bits.append(int(data_pulse))
                data_pulse = False
                clock = times[index]
            else:
                broken = True
                break
            index += 1
        if broken:
            # Everything up to the next quiet stretch goes with the burst.
            index += 1
            while index < len(times) and times[index] - times[index - 1] <= clock_high:
                index += 1
            results.append(None)
        elif len(bits) == DATA_BITS:
            results.append(word_of(bits))
        else:
            results.append(None)
    return results


def _run_end(words, same) -> int | None:
    """Index of the first word that completes three consecutive entries for
    which ``same`` holds pairwise; ``None`` entries (rejected bursts) never
    belong to a run."""
    for index in range(2, len(words)):
        first, second, third = words[index - 2:index + 1]
        if None not in (first, second, third) and same(first, second) and same(second, third):
            return index
    return None


def ability_match_index(words) -> int | None:
    """Index of the word that completes the first ability match: three
    consecutive words equal in every bit but the acknowledge bit."""
    return _run_end(list(words), lambda one, other: (one ^ other) & ~ACK & 0xFFFF == 0)


def acknowledge_match_index(words) -> int | None:
    """Index of the word that completes the first acknowledge match: three
    consecutive equal words with the acknowledge bit set."""
    return _run_end(list(words), lambda one, other: one == other and bool(one & ACK))


def consistent(ability_word: int, acknowledge_word: int) -> bool:
    """The consistency match: the two words are equal, the acknowledge bit
    aside."""
    return (ability_word ^ acknowledge_word) & ~ACK & 0xFFFF == 0


def resolve(local_word: int, partner_word: int, parallel: bool = False) -> Mode | None:
    """The highest priority mode both words hold, or ``None``. Words with
    different selector fields have nothing in common; parallel detection
    (``parallel``) has no selector to compare."""
    if not parallel and (local_word ^ partner_word) & SELECTOR_MASK:
        return None
    for mode, bit in PRIORITY:
        if local_word & partner_word & bit:
            return mode
    return None


def parallel_detection(ready_100: bool, ready_10: bool):
    """What parallel detection concludes when the wait ends: the partner's
    word for the one technology whose link is ready, ``FAULT`` for both, or
    ``None`` for neither."""
    if ready_100 and ready_10:
        return FAULT
    if ready_100:
        return PARALLEL_WORD[100]
    if ready_10:
        return PARALLEL_WORD[10]
    return None


def partner_register(word: int) -> int:
    """Register 5 as eth_mdio.v returns it for a partner's word."""
    return word & PARTNER_REGISTER_MASK
