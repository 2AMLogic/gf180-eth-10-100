"""cocotb testbench for ``rtl/eth_10baset_squelch.v``, the digital
qualification of the 10BASE-T squelch comparator (issue #66).

The claims under test, at the module's 10 ns clock:

- a pos pulse shorter than three clock periods never reaches any output, at
  any phase against the clock; one longer than four periods always does, and
  keeps its width to within one period;
- a train of positive link pulses gives one link_pulse per pulse, no carrier;
- alternating Manchester-style excursions turn carrier on by the third, the
  data output then carries ``dat`` from the first half bit at the delay line's
  latency, including a first half bit too narrow to pass the width filter,
  link_pulse stays low throughout, and carrier drops after the line drains;
- alternation slower than the pair gap never turns carrier on.

This file is an input to the simulator run (``verification/run_cocotb.py
--request verification/request-squelch.json``), not a pytest module. No spec
row is claimed as met.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

CLK_NS = 10


async def start(dut):
    dut.pos.value = 0
    dut.neg.value = 0
    dut.dat.value = 0
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    for _ in range(4):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def watch(dut, seen):
    """Record ``(carrier, link_pulse, rx_data)`` once per cycle."""
    while True:
        await FallingEdge(dut.clk)
        seen.append((int(dut.rx_carrier_sense.value), int(dut.link_pulse.value), int(dut.rx_data.value)))


def widths(seen, index):
    """Widths in cycles of every high of one output."""
    out, run = [], 0
    for sample in seen:
        if sample[index]:
            run += 1
        elif run:
            out.append(run)
            run = 0
    return out


async def pulse(signal, width_ns):
    signal.value = 1
    await Timer(width_ns, unit="ns")
    signal.value = 0


@cocotb.test()
async def short_pulses_never_pass(dut):
    await start(dut)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    for phase in range(CLK_NS):
        for signal in (dut.pos, dut.neg):
            await Timer(500 + phase, unit="ns")
            await pulse(signal, 29)
    await Timer(500, unit="ns")
    assert not any(any(s) for s in seen)


@cocotb.test()
async def link_pulses_give_one_output_each_and_no_carrier(dut):
    await start(dut)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    for phase in range(CLK_NS):
        await Timer(1000 + phase, unit="ns")
        await pulse(dut.pos, 100)
    await Timer(1000, unit="ns")
    assert not any(s[0] for s in seen)
    for index in (1, 2):
        found = widths(seen, index)
        assert len(found) == CLK_NS
        assert all(9 <= w <= 11 for w in found), found


@cocotb.test()
async def a_pulse_just_over_four_periods_always_passes(dut):
    await start(dut)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    for phase in range(CLK_NS):
        await Timer(500 + phase, unit="ns")
        await pulse(dut.pos, 41)
    await Timer(500, unit="ns")
    assert len(widths(seen, 1)) == CLK_NS


async def frame(dut, levels, first_pos_ns):
    """Half-bit levels, 50 ns each; the first pos excursion lasts ``first_pos_ns``."""
    await Timer(503, unit="ns")
    for i, level in enumerate(levels):
        dut.dat.value = level
        dut.neg.value = 1 - level
        if i == 0:
            await pulse(dut.pos, first_pos_ns)
            await Timer(50 - first_pos_ns, unit="ns")
        else:
            dut.pos.value = level
            await Timer(50, unit="ns")
    dut.pos.value = 0
    dut.neg.value = 0
    dut.dat.value = 0
    await Timer(1500, unit="ns")


@cocotb.test()
async def alternation_turns_carrier_on_and_data_is_whole(dut):
    await start(dut)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    levels = [1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 1, 0, 1, 0, 0, 1]
    for first_pos_ns in (49, 25):  # the second never passes the width filter
        del seen[:]
        await frame(dut, levels, first_pos_ns)
        assert len(widths(seen, 0)) == 1, widths(seen, 0)
        on = next(i for i, s in enumerate(seen) if s[0])
        first = next(i for i, s in enumerate(seen) if s[2])
        assert on < first, "carrier not decided before the data comes out"
        got = [seen[first + 2 + 5 * i][2] for i in range(len(levels))]
        assert got == levels
        assert not any(s[1] for s in seen)
        assert not seen[-1][0]


@cocotb.test()
async def slow_alternation_never_turns_carrier_on(dut):
    await start(dut)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    for i in range(10):
        await Timer(600, unit="ns")
        await pulse(dut.pos if i % 2 == 0 else dut.neg, 100)
    await Timer(600, unit="ns")
    assert not any(s[0] for s in seen)
    assert len(widths(seen, 1)) == 5
