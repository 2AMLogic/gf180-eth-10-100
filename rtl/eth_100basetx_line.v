// eth_100basetx_line.v -- 100BASE-TX line coding: scrambler, NRZI and MLT-3.
//
// The line-coding slice of the IEEE 802.3 Clause 24 PCS -- 4B/5B framing,
// the scrambler, NRZI and MLT-3 on the transmit side; their inverses and the
// 4B/5B decoder on the receive side -- joined by a symbol-level loopback:
//
//   tx_nibble --> 4B/5B --> scrambler --> NRZI --> MLT-3 --> tx_level[1:0] --+
//                                                                             |
//   rx_level_in[1:0], the external line when loopback_en is low --------------+--> line decode
//                                                                             |
//   line decode (a level change is a 1) --> descrambler --> /J/ /K/ alignment --> 4B/5B --> rx_nibble
//
// The digital harness verifies it bit for bit against
// verification/pcs_line_model.py, a golden model that shares no structure
// with this file (verification/test_pcs_line.py, run by
// verification/run_cocotb.py or `klt functional-verification
// verification/request-pcs-line.json`). The transmit side exposes every
// stage -- tx_scr_bit, tx_nrzi_level, tx_level -- so the bench compares
// each against the model, not only the loopback end to end.
//
// Conventions, the same ones the golden model documents:
//
//   Clock.  One rising edge per unit interval (8 ns at 125 MBd); every
//           output is registered off it, with a synchronous active-low reset.
//   TX      A frame is /J/, /K/, the data code groups of the nibbles in the
//           order accepted, /T/, /R/; /I/ fills the time between frames.
//           tx_ready pulses on the last unit interval of every code group
//           at which a nibble may be accepted: the first of a frame (held
//           behind /J/ /K/) or the next of one under way. The edge that ends
//           that interval samples tx_valid and tx_nibble; a nibble offered
//           with tx_valid is sent, and none offered ends the frame with
//           /T/ /R/.
//   Serial  Code groups leave in Clause 24 table order, leftmost bit first.
//   Scrmblr Side-stream, x^11 + x^9 + 1: output r10 ^ r8, shifted every
//           interval, reset value all ones.
//   NRZI    A scrambled 1 toggles tx_nrzi_level; the level is 0 after reset.
//   MLT-3   Every NRZI transition advances the cycle 0 -> +1 -> 0 -> -1 -> 0,
//           starting at 0. Levels on the ports are 2'b00 = 0, 2'b01 = +1 and
//           2'b11 = -1.
//   RX      A level change is a 1. Until the descrambler locks it forms its
//           register from the last 11 bits received, inverted, and locks
//           after 22 consecutive bits that descramble to 1; 11 + 22 bits,
//           well inside the 88-bit window the target spec's row 22 cites.
//           While hunting for /J/ /K/ or after an in-frame coding error, a
//           fresh run of scrambled IDLE in a different scrambler phase
//           drops rx_locked and restarts acquisition.
//           Two non-adjacent zeros in ten locked bits assert carrier. A bad SSD
//           is false carrier until IDLE returns. Inside a frame, an
//           unexpected group pulses rx_error. /T/ /R/ together produce
//           rx_eop. Two aligned /I/ groups without /T/R/ end it with rx_error.
//           rx_valid pulses for a data group's fifth bit inside a frame.
//
// The port list is provisional until the spec is ratified (issue #1). The
// RMII/MII interface, the 10BASE-T and auto-negotiation modes, the CDR, the
// elasticity buffer, timing closure and the digital-to-analog pin contract
// (spec section 5) are not modelled here.
//
// TX_ONLY (default 0). At 1 the receive half is left out and every rx_
// output is at rest: the integrated top takes its received symbols from
// eth_100basetx_cdr, which has its own copy of the shared receiver, so its
// instance of this block transmits only.

