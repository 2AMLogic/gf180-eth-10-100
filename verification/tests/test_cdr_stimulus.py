"""Check the digital CDR fixture without a simulator or a PDK."""

import math
from pathlib import Path

import cdr_stimulus as cdr
import pytest
import run_cocotb


def test_request_pins_the_integrated_receiver_and_seed():
    path = Path(cdr.__file__).with_name("request-cdr.json")
    request = run_cocotb.load_request(path)
    assert request.hdl_toplevel == "eth_100basetx_cdr"
    assert request.test_module == "test_cdr"
    assert request.random_seed == cdr.SEED
    assert request.iverilog_version == "13.0"


@pytest.mark.parametrize("ppm", [-100, 100])
def test_rate_is_applied_before_jitter_and_does_not_round_away(ppm):
    tx = cdr.source(ppm, 0.5, hz=10_000_000)
    assert tx.frames == 3
    assert tx.frames * cdr.PAYLOAD_BYTES * 8 >= 2**15
    for i in (0, cdr.PROBE_END, cdr.JITTER_START, cdr.JITTER_START + 3, 40000):
        elapsed = i * 1e9 / (125_000_000 + ppm * 125)
        since = max(0, i - cdr.JITTER_START) * tx.period
        displacement = 0.7 * math.sin(math.tau * since / 100)
        assert tx.times[i] == pytest.approx(0.5 + elapsed + displacement, rel=0, abs=1e-8)


def test_sample_order_and_right_continuity_at_word_boundary():
    # Scrambled IDLE starts 0 -> +1 -> 0. Tap 0 sees a coincident transition.
    words = cdr.source(0, 0, acquire_only=True).words()
    assert next(words) == 0x5555
    assert next(words) == 0
    words = cdr.source(0, 0.5, acquire_only=True).words()
    assert next(words) == 0x5554
    assert next(words) == 1
