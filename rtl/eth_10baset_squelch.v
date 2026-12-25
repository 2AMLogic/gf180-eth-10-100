// eth_10baset_squelch.v -- the digital half of the 10BASE-T receive squelch
// (issue #66, spec row 19): pulse-width and alternation qualification of the
// comparator outputs of design/eth_rx_squelch.sch.
//
//   pos  = the pin differential is above the positive squelch threshold
//   neg  = it is below the negative squelch threshold
//   dat  = its polarity (high above a small positive level; idle reads low)
//        --> rx_data          --> eth_10baset.rx_in
//        --> link_pulse       --> eth_autoneg.rx_pulse
//        --> rx_carrier_sense     (no RTL port takes it; it gates the two above)
//
// Rules, at CLK_PERIOD_NS (10 ns: eth_10baset's clock):
//   1. Width. pos and neg each pass a run-length filter: the filtered level
//      rises after QUAL_CYCLES consecutive high samples and falls after
//      QUAL_CYCLES consecutive low ones, so a passed pulse keeps its width.
//      A pulse shorter than (QUAL_CYCLES - 1) clock periods never passes; one
//      longer than QUAL_CYCLES periods always does.
//   2. Carrier. Detected at the CARRIER_EVENTS-th consecutive filtered
//      excursion of alternating sign, each within PAIR_GAP_NS of the last
//      (Manchester; a train of link pulses has one sign only and never is).
//      Once detected, any pos or neg sample holds it, until HOLD_NS after the
//      last one.
//   3. Delay. The outputs are taken DELAY_CYCLES late, long enough for carrier
//      to be decided before the frame's first half bit comes out. The data
//      output therefore carries the whole frame, including a first half bit
//      too narrow above the threshold to pass rule 1 (eth_10baset locks on
//      the first edge it sees). rx_carrier_sense is the gate of the delayed
//      stream: it opens with the detection and stays open DELAY_CYCLES after
//      carrier ends, so that the line drains.
//   4. Outputs. Gate open: rx_data is the delayed dat, link_pulse is low.
//      Gate closed: both are the delayed, filtered pos (so link pulses reach
//      eth_10baset.rx_in and eth_autoneg.rx_pulse, and the line rests low).
//
// The comparator outputs are asynchronous to clk and pass two flip-flops.
// Synchronous reset, active low.

`default_nettype none

module eth_10baset_squelch #(
    parameter integer CLK_PERIOD_NS  = 10,
    parameter integer QUAL_CYCLES    = 4,
    parameter integer PAIR_GAP_NS    = 200,
    parameter integer HOLD_NS        = 200,
    parameter integer CARRIER_EVENTS = 3,
    parameter integer DELAY_CYCLES   = 48
) (
    input  wire clk,
    input  wire rst_n,
    input  wire pos,
    input  wire neg,
    input  wire dat,
    output wire rx_data,
    output wire rx_carrier_sense,
    output wire link_pulse
);

  localparam integer GAP_CYCLES  = PAIR_GAP_NS / CLK_PERIOD_NS;
  localparam integer HOLD_CYCLES = HOLD_NS / CLK_PERIOD_NS;

  reg pos_s1, pos_s2, neg_s1, neg_s2, dat_s1, dat_s2;
  reg [QUAL_CYCLES-1:0] pos_sr, neg_sr;
  reg pos_q, neg_q, pos_qd, neg_qd;
  reg [DELAY_CYCLES-1:0]             dat_line;  // dat, DELAY_CYCLES after dat_s2
  reg [DELAY_CYCLES-QUAL_CYCLES-2:0] pos_line;  // the filtered pos, to the same delay
  reg                                carrier;
  reg [$clog2(DELAY_CYCLES+1)-1:0]   drain;     // cycles the gate stays open after carrier

  wire pos_event = pos_q & ~pos_qd;
  wire neg_event = neg_q & ~neg_qd;

  reg [$clog2(GAP_CYCLES+1)-1:0]     gap;      // cycles left to chain the next excursion
  reg [$clog2(HOLD_CYCLES+1)-1:0]    hold;     // cycles left of carrier without a sample
  reg [$clog2(CARRIER_EVENTS+1)-1:0] events;   // alternating excursions so far
  reg                                last_neg; // the sign of the last one

  always @(posedge clk) begin
    if (!rst_n) begin
      {pos_s1, pos_s2, neg_s1, neg_s2, dat_s1, dat_s2} <= 6'b0;
      pos_sr <= 0;
      neg_sr <= 0;
      dat_line <= 0;
      pos_line <= 0;
      drain    <= 0;
      {pos_q, neg_q, pos_qd, neg_qd} <= 4'b0;
      gap      <= 0;
      hold     <= 0;
      events   <= 0;
      last_neg <= 1'b0;
      carrier <= 1'b0;
    end else begin
      pos_s1 <= pos;  pos_s2 <= pos_s1;
      neg_s1 <= neg;  neg_s2 <= neg_s1;
      dat_s1 <= dat;  dat_s2 <= dat_s1;

      pos_sr <= {pos_sr[QUAL_CYCLES-2:0], pos_s2};
      neg_sr <= {neg_sr[QUAL_CYCLES-2:0], neg_s2};

      pos_q  <= pos_q ? |pos_sr : &pos_sr;
      neg_q  <= neg_q ? |neg_sr : &neg_sr;
      pos_qd <= pos_q;
      neg_qd <= neg_q;

      dat_line <= {dat_line[DELAY_CYCLES-2:0], dat_s2};
      pos_line <= {pos_line[DELAY_CYCLES-QUAL_CYCLES-3:0], pos_q};
      if (carrier) begin
        drain <= DELAY_CYCLES;
      end else if (drain != 0) begin
        drain <= drain - 1'b1;
      end

      if (carrier) begin
        if (pos_s2 | neg_s2) begin
          hold <= HOLD_CYCLES;
        end else if (hold != 0) begin
          hold <= hold - 1'b1;
        end else begin
          carrier <= 1'b0;
          events <= 0;
          gap    <= 0;
        end
      end else if (pos_event | neg_event) begin
        gap      <= GAP_CYCLES;
        last_neg <= neg_event;
        if ((events != 0) && (gap != 0) && (last_neg != neg_event)) begin
          events <= events + 1'b1;
          if (events + 1'b1 == CARRIER_EVENTS) begin
            carrier <= 1'b1;
            hold <= HOLD_CYCLES;
          end
        end else begin
          events <= 1;
        end
      end else if (gap != 0) begin
        gap <= gap - 1'b1;
      end else begin
        events <= 0;
      end
    end
  end

  wire pos_delayed = pos_line[DELAY_CYCLES-QUAL_CYCLES-2];

  assign rx_carrier_sense = carrier | (drain != 0);
  assign rx_data    = rx_carrier_sense ? dat_line[DELAY_CYCLES-1] : pos_delayed;
  assign link_pulse = rx_carrier_sense ? 1'b0 : pos_delayed;

endmodule

`default_nettype wire