`default_nettype none

module eth_100basetx_line #(
    parameter TX_ONLY = 0
) (
    input  wire       clk,
    input  wire       rst_n,

    // TX nibble stream in: a frame is a run of nibbles accepted at tx_ready
    // pulses while tx_valid is high.
    input  wire [3:0] tx_nibble,
    input  wire       tx_valid,
    output reg        tx_ready,

    // TX line observables, one per unit interval: the scrambled bit, the NRZI
    // level and the MLT-3 level that bit produced.
    output reg        tx_scr_bit,
    output reg        tx_nrzi_level,
    output reg  [1:0] tx_level,

    // RX line: the MLT-3 symbol stream, from the TX encoder when loopback_en
    // is set, otherwise from outside.
    input  wire       loopback_en,
    input  wire [1:0] rx_level_in,

    // RX nibble stream out. rx_valid marks a data nibble, rx_eop a complete
    // /T/ /R/, and rx_error a coding error. With rx_in_frame low, rx_error
    // indicates an errored end. Carrier includes the SSD check.
    output wire [3:0] rx_nibble,
    output wire       rx_valid,
    output wire       rx_eop,
    output wire       rx_error,
    output wire       rx_locked,
    output wire       rx_in_frame,
    output wire       rx_carrier,
    output wire       rx_false_carrier,
    // Every aligned group following /J/K/, including delimiter groups.
    // At a close, rx_end_skip counts preceding groups belonging to the end.
    output wire       rx_group_valid,
    output wire [1:0] rx_end_skip
);

  localparam [4:0] CODE_I = 5'b11111;
  localparam [4:0] CODE_J = 5'b11000;
  localparam [4:0] CODE_K = 5'b10001;
  localparam [4:0] CODE_T = 5'b01101;
  localparam [4:0] CODE_R = 5'b00111;

  // ---------------------------------------------------------------- TX

  localparam [2:0] TX_IDLE   = 3'd0;  // sending /I/, waiting for a nibble
  localparam [2:0] TX_SSD_K  = 3'd1;  // /J/ just went out, /K/ is next
  localparam [2:0] TX_FIRST  = 3'd2;  // /K/ just went out, the nibble that started the frame is next
  localparam [2:0] TX_DATA   = 3'd3;  // data code groups
  localparam [2:0] TX_ESD_R  = 3'd4;  // /T/ just went out, /R/ is next

  function [4:0] encode_4b5b;
    input [3:0] nibble;
    begin
      case (nibble)
        4'h0: encode_4b5b = 5'b11110;
        4'h1: encode_4b5b = 5'b01001;
        4'h2: encode_4b5b = 5'b10100;
        4'h3: encode_4b5b = 5'b10101;
        4'h4: encode_4b5b = 5'b01010;
        4'h5: encode_4b5b = 5'b01011;
        4'h6: encode_4b5b = 5'b01110;
        4'h7: encode_4b5b = 5'b01111;
        4'h8: encode_4b5b = 5'b10010;
        4'h9: encode_4b5b = 5'b10011;
        4'hA: encode_4b5b = 5'b10110;
        4'hB: encode_4b5b = 5'b10111;
        4'hC: encode_4b5b = 5'b11010;
        4'hD: encode_4b5b = 5'b11011;
        4'hE: encode_4b5b = 5'b11100;
        4'hF: encode_4b5b = 5'b11101;
        default: encode_4b5b = 5'b11110;
      endcase
    end
  endfunction

  reg [2:0]  tx_state;
  reg [2:0]  tx_bit_cnt;      // 0..4 within the code group being serialised
  reg [4:0]  tx_shift;        // the code group being serialised, bit 4 first
  reg [10:0] tx_lfsr;         // scrambler register, r0 = bit 0
  reg [3:0]  tx_hold;         // the nibble that started the frame, sent after /J/ /K/
  reg [1:0]  tx_mlt3_state;   // cycle position

  wire tx_last_bit = (tx_bit_cnt == 3'd4);
  // tx_ready is a register, set on the edge that begins the interval it
  // marks: the state does not change before a group's last bit, so the value
  // is known one interval early. It keeps the decode off the paths that
  // start from tx_ready (issue #166).

  // Scrambler: the output is r10 ^ r8, taken before the register shifts.
  wire tx_scr_out = tx_lfsr[10] ^ tx_lfsr[8];
  wire tx_scr     = tx_shift[4] ^ tx_scr_out;

  // NRZI: a scrambled 1 toggles the level (tx_nrzi_level is the register).
  wire tx_nrzi_next   = tx_nrzi_level ^ tx_scr;
  wire tx_nrzi_change = (tx_nrzi_next != tx_nrzi_level);

  // MLT-3: every NRZI transition advances the cycle 0 -> +1 -> 0 -> -1 -> 0.
  reg [1:0] tx_mlt3_next;
  always @(*) begin
    case (tx_mlt3_state)
      2'd0:    tx_mlt3_next = 2'd1;   // 0 (heading positive) -> +1
      2'd1:    tx_mlt3_next = 2'd2;   // +1 -> 0 (heading negative)
      2'd2:    tx_mlt3_next = 2'd3;   // 0 (heading negative) -> -1
      default: tx_mlt3_next = 2'd0;   // -1 -> 0 (heading positive)
    endcase
  end

  function [1:0] mlt3_level_of;
    input [1:0] state;
    begin
      case (state)
        2'd1:    mlt3_level_of = 2'b01;   // +1
        2'd3:    mlt3_level_of = 2'b11;   // -1
        default: mlt3_level_of = 2'b00;   // 0
      endcase
    end
  endfunction

  wire [1:0] tx_mlt3_step = tx_nrzi_change ? tx_mlt3_next : tx_mlt3_state;

  // The code group that follows the one being serialised.
  reg [4:0] tx_next_group;
  reg [2:0] tx_next_state;
  always @(*) begin
    tx_next_group = CODE_I;
    tx_next_state = TX_IDLE;
    case (tx_state)
      TX_IDLE:  if (tx_valid) begin
                  tx_next_group = CODE_J;
                  tx_next_state = TX_SSD_K;
                end
      TX_SSD_K: begin
                  tx_next_group = CODE_K;
                  tx_next_state = TX_FIRST;
                end
      TX_FIRST: begin
                  tx_next_group = encode_4b5b(tx_hold);
                  tx_next_state = TX_DATA;
                end
      TX_DATA:  if (tx_valid) begin
                  tx_next_group = encode_4b5b(tx_nibble);
                  tx_next_state = TX_DATA;
                end else begin
                  tx_next_group = CODE_T;
                  tx_next_state = TX_ESD_R;
                end
      TX_ESD_R: begin
                  tx_next_group = CODE_R;
                  tx_next_state = TX_IDLE;
                end
      default:  begin
                  tx_next_group = CODE_I;
                  tx_next_state = TX_IDLE;
                end
    endcase
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      tx_state       <= TX_IDLE;
      tx_bit_cnt     <= 3'd0;
      tx_shift       <= CODE_I;
      tx_hold        <= 4'h0;
      tx_lfsr        <= 11'h7FF;
      tx_mlt3_state  <= 2'd0;
      tx_scr_bit     <= 1'b0;
      tx_nrzi_level  <= 1'b0;
      tx_level       <= 2'b00;
      tx_ready       <= 1'b0;
    end else begin
      tx_ready       <= (tx_bit_cnt == 3'd3) && ((tx_state == TX_IDLE) || (tx_state == TX_DATA));
      // The unit interval that is ending carries tx_shift[4].
      tx_scr_bit     <= tx_scr;
      tx_nrzi_level  <= tx_nrzi_next;
      tx_mlt3_state  <= tx_mlt3_step;
      tx_level       <= mlt3_level_of(tx_mlt3_step);
      tx_lfsr        <= {tx_lfsr[9:0], tx_scr_out};
      if (tx_last_bit) begin
        tx_bit_cnt   <= 3'd0;
        tx_shift     <= tx_next_group;
        tx_state     <= tx_next_state;
        if ((tx_state == TX_IDLE) && tx_valid) begin
          tx_hold   <= tx_nibble;
        end
      end else begin
        tx_bit_cnt   <= tx_bit_cnt + 3'd1;
        tx_shift     <= {tx_shift[3:0], 1'b0};
      end
    end
  end

  // ---------------------------------------------------------------- RX

  generate
    if (TX_ONLY) begin : g_no_rx
      assign rx_nibble        = 4'd0;
      assign rx_valid         = 1'b0;
      assign rx_eop           = 1'b0;
      assign rx_error         = 1'b0;
      assign rx_locked        = 1'b0;
      assign rx_in_frame      = 1'b0;
      assign rx_carrier       = 1'b0;
      assign rx_false_carrier = 1'b0;
      assign rx_group_valid   = 1'b0;
      assign rx_end_skip      = 2'd0;
    end else begin : g_rx
      wire [1:0] rx_level = loopback_en ? tx_level : rx_level_in;

      eth_100basetx_rx receiver (
          .clk(clk), .rst_n(rst_n), .count(2'd1), .levels({2'b00, rx_level}),
          .rx_nibble(rx_nibble), .rx_valid(rx_valid), .rx_eop(rx_eop),
          .rx_error(rx_error), .rx_locked(rx_locked), .rx_in_frame(rx_in_frame),
          .rx_carrier(rx_carrier), .rx_false_carrier(rx_false_carrier),
          .rx_group_valid(rx_group_valid), .rx_end_skip(rx_end_skip)
      );
    end
  endgenerate
endmodule

// Common line receiver. The fixed-rate link above supplies one level per
// clock. The CDR supplies 0, 1 or 2, earliest in levels[1:0]. Two symbols
// cannot complete two five-bit groups, so the nibble port stays single-wide.
//
// Three pipeline stages, so every output describes the symbols that arrived
// two clocks before the newest ones registered (issue #166):
//
//   D  MLT-3 decode: which of the word's levels changed.
//   A  descrambler and lock: plain bits, and per symbol whether the
//      descrambler is aligned or has just lost lock.
//   B  framing: carrier detect, group alignment, code-group decode.
//
// Each stage takes both symbols of a word at once. The logic for the second
// symbol is written out from the registered state and the first symbol's
// bits, not as a second pass over the first pass's result, which is what
// kept the previous form from closing at 125 MHz.
//
// The one path backwards is A's relock rule, which reads B's registered
// state: it sees the framing state one word later than the symbol order
// would give. The rule needs 22 consecutive IDLE bits, so this moves no
// decision in a stream whose framing state is steady over them.
module eth_100basetx_rx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] count,
    input  wire [3:0] levels,
    output reg  [3:0] rx_nibble,
    output reg        rx_valid,
    output reg        rx_eop,
    output reg        rx_error,
    output reg        rx_locked,
    output reg        rx_in_frame,
    output reg        rx_carrier,
    output reg        rx_false_carrier,
    output reg        rx_group_valid,
    output reg  [1:0] rx_end_skip
);
  localparam [4:0] CODE_I = 5'b11111;
  localparam [4:0] CODE_J = 5'b11000;
  localparam [4:0] CODE_K = 5'b10001;
  localparam [4:0] CODE_T = 5'b01101;
  localparam [4:0] CODE_R = 5'b00111;

  // Consecutive bits descrambling to 1 that declare lock.
  localparam [4:0] LOCK_RUN = 5'd22;

  function [4:0] decode_4b5b;
    input [4:0] code;
    begin
      case (code)
        5'b11110: decode_4b5b = {1'b1, 4'h0};
        5'b01001: decode_4b5b = {1'b1, 4'h1};
        5'b10100: decode_4b5b = {1'b1, 4'h2};
        5'b10101: decode_4b5b = {1'b1, 4'h3};
        5'b01010: decode_4b5b = {1'b1, 4'h4};
        5'b01011: decode_4b5b = {1'b1, 4'h5};
        5'b01110: decode_4b5b = {1'b1, 4'h6};
        5'b01111: decode_4b5b = {1'b1, 4'h7};
        5'b10010: decode_4b5b = {1'b1, 4'h8};
        5'b10011: decode_4b5b = {1'b1, 4'h9};
        5'b10110: decode_4b5b = {1'b1, 4'hA};
        5'b10111: decode_4b5b = {1'b1, 4'hB};
        5'b11010: decode_4b5b = {1'b1, 4'hC};
        5'b11011: decode_4b5b = {1'b1, 4'hD};
        5'b11100: decode_4b5b = {1'b1, 4'hE};
        5'b11101: decode_4b5b = {1'b1, 4'hF};
        default:  decode_4b5b = 5'd0;
      endcase
    end
  endfunction

  // ------------------------------------------------------- D: MLT-3 decode
  // The level of the newest symbol before this word is chosen from the last
  // word's registered levels by the registered symbol flags, so that count,
  // which arrives late from the CDR, only reaches those two flags.
  reg [1:0] l0_q, l1_q, prev_q;
  reg       d_v0, d_v1, d_c0, d_c1; // symbol present, level changed
  wire [1:0] previous = d_v1 ? l1_q : d_v0 ? l0_q : prev_q;

  always @(posedge clk) begin
    if (!rst_n) begin
      l0_q <= 2'd0;
      l1_q <= 2'd0;
      prev_q <= 2'd0;
      d_v0 <= 1'b0;
      d_v1 <= 1'b0;
      d_c0 <= 1'b0;
      d_c1 <= 1'b0;
    end else begin
      d_v0 <= (count != 0);
      d_v1 <= (count == 2);
      d_c0 <= (levels[1:0] != previous);
      d_c1 <= (levels[3:2] != levels[1:0]);
      l0_q <= levels[1:0];
      l1_q <= levels[3:2];
      prev_q <= previous;
    end
  end

  // ------------------------------------------------------ A: descrambler
  reg [10:0] hist_q, lfsr_q;
  reg [3:0]  history_q;
  reg [4:0]  run_q;
  reg        locked_q;
  reg        a_v0, a_v1, a_p0, a_p1, a_al0, a_al1, a_ll0, a_ll1;
  reg        group_ok0, group_ok1;
  reg        a_lock;    // lock state after the word
  // Stage B's framing state, one register per state, read back here.
  reg        hunt_q, ssd_q, false_q;
  // The data state is held inverted, so it is a flip-flop apart from the
  // rx_in_frame output, which has the same value: the framing terms then do
  // not carry that output's load (issue #166).
  reg        data_n;
  wire       data_q = !data_n;
  reg        damaged_q;

  // Flags of run_q and of lfsr_q against hist_q, held as registers so the
  // relock terms are flat AND terms.
  reg        near_q;    // run_q >= LOCK_RUN - 2
  reg        ready_q;   // run_q >= LOCK_RUN - 1
  reg        differ_q;  // lfsr_q != ~hist_q
  reg        low_differ_q; // the same, over bits 9:0 only
  // The independent IDLE test of each symbol of the word in stage A, against
  // the two history taps. Formed a cycle early, from the history as stage A
  // is about to leave it, so a relock decision starts at a register.
  reg        idle0, idle1;
  wire       tap0_next = d_v1 ? hist_q[8] ^ hist_q[6]
                         : d_v0 ? hist_q[9] ^ hist_q[7] : hist_q[10] ^ hist_q[8];
  wire       tap1_next = d_v1 ? hist_q[7] ^ hist_q[5]
                         : d_v0 ? hist_q[8] ^ hist_q[6] : hist_q[9] ^ hist_q[7];
  // The history will hold 11 symbols, or at least 10.
  wire       full11_next = history_q >= (d_v1 ? 4'd9 : d_v0 ? 4'd10 : 4'd11);
  wire       full10_next = history_q >= (d_v1 ? 4'd8 : d_v0 ? 4'd9 : 4'd10);

  always @(posedge clk) begin
    if (!rst_n) begin
      idle0 <= 1'b0;
      idle1 <= 1'b0;
    end else begin
      idle0 <= full11_next && ((levels[1:0] != previous) ^ tap0_next);
      idle1 <= full10_next && ((levels[3:2] != levels[1:0]) ^ tap1_next);
    end
  end

  reg relock_ok;   // HUNT, FALSE, or a damaged DATA frame

  // First symbol. The independent IDLE test works even while the LFSR
  // free-runs; inverting both taps of the received history preserves their
  // XOR. A missing symbol can make both /T/R/ and aligned /I/ undecodable,
  // so a coding error is required before using independent IDLE inside DATA:
  // valid payload alone can satisfy the recurrence for a short run.
  wire scr0   = lfsr_q[10] ^ lfsr_q[8];
  wire irun0  = idle0 && ready_q;
  wire lose0  = d_v0 && locked_q && relock_ok && irun0 && differ_q;
  wire al0    = locked_q && !lose0;
  wire lock0  = !lose0 && (locked_q || (d_v0 && irun0));
  wire [10:0] hist0 = {hist_q[9:0], d_c0};
  wire [10:0] lfsr0 = al0 ? {lfsr_q[9:0], scr0} : ~hist0;

  // Second symbol (a second symbol implies a first). It can lose lock only
  // when the first symbol was already aligned and did not.
  wire scr1   = al0 ? (lfsr_q[9] ^ lfsr_q[7]) : (hist_q[9] ^ hist_q[7]);
  wire diff1  = low_differ_q || (d_c0 == scr0);
  wire [8:0] diff = lfsr_q[8:0] ^ ~hist_q[8:0];
  wire lose1  = d_v1 && locked_q && relock_ok && idle0 && idle1 && near_q
                && diff1 && !(ready_q && differ_q);
  wire al1    = lock0 && !lose1;
  wire lock1  = !lose1 && (lock0 || (idle1 && idle0 && !lose0 && near_q));
  wire [10:0] hist1 = {hist_q[8:0], d_c0, d_c1};
  // If symbol one is aligned, symbol zero could not have lost lock.
  // In those terms its alignment is simply the incoming lock state.
  // Select the two-symbol history or LFSR shift in one mux.
  wire scr1_when_aligned = locked_q ? (lfsr_q[9] ^ lfsr_q[7]) : (hist_q[9] ^ hist_q[7]);
  wire keep_phase = locked_q && !(lose0 || lose1);
  wire [10:0] lfsr1 = {keep_phase ? {lfsr_q[8:0], scr0} : ~hist1[10:1],
                       al1 ? scr1_when_aligned : ~d_c1};

  wire keep0 = idle0 && !lose0;
  wire [4:0] run_inc1 = (run_q >= LOCK_RUN) ? run_q : run_q + 5'd1;
  wire [4:0] run_inc2 = ready_q ? LOCK_RUN : run_q + 5'd2;
  // Whether the descrambler and the history differ after this word.
  wire differ0 = al0 && diff1;
  wire differ1 = al1 && ((diff[8:0] != 0) || (d_c0 == scr0) || (d_c1 == scr1_when_aligned));
  wire low_differ0 = al0 && ((diff[8:0] != 0) || (d_c0 == scr0));
  wire low_differ1 = al1 && ((diff[7:0] != 0) || (d_c0 == scr0) || (d_c1 == scr1_when_aligned));

  always @(posedge clk) begin
    if (!rst_n) begin
      hist_q    <= 11'd0;
      history_q <= 4'd0;
      lfsr_q    <= 11'd0;
      run_q     <= 5'd0;
      near_q    <= 1'b0;
      ready_q   <= 1'b0;
      differ_q  <= 1'b1;
      low_differ_q <= 1'b1;
      locked_q  <= 1'b0;
      a_v0 <= 1'b0; a_v1 <= 1'b0; a_p0 <= 1'b0; a_p1 <= 1'b0;
      a_al0 <= 1'b0; a_al1 <= 1'b0; a_ll0 <= 1'b0; a_ll1 <= 1'b0;
      a_lock <= 1'b0;
      group_ok0 <= 1'b0;
      group_ok1 <= 1'b0;
    end else begin
      if (d_v1) begin
        hist_q    <= hist1;
        history_q <= (history_q >= 9) ? 4'd11 : history_q + 4'd2;
        lfsr_q    <= lfsr1;
        run_q     <= (!idle1 || lose1) ? 5'd0 : keep0 ? run_inc2 : 5'd1;
        near_q    <= idle1 && !lose1 && keep0 && (run_q >= LOCK_RUN - 5'd4);
        ready_q   <= idle1 && !lose1 && keep0 && (run_q >= LOCK_RUN - 5'd3);
        differ_q  <= differ1;
        low_differ_q <= low_differ1;
        locked_q  <= lock1;
      end else if (d_v0) begin
        hist_q    <= hist0;
        history_q <= (history_q >= 11) ? 4'd11 : history_q + 4'd1;
        lfsr_q    <= lfsr0;
        run_q     <= keep0 ? run_inc1 : 5'd0;
        near_q    <= keep0 && (run_q >= LOCK_RUN - 5'd3);
        ready_q   <= keep0 && (run_q >= LOCK_RUN - 5'd2);
        differ_q  <= differ0;
        low_differ_q <= low_differ0;
        locked_q  <= lock0;
      end
      group_ok0 <= d_v0 && !lose0;
      group_ok1 <= d_v1 && !lose0 && !lose1;
      a_v0  <= d_v0;
      a_v1  <= d_v1;
      a_p0  <= d_c0 ^ scr0;
      a_p1  <= d_c1 ^ scr1;
      a_al0 <= al0;
      a_al1 <= al1;
      a_ll0 <= lose0;
      a_ll1 <= lose1;
      a_lock <= d_v1 ? lock1 : d_v0 ? lock0 : locked_q;
    end
  end

  // ---------------------------------------------------------- B: framing
  // The stage is a recurrence: what a word means depends on the state the
  // word before it left, so it cannot be cut into two stages. It is written
  // to be shallow instead. The state and the group position are one-hot; a
  // group that would complete on the first symbol and one that would complete
  // on the second are decoded side by side; and every term is an AND-OR of
  // registers, not a chain of the terms before it (issue #166).
  reg [9:0] window_q;
  reg [3:0] observed_q;  // thermometer count of real bits of /J/ history, to 4
  reg [4:0] index_q;     // one-hot position in the group, meaningful inside one
  reg [4:0] group_q;
  reg [2:0] recent_t_q;
  reg       previous_i_q;

  wire [9:0] w0 = !a_v0 ? window_q : a_al0 ? {window_q[8:0], a_p0} : 10'h3ff;
  wire [9:0] w1 = !a_v1 ? w0 : a_al1 ? {w0[8:0], a_p1} : 10'h3ff;
  wire in_group = ssd_q || data_q;

  // At most one group completes in a word: on the first symbol when four
  // bits are held, on the second when three are. a_ll0 and a_ll1 are only
  // ever set with their symbol present.
  wire comp0 = group_ok0 && index_q[4];
  wire comp1 = group_ok1 && index_q[3];
  wire [4:0] code0 = {group_q[3:0], a_p0};
  wire [4:0] code1 = {group_q[2:0], a_p0, a_p1};
  wire is_i = (comp0 && (code0 == CODE_I)) || (comp1 && (code1 == CODE_I));
  wire is_k = (comp0 && (code0 == CODE_K)) || (comp1 && (code1 == CODE_K));
  wire is_t = (comp0 && (code0 == CODE_T)) || (comp1 && (code1 == CODE_T));
  wire is_r = (comp0 && (code0 == CODE_R)) || (comp1 && (code1 == CODE_R));
  wire [4:0] decoded = ({5{comp0}} & decode_4b5b(code0)) | ({5{comp1}} & decode_4b5b(code1));
  wire at_boundary = comp0 || comp1;
  wire in_data = at_boundary && data_q;
  wire in_ssd  = at_boundary && ssd_q;
  wire complete = at_boundary && in_group;

  // /R/ and /I/ differ, so neither end needs to exclude the other.
  wire end_good = data_q && recent_t_q[0] && is_r;
  wire end_idle = data_q && previous_i_q && is_i;
  wire payload  = in_data && !(recent_t_q[0] && is_r) && !(previous_i_q && is_i);
  wire code_error = payload && (recent_t_q[0] || (!decoded[4] && !is_t));

  // Lock lost on a symbol that the frame or the delimiter still holds. An end
  // on the second symbol cannot coincide with a loss on it.
  wire end_first = data_q && comp0
                   && ((recent_t_q[0] && (code0 == CODE_R)) || (previous_i_q && (code0 == CODE_I)));
  wire abort_frame = in_group && (a_ll0 || (a_ll1 && !end_first));
  wire abort_data  = abort_frame && (data_q || (comp0 && (code0 == CODE_K)));

  // Carrier: a second, non-adjacent zero in ten aligned bits.
  wire det0 = a_v0 && a_al0 && !a_p0 && !(&window_q[8:1]);
  wire det1 = a_v1 && a_al1 && !a_p1 && a_al0 && !(&window_q[7:0]);
  // /J/ = 11000 ending on the symbol that detected carrier.
  wire ssd0 = observed_q[3] && (window_q[3:0] == CODE_J[4:1]) && (a_p0 == CODE_J[0]);
  wire ssd1 = observed_q[2] && (window_q[2:0] == CODE_J[4:2]) && ({a_p0, a_p1} == CODE_J[1:0]);
  wire quiet0 = a_v0 && (!a_al0 || (a_p0 && (&window_q[8:0])));
  wire quiet1 = a_v1 && (!a_al1 || (a_p1 && (!a_al0 || (a_p0 && (&window_q[7:0])))));

  wire enter0 = det0 && ssd0;              // carrier on the first symbol, /J/
  wire enter1 = !det0 && det1 && ssd1;     // on the second
  wire bad0 = det0 && !ssd0 && !quiet1;
  wire bad1 = !det0 && det1 && !ssd1;
  wire stay = in_group && !abort_frame;
  wire ssd_done = ssd_q && !abort_frame && complete;

  wire ssd_next   = (hunt_q && (enter0 || enter1)) || (ssd_q && stay && !complete);
  wire data_next  = (ssd_done && is_k)
                    || (data_q && !abort_frame && !end_good && !end_idle);
  wire false_next = (hunt_q && (bad0 || bad1)) || (false_q && !quiet0 && !quiet1)
                    || (ssd_done && !is_k && !(comp0 && quiet1));
  wire busy_next  = ssd_next || data_next || false_next;

  // Position after the word: restarted by a completed group (one bit held if
  // the second symbol followed it), else advanced by the symbols taken. In
  // HUNT it is set for the group that carrier may open.
  wire restart = hunt_q || complete;
  wire one_over = (hunt_q && enter0 && a_v1) || (in_group && comp0 && a_v1);
  wire [4:0] index_next = restart ? {3'd0, one_over, !one_over}
                        : a_v1 ? {index_q[2:0], index_q[4:3]}
                        : a_v0 ? {index_q[3:0], index_q[4]}
                        : index_q;

  // A good end delimiter starts a fresh carrier observation.
  wire fresh0 = end_good && comp0;
  wire fresh1 = end_good && comp1;
  wire [3:0] seen0 = !a_v0 ? observed_q : a_al0 ? {observed_q[2:0], 1'b1} : 4'd0;
  wire [3:0] seen1 = !a_v1 ? seen0 : a_al1 ? {seen0[2:0], 1'b1} : 4'd0;
  // The second symbol alone, observed afresh after an end on the first.
  wire [3:0] seen_fresh = {3'd0, a_v1 && a_al1};
  wire [9:0] window_fresh = {9'h1ff, !(a_v1 && a_al1) || a_p1};

  always @(posedge clk) begin
    if (!rst_n) begin
      window_q     <= 10'h3ff;
      observed_q   <= 4'd0;
      index_q      <= 5'd1;
      group_q      <= 5'd0;
      recent_t_q   <= 3'd0;
      previous_i_q <= 1'b0;
      damaged_q    <= 1'b0;
      relock_ok    <= 1'b1;
      hunt_q       <= 1'b1;
      ssd_q        <= 1'b0;
      data_n       <= 1'b1;
      false_q      <= 1'b0;
      rx_group_valid <= 1'b0;
      rx_end_skip <= 2'd0;
      rx_nibble   <= 4'd0;
      rx_valid    <= 1'b0;
      rx_eop      <= 1'b0;
      rx_error    <= 1'b0;
      rx_locked   <= 1'b0;
      rx_in_frame <= 1'b0;
      rx_carrier  <= 1'b0;
      rx_false_carrier <= 1'b0;
    end else begin
      window_q   <= fresh1 ? 10'h3ff : fresh0 ? window_fresh : w1;
      observed_q <= fresh1 ? 4'd0 : fresh0 ? seen_fresh : seen1;
      // Outside a group these bits are not read before five new ones.
      if (a_v1) group_q <= {group_q[2:0], a_p0, a_p1};
      else if (a_v0) group_q <= {group_q[3:0], a_p0};
      index_q    <= index_next;
      // Form the lock-recovery permission along with the state it describes.
      // Entering DATA through /K/ clears damage; only continuing DATA can
      // carry damage into the next word.
      relock_ok <= !ssd_next && (!data_next || (data_q && (damaged_q || code_error)));
      hunt_q     <= !busy_next;
      ssd_q      <= ssd_next;
      data_n     <= !data_next;
      false_q    <= false_next;
      // On a completed data group remember its delimiter bits. An SSD
      // completion clears them, and a word without a completion holds them.
      recent_t_q[0] <= (data_q && is_t) || (!complete && recent_t_q[0]);
      previous_i_q <= (data_q && is_i) || (!complete && previous_i_q);
      if (complete)
        recent_t_q[2:1] <= data_q ? recent_t_q[1:0] : 2'b00;
      if (in_ssd) damaged_q <= 1'b0;
      else if (code_error) damaged_q <= 1'b1;
      rx_group_valid <= in_data;
      rx_end_skip[0] <= end_good || (end_idle && (recent_t_q[2] || !recent_t_q[1]));
      rx_end_skip[1] <= end_idle && (recent_t_q[2] || recent_t_q[1]);
      if (payload) rx_nibble <= decoded[3:0];
      rx_valid    <= data_q && decoded[4];  // no data code is /R/ or /I/
      rx_eop      <= end_good;
      rx_error    <= end_idle || code_error || abort_data;
      rx_locked   <= a_lock;
      // Carrier crosses into REF_CLK. Register the decode in the source
      // domain so changing state bits cannot glitch the synchronizer input.
      rx_in_frame <= data_next;
      rx_carrier  <= busy_next;
      rx_false_carrier <= false_next;
    end
  end
endmodule

`default_nettype wire
