// eth_10_100_top.v -- the digital top level of the 10/100BASE-TX PHY: the
// RMII MAC interface, the 100BASE-TX line coding and clock and data
// recovery, the 10BASE-T line side, Clause 28 auto-negotiation, the Clause
// 22 management slave, the transmit trim provisioning and the glue between
// them. It takes the place of the smoke stub rtl/eth_10_100_pcs.v as the
// toplevel of flow/ (issue #51).
//
//   txd, tx_en --> u_rmii --> u_line (eth_100basetx_line) --> tx_100_level, tx_100_en --> the driver
//   rx_samples --> u_cdr (eth_100basetx_cdr) --> u_rmii --> rxd, crs_dv, rx_er
//   txd, tx_en --> u_rmii --> u_ten (eth_10baset) --> tx_10_level, tx_10_en --> the driver
//   rx_sq_* --> u_squelch --> u_ten --> u_rmii
//   mdc, mdio_i/o/oe --> u_mdio --> u_autoneg --> tx_pulse (fast link pulses)
//                                  --> u_trim --> the committed trim codes
//   rx_sq_* --> u_squelch.link_pulse --> u_autoneg.rx_pulse
//   sd_dp, sd_dn --> u_sd; u_sd.sd && u_cdr.rx_locked --> u_autoneg.link_ready_100
//   u_ten.link_up --> u_autoneg.link_ready_10
//
// Digital ports of spec section 5: ref_clk, rst_n, mdc, txd, tx_en, rxd,
// crs_dv and rx_er. mdio is the pad cell's: this top hands it mdio_i,
// mdio_o and mdio_oe instead of driving a bidirectional line itself, since
// Yosys resolves an internal tristate into a direct driver (eth_mdio.v's
// header, flow/README.md). Everything else is provisional until the spec is
// ratified (issue #1) and the digital-to-analog pin contract exists:
//
//   line_clk, ten_clk  the 125 MHz clock of eth_100basetx_line and
//                      eth_100basetx_cdr and the 100 MHz clock of
//                      eth_10baset (DR-0001 D6 derives both from REF_CLK
//                      through the clock multiplier of #50, which does not
//                      exist yet; D6 derives 25, 10 and 125 MHz and no
//                      100 MHz, so that clock has no source in the record
//                      and is a boundary input here until the clocking
//                      record changes).
//   ref_ready          the reference start-up is complete: REF_CLK and the
//                      clocks derived from it are stable. TX waits for it
//                      (section 6.3) as it waits for the trim commit.
//   tx_100_level/en    the 100BASE-TX driver's MLT-3 symbol (2'b00, 01, 11
//                      = 0, +1, -1) and enable, synchronous to line_clk.
//   tx_10_level/en     the 10BASE-TX driver's two-level symbol (1 = the
//                      positive level) and enable: data, normal link pulses
//                      and the start-of-idle, synchronous to ten_clk.
//   tx_pulse           a fast link pulse of the 10BASE-TX amplitude range,
//                      synchronous to ref_clk.
//   tx_trim_100/10     the committed amplitude codes of each mode (row 10).
//   rx_samples         the eight retimed slicer samples per line_clk, tap 0
//                      in [1:0] through tap 7 in [15:14] (DR-0003).
//   rx_sq_pos/neg/dat  the 10BASE-T squelch comparators (eth_10baset_squelch).
//   sd_dp, sd_dn       the signal detect comparators, active low (eth_signal_detect).
//   link_up, speed_100, full_duplex
//                      the resolved link as register 1 and the RMII speed
//                      select see it, for a MAC that reads them directly.
//
// What is not in this top: the line driver, the receive front end, the
// samplers, the clock multiplier and their pin contract (analog, design/),
// the pad ring, and the register 0 loopback, isolate and power-down bits.
//
// Clocks and resets. ref_clk (RMII REF_CLK, 50 MHz) times the management
// slave's register block, the auto-negotiation, the trim block, the signal
// detect and the RMII block's MAC side. Every block resets from rst_n; the
// blocks that reset synchronously are released on their own clock's edge,
// and the two that reset asynchronously (eth_mdio.v, eth_signal_detect.v)
// take it directly. Release rst_n synchronous to ref_clk: the derived
// clocks are rate-synchronous to it, and the RMII and 10BASE-T transmit
// cell grids count from the release.
//
// The transmit gate (section 6.3). tx_enable is the trim pair committed
// and the reference ready, on ref_clk; it reaches the other two domains
// through two stages each. While it is 0 nothing reaches the driver: the
// fast link pulse generator is held (eth_autoneg.v's tx_enable), the
// 100BASE-TX symbol is 0 with the enable low, and the 10BASE-T enable is
// low. The 10BASE-T gate also opens only on a cycle whose enable is low,
// so the first pulse or frame through it is whole. Reset clears the
// committed state, so TX is disabled after reset until it is provisioned.
//
// The link. link_ready_100 is the signal detect and the descrambler lock;
// link_ready_10 is eth_10baset's link monitor. The mode the arbitration
// resolves selects the RMII speed, which driver is allowed on the line
// and which receiver is active: in 100BASE-TX the squelch comparators are
// gated off (the MLT-3 idle would otherwise raise its carrier), and in
// 10BASE-T the CDR is held in reset. While no mode is resolved neither
// driver is enabled and only fast link pulses go out. link_up as the
// management slave sees it is the arbitration's link and tx_enable: a PHY
// that cannot transmit has no link to report.

