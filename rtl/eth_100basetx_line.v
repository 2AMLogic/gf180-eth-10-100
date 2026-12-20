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
//           While hunting for /J/ /K/, a fresh run of scrambled IDLE in a
//           different scrambler phase drops rx_locked and restarts acquisition.
//           /T/ ends a frame (rx_eop pulse) and /R/ must follow it. Other
//           unexpected groups pulse rx_error and return RX to the hunt.
//           rx_valid pulses for a data group's fifth bit inside a frame.
//
// The port list is provisional until the spec is ratified (issue #1). The
// RMII/MII interface, the 10BASE-T and auto-negotiation modes, the CDR, the
// elasticity buffer, timing closure and the digital-to-analog pin contract
// (spec section 5) are not modelled here.

`default_nettype none

module eth_100basetx_line (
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

    // RX nibble stream out. rx_valid marks a data nibble, rx_eop a /T/, and
    // rx_error a code group that is neither data nor the delimiter due.
    output reg  [3:0] rx_nibble,
    output reg        rx_valid,
    output reg        rx_eop,
    output reg        rx_error,
    output reg        rx_locked,
    output reg        rx_in_frame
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

  localparam [2:0] RX_HUNT = 3'd0;   // waiting for /J/ /K/ on a locked descrambler
  localparam [2:0] RX_DATA = 3'd1;   // inside a frame's data code groups
  localparam [2:0] RX_ESD  = 3'd2;   // /T/ seen, /R/ due

  // /J/ then /K/ in wire order, with the newest bit in bit 0.
  localparam [9:0] SSD_PATTERN = {CODE_J, CODE_K};
  // Consecutive bits descrambling to 1 that declare lock.
  localparam [4:0] LOCK_RUN = 5'd22;

  wire [1:0] rx_level = loopback_en ? tx_level : rx_level_in;

  // MLT-3 and NRZI decode: a level change is a 1, a held level a 0.
  reg  [1:0]  rx_prev_level;
  wire        rx_bit = (rx_level != rx_prev_level);

  // The last 11 scrambled bits, bit 0 the newest, and how many have arrived.
  reg  [10:0] rx_hist;
  reg  [3:0]  rx_hist_cnt;
  wire        rx_hist_vouched = (rx_hist_cnt == 4'd11);
  wire [10:0] rx_hist_next = {rx_hist[9:0], rx_bit};

  reg  [10:0] rx_lfsr;
  wire        rx_scr_out     = rx_lfsr[10] ^ rx_lfsr[8];
  wire        rx_descrambled = rx_bit ^ rx_scr_out;
  // A separate IDLE test uses the received history even while the LFSR
  // free-runs. Inverting both taps leaves their XOR unchanged.
  wire        rx_idle_bit = rx_hist_vouched && (rx_bit ^ rx_hist[10] ^ rx_hist[8]);
  reg  [4:0]  rx_run;
  wire        rx_idle_run = rx_idle_bit && (rx_run >= LOCK_RUN - 5'd1);

  reg  [9:0]  rx_ssd_win;
  wire [9:0]  rx_ssd_now = {rx_ssd_win[8:0], rx_descrambled};

  reg  [2:0]  rx_state;
  // A run found while hunting can disprove a lock acquired during payload.
  // Leave the running phase alone while receiving an aligned frame.
  wire        rx_lose_lock = rx_locked && (rx_state == RX_HUNT) &&
                             rx_idle_run && (rx_lfsr != ~rx_hist);
  reg  [2:0]  rx_bit_cnt;
  reg  [4:0]  rx_group;      // the group bits received so far, newest in bit 0
  wire        rx_group_end = (rx_bit_cnt == 3'd4);
  wire [4:0]  rx_code = {rx_group[3:0], rx_descrambled};

  reg [3:0] rx_decoded;
  reg       rx_is_data;
  reg       rx_is_t;
  reg       rx_is_r;
  always @(*) begin
    rx_decoded = 4'h0;
    rx_is_data = 1'b0;
    rx_is_t    = 1'b0;
    rx_is_r    = 1'b0;
    case (rx_code)
      5'b11110: begin rx_decoded = 4'h0; rx_is_data = 1'b1; end
      5'b01001: begin rx_decoded = 4'h1; rx_is_data = 1'b1; end
      5'b10100: begin rx_decoded = 4'h2; rx_is_data = 1'b1; end
      5'b10101: begin rx_decoded = 4'h3; rx_is_data = 1'b1; end
      5'b01010: begin rx_decoded = 4'h4; rx_is_data = 1'b1; end
      5'b01011: begin rx_decoded = 4'h5; rx_is_data = 1'b1; end
      5'b01110: begin rx_decoded = 4'h6; rx_is_data = 1'b1; end
      5'b01111: begin rx_decoded = 4'h7; rx_is_data = 1'b1; end
      5'b10010: begin rx_decoded = 4'h8; rx_is_data = 1'b1; end
      5'b10011: begin rx_decoded = 4'h9; rx_is_data = 1'b1; end
      5'b10110: begin rx_decoded = 4'hA; rx_is_data = 1'b1; end
      5'b10111: begin rx_decoded = 4'hB; rx_is_data = 1'b1; end
      5'b11010: begin rx_decoded = 4'hC; rx_is_data = 1'b1; end
      5'b11011: begin rx_decoded = 4'hD; rx_is_data = 1'b1; end
      5'b11100: begin rx_decoded = 4'hE; rx_is_data = 1'b1; end
      5'b11101: begin rx_decoded = 4'hF; rx_is_data = 1'b1; end
      CODE_T:   rx_is_t = 1'b1;
      CODE_R:   rx_is_r = 1'b1;
      default:  ;
    endcase
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      rx_prev_level <= 2'b00;
      rx_hist       <= 11'd0;
      rx_hist_cnt   <= 4'd0;
      rx_lfsr       <= 11'd0;
      rx_run        <= 5'd0;
      rx_locked     <= 1'b0;
      rx_ssd_win    <= 10'd0;
      rx_state      <= RX_HUNT;
      rx_bit_cnt    <= 3'd0;
      rx_group      <= 5'd0;
      rx_nibble     <= 4'h0;
      rx_valid      <= 1'b0;
      rx_eop        <= 1'b0;
      rx_error      <= 1'b0;
      rx_in_frame   <= 1'b0;
    end else begin
      rx_prev_level <= rx_level;
      rx_hist       <= rx_hist_next;
      rx_ssd_win    <= (rx_locked && !rx_lose_lock) ? rx_ssd_now : 10'd0;
      if (!rx_hist_vouched) begin
        rx_hist_cnt <= rx_hist_cnt + 4'd1;
      end

      rx_lfsr <= (rx_locked && !rx_lose_lock) ? {rx_lfsr[9:0], rx_scr_out} : ~rx_hist_next;
      if (!rx_idle_bit || rx_lose_lock) begin
        rx_run <= 5'd0;
      end else if (rx_run < LOCK_RUN) begin
        rx_run <= rx_run + 5'd1;
      end
      if (rx_lose_lock) begin
        rx_locked <= 1'b0;
      end else if (rx_idle_run) begin
        rx_locked <= 1'b1;
      end

      // Code-group alignment and 4B/5B decode.
      rx_valid <= 1'b0;
      rx_eop   <= 1'b0;
      rx_error <= 1'b0;
      case (rx_state)
        RX_HUNT: begin
          rx_in_frame <= 1'b0;
          if (rx_locked && !rx_lose_lock && (rx_ssd_now == SSD_PATTERN)) begin
            rx_state    <= RX_DATA;
            rx_bit_cnt  <= 3'd0;
            rx_group    <= 5'd0;
            rx_in_frame <= 1'b1;
          end
        end
        RX_DATA, RX_ESD: begin
          rx_group <= rx_code;
          if (rx_group_end) begin
            rx_bit_cnt <= 3'd0;
            rx_nibble  <= (rx_state == RX_DATA) ? rx_decoded : 4'h0;
            if (rx_state == RX_DATA) begin
              if (rx_is_data) begin
                rx_valid <= 1'b1;
              end else if (rx_is_t) begin
                rx_eop   <= 1'b1;
                rx_state <= RX_ESD;
              end else begin
                rx_error    <= 1'b1;
                rx_state    <= RX_HUNT;
                rx_in_frame <= 1'b0;
              end
            end else begin
              if (!rx_is_r) begin
                rx_error <= 1'b1;
              end
              rx_state    <= RX_HUNT;
              rx_in_frame <= 1'b0;
            end
          end else begin
            rx_bit_cnt <= rx_bit_cnt + 3'd1;
          end
        end
        default: begin
          rx_state    <= RX_HUNT;
          rx_in_frame <= 1'b0;
        end
      endcase
    end
  end

endmodule

`default_nettype wire
