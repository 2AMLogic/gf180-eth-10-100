// autoneg_tb.v -- test-only top for the cocotb bench of rtl/eth_autoneg.v.
//
// The bench's request names this module as its hdl_toplevel because the
// standalone runner (verification/run_cocotb.py) takes no parameter
// overrides (`klt functional-verification` does accept `request.parameters`,
// but the two runners share one request), and because the bench needs more
// than one instance:
//
//   u_a, u_b   two instances with shortened timers, joined back to back
//              through `link_en`; the bench can also drive either receiver
//              itself (`a_rx_drive`, `b_rx_drive`).
//   u_mdio     the Clause 22 slave of rtl/eth_mdio.v. With `mdio_sel` at 1
//              it is u_a's register side: its control, advertisement, reset
//              and restart go to u_a, and u_a's status always goes to it.
//              With `mdio_sel` at 0 the bench drives u_a's register side.
//   u_def      one instance whose section 6.4 timers are the module's own
//              defaults (pulse width, pulse position, burst period, receive
//              windows, idle time, acknowledge count). Only the three
//              arbitration timers section 6.4 gives no value for are
//              shortened, so that it starts sending within the bench's
//              reach: the break link time is 75 million cycles at its
//              default.
//
// The clock is generated here, 20 ns (the spec's 50 MHz REF_CLK, row 8),
// so that a burst at the default timers -- 100000 cycles, and 800000 to the
// next -- costs the bench no event per cycle; the bench measures the period
// instead of assuming it. The request's timescale makes `#10` 10 ns. Only
// the instances a test uses are clocked: u_a, u_b and u_mdio while `d_run`
// is 0, u_def while it is 1 (the bench changes it while clk is low, and
// resets what it starts).
//
// Shortened timers of u_a and u_b, in clk cycles (20 ns): a pulse 2, a pulse
// position 8 (clock pulses 16 apart), the receive windows 16 +- 2 and
// 8 +- 1, a burst period of 48 positions (384 cycles; 256 positions at the
// defaults), no word for 4 burst periods as the defaults have it, a break
// link time of 5 burst periods, an autoneg wait of 6 and a link fail inhibit
// time of 8. The order of the defaults is kept: pulse < data window <
// clock window < burst < idle < break link, wait, inhibit.
//
// `pma_en` stands in for the two technologies' link monitors in the back to
// back tests: a technology is ready at both ends while both ends enable it.
// The bench's own ready inputs are ORed in. With `naive_en` at 1 each end
// also has a 10BASE-T link monitor that cannot tell fast link pulses from
// normal ones, as the one in rtl/eth_10baset.v cannot: ready after seven
// pulses, until four burst periods pass without one. Every instance's
// tx_enable is 1: the transmit gate of the integrated top is not under
// test here. The management slave's register extension is tied off
// (ext_rd_data 0) and it drives the mdio inout itself.
`default_nettype none

module autoneg_tb (
    input  wire        rst_n,        // u_a, u_b and u_mdio
    input  wire        d_rst_n,      // u_def
    input  wire        d_run,        // 1 clocks u_def, 0 the others

    input  wire        mdio_sel,
    input  wire        mdc,
    inout  wire        mdio,

    input  wire [15:0] a_control_in,
    input  wire [15:0] a_adv_in,
    input  wire        a_phy_reset_in,
    input  wire        a_restart_in,
    input  wire [15:0] b_control,
    input  wire [15:0] b_adv,
    input  wire        b_restart,

    input  wire        link_en,
    input  wire        pma_en,
    input  wire        naive_en,
    input  wire        a_rx_drive,
    input  wire        b_rx_drive,
    input  wire        a_ready_100_in,
    input  wire        a_ready_10_in,
    input  wire        b_ready_100_in,
    input  wire        b_ready_10_in,

    input  wire [15:0] d_control,
    input  wire [15:0] d_adv,
    input  wire        d_restart,
    input  wire        d_rx_pulse,
    input  wire        d_ready_100,
    input  wire        d_ready_10
);

  localparam [4:0]  PHY_ADDR = 5'b00011;
  localparam [31:0] PHY_ID   = 32'h0BADC0DE;

  // The shortened timers, in nanoseconds as the block takes them.
  localparam integer CLK_PERIOD_NS        = 20;
  localparam integer FLP_WIDTH_NS         = 40;
  localparam integer FLP_POSITION_NS      = 160;
  localparam integer FLP_BURST_NS         = 7_680;
  localparam integer RX_CLOCK_MIN_NS      = 280;
  localparam integer RX_CLOCK_MAX_NS      = 360;
  localparam integer RX_DATA_MIN_NS       = 140;
  localparam integer RX_DATA_MAX_NS       = 180;
  localparam integer RX_IDLE_NS           = 30_720;
  localparam integer BREAK_LINK_NS        = 38_400;
  localparam integer AUTONEG_WAIT_NS      = 46_080;
  localparam integer LINK_FAIL_INHIBIT_NS = 61_440;
  // The arbitration timers of u_def: the rest of its timers are defaults.
  localparam integer D_BREAK_LINK_NS        = 100_000;
  localparam integer D_AUTONEG_WAIT_NS      = 100_000;
  localparam integer D_LINK_FAIL_INHIBIT_NS = 100_000;

  reg clk = 1'b0;
  always #10 clk = ~clk;
  wire p_clk = clk & ~d_run;   // u_a, u_b, u_mdio
  wire d_clk = clk & d_run;    // u_def

  wire        mdio_oe;
  wire [15:0] m_control, m_adv;
  wire        m_phy_reset, m_restart;

  wire [15:0] a_control   = mdio_sel ? m_control   : a_control_in;
  wire [15:0] a_adv       = mdio_sel ? m_adv       : a_adv_in;
  wire        a_phy_reset = mdio_sel ? m_phy_reset : a_phy_reset_in;
  wire        a_restart   = mdio_sel ? m_restart   : a_restart_in;

  wire        a_link_up, a_an_complete, a_pd_fault, a_lp_np_able, a_page_received, a_lp_an_able;
  wire [15:0] a_lp_ability, a_rx_word;
  wire        a_flp_pulse, a_mode_valid, a_speed_100, a_full_duplex, a_rx_word_valid;
  wire [3:0]  a_state;
  wire        a_ability_match, a_acknowledge_match, a_consistency_match;

  wire        b_link_up, b_an_complete, b_pd_fault, b_lp_np_able, b_page_received, b_lp_an_able;
  wire [15:0] b_lp_ability, b_rx_word;
  wire        b_flp_pulse, b_mode_valid, b_speed_100, b_full_duplex, b_rx_word_valid;
  wire [3:0]  b_state;
  wire        b_ability_match, b_acknowledge_match, b_consistency_match;

  wire        d_link_up, d_an_complete, d_pd_fault, d_lp_np_able, d_page_received, d_lp_an_able;
  wire [15:0] d_lp_ability, d_rx_word;
  wire        d_flp_pulse, d_mode_valid, d_speed_100, d_full_duplex, d_rx_word_valid;
  wire [3:0]  d_state;
  wire        d_ability_match, d_acknowledge_match, d_consistency_match;

  // A technology's link is ready at both ends while both ends enable it.
  wire pma_100 = pma_en & a_mode_valid & a_speed_100 & b_mode_valid & b_speed_100;
  wire pma_10  = pma_en & a_mode_valid & ~a_speed_100 & b_mode_valid & ~b_speed_100;

  wire a_rx_pulse = (link_en & b_flp_pulse) | a_rx_drive;
  wire b_rx_pulse = (link_en & a_flp_pulse) | b_rx_drive;

  wire a_naive_ready, b_naive_ready;
  naive_link_monitor u_a_naive (.clk(p_clk), .rst_n(rst_n), .pulse(a_rx_pulse), .ready(a_naive_ready));
  naive_link_monitor u_b_naive (.clk(p_clk), .rst_n(rst_n), .pulse(b_rx_pulse), .ready(b_naive_ready));

  eth_mdio #(
      .PHY_ADDR (PHY_ADDR),
      .PHY_ID   (PHY_ID)
  ) u_mdio (
      .clk               (p_clk),
      .rst_n             (rst_n),
      .mdc               (mdc),
      .mdio              (mdio),
      .mdio_oe           (mdio_oe),
      .mdio_i            (1'b0),
      .mdio_o            (),
      .ext_rd_data       (16'h0000),
      .ext_rd_addr       (),
      .ext_we            (),
      .ext_addr          (),
      .ext_data          (),
      .link_up           (a_link_up),
      .an_complete       (a_an_complete),
      .remote_fault      (1'b0),
      .jabber_detect     (1'b0),
      .lp_ability        (a_lp_ability),
      .parallel_detect_fault (a_pd_fault),
      .lp_next_page_able (a_lp_np_able),
      .page_received     (a_page_received),
      .lp_an_able        (a_lp_an_able),
      .control           (m_control),
      .an_advertisement  (m_adv),
      .phy_reset         (m_phy_reset),
      .an_restart        (m_restart)
  );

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
      .LINK_FAIL_INHIBIT_NS (LINK_FAIL_INHIBIT_NS)
  ) u_a (
      .clk               (p_clk),
      .rst_n             (rst_n),
      .control           (a_control),
      .an_advertisement  (a_adv),
      .phy_reset         (a_phy_reset),
      .an_restart        (a_restart),
      .link_up           (a_link_up),
      .an_complete       (a_an_complete),
      .lp_ability        (a_lp_ability),
      .parallel_detect_fault (a_pd_fault),
      .lp_next_page_able (a_lp_np_able),
      .page_received     (a_page_received),
      .lp_an_able        (a_lp_an_able),
      .flp_pulse         (a_flp_pulse),
      .rx_pulse          (a_rx_pulse),
      .tx_enable         (1'b1),
      .link_ready_100    (a_ready_100_in | pma_100),
      .link_ready_10     (a_ready_10_in | pma_10 | (naive_en & a_naive_ready)),
      .mode_valid        (a_mode_valid),
      .speed_100         (a_speed_100),
      .full_duplex       (a_full_duplex),
      .an_state          (a_state),
      .rx_word           (a_rx_word),
      .rx_word_valid     (a_rx_word_valid),
      .ability_match     (a_ability_match),
      .acknowledge_match (a_acknowledge_match),
      .consistency_match (a_consistency_match)
  );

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
      .LINK_FAIL_INHIBIT_NS (LINK_FAIL_INHIBIT_NS)
  ) u_b (
      .clk               (p_clk),
      .rst_n             (rst_n),
      .control           (b_control),
      .an_advertisement  (b_adv),
      .phy_reset         (1'b0),
      .an_restart        (b_restart),
      .link_up           (b_link_up),
      .an_complete       (b_an_complete),
      .lp_ability        (b_lp_ability),
      .parallel_detect_fault (b_pd_fault),
      .lp_next_page_able (b_lp_np_able),
      .page_received     (b_page_received),
      .lp_an_able        (b_lp_an_able),
      .flp_pulse         (b_flp_pulse),
      .rx_pulse          (b_rx_pulse),
      .tx_enable         (1'b1),
      .link_ready_100    (b_ready_100_in | pma_100),
      .link_ready_10     (b_ready_10_in | pma_10 | (naive_en & b_naive_ready)),
      .mode_valid        (b_mode_valid),
      .speed_100         (b_speed_100),
      .full_duplex       (b_full_duplex),
      .an_state          (b_state),
      .rx_word           (b_rx_word),
      .rx_word_valid     (b_rx_word_valid),
      .ability_match     (b_ability_match),
      .acknowledge_match (b_acknowledge_match),
      .consistency_match (b_consistency_match)
  );

  eth_autoneg #(
      .BREAK_LINK_NS        (D_BREAK_LINK_NS),
      .AUTONEG_WAIT_NS      (D_AUTONEG_WAIT_NS),
      .LINK_FAIL_INHIBIT_NS (D_LINK_FAIL_INHIBIT_NS)
  ) u_def (
      .clk               (d_clk),
      .rst_n             (d_rst_n),
      .control           (d_control),
      .an_advertisement  (d_adv),
      .phy_reset         (1'b0),
      .an_restart        (d_restart),
      .link_up           (d_link_up),
      .an_complete       (d_an_complete),
      .lp_ability        (d_lp_ability),
      .parallel_detect_fault (d_pd_fault),
      .lp_next_page_able (d_lp_np_able),
      .page_received     (d_page_received),
      .lp_an_able        (d_lp_an_able),
      .flp_pulse         (d_flp_pulse),
      .rx_pulse          (d_rx_pulse),
      .tx_enable         (1'b1),
      .link_ready_100    (d_ready_100),
      .link_ready_10     (d_ready_10),
      .mode_valid        (d_mode_valid),
      .speed_100         (d_speed_100),
      .full_duplex       (d_full_duplex),
      .an_state          (d_state),
      .rx_word           (d_rx_word),
      .rx_word_valid     (d_rx_word_valid),
      .ability_match     (d_ability_match),
      .acknowledge_match (d_acknowledge_match),
      .consistency_match (d_consistency_match)
  );

endmodule

// A link monitor that counts every pulse as a link pulse: ready after
// PULSES_TO_UP of them, until FAIL_CYCLES pass without one.
module naive_link_monitor #(
    parameter integer PULSES_TO_UP = 7,
    parameter integer FAIL_CYCLES  = 1536
) (
    input  wire clk,
    input  wire rst_n,
    input  wire pulse,
    output reg  ready
);

  reg        pulse_q;
  reg [3:0]  count;
  reg [15:0] quiet;

  always @(posedge clk) begin
    if (!rst_n) begin
      pulse_q <= 1'b0;
      count   <= 4'd0;
      quiet   <= 16'd0;
      ready   <= 1'b0;
    end else begin
      pulse_q <= pulse;
      if (pulse && !pulse_q) begin
        quiet <= 16'd0;
        if (count == PULSES_TO_UP - 1) begin
          ready <= 1'b1;
        end else begin
          count <= count + 4'd1;
        end
      end else if (quiet == FAIL_CYCLES - 1) begin
        quiet <= 16'd0;
        count <= 4'd0;
        ready <= 1'b0;
      end else begin
        quiet <= quiet + 16'd1;
      end
    end
  end

endmodule

`default_nettype wire
