"""Deck edits and table helpers of the row 10 follow-up scripts (issue #155). No simulator."""

import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "bias-gen"))

import eq_check  # noqa: E402
import recommit10_check  # noqa: E402
import row10_report  # noqa: E402


def bench(experiment: str, name: str) -> str:
    return (SIM / experiment / "testbench" / name).read_text()


def test_held_fragment_replaces_only_the_bandgap():
    text = bench("bias-gen-eq", eq_check.FRAGMENT)
    held = eq_check.held_fragment(text)
    assert "Vref vref 0 {vref_val}" in held and "bandgap_top\n" not in held
    assert held.replace("Vref vref 0 {vref_val}", eq_check.BANDGAP_LINE) == text
    with pytest.raises(SystemExit):
        eq_check.held_fragment(held)


def test_crossings_count_sign_changes():
    assert eq_check.crossings([(0.0, 1.0), (1.0, -1.0), (2.0, -1.0)]) == [0.5]


def test_recommit_fragment_steps_every_bit_from_0_to_31_in_10baset():
    out = recommit10_check.fragment(bench("bias-gen-startup", recommit10_check.FRAGMENT))
    sources = [line for line in out.splitlines() if line.startswith("Vrt")]
    assert len(sources) == 5
    assert all(line.endswith("600.000001u 0 700u 0 700.000001u {vdd_val})") for line in sources)
    # mode10 stays high through the shortened transient
    assert "400.01u {vdd_val} 800u {vdd_val}" in out


def test_ranges_and_parked_bank_selection():
    assert row10_report.ranges([1, 2, 3, 7]) == "1-3, 7"
    m = {f"vgd10_{tag}_c0": -6.5 if tag == "100p" else -1.0 for tag in ("100p", "100n", "10p", "10n")}
    assert row10_report.vgd(m, "10", 0)["100p"] == -6.5
