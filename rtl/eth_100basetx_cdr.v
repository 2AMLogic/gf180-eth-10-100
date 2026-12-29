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
  //
  // The error e is the signed nine-bit {crossing ^ 4, 6'b0} - estimate, and
  // the correction is floor((e + 4) / 8) = floor(e / 8) + e[2]. To close
  // 125 MHz (issue #166) the state is not held as a plain nine-bit number:
  //
  //   - The negated estimate is held beside the estimate. The target's low
  //     six bits are zero, so e's low six bits are then register bits and
  //     only its top three need an adder.
  //   - Each of the two is held as low six bits, high three bits and a
  //     pending +1 or -1 to the high bits (never both). An update adds into
  //     the low bits only and records what it carries into the high bits; the
  //     next edge folds that in. So no carry chain exceeds six bits.
  //
  // The value {high + up - down, low} is, after every edge, exactly what a
  // single nine-bit register updated in one addition would hold.
  reg [5:0] est_low, neg_low;     // estimate, -estimate mod 512
  reg [2:0] est_high, neg_high;
  reg       est_up, est_down, neg_up, neg_down;
  wire [2:0] pick = est_high + {est_down, est_down, est_down | est_up}; // estimate[8:6]
  wire [2:0] neg_top = neg_high + {neg_down, neg_down, neg_down | neg_up};
  wire [2:0] error_high = (crossing ^ 3'd4) + neg_top;                  // e[8:6]
  wire [5:0] step = {error_high, neg_low[5:3]};  // floor(e/8), sign error_high[2]
  wire negative = error_high[2];
  // Each carry in is the carry out of an extra bit 0 (1 + carry_in), so each
  // sum is one adder.
  wire [7:0] est_sum = {1'b0, est_low, 1'b1} + {1'b0, step, neg_low[2]};
  // -(estimate + floor(e/8) + e[2]) = -estimate + ~floor(e/8) + !e[2].
  wire [7:0] neg_sum = {1'b0, neg_low, 1'b1} + {1'b0, ~step, !neg_low[2]};
  wire update = changed && !freeze;

  // One update moves at most half a tap. Moving earlier from 0 to 7
  // recovers both ends of THIS word. Moving later from 7 to 0 defers the
  // sample to the next word. No phase mux on a clock net.
  // How many symbols the word just registered holds follows from the pick it
  // was taken with (est_high) and the pick that followed (pick). The two
  // differ by the pending step, so a wrap between 0 and 7 reads straight off
  // registers, without forming the pick first (issue #166).
  reg       live;   // a word has been registered since reset
  wire take_two = est_down && (est_high == 0);   // pick went 0 -> 7
  wire skip_word = est_up && (est_high == 7);    // pick went 7 -> 0
  wire [1:0] count = !live ? 2'd0 : take_two ? 2'd2 : skip_word ? 2'd0 : 2'd1;
  reg [3:0] levels;
  always @(posedge clk) begin
    if (!rst_n) begin
      previous  <= 2'b00;
      est_high  <= 3'd4;          // tap 4, half way: 288
      est_low   <= 6'd32;
      neg_high  <= 3'd3;          // 512 - 288 = 224
      neg_low   <= 6'd32;
      est_up    <= 1'b0;
      est_down  <= 1'b0;
      neg_up    <= 1'b0;
      neg_down  <= 1'b0;
      live      <= 1'b0;
      levels    <= 4'd0;
    end else begin
      previous  <= samples[15:14];
      est_high  <= pick;
      neg_high  <= neg_top;
      if (update) begin
        est_low <= est_sum[6:1];
        neg_low <= neg_sum[6:1];
      end
      est_up    <= update && est_sum[7] && !negative;
      est_down  <= update && !est_sum[7] && negative;
      neg_up    <= update && neg_sum[7] && negative;
      neg_down  <= update && !neg_sum[7] && !negative;
      live      <= 1'b1;
      levels    <= {samples[15:14], samples[2*pick +: 2]};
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
