// eth_autoneg.v -- IEEE 802.3 Clause 28 auto-negotiation: fast link pulse
// (FLP) bursts, the base-page exchange with acknowledge, arbitration with
// priority resolution, and parallel detection.
//
// The negotiation slice for proposed spec rows 7 and 22 and section 6.4:
//
//   an_advertisement --> link code word --> FLP burst generator --> flp_pulse --> line driver
//   rx_pulse (link pulse detector) --> FLP receiver --> rx_word, rx_word_valid
//   rx_word --> ability / acknowledge / consistency match --> arbitration
//   link_ready_100, link_ready_10 --> parallel detection, link check --> mode, link_up
//
// The digital harness verifies it against verification/autoneg_model.py, a
// golden model that shares no structure with this file
// (verification/test_autoneg.py through the test-only top
// verification/autoneg_tb.v, run by verification/run_cocotb.py or `klt
// functional-verification verification/request-autoneg.json`). No spec row
// is claimed as met by it. A value marked confirm comes from a public
// source or is an engineering choice, not from a reading of IEEE 802.3; the
// model's docstring names the source of each.
//
// Clocking and units. `clk` is provisionally the spec's 50 MHz REF_CLK (row
// 8): CLK_PERIOD_NS is 20. Every timer parameter is in nanoseconds and is
// divided by CLK_PERIOD_NS into a whole number of clk cycles, so each must
// be a multiple of it: at the defaults a pulse is 5 cycles, a pulse position
// 3125, the clock pulse spacing 6250 and the burst period 800000. ACK_BURSTS
// is a count of bursts. A synchronous reset, active low, clears everything
// on the rising edge of clk, and so does the one-cycle `phy_reset` pulse of
// eth_mdio.v (which resets asynchronously; reconciling the two is for the
// integration that joins them).
//
// Link code word (confirm). Bit n of register 4 is data bit Dn and D0 is
// sent first: D4:D0 the selector, D12:D5 the technology abilities (D5
// 10BASE-T, D6 10BASE-T full duplex, D7 100BASE-TX, D8 100BASE-TX full
// duplex), D13 remote fault, D14 acknowledge, D15 next page. This block
// sends an_advertisement[13:0] with D14 from the arbitration and D15 always
// 0: it exchanges the base page only and cannot send next pages.
//
// Transmit. A burst is 33 pulse positions FLP_POSITION_NS apart. The 17 even
// positions always carry a clock pulse, 2 * FLP_POSITION_NS apart; the odd
// position after clock pulse k (k = 0..15) carries a pulse when Dk is 1. A
// pulse is flp_pulse at 1 for FLP_WIDTH_NS. Bursts start FLP_BURST_NS apart
// while the arbitration transmits; the word of a burst is fixed when it
// starts. When the arbitration stops transmitting the generator stops at
// once, and the next burst starts whole.
//
// Receive. rx_pulse is the link pulse detector's level, one high per pulse,
// taken through three stages; its rising edges are the pulses and the
// intervals between them are counted in clk cycles. After a clock pulse,
// one pulse RX_DATA_MIN_NS to RX_DATA_MAX_NS later is the data pulse of that
// interval and a pulse RX_CLOCK_MIN_NS to RX_CLOCK_MAX_NS later is the next
// clock pulse, both ends included. Any other pulse inside RX_CLOCK_MAX_NS, a
// second data pulse, and any pulse within RX_CLOCK_MAX_NS of the 17th clock
// pulse reject the burst, and the receiver then waits for the line to be
// quiet for longer than RX_CLOCK_MAX_NS. A burst ends when no pulse arrives
// within RX_CLOCK_MAX_NS of a clock pulse: with exactly 17 clock pulses it is
// a link code word (rx_word with a one-cycle rx_word_valid), otherwise it is
// rejected. A normal link pulse is therefore a burst of one clock pulse,
// and rejected. The width of a pulse is not measured: that is the
// detector's.
//
// Matching (confirm). The words received while the arbitration is in
// ability detect or acknowledge detect are compared. ability_match: three
// consecutive words equal in every bit but D14. acknowledge_match: three
// consecutive words equal in every bit, with D14 set. consistency_match:
// the word that gave acknowledge_match equals, D14 aside, the one that gave
// ability_match. A rejected burst, or RX_IDLE_NS without a word, breaks
// both runs.
//
// Arbitration (an_state). The received acknowledge bit takes no part in
// ability_match, is required in all three words of acknowledge_match, and is
// left out of the consistency comparison; completion needs all three.
//
//   0 DISABLED       control[12] (auto-negotiation enable) is 0: nothing is
//                    sent, and the mode is forced from control[13] (1 for
//                    100 Mb/s) and control[8] (1 for full duplex).
//   1 TRANSMIT_DISABLE  nothing is sent for BREAK_LINK_NS, so the partner
//                    drops its link. Entered at reset, when control[12]
//                    rises, on an_restart and on every restart below; the
//                    results (lp_ability, lp_an_able, the mode, the match
//                    runs) are cleared on entry.
//   2 ABILITY_DETECT bursts carry the advertisement with D14 = 0. On
//                    ability_match: ACKNOWLEDGE_DETECT, lp_an_able set.
//                    When a link ready input is high while nothing is
//                    arriving (no word for RX_IDLE_NS, and the receiver
//                    between bursts, not inside one): LINK_STATUS_CHECK.
//   3 ACKNOWLEDGE_DETECT  bursts carry D14 = 1. On acknowledge_match with
//                    consistency_match: COMPLETE_ACKNOWLEDGE, lp_ability
//                    takes the word. On acknowledge_match without it, or
//                    RX_IDLE_NS without a word: restart.
//   4 COMPLETE_ACKNOWLEDGE  ACK_BURSTS more whole bursts with D14 = 1 are
//                    sent, then LINK_CHECK with the mode resolved.
//                    page_received is 1 throughout this state.
//   5 LINK_CHECK     the resolved mode is enabled (mode_valid). When its
//                    link ready input is high: LINK_GOOD. Otherwise, and
//                    when no mode is common, restart after
//                    LINK_FAIL_INHIBIT_NS.
//   6 LINK_GOOD      link_up and an_complete are 1. Restart when the link
//                    ready input of the mode falls.
//   7 LINK_STATUS_CHECK  parallel detection: nothing is sent for
//                    AUTONEG_WAIT_NS. A word received meanwhile returns to
//                    ABILITY_DETECT. At the end, one link ready input high:
//                    LINK_CHECK with lp_ability 0x0080 (100BASE-TX) or
//                    0x0020 (10BASE-T) and the half duplex mode of that
//                    speed, when it is advertised; both: PD_FAULT; neither:
//                    ABILITY_DETECT.
//   8 PD_FAULT       parallel_detect_fault is 1 and nothing is sent for
//                    BREAK_LINK_NS, then ABILITY_DETECT.
//
// Priority (confirm). The mode is the highest of 100BASE-TX full duplex,
// 100BASE-TX half duplex, 10BASE-T full duplex and 10BASE-T half duplex that
// both the advertisement and lp_ability hold, provided the two selector
// fields are equal; with none, mode_valid stays 0 and no link comes up.
//
// Register side. The ports are those of eth_mdio.v. control and
// an_advertisement are registers 0 and 4 as that block hands them to clk;
// an_restart is its one-cycle pulse for an enabled restart request. Of
// register 0 only bits 12, 13 and 8 are read here (isolate, power-down and
// loopback are not this block's). link_up, an_complete, lp_ability,
// lp_next_page_able (D15 of lp_ability: the partner's ability is reported,
// no next page is exchanged) and lp_an_able are levels. eth_mdio.v samples
// page_received and parallel_detect_fault on MDC through two stages, so
// both are levels for a whole state: page_received for ACK_BURSTS burst
// periods (128 ms at the defaults), parallel_detect_fault for BREAK_LINK_NS,
// again every time parallel detection fails. With MDC stopped for the
// whole of such a level the latched bit of register 6 is not set; the result
// itself (an_complete, lp_ability, lp_an_able) is a level and is not lost.
//
// The link ready inputs are levels, taken through two stages: "the
// 100BASE-TX receiver has signal and is locked" and "10BASE-T link pulses
// are arriving". The 10BASE-T one may come from a monitor that counts fast
// link pulses as link pulses, and so rises in the middle of a partner's
// first burst: a ready level is not acted on while a burst is being
// received or words are arriving. A partner whose bursts are all rejected
// is, between them, a partner without negotiation. The mode outputs are
// levels for the blocks that enable a technology. The port list and the
// timers are provisional until the spec is ratified (issue #1). Next pages,
// remote fault handling, Auto-MDIX, a 10BASE-T link monitor that tells fast
// link pulses from normal ones, the link pulse detector and the connection
// to the 10BASE-T and 100BASE-TX blocks are not modelled here.
//
// Transmit enable. tx_enable at 0 holds the burst generator as the
// arbitration's own transmit-disable state does: nothing is sent, a burst
// under way stops at once, and the next burst starts whole. The arbitration
// itself runs on, except that COMPLETE_ACKNOWLEDGE, whose count is of
// bursts sent, waits. The top level holds it at 0 until the transmit
// amplitude codes are provisioned (spec section 6.3), so the first fast
// link pulse the line ever sees is the first pulse of a whole burst.

