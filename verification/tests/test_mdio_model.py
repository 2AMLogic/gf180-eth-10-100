"""Tests for the Clause 22 golden model (``verification/mdio_model.py``).

Hermetic: every expectation here is a literal worked out from the frame
format and the register rules (bit strings, masks, reset values), not a value
the model produced, so the model is pinned independently of the RTL.
"""

from __future__ import annotations

import pytest

import mdio_model as m

ADDR = 0b00011
OTHER = 0b10100
ID = 0xA5A55A5A
SETTLE = 4  #: edges until an input has crossed the synchronizer and latched


def bits16(value):
    return [(value >> shift) & 1 for shift in range(15, -1, -1)]


def preamble():
    return [1] * 32


class TestFrames:
    def test_a_write_frame_is_preamble_start_opcode_address_turnaround_data(self):
        assert m.write_frame(ADDR, 0, 0x1234, ta=(0, 0)) == (
            preamble() + [0, 1] + [0, 1] + [0, 0, 0, 1, 1] + [0, 0, 0, 0, 0] + [0, 0]
            + [int(c) for c in "0001001000110100"]
        )

    def test_the_write_turnaround_is_the_callers(self):
        frame = m.write_frame(ADDR, 4, 0xFFFF, ta=(1, 0))
        assert frame[46:48] == [1, 0]
        assert frame[:46] == preamble() + [0, 1, 0, 1, 0, 0, 0, 1, 1, 0, 0, 1, 0, 0]

    def test_a_read_frame_releases_the_line_after_the_register_address(self):
        frame = m.read_frame(ADDR, 2)
        assert len(frame) == 64
        assert frame[:47] == preamble() + [0, 1] + [1, 0] + [0, 0, 0, 1, 1] + [0, 0, 0, 1, 0] + [None]
        assert frame[47:] == [None] * 17

    def test_a_read_frame_may_drive_the_first_turnaround_bit(self):
        frame = m.read_frame(ADDR, 2, ta1=1)
        assert frame[46] == 1 and frame[47:] == [None] * 17

    def test_frames_are_64_bits_and_refuse_bad_fields(self):
        assert len(m.write_frame(0, 31, 0)) == len(m.read_frame(31, 31, ta1=1)) == 64
        for bad in ({"phyad": 32}, {"phyad": -1}, {"reg": 32}, {"data": 0x10000}, {"data": -1}):
            with pytest.raises(ValueError):
                m.write_frame(**{"phyad": 0, "reg": 0, "data": 0, **bad})
        with pytest.raises(ValueError):
            m.write_frame(0, 0, 0, ta=(0,))
        with pytest.raises(ValueError):
            m.write_frame(0, 0, 0, ta=(2, 0))
        with pytest.raises(ValueError):
            m.read_frame(0, 0, ta1=2)


