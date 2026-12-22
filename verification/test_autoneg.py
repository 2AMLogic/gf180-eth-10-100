"""cocotb testbench for ``rtl/eth_autoneg.v``, IEEE 802.3 Clause 28
auto-negotiation, through its test-only top ``verification/autoneg_tb.v``.

The claims under test, each against ``autoneg_model.py`` -- a model written
from the burst format and the negotiation rules that shares no structure
with the RTL -- and against literals written out here:

- every burst the block sends has the model's pulses, start for start and
  width for width, for one-hot, extreme and pseudorandom advertisement
  words, and bursts start one burst period apart;
- an instance whose section 6.4 timers are the module's defaults sends 100 ns
  pulses, clock pulses 125 us apart, data pulses 62.5 us after their clock
  pulse, 17 pulses plus one per 1, and bursts 16 ms apart, and its receiver
  takes bursts at both ends of the 111 to 139 us and 55.5 to 69.5 us
  windows and rejects a pulse one clock cycle outside either;
- the receiver takes a burst at every inclusive window end, rejects the
  first representable time outside each, a burst of 16 or 18 clock pulses,
  a second data pulse and a pulse after the last clock pulse, takes a
  normal link pulse for nothing, and recovers on the next burst;
- the block acknowledges after three identical words and not after two or
  with a changed third; the acknowledge bit is ignored for that match and
  required for the next; an acknowledge match on another word restarts
  instead of completing; a rejected burst breaks a run; the acknowledge
  count is sent exactly; all of it seen on the wire and on the match
  outputs, with no link selected;
- two instances back to back resolve every pair of the 15 non-empty
  advertisements over the four modes to the model's mode, at both ends,
  and to no link where the pair has nothing in common;
- against a partner that sends no bursts, one ready link gives that speed
  at half duplex after the wait time and two give the fault;
- a 10BASE-T link monitor that takes fast link pulses for link pulses does
  not turn an exchange into a parallel detection;
- through ``rtl/eth_mdio.v`` at 2.5 and 20 MHz MDC, registers 1, 5 and 6
  report the result with their latches, register 4 sets what is sent and
  register 0 restarts, resets and disables the negotiation;
- a restart, a reset and a disable clear every result at once, so nothing
  of an earlier exchange can pass for a fresh one.

The top generates the 50 MHz clock itself; the bench drives its inputs
around falling edges and waits on events rather than on every cycle, which
is what lets one test run 18 ms at the default timers. Nothing here claims a
spec row as met.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-autoneg.json``), not a
pytest module.
"""

import random

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, SimTimeoutError, Timer, ValueChange, with_timeout
from cocotb.types import Logic
from cocotb.utils import get_sim_time

import autoneg_model as model
import mdio_model

#: the clock ``autoneg_tb.v`` generates: the spec's 50 MHz REF_CLK (row 8)
CLK_NS = 20
SEED = 20261223
#: the shortened timers of ``u_a`` and ``u_b`` in ``autoneg_tb.v``
SCALED = model.Params(
    clk_period_ns=20, flp_width_ns=40, flp_position_ns=160, flp_burst_ns=7_680,
    rx_clock_min_ns=280, rx_clock_max_ns=360, rx_data_min_ns=140, rx_data_max_ns=180,
    rx_idle_ns=30_720, break_link_ns=38_400, autoneg_wait_ns=46_080, link_fail_inhibit_ns=61_440,
)
#: ``u_def``: the module's own section 6.4 timers
DEFAULT = model.Params()
BURST = SCALED.cycles("flp_burst_ns")            # 384 cycles from burst start to burst start
#: cycles from a burst's first pulse to the end of its last
BURST_LENGTH = (SCALED.burst_length_ns + SCALED.flp_width_ns) // CLK_NS
#: the bench's own burst period when it plays the partner: a burst and a quiet line
PARTNER_PERIOD = 320
#: the fixture identity ``autoneg_tb.v`` gives the management slave
PHY_ADDR = 0b00011
MDC_PERIODS_NS = (400, 50)
ACK = model.ACK

#: ``an_state``
DISABLED, TX_DISABLE, ABILITY, ACK_DETECT, COMPLETE, LINK_CHECK, LINK_GOOD, PD_WAIT, PD_FAULT = range(9)

INPUTS = (
    "rst_n", "d_rst_n", "d_run", "mdio_sel", "mdc", "a_control_in", "a_adv_in", "a_phy_reset_in", "a_restart_in",
    "b_control", "b_adv", "b_restart", "link_en", "pma_en", "naive_en", "a_rx_drive", "b_rx_drive",
    "a_ready_100_in", "a_ready_10_in", "b_ready_100_in", "b_ready_10_in",
    "d_control", "d_adv", "d_restart", "d_rx_pulse", "d_ready_100", "d_ready_10",
)
#: the four modes' ability bits, lowest priority first
ABILITY_BITS = (model.T10_HALF, model.T10_FULL, model.TX_HALF, model.TX_FULL)
#: (advertisement of u_a, of u_b, the mode: speed and full duplex) written out by hand
LITERAL_PAIRS = [
    (0x01E1, 0x01E1, (100, True)),
    (0x01E1, 0x00E1, (100, False)),
    (0x00C1, 0x00C1, (100, False)),    # 100BASE-TX half duplex outranks 10BASE-T full duplex
    (0x00E1, 0x0161, (10, True)),
    (0x0121, 0x00A1, (10, False)),
    (0x0101, 0x00E1, None),
    (0x0021, 0x0041, None),
]


def now() -> int:
    return int(get_sim_time("ns"))


async def cycles(count):
    await Timer(count * CLK_NS, "ns")


async def start(dut, *, a_control=0x1000, a_adv=0x01E1, b_control=0x1000, b_adv=0x01E1, link=0, pma=0, mdio=0):
    """Every input at rest, a reset of the pair and the management slave,
    and the bench left just after a falling edge of clk. ``u_def`` stays in
    reset."""
    for name in INPUTS:
        getattr(dut, name).value = 0
    dut.a_control_in.value = a_control
    dut.a_adv_in.value = a_adv
    dut.b_control.value = b_control
    dut.b_adv.value = b_adv
    dut.link_en.value = link
    dut.pma_en.value = pma
    dut.mdio_sel.value = mdio
    await FallingEdge(dut.clk)
    await cycles(4)
    dut.rst_n.value = 1


