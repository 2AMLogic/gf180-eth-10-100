# rtl

Verilog sources.

- `eth_mdio.v` -- the IEEE 802.3 Clause 22 management slave: the MDC/MDIO
  frame (32-bit preamble, start `01`, opcode `10` for a read and `01` for a
  write, 5-bit PHY and register addresses, turnaround, 16 data bits MSB
  first) and registers 0 to 6 (control, status, PHY identifier,
  auto-negotiation advertisement, link partner ability, auto-negotiation
  expansion) with the read-only, self-clearing and latched-bit behaviour
  Clause 22 defines; unimplemented addresses read 0. The serial engine is
  clocked by MDC itself -- MDIO sampled on its rising edge, read data
  launched on the falling edge -- so it needs no clock faster than the
  2.5-20 MHz of proposed spec row 6, and MDC may stop between frames; the
  register block is handed to the rest of the PHY through `clk`. `PHY_ADDR`
  and `PHY_ID` are parameters without defaults: a design that leaves either
  out does not elaborate (Icarus `-g2012`, Yosys `read_verilog -sv`, as
  the runners and this file's header describe). `verification/test_mdio.py`
  compares it bit for bit against `verification/mdio_model.py` on every MDC
  bit time at both ends of the MDC range, through the test-only top
  `verification/mdio_tb.v` that gives it its fixture identity (the
  `hdl_toplevel` of `verification/request-mdio.json`), for proposed spec
  rows 6 and 22 and section 6.4. No spec row is claimed as met by it. Yosys
  synthesizes it with only its standing tri-state notice for the `mdio`
  inout, which is the pad's tristate. Its port list is provisional until the
  spec is ratified (issue #1); integration into a top level, the pad and
  the Clause 28 auto-negotiation that would drive its status inputs are not
  modelled.
- `eth_100basetx_line.v` -- the 100BASE-TX line-coding chain of the IEEE 802.3
  Clause 24 PCS: 4B/5B framing with the /J/ /K/, /T/ /R/ and /I/ code groups,
  the 11-bit side-stream scrambler, NRZI and MLT-3 on the transmit side, and
  the line decode, the descrambler with its synchronisation rule, /J/ /K/
  alignment and the 4B/5B decoder on the receive side, joined by a
  symbol-level loopback (`loopback_en`). It is the `hdl_toplevel` of
  `verification/request-pcs-line.json`; `verification/test_pcs_line.py`
  compares it bit for bit against `verification/pcs_line_model.py` at every
  stage, for proposed spec row 22 and section 6.4. No spec row is claimed as
  met by it. Yosys synthesizes it without a finding. Its port names, the
  nibble-wide MAC interface and its one-unit-interval clock are provisional
  until the spec is ratified (issue #1); the RMII/MII timing, 10BASE-T,
  auto-negotiation, the CDR, the elasticity buffer and the analog pin
  contract are not modelled.
- `eth_10baset.v` -- the 10BASE-T digital line side of IEEE 802.3 Clause 14:
  Manchester coding with the preamble and SFD and the start-of-idle on the
  transmit side, an oversampling Manchester decoder with preamble
  alignment, end-of-frame detection and a code-violation flag on the
  receive side, normal link pulse generation and detection with a link
  monitor, and the jabber cut-off and release timers. Its line side is a
  two-level symbol (`tx_level`) and a drive enable (`tx_en`); the MAC side
  is a bit stream (`tx_bit` with `tx_valid`, `rx_bit` with `rx_valid`,
  `rx_eop` and `rx_error`); `link_up` and `jabber` are levels for the
  `link_up` and `jabber_detect` inputs of `eth_mdio.v`. Clocking: a 10 Mb/s
  half bit is 50 ns, 2.5 periods of the spec's 50 MHz REF_CLK, so the block
  takes its own clock, `clk`, with `CLK_PERIOD_NS` (10 ns, 100 MHz, by
  default) dividing 50 ns; every half bit is `50 / CLK_PERIOD_NS` cycles,
  the transmitter's bit cells start at reset release, and the receiver
  samples the line twice per bit, 20 ns after the transitions it locks to.
  Generating that clock is out of scope here; the 50 MHz reference cannot
  time this block on one edge and both its edges would place the mid-bit
  transitions within the duty-cycle error of row 8 (up to 3 ns). The
  timers are parameters in nanoseconds: the spec's 100 ns and 16 ms link
  pulse, a 64 ms link failure (inside the 50-150 ms window), the
  DP83848C's 85 ms and 500 ms jabber timers, 7 link pulses to link up, and
  a 56-bit minimum preamble; the datasheet values are marked confirm in
  `verification/eth_10baset_model.py`. It is the `hdl_toplevel`
  `eth_10baset_tb` of `verification/request-10baset.json`, the test-only
  top that shortens the timers for the bench;
  `verification/test_10baset.py` compares the transmitter against
  `verification/eth_10baset_model.py` on every cycle and the receiver and
  link monitor against it frame by frame and pulse by pulse, for proposed
  spec row 22 and section 6.4. No spec row is claimed as met by it. Yosys
  synthesizes it without a finding. Its port list and timers are
  provisional until the spec is ratified (issue #1); the MAC interface is a
  bit-stream contract (not RMII or MII), and the squelch comparator,
  polarity correction, the line driver, full-duplex carrier and collision
  behaviour and the Clause 28 fast link pulses are not modelled.
- `eth_10_100_pcs.v` -- the minimal PCS smoke stub the digital harness
  bootstraps against: 4B/5B encode, a loopback mux, and a decoder that flags
  invalid code groups. It is the `hdl_toplevel` of
  `verification/request-pcs-loopback.json` and of the place-and-route starter
  `flow/request-par.json`. Not the 10/100BASE-TX PCS design: its port list is
  provisional until the spec is ratified (issue #1).
