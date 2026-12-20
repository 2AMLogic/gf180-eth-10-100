"""Golden model of the IEEE 802.3 Clause 22 management slave: the MDC/MDIO
frame, the turnaround, and registers 0 to 6.

Written from the frame format and the register rules as a bit-list scanner
and a plain register table, with no clocks, no shift registers and no state
machine variables, and sharing no structure with ``rtl/eth_mdio.v``, so a
bench that compares the RTL against it catches the RTL's mistakes rather than
a shared one. Pure standard library: importable inside and outside the
simulator.

Sources for the rules, fixed here so a bit-exact comparison is reviewable:

* **Frame** (IEEE 802.3 Clause 22.2.4; restated in the datasheets the target
  spec's row 6 cites: TI DP83822 SNLS505H section 7.4.2 and DP83825I SNLS638C
  section 6.3.11, "SMI Protocol" table). A frame is a preamble of 32 ones,
  the start field ``01``, the opcode ``10`` for a read and ``01`` for a
  write, the 5-bit PHY address and 5-bit register address (MSB first), a
  2-bit turnaround and 16 data bits MSB first. MDIO is sampled on the rising
  edge of MDC. For a read the station releases the line for the first
  turnaround bit, the PHY drives ``0`` for the second and follows with the
  data, then releases. For a write the station drives both turnaround bits
  (``10`` in the TI table, ``00`` in the standard's figure; the PHY takes
  no notice of either) and the PHY never drives. The line is pulled high, so
  a released line reads as 1.
* **Frame checking.** The PHY accepts a preamble of 32 ones or more. A
  start field other than ``01`` or an opcode other than ``10``/``01`` ends
  the frame where it stands and the PHY hunts again from the next bit. A
  read whose first turnaround bit is low is an invalid turnaround (DP83822
  section 7.4.2: nothing may drive it) and is abandoned without driving. A
  frame for another PHY address is consumed to its last bit without effect.
  Preamble suppression is not supported.
* **Register 0, control** (DP83822 Table 8-1; DP83848C SNLS266E Table 6-9).
  Bit 15 is the software reset and bit 9 the auto-negotiation restart: both
  self-clearing, so both read 0. Bits 14:10 and 8:7 are writable. Bits 6:0 are
  reserved: writes ignored, read as 0. The reset value is 0x1000 -- bit 12,
  auto-negotiation enable, is the standard's reset value 1 and every other
  bit resets to 0. (The DP83822 straps bits 13, 12 and 8 instead; a strap
  belongs to the board, not to this block.) A write with bit 15 set restores
  every register to its reset value regardless of the other bits written
  with it. A write requests a restart only when bits 12 and 9 are both set.
* **Register 1, status** (DP83822 Table 8-2; DP83848C Table 6-10). All bits
  read-only. Bits 14, 13, 12 and 11 are 1: 100BASE-TX and 10BASE-T, full and
  half duplex. Bit 3 is 1: the PHY auto-negotiates. Bit 0 is 1 for the extended
  registers implemented here. Bits 15 and 10:7 are 0 (no 100BASE-T4,
  100BASE-T2 or extended status register). Bit 6 is 0:
  no preamble suppression. Bit 5, auto-negotiation complete, follows its
  input. Bit 2, link status, is latched low: a link failure clears it and it
  is set again only by a read while the link is up (DP83848C: "Once cleared,
  this bit may only be set by establishing a good link condition and a read
  through the management interface"), so after reset the first read returns
  0. Bit 4, remote fault, and bit 1, jabber detect, are latched high and
  cleared by a read of this register. A read returns the latched values and
  then applies those rules.
* **Registers 2 and 3, PHY identifier** (DP83848C Tables 6-11 and 6-12).
  Read-only. The 32-bit identifier holds the OUI's lower 22 bits in bits
  31:10 (the OUI's two most significant bits are dropped), the 6-bit model
  number in bits 9:4 and the 4-bit revision in bits 3:0. Register 2 is bits
  31:16 and register 3 is bits 15:0.
* **Register 4, auto-negotiation advertisement** (DP83822 Table 8-5;
  DP83848C Table 6-13). Bits 13, 11, 10, 8:5 and 4:0 are writable: remote fault,
  asymmetric pause, pause, the four 10/100 abilities and the IEEE 802.3
  selector. This base-page-only PHY keeps next-page bit 15 clear, like the
  LAN8720A (section 4.2.5). Bits 14, 12 and 9 are reserved: writes ignored,
  read as 0. The reset value is 0x01E1: every ability advertised and the
  selector 00001.
* **Register 5, link partner ability** (DP83822 Table 8-6; DP83848C Table
  6-14). Read-only: the link code word as received, from the input. Bit 12
  is reserved and reads 0.
* **Register 6, auto-negotiation expansion** (DP83822 Table 8-7; DP83848C
  Table 6-16). Read-only. Bits 15:5 are 0. Bit 4, parallel detection fault,
  and bit 1, page received, are latched high and cleared by a read of this
  register. Bit 3, link partner next page able, and bit 0, link partner
  auto-negotiation able, follow their inputs. Bit 2, local next page able,
  is 0: this design sends no next pages.
* **Unimplemented addresses** (7 to 31) read 0 and ignore writes.
* **Status inputs** are resampled on MDC through two stages, so an input
  reaches the registers two MDC rising edges after it changes. Link loss
  sampled by the PHY clock is retained across gaps in MDC.

Every event input has priority over the read that would clear it: an input
still asserted at the read keeps its bit latched.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import NamedTuple

PREAMBLE_BITS = 32
#: the start field, as sent: ``01``
ST = (0, 1)
OP_WRITE = (0, 1)
OP_READ = (1, 0)
#: opcode, PHY address, register address, turnaround, data
FIELD_BITS = 30
#: the field bit that decides a read: the first turnaround bit
TURNAROUND_INDEX = 12

REG_BMCR, REG_BMSR, REG_PHYID1, REG_PHYID2, REG_ANAR, REG_ANLPAR, REG_ANER = range(7)
REGISTERS = 32

#: register 0 after reset: auto-negotiation enabled (bit 12), nothing else
BMCR_RESET = 0x1000
#: register 0 bits that keep a write: 14:10 and 8:7
BMCR_WRITABLE = 0x7D80
BMCR_AN_ENABLE = 0x1000
BMCR_RESET_BIT = 0x8000
BMCR_RESTART_BIT = 0x0200
#: 10/100 full and half duplex, auto-negotiation and the extended register set
BMSR_ABILITIES = 0x7809
BMSR_AN_COMPLETE = 0x0020
BMSR_REMOTE_FAULT = 0x0010
BMSR_LINK_UP = 0x0004
BMSR_JABBER = 0x0002
#: register 4 after reset: every 10/100 ability (8:5) and the IEEE 802.3 selector 00001
ANAR_RESET = 0x01E1
#: register 4 bits that keep a write: 13, 11, 10, 8:5 and the selector
ANAR_WRITABLE = 0x2DFF
#: register 5 bit 12 is reserved
ANLPAR_RESERVED = 0x1000
ANER_PARALLEL_FAULT = 0x0010
ANER_LP_NEXT_PAGE = 0x0008
ANER_PAGE_RECEIVED = 0x0002
ANER_LP_AN_ABLE = 0x0001

EVENT_NONE = "none"
EVENT_RESET = "reset"
EVENT_RESTART = "restart"

#: MDC rising edges an input takes to cross its two synchronizer stages
STATUS_SYNC_EDGES = 2


@dataclass(frozen=True)
class Status:
    """The live status inputs of the PHY, as presented on the ports."""

    link_up: bool = False
    an_complete: bool = False
    remote_fault: bool = False
    jabber: bool = False
    lp_ability: int = 0
    parallel_detect_fault: bool = False
    lp_next_page_able: bool = False
    page_received: bool = False
    lp_an_able: bool = False

    def __post_init__(self):
        ability = self.lp_ability
        if isinstance(ability, bool) or not isinstance(ability, int) or not 0 <= ability <= 0xFFFF:
            raise ValueError(f"lp_ability is a 16-bit link code word, got {ability!r}")
        for name in ("link_up", "an_complete", "remote_fault", "jabber", "parallel_detect_fault",
                     "lp_next_page_able", "page_received", "lp_an_able"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} is a flag, got {getattr(self, name)!r}")


NO_STATUS = Status()


class Drive(NamedTuple):
    """What the PHY puts on MDIO during one bit time."""

    driving: bool
    bit: int = 0


RELEASED = Drive(False, 0)


def _word(value: int, bits: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < (1 << bits):
        raise ValueError(f"{what} is a {bits}-bit unsigned value, got {value!r}")
    return value


def _bits(value: int, bits: int) -> list[int]:
    """A word as a bit list, most significant bit first."""
    return [(value >> shift) & 1 for shift in range(bits - 1, -1, -1)]


def phy_identifier(oui: int, model: int, revision: int) -> int:
    """The 32-bit PHY identifier: the OUI's lower 22 bits, the 6-bit model
    number and the 4-bit revision."""
    return (_word(oui, 24, "oui") & 0x3FFFFF) << 10 | _word(model, 6, "model") << 4 | _word(revision, 4, "revision")


def write_frame(phyad: int, reg: int, data: int, ta=(1, 0)) -> list[int]:
    """The 64 bits a station sends to write ``data`` to register ``reg`` of
    PHY ``phyad``: preamble, start, opcode, addresses, turnaround and data,
    most significant bit first. ``ta`` is the station's turnaround pair."""
    if len(ta) != 2 or any(bit not in (0, 1) for bit in ta):
        raise ValueError(f"the write turnaround is two bits, got {ta!r}")
    word = _word(phyad, 5, "phyad") << 21 | _word(reg, 5, "reg") << 16 | _word(data, 16, "data")
    tail = _bits(word, 26)
    return [1] * PREAMBLE_BITS + list(ST) + list(OP_WRITE) + tail[:10] + list(ta) + tail[10:]


