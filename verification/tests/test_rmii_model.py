"""Hermetic tests for the RMII golden model (``verification/rmii_model.py``):
the di-bit order of a byte, the preamble and SFD, what the PHY consumes from
a MAC at each speed, and the receive cycles it expects, with literal
checks for carrier loss, nibble padding and the error cycle.
"""

import pytest
import rmii_model as model


def cycles(dibits_, crs=1, er=0):
    return [(dibit, crs, er) for dibit in dibits_]


def test_a_byte_is_its_least_significant_pair_first():
    assert model.byte_dibits(0x55) == [1, 1, 1, 1]
    assert model.byte_dibits(0xD5) == [1, 1, 1, 3]
    assert model.byte_dibits(0x01) == [1, 0, 0, 0]
    assert model.byte_dibits(0x80) == [0, 0, 0, 2]
    assert model.dibits([0x12, 0x34]) == [2, 0, 1, 0, 0, 1, 3, 0]


def test_a_mac_frame_is_preamble_sfd_and_frame():
    assert model.mac_frame([0xAB, 0xCD]) == [0x55] * 7 + [0xD5, 0xAB, 0xCD]
    assert model.preamble_sfd_dibits() == [1] * 31 + [3]


def test_refuses_what_is_not_a_byte_or_a_dibit():
    with pytest.raises(ValueError):
        model.byte_dibits(256)
    with pytest.raises(ValueError):
        model.dibits([True])
    with pytest.raises(ValueError):
        model.rx_dibits_100([16])
    with pytest.raises(ValueError):
        model.tx_bits_10([-1])


def test_tx_100_hands_the_line_the_nibbles_after_the_first_preamble_octet():
    # Six preamble bytes, the SFD and the frame: low nibble first.
    assert model.tx_nibbles_100([0x01, 0x23]) == [5] * 12 + [5, 0xD, 1, 0, 3, 2]
    assert model.tx_nibbles_100([]) == [5] * 12 + [5, 0xD]


def test_tx_10_hands_the_line_the_bits_after_the_sfd():
    assert model.tx_bits_10([0x01, 0x80]) == [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]
    assert model.tx_bits_10([]) == []
    assert model.tx_bits_10([0x55]) == [1, 0] * 4


def test_rx_100_regenerates_one_preamble_octet_then_the_nibbles():
    assert model.rx_dibits_100([0xA]) == cycles([1, 1, 1, 1, 2, 2])
    assert model.nibble_dibits(0xD) == [1, 3]
    assert model.rx_dibits_100([]) == []


def test_rx_10_regenerates_the_whole_preamble_and_sfd_then_the_pairs():
    # Two bits make a di-bit, the first in rxd[0]: 0 then 1 is 2, 1 then 0 is 1.
    assert model.rx_dibits_10([0, 1, 1, 0]) == cycles([1] * 31 + [3, 2, 1])
    assert model.rx_dibits_10([]) == []
    assert model.pairs([1, 1, 0]) == ([3], 0)


def test_a_partial_nibble_is_padded_after_its_last_dibit():
    odd = model.rx_dibits_10([0, 0, 0, 0, 1, 1])
    assert odd == cycles([1] * 31 + [3, 0, 0, 3, 0])
    assert model.rx_dibits_10([0, 0, 1, 1]) == cycles([1] * 31 + [3, 0, 3])


def test_crs_dv_encodes_carrier_loss_without_changing_the_data_slots():
    frame = model.rx_dibits_100([0xD, 0xA, 0xF])
    assert model.with_carrier(frame, 5) == cycles([1, 1, 1, 1, 1, 3]) + [
        (2, 0, 0), (2, 1, 0), (3, 0, 0), (3, 1, 0),
    ]
    short = model.rx_dibits_10([0, 1, 1, 0])
    assert model.with_carrier(short, 0)[:4] == [(1, 1, 0), (1, 1, 0), (1, 0, 0), (1, 1, 0)]
    assert model.with_carrier(short, 0)[-2:] == [(2, 0, 0), (1, 1, 0)]


def test_coding_error_replaces_the_remaining_dibits_at_100_mbps():
    broken = model.rx_dibits_100([0, 0, 15], error_at=1)
    assert broken == cycles([1] * 4 + [0] * 2) + cycles([1] * 4, er=1)
    assert model.with_carrier(broken, 6)[-4:] == [(1, 0, 1), (1, 1, 1)] * 2


def test_bad_esd_corrupts_the_last_nibble_at_100_mbps():
    assert model.rx_dibits_100([0, 15], bad_end=True) == cycles([1] * 4 + [0] * 2) + cycles([2, 3], er=1)


@pytest.mark.parametrize("bits,data", [
    ([], []), ([1], []), ([1, 0], [1, 0]), ([1, 0, 1], [1, 0]), ([1, 0, 1, 1], [1, 3]),
])
def test_a_10_mbps_error_finishes_on_a_nibble_boundary(bits, data):
    abandoned = model.rx_dibits_10(bits, error=True)
    assert abandoned == cycles([1] * 31 + [3] + data) + [model.ERROR] * 2
    assert model.with_carrier(abandoned, 4)[-2:] == [(0, 0, 1), (0, 1, 1)]
    if len(bits) % 2:
        assert model.rx_dibits_10(bits) == abandoned


def test_10_mbps_error_extends_in_whole_nibbles_until_carrier_drops():
    aborted = model.rx_dibits_10([], error=True)
    for active in (36, 37):
        observed = model.with_carrier(aborted, active, hold_error=True)
        assert len(observed) == 38
        assert observed[32:36] == [model.ERROR] * 4
        assert observed[36:] == [(0, int(active == 37), 1), model.ERROR]


def test_streams_and_idle():
    stream = model.rx_stream_100([([0, 0], False), ([0, 0, 0], False)])
    assert stream == model.rx_dibits_100([0, 0]) + model.rx_dibits_100([0, 0, 0])
    assert model.rx_stream_10([([1, 0], False)]) == model.rx_dibits_10([1, 0])
    log = model.idle(3) + model.rx_dibits_100([0]) + model.idle(2)
    assert model.frame_start(log) == 3
    assert model.frame_start(log, 3 + len(model.rx_dibits_100([0]))) is None
    assert model.frame_start(model.idle(2)) is None


def test_the_row_21_frame_is_1526_bytes_with_preamble_and_sfd():
    assert model.ROW_21_FRAME_BYTES == model.PREAMBLE_SFD_BYTES + model.MAX_FRAME_BYTES == 1526
    frame = [0] * model.MAX_FRAME_BYTES
    assert len(model.dibits(model.mac_frame(frame))) == 1526 * 4
    assert len(model.tx_nibbles_100(frame)) == 1525 * 2
    assert len(model.tx_bits_10(frame)) == 1518 * 8