async def wait_for(dut, signal, value, limit, what):
    """Wait until ``signal`` is ``value``, at most ``limit`` cycles, and
    return just after the next falling edge of clk."""
    deadline = now() + limit * CLK_NS
    while int(signal.value) != value:
        left = deadline - now()
        assert left > 0, f"{what}: not within {limit} cycles"
        try:
            await with_timeout(ValueChange(signal), left, "ns")
        except SimTimeoutError:
            raise AssertionError(f"{what}: not within {limit} cycles") from None
    await FallingEdge(dut.clk)


async def pulse(signal):
    """One clk cycle of 1 on a bench input."""
    signal.value = 1
    await cycles(1)
    signal.value = 0


class PulseLog:
    """Every pulse of a line as (start, width) in nanoseconds."""

    def __init__(self, signal):
        self.signal = signal
        self.pulses = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await RisingEdge(self.signal)
            begin = now()
            await FallingEdge(self.signal)
            self.pulses.append((begin, now() - begin))

    def bursts(self, params, begin=0, end=None):
        """The bursts whose first pulse starts from ``begin`` to ``end``, as
        lists of pulse starts."""
        bursts = model.split_bursts([start for start, _ in self.pulses], params.rx_clock_max_ns)
        return [burst for burst in bursts if burst[0] >= begin and (end is None or burst[0] < end)]

    def words(self, params, begin=0, end=None):
        """What the model's receiver makes of each burst in the window."""
        decoded = []
        for burst in self.bursts(params, begin, end):
            verdict = model.received([start // CLK_NS for start in burst], params)
            decoded.append(verdict[0] if len(verdict) == 1 else None)
        return decoded


class WordLog:
    """Every link code word a receiver reports, with its time."""

    def __init__(self, valid, word):
        self.valid, self.word = valid, word
        self.words = []
        self.times = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await RisingEdge(self.valid)
            await ReadOnly()
            self.words.append(int(self.word.value))
            self.times.append(now())


class Rises:
    """How often a level rose."""

    def __init__(self, signal):
        self.signal = signal
        self.count = 0
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await RisingEdge(self.signal)
            self.count += 1


class StateLog:
    """Every arbitration state an instance enters, with its time."""

    def __init__(self, signal):
        self.signal = signal
        self.states = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await ValueChange(self.signal)
            await ReadOnly()
            self.states.append((now(), int(self.signal.value)))

    def since(self, begin):
        return [state for time, state in self.states if time >= begin]

    def entered(self, state, begin=0):
        """When ``state`` was last entered."""
        times = [time for time, value in self.states if value == state and time >= begin]
        assert times, f"state {state} was not entered"
        return times[-1]


def nominal(word, params):
    """The model's burst of ``word`` as pulse starts in clock cycles."""
    return [time // params.clk_period_ns for time in model.burst_pulses(word, params)]


async def send_pulses(signal, times, params, width=None):
    """Pulses on a receive line starting ``times`` cycles from now, each
    ``width`` cycles (the pulse width of ``params`` unless given)."""
    width = params.cycles("flp_width_ns") if width is None else width
    at = 0
    for time in times:
        if time > at:
            await cycles(time - at)
        signal.value = 1
        await cycles(width)
        signal.value = 0
        at = time + width


#: a burst of 16 clock pulses: no word
MALFORMED = "malformed"


async def partner_sends(signal, words, params=SCALED, period=PARTNER_PERIOD):
    """The bench as link partner: one burst per word, ``period`` cycles
    apart, returning a quiet stretch after the last one."""
    for word in words:
        begin = now()
        times = [16 * index for index in range(16)] if word == MALFORMED else nominal(word, params)
        await send_pulses(signal, times, params)
        await Timer(begin + period * CLK_NS - now(), "ns")


def mode_of(dut, side):
    """What an instance enables: (speed, full duplex), or ``None``."""
    if not int(getattr(dut, f"{side}_mode_valid").value):
        return None
    speed = 100 if int(getattr(dut, f"{side}_speed_100").value) else 10
    return (speed, bool(int(getattr(dut, f"{side}_full_duplex").value)))


def expected_mode(local, partner, parallel=False):
    mode = model.resolve(local, partner, parallel)
    return None if mode is None else (mode.speed, mode.full_duplex)


def results(dut, side):
    """The result levels of an instance, as register values would show them."""
    return dict(
        link_up=int(getattr(dut, f"{side}_link_up").value),
        an_complete=int(getattr(dut, f"{side}_an_complete").value),
        lp_ability=int(getattr(dut, f"{side}_lp_ability").value),
        lp_an_able=int(getattr(dut, f"{side}_lp_an_able").value),
        lp_np_able=int(getattr(dut, f"{side}_lp_np_able").value),
        page_received=int(getattr(dut, f"{side}_page_received").value),
        pd_fault=int(getattr(dut, f"{side}_pd_fault").value),
    )


CLEARED = dict(link_up=0, an_complete=0, lp_ability=0, lp_an_able=0, lp_np_able=0, page_received=0, pd_fault=0)


@cocotb.test()
async def test_transmitted_bursts_match_the_model_pulse_for_pulse(dut):
    """Every burst of u_a in ability detect, for one-hot, extreme and
    pseudorandom advertisement words changed between bursts: each pulse
    starts where the model's schedule puts it and lasts the pulse width,
    the bursts start one burst period apart, and literal positions hold
    for the all-zero word and for D0 alone."""
    rng = random.Random(SEED)
    words = [0x0000, 0x0001, 0x3FFF, 0x01E1, 0x1555, 0x2AAA, 0x2000]
    words += [1 << index for index in range(1, 13)]
    words += [rng.randrange(0x4000) for _ in range(12)]
    await start(dut, a_adv=words[0])
    log = PulseLog(dut.a_flp_pulse)
    for upcoming in words[1:] + [0]:
        await with_timeout(RisingEdge(dut.a_flp_pulse), 2 * SCALED.break_link_ns, "ns")
        # The burst under way keeps its word; the next one takes the new word.
        await cycles(300)
        await FallingEdge(dut.clk)
        dut.a_adv_in.value = upcoming
    await cycles(40)
    widths = dict(log.pulses)
    bursts = log.bursts(SCALED)
    assert len(bursts) == len(words), f"{len(bursts)} bursts for {len(words)} words"
    for index, (word, burst) in enumerate(zip(words, bursts)):
        offsets = [start - burst[0] for start in burst]
        schedule = model.burst_pulses(model.transmitted_word(word, ack=False), SCALED)
        assert offsets == schedule, (
            f"burst {index}, word {word:#06x}: pulses at {offsets} ns, the model's schedule is {schedule}"
        )
        assert len(burst) == model.pulse_count(word) == 17 + bin(word).count("1")
        assert {widths[start] for start in burst} == {SCALED.flp_width_ns}, f"burst {index}: pulse widths"
        assert model.received([start // CLK_NS for start in burst], SCALED) == [word], f"burst {index} does not decode"
    periods = {later[0] - earlier[0] for earlier, later in zip(bursts, bursts[1:])}
    assert periods == {SCALED.flp_burst_ns}, f"burst starts {periods} ns apart, the model's schedule is {SCALED.flp_burst_ns}"
    # Literals: 17 clock pulses 16 cycles apart, and D0 one position after the first.
    assert [start - bursts[0][0] for start in bursts[0]] == [320 * index for index in range(17)]
    assert [start - bursts[1][0] for start in bursts[1]] == [0, 160] + [320 * index for index in range(1, 17)]
    assert len(bursts[2]) == 31 and len(bursts[0]) == 17


@cocotb.test()
async def test_the_default_timers_are_section_6_4(dut):
    """u_def, whose section 6.4 timers are the module's defaults: 100 ns
    pulses, 17 clock pulses 125 us apart, a data pulse 62.5 us after its
    clock pulse for every 1, 22 pulses for 0x01E1 and 31 for 0x3FFF, and
    16 ms from burst to burst -- all literals. Its receiver meanwhile takes
    bursts at both ends of the 111 to 139 us and 55.5 to 69.5 us windows
    and rejects a pulse 20 ns outside either."""
    await start(dut)
    await RisingEdge(dut.clk)
    edge = now()
    await RisingEdge(dut.clk)
    assert now() - edge == 20, f"the clock period is {now() - edge} ns, not the 20 ns of 50 MHz"
    await FallingEdge(dut.clk)
    dut.d_run.value = 1
    dut.d_control.value = 0x1000
    dut.d_adv.value = 0x01E1
    await cycles(4)
    dut.d_rst_n.value = 1
    log = PulseLog(dut.d_flp_pulse)
    heard = WordLog(dut.d_rx_word_valid, dut.d_rx_word)

    # The receive side: (word, clock gaps in ns, data gaps in ns, taken?)
    one_off = lambda base, index, value: [value if k == index else base for k in range(16)]
    stimuli = [
        (0x45E1, [111_000] * 16, [55_500] * 16, True),
        (0x8A52, [139_000] * 16, [69_500] * 16, True),
        (0x0FF0, one_off(125_000, 9, 139_020), [62_500] * 16, False),
        (0x1234, one_off(125_000, 3, 110_980), [62_500] * 16, False),
        (0xFFFF, [125_000] * 16, one_off(62_500, 5, 55_480), False),
        (0xFFFE, [125_000] * 16, one_off(62_500, 12, 69_520), False),
        (0xC3A5, [125_000] * 16, [62_500] * 16, True),
    ]

    async def partner():
        sent = []
        for word, clock_gaps, data_gaps, _ in stimuli:
            await FallingEdge(dut.clk)
            base = now() // CLK_NS
            times = [time // CLK_NS for time in model.spaced_burst(word, clock_gaps, data_gaps)]
            sent += [base + time for time in times]
            await send_pulses(dut.d_rx_pulse, times, DEFAULT)
            await cycles(10_000)        # 200 us of quiet: longer than the clock window
        return sent

    driver = cocotb.start_soon(partner())
    await with_timeout(RisingEdge(dut.d_flp_pulse), 1, "ms")
    await Timer(8, "ms")
    await FallingEdge(dut.clk)
    dut.d_adv.value = 0x3FFF
    await Timer(11, "ms")
    sent = await driver

    assert {width for _, width in log.pulses} == {100}, "a pulse is not 100 ns wide"
    bursts = log.bursts(DEFAULT)
    assert len(bursts) == 2, f"{len(bursts)} bursts in 19 ms"
    for burst, word, count in zip(bursts, (0x01E1, 0x3FFF), (22, 31)):
        offsets = [start - burst[0] for start in burst]
        ones = [index for index in range(16) if word >> index & 1]
        literal = sorted([125_000 * index for index in range(17)] + [125_000 * index + 62_500 for index in ones])
        assert offsets == literal, f"word {word:#06x}: pulses at {offsets} ns, section 6.4 puts them at {literal}"
        assert offsets == model.burst_pulses(word, DEFAULT), "the model's schedule differs"
        assert len(burst) == count
    assert bursts[1][0] - bursts[0][0] == 16_000_000, f"bursts {bursts[1][0] - bursts[0][0]} ns apart, not 16 ms"

    taken = [word for word, _, _, accepted in stimuli if accepted]
    assert heard.words == taken, f"the receiver took {[hex(w) for w in heard.words]}, the windows admit {[hex(w) for w in taken]}"
    modelled = [word for word in model.received(sent, DEFAULT) if word is not None]
    assert modelled == taken, "the model disagrees with the literal windows"
    assert int(dut.d_state.value) == ABILITY and int(dut.d_ability_match.value) == 0
    await FallingEdge(dut.clk)
    dut.d_rst_n.value = 0
    await cycles(2)
    dut.d_run.value = 0


@cocotb.test()
async def test_the_receiver_takes_the_window_ends_and_rejects_the_first_time_outside(dut):
    """u_a's receiver alone (negotiation disabled), intervals in clock
    cycles: clock pulses 14 to 18 apart and data pulses 7 to 9 after their
    clock pulse make a word; 13, 19, 6 or 10 in any one interval do not, nor
    do 16 or 18 clock pulses, two data pulses in an interval, a pulse after
    the 17th clock pulse, or link pulses one burst period apart. A marker
    burst after every case is taken."""
    await start(dut, a_control=0x0000)
    heard = WordLog(dut.a_rx_word_valid, dut.a_rx_word)
    marker = 0x8001
    even = lambda value: [value] * 16
    one_off = lambda base, index, value: [value if k == index else base for k in range(16)]
    cases = [
        ("on the positions", model.spaced_burst(0x01E1, even(16), even(8)), [0x01E1]),
        ("clock pulses 14 apart, data 7 after", model.spaced_burst(0xA5C3, even(14), even(7)), [0xA5C3]),
        ("clock pulses 18 apart, data 9 after", model.spaced_burst(0x5A3C, even(18), even(9)), [0x5A3C]),
        ("both ends mixed", model.spaced_burst(0xFFFF, [14, 18] * 8, [9, 7] * 8), [0xFFFF]),
        ("33 pulses", model.spaced_burst(0xFFFF, even(16), even(8)), [0xFFFF]),
        ("17 pulses", model.spaced_burst(0x0000, even(16), even(8)), [0x0000]),
    ]
    for index in (0, 7, 15):
        cases += [
            (f"clock gap {index} of 13", model.spaced_burst(0xFFFF, one_off(16, index, 13), even(8)), []),
            (f"clock gap {index} of 19", model.spaced_burst(0x0000, one_off(16, index, 19), even(8)), []),
            (f"data gap {index} of 6", model.spaced_burst(0xFFFF, even(16), one_off(8, index, 6)), []),
            (f"data gap {index} of 10", model.spaced_burst(0xFFFF, even(16), one_off(8, index, 10)), []),
        ]
    whole = model.spaced_burst(0x0000, even(16), even(8))
    cases += [
        ("16 clock pulses", whole[:-1], []),
        ("18 clock pulses", whole + [whole[-1] + 16], []),
        ("two one-cycle data pulses in an interval", sorted(whole + [16 * 4 + 7, 16 * 4 + 9]), []),
        ("a pulse after the last clock pulse", whole + [whole[-1] + 8], []),
        ("link pulses a burst period apart", [BURST * index for index in range(6)], []),
        ("one link pulse", [0], []),
    ]
    for name, times, expected in cases:
        await FallingEdge(dut.clk)
        heard.words.clear()
        # Two pulses inside the three-cycle data window need one-cycle pulses.
        await send_pulses(dut.a_rx_drive, times, SCALED, width=1 if "one-cycle" in name else None)
        await cycles(40)
        await send_pulses(dut.a_rx_drive, nominal(marker, SCALED), SCALED)
        await cycles(40)
        assert heard.words == expected + [marker], (
            f"{name}: the receiver took {[hex(w) for w in heard.words]}, "
            f"the windows admit {[hex(w) for w in expected + [marker]]}"
        )
        modelled = [word for word in model.received(times, SCALED) if word is not None]
        assert modelled == expected, f"{name}: the model takes {modelled}"
    assert int(dut.a_state.value) == DISABLED and int(dut.a_flp_pulse.value) == 0


@cocotb.test()
async def test_acknowledge_follows_three_identical_code_words(dut):
    """The bench as u_a's partner, with no link ever selected. Two
    identical words and a changed third draw no acknowledge; the third of
    three does, on the wire. Acknowledging words that differ from the word
    acknowledged restart the exchange. The acknowledge bit is ignored for
    the first match and required three times running for the second; then
    exactly the acknowledge count of bursts goes out. A rejected burst
    breaks a run, and a partner that falls silent restarts the exchange.
    The partner sets next page: that is reported, and no next page is sent."""
    local = 0x01E1
    word, other = 0x85E1, 0x85A1
    plain, acked = model.transmitted_word(local, ack=False), model.transmitted_word(local, ack=True)
    await start(dut, a_adv=local)
    sent = PulseLog(dut.a_flp_pulse)
    states = StateLog(dut.a_state)
    heard = WordLog(dut.a_rx_word_valid, dut.a_rx_word)
    acknowledge_matches, consistency_matches = Rises(dut.a_acknowledge_match), Rises(dut.a_consistency_match)
    limit = SCALED.cycles("break_link_ns") + 20
    await wait_for(dut, dut.a_state, ABILITY, limit, "ability detect after reset")
    began = now()

    # Two identical words, then a changed third: no acknowledge.
    await partner_sends(dut.a_rx_drive, [word, word])
    assert int(dut.a_state.value) == ABILITY and int(dut.a_ability_match.value) == 0, "acknowledged after two words"
    await partner_sends(dut.a_rx_drive, [other])
    assert int(dut.a_state.value) == ABILITY and int(dut.a_ability_match.value) == 0, "acknowledged a changed third word"
    assert int(dut.a_lp_an_able.value) == 0
    await partner_sends(dut.a_rx_drive, [other])
    assert int(dut.a_state.value) == ABILITY
    unacknowledged = now()
    # The third identical word: acknowledge.
    await partner_sends(dut.a_rx_drive, [other])
    assert int(dut.a_state.value) == ACK_DETECT and int(dut.a_ability_match.value) == 1, "no acknowledge after three identical words"
    assert int(dut.a_lp_an_able.value) == 1 and int(dut.a_acknowledge_match.value) == 0
    assert model.ability_match_index([word, word, other, other, other]) == 4
    acknowledging = now()
    # Three acknowledging words that are not the word acknowledged: restart.
    mismatch = other ^ model.T10_HALF
    await partner_sends(dut.a_rx_drive, [mismatch | ACK] * 3)
    assert int(dut.a_state.value) == TX_DISABLE, "an inconsistent acknowledge did not restart the exchange"
    restarted = states.entered(TX_DISABLE, began)
    assert states.since(began) == [ACK_DETECT, TX_DISABLE], f"states {states.since(began)}"
    assert (acknowledge_matches.count, consistency_matches.count) == (1, 0), "the acknowledge match was taken for consistent"
    assert results(dut, "a") == CLEARED and mode_of(dut, "a") is None
    before = sent.words(SCALED, began, unacknowledged)
    assert before and set(before) == {plain}, f"before three identical words u_a sent {before}: acknowledged early"
    after = sent.words(SCALED, acknowledging, restarted - BURST_LENGTH * CLK_NS)
    assert after and set(after) == {acked}, f"after three identical words u_a sent {after}: no acknowledge bit"

    # The acknowledge bit: ignored for the ability match, required for the next.
    await wait_for(dut, dut.a_state, ABILITY, limit, "ability detect after the restart")
    assert sent.bursts(SCALED, restarted, now() - 2 * CLK_NS) == [], "bursts during the break link time"
    began = now()
    await partner_sends(dut.a_rx_drive, [word, word | ACK, word])
    assert int(dut.a_state.value) == ACK_DETECT, "the acknowledge bit took part in the ability match"
    await partner_sends(dut.a_rx_drive, [word | ACK, word | ACK, word, word | ACK, word | ACK])
    assert int(dut.a_state.value) == ACK_DETECT and int(dut.a_acknowledge_match.value) == 0, "completed on two acknowledging words"
    assert int(dut.a_page_received.value) == 0
    await partner_sends(dut.a_rx_drive, [word | ACK])
    assert int(dut.a_state.value) == COMPLETE and int(dut.a_page_received.value) == 1
    assert (acknowledge_matches.count, consistency_matches.count) == (2, 1)
    assert int(dut.a_lp_ability.value) == word | ACK == 0xC5E1
    assert int(dut.a_lp_np_able.value) == 1, "the partner's next page ability is not reported"
    stream = [word, word | ACK, word, word | ACK, word | ACK, word, word | ACK, word | ACK, word | ACK]
    assert heard.words[-9:] == stream
    assert model.ability_match_index(stream) == 2 and model.acknowledge_match_index(stream) == 8
    assert model.consistent(stream[2], stream[8]) and not model.consistent(other, mismatch | ACK)
    # Exactly the acknowledge count of whole bursts, then the link check with no link ready.
    completing = states.entered(COMPLETE, began)
    await wait_for(dut, dut.a_state, LINK_CHECK, (SCALED.ack_bursts + 2) * BURST, "the link check")
    checking = states.entered(LINK_CHECK, began)
    counted = sent.words(SCALED, completing, checking)
    assert counted == [acked] * 8, f"{len(counted)} bursts in complete acknowledge: {counted}"
    assert mode_of(dut, "a") == (100, True) == expected_mode(local, word | ACK)
    assert int(dut.a_an_complete.value) == 0 and int(dut.a_link_up.value) == 0 and int(dut.a_page_received.value) == 0
    await wait_for(dut, dut.a_state, TX_DISABLE, SCALED.cycles("link_fail_inhibit_ns") + 20, "the restart without a link")
    assert states.since(began) == [ACK_DETECT, COMPLETE, LINK_CHECK, TX_DISABLE]
    assert sent.bursts(SCALED, checking) == [], "bursts after complete acknowledge"

    # A rejected burst breaks the run; a silent partner restarts the exchange.
    await wait_for(dut, dut.a_state, ABILITY, limit, "ability detect once more")
    began = now()
    await partner_sends(dut.a_rx_drive, [word, word, MALFORMED, word])
    assert int(dut.a_state.value) == ABILITY, "a rejected burst did not break the run"
    await partner_sends(dut.a_rx_drive, [word])
    assert int(dut.a_state.value) == ABILITY
    await partner_sends(dut.a_rx_drive, [word])
    assert int(dut.a_state.value) == ACK_DETECT
    assert model.ability_match_index([word, word, None, word, word, word]) == 5
    last = heard.times[-1]
    idle = SCALED.cycles("rx_idle_ns")
    await wait_for(dut, dut.a_state, TX_DISABLE, idle + 20, "the restart after silence")
    waited = (states.entered(TX_DISABLE, began) - last) // CLK_NS
    assert idle <= waited <= idle + 4, f"restarted {waited} cycles after the last word, the idle time is {idle}"
    assert results(dut, "a") == CLEARED


async def exchange(dut, logs, a, b, stagger):
    """Restart u_a and u_b (u_b again ``stagger`` cycles later, when not 0)
    with advertisements ``a`` and ``b`` and follow the exchange to its end:
    both ends enable the model's mode and report the other's word with its
    acknowledge bit and a link, or, with nothing in common, complete the
    exchange, enable nothing and restart. Returns the model's mode."""
    span = 40 * BURST
    await FallingEdge(dut.clk)
    began = now()
    dut.a_adv_in.value = a
    dut.b_adv.value = b
    dut.a_restart_in.value = 1
    dut.b_restart.value = 1
    await cycles(1)
    dut.a_restart_in.value = 0
    dut.b_restart.value = 0
    if stagger:
        await cycles(stagger)
        await pulse(dut.b_restart)
    expected = expected_mode(a, b)
    where = f"{a:#06x} with {b:#06x}"
    if expected is not None:
        for side in "ab":
            await wait_for(dut, getattr(dut, f"{side}_an_complete"), 1, span, f"{where}: u_{side} completing")
        for side, partner in (("a", b), ("b", a)):
            assert mode_of(dut, side) == expected, f"{where}: u_{side} enables {mode_of(dut, side)}, the model resolves {expected}"
            assert results(dut, side) == dict(CLEARED, link_up=1, an_complete=1, lp_ability=partner | ACK, lp_an_able=1), (
                f"{where}: u_{side} reports {results(dut, side)}"
            )
    else:
        for side, partner in (("a", b), ("b", a)):
            await wait_for(dut, getattr(dut, f"{side}_state"), LINK_CHECK, span, f"{where}: u_{side} reaching the link check")
            assert mode_of(dut, side) is None, f"{where}: u_{side} enables {mode_of(dut, side)}, the model resolves nothing"
            assert int(getattr(dut, f"{side}_lp_ability").value) == partner | ACK
        for side in "ab":
            await wait_for(dut, getattr(dut, f"{side}_state"), TX_DISABLE, span, f"{where}: u_{side} restarting")
            assert LINK_GOOD not in logs[side].since(began), f"{where}: u_{side} reported a link"
            assert results(dut, side) == CLEARED
    for side in "ab":
        assert PD_WAIT not in logs[side].since(began), f"{where}: u_{side} turned to parallel detection"
    return expected


@cocotb.test()
async def test_back_to_back_pairs_resolve_to_the_highest_common_mode(dut):
    """u_a and u_b joined, every pair of the 15 non-empty advertisements
    over the four modes, the second instance restarted a varying time
    after the first: both ends enable the model's mode, report the other's
    word with its acknowledge bit and a link, and for a pair with nothing in
    common complete the exchange, enable nothing and restart. Selector
    fields that differ have nothing in common either."""
    choices = [model.SELECTOR_802_3 | sum(bit for index, bit in enumerate(ABILITY_BITS) if choice >> index & 1)
               for choice in range(1, 16)]
    pairs = [(a, b) for a in choices for b in choices]
    assert len(pairs) == 225 and all(pair[:2] in pairs for pair in LITERAL_PAIRS)
    literal = {(a, b): mode for a, b, mode in LITERAL_PAIRS}
    pairs += [(0x01E1, 0x01E2), (0x01E2, 0x01E2)]
    literal[(0x01E1, 0x01E2)] = None
    literal[(0x01E2, 0x01E2)] = (100, True)
    await start(dut, link=1, pma=1)
    logs = {"a": StateLog(dut.a_state), "b": StateLog(dut.b_state)}
    for index, (a, b) in enumerate(pairs):
        expected = await exchange(dut, logs, a, b, (1 + (index * 37) % 1500) if index % 2 else 0)
        if (a, b) in literal:
            assert expected == literal[(a, b)], f"the model resolves {a:#06x} and {b:#06x} to {expected}"


@cocotb.test()
async def test_parallel_detection_selects_half_duplex_and_two_ready_links_fault(dut):
    """u_a against a partner that sends no bursts. One ready link: after the
    wait time, and not before, that speed at half duplex with the partner's
    word 0x0080 or 0x0020 and no auto-negotiation ability reported. Both
    ready: the fault, held for the break link time and raised again while
    both stay ready, with nothing enabled. A half duplex mode that is not
    advertised gives no link, and a burst during the wait returns the block
    to the exchange."""
    await start(dut)
    states = StateLog(dut.a_state)
    sent = PulseLog(dut.a_flp_pulse)
    brk, wait = SCALED.cycles("break_link_ns"), SCALED.cycles("autoneg_wait_ns")
    inhibit = SCALED.cycles("link_fail_inhibit_ns")
    await wait_for(dut, dut.a_state, ABILITY, brk + 20, "ability detect")

    for ready, speed, partner_word in ((dut.a_ready_100_in, 100, 0x0080), (dut.a_ready_10_in, 10, 0x0020)):
        began = now()
        assert model.parallel_detection(speed == 100, speed == 10) == partner_word
        link_pulses = None
        if speed == 10:
            link_pulses = cocotb.start_soon(send_pulses(dut.a_rx_drive, [BURST * index for index in range(12)], SCALED))
        ready.value = 1
        await wait_for(dut, dut.a_state, PD_WAIT, 40, "the wait for a ready link")
        waiting = states.entered(PD_WAIT, began)
        await wait_for(dut, dut.a_an_complete, 1, wait + 20, "the detected link")
        assert states.since(began) == [PD_WAIT, LINK_CHECK, LINK_GOOD], f"states {states.since(began)}"
        waited = (states.entered(LINK_CHECK, began) - waiting) // CLK_NS
        assert waited == wait == 2304, f"detected after {waited} cycles, the wait time is {wait}"
        assert mode_of(dut, "a") == (speed, False) == expected_mode(0x01E1, partner_word, parallel=True)
        assert results(dut, "a") == dict(CLEARED, link_up=1, an_complete=1, lp_ability=partner_word)
        assert sent.bursts(SCALED, waiting + 2 * CLK_NS) == [], "bursts during parallel detection"
        if link_pulses is not None:
            await link_pulses
        ready.value = 0
        await wait_for(dut, dut.a_state, TX_DISABLE, 10, "the restart when the link falls")
        assert results(dut, "a") == CLEARED and mode_of(dut, "a") is None
        await wait_for(dut, dut.a_state, ABILITY, brk + 20, "ability detect")

    # Both ready: the fault, for the break link time, again and again.
    began = now()
    assert model.parallel_detection(True, True) == model.FAULT and model.parallel_detection(False, False) is None
    dut.a_ready_100_in.value = 1
    dut.a_ready_10_in.value = 1
    await wait_for(dut, dut.a_pd_fault, 1, wait + 20, "the parallel detection fault")
    raised = now()
    assert int(dut.a_state.value) == PD_FAULT and mode_of(dut, "a") is None
    assert results(dut, "a") == dict(CLEARED, pd_fault=1)
    await wait_for(dut, dut.a_pd_fault, 0, brk + 20, "the end of the fault")
    held = (now() - raised) // CLK_NS
    assert brk - 2 <= held <= brk + 2, f"the fault lasted {held} cycles, the break link time is {brk}"
    await wait_for(dut, dut.a_pd_fault, 1, wait + 40, "the fault again")
    assert states.since(began) == [PD_WAIT, PD_FAULT, ABILITY, PD_WAIT, PD_FAULT]
    assert LINK_GOOD not in states.since(began) and int(dut.a_link_up.value) == 0
    # One of the two falls: the next wait ends in a link.
    dut.a_ready_10_in.value = 0
    await wait_for(dut, dut.a_an_complete, 1, brk + wait + 40, "the link once one input fell")
    assert mode_of(dut, "a") == (100, False) and int(dut.a_lp_ability.value) == 0x0080
    dut.a_ready_100_in.value = 0
    await wait_for(dut, dut.a_state, TX_DISABLE, 10, "the restart")

    # 100BASE-TX half duplex is not advertised: detected, nothing enabled.
    dut.a_adv_in.value = 0x0101
    assert expected_mode(0x0101, 0x0080, parallel=True) is None
    await wait_for(dut, dut.a_state, ABILITY, brk + 20, "ability detect")
    began = now()
    dut.a_ready_100_in.value = 1
    await wait_for(dut, dut.a_state, LINK_CHECK, wait + 20, "the link check")
    assert mode_of(dut, "a") is None and int(dut.a_lp_ability.value) == 0x0080
    await wait_for(dut, dut.a_state, TX_DISABLE, inhibit + 20, "the restart without a mode")
    assert LINK_GOOD not in states.since(began)

    # A burst during the wait: the partner negotiates after all.
    dut.a_adv_in.value = 0x01E1
    await wait_for(dut, dut.a_state, PD_WAIT, brk + 40, "the wait")
    began = now()
    await partner_sends(dut.a_rx_drive, [0x0081])
    assert int(dut.a_state.value) == ABILITY, "a burst during the wait did not return to ability detect"
    # The word that ended the wait is not one of the three: they are counted in ability detect.
    await partner_sends(dut.a_rx_drive, [0x0081, 0x0081])
    assert int(dut.a_state.value) == ABILITY and int(dut.a_lp_an_able.value) == 0
    await partner_sends(dut.a_rx_drive, [0x0081])
    assert int(dut.a_state.value) == ACK_DETECT and int(dut.a_lp_an_able.value) == 1
    assert states.since(began) == [ABILITY, ACK_DETECT]
    dut.a_ready_100_in.value = 0


@cocotb.test()
async def test_fast_link_pulses_are_not_taken_for_a_partner_without_negotiation(dut):
    """The 10BASE-T link ready level may come from a monitor that counts
    fast link pulses as link pulses (the one in rtl/eth_10baset.v does): it
    rises in the middle of the partner's first burst. The block does not
    turn to parallel detection while a burst is under way or words are
    arriving, with the bench as partner and with such a monitor at both
    ends of u_a and u_b, restarted together and apart."""
    await start(dut)
    states = StateLog(dut.a_state)
    await wait_for(dut, dut.a_state, ABILITY, SCALED.cycles("break_link_ns") + 20, "ability detect")
    began = now()
    burst = cocotb.start_soon(partner_sends(dut.a_rx_drive, [0x0081]))
    await cycles(100)               # seven pulses and more into the burst
    dut.a_ready_10_in.value = 1
    await burst
    assert int(dut.a_state.value) == ABILITY and states.since(began) == [], (
        f"a ready level during a burst was taken for a partner without negotiation: states {states.since(began)}"
    )
    await partner_sends(dut.a_rx_drive, [0x0081, 0x0081])
    assert int(dut.a_state.value) == ACK_DETECT and states.since(began) == [ACK_DETECT]
    dut.a_ready_10_in.value = 0

    await start(dut, link=1, pma=1)
    dut.naive_en.value = 1
    logs = {"a": StateLog(dut.a_state), "b": StateLog(dut.b_state)}
    rises = {side: Rises(getattr(dut, f"{side}_naive_ready")) for side in "ab"}
    pairs = [
        (0x01E1, 0x01E1, (100, True)),
        (0x0061, 0x01E1, (10, True)),
        (0x0021, 0x0061, (10, False)),
        (0x00A1, 0x00A1, (100, False)),
        (0x0101, 0x0061, None),
    ]
    for stagger in (0, 333, 1111):
        for a, b, mode in pairs:
            before = {side: rises[side].count for side in "ab"}
            assert await exchange(dut, logs, a, b, stagger) == mode
            # The monitors did rise on the bursts: that is what was not acted on.
            for side in "ab":
                assert rises[side].count > before[side], (
                    f"{a:#06x} with {b:#06x}, {stagger} cycles apart: the link monitor of u_{side} did not rise"
                )
    dut.naive_en.value = 0


class Station:
    """The management station of ``u_mdio``: Clause 22 frames, MDC driven
    bit by bit. A bit goes out with the falling edge of MDC and the line is
    read just before the rising edge, as the standard's station does."""

    def __init__(self, dut, period):
        self.dut = dut
        self.half = period // 2
        self.driven = None

    def drive(self, bit):
        # Releasing a line already released is left alone: in Icarus a
        # second deposit would mask what the PHY launches in the same step.
        if bit is None and self.driven is None:
            return
        self.driven = bit
        self.dut.mdio.value = Logic("z") if bit is None else bit

    async def bit(self, value):
        self.dut.mdc.value = 0
        self.drive(value)
        await Timer(self.half, "ns")
        seen = self.dut.mdio.value
        self.dut.mdc.value = 1
        await Timer(self.half, "ns")
        return seen

    async def idle(self, periods):
        for _ in range(periods):
            await self.bit(None)

    async def idle_until(self, signal, value, limit, what):
        """MDC running with the line released until ``signal`` is ``value``."""
        for _ in range(limit * CLK_NS // (2 * self.half)):
            if int(signal.value) == value:
                return
            await self.bit(None)
        raise AssertionError(f"{what}: not within {limit} cycles")

    async def write(self, reg, data):
        for value in mdio_model.write_frame(PHY_ADDR, reg, data):
            await self.bit(value)
        await self.idle(4)

    async def read(self, reg):
        seen = [await self.bit(value) for value in mdio_model.read_frame(PHY_ADDR, reg)]
        await self.idle(1)
        assert seen[47] == Logic(0), f"register {reg}: no turnaround zero from the PHY"
        assert all(value.is_resolvable for value in seen[48:64]), f"register {reg}: the PHY released the line"
        return int("".join(str(int(value)) for value in seen[48:64]), 2)

    async def reads(self, reg, count=2):
        return [await self.read(reg) for _ in range(count)]


@cocotb.test()
async def test_the_management_registers_report_the_result_and_restart_negotiation(dut):
    """u_a behind rtl/eth_mdio.v and joined to u_b, at 2.5 MHz and 20 MHz
    MDC. Registers 1, 5 and 6 read nothing before the exchange, a parallel
    detection fault latched until read, and the result after the exchange: auto-negotiation complete, the link latched low until
    read, the partner's word, page received latched until read. Register 4
    sets what u_b receives and register 0 restarts; a restart clears the
    result at once. With MDC stopped through an exchange the result is
    there and only the page received latch is not. Register 0 also resets
    (the advertisement returns to its default) and disables negotiation
    (the mode is forced)."""
    partner = 0x05E1
    span = 40 * BURST
    for period in MDC_PERIODS_NS:
        # The line is joined only after the registers were read: at the
        # shortened timers an exchange is over within a few 2.5 MHz frames.
        await start(dut, b_adv=partner, link=0, pma=1, mdio=1)
        await Timer(1, "ns")        # MDC edges never share a time step with clk edges
        station = Station(dut, period)
        where = f"MDC {period} ns"
        await station.idle(4)
        assert await station.read(0) == 0x1000 and await station.read(4) == 0x01E1, where
        assert await station.read(1) == 0x7809, f"{where}: status before the exchange"
        assert await station.read(5) == 0 and await station.read(6) == 0, where
        # Both links ready and no partner: the fault is a level long enough
        # for MDC to sample, latched in register 6 until read.
        dut.a_ready_100_in.value = 1
        dut.a_ready_10_in.value = 1
        await station.idle_until(dut.a_pd_fault, 1, span, f"{where}: the parallel detection fault")
        await station.idle(4)
        dut.a_ready_100_in.value = 0
        dut.a_ready_10_in.value = 0
        await station.idle_until(dut.a_pd_fault, 0, span, f"{where}: the end of the fault")
        await station.idle(4)
        assert await station.reads(6) == [0x0010, 0x0000], f"{where}: the parallel detection fault latched until read"
        dut.link_en.value = 1

        await station.idle_until(dut.a_an_complete, 1, span, f"{where}: the exchange")
        await station.idle(4)
        assert mode_of(dut, "a") == mode_of(dut, "b") == (100, True)
        assert await station.reads(1) == [0x7829, 0x782D], f"{where}: complete, the link latched low until read"
        assert await station.read(5) == model.partner_register(partner | ACK) == 0x45E1, where
        assert await station.reads(6) == [0x0003, 0x0001], f"{where}: page received latched until read"

        # A new advertisement, and a restart through register 0.
        dut.link_en.value = 0
        await station.write(4, 0x0061)
        await station.write(0, 0x1200)
        assert int(dut.a_state.value) == TX_DISABLE, f"{where}: register 0 did not restart the exchange"
        assert await station.read(0) == 0x1000, f"{where}: the restart bit did not clear"
        assert await station.read(1) == 0x7809, f"{where}: a stale result after the restart"
        assert await station.read(5) == 0 and await station.read(6) == 0, f"{where}: a stale result after the restart"
        dut.link_en.value = 1
        await station.idle_until(dut.a_an_complete, 1, span, f"{where}: the second exchange")
        await station.idle(4)
        assert mode_of(dut, "a") == mode_of(dut, "b") == (10, True) == expected_mode(0x0061, partner)
        assert int(dut.b_lp_ability.value) == 0x4061, f"{where}: u_b received {int(dut.b_lp_ability.value):#06x}"
        assert await station.reads(1) == [0x7829, 0x782D], where
        assert await station.read(5) == 0x45E1 and await station.reads(6) == [0x0003, 0x0001], where

        # MDC stopped through an exchange: the levels are there, the page
        # received event is not.
        await station.write(0, 0x1200)
        await wait_for(dut, dut.a_an_complete, 1, span, f"{where}: the exchange with MDC stopped")
        await Timer(1, "ns")
        await station.idle(4)
        assert await station.reads(6) == [0x0001, 0x0001], f"{where}: page received with MDC stopped"
        assert await station.reads(1) == [0x7829, 0x782D], where
        assert await station.read(5) == 0x45E1, where

        # Reset through register 0: the default advertisement, a fresh exchange.
        await station.write(0, 0x8000)
        assert int(dut.a_state.value) == TX_DISABLE and results(dut, "a") == CLEARED, where
        assert await station.read(4) == 0x01E1, where
        await station.idle_until(dut.a_an_complete, 1, span, f"{where}: the exchange after the reset")
        await station.idle(4)
        assert int(dut.b_lp_ability.value) == 0x41E1 and mode_of(dut, "a") == (100, True), where
        assert await station.reads(6) == [0x0003, 0x0001] and await station.read(5) == 0x45E1, where

        # Negotiation disabled: the mode is forced, nothing is sent.
        sent = PulseLog(dut.a_flp_pulse)
        await station.write(0, 0x2100)
        assert int(dut.a_state.value) == DISABLED and mode_of(dut, "a") == (100, True), where
        assert await station.reads(1) == [0x7809, 0x780D], f"{where}: forced 100 Mb/s, the link without negotiation"
        assert await station.read(5) == 0 and await station.read(6) == 0, where
        await station.write(0, 0x0100)
        assert mode_of(dut, "a") == (10, True) and int(dut.a_link_up.value) == 0, where
        await station.idle(BURST * CLK_NS // period)
        assert sent.pulses == [], f"{where}: pulses with negotiation disabled"
        await station.write(0, 0x1000)
        await station.idle_until(dut.a_an_complete, 1, 2 * span, f"{where}: the exchange once enabled")
        assert mode_of(dut, "a") == mode_of(dut, "b") == (100, True), where


@cocotb.test()
async def test_restart_reset_and_disable_clear_every_result(dut):
    """After a completed exchange with u_b, a restart pulse, the reset
    input, the reset pulse of the register block and a disabled negotiation
    each clear the link, the completion, the partner's word and the mode at
    once and silence the line for the break link time; the next exchange
    reports the partner's new word, not the old one. Words received before a
    restart do not count towards the three after it."""
    await start(dut, b_adv=0x0081, link=1, pma=1)
    sent = PulseLog(dut.a_flp_pulse)
    span, brk = 40 * BURST, SCALED.cycles("break_link_ns")

    async def exchanged(partner, mode):
        await wait_for(dut, dut.a_an_complete, 1, span, "the exchange")
        assert mode_of(dut, "a") == mode == expected_mode(int(dut.a_adv_in.value), partner)
        assert results(dut, "a") == dict(CLEARED, link_up=1, an_complete=1, lp_ability=partner | ACK, lp_an_able=1)

    async def cleared(state, what, link_up=0):
        await cycles(2)
        assert int(dut.a_state.value) == state, f"{what}: state {int(dut.a_state.value)}"
        assert results(dut, "a") == dict(CLEARED, link_up=link_up), f"{what}: stale results {results(dut, 'a')}"
        assert int(dut.a_ability_match.value) == 0 and int(dut.a_acknowledge_match.value) == 0, what
        return now()

    await exchanged(0x0081, (100, False))
    await pulse(dut.a_restart_in)
    began = await cleared(TX_DISABLE, "restart")
    assert mode_of(dut, "a") is None
    dut.b_adv.value = 0x0061
    await wait_for(dut, dut.a_state, ABILITY, brk + 20, "ability detect")
    silent = (now() - began) // CLK_NS
    assert brk - 4 <= silent <= brk and sent.bursts(SCALED, began, now() - 2 * CLK_NS) == [], f"silent for {silent} cycles"
    await exchanged(0x0061, (10, True))

    dut.b_adv.value = 0x0101
    dut.rst_n.value = 0
    await cycles(2)
    dut.rst_n.value = 1
    await cleared(TX_DISABLE, "reset")
    await wait_for(dut, dut.a_state, ACK_DETECT, span, "acknowledge detect")
    dut.rst_n.value = 0
    await cycles(1)
    dut.rst_n.value = 1
    await cleared(TX_DISABLE, "reset in acknowledge detect")
    await exchanged(0x0101, (100, True))

    dut.b_adv.value = 0x0021
    await pulse(dut.a_phy_reset_in)
    await cleared(TX_DISABLE, "the register block's reset pulse")
    await exchanged(0x0021, (10, False))

    dut.a_control_in.value = 0x0000
    # u_b still enables 10BASE-T, so the forced mode has a link of its own.
    began = await cleared(DISABLED, "disable", link_up=1)
    assert mode_of(dut, "a") == (10, False), "the forced mode is register 0's"
    await cycles(2 * BURST)
    assert sent.bursts(SCALED, began) == [], "bursts with negotiation disabled"
    dut.a_control_in.value = 0x1000
    await cleared(TX_DISABLE, "enable")
    await exchanged(0x0021, (10, False))

    # Two words before a restart and one after are not three.
    dut.link_en.value = 0
    dut.pma_en.value = 0
    await wait_for(dut, dut.a_state, ABILITY, 2 * brk + 40, "ability detect without a partner")
    await partner_sends(dut.a_rx_drive, [0x0181, 0x0181])
    assert int(dut.a_state.value) == ABILITY
    await pulse(dut.a_restart_in)
    await wait_for(dut, dut.a_state, ABILITY, brk + 20, "ability detect after the restart")
    await partner_sends(dut.a_rx_drive, [0x0181])
    assert int(dut.a_state.value) == ABILITY and int(dut.a_ability_match.value) == 0, "words before the restart counted"
    await partner_sends(dut.a_rx_drive, [0x0181])
    assert int(dut.a_state.value) == ABILITY
    await partner_sends(dut.a_rx_drive, [0x0181])
    assert int(dut.a_state.value) == ACK_DETECT