def read_frame(phyad: int, reg: int, ta1=None) -> list[int | None]:
    """The 64 bit times of a read of register ``reg`` of PHY ``phyad``: the
    station's bits through the register address, then ``ta1`` (``None`` is
    the released line, the standard's turnaround) and 17 released bit times
    the PHY fills."""
    word = _word(phyad, 5, "phyad") << 5 | _word(reg, 5, "reg")
    if ta1 not in (None, 0, 1):
        raise ValueError(f"the first turnaround bit is 0, 1 or None (released), got {ta1!r}")
    return [1] * PREAMBLE_BITS + list(ST) + list(OP_READ) + _bits(word, 10) + [ta1] + [None] * 17


@dataclass
class RegisterBlock:
    """Registers 0 to 6 with their reset values, writable bits, latches and
    the events a write can raise. ``value`` is what a read returns right
    now; ``read`` and ``write`` are one MDC rising edge's worth of a frame's
    effect, as is ``tick``, which only resamples the status inputs.
    ``events`` lists the event of every write in order, ``"none"`` included."""

    phy_addr: int
    phy_id: int
    bmcr: int = BMCR_RESET
    anar: int = ANAR_RESET
    link_up_latched: bool = False
    remote_fault_latched: bool = False
    jabber_latched: bool = False
    parallel_fault_latched: bool = False
    page_received_latched: bool = False
    live: Status = NO_STATUS
    events: list[str] = field(default_factory=list)

    def __post_init__(self):
        _word(self.phy_addr, 5, "phy_addr")
        _word(self.phy_id, 32, "phy_id")
        self._link_down_seen = False
        self._link_uninterrupted = False
        self._sync = deque([(NO_STATUS, False)] * STATUS_SYNC_EDGES, maxlen=STATUS_SYNC_EDGES)

    def value(self, address: int) -> int:
        """The value a read of ``address`` returns, with no side effect."""
        live = self.live
        if address == REG_BMCR:
            return self.bmcr
        if address == REG_BMSR:
            link_ok = self.link_up_latched and self._link_uninterrupted
            return (BMSR_ABILITIES | live.an_complete * BMSR_AN_COMPLETE
                    | self.remote_fault_latched * BMSR_REMOTE_FAULT | link_ok * BMSR_LINK_UP
                    | self.jabber_latched * BMSR_JABBER)
        if address == REG_PHYID1:
            return self.phy_id >> 16
        if address == REG_PHYID2:
            return self.phy_id & 0xFFFF
        if address == REG_ANAR:
            return self.anar
        if address == REG_ANLPAR:
            return live.lp_ability & ~ANLPAR_RESERVED
        if address == REG_ANER:
            return (self.parallel_fault_latched * ANER_PARALLEL_FAULT | live.lp_next_page_able * ANER_LP_NEXT_PAGE
                    | self.page_received_latched * ANER_PAGE_RECEIVED | live.lp_an_able * ANER_LP_AN_ABLE)
        return 0

    def read(self, address: int) -> int:
        """One rising edge that reads ``address``: the value returned to the
        station, after which the latched bits follow their rules."""
        return self.edge(NO_STATUS, ("read", address))

    def write(self, address: int, data: int) -> str:
        """One rising edge that completes a write frame: the effect on the
        register block and the event it raised."""
        return self.edge(NO_STATUS, ("write", address, data))

    def phy_tick(self, status: Status) -> None:
        """Capture link loss between serial samples, including while MDC is stopped."""
        if not status.link_up:
            self._link_down_seen = True

    def tick(self, status: Status = NO_STATUS) -> None:
        """One rising edge with no frame action: the status inputs are
        resampled and the latches follow them."""
        self.edge(status)

    def edge(self, status: Status, action=None):
        """One MDC rising edge. ``status`` is the raw input at that edge and
        ``action`` an optional ``("read", address)`` or
        ``("write", address, data)`` that completes on it. Returns the value
        a read returns, else the event a write raised, else ``None``.

        Everything is decided from the state before the edge, as registered
        logic decides it: the read value, the latches, the event set that
        wins over a read's clear, and a reset's clear that wins for this
        edge alone.
        """
        if not isinstance(status, Status):
            raise TypeError(f"status is a Status, got {status!r}")
        live = self.live
        reading = action[1] if action is not None and action[0] == "read" else None
        result = None
        event = EVENT_NONE
        reset = False
        if action is not None:
            kind, address = action[:2]
            if address not in range(REGISTERS):
                raise ValueError(f"register address is 0..31, got {address!r}")
            if kind == "read":
                result = self.value(address)
            elif kind == "write":
                data = _word(action[2], 16, "data")
                if address == REG_BMCR:
                    if data & BMCR_RESET_BIT:
                        reset = True
                        event = EVENT_RESET
                    else:
                        self.bmcr = data & BMCR_WRITABLE
                        if self.bmcr & BMCR_AN_ENABLE and data & BMCR_RESTART_BIT:
                            event = EVENT_RESTART
                elif address == REG_ANAR:
                    self.anar = data & ANAR_WRITABLE
                self.events.append(event)
            else:
                raise ValueError(f"unknown frame action {action!r}")

        def latched(current, asserted, cleared):
            if reset or asserted:
                return not reset and asserted
            return current and not cleared

        self.link_up_latched = live.link_up if reading == REG_BMSR else (
            not reset and self.link_up_latched and self._link_uninterrupted
        )
        self.remote_fault_latched = latched(self.remote_fault_latched, live.remote_fault, reading == REG_BMSR)
        self.jabber_latched = latched(self.jabber_latched, live.jabber, reading == REG_BMSR)
        self.parallel_fault_latched = latched(self.parallel_fault_latched, live.parallel_detect_fault, reading == REG_ANER)
        self.page_received_latched = latched(self.page_received_latched, live.page_received, reading == REG_ANER)
        if reset:
            self.bmcr, self.anar = BMCR_RESET, ANAR_RESET
        # Synchronize the live pins and whether the link stayed up throughout
        # this interval. A recovered link can report a loss and rearm on the
        # same read. A link that is still down cannot rearm.
        self._sync.append((status, status.link_up and not self._link_down_seen))
        self.live, self._link_uninterrupted = self._sync[0]
        self._link_down_seen = False
        return result if reading is not None else (event if action is not None else None)