class TestResponse:
    def regs(self):
        return m.RegisterBlock(phy_addr=ADDR, phy_id=ID)

    def test_a_read_drives_a_zero_then_the_data_msb_first_then_releases(self):
        slave = m.Slave(self.regs())
        states = slave.run(m.read_frame(ADDR, 3), m.Status())
        assert states[:46] == [m.RELEASED] * 46
        assert states[46] == m.Drive(True, 0)
        assert states[47:63] == [m.Drive(True, bit) for bit in bits16(0x5A5A)]
        assert states[63:] == [m.RELEASED]

    def test_the_data_is_the_register_at_the_turnaround_not_earlier(self):
        slave = m.Slave(self.regs())
        states = slave.run(m.read_frame(ADDR, 4), m.Status())
        assert [d.bit for d in states[46:63]] == [0] + bits16(0x01E1)

    def test_a_write_never_drives_and_lands_at_the_last_bit(self):
        regs = self.regs()
        slave = m.Slave(regs)
        states = slave.run(m.write_frame(ADDR, 0, 0x5A5A), m.Status())
        assert states == [m.RELEASED] * 64
        assert regs.value(0) == 0x5800 and regs.bmcr == 0x5800

    def test_the_register_changes_only_after_the_last_data_bit(self):
        regs = self.regs()
        slave = m.Slave(regs)
        frame = m.write_frame(ADDR, 0, 0x0100)
        slave.run(frame[:63], m.Status())
        assert regs.value(0) == m.BMCR_RESET
        slave.run(frame[63:], m.Status())
        assert regs.value(0) == 0x0100

    def test_both_write_turnarounds_are_accepted(self):
        for ta in ((0, 0), (1, 0), (0, 1), (1, 1)):
            regs = self.regs()
            m.Slave(regs).run(m.write_frame(ADDR, 0, 0x0100, ta=ta), m.Status())
            assert regs.value(0) == 0x0100, ta

    def test_a_frame_for_another_phy_is_consumed_without_effect_or_drive(self):
        regs = self.regs()
        slave = m.Slave(regs)
        states = slave.run(m.write_frame(OTHER, 0, 0xFFFF) + m.read_frame(OTHER, 3), m.Status())
        assert states == [m.RELEASED] * 128
        assert regs.value(0) == m.BMCR_RESET and regs.value(3) == 0x5A5A

    def test_the_released_line_reads_as_one_so_a_long_preamble_is_accepted(self):
        slave = m.Slave(self.regs())
        states = slave.run([1] * 70 + m.read_frame(ADDR, 2)[32:], m.Status())
        assert states[:84] == [m.RELEASED] * 84
        assert states[84] == m.Drive(True, 0) and states[85:101] == [m.Drive(True, b) for b in bits16(0xA5A5)]

    @pytest.mark.parametrize(
        "damage",
        [
            pytest.param(lambda f: f[1:], id="31-bit preamble"),
            pytest.param(lambda f: f[:33] + [0] + f[34:], id="start 00"),
            pytest.param(lambda f: f[:34] + [0, 0] + f[36:], id="opcode 00"),
            pytest.param(lambda f: f[:34] + [1, 1] + f[36:], id="opcode 11"),
        ],
    )
    def test_a_damaged_frame_is_ignored_and_the_next_one_decodes(self, damage):
        for broken in (m.read_frame(ADDR, 1), m.write_frame(ADDR, 0, 0x0200)):
            regs = self.regs()
            slave = m.Slave(regs)
            states = slave.run(damage(broken) + m.write_frame(ADDR, 0, 0x0100), m.Status())
            assert [s for s in states if s.driving] == []
            assert regs.value(0) == 0x0100

    def test_a_read_whose_first_turnaround_bit_is_low_is_not_driven(self):
        regs = self.regs()
        slave = m.Slave(regs)
        states = slave.run(m.read_frame(ADDR, 1, ta1=0) + m.read_frame(ADDR, 2), m.Status())
        assert states[:64] == [m.RELEASED] * 64
        assert states[64 + 46] == m.Drive(True, 0)
        assert regs.value(1) == 0x7809, "an abandoned read does not touch the status latches"

    def test_a_frame_is_never_found_inside_a_damaged_one(self):
        short = [1] * 31 + [0, 1, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0] + [0, 0]
        slave = m.Slave(self.regs())
        states = slave.run(short + m.read_frame(ADDR, 0), m.Status())
        assert states[: len(short) + 46] == [m.RELEASED] * (len(short) + 46)
        assert states[len(short) + 46] == m.Drive(True, 0)

    def test_back_to_back_frames_share_one_slave(self):
        slave = m.Slave(self.regs())
        states = slave.run(m.write_frame(ADDR, 0, 0x0140) + m.read_frame(ADDR, 0), m.Status())
        assert states[64 + 46 : 64 + 63] == [m.Drive(True, b) for b in [0] + bits16(0x0100)]

    def test_an_unimplemented_address_is_answered_with_zeros(self):
        regs = self.regs()
        slave = m.Slave(regs)
        states = slave.run(m.read_frame(ADDR, 7) + m.read_frame(ADDR, 31), m.Status())
        assert states[46:63] == [m.Drive(True, 0)] * 17
        assert states[64 + 46 : 64 + 63] == [m.Drive(True, 0)] * 17
        assert states[63:64 + 46] == [m.RELEASED] * 47

    def test_an_idle_line_never_drives(self):
        slave = m.Slave(self.regs())
        assert slave.run([None] * 200, m.Status()) == [m.RELEASED] * 200

    def test_bits_are_0_1_or_released(self):
        slave = m.Slave(self.regs())
        with pytest.raises(ValueError):
            slave.run([2], m.Status())
        with pytest.raises(ValueError):
            slave.run(["1"], m.Status())


