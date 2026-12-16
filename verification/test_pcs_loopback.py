"""cocotb testbench for ``rtl/eth_10_100_pcs.v``, the minimal PCS smoke stub.

The claim under test is the loopback: nibbles presented on the TX side come
back on the RX side unchanged, through the 4B/5B encoder and decoder, with
no error flag. Around it sit the controls a loopback claim needs so it
cannot pass vacuously:

- the encoder emits exactly the standard's data code groups (checked against
  ``pcs_code_groups.py``, a table with no structure shared with the RTL);
- the loopback is a *mux*: with ``loopback_en`` low, nothing the TX side
  produces reaches the RX outputs, and the external ``rx_code_in`` path
  decodes on its own;
- on that external path, control groups are neither data nor an error and
  every invalid group raises ``rx_error`` -- a planted fault the decoder
  must flag;
- reset clears every output register.

Sampling discipline follows ``gf180-usb2-phy``'s testbenches: inputs are
driven on a ``FallingEdge``, registered outputs are read on the
``FallingEdge`` after the ``RisingEdge`` that clocked them, so the sampled
value is the settled one.

This file is an input to the simulator run (``verification/run_cocotb.py``
or ``klt functional-verification verification/request-pcs-loopback.json``),
not a pytest module.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

import pcs_code_groups as code

#: 50 MHz -- the RMII reference and the clock ``flow/request-par.json`` constrains.
CLK_PERIOD_NS = 20

#: tx_valid -> rx_valid through the loopback passes two register stages (the
#: encoder's and the decoder's), so a nibble driven in one step is read back
#: in the next and the pipeline drains one step after tx_valid drops.
LOOPBACK_LATENCY_STEPS = 1


async def _start_clock(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())


async def _reset(dut):
    dut.tx_nibble.value = 0
    dut.tx_valid.value = 0
    dut.loopback_en.value = 1
    dut.rx_code_in.value = 0
    dut.rx_code_in_valid.value = 0
    dut.rst_n.value = 0
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await FallingEdge(dut.clk)


async def _step(dut, *, nibble=0, valid=0, code_in=0, code_in_valid=0):
    """Drive the inputs for one clock and read the registered outputs after
    the rising edge that clocked them."""
    dut.tx_nibble.value = nibble
    dut.tx_valid.value = valid
    dut.rx_code_in.value = code_in
    dut.rx_code_in_valid.value = code_in_valid
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    return {
        "tx_code": int(dut.tx_code.value),
        "tx_code_valid": int(dut.tx_code_valid.value),
        "tx_ready": int(dut.tx_ready.value),
        "rx_nibble": int(dut.rx_nibble.value),
        "rx_valid": int(dut.rx_valid.value),
        "rx_error": int(dut.rx_error.value),
    }


@cocotb.test()
async def test_tx_emits_the_standard_data_code_groups(dut):
    """Each of the 16 nibbles is encoded to its Clause 24 code group, and
    tx_code_valid tracks tx_valid."""
    await _start_clock(dut)
    await _reset(dut)
    assert dut.tx_ready.value == 1
    for nibble in range(16):
        seen = await _step(dut, nibble=nibble, valid=1)
        assert seen["tx_code"] == code.encode(nibble), (
            f"nibble {nibble:#x}: tx_code {seen['tx_code']:#07b}, "
            f"expected {code.encode(nibble):#07b}"
        )
        assert seen["tx_code_valid"] == 1
    seen = await _step(dut, nibble=0xF, valid=0)
    assert seen["tx_code_valid"] == 0
    assert seen["tx_code"] == code.encode(0xF), "tx_code still encodes the presented nibble"


@cocotb.test()
async def test_loopback_round_trips_a_random_nibble_stream(dut):
    """512 random nibbles come back unchanged, with rx_valid following
    tx_valid through the two register stages and no rx_error."""
    await _start_clock(dut)
    await _reset(dut)
    rng = random.Random(20261216)
    nibbles = [rng.randrange(16) for _ in range(512)]

    received = []
    valid_seen = []
    for index in range(len(nibbles) + LOOPBACK_LATENCY_STEPS + 1):
        sending = index < len(nibbles)
        seen = await _step(
            dut,
            nibble=nibbles[index] if sending else 0,
            valid=1 if sending else 0,
        )
        valid_seen.append(seen["rx_valid"])
        assert seen["rx_error"] == 0, f"rx_error at step {index}"
        if seen["rx_valid"]:
            received.append(seen["rx_nibble"])
    assert valid_seen == [0] * LOOPBACK_LATENCY_STEPS + [1] * len(nibbles) + [0], (
        f"rx_valid did not follow tx_valid through the pipeline: {valid_seen[:4]}...{valid_seen[-3:]}"
    )
    assert received == nibbles, "the loopback did not recover the transmitted nibbles"


@cocotb.test()
async def test_loopback_is_a_mux_not_a_short(dut):
    """With loopback_en low, a busy TX side produces no RX output: the RX
    decoder reads rx_code_in alone."""
    await _start_clock(dut)
    await _reset(dut)
    dut.loopback_en.value = 0
    for nibble in (0x0, 0xA, 0xF, 0x5):
        seen = await _step(dut, nibble=nibble, valid=1)
        assert seen["tx_code_valid"] == 1
        assert seen["rx_valid"] == 0 and seen["rx_error"] == 0
    seen = await _step(dut, nibble=0xA, valid=1, code_in=code.encode(0x3), code_in_valid=1)
    assert seen["rx_valid"] == 1 and seen["rx_nibble"] == 0x3
    seen = await _step(dut, nibble=0xA, valid=1, code_in=code.encode(0x3), code_in_valid=0)
    assert seen["rx_valid"] == 0 and seen["rx_error"] == 0


@cocotb.test()
async def test_external_control_and_invalid_code_groups(dut):
    """Control groups decode to neither data nor error; every invalid
    group raises rx_error and never rx_valid."""
    await _start_clock(dut)
    await _reset(dut)
    dut.loopback_en.value = 0
    for name, group in code.CONTROL_CODES.items():
        seen = await _step(dut, code_in=group, code_in_valid=1)
        assert seen["rx_valid"] == 0 and seen["rx_error"] == 0, f"control group {name}"
    invalid = code.invalid_codes()
    assert len(invalid) == 9
    for group in invalid:
        seen = await _step(dut, code_in=group, code_in_valid=1)
        assert seen["rx_error"] == 1 and seen["rx_valid"] == 0, f"code group {group:#07b}"
    seen = await _step(dut, code_in=0, code_in_valid=0)
    assert seen["rx_valid"] == 0 and seen["rx_error"] == 0


@cocotb.test()
async def test_reset_clears_every_output_register(dut):
    """A reset in the middle of traffic drops tx_code_valid, rx_valid and
    rx_error on the next clock."""
    await _start_clock(dut)
    await _reset(dut)
    dut.loopback_en.value = 0
    await _step(dut, nibble=0xC, valid=1, code_in=0, code_in_valid=1)
    assert int(dut.tx_code_valid.value) == 1 and int(dut.rx_error.value) == 1
    dut.rst_n.value = 0
    seen = await _step(dut, nibble=0xC, valid=1, code_in=0, code_in_valid=1)
    assert seen["tx_code_valid"] == 0 and seen["rx_valid"] == 0 and seen["rx_error"] == 0
    assert seen["tx_code"] == 0
    dut.rst_n.value = 1
    seen = await _step(dut, nibble=0xC, valid=1, code_in=0, code_in_valid=1)
    assert seen["tx_code_valid"] == 1 and seen["rx_error"] == 1
