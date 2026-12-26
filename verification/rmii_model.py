"""Golden model of the RMII Rev 1.2 adapter between a MAC and the
100BASE-TX and 10BASE-T line blocks of this PHY (proposed spec rows 5, 21
and 22, section 5).

Written from the RMII and Ethernet rules as plain functions over lists of
di-bits, with no clocks, no strobes and no pipeline stages, and sharing no
structure with ``rtl/eth_rmii.v``, so a bench that compares the RTL against
it catches the RTL's mistakes rather than a shared one. Pure standard
library: importable inside and outside the simulator.

Conventions, fixed here so a di-bit-exact comparison is reproducible:

* **Di-bits.** RMII carries 2 bits per REF_CLK cycle. A byte leaves as its
  least significant pair first: ``0x55`` is ``01, 01, 01, 01`` and a nibble
  is two di-bits, low pair first (``0xD`` is ``1, 3``). A di-bit is written
  as the integer ``rxd[1:0]`` in 0..3, and an RMII receive cycle as
  ``(rxd, crs_dv, rx_er)``.
* **What a MAC sends.** Preamble (seven bytes of ``0x55``), the start frame
  delimiter ``0xD5`` and the frame from destination address to FCS.
* **Transmit, 100 Mb/s.** /J/ /K/ stand for the first preamble octet on the
  wire, so the PHY consumes the first four di-bits and hands
  ``eth_100basetx_line`` the rest as nibbles, low pair first (the MII
  order): the remaining six preamble bytes, the SFD and the frame.
* **Transmit, 10 Mb/s.** ``eth_10baset`` generates preamble and SFD itself,
  so the PHY consumes the first 32 di-bits and hands it the frame's bits
  after the SFD, least significant bit first, one per bit cell.
* **Receive.** The line side delivers a frame without the preamble the PHY
  must regenerate: at 100 Mb/s the nibbles from the second preamble octet
  on (after /J/ /K/); at 10 Mb/s the bits after the SFD. The RMII frame is
  the whole preamble and SFD, then the data: one di-bit per REF_CLK cycle
  at 100 Mb/s, one held for ten cycles at 10 Mb/s (the model lists each
  di-bit once; holding it is timing). The bits of a 10 Mb/s pair are
  ``rxd[0]`` then ``rxd[1]``.
* **CRS_DV.** Asserted while carrier is present, including before data is
  decoded. RXD is 00 until the preamble, or 10 during a bad 100 Mb/s SSD.
  Once carrier is lost, buffered data uses low CRS_DV for the
  first di-bit of each nibble and high for the second. A 10 Mb/s frame
  that ends on the first di-bit of a nibble is zero padded in the second
  slot. The frame functions list valid slots, and ``with_carrier`` models
  CRS_DV given the number of slots before carrier loss. That loss applies
  through the last di-bit of the frame even if a new carrier has arrived.
* **RX_ER.** At 100 Mb/s, a coding error replaces the remaining di-bits
  with 01. A malformed ESD corrupts the last nibble to invalidate the FCS.
  At 10 Mb/s a coding error or dangling bit completes any partial nibble
  with a zero di-bit, then sends complete error nibbles with ``rxd`` 00
  and ``rx_er`` 1 through carrier loss, including an error just after SFD.

Elasticity is timing, not content: whatever the rate difference between
the far-end source and REF_CLK, every frame appears on RMII as this model
lists it, so a slip or drop inside a frame is a mismatch.
"""

from __future__ import annotations

PREAMBLE_BYTE = 0x55
PREAMBLE_BYTES = 7
SFD_BYTE = 0xD5
#: the preamble and SFD a MAC sends, and that the PHY regenerates on receive
PREAMBLE_SFD_BYTES = PREAMBLE_BYTES + 1
#: the smallest and largest Ethernet frames from destination address to FCS
MIN_FRAME_BYTES = 64
MAX_FRAME_BYTES = 1518
#: the longest frame the spec's row 21 names, preamble and SFD included
ROW_21_FRAME_BYTES = 1526

#: an RMII cycle with nothing on it
IDLE = (0, 0, 0)
#: one di-bit of a 10 Mb/s error nibble before encoding carrier loss
ERROR = (0, 1, 1)


def check_bytes(data) -> list[int]:
    bytes_ = list(data)
    if any(not isinstance(byte, int) or isinstance(byte, bool) or not 0 <= byte <= 255 for byte in bytes_):
        raise ValueError("bytes must be integers in 0..255")
    return bytes_


def check_nibbles(nibbles) -> list[int]:
    nibbles = list(nibbles)
    if any(not isinstance(nibble, int) or isinstance(nibble, bool) or not 0 <= nibble <= 15 for nibble in nibbles):
        raise ValueError("nibbles must be integers in 0..15")
    return nibbles


def nibble_dibits(nibble: int) -> list[int]:
    """One nibble as its two di-bits, low pair first: ``0xD`` is ``1, 3``."""
    if not isinstance(nibble, int) or isinstance(nibble, bool) or not 0 <= nibble <= 15:
        raise ValueError(f"a nibble is an integer in 0..15, got {nibble!r}")
    return [nibble & 3, (nibble >> 2) & 3]


def check_bits(bits) -> list[int]:
    bits = list(bits)
    if any(bit not in (0, 1) for bit in bits):
        raise ValueError("bits must be 0 or 1")
    return bits


def lsb_bits(data) -> list[int]:
    """Bytes as bits, least significant bit of each byte first (the order
    Ethernet sends them)."""
    return [(byte >> shift) & 1 for byte in check_bytes(data) for shift in range(8)]