class TestRegisterRules:
    def regs(self):
        return m.RegisterBlock(phy_addr=ADDR, phy_id=ID)

    def test_reset_values(self):
        regs = self.regs()
        assert [regs.value(a) for a in range(32)] == [
            0x1000, 0x7809, 0xA5A5, 0x5A5A, 0x01E1, 0, 0,
        ] + [0] * 25

    def test_the_identifier_splits_into_oui_model_and_revision(self):
        regs = self.regs()
        assert regs.value(2) == 0xA5A5 and regs.value(3) == 0x5A5A
        # The DP83848's published identifier: OUI 080017h, model 0Ah, revision 2.
        assert m.phy_identifier(0x080017, 0x0A, 2) == 0x20005CA2
        assert m.phy_identifier(1, 0, 0) == 0x00000400
        with pytest.raises(ValueError):
            m.phy_identifier(0, 0x40, 0)

    def test_control_bits_keep_their_writes_and_reserved_bits_read_zero(self):
        regs = self.regs()
        assert regs.write(0, 0x7DC0) == m.EVENT_NONE and regs.value(0) == 0x7D80
        assert regs.write(0, 0x7FFF) == m.EVENT_RESTART and regs.value(0) == 0x7D80
        assert regs.write(0, 0x1234) == m.EVENT_RESTART and regs.value(0) == 0x1000
        assert regs.write(0, 0x7C40) == m.EVENT_NONE and regs.value(0) == 0x7C00
        assert regs.write(0, 0x0040) == m.EVENT_NONE and regs.value(0) == 0

    def test_restart_requires_auto_negotiation_enabled_in_the_written_word(self):
        regs = self.regs()
        regs.write(0, 0)
        assert regs.write(0, 0x0200) == m.EVENT_NONE and regs.value(0) == 0
        assert regs.write(0, 0x1200) == m.EVENT_RESTART and regs.value(0) == 0x1000
        assert regs.write(0, 0x0200) == m.EVENT_NONE and regs.value(0) == 0

    def test_the_reset_bit_restores_every_register_and_self_clears(self):
        regs = self.regs()
        regs.write(0, 0x7DC0)
        regs.write(4, 0xADFF)
        for _ in range(SETTLE):
            regs.tick(m.Status(link_up=True))
        regs.read(1)
        regs.read(1)
        assert regs.link_up_latched
        assert regs.write(0, 0xFFFF) == m.EVENT_RESET
        assert (regs.value(0), regs.value(4)) == (m.BMCR_RESET, m.ANAR_RESET)
        assert regs.read(0) == 0x1000
        assert not regs.link_up_latched

    def test_the_advertisement_abilities_and_selector_are_writable_the_reserved_bits_are_not(self):
        regs = self.regs()
        regs.write(4, 0xFFFF)
        assert regs.value(4) == 0x2DFF
        regs.write(4, 0x81E1)
        assert regs.value(4) == 0x01E1 and regs.value(6) & 0x04 == 0
        regs.write(4, 0x5C00)
        assert regs.value(4) == 0x0C00

    @pytest.mark.parametrize("address", [1, 2, 3, 5, 6, 7, 15, 31])
    def test_read_only_and_unimplemented_registers_ignore_writes(self, address):
        regs = self.regs()
        before = regs.value(address)
        assert regs.write(address, 0xFFFF) == m.EVENT_NONE
        assert regs.value(address) == before

    def test_the_status_register_composes_abilities_and_inputs(self):
        regs = self.regs()
        live = m.Status(
            link_up=True, an_complete=True, remote_fault=True, jabber=True, lp_ability=0xFFFF,
            parallel_detect_fault=True, lp_next_page_able=True, page_received=True, lp_an_able=True,
        )
        for _ in range(SETTLE):
            regs.tick(live)
        # link status (bit 2) is latched low since reset: no read has re-latched it
        assert regs.value(1) == 0x7809 | 0x0032
        assert regs.value(5) == 0xEFFF
        assert regs.value(6) == 0b11011

    def test_the_status_inputs_arrive_two_edges_late(self):
        regs = self.regs()
        regs.tick(m.Status(an_complete=True))
        assert regs.value(1) & 0x20 == 0
        regs.tick(m.Status(an_complete=True))
        assert regs.value(1) & 0x20 == 0x20
        regs.tick(m.Status())
        assert regs.value(1) & 0x20 == 0x20
        regs.tick(m.Status())
        assert regs.value(1) & 0x20 == 0

    def test_link_status_is_latched_low_until_read(self):
        regs = self.regs()
        for _ in range(SETTLE):
            regs.tick(m.Status(link_up=True))
        assert regs.read(1) & 0x04 == 0, "latched low since reset"
        assert regs.read(1) & 0x04 == 0x04, "set by the read before"
        for _ in range(SETTLE):
            regs.tick(m.Status())
        assert regs.read(1) & 0x04 == 0x00
        for _ in range(SETTLE):
            regs.tick(m.Status(link_up=True))
        assert regs.read(1) & 0x04 == 0x00, "a good link alone does not clear the latch"
        assert regs.read(1) & 0x04 == 0x04

    def test_a_link_drop_is_seen_even_if_the_link_is_back_before_the_read(self):
        regs = self.regs()
        up = m.Status(link_up=True)
        for _ in range(SETTLE):
            regs.tick(up)
        regs.edge(up, ("read", 1))
        assert regs.edge(up, ("read", 1)) & 0x04 == 0x04
        # The PHY clock keeps sampling throughout a gap in MDC.
        regs.phy_tick(m.Status())
        regs.phy_tick(up)
        for _ in range(SETTLE):
            regs.tick(up)
        assert regs.edge(up, ("read", 1)) & 0x04 == 0
        assert regs.edge(up, ("read", 1)) & 0x04 == 0x04

    def test_fault_events_latch_high_and_clear_on_read(self):
        regs = self.regs()
        event = m.Status(remote_fault=True, jabber=True, parallel_detect_fault=True, page_received=True)
        for _ in range(SETTLE):
            regs.tick(event)
        for _ in range(SETTLE):
            regs.tick(m.Status())
        assert regs.value(1) & 0x12 == 0x12 and regs.value(6) & 0x12 == 0x12
        assert regs.read(1) & 0x12 == 0x12
        assert regs.value(1) & 0x12 == 0x00 and regs.value(6) & 0x12 == 0x12
        regs.read(6)
        assert regs.value(6) == 0

    def test_an_event_still_asserted_at_the_read_stays_latched(self):
        regs = self.regs()
        for _ in range(SETTLE):
            regs.tick(m.Status(remote_fault=True))
        assert regs.read(1) & 0x10 == 0x10
        assert regs.read(1) & 0x10 == 0x10
        for _ in range(SETTLE):
            regs.tick(m.Status())
        assert regs.read(1) & 0x10 == 0x10, "the read returns the latched value"
        assert regs.value(1) & 0x10 == 0, "and clears it"

    def test_reading_another_register_does_not_touch_the_latches(self):
        regs = self.regs()
        for _ in range(SETTLE):
            regs.tick(m.Status(remote_fault=True))
        regs.read(0)
        regs.read(6)
        assert regs.value(1) & 0x10 == 0x10

    def test_the_partner_ability_and_expansion_bits_follow_the_inputs(self):
        regs = self.regs()
        for _ in range(SETTLE):
            regs.tick(m.Status(lp_ability=0x45E1, lp_next_page_able=True, lp_an_able=True))
        assert regs.value(5) == 0x45E1 and regs.value(6) == 0x09
        for _ in range(SETTLE):
            regs.tick(m.Status())
        assert regs.value(5) == 0 and regs.value(6) == 0

    def test_a_software_reset_clears_the_latches_for_that_edge_only(self):
        regs = self.regs()
        for _ in range(SETTLE):
            regs.tick(m.Status(remote_fault=True, link_up=True))
        regs.read(1)
        regs.read(1)
        assert regs.remote_fault_latched and regs.link_up_latched
        regs.write(0, 0x8000)
        assert not regs.remote_fault_latched and not regs.link_up_latched
        for _ in range(SETTLE):
            regs.tick(m.Status(remote_fault=True))
        assert regs.remote_fault_latched

    def test_every_write_is_recorded_with_its_event(self):
        regs = self.regs()
        regs.write(4, 0x8201)
        regs.write(1, 0xFFFF)
        regs.write(0, 0x1200)
        regs.write(31, 0xFFFF)
        regs.write(0, 0x8000)
        regs.read(0)
        regs.tick(m.Status())
        assert regs.events == ["none", "none", "restart", "none", "reset"]

    def test_validation(self):
        with pytest.raises(ValueError):
            m.Status(lp_ability=0x10000)
        with pytest.raises(ValueError):
            m.Status(lp_ability=-1)
        with pytest.raises(ValueError):
            m.Status(lp_ability=True)
        with pytest.raises(ValueError):
            m.RegisterBlock(phy_addr=32, phy_id=0)
        with pytest.raises(ValueError):
            m.RegisterBlock(phy_addr=0, phy_id=1 << 32)
