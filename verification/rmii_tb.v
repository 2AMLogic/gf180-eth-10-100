// rmii_tb.v -- test-only top for the cocotb bench of rtl/eth_rmii.v: the
// RMII block between the two line blocks it serves, with a far-end PHY on
// the 10BASE-T side and the bench acting as the channel and an ideal CDR
// on the 100BASE-TX side.
//
//   txd, tx_en --> u_dut --> u_line (eth_100basetx_line, transmit) --+-- loopback_en --> u_line's own receiver --+
//                       |                                           |                                                |
//                       |          far_count / far_levels --------> u_rx_far (eth_100basetx_rx) <-------------+--> u_dut --> rxd, crs_dv, rx_er
//                       |
//                       +--------> u_ten (eth_10baset, transmit) --> tx_level_10 --> u_ten_far.rx_in
//   far_tx_bit, far_tx_valid --> u_ten_far (eth_10baset, on ten_clk_far) --> tx_level_far --> u_squelch --> u_ten.rx_in
//
// The bench's request names this module as its hdl_toplevel because the
// standalone runner (verification/run_cocotb.py) takes no parameter
// overrides: the buffer depths are the top's parameters here so a copy of
// this file with a cut depth is the negative control. The far-end 10BASE-T
// block has its own clock and reset, so the bench sets its rate offset and
// knows its cell grid. rx10_select lets the bench drive the local
// receiver through the same squelch (rx10_driven, rx10_from_bench) for a code violation no
// conforming transmitter produces.
`default_nettype none

module rmii_tb #(
    parameter integer RX100_DEPTH     = 8,
    parameter integer RX100_START     = 2,
    parameter integer TX100_DEPTH     = 8,
    parameter integer TX100_START     = 2,
    parameter integer TX10_DEPTH      = 16,
    parameter integer TX10_DELAY_CELLS = 3,
    parameter integer RX10_DEPTH      = 64
) (
    input  wire       ref_clk,
    input  wire       rst_n,

    input  wire [1:0] txd,
    input  wire       tx_en,
    output wire [1:0] rxd,
    output wire       crs_dv,
    output wire       rx_er,
    input  wire       speed_100,

    // 100BASE-TX: the line block's clock, its loopback select, and the
    // far-end source as the bench's ideal CDR delivers it (0, 1 or 2
    // symbols per clock, earliest in far_levels[1:0]).
    input  wire       line_clk,
    input  wire       loopback_en,
    input  wire       rx100_select,     // 1: the line block's receiver (loopback), 0: the far end
    input  wire [1:0] far_count,
    input  wire [3:0] far_levels,

    // 10BASE-T: the local block's clock and line, the far-end PHY's clock,
    // reset and bit stream.
    input  wire       ten_clk,
    output wire       tx_level_10,
    output wire       tx_en_10,
    input  wire       ten_clk_far,
    input  wire       far_rst_n,
    input  wire       far_tx_bit,
    input  wire       far_tx_valid,
    output wire       far_rx_bit,
    output wire       far_rx_valid,
    output wire       far_rx_eop,
    output wire       far_rx_error,
    input  wire       rx10_select,
    input  wire       rx10_from_bench,
    input  wire       rx10_driven, // differential signal present (neither polarity at idle)

    output wire [4:0] fault
);

  wire [3:0] nibble_to_line;
  wire       valid_to_line, ready_from_line;
  wire [1:0] loop_level;
  wire [3:0] loop_nibble, far_nibble, rx_nibble;
  wire       loop_valid, loop_eop, loop_error, loop_locked, loop_in_frame;
  wire       far_valid, far_eop, far_error, far_locked, far_in_frame;
  wire       rx_valid, rx_eop, rx_error, rx_in_frame;
  wire       loop_carrier, loop_false_carrier, far_carrier, far_false_carrier;
  wire       rx_carrier = rx100_select ? loop_carrier : far_carrier;
  wire       rx_false_carrier = rx100_select ? loop_false_carrier : far_false_carrier;

  assign rx_nibble   = rx100_select ? loop_nibble : far_nibble;
  assign rx_valid    = rx100_select ? loop_valid  : far_valid;
  assign rx_eop      = rx100_select ? loop_eop    : far_eop;
  assign rx_error    = rx100_select ? loop_error  : far_error;
  assign rx_in_frame = rx100_select ? loop_in_frame : far_in_frame;

  wire bit_to_line, bit_valid_to_line;
  wire bit_from_line, bit_valid_from_line, bit_eop_from_line, bit_error_from_line;
  wire loop_group, far_group;
  wire [1:0] loop_skip, far_skip;
  wire squelch_carrier, squelch_data, tx_en_far;
  wire tx_level_far;

  // Ideal comparator outputs. The undriven line is below both thresholds.
  wire ten_active = rx10_select ? rx10_driven : tx_en_far;
  wire ten_level = rx10_select ? rx10_from_bench : tx_level_far;
  eth_10baset_squelch u_squelch (
      .clk(ten_clk), .rst_n(rst_n),
      .pos(ten_active && ten_level), .neg(ten_active && !ten_level),
      .dat(ten_level), .rx_data(squelch_data),
      .rx_carrier_sense(squelch_carrier), .link_pulse()
  );

  eth_rmii #(
      .RX100_DEPTH(RX100_DEPTH), .RX100_START(RX100_START),
      .TX100_DEPTH(TX100_DEPTH), .TX100_START(TX100_START),
      .TX10_DEPTH(TX10_DEPTH), .TX10_DELAY_CELLS(TX10_DELAY_CELLS),
      .RX10_DEPTH(RX10_DEPTH)
  ) u_dut (
      .ref_clk(ref_clk),
      .rst_n(rst_n),
      .txd(txd),
      .tx_en(tx_en),
      .rxd(rxd),
      .crs_dv(crs_dv),
      .rx_er(rx_er),
      .speed_100(speed_100),
      .line_clk(line_clk),
      .tx_nibble(nibble_to_line),
      .tx_valid(valid_to_line),
      .tx_ready(ready_from_line),
      .rx_nibble(rx_nibble),
      .rx_valid(rx_valid),
      .rx_eop(rx_eop),
      .rx_error(rx_error),
      .rx_in_frame(rx_in_frame),
      .rx_carrier(rx_carrier),
      .rx_false_carrier(rx_false_carrier),
      .rx_group_valid(rx100_select ? loop_group : far_group),
      .rx_end_skip(rx100_select ? loop_skip : far_skip),
      .ten_clk(ten_clk),
      .tx_bit(bit_to_line),
      .tx_bit_valid(bit_valid_to_line),
      .rx_bit(bit_from_line),
      .rx_bit_valid(bit_valid_from_line),
      .rx_bit_eop(bit_eop_from_line),
      .rx_bit_error(bit_error_from_line),
      .rx_bit_carrier(squelch_carrier),
      .fault(fault)
  );

  eth_100basetx_line u_line (
      .clk(line_clk),
      .rst_n(rst_n),
      .tx_nibble(nibble_to_line),
      .tx_valid(valid_to_line),
      .tx_ready(ready_from_line),
      .tx_scr_bit(),
      .tx_nrzi_level(),
      .tx_level(loop_level),
      .loopback_en(loopback_en),
      .rx_level_in(2'b00),
      .rx_nibble(loop_nibble),
      .rx_valid(loop_valid),
      .rx_eop(loop_eop),
      .rx_error(loop_error),
      .rx_locked(loop_locked),
      .rx_in_frame(loop_in_frame),
      .rx_carrier(loop_carrier),
      .rx_false_carrier(loop_false_carrier),
      .rx_group_valid(loop_group), .rx_end_skip(loop_skip)
  );

  eth_100basetx_rx u_rx_far (
      .clk(line_clk),
      .rst_n(rst_n),
      .count(far_count),
      .levels(far_levels),
      .rx_nibble(far_nibble),
      .rx_valid(far_valid),
      .rx_eop(far_eop),
      .rx_error(far_error),
      .rx_locked(far_locked),
      .rx_in_frame(far_in_frame),
      .rx_carrier(far_carrier),
      .rx_false_carrier(far_false_carrier),
      .rx_group_valid(far_group), .rx_end_skip(far_skip)
  );

  eth_10baset u_ten (
      .clk(ten_clk),
      .rst_n(rst_n),
      .tx_bit(bit_to_line),
      .tx_valid(bit_valid_to_line),
      .tx_level(tx_level_10),
      .tx_en(tx_en_10),
      .rx_in(squelch_data),
      .rx_bit(bit_from_line),
      .rx_valid(bit_valid_from_line),
      .rx_eop(bit_eop_from_line),
      .rx_error(bit_error_from_line),
      .rx_carrier(),
      .link_up(),
      .jabber()
  );

  eth_10baset u_ten_far (
      .clk(ten_clk_far),
      .rst_n(far_rst_n),
      .tx_bit(far_tx_bit),
      .tx_valid(far_tx_valid),
      .tx_level(tx_level_far),
      .tx_en(tx_en_far),
      .rx_in(tx_level_10),
      .rx_bit(far_rx_bit),
      .rx_valid(far_rx_valid),
      .rx_eop(far_rx_eop),
      .rx_error(far_rx_error),
      .rx_carrier(),
      .link_up(),
      .jabber()
  );

endmodule

`default_nettype wire