def _number(bits) -> int:
    return int("".join(str(bit) for bit in bits), 2)


class Slave:
    """The management slave as a scanner over the station's bit stream: it
    takes the bits one MDC rising edge at a time and says what the PHY put
    on MDIO after each. ``None`` is a released line."""

    def __init__(self, registers: RegisterBlock):
        self.registers = registers
        self.ones = 0
        self.start_pending = False
        self.field: list[int] | None = None
        self.to_send: list[Drive] = []

    def run(self, bits, status: Status = NO_STATUS) -> list[Drive]:
        """Feed ``bits`` (the value at each successive rising edge, ``None``
        when the station releases the line) with the status inputs held at
        ``status``; returns the drive after each edge, so the entry ``k`` is
        what the station samples at the edge after ``k``."""
        states = []
        for bit in bits:
            states.append(self.edge(bit, status))
        return states

    def edge(self, bit, status: Status) -> Drive:
        """Sample one station bit and return the drive for the next bit time."""
        if bit is None:
            bit = 1
        elif bit not in (0, 1):
            raise ValueError(f"a bit is 0, 1 or None (released), got {bit!r}")
        action = None
        if self.field is None and self.start_pending:
            self.start_pending = False
            if bit == 1:
                self.field = []
            else:
                self.ones = 0
        elif self.field is None:
            if bit == 1:
                self.ones = min(self.ones + 1, PREAMBLE_BITS)
            elif self.ones == PREAMBLE_BITS:
                self.start_pending = True
            else:
                self.ones = 0
        else:
            self.field.append(bit)
            action = self._field_action(self.field, bit)
            if self.field is not None and len(self.field) == FIELD_BITS:
                self.field = None
                self.ones = 0
        value = self.registers.edge(status, action)
        if action is not None and action[0] == "read":
            self.to_send = [Drive(True, 0)] + [Drive(True, data) for data in _bits(value, 16)]
        return self.to_send.pop(0) if self.to_send else RELEASED

    def _field_action(self, field: list[int], bit: int):
        """The frame action the field bits collected so far call for, or
        ``None``. Abandons a frame that fails its checks."""
        if len(field) == 2 and tuple(field) not in (OP_WRITE, OP_READ):
            self._abandon()
        elif len(field) == TURNAROUND_INDEX + 1:
            opcode, phyad, regad = field[:2], _number(field[2:7]), _number(field[7:12])
            if opcode == list(OP_READ) and phyad == self.registers.phy_addr:
                if bit == 0:
                    self._abandon()
                else:
                    return ("read", regad)
        elif len(field) == FIELD_BITS:
            opcode, phyad, regad, data = field[:2], _number(field[2:7]), _number(field[7:12]), _number(field[14:30])
            if opcode == list(OP_WRITE) and phyad == self.registers.phy_addr:
                return ("write", regad, data)
        return None

    def _abandon(self):
        self.field = None
        self.ones = 0