`default_nettype none

module eth_10_100_top #(
    // No default on purpose: the address is the board's strap and the
    // identifier is assigned to the design (eth_mdio.v).
    parameter [4:0]  PHY_ADDR,
    parameter [31:0] PHY_ID,
    // eth_autoneg.v's clock (REF_CLK) and timers, at its defaults
    // (section 6.4 where given).
    parameter integer CLK_PERIOD_NS        = 20,
    parameter integer FLP_WIDTH_NS         = 100,
    parameter integer FLP_POSITION_NS      = 62_500,
    parameter integer FLP_BURST_NS         = 16_000_000,
    parameter integer RX_CLOCK_MIN_NS      = 111_000,
    parameter integer RX_CLOCK_MAX_NS      = 139_000,
    parameter integer RX_DATA_MIN_NS       = 55_500,
    parameter integer RX_DATA_MAX_NS       = 69_500,
    parameter integer RX_IDLE_NS           = 64_000_000,
    parameter integer BREAK_LINK_NS        = 1_500_000_000,
    parameter integer AUTONEG_WAIT_NS      = 750_000_000,
    parameter integer LINK_FAIL_INHIBIT_NS = 800_000_000,
    parameter integer ACK_BURSTS           = 8,
    // eth_10baset.v's clock (ten_clk) and timers, at its defaults.
    parameter integer TEN_CLK_PERIOD_NS    = 10,
    parameter integer NLP_WIDTH_NS         = 100,
    parameter integer NLP_PERIOD_NS        = 16_000_000,
    parameter integer LINK_FAIL_NS         = 64_000_000,
    parameter integer JABBER_CUTOFF_NS     = 85_000_000,
    parameter integer JABBER_RELEASE_NS    = 500_000_000,
    parameter integer EOP_HIGH_NS          = 250,
    parameter integer NLP_DETECT_MIN_NS    = 50,
    parameter integer NLP_DETECT_MAX_NS    = 200,
    parameter integer NLP_QUIET_NS         = 2000,
    parameter integer LINK_PULSES_TO_UP    = 7,
    parameter integer MIN_PREAMBLE_BITS    = 56,
    // eth_signal_detect.v, at its defaults (a 1.28 us window, 16 each way).
    parameter integer SD_WINDOW_CYCLES     = 64,
    parameter integer SD_ON_WINDOWS        = 16,
    parameter integer SD_OFF_WINDOWS       = 16
) (
    // Management, spec section 5; mdio through the pad cell's buffers.
    input  wire        ref_clk,
    input  wire        rst_n,
    input  wire        mdc,
    input  wire        mdio_i,
    output wire        mdio_o,
    output wire        mdio_oe,

    // RMII, spec section 5.
    input  wire [1:0]  txd,
    input  wire        tx_en,
    output wire [1:0]  rxd,
    output wire        crs_dv,
    output wire        rx_er,

    // Provisional: clocks and reference start-up.
    input  wire        line_clk,
    input  wire        ten_clk,
    input  wire        ref_ready,

    // Provisional: digital to analog, transmit.
    output wire [1:0]  tx_100_level,
    output wire        tx_100_en,
    output wire        tx_10_level,
    output wire        tx_10_en,
    output wire        tx_pulse,
    output wire [5:0]  tx_trim_100,
    output wire [5:0]  tx_trim_10,

    // Provisional: analog to digital, receive.
    input  wire [15:0] rx_samples,
    input  wire        rx_sq_pos,
    input  wire        rx_sq_neg,
    input  wire        rx_sq_dat,
    input  wire        sd_dp,
    input  wire        sd_dn,

    // The resolved link.
    output wire        link_up,
    output wire        speed_100,
    output wire        full_duplex
);

  // ---------------------------------------------------------------- the nets

  // Management.
  wire [15:0] control, an_advertisement, lp_ability;
  wire        phy_reset, an_restart;
  wire        an_complete, pd_fault, lp_np_able, page_received, lp_an_able;
  wire [15:0] ext_rd_data;
  wire [4:0]  ext_rd_addr;
  wire        ext_we;
  wire [4:0]  ext_addr;
  wire [15:0] ext_data;
  wire [4:0]  rmii_fault;

  // The arbitration's results, the transmit gate, the 10BASE-T status.
  wire        an_link_up, mode_valid, an_speed_100, an_full_duplex;
  wire        committed, tx_enable;
  wire        flp_pulse, sq_link_pulse, sd;
  wire        cdr_locked, ten_link_up, ten_jabber;

  // Line side, 100BASE-TX (line_clk).
  wire [3:0]  nibble_to_line;
  wire        valid_to_line, ready_from_line;
  wire [1:0]  line_level;
  wire [3:0]  rx_nibble;
  wire        rx_valid, rx_eop, rx_error, rx_in_frame, rx_carrier, rx_false_carrier, rx_group_valid;
  wire [1:0]  rx_end_skip;

  // Line side, 10BASE-T (ten_clk).
  wire        bit_to_line, bit_valid_to_line;
  wire        bit_from_line, bit_valid_from_line, bit_eop_from_line, bit_error_from_line;
  wire        ten_level_raw, ten_en_raw;
  wire        sq_data, sq_carrier;

  // The RMII speed select: the resolved mode, 10BASE-T until there is one.
  // It changes while the arbitration restarts, with no mode and no carrier.
  wire        rmii_speed_100 = mode_valid && an_speed_100;
  // Which driver is allowed on the line, and which receiver is active.
  wire        mode100 = mode_valid && an_speed_100;
  wire        mode10  = mode_valid && !an_speed_100;

  assign link_up     = an_link_up && tx_enable;
  assign speed_100   = rmii_speed_100;
  assign full_duplex = an_full_duplex;

  // ---------------------------------------------------------------- management

  eth_mdio #(
      .PHY_ADDR (PHY_ADDR),
      .PHY_ID   (PHY_ID),
      .TRISTATE_PAD (0)
  ) u_mdio (
      .clk               (ref_clk),
      .rst_n             (rst_n),
      .mdc               (mdc),
      .mdio              (),
      .mdio_oe           (mdio_oe),
      .mdio_i            (mdio_i),
      .mdio_o            (mdio_o),
      .ext_rd_data       (ext_rd_data),
      .ext_rd_addr       (ext_rd_addr),
      .ext_we            (ext_we),
      .ext_addr          (ext_addr),
      .ext_data          (ext_data),
      .link_up           (link_up),
      .an_complete       (an_complete),
      .remote_fault      (1'b0),
      .jabber_detect     (ten_jabber),
      .lp_ability        (lp_ability),
      .parallel_detect_fault (pd_fault),
      .lp_next_page_able (lp_np_able),
      .page_received     (page_received),
      .lp_an_able        (lp_an_able),
      .control           (control),
      .an_advertisement  (an_advertisement),
      .phy_reset         (phy_reset),
      .an_restart        (an_restart)
  );

  // ---------------------------------------------------------------- transmit gate

  // The reference start-up through two stages, then the gate.
  reg [1:0] ref_ready_s;
  reg       tx_enable_r;
  wire      ref_ready_sync = ref_ready_s[1];
  always @(posedge ref_clk) begin
    if (!rst_n) begin
      ref_ready_s <= 2'b00;
      tx_enable_r <= 1'b0;
    end else begin
      ref_ready_s <= {ref_ready_s[0], ref_ready};
      tx_enable_r <= committed && ref_ready_s[1];
    end
  end
  assign tx_enable = tx_enable_r;

  eth_tx_trim u_trim (
      .clk         (ref_clk),
      .rst_n       (rst_n),
      .phy_reset   (phy_reset),
      .ext_we      (ext_we),
      .ext_addr    (ext_addr),
      .ext_data    (ext_data),
      .mdc         (mdc),
      .ext_rd_addr (ext_rd_addr),
      .ext_rd_data (ext_rd_data),
      .ref_ready   (ref_ready_sync),
      .tx_enable   (tx_enable),
      .aux_status  ({11'b0, rmii_fault}),
      .committed   (committed),
      .code_100    (tx_trim_100),
      .code_10     (tx_trim_10)
  );

  // ---------------------------------------------------------------- auto-negotiation

  // The 100BASE-TX lock and the 10BASE-T link monitor are levels in
  // other domains.
  reg [1:0] cdr_locked_s, ten_link_up_s;
  always @(posedge ref_clk) begin
    if (!rst_n) begin
      cdr_locked_s  <= 2'b00;
      ten_link_up_s <= 2'b00;
    end else begin
      cdr_locked_s  <= {cdr_locked_s[0], cdr_locked};
      ten_link_up_s <= {ten_link_up_s[0], ten_link_up};
    end
  end

  eth_autoneg #(
      .CLK_PERIOD_NS        (CLK_PERIOD_NS),
      .FLP_WIDTH_NS         (FLP_WIDTH_NS),
      .FLP_POSITION_NS      (FLP_POSITION_NS),
      .FLP_BURST_NS         (FLP_BURST_NS),
      .RX_CLOCK_MIN_NS      (RX_CLOCK_MIN_NS),
      .RX_CLOCK_MAX_NS      (RX_CLOCK_MAX_NS),
      .RX_DATA_MIN_NS       (RX_DATA_MIN_NS),
      .RX_DATA_MAX_NS       (RX_DATA_MAX_NS),
      .RX_IDLE_NS           (RX_IDLE_NS),
      .BREAK_LINK_NS        (BREAK_LINK_NS),
      .AUTONEG_WAIT_NS      (AUTONEG_WAIT_NS),
      .LINK_FAIL_INHIBIT_NS (LINK_FAIL_INHIBIT_NS),
      .ACK_BURSTS           (ACK_BURSTS)
  ) u_autoneg (
      .clk               (ref_clk),
      .rst_n             (rst_n),
      .control           (control),
      .an_advertisement  (an_advertisement),
      .phy_reset         (phy_reset),
      .an_restart        (an_restart),
      .link_up           (an_link_up),
      .an_complete       (an_complete),
      .lp_ability        (lp_ability),
      .parallel_detect_fault (pd_fault),
      .lp_next_page_able (lp_np_able),
      .page_received     (page_received),
      .lp_an_able        (lp_an_able),
      .flp_pulse         (flp_pulse),
      .rx_pulse          (sq_link_pulse),
      .tx_enable         (tx_enable),
      .link_ready_100    (sd && cdr_locked_s[1]),
      .link_ready_10     (ten_link_up_s[1]),
      .mode_valid        (mode_valid),
      .speed_100         (an_speed_100),
      .full_duplex       (an_full_duplex),
      .an_state          (),
      .rx_word           (),
      .rx_word_valid     (),
      .ability_match     (),
      .acknowledge_match (),
      .consistency_match ()
  );

  eth_signal_detect #(
      .WINDOW_CYCLES (SD_WINDOW_CYCLES),
      .ON_WINDOWS    (SD_ON_WINDOWS),
      .OFF_WINDOWS   (SD_OFF_WINDOWS)
  ) u_sd (
      .clk   (ref_clk),
      .rst_n (rst_n),
      .dp    (sd_dp),
      .dn    (sd_dn),
      .sd    (sd)
  );

  // A fast link pulse is a whole burst's first pulse or nothing: the
  // generator is held while TX is disabled, and this register only delays.
  reg tx_pulse_r;
  always @(posedge ref_clk) begin
    if (!rst_n) tx_pulse_r <= 1'b0;
    else        tx_pulse_r <= flp_pulse && tx_enable;
  end
  assign tx_pulse = tx_pulse_r;

  // ---------------------------------------------------------------- line_clk domain

  reg [1:0] tx_en_line_s, mode100_line_s, mode10_line_s;
  reg       tx_100_en_r;
  reg [1:0] tx_100_level_r;
  wire      line_on = tx_en_line_s[1] && mode100_line_s[1];

  always @(posedge line_clk) begin
    if (!rst_n) begin
      tx_en_line_s   <= 2'b00;
      mode100_line_s <= 2'b00;
      mode10_line_s  <= 2'b00;
      tx_100_en_r    <= 1'b0;
      tx_100_level_r <= 2'b00;
    end else begin
      tx_en_line_s   <= {tx_en_line_s[0], tx_enable};
      mode100_line_s <= {mode100_line_s[0], mode100};
      mode10_line_s  <= {mode10_line_s[0], mode10};
      tx_100_en_r    <= line_on;
      tx_100_level_r <= line_on ? line_level : 2'b00;
    end
  end

  assign tx_100_en    = tx_100_en_r;
  assign tx_100_level = tx_100_level_r;

  eth_100basetx_line #(
      .TX_ONLY (1)
  ) u_line (
      .clk      (line_clk),
      .rst_n    (rst_n),
      .tx_nibble(nibble_to_line),
      .tx_valid (valid_to_line),
      .tx_ready (ready_from_line),
      .tx_scr_bit    (),
      .tx_nrzi_level (),
      .tx_level      (line_level),
      .loopback_en   (1'b0),
      .rx_level_in   (2'b00),
      .rx_nibble     (),
      .rx_valid      (),
      .rx_eop        (),
      .rx_error      (),
      .rx_locked     (),
      .rx_in_frame   (),
      .rx_carrier    (),
      .rx_false_carrier (),
      .rx_group_valid  (),
      .rx_end_skip     ()
  );

  // The CDR and the shared receiver it holds: in reset while the mode is
  // 10BASE-TX, so the receiver is quiet and starts clean when it is not.
  eth_100basetx_cdr u_cdr (
      .clk      (line_clk),
      .rst_n    (rst_n && !mode10_line_s[1]),
      .samples  (rx_samples),
      .freeze   (1'b0),
      .rx_nibble     (rx_nibble),
      .rx_valid      (rx_valid),
      .rx_eop        (rx_eop),
      .rx_error      (rx_error),
      .rx_locked     (cdr_locked),
      .rx_in_frame   (rx_in_frame),
      .rx_carrier    (rx_carrier),
      .rx_false_carrier(rx_false_carrier),
      .rx_group_valid  (rx_group_valid),
      .rx_end_skip     (rx_end_skip)
  );

  // ---------------------------------------------------------------- ten_clk domain

  reg [1:0] tx_en_ten_s, mode10_ten_s, mode100_ten_s;
  reg       tx10_gate, tx_10_en_r, tx_10_level_r;

  always @(posedge ten_clk) begin
    if (!rst_n) begin
      tx_en_ten_s   <= 2'b00;
      mode10_ten_s  <= 2'b00;
      mode100_ten_s <= 2'b00;
      tx10_gate     <= 1'b0;
      tx_10_en_r    <= 1'b0;
      tx_10_level_r <= 1'b0;
    end else begin
      tx_en_ten_s   <= {tx_en_ten_s[0], tx_enable};
      mode10_ten_s  <= {mode10_ten_s[0], mode10};
      mode100_ten_s <= {mode100_ten_s[0], mode100};
      // Opens only on a cycle with the enable low: the first emission
      // through the gate is a whole pulse or frame.
      if (!tx_en_ten_s[1] || !mode10_ten_s[1]) begin
        tx10_gate <= 1'b0;
      end else if (!ten_en_raw) begin
        tx10_gate <= 1'b1;
      end
      tx_10_en_r    <= tx10_gate && ten_en_raw;
      tx_10_level_r <= (tx10_gate && ten_en_raw) ? ten_level_raw : 1'b0;
    end
  end

  assign tx_10_en    = tx_10_en_r;
  assign tx_10_level = tx_10_level_r;

  // The squelch comparators are gated off in 100BASE-TX: the MLT-3 idle
  // crosses the 10BASE-T thresholds and would raise a carrier there.
  wire sq_on = !mode100_ten_s[1];

  eth_10baset_squelch u_squelch (
      .clk   (ten_clk),
      .rst_n (rst_n),
      .pos   (rx_sq_pos && sq_on),
      .neg   (rx_sq_neg && sq_on),
      .dat   (rx_sq_dat),
      .rx_data           (sq_data),
      .rx_carrier_sense  (sq_carrier),
      .link_pulse        (sq_link_pulse)
  );

  eth_10baset #(
      .CLK_PERIOD_NS     (TEN_CLK_PERIOD_NS),
      .NLP_WIDTH_NS      (NLP_WIDTH_NS),
      .NLP_PERIOD_NS     (NLP_PERIOD_NS),
      .LINK_FAIL_NS      (LINK_FAIL_NS),
      .JABBER_CUTOFF_NS  (JABBER_CUTOFF_NS),
      .JABBER_RELEASE_NS (JABBER_RELEASE_NS),
      .EOP_HIGH_NS       (EOP_HIGH_NS),
      .NLP_DETECT_MIN_NS (NLP_DETECT_MIN_NS),
      .NLP_DETECT_MAX_NS (NLP_DETECT_MAX_NS),
      .NLP_QUIET_NS      (NLP_QUIET_NS),
      .LINK_PULSES_TO_UP (LINK_PULSES_TO_UP),
      .MIN_PREAMBLE_BITS (MIN_PREAMBLE_BITS)
  ) u_ten (
      .clk      (ten_clk),
      .rst_n    (rst_n),
      .tx_bit   (bit_to_line),
      .tx_valid (bit_valid_to_line),
      .tx_level (ten_level_raw),
      .tx_en    (ten_en_raw),
      .rx_in    (sq_data),
      .rx_bit   (bit_from_line),
      .rx_valid (bit_valid_from_line),
      .rx_eop   (bit_eop_from_line),
      .rx_error (bit_error_from_line),
      .rx_carrier (),
      .link_up  (ten_link_up),
      .jabber   (ten_jabber)
  );

  // ---------------------------------------------------------------- RMII

  // Row 22 requires at least 2 ns from the rising REF_CLK edge to each
  // receive pin. Keep the registers in u_rmii and delay only their outputs.
  wire [1:0] rxd_q;
  wire       crs_dv_q, rx_er_q;
`ifdef GF180_RMII_OUTPUT_DELAY
  // Clock insertion delay also counts toward the 14 ns upper bound.
  gf180mcu_fd_sc_mcu9t5v0__dlyc_4 u_rxd0_delay (.I(rxd_q[0]), .Z(rxd[0]));
  gf180mcu_fd_sc_mcu9t5v0__dlyc_4 u_rxd1_delay (.I(rxd_q[1]), .Z(rxd[1]));
  gf180mcu_fd_sc_mcu9t5v0__dlyc_4 u_crs_delay  (.I(crs_dv_q), .Z(crs_dv));
  gf180mcu_fd_sc_mcu9t5v0__dlyc_4 u_err_delay  (.I(rx_er_q),  .Z(rx_er));
