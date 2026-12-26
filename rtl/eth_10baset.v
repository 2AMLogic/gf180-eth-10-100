// eth_10baset.v -- 10BASE-T digital line side: Manchester coding, link
// integrity and jabber (IEEE 802.3 Clause 14).
//
// The 10 Mb/s line-side slice for proposed spec row 22 and section 6.4:
//
//   tx_bit, tx_valid --> preamble + SFD --> Manchester --> tx_level, tx_en --> line driver
//   rx_in (two-level, oversampled) --> Manchester decode --> rx_bit, rx_valid, rx_eop, rx_error
//   rx_in --> link pulse detector --> link_up
//   tx_valid --> jabber timers --> jabber
//
// The digital harness verifies it against verification/eth_10baset_model.py,
// a golden model that shares no structure with this file
// (verification/test_10baset.py, run by verification/run_cocotb.py or `klt
// functional-verification verification/request-10baset.json`). No spec row
// is claimed as met by it.
//
// Clocking. A 10 Mb/s Manchester half bit is 50 ns, which is 2.5 periods of
// the spec's 50 MHz REF_CLK (row 8): no division of that clock gives equal
// half bits, so this block takes its own clock, `clk`, whose period
// `CLK_PERIOD_NS` divides 50 ns (10 ns, 100 MHz, by default: HALF_BIT_CYCLES
// is 5). The transmit grid and the receive oversampling both come from it:
// every half bit is HALF_BIT_CYCLES cycles and the receiver samples the
// line twice per bit, 20 ns after the transitions it locks to. Generating
// this clock is out of scope here. The cell grid starts at reset release:
// bit cells occupy cycles 2*HALF_BIT_CYCLES*m onwards, and tx_valid and
// tx_bit are sampled at the edges that start a cell. A synchronous
// reset, active low, clears everything on the rising edge of clk (note
// that eth_mdio.v resets asynchronously; reconciling the two is for the
// integration that joins them).
//
// Transmit. A frame is a run of bits offered with tx_valid; each is sent
// as Manchester in IEEE 802.3 order, the complement of the bit in the
// first half of its cell and the bit in the second: a 1 is low then high,
// a 0 high then low (Microchip AN2371 section 2.2, "IEEE 802.3
// Convention"; the standard's own text was not read). The block adds the
// preamble and the start frame delimiter itself: 62 bits alternating
// from 1 (seven bytes of 0x55 and the first six bits of 0xD5, least
// significant bit first as Ethernet sends them) then 1, 1. The first
// preamble bit is a 1, so from the idle level the line first moves at
// the middle of that cell. When tx_valid is low at a cell start the frame
// ends with the start-of-idle: EOP_HIGH_NS of high (250 ns: five half
// bits, the DP83848C end-of-packet high time) and then the idle level, 0.
// tx_en is 1 while a frame or a link pulse is on the line. While idle a
// normal link pulse -- tx_level 1 for NLP_WIDTH_NS -- is sent every
// NLP_PERIOD_NS, counted from the cell in which the transmitter went idle;
// none is sent during a frame or a jabber cut-off. A frame offered during
// a link pulse starts at the next cell.
//
// Jabber (DP83848C SNLS266E section 6.5.1.3.6, marked confirm in the
// model's docstring). A frame whose preamble and data run for
// JABBER_CUTOFF_NS is cut off: the line returns to idle and `jabber` is
// held at 1 while tx_valid stays asserted and for JABBER_RELEASE_NS after
// the last cycle that asserted it; asserting tx_valid again restarts that
// release time and the frame is not sent. `jabber` is a level for the whole
// cut-off and release interval, as the jabber_detect input of eth_mdio.v
// wants (it samples on MDC, which may be slow or stopped).
//
// Receive. rx_in is the squelched two-level line, synchronized through two
// stages. Any transition while hunting starts a preamble and is taken as
// the mid-bit transition of the first cell, the level before it being that
// cell's first half: the first preamble bit is a 1, low then high, so from
// an idle line that is where a frame first moves and the first cell reads
// as the 1 the preamble starts with. Thereafter a transition within two
// cycles of the expected mid-bit position or the expected cell boundary
// re-aligns the grid, and any other is a code violation. Each cell is
// sampled in its two halves: (0,1) is a 1, (1,0) a 0, (1,1) is the
// start-of-idle that ends a frame and (0,0) a violation.
// The preamble must alternate from 1 for at least MIN_PREAMBLE_BITS bits
// and the first 1 that follows a 1 is the SFD; the cells after it are the
// frame's bits, rx_bit with a one-cycle rx_valid each. A frame ends with
// a one-cycle rx_eop at the start-of-idle, or with rx_error and no eop on a
// violation, and the hunt resumes. rx_carrier is 1 from the preamble bit
// MIN_PREAMBLE_BITS to the end of the frame. Link pulses and noise raise
// no error: a preamble that fails returns silently to the hunt.
//
// Link integrity. An isolated high of NLP_DETECT_MIN_NS to
// NLP_DETECT_MAX_NS, followed by NLP_QUIET_NS without a transition, is a
// link pulse (a preamble's 100 ns high is followed by another transition
// within 100 ns; the 250 ns start-of-idle is too long). link_up is set by
// LINK_PULSES_TO_UP consecutive link pulses or by the SFD of a frame, and
// is cleared LINK_FAIL_NS after the last link pulse or the end of the last
// frame's carrier, when the pulse count restarts. The level is meant for
// the link_up input of eth_mdio.v and the 10BASE-T link-ready status of
// the auto-negotiation block. Fast link pulses (Clause 28) are not told
// apart from link pulses here: that is the auto-negotiation block's.
//
// The port list and the timers are provisional until the spec is ratified
// (issue #1). The MAC interface (the preamble handling and the bit order
// are a bit-stream contract, not RMII or MII), the squelch comparator, the
// polarity correction, the line driver, full-duplex carrier and collision
// behaviour and the Clause 28 timers are not modelled here.