`default_nettype none

module eth_autoneg #(
    // Timers in nanoseconds; CLK_PERIOD_NS turns them into counts. Each
    // must be a multiple of the clock period, the burst period a multiple of
    // the pulse position with at least 34 positions, and the windows ordered
    // RX_DATA_MIN <= RX_DATA_MAX < RX_CLOCK_MIN <= RX_CLOCK_MAX.
    parameter integer CLK_PERIOD_NS        = 20,            // 50 MHz REF_CLK, row 8; provisional
    parameter integer FLP_WIDTH_NS         = 100,           // spec 6.4
    parameter integer FLP_POSITION_NS      = 62_500,        // spec 6.4: clock pulses 125 us apart, data between
    parameter integer FLP_BURST_NS         = 16_000_000,    // spec 6.4: 16 ms +- 8 ms
    parameter integer RX_CLOCK_MIN_NS      = 111_000,       // spec 6.4: 125 us - 14 us
    parameter integer RX_CLOCK_MAX_NS      = 139_000,       // spec 6.4: 125 us + 14 us
    parameter integer RX_DATA_MIN_NS       = 55_500,        // 62.5 us - 7 us, confirm
    parameter integer RX_DATA_MAX_NS       = 69_500,        // 62.5 us + 7 us, confirm
    parameter integer RX_IDLE_NS           = 64_000_000,    // confirm
    parameter integer BREAK_LINK_NS        = 1_500_000_000, // confirm
    parameter integer AUTONEG_WAIT_NS      = 750_000_000,   // confirm
    parameter integer LINK_FAIL_INHIBIT_NS = 800_000_000,   // confirm
    parameter integer ACK_BURSTS           = 8              // confirm
) (
    input  wire        clk,
    input  wire        rst_n,

    // The register block of eth_mdio.v, synchronous to clk.
    input  wire [15:0] control,               // register 0: bit 12 enables, 13 and 8 force the mode
    input  wire [15:0] an_advertisement,      // register 4
    input  wire        phy_reset,             // one clk pulse: as rst_n
    input  wire        an_restart,            // one clk pulse: restart the negotiation

    // Its status inputs, levels synchronous to clk.
    output wire        link_up,               // 1.2
    output wire        an_complete,           // 1.5
    output reg  [15:0] lp_ability,            // register 5
    output wire        parallel_detect_fault, // 6.4
    output wire        lp_next_page_able,     // 6.3
    output wire        page_received,         // 6.1
    output reg         lp_an_able,            // 6.0

    // The line side: the pulse to send and the link pulse detector's level.
    output reg         flp_pulse,
    input  wire        rx_pulse,
    // 0: nothing is sent (the line driver is not provisioned yet).
    input  wire        tx_enable,
    // The link status of each technology, levels.
    input  wire        link_ready_100,
    input  wire        link_ready_10,

    // The mode to enable: valid while a technology is selected.
    output wire        mode_valid,
    output wire        speed_100,
    output wire        full_duplex,

    // Observation: the arbitration state, the last link code word received
    // with a one-cycle strobe, and the three match conditions.
    output reg  [3:0]  an_state,
    output reg  [15:0] rx_word,
    output reg         rx_word_valid,
    output wire        ability_match,
    output wire        acknowledge_match,
    output wire        consistency_match
);

  localparam integer WIDTH_CYCLES             = FLP_WIDTH_NS / CLK_PERIOD_NS;
  localparam integer POSITION_CYCLES          = FLP_POSITION_NS / CLK_PERIOD_NS;
  localparam integer BURST_POSITIONS          = FLP_BURST_NS / FLP_POSITION_NS;
  localparam integer CLOCK_MIN_CYCLES         = RX_CLOCK_MIN_NS / CLK_PERIOD_NS;
  localparam integer CLOCK_MAX_CYCLES         = RX_CLOCK_MAX_NS / CLK_PERIOD_NS;
  localparam integer DATA_MIN_CYCLES          = RX_DATA_MIN_NS / CLK_PERIOD_NS;
  localparam integer DATA_MAX_CYCLES          = RX_DATA_MAX_NS / CLK_PERIOD_NS;
  localparam integer IDLE_CYCLES              = RX_IDLE_NS / CLK_PERIOD_NS;
  localparam integer BREAK_LINK_CYCLES        = BREAK_LINK_NS / CLK_PERIOD_NS;
  localparam integer AUTONEG_WAIT_CYCLES      = AUTONEG_WAIT_NS / CLK_PERIOD_NS;
  localparam integer LINK_FAIL_INHIBIT_CYCLES = LINK_FAIL_INHIBIT_NS / CLK_PERIOD_NS;
  localparam integer ARB_LONGER_CYCLES =
      (BREAK_LINK_CYCLES > AUTONEG_WAIT_CYCLES) ? BREAK_LINK_CYCLES : AUTONEG_WAIT_CYCLES;
  localparam integer ARB_MAX_CYCLES =
      (ARB_LONGER_CYCLES > LINK_FAIL_INHIBIT_CYCLES) ? ARB_LONGER_CYCLES : LINK_FAIL_INHIBIT_CYCLES;

  localparam integer LAST_POSITION = 32;      // 33 positions: 17 clock pulses, 16 data bits
  localparam [4:0]   CLOCK_PULSES  = 5'd17;

  localparam [15:0] ACK_BIT = 16'h4000;       // D14
  localparam [15:0] PD_100  = 16'h0080;       // 100BASE-TX half duplex
  localparam [15:0] PD_10   = 16'h0020;       // 10BASE-T half duplex

  localparam [3:0] S_DISABLED    = 4'd0;
  localparam [3:0] S_TX_DISABLE  = 4'd1;
  localparam [3:0] S_ABILITY     = 4'd2;
  localparam [3:0] S_ACK         = 4'd3;
  localparam [3:0] S_COMPLETE    = 4'd4;
  localparam [3:0] S_LINK_CHECK  = 4'd5;
  localparam [3:0] S_LINK_GOOD   = 4'd6;
  localparam [3:0] S_PD_WAIT     = 4'd7;
  localparam [3:0] S_PD_FAULT    = 4'd8;

  wire reset     = !rst_n || phy_reset;
  wire an_enable = control[12];

  // ---------------------------------------------------------------- TX

  reg [$clog2(POSITION_CYCLES)-1:0] tx_tick;   // cycles into the position under way
  reg [$clog2(BURST_POSITIONS)-1:0] tx_pos;    // the position under way; 0..32 are the burst
  reg [15:0]                        tx_word;   // the link code word of the burst under way
  reg                               tx_counted; // the burst under way started in COMPLETE_ACKNOWLEDGE
  reg                               tx_done;   // one cycle: the last position of a burst ended

  wire tx_on  = tx_enable && ((an_state == S_ABILITY) || (an_state == S_ACK) || (an_state == S_COMPLETE));
  wire tx_ack = (an_state == S_ACK) || (an_state == S_COMPLETE);
  wire tx_burst_start = (tx_pos == 0) && (tx_tick == 0);
  // Odd position p carries data bit (p - 1) / 2; D0 goes first.
  wire tx_data_bit = tx_word[tx_pos[4:1]];
  wire tx_slot_has_pulse = (tx_pos <= LAST_POSITION) && (!tx_pos[0] || tx_data_bit);

  always @(posedge clk) begin
    if (reset || !tx_on) begin
      tx_tick    <= 0;
      tx_pos     <= 0;
      tx_word    <= 16'd0;
      tx_counted <= 1'b0;
      tx_done    <= 1'b0;
      flp_pulse  <= 1'b0;
    end else begin
      tx_done <= 1'b0;
      if (tx_burst_start) begin
        tx_word    <= {1'b0, tx_ack, an_advertisement[13:0]};
        tx_counted <= (an_state == S_COMPLETE);
      end
      flp_pulse <= tx_slot_has_pulse && (tx_tick < WIDTH_CYCLES);
      if (tx_tick == POSITION_CYCLES - 1) begin
        tx_tick <= 0;
        tx_done <= (tx_pos == LAST_POSITION);
        if (tx_pos == BURST_POSITIONS - 1) begin
          tx_pos <= 0;
        end else begin
          tx_pos <= tx_pos + 1'b1;
        end
      end else begin
        tx_tick <= tx_tick + 1'b1;
      end
    end
  end

  // ---------------------------------------------------------------- RX

  localparam [1:0] RX_HUNT  = 2'd0;   // waiting for the first pulse of a burst
  localparam [1:0] RX_BURST = 2'd1;   // following a burst
  localparam [1:0] RX_FLUSH = 2'd2;   // a burst was rejected: waiting for a quiet line

  reg       rx_s1, rx_s2, rx_s3;
  wire      rx_rise = rx_s2 & ~rx_s3;

  reg [1:0]  rx_state;
  reg [$clog2(CLOCK_MAX_CYCLES + 1)-1:0] rx_t;   // cycles since the last clock pulse (the last pulse, when flushing)
  reg [4:0]  rx_clocks;      // clock pulses of the burst so far, 1..17
  reg        rx_data_seen;   // a data pulse followed the last clock pulse
  reg [15:0] rx_shift;
  reg        rx_reject;      // one cycle: a burst was rejected

  wire rx_in_data_window  = (rx_t >= DATA_MIN_CYCLES) && (rx_t <= DATA_MAX_CYCLES);
  wire rx_in_clock_window = (rx_t >= CLOCK_MIN_CYCLES) && (rx_t <= CLOCK_MAX_CYCLES);
  wire rx_window_end      = (rx_t == CLOCK_MAX_CYCLES);
  wire rx_last_clock      = (rx_clocks == CLOCK_PULSES);
  // The data bit the next clock pulse closes: D0 after the first.
  wire [3:0] rx_bit_index = rx_clocks[3:0] - 4'd1;

  always @(posedge clk) begin
    if (reset) begin
      rx_s1         <= 1'b0;
      rx_s2         <= 1'b0;
      rx_s3         <= 1'b0;
      rx_state      <= RX_HUNT;
      rx_t          <= 0;
      rx_clocks     <= 5'd0;
      rx_data_seen  <= 1'b0;
      rx_shift      <= 16'd0;
      rx_reject     <= 1'b0;
      rx_word       <= 16'd0;
      rx_word_valid <= 1'b0;
    end else begin
      rx_s1 <= rx_pulse;
      rx_s2 <= rx_s1;
      rx_s3 <= rx_s2;

      rx_word_valid <= 1'b0;
      rx_reject     <= 1'b0;

      case (rx_state)
        RX_HUNT: begin
          if (rx_rise) begin
            rx_state     <= RX_BURST;
            rx_t         <= 1;
            rx_clocks    <= 5'd1;
            rx_data_seen <= 1'b0;
            rx_shift     <= 16'd0;
          end
        end
        RX_BURST: begin
          if (rx_rise) begin
            if (!rx_last_clock && rx_in_data_window && !rx_data_seen) begin
              rx_data_seen <= 1'b1;
              rx_t         <= rx_t + 1'b1;
            end else if (!rx_last_clock && rx_in_clock_window) begin
              rx_shift[rx_bit_index] <= rx_data_seen;
              rx_clocks    <= rx_clocks + 5'd1;
              rx_data_seen <= 1'b0;
              rx_t         <= 1;
            end else begin
              rx_state  <= RX_FLUSH;
              rx_t      <= 1;
              rx_reject <= 1'b1;
            end
          end else if (rx_window_end) begin
            rx_state <= RX_HUNT;
            if (rx_last_clock) begin
              rx_word       <= rx_shift;
              rx_word_valid <= 1'b1;
            end else begin
              rx_reject <= 1'b1;
            end
          end else begin
            rx_t <= rx_t + 1'b1;
          end
        end
        RX_FLUSH: begin
          if (rx_rise) begin
            rx_t <= 1;
          end else if (rx_window_end) begin
            rx_state <= RX_HUNT;
          end else begin
            rx_t <= rx_t + 1'b1;
          end
        end
        default: begin
          rx_state <= RX_HUNT;
        end
      endcase
    end
  end

  // ---------------------------------------------------------------- Matching

  reg [$clog2(IDLE_CYCLES + 1)-1:0] idle_t;   // cycles since the last word, up to IDLE_CYCLES
  wire rx_idle = (idle_t == IDLE_CYCLES);

  reg [15:0] prev_word;      // the last word of the runs
  reg [1:0]  same_cnt;       // consecutive words equal but for D14, up to 3
  reg [1:0]  ack_run;        // consecutive equal words with D14 set, up to 3
  reg [15:0] ability_word;   // the word that gave ability_match, D14 cleared

  wire matching     = (an_state == S_ABILITY) || (an_state == S_ACK);
  wire same_but_ack = (((rx_word ^ prev_word) & ~ACK_BIT) == 16'd0);

  assign ability_match     = (same_cnt == 2'd3);
  assign acknowledge_match = (ack_run == 2'd3);
  assign consistency_match = acknowledge_match && ((prev_word & ~ACK_BIT) == ability_word);

  always @(posedge clk) begin
    if (reset) begin
      idle_t    <= IDLE_CYCLES;
      prev_word <= 16'd0;
      same_cnt  <= 2'd0;
      ack_run   <= 2'd0;
    end else begin
      if (rx_word_valid) begin
        idle_t <= 0;
      end else if (!rx_idle) begin
        idle_t <= idle_t + 1'b1;
      end

      if (!matching || rx_reject) begin
        same_cnt <= 2'd0;
        ack_run  <= 2'd0;
      end else if (rx_word_valid) begin
        prev_word <= rx_word;
        if ((same_cnt != 2'd0) && same_but_ack) begin
          if (same_cnt != 2'd3) same_cnt <= same_cnt + 2'd1;
        end else begin
          same_cnt <= 2'd1;
        end
        if (!rx_word[14]) begin
          ack_run <= 2'd0;
        end else if ((ack_run != 2'd0) && (rx_word == prev_word)) begin
          if (ack_run != 2'd3) ack_run <= ack_run + 2'd1;
        end else begin
          ack_run <= 2'd1;
        end
      end else if (rx_idle) begin
        same_cnt <= 2'd0;
        ack_run  <= 2'd0;
      end
    end
  end

  // ---------------------------------------------------------------- Arbitration

  // The link ready inputs through two stages.
  reg [1:0] ready_100_s, ready_10_s;
  wire ready_100 = ready_100_s[1];
  wire ready_10  = ready_10_s[1];

  reg [$clog2(ARB_MAX_CYCLES)-1:0]  arb_t;      // cycles in a timed state
  reg [$clog2(ACK_BURSTS + 1)-1:0]  ack_sent;   // whole bursts sent in COMPLETE_ACKNOWLEDGE
  reg [2:0]                         hcd;        // the resolved mode: {valid, 100 Mb/s, full duplex}

  // {valid, 100 Mb/s, full duplex} of the highest mode both words hold.
  // Parallel detection has no selector to compare.
  function [2:0] hcd_of;
    input [15:0] local_word;
    input [15:0] partner_word;
    input        parallel;
    reg   [15:0] c;
    begin
      c = local_word & partner_word;
      if (!parallel && (local_word[4:0] != partner_word[4:0])) begin
        hcd_of = 3'b000;
      end else begin
        hcd_of = c[8] ? 3'b111 : c[7] ? 3'b110 : c[6] ? 3'b101 : c[5] ? 3'b100 : 3'b000;
      end
    end
  endfunction

  // Nothing is arriving: no word for the idle time, none this cycle, and
  // the receiver between bursts. Only then is a ready link a partner
  // without negotiation.
  wire rx_quiet = rx_idle && (rx_state == RX_HUNT) && !rx_word_valid;

  wire forced = (an_state == S_DISABLED);
  assign mode_valid  = forced | hcd[2];
  assign speed_100   = forced ? control[13] : hcd[1];
  assign full_duplex = forced ? control[8]  : hcd[0];
  wire   mode_ready  = speed_100 ? ready_100 : ready_10;

  assign link_up               = forced ? mode_ready : (an_state == S_LINK_GOOD);
  assign an_complete           = (an_state == S_LINK_GOOD);
  assign page_received         = (an_state == S_COMPLETE);
  assign parallel_detect_fault = (an_state == S_PD_FAULT);
  assign lp_next_page_able     = lp_ability[15];

  // Everything that sends the arbitration back to TRANSMIT_DISABLE.
  wire restart =
      an_restart
      || ((an_state == S_ACK) && acknowledge_match && !consistency_match)
      || ((an_state == S_ACK) && !acknowledge_match && rx_idle)
      || ((an_state == S_LINK_CHECK) && !(hcd[2] && mode_ready) && (arb_t == LINK_FAIL_INHIBIT_CYCLES - 1))
      || ((an_state == S_LINK_GOOD) && !mode_ready);

  always @(posedge clk) begin
    if (reset) begin
      ready_100_s <= 2'b00;
      ready_10_s  <= 2'b00;
    end else begin
      ready_100_s <= {ready_100_s[0], link_ready_100};
      ready_10_s  <= {ready_10_s[0], link_ready_10};
    end
  end

  always @(posedge clk) begin
    if (reset || !an_enable || restart || (an_state == S_DISABLED)) begin
      // A reset and a restart begin with the break link time; a disabled
      // negotiation waits here in DISABLED. The results go either way.
      an_state     <= (!reset && !an_enable) ? S_DISABLED : S_TX_DISABLE;
      arb_t        <= 0;
      ack_sent     <= 0;
      hcd          <= 3'b000;
      lp_ability   <= 16'd0;
      lp_an_able   <= 1'b0;
      ability_word <= 16'd0;
    end else begin
      case (an_state)
        S_TX_DISABLE, S_PD_FAULT: begin
          if (arb_t == BREAK_LINK_CYCLES - 1) begin
            an_state <= S_ABILITY;
            arb_t    <= 0;
          end else begin
            arb_t <= arb_t + 1'b1;
          end
        end
        S_ABILITY: begin
          if (ability_match) begin
            an_state     <= S_ACK;
            lp_an_able   <= 1'b1;
            ability_word <= prev_word & ~ACK_BIT;
          end else if (rx_quiet && (ready_100 || ready_10)) begin
            an_state <= S_PD_WAIT;
            arb_t    <= 0;
          end
        end
        S_ACK: begin
          // Without consistency_match the restart above took this edge.
          if (acknowledge_match) begin
            an_state   <= S_COMPLETE;
            lp_ability <= prev_word;
            ack_sent   <= 0;
          end
        end
        S_COMPLETE: begin
          if (tx_done && tx_counted) begin
            if (ack_sent == ACK_BURSTS - 1) begin
              an_state <= S_LINK_CHECK;
              arb_t    <= 0;
              hcd      <= hcd_of(an_advertisement, lp_ability, 1'b0);
            end else begin
              ack_sent <= ack_sent + 1'b1;
            end
          end
        end
        S_LINK_CHECK: begin
          if (hcd[2] && mode_ready) begin
            an_state <= S_LINK_GOOD;
          end else begin
            arb_t <= arb_t + 1'b1;
          end
        end
        S_LINK_GOOD: begin
          an_state <= S_LINK_GOOD;
        end
        S_PD_WAIT: begin
          if (!rx_idle) begin
            an_state <= S_ABILITY;
          end else if (arb_t == AUTONEG_WAIT_CYCLES - 1) begin
            arb_t <= 0;
            if (ready_100 && ready_10) begin
              an_state <= S_PD_FAULT;
            end else if (ready_100 || ready_10) begin
              an_state   <= S_LINK_CHECK;
              lp_ability <= ready_100 ? PD_100 : PD_10;
              hcd        <= hcd_of(an_advertisement, ready_100 ? PD_100 : PD_10, 1'b1);
            end else begin
              an_state <= S_ABILITY;
            end
          end else begin
            arb_t <= arb_t + 1'b1;
          end
        end
        default: begin
          an_state <= S_TX_DISABLE;
        end
      endcase
    end
  end

endmodule

`default_nettype wire
