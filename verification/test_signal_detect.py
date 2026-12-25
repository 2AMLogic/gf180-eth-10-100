"""cocotb bench for rtl/eth_signal_detect.v (spec row 18 digital half; issue #67).

The hit pulses here are synthetic. The replay of the analog half's simulated
comparator outputs into this RTL is sim/rx-signal-detect/campaign.py.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from signal_detect_model import window_model

CLK_NS = 20          # 50 MHz REF_CLK
WINDOW = 64
ON = OFF = 16
WINDOW_NS = CLK_NS * WINDOW


async def start(dut):
    dut.dp.value = 1
    dut.dn.value = 1
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    for _ in range(4):
        await FallingEdge(dut.clk)
    dut.rst_n.value = 1   # released at a falling edge: window 0 starts at the next rising edge


async def pulse(pin, width_ns=2):
    pin.value = 0
    await Timer(width_ns, unit="ns")
    pin.value = 1


async def stream(pin, period_ns, count, width_ns=2):
    for _ in range(count):
        await pulse(pin, width_ns)
        await Timer(period_ns - width_ns, unit="ns")


async def watch(dut, log):
    while True:
        await dut.sd.value_change
        log.append((cocotb.utils.get_sim_time("ns"), int(dut.sd.value)))


@cocotb.test()
async def assert_and_release_times(dut):
    """Short pulses on either polarity assert after 16 windows; silence releases."""
    for pin in (dut.dp, dut.dn):
        await start(dut)
        log = []
        watcher = cocotb.start_soon(watch(dut, log))
        t0 = cocotb.utils.get_sim_time("ns")
        await stream(pin, 97, 600, width_ns=1)     # 58 us, narrower than a clock
        t1 = cocotb.utils.get_sim_time("ns")
        await Timer(60, unit="us")
        watcher.cancel()
        assert [v for _, v in log] == [1, 0], log
        assert ON * WINDOW_NS - WINDOW_NS <= log[0][0] - t0 <= ON * WINDOW_NS + WINDOW_NS
        assert OFF * WINDOW_NS - WINDOW_NS <= log[1][0] - t1 <= OFF * WINDOW_NS + 2 * WINDOW_NS
        dut.rst_n.value = 0


@cocotb.test()
async def link_pulses_never_assert(dut):
    """NLPs 8 ms apart, and FLP bursts of 33 pulses 62.5 us apart (and the
    55.5 us minimum), with 100 ns or 1 us wide hits, at random clock phase."""
    rng = random.Random(67)
    await start(dut)
    log = []
    cocotb.start_soon(watch(dut, log))
    for width in (100, 1000):
        for spacing in (55_500, 62_500):
            await Timer(rng.randrange(1, WINDOW_NS), unit="ns")
            await stream(dut.dp, spacing, 33, width_ns=width)
    for _ in range(3):
        await Timer(8, unit="ms")
        await pulse(dut.dn, 1000)
    assert log == [], log


@cocotb.test()
async def link_pulses_do_not_hold_it_up(dut):
    """Asserted, then only FLP-spaced pulses: released within one spacing."""
    await start(dut)
    await stream(dut.dp, 100, 300)
    assert int(dut.sd.value) == 1
    t0 = cocotb.utils.get_sim_time("ns")
    log = []
    cocotb.start_soon(watch(dut, log))
    await stream(dut.dn, 55_500, 10, width_ns=100)
    assert [v for _, v in log] == [0], log
    assert log[0][0] - t0 < 350_000


@cocotb.test()
async def random_windows_match_model(dut):
    """Random active / quiet windows, one hit mid-window, against the model."""
    rng = random.Random(1867)
    await start(dut)
    active, state = [], False
    for _ in range(30):
        state = not state
        active += [state] * rng.randint(1, 24)
    await RisingEdge(dut.clk)
    got = []
    for a in active:
        await Timer(WINDOW_NS // 2, unit="ns")
        if a:
            await pulse(dut.dp if rng.random() < 0.5 else dut.dn, 3)
        else:
            await Timer(3, unit="ns")
        await Timer(WINDOW_NS - WINDOW_NS // 2 - 3, unit="ns")
        await Timer(1, unit="ps")
        got.append(bool(int(dut.sd.value)))
    want = window_model(active)
    assert True in want and False in want[want.index(True):]
    assert got == want, [(i, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w][:8]