`else
  // Functional RTL without the standard-cell library.
  assign {rxd, crs_dv, rx_er} = {rxd_q, crs_dv_q, rx_er_q};
`endif

  eth_rmii #(
      .TEN_CLK_PERIOD_NS (TEN_CLK_PERIOD_NS)
  ) u_rmii (
      .ref_clk  (ref_clk),
      .rst_n    (rst_n),
      .txd      (txd),
      .tx_en    (tx_en),
      .rxd      (rxd_q),
      .crs_dv   (crs_dv_q),
      .rx_er    (rx_er_q),
      .speed_100(rmii_speed_100),
      .line_clk (line_clk),
      .tx_nibble(nibble_to_line),
      .tx_valid (valid_to_line),
      .tx_ready (ready_from_line),
      .rx_nibble     (rx_nibble),
      .rx_valid      (rx_valid),
      .rx_eop        (rx_eop),
      .rx_error      (rx_error),
      .rx_in_frame   (rx_in_frame),
      .rx_carrier    (rx_carrier),
      .rx_false_carrier(rx_false_carrier),
      .rx_group_valid  (rx_group_valid),
      .rx_end_skip     (rx_end_skip),
      .ten_clk  (ten_clk),
      .tx_bit        (bit_to_line),
      .tx_bit_valid  (bit_valid_to_line),
      .rx_bit        (bit_from_line),
      .rx_bit_valid  (bit_valid_from_line),
      .rx_bit_eop    (bit_eop_from_line),
      .rx_bit_error  (bit_error_from_line),
      .rx_bit_carrier(sq_carrier),
      .fault     (rmii_fault)
  );

endmodule

`default_nettype wire
