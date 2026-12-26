"""Hermetic checks of the 10BASE-T squelch bench (issue #66): the committed
benches are what the generator writes, and the stimuli are the cases the
issue asks for. No PDK, no simulator."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "sim" / "rx-squelch"
sys.path.insert(0, str(BENCH))

import stimuli as st  # noqa: E402

# other campaigns have a gen_benches.py too: load this one under its own name
_spec = importlib.util.spec_from_file_location("rx_squelch_gen_benches", BENCH / "gen_benches.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def test_committed_benches_match_the_generator():
    for name, fragment, doc in (("rx-squelch-tran", gen.tran_fragment(), gen.tran_manifest()),
                                ("rx-squelch-mc", gen.mc_fragment(), gen.mc_manifest())):
        directory = REPO / "sim" / name / "testbench"
        assert (directory / doc["netlist"]).read_text() == fragment
        assert json.loads((directory / "tb.json").read_text()) == doc


def test_threshold_cases_bracket_the_spec_levels_at_both_polarities():
    seen = {(kind, amp, sign) for _, kind, amp, _, sign in st.CASES}
    for sign in (1, -1):
        assert ("sub", 0.300, sign) in seen
        assert ("data", 0.585, sign) in seen
    assert {s for s, _ in st.NOISE} == {1, -1}
    assert st.NOISE_WIDTH_NS == 25.0


def test_frame_is_preamble_sfd_and_payload_in_the_rtl_order():
    levels = st.frame_levels()
    assert len(levels) == 2 * (64 + 32)
    assert levels[:4] == [-1, 1, 1, -1]  # IEEE 802.3: a 1 is low then high
    assert st.PREAMBLE[-4:] == [1, 0, 1, 1]