def byte_dibits(byte: int) -> list[int]:
    """One byte as its two di-bits, least significant pair first."""
    if not isinstance(byte, int) or isinstance(byte, bool) or not 0 <= byte <= 255:
        raise ValueError(f"a byte is an integer in 0..255, got {byte!r}")
    return [(byte >> shift) & 3 for shift in (0, 2, 4, 6)]


def dibits(data) -> list[int]:
    """Bytes as di-bits, least significant pair of each byte first."""
    return [dibit for byte in check_bytes(data) for dibit in byte_dibits(byte)]


def mac_frame(frame: list[int]) -> list[int]:
    """What a MAC sends for a frame: the preamble, the SFD and the frame
    from destination address to FCS."""
    return [PREAMBLE_BYTE] * PREAMBLE_BYTES + [SFD_BYTE] + check_bytes(frame)


def preamble_sfd_dibits() -> list[int]:
    """The preamble and SFD as RMII di-bits: ``01`` thirty-one times, then ``11``."""
    return dibits(mac_frame([]))


def tx_nibbles_100(frame: list[int]) -> list[int]:
    """The nibbles the PHY hands the 100BASE-TX line block for a MAC frame:
    every di-bit after the first preamble octet, which /J/ /K/ replace."""
    after_jk = dibits(mac_frame(frame))[4:]
    return [after_jk[index] | (after_jk[index + 1] << 2) for index in range(0, len(after_jk), 2)]


def tx_bits_10(frame: list[int]) -> list[int]:
    """The bits the PHY hands the 10BASE-T block for a MAC frame: the frame
    after the SFD, least significant bit first. The block adds the preamble."""
    return lsb_bits(mac_frame(frame)[PREAMBLE_SFD_BYTES:])


def with_carrier(cycles, carrier_slots: int, *, hold_error=False) -> list[tuple[int, int, int]]:
    """Encode carrier loss on nibble boundaries throughout the drain."""
    if hold_error and cycles and cycles[-1][2]:
        # Complete the first error nibble whose second slot sees carrier low.
        end = max(len(cycles), 2 * (carrier_slots // 2 + 1))
        cycles = cycles + [ERROR] * (end - len(cycles))
    return [
        (dibit, int(index == 0 or index < carrier_slots or index % 2), rx_er)
        for index, (dibit, _, rx_er) in enumerate(cycles)
    ]


def rx_dibits_100(nibbles, *, error_at: int | None = None, bad_end=False) -> list[tuple[int, int, int]]:
    """The RMII receive cycles of a 100BASE-TX frame whose line-side nibbles
    (from the second preamble octet on) are ``nibbles``: one octet of
    preamble regenerated, then the nibbles as di-bits. ``error_at`` is
    the index of the first invalid group; ``bad_end`` marks a broken ESD."""
    nibbles = check_nibbles(nibbles)
    data = [(dibit, 1, 0) for dibit in byte_dibits(PREAMBLE_BYTE)]
    if not nibbles:
        return data + [(1, 1, 1)] * 2 if bad_end else []
    for index, nibble in enumerate(nibbles):
        if error_at is not None and index >= error_at:
            data.extend([(1, 1, 1)] * 2)
        elif bad_end and index == len(nibbles) - 1:
            data.extend((dibit, 1, 1) for dibit in nibble_dibits(nibble ^ 1))
        else:
            data.extend((dibit, 1, 0) for dibit in nibble_dibits(nibble))
    return data


def pairs(bits) -> list[int]:
    """Bits two at a time into di-bits, first bit in bit 0. An odd last bit
    is returned beside them."""
    bits = check_bits(bits)
    pairs_ = [bits[index] | (bits[index + 1] << 1) for index in range(0, len(bits) - 1, 2)]
    return pairs_, bits[-1] if len(bits) % 2 else None


def rx_dibits_10(bits, error: bool = False) -> list[tuple[int, int, int]]:
    """The RMII receive cycles of a 10BASE-T frame whose line-side bits (after
    the SFD) are ``bits``: the whole preamble and SFD regenerated, then the
    bits in di-bits. A dangling last bit, or ``error``, abandons the frame."""
    dibits_, dangling = pairs(bits)
    data = [(dibit, 1, 0) for dibit in dibits_]
    if len(data) % 2:
        data.append((0, 1, 0))
    if error or dangling is not None:
        data.extend([ERROR, ERROR])
    if not data:
        return []
    preamble = [(dibit, 1, 0) for dibit in preamble_sfd_dibits()]
    return preamble + data


def idle(cycles: int) -> list[tuple[int, int, int]]:
    """``cycles`` RMII receive cycles with carrier sense low."""
    return [IDLE] * cycles


def rx_stream_100(frames) -> list[tuple[int, int, int]]:
    """Consecutive 100BASE-TX receive frames as one cycle list, each as
    ``(nibbles, bad_end)``, with nothing between them."""
    return [cycle for nibbles, bad_end in frames for cycle in rx_dibits_100(nibbles, bad_end=bad_end)]


def rx_stream_10(frames) -> list[tuple[int, int, int]]:
    """Consecutive 10BASE-T receive frames as one cycle list, each as
    ``(bits, error)``, with nothing between them."""
    return [cycle for bits, error in frames for cycle in rx_dibits_10(bits, error)]


def frame_start(log, start: int = 0) -> int | None:
    """The first index at or after ``start`` whose cycle is not idle: where
    carrier is reported or a frame's first preamble di-bit is presented."""
    for index in range(start, len(log)):
        if tuple(log[index]) != IDLE:
            return index
    return None
