// eth_top_tb.v -- test-only top for the cocotb bench of
// rtl/eth_10_100_top.v: the digital top twice, back to back through the
// channel the bench and this file make between them.
//
//   MAC A --> u_a (eth_10_100_top) --tx_10_level/en, tx_pulse--+--> u_b (eth_10_100_top) --> MAC B
//   station A <--mdio_a--> u_a                               |                        <--mdio_b--> station B
//                                                           +--> u_b.rx_sq_* (the 10BASE-T channel, Verilog)
//   u_a.tx_100_level/en --(the bench samples it: rx_samples_b)--> u_b
//   u_b.tx_100_level/en --(the bench samples it: rx_samples_a)--> u_a
//   u_b.tx_100_* --(this file: the signal detect comparators)--> u_a.sd_dp/dn
//
// The bench's request names this module as its hdl_toplevel because the
// standalone runner (verification/run_cocotb.py) takes no parameter
// overrides: the PHY address and identifier are fixtures here (as in
// mdio_tb.v), and the timers of the auto-negotiation and the 10BASE-T
// block are shortened the way autoneg_tb.v and eth_10baset_tb.v shorten
// them, keeping their order and the relations the blocks require. The
// management slave's tristate is the pad cell's in the top, so this file
// is the pad: it drives each mdio inout from the top's enable and data and
// gives the top the line with a released line reading 1 (the pull-up).
// link_en joins the 10BASE-T sides and the signal detect comparators; at 0
// each side sees a quiet line. The 100BASE-TX receive words are the
// bench's to drive: it samples the far side's symbol stream on eight
// phases, as the slicers and the sampler of design/ would.
`default_nettype none

module eth_top_tb (
    input  wire       ref_clk,
    input  wire       line_clk,
    input  wire       ten_clk,
    input  wire       rst_n,
    input  wire       ref_ready,
    input  wire       link_en,

    // Station A's and station B's management buses.
    input  wire       mdc_a,
    inout  wire       mdio_a,
    input  wire       mdc_b,
    inout  wire       mdio_b,

    // The two RMII interfaces.
    input  wire [1:0] txd_a,
    input  wire       tx_en_a,
    output wire [1:0] rxd_a,
    output wire       crs_dv_a,
    output wire       rx_er_a,
    input  wire [1:0] txd_b,
    input  wire       tx_en_b,
    output wire [1:0] rxd_b,
    output wire       crs_dv_b,
    output wire       rx_er_b,

    // 100BASE-TX: the bench's sampler words.
    input  wire [15:0] rx_samples_a,
    input  wire [15:0] rx_samples_b,

    // The line outputs, for the bench's channel, its checks and its monitors.
    output wire [1:0] tx_100_level_a,
    output wire       tx_100_en_a,
    output wire       tx_10_level_a,
    output wire       tx_10_en_a,
    output wire       tx_pulse_a,
    output wire [5:0] tx_trim_100_a,
    output wire [5:0] tx_trim_10_a,
    output wire [1:0] tx_100_level_b,
    output wire       tx_100_en_b,
    output wire       tx_10_level_b,
    output wire       tx_10_en_b,
    output wire       tx_pulse_b,
    output wire [5:0] tx_trim_100_b,
    output wire [5:0] tx_trim_10_b,

    // The resolved links and the blocks' status, for the bench.
    output wire       link_up_a,
    output wire       speed_100_a,
    output wire       full_duplex_a,
    output wire       link_up_b,
    output wire       speed_100_b,
    output wire       full_duplex_b,
    output wire [4:0] fault_a,
    output wire [4:0] fault_b,
    output wire       sd_a,
    output wire       sd_b,
    output wire       cdr_locked_a,
    output wire       cdr_locked_b,
    output wire       ten_link_up_a,
    output wire       ten_link_up_b
);

  localparam [4:0]  PHY_ADDR = 5'b00011;
  localparam [31:0] PHY_ID   = 32'h0BADC0DE;

  // Auto-negotiation: the fast link pulse position is kept longer than the
  // 10BASE-T link monitor's quiet time (NLP_QUIET_NS), as it is on the
  // spec's timers, so that monitor still counts fast link pulses as link
  // pulses. The receive windows are the position and its double, each
  // narrowed by a pulse width and a half, as autoneg_tb.v narrows them.
  localparam integer CLK_PERIOD_NS        = 20;
  localparam integer FLP_WIDTH_NS         = 80;
  localparam integer FLP_POSITION_NS      = 320;
  localparam integer FLP_BURST_NS         = 12_800;    // 40 positions
  localparam integer RX_CLOCK_MIN_NS      = 580;
  localparam integer RX_CLOCK_MAX_NS      = 700;
  localparam integer RX_DATA_MIN_NS       = 280;
  localparam integer RX_DATA_MAX_NS       = 360;
  localparam integer RX_IDLE_NS           = 51_200;    // four burst periods
  localparam integer BREAK_LINK_NS        = 38_400;    // three burst periods
  localparam integer AUTONEG_WAIT_NS      = 46_080;
  // Longer than the seven link pulses the 10BASE-T link monitor needs at
  // the link pulse period below, with the squelch's delays.
  localparam integer LINK_FAIL_INHIBIT_NS = 153_600;   // twelve burst periods

  // 10BASE-T: the link failure at five link pulse periods, the jabber
  // cut-off at 3000 bits (longer than any frame the bench sends whole).
  localparam integer TEN_CLK_PERIOD_NS    = 10;
  localparam integer NLP_PERIOD_NS        = 8_000;
  localparam integer LINK_FAIL_NS         = 40_000;
  localparam integer JABBER_CUTOFF_NS     = 300_000;
  localparam integer JABBER_RELEASE_NS    = 10_000;
  localparam integer NLP_QUIET_NS         = 120;

  // ---------------------------------------------------------------- the 10BASE-T channel

  // Each side's driver as the other side's squelch comparators: a positive
  // level or a link pulse is above the positive threshold, a negative one
  // below the negative, and dat is the polarity.
  wire a_pos = (tx_10_en_a && tx_10_level_a) || tx_pulse_a;
  wire a_neg = tx_10_en_a && !tx_10_level_a;
  wire b_pos = (tx_10_en_b && tx_10_level_b) || tx_pulse_b;
  wire b_neg = tx_10_en_b && !tx_10_level_b;

  wire sq_pos_a = link_en && b_pos;
  wire sq_neg_a = link_en && b_neg;
  wire sq_dat_a = b_pos;
  wire sq_pos_b = link_en && a_pos;
  wire sq_neg_b = link_en && a_neg;
  wire sq_dat_b = a_pos;

  // The far side's 100BASE-TX symbol through the signal detect comparators
  // (active low while the pin differential is beyond the threshold).
  wire sd_dp_a = !(link_en && tx_100_en_b && (tx_100_level_b == 2'b01));
  wire sd_dn_a = !(link_en && tx_100_en_b && (tx_100_level_b == 2'b11));
  wire sd_dp_b = !(link_en && tx_100_en_a && (tx_100_level_a == 2'b01));
  wire sd_dn_b = !(link_en && tx_100_en_a && (tx_100_level_a == 2'b11));

  // ---------------------------------------------------------------- the pad cells

  wire mdio_oe_a, mdio_oe_b;
  wire mdio_o_a, mdio_o_b;

  assign mdio_a = mdio_oe_a ? mdio_o_a : 1'bz;
  assign mdio_b = mdio_oe_b ? mdio_o_b : 1'bz;

  // ---------------------------------------------------------------- the two PHYs

  eth_10_100_top #(
      .PHY_ADDR (PHY_ADDR),
      .PHY_ID   (PHY_ID),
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
      .TEN_CLK_PERIOD_NS    (TEN_CLK_PERIOD_NS),
      .NLP_PERIOD_NS        (NLP_PERIOD_NS),
      .LINK_FAIL_NS         (LINK_FAIL_NS),
      .JABBER_CUTOFF_NS     (JABBER_CUTOFF_NS),
      .JABBER_RELEASE_NS    (JABBER_RELEASE_NS),
      .NLP_QUIET_NS         (NLP_QUIET_NS)
  ) u_a (
      .ref_clk  (ref_clk),
      .rst_n    (rst_n),
      .mdc      (mdc_a),
      .mdio_i   ((mdio_a === 1'b0) ? 1'b0 : 1'b1),
      .mdio_o   (mdio_o_a),
      .mdio_oe  (mdio_oe_a),
      .txd      (txd_a),
      .tx_en    (tx_en_a),
      .rxd      (rxd_a),
      .crs_dv   (crs_dv_a),
      .rx_er    (rx_er_a),
      .line_clk (line_clk),
      .ten_clk  (ten_clk),
      .ref_ready(ref_ready),
      .tx_100_level (tx_100_level_a),
      .tx_100_en    (tx_100_en_a),
      .tx_10_level  (tx_10_level_a),
      .tx_10_en     (tx_10_en_a),
      .tx_pulse     (tx_pulse_a),
      .tx_trim_100  (tx_trim_100_a),
      .tx_trim_10   (tx_trim_10_a),
      .rx_samples   (rx_samples_a),
      .rx_sq_pos    (sq_pos_a),
      .rx_sq_neg    (sq_neg_a),
      .rx_sq_dat    (sq_dat_a),
      .sd_dp    (sd_dp_a),
      .sd_dn    (sd_dn_a),
      .link_up     (link_up_a),
      .speed_100   (speed_100_a),
      .full_duplex (full_duplex_a)
  );

  eth_10_100_top #(
      .PHY_ADDR (PHY_ADDR),
      .PHY_ID   (PHY_ID),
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
      .TEN_CLK_PERIOD_NS    (TEN_CLK_PERIOD_NS),
      .NLP_PERIOD_NS        (NLP_PERIOD_NS),
      .LINK_FAIL_NS         (LINK_FAIL_NS),
      .JABBER_CUTOFF_NS     (JABBER_CUTOFF_NS),
      .JABBER_RELEASE_NS    (JABBER_RELEASE_NS),
      .NLP_QUIET_NS         (NLP_QUIET_NS)
  ) u_b (
      .ref_clk  (ref_clk),
      .rst_n    (rst_n),
      .mdc      (mdc_b),
      .mdio_i   ((mdio_b === 1'b0) ? 1'b0 : 1'b1),
      .mdio_o   (mdio_o_b),
      .mdio_oe  (mdio_oe_b),
      .txd      (txd_b),
      .tx_en    (tx_en_b),
      .rxd      (rxd_b),
      .crs_dv   (crs_dv_b),
      .rx_er    (rx_er_b),
      .line_clk (line_clk),
      .ten_clk  (ten_clk),
      .ref_ready(ref_ready),
      .tx_100_level (tx_100_level_b),
      .tx_100_en    (tx_100_en_b),
      .tx_10_level  (tx_10_level_b),
      .tx_10_en     (tx_10_en_b),
      .tx_pulse     (tx_pulse_b),
      .tx_trim_100  (tx_trim_100_b),
      .tx_trim_10   (tx_trim_10_b),
      .rx_samples   (rx_samples_b),
      .rx_sq_pos    (sq_pos_b),
      .rx_sq_neg    (sq_neg_b),
      .rx_sq_dat    (sq_dat_b),
      .sd_dp    (sd_dp_b),
      .sd_dn    (sd_dn_b),
      .link_up     (link_up_b),
      .speed_100   (speed_100_b),
      .full_duplex (full_duplex_b)
  );

  assign fault_a = u_a.rmii_fault;
  assign fault_b = u_b.rmii_fault;
  assign sd_a = u_a.sd;
  assign sd_b = u_b.sd;
  assign cdr_locked_a = u_a.cdr_locked;
  assign cdr_locked_b = u_b.cdr_locked;
  assign ten_link_up_a = u_a.ten_link_up;
  assign ten_link_up_b = u_b.ten_link_up;

endmodule

`default_nettype wire
