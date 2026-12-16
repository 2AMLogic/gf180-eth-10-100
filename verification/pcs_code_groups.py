"""Golden reference for the 4B/5B code groups of 100BASE-TX (IEEE 802.3
Clause 24 / ANSI X3.263), written straight from the standard's table.

Written as a pair of plain dictionaries with no clocks, no strobes and no
pipeline -- deliberately sharing no structure with ``rtl/eth_10_100_pcs.v``
-- so a testbench comparing the RTL against it catches the RTL's mistakes
rather than a shared one (the pattern ``gf180-usb2-phy``'s
``verification/usb_bit_model.py`` set). Pure standard library: importable
inside and outside the simulator.

Of the 32 five-bit words, 16 are data code groups and 7 are control code
groups (I, J, K, T, R, S, H); the remaining 9 are invalid on the wire.
"""

from __future__ import annotations

#: nibble -> code group, MSB first as a 5-bit integer.
DATA_CODES: dict[int, int] = {
    0x0: 0b11110, 0x1: 0b01001, 0x2: 0b10100, 0x3: 0b10101,
    0x4: 0b01010, 0x5: 0b01011, 0x6: 0b01110, 0x7: 0b01111,
    0x8: 0b10010, 0x9: 0b10011, 0xA: 0b10110, 0xB: 0b10111,
    0xC: 0b11010, 0xD: 0b11011, 0xE: 0b11100, 0xF: 0b11101,
}

#: control-group name -> code group.
CONTROL_CODES: dict[str, int] = {
    "I": 0b11111, "J": 0b11000, "K": 0b10001, "T": 0b01101,
    "R": 0b00111, "S": 0b11001, "H": 0b00100,
}

#: code group -> nibble, the inverse of :data:`DATA_CODES`.
DATA_BY_CODE: dict[int, int] = {code: nibble for nibble, code in DATA_CODES.items()}


def encode(nibble: int) -> int:
    """The data code group for ``nibble`` (0..15)."""
    if not isinstance(nibble, int) or isinstance(nibble, bool) or not 0 <= nibble <= 15:
        raise ValueError(f"a nibble is an integer in 0..15, got {nibble!r}")
    return DATA_CODES[nibble]


def decode(code: int) -> tuple[str, int | str | None]:
    """``("data", nibble)``, ``("control", name)`` or ``("invalid", None)``
    for a 5-bit code group."""
    if not isinstance(code, int) or isinstance(code, bool) or not 0 <= code <= 31:
        raise ValueError(f"a code group is an integer in 0..31, got {code!r}")
    if code in DATA_BY_CODE:
        return "data", DATA_BY_CODE[code]
    for name, control in CONTROL_CODES.items():
        if control == code:
            return "control", name
    return "invalid", None


def invalid_codes() -> list[int]:
    """The code groups that are neither data nor control, ascending."""
    return [code for code in range(32) if decode(code)[0] == "invalid"]


__all__ = ["DATA_CODES", "CONTROL_CODES", "DATA_BY_CODE", "encode", "decode", "invalid_codes"]
