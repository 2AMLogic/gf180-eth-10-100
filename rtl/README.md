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
  rows 6 and 22 and section 6.4. No spec row is claimed as met by it. Its
  port list is provisional until the spec is ratified (issue #1).
  `eth_autoneg.v` drives its status inputs in that block's bench only.
  Two additions the integrated top needed (issue #51). The register
  extension: addresses 7 to 31 read `ext_rd_data`, selected by
  `ext_rd_addr` in the MDC domain, and an accepted write to them reaches
  `clk` as one `ext_we` pulse with `ext_addr` and `ext_data`, through the
  same toggle as the register block; with `ext_rd_data` at 0 they read 0 and
  ignore writes, as before, which is how both benches tie them. The pad:
  with `TRISTATE_PAD` at 1 (the default) the slave drives the `mdio` inout
  itself, as its bench does; at 0 the pad cell's tristate is outside and
  the slave hands it `mdio_o`, `mdio_oe` and `mdio_i`. Synthesis needs the
  0: Yosys has "only limited support for tri-state logic" and resolves the
  internal form into the read-data flop driving the line unconditionally
  (`flow/records/`, issue #51), which is why `eth_10_100_top.v` has no
  `inout` and gives the pad its three signals.
- `eth_signal_detect.v` -- the digital half of the 100BASE-TX signal detect
  (issue #67; analog half `design/eth_sig_det.sch`): captures the
  comparators' narrow hit pulses and asserts `sd` after 16 consecutive active
  1.28 us windows at 50 MHz, releases it after 16 quiet ones. Bench
  `verification/test_signal_detect.py`. It does not drive `link_ready_100`
  yet (combining it with CDR lock is top-level work).
- `eth_10baset_squelch.v` -- the digital qualification of the 10BASE-T squelch
  comparator (`design/eth_rx_squelch.sch`, issue #66): pulse width, alternation
  and a fixed delay, ahead of `eth_10baset.rx_in` and `eth_autoneg.rx_pulse`.
  Its `rx_carrier_sense` output supplies `eth_rmii.rx_bit_carrier`.
  The rules and the analog/digital split are in `design/README.md`; its bench
  is `verification/test_10baset_squelch.py`
  (`request-squelch.json`). No spec row is claimed as met by it.
- `eth_autoneg.v` -- IEEE 802.3 Clause 28 auto-negotiation: the fast link
  pulse (FLP) burst generator (33 pulse positions: 17 clock pulses, a data
  pulse between them for every 1 of the link code word, D0 first), an FLP
  receiver that measures the intervals between pulses against inclusive
  clock and data windows and rejects everything else (a normal link pulse
  included), the base-page exchange with its three match conditions
  (ability, acknowledge, consistency), arbitration with priority
  resolution over 100BASE-TX and 10BASE-T at full and half duplex, and
  parallel detection with its fault. Line side: `flp_pulse` to send and
  `rx_pulse` from the link pulse detector, plus the `link_ready_100` and
  `link_ready_10` status levels, so the block does not depend on the
  10BASE-T or signal-detect blocks. Register side: the ports of
  `eth_mdio.v` -- `control` (bit 12 enables negotiation; with it at 0 bits
  13 and 8 force the mode), `an_advertisement`, the `phy_reset` and
  `an_restart` pulses in, and `link_up`, `an_complete`, `lp_ability`,
  `lp_an_able`, `lp_next_page_able`, `page_received` and
  `parallel_detect_fault` out. `mode_valid`, `speed_100` and `full_duplex`
  say what to enable; `an_state`, `rx_word` with `rx_word_valid` and the
  three match conditions are there for observation. Clocking and units:
  `clk` is provisionally the spec's 50 MHz REF_CLK (`CLK_PERIOD_NS` 20),
  every timer parameter is in nanoseconds and a whole number of clock
  cycles, and `ACK_BURSTS` is a count; at the defaults a pulse is 5 cycles,
  a pulse position 3125, the clock pulse spacing 6250 and the burst period
  800000. The section 6.4 values are defaults: 100 ns pulses, 62.5 us
  positions, a 16 ms burst period and the 125 us +- 14 us clock window.
  What section 6.4 does not give is marked confirm, with its source, in
  `verification/autoneg_model.py`: the 62.5 us +- 7 us data window, the bit
  order of the link code word, the priority order, 8 acknowledge bursts, a
  64 ms idle time, a 1.5 s break link time, a 750 ms autoneg wait and an
  800 ms link fail inhibit time, and the choices (only the transmit
  windows are accepted; a rejected burst breaks a run of three; parallel
  detection enables a half duplex mode only when it is advertised; a ready
  link is not acted on while a burst is being received or words are
  arriving, so a 10BASE-T link monitor that counts fast link pulses as
  link pulses does not start a parallel detection; after a parallel
  detection fault the block is silent for the break link time and tries
  again). `page_received` is a level for the whole of complete
  acknowledge (128 ms at the defaults) and `parallel_detect_fault` for the
  break link time, long enough for `eth_mdio.v` to sample on MDC; with MDC
  stopped for all of that time the latched bit of register 6 is not set,
  while the result itself (`an_complete`, `lp_ability`, `lp_an_able`) is a
  level and stays. Next pages are not exchanged: the block sends next page
  0 and reports the partner's bit. It is instantiated by the test-only top
  `verification/autoneg_tb.v` (the `hdl_toplevel` of
  `verification/request-autoneg.json`): two instances with shortened
  timers back to back, the management slave on one of them, and one
  instance at the default section 6.4 timers;
  `verification/test_autoneg.py` compares it against
  `verification/autoneg_model.py` pulse for pulse and word for word, for
  proposed spec rows 7 and 22 and section 6.4. No spec row is claimed as met
  by it. Yosys synthesizes it without a finding (about 1050 cells, 213 of
  them flip-flops). Its port list and timers are provisional until the spec
  is ratified (issue #1); remote fault handling, Auto-MDIX and a 10BASE-T
  link monitor that tells fast link pulses from normal ones are not
  modelled. `tx_enable` (issue #51) holds the burst generator while the
  line driver is not provisioned, as the arbitration's own transmit-disable
  state does: a burst under way stops at once and the next starts whole,
  and COMPLETE_ACKNOWLEDGE, which counts bursts sent, waits. The bench tops
  tie it to 1; `eth_10_100_top.v` drives it from the trim commit.
- [`eth_100basetx_cdr.v`](eth_100basetx_cdr.v) recovers 100BASE-TX data
  from eight retimed slicer samples per 125 MHz clock. It tracks the
  transition phase, applies each measured correction one clock later,
  selects the eye center and passes zero, one or two
  symbols per word to `eth_100basetx_rx` in `eth_100basetx_line.v`.
  `rx_valid` qualifies a recovered nibble. `rx_locked` reports descrambler
  lock. Tie `freeze` low for normal operation. The sampler interface is
  provisional. [DR-0003](../spec/decision-records/DR-0003-100basetx-cdr.md)
  describes the filter, wrap handling and timing reserve.

  **Receive latency (issue #166).** The shared receiver is a three-stage
  pipeline (MLT-3 decode; descrambler and lock; framing), so every `rx_`
  output leaves 2 `line_clk` cycles (16 ns) later than it did from the
  single-cycle receiver, on the CDR path and on the fixed-rate line path
  alike. `verification/test_cdr.py` and `verification/test_pcs_line.py`
  compare every output at exactly that offset. The 100 Mb/s RMII writer
  adds 1 more cycle (8 ns) before its receive buffer
  (`verification/test_rmii.py`), 3 cycles (24 ns) in all. The receiver's
  relock rule also reads the framing state one word later than the symbol
  order would give, so in a stream that is losing symbols lock can drop one
  word later than before. On the transmit side the RMII adapter registers
  the buffer status it acts on, so a nibble is seen one `line_clk` later.

  No row of `spec/target-spec.md` limits receive or transmit data latency
  directly. Row 20 bounds CDR lock time (10 us), which the CDR bench times
  at the outputs, latency included; row 21 bounds slips and drops, not
  delay; row 22 cites the 88-bit descrambler window, and the lock indication
  still asserts inside it; row 5 bounds RMII pin timing against REF_CLK.

  The later restructuring of the framing stage, the descrambler's IDLE
  tests, the CDR's symbol count and the FIFO pointers adds no latency:
  every output keeps the cycle described above.

  The pre-route netlist meets the 8 ns `line_clk` constraint at
  `ss_125C_3v00` with ideal clocks and no wire model. See the measured
  setup and hold margins in the [STA record](../flow/records/20261229-234402-917a63f-sta.md).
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
  auto-negotiation, the elasticity buffer and the analog pin contract
  are not modelled. This top uses the shared receiver at a fixed one
  symbol per clock, bypassing the CDR. `TX_ONLY` (issue #51, default 0)
  leaves the receive half out with every `rx_` output at rest, for a top
  that takes its symbols from `eth_100basetx_cdr.v`, which has its own copy
  of the receiver; `eth_10_100_top.v` instantiates it that way.
- `eth_10baset.v` -- the 10BASE-T digital line side of IEEE 802.3 Clause 14:
  Manchester coding in the IEEE 802.3 order (a 1 low then high; issue #45
  found it reversed) with the preamble and SFD and the start-of-idle on the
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
- `eth_rmii.v` -- the RMII Rev 1.2 MAC interface (issue #46; proposed spec
  rows 5, 21 and 22, section 5): 2-bit data, one 50 MHz `ref_clk`, `crs_dv`
  and `rx_er`, between a MAC and the two line blocks. Transmit at 100
  Mb/s consumes the first preamble octet (it is /J/ /K/ on the wire) and
  hands `eth_100basetx_line` the nibbles on `line_clk` (125 MHz, derived
  from REF_CLK, DR-0001 D6); transmit at 10 Mb/s samples each di-bit in
  the middle of its ten-cycle cell, consumes the preamble and SFD, and
  hands `eth_10baset` the bits on `ten_clk` (100 MHz) at its cell starts,
  the cell grid counted from the same reset. Receive regenerates the
  preamble (one octet at 100 Mb/s, the whole preamble and SFD at 10 Mb/s)
  and streams the data on `ref_clk`. Line activity drives `crs_dv` before
  the preamble is ready, with `rxd` zero while decoding starts or `10` for
  a bad 100 Mb/s SSD. When carrier ends, `crs_dv` toggles as buffered
  di-bits drain. A new carrier cannot cancel the previous frame's drain.
  With less than 44 quiet di-bit times between carriers, the reader waits
  for the next frame's FIFO handoff before presenting its carrier prefix.
  A 100 Mb/s coding error substitutes
  `01` di-bits through the end of the frame. A malformed end delimiter
  invalidates the FCS.
  At 10 Mb/s an error after SFD completes any partial nibble and asserts
  `rx_er` for whole nibbles through carrier loss. The writer ignores any
  embedded SFD after the error until squelch closes. Four asynchronous FIFOs with
  gray-coded pointers cross `ref_clk` with `line_clk` and `ten_clk` (the list is in the header,
  with every synchronizer); the receive buffers empty between frames, so
  the rate difference of row 21 is absorbed in the interframe gap, and the
  sticky `fault` bits report a buffer that ran dry or dropped an entry.
  Supply `speed_100` synchronously to `ref_clk` and change it while both
  directions are idle, including the receive drain interval. The start
  of a transmit frame latches the selected speed through `tx_en` falling.
  To time `line_clk` (issue #166) the 100 Mb/s receive entry is registered
  before its buffer and the transmit side acts on a registered copy of the
  buffer's head and status. The 10 Mb/s transmitter also registers its
  FIFO head and empty flag together (#207). A start that misses the
  pre-cell decision by that extra `ten_clk` cycle waits for the next bit
  cell. Once started, the adapter consumes at most one entry per cell.
  Its buffer depths are parameters, so a cut copy is the negative control
  of the rate-offset tests. Bench `verification/test_rmii.py` through
  `verification/rmii_tb.v` (`request-rmii.json`) against
  `verification/rmii_model.py`, with the two line blocks instantiated
  beside it and a far-end 10BASE-T block on a clock at +-100 ppm. The
  [digital flow](../flow/README.md) checks pin timing at the top level,
  including the receive output delay cells. No spec row is claimed met.
  Its port list is provisional until the spec is ratified (issue #1); the
  line IPG is the MAC's less the start latency (at most `TX100_START`
  nibble times at 100 Mb/s and four cells at 10 Mb/s), the CDR that feeds
  `rx_valid` and the top level are not modelled.
- `constraints/rmii.sdc` -- row 5's RMII timing (setup 4 ns, hold 2 ns,
  output delay 2 to 14 ns against 50 MHz REF_CLK) as SDC constraints for
  the setup and hold STA of section 6.4; not claimed met.
- `eth_tx_trim.v` -- the transmit amplitude trim provisioning of proposed
  row 10 and section 6.3 (issue #51): two vendor shadow registers for the
  6-bit codes of each mode, their commit, and the committed pair the line
  driver uses. The vendor registers are the extension of `eth_mdio.v`:
  16 (0x10) `TRIM_100` [5:0], 17 (0x11) `TRIM_10` [5:0], 18 (0x12) `TRIM`
  (write 0xA5C1 to commit, 0xA5C0 to disable; read [0] committed, [1]
  reference ready, [2] TX enabled, [3] a commit was rejected since reset,
  [4] both codes written since reset) and 19 (0x13) `STATUS`, read-only,
  the top fills it with `eth_rmii.v`'s fault bits. A commit is taken only
  while nothing is committed and only once both codes were written since
  reset; anything else is rejected and sets the sticky [3]; a wrong key is
  an ignored write. The codes in use change at a commit and nowhere else,
  so changing either code requires disabling TX before another commit.
  Reset, `rst_n` or the register block's `phy_reset`, clears everything.
  The registers live on REF_CLK where the gate is; the read side is the
  MDC domain through two stages. Bench: `verification/test_top.py`.
  No spec row is claimed as met by it.
- `eth_10_100_top.v` -- the digital top level (issue #51): the RMII
  interface, the 100BASE-TX line coding and CDR, the 10BASE-T line side,
  Clause 28 auto-negotiation, the Clause 22 slave with its trim extension
  and the glue between them, in the place of the smoke stub as the
  toplevel of `flow/`. Its digital ports are spec section 5's (`ref_clk`,
  `rst_n`, `mdc`, `txd`, `tx_en`, `rxd`, `crs_dv`, `rx_er`); `mdio` is the
  pad cell's, given as `mdio_i`, `mdio_o` and `mdio_oe`. Everything else is
  provisional until the spec is ratified and the pin contract exists:
  the derived clocks `line_clk` (125 MHz), `ten_clk` (100 MHz, which
  DR-0001 D6 does not derive and no record gives a source) and
  `ref_ready`; the driver's `tx_100_level`/`tx_100_en`, `tx_10_level`/
  `tx_10_en`, `tx_pulse` and the committed `tx_trim_100`/`tx_trim_10`;
  the receiver's `rx_samples` (DR-0003's eight phases), the squelch
  comparators `rx_sq_pos`/`rx_sq_neg`/`rx_sq_dat` and the signal detect's
  `sd_dp`/`sd_dn`; and the resolved `link_up`, `speed_100`,
  `full_duplex`. The transmit gate is the trim pair committed and the
  reference ready: while it is 0 the fast link pulse generator is held,
  the 100BASE-TX symbol is 0 with the enable low and the 10BASE-T enable
  is low, so TX is disabled after reset until it is provisioned. The
  resolved mode selects the RMII speed, which driver may go on the line
  (neither while no mode is resolved) and which receiver is active (the
  squelch comparators are gated off in 100BASE-TX, the CDR is held in
  reset in 10BASE-TX). `link_up` as register 1 sees it is the
  arbitration's link and the gate. `PHY_ADDR` and `PHY_ID` have no
  default, as the slave's. Bench: `verification/test_top.py` through
  `verification/eth_top_tb.v` (two tops back to back);
  `flow/request-synth.json` synthesizes it. No spec row is claimed as met
  by it.
- `eth_10_100_pcs.v` -- the minimal PCS smoke stub the digital harness
  bootstraps against: 4B/5B encode, a loopback mux, and a decoder that flags
  invalid code groups. It is the `hdl_toplevel` of
  `verification/request-pcs-loopback.json`, the runner's default request,
  and no longer of `flow/`, whose requests name `eth_10_100_top` (issue
  #51). Not the 10/100BASE-TX PCS design: its port list is provisional
  until the spec is ratified (issue #1).
