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

  localparam [1:0] RX_HUNT  = 2'd0;
  localparam [1:0] RX_SSD_K = 2'd1;
  localparam [1:0] RX_DATA  = 2'd2;
  localparam [1:0] RX_FALSE = 2'd3;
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

  function [2:0] observe; // saturates after five real bits of /J/ history
    input [2:0] seen;
    input       valid;
    input       aligned;
    begin
      observe = !valid ? seen : !aligned ? 3'd0 : (seen < 3'd5) ? seen + 3'd1 : seen;
    end
  endfunction

  // ------------------------------------------------------- D: MLT-3 decode
  reg [1:0] prev_q;
  reg       d_v0, d_v1, d_c0, d_c1; // symbol present, level changed

  always @(posedge clk) begin
    if (!rst_n) begin
      prev_q <= 2'd0;
      d_v0 <= 1'b0;
      d_v1 <= 1'b0;
      d_c0 <= 1'b0;
      d_c1 <= 1'b0;
    end else begin
      d_v0 <= (count != 0);
      d_v1 <= (count == 2);
      d_c0 <= (levels[1:0] != prev_q);
      d_c1 <= (levels[3:2] != levels[1:0]);
      if (count == 2) prev_q <= levels[3:2];
      else if (count != 0) prev_q <= levels[1:0];
    end
  end

  // ------------------------------------------------------ A: descrambler
  reg [10:0] hist_q, lfsr_q;
  reg [3:0]  history_q;
  reg [4:0]  run_q;
  reg        locked_q;
  reg        a_v0, a_v1, a_p0, a_p1, a_al0, a_al1, a_ll0, a_ll1;
  reg        a_lock;    // lock state after the word
  reg [1:0]  state_q;   // stage B's framing state, read back here
  reg        damaged_q;

  // Flags of run_q and of lfsr_q against hist_q, held as registers so the
  // relock terms are flat AND terms.
  reg        near_q;    // run_q >= LOCK_RUN - 2
  reg        ready_q;   // run_q >= LOCK_RUN - 1
  reg        differ_q;  // lfsr_q != ~hist_q
  wire relock_ok = (state_q == RX_HUNT) || (state_q == RX_FALSE)
                   || ((state_q == RX_DATA) && damaged_q);

  // First symbol. The independent IDLE test works even while the LFSR
  // free-runs; inverting both taps of the received history preserves their
  // XOR. A missing symbol can make both /T/R/ and aligned /I/ undecodable,
  // so a coding error is required before using independent IDLE inside DATA:
  // valid payload alone can satisfy the recurrence for a short run.
  wire scr0   = lfsr_q[10] ^ lfsr_q[8];
  wire idle0  = (history_q == 11) && (d_c0 ^ hist_q[10] ^ hist_q[8]);
  wire irun0  = idle0 && ready_q;
  wire lose0  = d_v0 && locked_q && relock_ok && irun0 && differ_q;
  wire al0    = locked_q && !lose0;
  wire lock0  = !lose0 && (locked_q || (d_v0 && irun0));
  wire [10:0] hist0 = {hist_q[9:0], d_c0};
  wire [10:0] lfsr0 = al0 ? {lfsr_q[9:0], scr0} : ~hist0;

  // Second symbol (a second symbol implies a first). It can lose lock only
  // when the first symbol was already aligned and did not.
  wire scr1   = al0 ? (lfsr_q[9] ^ lfsr_q[7]) : (hist_q[9] ^ hist_q[7]);
  wire full1  = (history_q >= 10);
  wire idle1  = full1 && (d_c1 ^ hist_q[9] ^ hist_q[7]);
  wire [9:0] diff = lfsr_q[9:0] ^ ~hist_q[9:0];
  wire diff1  = (diff != 0) || (d_c0 == scr0);
  wire lose1  = d_v1 && locked_q && relock_ok && idle0 && idle1 && near_q
                && diff1 && !(ready_q && differ_q);
  wire al1    = lock0 && !lose1;
  wire lock1  = !lose1 && (lock0 || (idle1 && idle0 && !lose0 && near_q));
  wire [10:0] hist1 = {hist_q[8:0], d_c0, d_c1};
  wire [10:0] lfsr1 = al1 ? {lfsr0[9:0], scr1} : ~hist1;

  wire keep0 = idle0 && !lose0;
  wire [4:0] run_inc1 = (run_q >= LOCK_RUN) ? run_q : run_q + 5'd1;
  wire [4:0] run_inc2 = ready_q ? LOCK_RUN : run_q + 5'd2;
  // Whether the descrambler and the history differ after this word.
  wire differ0 = al0 && ((diff != 0) || (d_c0 == scr0));
  wire differ1 = al1 && ((diff[8:0] != 0) || (d_c0 == scr0) || (d_c1 == scr1));

  always @(posedge clk) begin
    if (!rst_n) begin
      hist_q    <= 11'd0;
      history_q <= 4'd0;
      lfsr_q    <= 11'd0;
      run_q     <= 5'd0;
      near_q    <= 1'b0;
      ready_q   <= 1'b0;
      differ_q  <= 1'b1;
      locked_q  <= 1'b0;
      a_v0 <= 1'b0; a_v1 <= 1'b0; a_p0 <= 1'b0; a_p1 <= 1'b0;
      a_al0 <= 1'b0; a_al1 <= 1'b0; a_ll0 <= 1'b0; a_ll1 <= 1'b0;
      a_lock <= 1'b0;
    end else begin
      if (d_v1) begin
        hist_q    <= hist1;
        history_q <= (history_q >= 9) ? 4'd11 : history_q + 4'd2;
        lfsr_q    <= lfsr1;
        run_q     <= (!idle1 || lose1) ? 5'd0 : keep0 ? run_inc2 : 5'd1;
        near_q    <= idle1 && !lose1 && keep0 && (run_q >= LOCK_RUN - 5'd4);
        ready_q   <= idle1 && !lose1 && keep0 && (run_q >= LOCK_RUN - 5'd3);
        differ_q  <= differ1;
        locked_q  <= lock1;
      end else if (d_v0) begin
        hist_q    <= hist0;
        history_q <= (history_q >= 11) ? 4'd11 : history_q + 4'd1;
        lfsr_q    <= lfsr0;
        run_q     <= keep0 ? run_inc1 : 5'd0;
        near_q    <= keep0 && (run_q >= LOCK_RUN - 5'd3);
        ready_q   <= keep0 && (run_q >= LOCK_RUN - 5'd2);
        differ_q  <= differ0;
        locked_q  <= lock0;
      end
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
  reg [9:0] window_q;
  reg [2:0] observed_q, index_q;
  reg [4:0] group_q;
  reg [2:0] recent_t_q;
  reg       previous_i_q;

  wire [9:0] w0 = !a_v0 ? window_q : a_al0 ? {window_q[8:0], a_p0} : 10'h3ff;
  wire [9:0] w1 = !a_v1 ? w0 : a_al1 ? {w0[8:0], a_p1} : 10'h3ff;
  wire in_group = (state_q == RX_SSD_K) || (state_q == RX_DATA);

  // At most one group completes in a word: on the first symbol when four
  // bits are held, on the second when three are.
  wire comp0 = a_v0 && in_group && (index_q == 3'd4) && !a_ll0;
  wire comp1 = a_v1 && in_group && (index_q == 3'd3) && !a_ll0 && !a_ll1;
  wire [4:0] code = (index_q == 3'd4) ? {group_q[3:0], a_p0} : {group_q[2:0], a_p0, a_p1};
  wire complete = comp0 || comp1;
  wire in_data = complete && (state_q == RX_DATA);
  wire in_ssd  = complete && (state_q == RX_SSD_K);

  wire end_good = in_data && recent_t_q[0] && (code == CODE_R);
  wire end_idle = in_data && !end_good && previous_i_q && (code == CODE_I);
  wire payload  = in_data && !end_good && !end_idle;
  wire [4:0] decoded = decode_4b5b(code);
  wire code_error = payload && (recent_t_q[0] || (!decoded[4] && (code != CODE_T)));

  // Lock lost on a symbol that the frame or the delimiter still holds.
  wire abort_frame = in_group && ((a_v0 && a_ll0) || (a_v1 && a_ll1 && !end_good && !end_idle));
  wire abort_data  = abort_frame && ((state_q == RX_DATA) || (comp0 && (code == CODE_K)));

  // Carrier: a second, non-adjacent zero in ten aligned bits.
  wire det0 = a_v0 && a_al0 && !a_p0 && !(&w0[9:2]);
  wire det1 = a_v1 && a_al1 && !a_p1 && !(&w1[9:2]);
  wire ssd0 = (observed_q >= 3'd4) && (w0[4:0] == CODE_J);
  wire ssd1 = (observe(observed_q, a_v0, a_al0) >= 3'd4) && (w1[4:0] == CODE_J);
  wire quiet0 = a_v0 && (!a_al0 || (w0 == 10'h3ff));
  wire quiet1 = a_v1 && (!a_al1 || (w1 == 10'h3ff));

  reg [1:0] state_next;
  reg [2:0] index_next;
  always @(*) begin
    state_next = state_q;
    index_next = index_q;
    case (state_q)
      RX_HUNT: begin
        if (det0) begin
          state_next = ssd0 ? RX_SSD_K : RX_FALSE;
          index_next = {2'd0, ssd0 && a_v1};
          if (!ssd0 && quiet1) state_next = RX_HUNT;
        end else if (det1) begin
          state_next = ssd1 ? RX_SSD_K : RX_FALSE;
          index_next = 3'd0;
        end
      end
      RX_FALSE: begin
        if (quiet0 || quiet1) state_next = RX_HUNT;
      end
      default: begin
        if (abort_frame) begin
          state_next = RX_HUNT;
        end else if (complete) begin
          index_next = {2'd0, comp0 && a_v1};
          if (in_ssd) state_next = (code == CODE_K) ? RX_DATA : RX_FALSE;
          if (in_ssd && (code != CODE_K) && comp0 && quiet1) state_next = RX_HUNT;
          if (end_good || end_idle) state_next = RX_HUNT;
        end else if (a_v1) begin
          index_next = index_q + 3'd2;
        end else if (a_v0) begin
          index_next = index_q + 3'd1;
        end
      end
    endcase
  end

  // A good end delimiter starts a fresh carrier observation.
  wire fresh0 = end_good && comp0;
  wire fresh1 = end_good && comp1;
  wire [2:0] seen0 = fresh0 ? 3'd0 : observe(observed_q, a_v0, a_al0);

  always @(posedge clk) begin
    if (!rst_n) begin
      window_q     <= 10'h3ff;
      observed_q   <= 3'd0;
      index_q      <= 3'd0;
      group_q      <= 5'd0;
      recent_t_q   <= 3'd0;
      previous_i_q <= 1'b0;
      damaged_q    <= 1'b0;
      state_q      <= RX_HUNT;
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
      window_q   <= fresh1 ? 10'h3ff : !fresh0 ? w1
                    : !a_v1 ? 10'h3ff : a_al1 ? {9'h1ff, a_p1} : 10'h3ff;
      observed_q <= fresh1 ? 3'd0 : observe(seen0, a_v1, a_al1);
      // Outside a group these bits are not read before five new ones.
      if (a_v1) group_q <= {group_q[2:0], a_p0, a_p1};
      else if (a_v0) group_q <= {group_q[3:0], a_p0};
      index_q    <= index_next;
      state_q    <= state_next;
      if (in_ssd) begin
        recent_t_q   <= 3'd0;
        previous_i_q <= 1'b0;
        damaged_q    <= 1'b0;
      end else if (in_data) begin
        recent_t_q   <= {recent_t_q[1:0], (code == CODE_T)};
        previous_i_q <= (code == CODE_I);
        damaged_q    <= damaged_q || code_error;
      end
      rx_group_valid <= in_data;
      rx_end_skip <= end_good ? 2'd1
                     : !end_idle ? 2'd0
                     : recent_t_q[2] ? 2'd3 : recent_t_q[1] ? 2'd2 : 2'd1;
      if (payload) rx_nibble <= decoded[3:0];
      rx_valid    <= payload && decoded[4];
      rx_eop      <= end_good;
      rx_error    <= end_idle || code_error || abort_data;
      rx_locked   <= a_lock;
      // Carrier crosses into REF_CLK. Register the decode in the source
      // domain so changing state bits cannot glitch the synchronizer input.
      rx_in_frame <= (state_next == RX_DATA);
      rx_carrier  <= (state_next != RX_HUNT);
      rx_false_carrier <= (state_next == RX_FALSE);
    end
  end
endmodule

`default_nettype wire
