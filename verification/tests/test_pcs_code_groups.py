"""Hermetic tests for the 4B/5B golden model (``verification/pcs_code_groups.py``):
the table partitions all 32 code groups, round-trips, and refuses what is
not a nibble or a code group. No simulator needed.
"""

from __future__ import annotations

import pytest

import pcs_code_groups as code

EXPECTED_INVALID = [0b00000, 0b00001, 0b00010, 0b00011, 0b00101, 0b00110, 0b01000, 0b01100, 0b10000]


def test_the_data_table_is_the_clause_24_table():
    assert code.DATA_CODES == {
        0x0: 0b11110, 0x1: 0b01001, 0x2: 0b10100, 0x3: 0b10101,
        0x4: 0b01010, 0x5: 0b01011, 0x6: 0b01110, 0x7: 0b01111,
        0x8: 0b10010, 0x9: 0b10011, 0xA: 0b10110, 0xB: 0b10111,
        0xC: 0b11010, 0xD: 0b11011, 0xE: 0b11100, 0xF: 0b11101,
    }
    assert code.CONTROL_CODES == {
        "I": 0b11111, "J": 0b11000, "K": 0b10001, "T": 0b01101,
        "R": 0b00111, "S": 0b11001, "H": 0b00100,
    }


def test_data_codes_are_distinct_and_round_trip():
    assert len(set(code.DATA_CODES.values())) == 16
    for nibble in range(16):
        assert code.decode(code.encode(nibble)) == ("data", nibble)
    assert code.DATA_BY_CODE[code.encode(0xA)] == 0xA


def test_every_code_group_is_exactly_one_of_data_control_invalid():
    data = set(code.DATA_CODES.values())
    control = set(code.CONTROL_CODES.values())
    invalid = code.invalid_codes()
    assert invalid == EXPECTED_INVALID
    assert not (data & control) and not (data & set(invalid)) and not (control & set(invalid))
    assert data | control | set(invalid) == set(range(32))
    for name, group in code.CONTROL_CODES.items():
        assert code.decode(group) == ("control", name)
    for group in invalid:
        assert code.decode(group) == ("invalid", None)


@pytest.mark.parametrize("bad", [-1, 16, 1.0, True, "1", None])
def test_inputs_outside_the_nibble_alphabet_are_refused(bad):
    with pytest.raises(ValueError):
        code.encode(bad)


@pytest.mark.parametrize("bad", [-1, 32, 1.0, True, "1", None])
def test_inputs_outside_the_code_group_alphabet_are_refused(bad):
    with pytest.raises(ValueError):
        code.decode(bad)
