// Eight-phase 100BASE-TX clock and data recovery. See DR-0003.
// Each rising edge accepts one already retimed 8 ns word of slicer samples,
// earliest in samples[1:0]. Encoding is the same as eth_100basetx_line.
// All logic runs at 125 MHz. freeze holds the phase for the negative control.
// rx_locked is the line descrambler indication, not the section 6.2 verdict.

`default_nettype none

module eth_100basetx_cdr (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] samples,
    input  wire        freeze,
    output wire [3:0]  rx_nibble,
    output wire        rx_valid,
    output wire        rx_eop,
    output wire        rx_error,
    output wire        rx_locked,
    output wire        rx_in_frame,
    output wire        rx_carrier,
    output wire        rx_false_carrier,
    output wire        rx_group_valid,
    output wire [1:0]  rx_end_skip
);
  // Last transition wins, including a transition into phase 0. The two
  // samples bracketing edge k put the crossing at k - 1/2 ns.
  reg [1:0] previous;
  wire [15:0] earlier = {samples[13:0], previous};
  reg changed;
  reg [2:0] crossing;
  integer k;
  always @(*) begin
    changed = 1'b0;
    crossing = 3'd0;
    for (k = 0; k < 8; k = k + 1) begin
      if (samples[2*k +: 2] != earlier[2*k +: 2]) begin
        changed = 1'b1;
        crossing = k[2:0];
      end
    end
  end

  // Unsigned modulo-8 phase, 1/64 ns units. Include a +1/2 ns rounding
  // bias in the state so its integer part selects the nearest tap. The
  // biased eye center is (k - 1/2) + 4 + 1/2 = k + 4. Subtraction modulo
  // 512 interpreted as signed takes the short way around the phase circle.
  reg [8:0] estimate;
  wire [8:0] target = {crossing ^ 3'd4, 6'b0};
  wire signed [8:0] error = target - estimate;
  wire signed [9:0] rounded = $signed({error[8], error}) + 10'sd4;
  wire [8:0] correction = {{2{rounded[9]}}, rounded[9:3]}; // round(error / 8)
  wire [8:0] next_estimate = (changed && !freeze) ? estimate + correction : estimate;

  // One update moves at most half a tap. Moving earlier from 0 to 7
  // recovers both ends of THIS word. Moving later from 7 to 0 defers the
  // sample to the next word. No phase mux on a clock net.
  wire [2:0] pick = estimate[8:6];
  wire [2:0] next_pick = next_estimate[8:6];
  wire take_two = (pick == 0 && next_pick == 7);
  wire skip_word = (pick == 7 && next_pick == 0);
  reg [1:0] count;
  reg [3:0] levels;
  always @(posedge clk) begin
    if (!rst_n) begin
      previous <= 2'b00;
      estimate <= {3'd4, 6'd32};
      count    <= 2'd0;
      levels   <= 4'd0;
    end else begin
      previous <= samples[15:14];
      estimate <= next_estimate;
      count    <= take_two ? 2'd2 : skip_word ? 2'd0 : 2'd1;
      levels   <= {samples[15:14], samples[2*pick +: 2]};
    end
  end

  eth_100basetx_rx receiver (
      .clk(clk), .rst_n(rst_n), .count(count), .levels(levels),
      .rx_nibble(rx_nibble), .rx_valid(rx_valid), .rx_eop(rx_eop),
      .rx_error(rx_error), .rx_locked(rx_locked), .rx_in_frame(rx_in_frame),
      .rx_carrier(rx_carrier), .rx_false_carrier(rx_false_carrier),
      .rx_group_valid(rx_group_valid), .rx_end_skip(rx_end_skip)
  );
endmodule

`default_nettype wire