`default_nettype none

module eth_10baset #(
    // Timers in nanoseconds; CLK_PERIOD_NS turns them into counts. The
    // clock period must divide 50 ns and be at most 10 ns (at least five
    // cycles per half bit for the receive sampler), the link pulse width
    // must be a multiple of the clock period and at most one bit time,
    // and the link pulse period and the end-of-packet high time must be
    // multiples of 100 ns and 50 ns.
    parameter integer CLK_PERIOD_NS     = 10,
    parameter integer NLP_WIDTH_NS      = 100,        // spec 6.4, DP83848C T2.21.1
    parameter integer NLP_PERIOD_NS     = 16_000_000, // spec 6.4, DP83848C T2.21.2
    parameter integer LINK_FAIL_NS      = 64_000_000, // inside the spec 6.4 window
    parameter integer JABBER_CUTOFF_NS  = 85_000_000, // DP83848C T2.20.1, confirm
    parameter integer JABBER_RELEASE_NS = 500_000_000,// DP83848C T2.20.2, confirm
    parameter integer EOP_HIGH_NS       = 250,        // DP83848C T2.16.1, confirm
    parameter integer NLP_DETECT_MIN_NS = 50,         // confirm
    parameter integer NLP_DETECT_MAX_NS = 200,        // confirm
    parameter integer NLP_QUIET_NS      = 2000,       // confirm
    parameter integer LINK_PULSES_TO_UP = 7,          // DP83848C section 6.3.3, confirm
    parameter integer MIN_PREAMBLE_BITS = 56          // confirm
) (
    input  wire clk,
    input  wire rst_n,

    // The MAC's bit stream, synchronous to clk: a frame is a run of bits
    // offered with tx_valid at the edges that start a cell.
    input  wire tx_bit,
    input  wire tx_valid,
    // The line side: a two-level symbol and the driver's enable.
    output reg  tx_level,
    output reg  tx_en,

    // The receive line, oversampled: the squelched two-level input.
    input  wire rx_in,
    // The frame's bits after the SFD. rx_valid marks a bit, rx_eop the
    // start-of-idle, rx_error a code violation (the frame is abandoned).
    output reg  rx_bit,
    output reg  rx_valid,
    output reg  rx_eop,
    output reg  rx_error,
    output reg  rx_carrier,

    // Link integrity and jabber, levels synchronous to clk.
    output reg  link_up,
    output reg  jabber
);

  localparam integer HALF_BIT_NS       = 50;
  localparam integer HALF_BIT_CYCLES   = HALF_BIT_NS / CLK_PERIOD_NS;
  localparam integer BIT_CYCLES        = 2 * HALF_BIT_CYCLES;
  localparam integer NLP_WIDTH_CYCLES  = NLP_WIDTH_NS / CLK_PERIOD_NS;
  localparam integer NLP_PERIOD_CELLS  = NLP_PERIOD_NS / (2 * HALF_BIT_NS);
  localparam integer LINK_FAIL_CYCLES  = LINK_FAIL_NS / CLK_PERIOD_NS;
  localparam integer JABBER_CUTOFF_CYCLES   = JABBER_CUTOFF_NS / CLK_PERIOD_NS;
  localparam integer JABBER_RELEASE_CYCLES = JABBER_RELEASE_NS / CLK_PERIOD_NS;
  localparam integer EOP_HIGH_HALFBITS = EOP_HIGH_NS / HALF_BIT_NS;
  localparam integer EOP_HIGH_CELLS    = (EOP_HIGH_HALFBITS + 1) / 2;
  localparam integer NLP_DETECT_MIN_CYCLES = NLP_DETECT_MIN_NS / CLK_PERIOD_NS;
  localparam integer NLP_DETECT_MAX_CYCLES = NLP_DETECT_MAX_NS / CLK_PERIOD_NS;
  localparam integer NLP_QUIET_CYCLES  = NLP_QUIET_NS / CLK_PERIOD_NS;

  // ---------------------------------------------------------------- TX

  localparam [2:0] TX_IDLE     = 3'd0;  // sending idle, link pulses on schedule
  localparam [2:0] TX_NLP      = 3'd1;  // the cell of a link pulse
  localparam [2:0] TX_PREAMBLE = 3'd2;  // preamble and SFD cells
  localparam [2:0] TX_DATA     = 3'd3;  // a cell per bit offered with tx_valid
  localparam [2:0] TX_EOL      = 3'd4;  // the start-of-idle high
  localparam [2:0] TX_JABBER   = 3'd5;  // cut off, waiting for the release time

  reg [2:0]                   tx_state;
  reg [$clog2(BIT_CYCLES)-1:0] tx_ph;        // 0..BIT_CYCLES-1 within the cell; 0 is its first cycle
  reg [5:0]                   tx_idx;       // the preamble/SFD bit of the cell under way, 0..63
  reg                         tx_cell_bit;  // the bit of the cell under way: its second half (the first is the complement)
  reg [$clog2(NLP_PERIOD_CELLS)-1:0] idle_cells;   // idle cells since the link pulse schedule restarted
  reg [$clog2(JABBER_CUTOFF_CYCLES)-1:0] jab_cnt;  // cycles of preamble and data in the frame under way
  reg [$clog2(JABBER_RELEASE_CYCLES)-1:0] rel_cnt; // cycles of tx_valid low since the cut-off or the last request
  reg [1:0]                   eol_cell;     // the start-of-idle cell under way
  reg                         tx_running;    // set at the first edge after the reset, which starts cell 0

  // The edge that ends the cell, and the one that ends its first half.
  wire tx_cell_end = (tx_ph == BIT_CYCLES - 1);
  wire tx_half_end = (tx_ph == HALF_BIT_CYCLES - 1);
  wire [5:0] tx_idx_next = tx_idx + 6'd1;
  // Preamble bit: 1 on even indices, then the SFD's two ones.
  wire tx_cell_bit_next = ~tx_idx_next[0] | (tx_idx_next[5:1] == 5'd31);

  wire tx_in_frame = (tx_state == TX_PREAMBLE) || (tx_state == TX_DATA);
  wire tx_cutoff   = tx_in_frame && (jab_cnt == JABBER_CUTOFF_CYCLES - 1);

  // The start-of-idle's half bits, counted from its first: high while fewer than EOP_HIGH_HALFBITS.
  wire [3:0] tx_eol_half_now   = {eol_cell, (tx_ph >= HALF_BIT_CYCLES)};
  wire [3:0] tx_eol_half_next  = tx_eol_half_now + 4'd1;
  wire       tx_eol_level_next = (tx_eol_half_next < EOP_HIGH_HALFBITS);

  always @(posedge clk) begin
    if (!rst_n) begin
      tx_state    <= TX_IDLE;
      tx_ph       <= BIT_CYCLES - 1;   // the first cycle after reset starts a cell
      tx_idx      <= 6'd0;
      tx_cell_bit <= 1'b0;
      idle_cells  <= 0;
      jab_cnt     <= 0;
      rel_cnt     <= 0;
      eol_cell    <= 2'd0;
      tx_running  <= 1'b0;
      tx_level    <= 1'b0;
      tx_en       <= 1'b0;
      jabber      <= 1'b0;
    end else begin
      tx_running <= 1'b1;
      if (tx_cell_end) begin
        tx_ph <= 0;
      end else begin
        tx_ph <= tx_ph + 1'b1;
      end

      // Second halves: the cell's bit; the first half was its complement.
      if (tx_in_frame && tx_half_end) begin
        tx_level <= tx_cell_bit;
      end

      case (tx_state)
        TX_IDLE, TX_NLP: begin
          // Idle cells count towards the next link pulse whether they carry one
          // or not; the edge that starts cell 0 after a reset ends no cell.
          if (tx_cell_end) begin
            if (!tx_running || (idle_cells == NLP_PERIOD_CELLS - 1)) begin
              idle_cells <= 0;
            end else begin
              idle_cells <= idle_cells + 1'b1;
            end
            tx_level <= 1'b0;
            tx_en    <= 1'b0;
            tx_state <= TX_IDLE;
            if (tx_valid) begin
              tx_state    <= TX_PREAMBLE;
              tx_idx      <= 6'd0;
              tx_cell_bit <= 1'b1;
              tx_level    <= 1'b0;   // a 1 is low then high: the line stays at the idle level for its first half
              tx_en       <= 1'b1;
              jab_cnt     <= 0;
            end else if (tx_running && (tx_state == TX_IDLE) && (idle_cells == NLP_PERIOD_CELLS - 1)) begin
              tx_state <= TX_NLP;
              tx_level <= 1'b1;
              tx_en    <= 1'b1;
            end
          end else if ((tx_state == TX_NLP) && (tx_ph == NLP_WIDTH_CYCLES - 1)) begin
            tx_level <= 1'b0;
            tx_en    <= 1'b0;
          end
        end

        TX_PREAMBLE, TX_DATA: begin
          if (tx_cutoff) begin
            tx_state <= TX_JABBER;
            tx_level <= 1'b0;
            tx_en    <= 1'b0;
            jabber   <= 1'b1;
            rel_cnt  <= 0;
          end else begin
            jab_cnt <= jab_cnt + 1'b1;
            if (tx_cell_end) begin
              if ((tx_state == TX_PREAMBLE) && (tx_idx != 6'd63)) begin
                tx_idx      <= tx_idx_next;
                tx_cell_bit <= tx_cell_bit_next;
                tx_level    <= ~tx_cell_bit_next;
              end else if (tx_valid) begin
                tx_state    <= TX_DATA;
                tx_cell_bit <= tx_bit;
                tx_level    <= ~tx_bit;
              end else begin
                tx_state <= TX_EOL;
                tx_level <= 1'b1;
                eol_cell <= 2'd0;
              end
            end
          end
        end

        TX_EOL: begin
          if (tx_half_end || tx_cell_end) begin
            tx_level <= tx_eol_level_next;
            if (!tx_eol_level_next) begin
              tx_en <= 1'b0;   // the high is over: idle for the rest of the cell
            end
          end
          if (tx_cell_end) begin
            if (eol_cell == EOP_HIGH_CELLS - 1) begin
              // This cell is where the transmitter went idle: it counts,
              // unless a frame is already waiting, which starts now.
              idle_cells <= 1;
              tx_state   <= TX_IDLE;
              if (tx_valid) begin
                tx_state    <= TX_PREAMBLE;
                tx_idx      <= 6'd0;
                tx_cell_bit <= 1'b1;
                tx_level    <= 1'b0;
                tx_en       <= 1'b1;
                jab_cnt     <= 0;
              end
            end else begin
              eol_cell <= eol_cell + 2'd1;
            end
          end
        end

        TX_JABBER: begin
          if (tx_valid) begin
            rel_cnt <= 0;
          end else if (rel_cnt == JABBER_RELEASE_CYCLES - 1) begin
            tx_state   <= TX_IDLE;
            jabber     <= 1'b0;
            rel_cnt    <= 0;
            idle_cells <= 0;
          end else begin
            rel_cnt <= rel_cnt + 1'b1;
          end
        end

        default: begin
          tx_state <= TX_IDLE;
          tx_level <= 1'b0;
          tx_en    <= 1'b0;
          jabber   <= 1'b0;
        end
      endcase
    end
  end

  // ---------------------------------------------------------------- RX

  localparam [1:0] RX_HUNT     = 2'd0;  // waiting for a transition
  localparam [1:0] RX_PREAMBLE = 2'd1;  // following the preamble
  localparam [1:0] RX_DATA     = 2'd2;  // the frame's bits

  // Two synchronizer stages; the first stage's change against the second is the transition.
  reg rx_s1, rx_s2;
  wire rx_edge = rx_s1 ^ rx_s2;
  wire rx_rise = rx_edge & rx_s1;

  reg [$clog2(BIT_CYCLES)-1:0] rx_ph;   // 0..BIT_CYCLES-1; a mid-bit transition is due at 1, a cell boundary at HALF_BIT_CYCLES+1
  reg [1:0] rx_state;
  reg       rx_first;   // the first-half sample of the cell under way
  reg       rx_mid;     // a mid-bit transition was seen for the cell under way
  reg [6:0] pre_cnt;    // alternating preamble bits so far
  reg       pre_last;   // the previous preamble bit
  reg       sfd_found;  // one cycle: the SFD was decoded

  wire rx_at_first_sample  = (rx_ph == HALF_BIT_CYCLES + 2);
  wire rx_at_second_sample = (rx_ph == 2);
  wire rx_cell_bit = ~rx_first;   // the bit of a cell with a mid-bit transition: the level after it

  always @(posedge clk) begin
    if (!rst_n) begin
      rx_s1      <= 1'b0;
      rx_s2      <= 1'b0;
      rx_state   <= RX_HUNT;
      rx_ph      <= 0;
      rx_first   <= 1'b0;
      rx_mid     <= 1'b0;
      pre_cnt    <= 7'd0;
      pre_last   <= 1'b0;
      sfd_found  <= 1'b0;
      rx_bit     <= 1'b0;
      rx_valid   <= 1'b0;
      rx_eop     <= 1'b0;
      rx_error   <= 1'b0;
      rx_carrier <= 1'b0;
    end else begin
      rx_s1 <= rx_in;
      rx_s2 <= rx_s1;

      rx_valid  <= 1'b0;
      rx_eop    <= 1'b0;
      rx_error  <= 1'b0;
      sfd_found <= 1'b0;

      if (rx_ph == BIT_CYCLES - 1) begin
        rx_ph <= 0;
      end else begin
        rx_ph <= rx_ph + 1'b1;
      end

      // Transitions: a mid-bit transition is due at 1 and a cell boundary
      // at HALF_BIT_CYCLES+1, each within two cycles (the synchronizer
      // quantizes a jittered edge to the next clock, so consecutive
      // transitions may seem 4 or 6 cycles apart, not 5). Any other is a
      // code violation: in a frame it flags an error, in a preamble it
      // returns to the hunt.
      if (rx_edge) begin
        if (rx_state == RX_HUNT) begin
          // The transition is taken for the mid-bit transition of the first
          // cell, the level before it for that cell's first half: a frame's
          // first preamble bit is a 1, low then high, so from an idle line
          // the cell reads as that 1.
          rx_state <= RX_PREAMBLE;
          rx_ph    <= 1;
          rx_mid   <= 1'b1;
          rx_first <= rx_s2;
          pre_cnt  <= 7'd0;
        end else if ((rx_ph <= 2) || (rx_ph == BIT_CYCLES - 1)) begin
          rx_ph  <= 1;
          rx_mid <= 1'b1;
        end else if ((rx_ph >= HALF_BIT_CYCLES - 1) && (rx_ph <= HALF_BIT_CYCLES + 2)) begin
          rx_ph <= HALF_BIT_CYCLES + 1;
        end else begin
          if (rx_state == RX_DATA) begin
            rx_error <= 1'b1;
          end
          rx_state   <= RX_HUNT;
          rx_carrier <= 1'b0;
        end
      end

      // First-half sample, one cycle after a boundary transition is due.
      if (rx_at_first_sample && !rx_edge) begin
        rx_first <= rx_s2;
      end

      // Second-half sample: the cell is judged. A transition in this very
      // cycle re-aligned the grid instead, and the cell is judged next cycle.
      if (rx_at_second_sample && !rx_edge) begin
        rx_mid <= 1'b0;
        if (rx_mid) begin
          case (rx_state)
            RX_PREAMBLE: begin
              if (pre_cnt == 7'd0) begin
                if (rx_cell_bit) begin
                  pre_cnt  <= 7'd1;
                  pre_last <= 1'b1;
                end else begin
                  rx_state <= RX_HUNT;
                end
              end else if (rx_cell_bit != pre_last) begin
                pre_cnt  <= pre_cnt + 7'd1;
                pre_last <= rx_cell_bit;
                if (pre_cnt + 7'd1 == MIN_PREAMBLE_BITS) begin
                  rx_carrier <= 1'b1;
                end
              end else begin
                if (rx_cell_bit && (pre_cnt >= MIN_PREAMBLE_BITS)) begin
                  rx_state  <= RX_DATA;   // the SFD
                  sfd_found <= 1'b1;
                end else begin
                  rx_state <= RX_HUNT;
                end
              end
            end
            RX_DATA: begin
              rx_bit  <= rx_cell_bit;
              rx_valid <= 1'b1;
            end
            default: begin
              rx_state <= RX_HUNT;
            end
          endcase
        end else begin
          // No mid-bit transition: the start-of-idle ends a frame, anything else is a violation.
          if (rx_state == RX_DATA) begin
            if (rx_first) begin
              rx_eop  <= 1'b1;
            end else begin
              rx_error <= 1'b1;
            end
          end
          rx_state   <= RX_HUNT;
          rx_carrier <= 1'b0;
        end
      end
    end
  end

  // ---------------------------------------------------------------- Link integrity

  localparam [1:0] NLP_IDLE  = 2'd0;  // waiting for a rising edge while hunting
  localparam [1:0] NLP_HIGH  = 2'd1;  // measuring a high
  localparam [1:0] NLP_QUIET = 2'd2;  // a candidate pulse is over: waiting for the quiet time

  reg [1:0] nlp_state;
  reg [$clog2(NLP_DETECT_MAX_CYCLES+2)-1:0] nlp_high;   // cycles of the high so far, up to NLP_DETECT_MAX_CYCLES+1
  reg [$clog2(NLP_QUIET_CYCLES)-1:0] nlp_quiet;
  reg       nlp_seen;                                       // one cycle: a link pulse was recognized
  reg [$clog2(LINK_PULSES_TO_UP)-1:0] nlp_cnt;             // link pulses since the count restarted
  reg [$clog2(LINK_FAIL_CYCLES)-1:0] link_timer;           // cycles since the last link pulse, SFD or carrier cycle

  always @(posedge clk) begin
    if (!rst_n) begin
      nlp_state  <= NLP_IDLE;
      nlp_high   <= 0;
      nlp_quiet  <= 0;
      nlp_seen   <= 1'b0;
      nlp_cnt    <= 0;
      link_timer <= 0;
      link_up    <= 1'b0;
    end else begin
      // A high of NLP_DETECT_MIN_CYCLES to NLP_DETECT_MAX_CYCLES, then
      // NLP_QUIET_CYCLES without a transition. Only a rise that starts a
      // preamble hunt is a candidate: anything else arrives inside a frame.
      nlp_seen <= 1'b0;
      case (nlp_state)
        NLP_IDLE: begin
          if (rx_rise && (rx_state == RX_HUNT)) begin
            nlp_state <= NLP_HIGH;
            nlp_high  <= 1;
          end
        end
        NLP_HIGH: begin
          if (!rx_s1) begin
            if ((nlp_high >= NLP_DETECT_MIN_CYCLES) && (nlp_high <= NLP_DETECT_MAX_CYCLES)) begin
              nlp_state <= NLP_QUIET;
              nlp_quiet <= 0;
            end else begin
              nlp_state <= NLP_IDLE;
            end
          end else if (nlp_high <= NLP_DETECT_MAX_CYCLES) begin
            nlp_high <= nlp_high + 1'b1;
          end
        end
        NLP_QUIET: begin
          if (rx_edge) begin
            if (rx_rise && (rx_state == RX_HUNT)) begin
              nlp_state <= NLP_HIGH;
              nlp_high  <= 1;
            end else begin
              nlp_state <= NLP_IDLE;
            end
          end else if (nlp_quiet == NLP_QUIET_CYCLES - 1) begin
            nlp_seen  <= 1'b1;
            nlp_state <= NLP_IDLE;
          end else begin
            nlp_quiet <= nlp_quiet + 1'b1;
          end
        end
        default: begin
          nlp_state <= NLP_IDLE;
        end
      endcase

      if (nlp_seen) begin
        if (nlp_cnt == LINK_PULSES_TO_UP - 1) begin
          link_up <= 1'b1;
        end else begin
          nlp_cnt <= nlp_cnt + 1'b1;
        end
      end
      if (sfd_found) begin
        link_up <= 1'b1;
        nlp_cnt <= LINK_PULSES_TO_UP - 1;
      end
      // The link failure timer runs from the last link pulse, SFD or carrier cycle.
      if (nlp_seen || sfd_found || rx_carrier) begin
        link_timer <= 0;
      end else if (link_timer == LINK_FAIL_CYCLES - 1) begin
        link_timer <= 0;
        link_up    <= 1'b0;
        nlp_cnt    <= 0;
      end else begin
        link_timer <= link_timer + 1'b1;
      end
    end
  end

endmodule

`default_nettype wire
