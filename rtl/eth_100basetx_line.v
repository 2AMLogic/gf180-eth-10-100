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
    output wire       tx_ready,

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
  assign tx_ready = tx_last_bit && ((tx_state == TX_IDLE) || (tx_state == TX_DATA));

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
    end else begin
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
// clock. The CDR supplies 0, 1 or 2, earliest in levels[1:0]. Two steps
// cannot complete two five-bit groups, so the nibble port stays single-wide.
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

  // Registered state and the working copy advanced by consume().
  reg [1:0] prev_q, prev_level;
  reg [10:0] hist_q, hist, lfsr_q, lfsr;
  reg [3:0] history_q, history;
  reg [4:0] run_q, run, group_q, group_bits;
  reg [9:0] window_q, window;
  reg [2:0] observed_q, observed; // saturates after five real bits of /J/ history
  reg [1:0] state_q, state;
  reg [2:0] recent_t_q, recent_t;
  reg previous_i_q, previous_i;
  reg damaged_q, damaged;
  reg group_valid;
  reg [1:0] end_skip;
  reg [2:0] index_q, bit_index;
  reg [3:0] nibble;
  reg valid, eop, error, locked;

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

  task automatic consume;
    input [1:0] level;
    reg changed, scr, plain, idle_bit, idle_run, lose_lock, aligned;
    begin
      changed = (level != prev_level);
      prev_level = level;
      scr = lfsr[10] ^ lfsr[8];
      plain = changed ^ scr;
      // The independent IDLE test works even while the LFSR free-runs.
      // Inverting both taps of the received history preserves their XOR.
      idle_bit = (history == 11) && (changed ^ hist[10] ^ hist[8]);
      idle_run = idle_bit && (run >= LOCK_RUN - 1'b1);
      // A missing symbol can make both /T/R/ and aligned /I/ undecodable.
      // Require a coding error before using independent IDLE inside DATA:
      // valid payload alone can satisfy the recurrence for a short run.
      lose_lock = locked && ((state == RX_HUNT) || (state == RX_FALSE)
                  || ((state == RX_DATA) && damaged))
                  && idle_run && (lfsr != ~hist);
      aligned = locked && !lose_lock;

      hist = {hist[9:0], changed};
      if (history < 11)
        history = history + 1'b1;
      lfsr = aligned ? {lfsr[9:0], scr} : ~hist;
      if (!idle_bit || lose_lock)
        run = 0;
      else if (run < LOCK_RUN)
        run = run + 1'b1;
      locked = !lose_lock && (locked || idle_run);
      window = aligned ? {window[8:0], plain} : 10'h3ff;
      if (!aligned) observed = 0;
      else if (observed < 5) observed = observed + 1'b1;

      if (lose_lock && (state == RX_DATA)) begin
        // Close the damaged frame even if lock was lost mid-group.
        error = 1'b1;
        state = RX_HUNT;
      end else case (state)
        RX_HUNT: begin
          // Detect the second zero only if another zero is at least two
          // positions back in this ten-bit window. For a valid SSD this
          // occurs on the last bit of /J/ (11000).
          if (aligned && !plain && !(&window[9:2])) begin
            state = ((observed == 5) && (window[4:0] == CODE_J)) ? RX_SSD_K : RX_FALSE;
            bit_index = 0;
          end
        end
        RX_FALSE: begin
          if (!aligned || (window == 10'h3ff))
            state = RX_HUNT;
        end
        default: begin
          group_bits = {group_bits[3:0], plain};
          if (bit_index == 4) begin
            bit_index = 0;
            case (state)
              RX_SSD_K: begin
                state = (group_bits == CODE_K) ? RX_DATA : RX_FALSE;
                recent_t = 0;
                previous_i = 0;
                damaged = 0;
              end
              RX_DATA: begin
                group_valid = 1'b1;
                if (recent_t[0] && (group_bits == CODE_R)) begin
                  eop = 1'b1;
                  end_skip = 1; // /T/ before this /R/
                  window = 10'h3ff; // start a fresh carrier observation
                  observed = 0;
                  state = RX_HUNT;
                end else if (previous_i && (group_bits == CODE_I)) begin
                  // Qualified IDLE. Exclude a trailing broken /T/X/
                  // (including /T/I/) as well as the idle groups.
                  error = 1'b1;
                  end_skip = recent_t[2] ? 3 : (recent_t[1] ? 2 : 1);
                  state = RX_HUNT;
                end else begin
                  {valid, nibble} = decode_4b5b(group_bits);
                  error = recent_t[0] || (!valid && (group_bits != CODE_T));
                  damaged = damaged || error;
                end
                recent_t = {recent_t[1:0], (group_bits == CODE_T)};
                previous_i = (group_bits == CODE_I);
              end
              default: state = RX_HUNT;
            endcase
          end else begin
            bit_index = bit_index + 1'b1;
          end
        end
      endcase
    end
  endtask

  always @(*) begin
    prev_level = prev_q;
    hist = hist_q;
    history = history_q;
    lfsr = lfsr_q;
    run = run_q;
    window = window_q;
    observed = observed_q;
    state = state_q;
    recent_t = recent_t_q;
    previous_i = previous_i_q;
    damaged = damaged_q;
    group_valid = 0;
    end_skip = 0;
    bit_index = index_q;
    group_bits = group_q;
    nibble = rx_nibble;
    locked = rx_locked;
    // Clear pulses once per local clock, including empty words. Preserve
    // an event from the first step when the second starts a new group.
    valid = 1'b0;
    eop = 1'b0;
    error = 1'b0;
    if (count != 0)
      consume(levels[1:0]);
    if (count == 2)
      consume(levels[3:2]);
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      prev_q      <= 2'd0;
      hist_q      <= 11'd0;
      history_q   <= 4'd0;
      lfsr_q      <= 11'd0;
      run_q       <= 5'd0;
      window_q    <= 10'h3ff;
      observed_q  <= 0;
      recent_t_q  <= 0;
      previous_i_q <= 0;
      damaged_q   <= 0;
      rx_group_valid <= 0;
      rx_end_skip <= 0;
      state_q     <= RX_HUNT;
      index_q     <= 3'd0;
      group_q     <= 5'd0;
      rx_nibble   <= 4'd0;
      rx_valid    <= 1'b0;
      rx_eop      <= 1'b0;
      rx_error    <= 1'b0;
      rx_locked   <= 1'b0;
      rx_in_frame <= 1'b0;
      rx_carrier  <= 1'b0;
      rx_false_carrier <= 1'b0;
    end else begin
      prev_q      <= prev_level;
      hist_q      <= hist;
      history_q   <= history;
      lfsr_q      <= lfsr;
      run_q       <= run;
      window_q    <= window;
      observed_q  <= observed;
      recent_t_q  <= recent_t;
      previous_i_q <= previous_i;
      damaged_q   <= damaged;
      rx_group_valid <= group_valid;
      rx_end_skip <= end_skip;
      state_q     <= state;
      index_q     <= bit_index;
      group_q     <= group_bits;
      rx_nibble   <= nibble;
      rx_valid    <= valid;
      rx_eop      <= eop;
      rx_error    <= error;
      rx_locked   <= locked;
      // Carrier crosses into REF_CLK. Register the decode in the source
      // domain so changing state bits cannot glitch the synchronizer input.
      rx_in_frame <= (state == RX_DATA);
      rx_carrier  <= (state != RX_HUNT);
      rx_false_carrier <= (state == RX_FALSE);
    end
  end
endmodule

`default_nettype wire
