// eth_rmii.v -- RMII Rev 1.2 MAC interface: 2-bit data, one 50 MHz REF_CLK,
// CRS_DV and RX_ER, between a MAC and the 100BASE-TX and 10BASE-T line
// blocks (proposed spec rows 5, 21 and 22, section 5).
//
//   MAC                                                               line
//   txd[1:0], tx_en --(ref_clk)--> TX adapters --(line_clk)--> tx_nibble / tx_valid --> eth_100basetx_line
//                                        '--(ten_clk)--> tx_bit / tx_bit_valid --> eth_10baset
//   rxd[1:0], crs_dv, rx_er <--(ref_clk)-- RX adapters <--(line_clk)-- rx_nibble ... from eth_100basetx_rx
//                                        <--(ten_clk)-- rx_bit ... from eth_10baset
//
// The digital harness verifies it against verification/rmii_model.py, a
// golden model that shares no structure with this file
// (verification/test_rmii.py, run by verification/run_cocotb.py or `klt
// functional-verification verification/request-rmii.json`). The issue
// claims no spec row as met. The digital top adds output delay cells for
// the pin timing in rtl/constraints/rmii.sdc.
//
// Conventions, the same ones the golden model documents:
//
//   Clocks.  ref_clk is the RMII REF_CLK (50 MHz, row 8). line_clk is the
//            125 MHz clock of eth_100basetx_line and eth_100basetx_rx,
//            derived from REF_CLK (DR-0001 D6); ten_clk is the 100 MHz clock
//            of eth_10baset (CLK_PERIOD_NS 10). The line clocks are
//            synchronous to ref_clk in rate, so the transmit buffers only
//            absorb phase: a line clock faster than REF_CLK by more than the
//            buffer margin truncates a frame (fault[4]).
//   Reset.  rst_n is used as a synchronous active-low reset in every clock
//            domain, as the line blocks use it. Releasing it asynchronously
//            to each domain is for the top level to time.
//   Speed.  speed_100 is synchronous to ref_clk. Change it while both
//            directions are idle, including time for buffered RX to drain.
//            TX samples it with the first TX_EN di-bit and holds it for
//            the entire frame. The receive mux samples speed on ref_clk.
//   TX 100 Mb/s.  The MAC sends preamble (7 x 0x55), SFD (0xD5) and the
//            frame's bytes, low di-bit of each byte first. /J/ /K/ stand
//            for the first preamble octet on the wire, so the first four
//            di-bits of a frame are consumed and dropped and every later
//            pair becomes a nibble, low pair first. The frame ends at the
//            tx_en fall: a dangling di-bit is dropped and a frame that never
//            reached its fifth di-bit sends nothing. The line block is
//            offered the first nibble once TX100_START nibbles are queued
//            (or the whole frame is), then one nibble per tx_ready pulse.
//   TX 10 Mb/s.  Each di-bit is held for ten ref_clk cycles from the tx_en
//            rise and is sampled in the middle of its cell. The line block
//            generates preamble and SFD itself, so the first 32 di-bits are
//            consumed and dropped; every later bit (txd[0], then txd[1]) is
//            queued. The line frame starts TX10_DELAY_CELLS + 1 cells after
//            the cell that saw the start, so the line's preamble runs while
//            the MAC still sends its own, and ends one cell after the last
//            bit. The cell grid is eth_10baset's: it starts at reset release,
//            bit cells occupy 2 * (50 / TEN_CLK_PERIOD_NS) cycles and
//            tx_bit / tx_bit_valid are sampled at the edges that start a
//            cell. This block counts the same grid from the same reset.
//   RX 100 Mb/s.  After /J/ /K/, the shared receiver delivers nibbles with
//            rx_valid. RMII regenerates one preamble octet once RX100_START
//            entries are queued (or the whole frame is), then streams one
//            di-bit per ref_clk. An in-frame coding error replaces that
//            group's di-bits and the remainder with 01 and asserts rx_er.
//            The writer keeps the last payload nibble and up to three
//            possible delimiter groups until the PCS resolves the suffix.
//            A bad end delimiter corrupts that nibble and asserts rx_er.
//   RX 10 Mb/s.  eth_10baset delivers the bits after the SFD with rx_valid,
//            ends a frame with rx_eop or abandons it with rx_error.
//            Connect rx_bit_carrier to eth_10baset_squelch.rx_carrier_sense.
//            RMII regenerates the 64-bit preamble and SFD before presenting
//            payload di-bits for ten ref_clk cycles each, bit 0 in rxd[0].
//            An error after SFD (even before the first bit) or a dangling
//            bit completes any partial nibble with a zero di-bit, followed
//            by a complete error nibble (rxd 00, rx_er 1). Error nibbles
//            continue through carrier loss with ordinary CRS_DV timing.
//            After a decoder abort, discard any new SFD and data until
//            the squelch gate closes and a new carrier event can begin.
//   CRS_DV.  The registered port follows synchronized line-side activity,
//            with rxd 00 until the decoder has buffered data or rxd 10
//            for false carrier at 100 Mb/s. When carrier is lost, CRS_DV
//            is low for the first di-bit of a nibble and high for the
//            second while valid data drains, then
//            stays low. A new carrier cannot restore carrier to the frame
//            being drained. At 10 Mb/s each level lasts ten REF_CLK cycles.
//            If a 10 Mb/s frame ends halfway through a nibble, its last
//            di-bit stays in order and the second slot is zero padded.
//   Elasticity.  The receive buffers are emptied between frames, so a rate
//            difference between the far-end source and REF_CLK is absorbed in
//            the interframe gap and never as a slip inside a frame (row 21).
//            A buffer that fills drops the entry (fault[1], fault[3]); one
//            that runs dry inside a frame ends the frame there (fault[0],
//            fault[2]). The sticky fault bits are cleared by reset.
//
// Clock-domain crossings, each through eth_rmii_fifo (gray-coded pointers,
// two synchronizer stages per direction, entry kinds so a FIFO never carries
// a level that could be missed):
//   1. ref_clk -> line_clk: TX100_DEPTH nibble and end entries (transmit).
//   2. line_clk -> ref_clk: RX100_DEPTH nibbles with last and error flags.
//   3. ref_clk -> ten_clk:  TX10_DEPTH start and bit entries (transmit).
//   4. ten_clk -> ref_clk:  RX10_DEPTH bit-pair, end and error entries.
//   5. Receive carrier, false carrier, pending receive data and line-domain
//      faults into ref_clk: two synchronizer stages each. Receive FIFO
//      overflow is sticky in the FIFO's write domain.

`default_nettype none

module eth_rmii #(
    parameter integer TEN_CLK_PERIOD_NS = 10,
    // Transmit, 100 Mb/s: nibbles queued before the line block is offered
    // the first one. Power-of-two buffer.
    parameter integer TX100_DEPTH = 8,
    parameter integer TX100_START = 2,
    // Receive, 100 Mb/s: entries queued before the frame starts on RMII.
    // Power-of-two buffer.
    parameter integer RX100_DEPTH = 8,
    parameter integer RX100_START = 2,
    // Transmit, 10 Mb/s: the line frame starts DELAY + 1 cells after the
    // cell that saw the MAC's start. Power-of-two buffer.
    parameter integer TX10_DEPTH = 16,
    parameter integer TX10_DELAY_CELLS = 3,
    // Receive, 10 Mb/s: 32 pairs arrive during the regenerated preamble.
    // Power-of-two buffer.
    parameter integer RX10_DEPTH = 64
) (
    input  wire       ref_clk,
    input  wire       rst_n,

    // RMII, synchronous to ref_clk: inputs sampled, outputs launched on
    // its rising edge.
    input  wire [1:0] txd,
    input  wire       tx_en,
    output reg  [1:0] rxd,
    output reg        crs_dv,
    output reg        rx_er,
    // 1: 100BASE-TX, 0: 10BASE-T; ref_clk synchronous, change while idle.
    input  wire       speed_100,

    // 100BASE-TX line side, synchronous to line_clk.
    input  wire       line_clk,
    output reg  [3:0] tx_nibble,
    output reg        tx_valid,
    input  wire       tx_ready,
    input  wire [3:0] rx_nibble,
    input  wire       rx_valid,
    input  wire       rx_eop,
    input  wire       rx_error,
    input  wire       rx_in_frame,
    input  wire       rx_carrier,
    input  wire       rx_false_carrier,
    // Group strobe and count of provisional groups before the closing group.
    input  wire       rx_group_valid,
    input  wire [1:0] rx_end_skip,

    // 10BASE-T line side, synchronous to ten_clk.
    input  wire       ten_clk,
    output reg        tx_bit,
    output reg        tx_bit_valid,
    input  wire       rx_bit,
    input  wire       rx_bit_valid,
    input  wire       rx_bit_eop,
    input  wire       rx_bit_error,
    input  wire       rx_bit_carrier, // eth_10baset_squelch.rx_carrier_sense

    // Sticky, synchronous to ref_clk: a receive buffer ran dry inside a
    // frame ([0] at 100 Mb/s, [2] at 10 Mb/s) or dropped an entry ([1],
    // [3]); the transmit buffer at 100 Mb/s ran dry inside a frame ([4]).
    output reg  [4:0] fault
);

  localparam [1:0] K_DATA  = 2'd0;
  localparam [1:0] K_END   = 2'd1;
  localparam [1:0] K_ERR   = 2'd2;
  localparam [1:0] K_START = 2'd3;

  localparam integer HALF_CYCLES    = 50 / TEN_CLK_PERIOD_NS;
  localparam integer BIT_CYCLES     = 2 * HALF_CYCLES;
  localparam integer PREAMBLE_CELLS = 64;
  localparam [6:0]   PREAMBLE_CELLS_WIDE = PREAMBLE_CELLS;
  localparam [2:0]   TX10_DELAY     = TX10_DELAY_CELLS;

  // ---------------------------------------------------------------- speed
  wire mode100 = speed_100;
  // Allow one octet of delimiter and carrier qualification time in the
  // nominal 96-bit gap when deciding whether to report carrier early.
  localparam [5:0] QUIET_DIBITS = (96 - 8) / 2;
  reg [5:0] quiet_slots;
  wire early_carrier = (quiet_slots == QUIET_DIBITS);

  // Carrier can fall and rise again while the previous frame is draining.
  reg [1:0] rx100_carrier_s, rx100_false_s, rx10_carrier_s;
  // The squelch gate is decoded from the hold and drain registers.
  reg rx10_carrier_q;
  always @(posedge ten_clk)
    rx10_carrier_q <= rst_n && rx_bit_carrier;
  always @(posedge ref_clk) begin
    if (!rst_n) begin
      rx100_carrier_s <= 2'b00;
      rx100_false_s   <= 2'b00;
      rx10_carrier_s  <= 2'b00;
    end else begin
      rx100_carrier_s <= {rx100_carrier_s[0], rx_carrier};
      rx100_false_s   <= {rx100_false_s[0], rx_false_carrier};
      rx10_carrier_s  <= {rx10_carrier_s[0], rx10_carrier_q};
    end
  end

  // ---------------------------------------------------------------- TX front end (ref_clk)
  reg       tx_en_q;
  reg       tx_mode100;
  reg [2:0] skip_cnt;      // preamble di-bits still to consume at 100 Mb/s
  reg       half_pending;  // the low di-bit of a nibble is held
  reg [1:0] half;
  reg       tx100_open;    // at least one nibble of this frame was queued
  reg       tx100_push;
  reg [4:0] tx100_din;     // end marker, nibble

  reg [3:0] cell_cnt;      // 0..9 within a 10 Mb/s di-bit cell
  reg [5:0] dibit_cnt;     // di-bits of this frame at their mid-cell sample
  reg       push1;         // bit 0 of a di-bit was queued; bit 1 is due
  reg       tx10_push;
  reg [2:0] tx10_din;

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      tx_en_q      <= 1'b0;
      tx_mode100   <= 1'b0;
      skip_cnt     <= 3'd0;
      half_pending <= 1'b0;
      half         <= 2'b00;
      tx100_open   <= 1'b0;
      tx100_push   <= 1'b0;
      tx100_din    <= 5'd0;
      cell_cnt     <= 4'd0;
      dibit_cnt    <= 6'd0;
      push1        <= 1'b0;
      tx10_push    <= 1'b0;
      tx10_din     <= 3'd0;
    end else begin
      tx_en_q    <= tx_en;
      // A falling edge ends an open frame, dropping any dangling half.
      tx100_push <= tx_en_q && tx_mode100 && (tx_en ? half_pending : tx100_open);
      tx100_din  <= tx_en ? {1'b0, txd, half} : {1'b1, 4'h0};
      tx10_push  <= 1'b0;

      // Use the sampled TX_EN for frame state. A low sample prepares
      // the next edge for a first di-bit, even after just one idle cycle.
      // Counters can run through the falling edge. Only the FIFO writes
      // and end marker need the current TX_EN in the 4 ns input budget.
      if (!tx_en_q) begin
        tx_mode100   <= mode100;
        skip_cnt     <= 3'd3;
        half_pending <= 1'b0;
        tx100_open   <= 1'b0;
        cell_cnt     <= 4'd0;
        dibit_cnt    <= 6'd0;
        push1        <= 1'b0;
        if (!mode100) begin
          tx10_push <= tx_en;
          tx10_din  <= {K_START, 1'b0};
        end
      end else begin
        if (tx_mode100) begin
          if (skip_cnt != 3'd0) begin
            skip_cnt <= skip_cnt - 3'd1;
          end else if (!half_pending) begin
            half         <= txd;
            half_pending <= 1'b1;
          end else begin
            half_pending <= 1'b0;
            tx100_open   <= 1'b1;
          end
        end else begin
          if (cell_cnt == 4'd9) cell_cnt <= 4'd0;
          else                  cell_cnt <= cell_cnt + 4'd1;
          if (cell_cnt == 4'd5) begin
            if (dibit_cnt >= 6'd32) begin
              tx10_push <= tx_en;
              tx10_din  <= {K_DATA, txd[0]};
              push1     <= 1'b1;
            end else begin
              dibit_cnt <= dibit_cnt + 6'd1;
            end
          end else if ((cell_cnt == 4'd6) && push1) begin
            tx10_push <= tx_en;
            tx10_din  <= {K_DATA, txd[1]};
            push1     <= 1'b0;
          end
        end
      end
    end
  end

  // ---------------------------------------------------------------- TX 100 Mb/s (line_clk)
  wire [4:0] tx100_head, tx100_tail;
  wire       tx100_full, tx100_empty;
  wire       t100_short;       // under TX100_START entries
  wire       tx100_pop;

  eth_rmii_fifo #(.WIDTH(5), .DEPTH(TX100_DEPTH), .MARK(TX100_START),
                  .TAIL_MASK(TX100_START > 2 ? 5'b10000 : 5'b00000)) u_tx100 (
      .wclk(ref_clk), .wrst_n(rst_n), .push(tx100_push), .din(tx100_din),
      .full(tx100_full), .overflow(),
      .rclk(line_clk), .rrst_n(rst_n), .pop(tx100_pop),
      .dout(tx100_head), .empty(tx100_empty), .tail(tx100_tail), .count(), .short(t100_short)
  );

  reg        t100_in_frame;
  reg        tx100_uf;

  // The first nibble waits for TX100_START nibbles, or for the whole frame.
  wire t100_filled = !t100_short;
  // Below a two-entry threshold a nonempty FIFO contains only its head.
  // A lone END is always consumed; a lone DATA cannot be a whole frame.
  wire t100_whole  = (TX100_START > 2) && tx100_tail[4];

  // The buffer's status is registered before it is acted on, to close
  // 125 MHz (issue #166). Entries leave only at tx_ready, one line clock in
  // five, so the registered head is the present head there; an entry that
  // arrives is seen one line clock later.
  reg       t100_empty_q, t100_start_q;
  reg [4:0] t100_head_q;
  always @(posedge line_clk) begin
    t100_empty_q <= !rst_n || tx100_empty;
    t100_start_q <= t100_filled || t100_whole;
    t100_head_q  <= tx100_head;
  end
  wire       t100_end = t100_head_q[4];
  // Only DATA and END are written to this buffer. While sending, either
  // entry is consumed. Before a frame, a marker can always be discarded.
  wire t100_take = !t100_empty_q &&
                   (t100_in_frame || t100_end || t100_start_q);

  always @(posedge line_clk) begin
    if (!rst_n) begin
      tx_nibble     <= 4'h0;
      tx_valid      <= 1'b0;
      t100_in_frame <= 1'b0;
      tx100_uf      <= 1'b0;
    end else begin
      // The edge that ends a tx_ready interval samples tx_valid and
      // tx_nibble; the next nibble is loaded here for the interval after.
      if (tx_ready) begin
        if (t100_in_frame) begin
          if (!t100_empty_q && !t100_end) begin
            tx_nibble <= t100_head_q[3:0];
            tx_valid  <= 1'b1;
          end else begin
            tx_valid <= 1'b0;
            if (t100_empty_q) tx100_uf <= 1'b1;
            t100_in_frame <= 1'b0;
          end
        end else begin
          if (!t100_empty_q && !t100_end && t100_start_q) begin
            tx_nibble     <= t100_head_q[3:0];
            tx_valid      <= 1'b1;
            t100_in_frame <= 1'b1;
          end else begin
            tx_valid <= 1'b0;
          end
        end
      end
    end
  end

  // Not registered: the writer must see the space in time for the end marker
  // of a frame that has filled the buffer.
  assign tx100_pop = tx_ready && t100_take;

  // ---------------------------------------------------------------- RX 100 Mb/s writer (line_clk)
  // Keep the last payload nibble plus the longest still-ambiguous
  // suffix (/T/X/I/). An in-frame /T/ or /I/ is provisionally an error.
  // Only a complete delimiter or two IDLE groups can retract that suffix.
  reg [4:0] rx100_history [0:3]; // {error, nibble}, newest at index zero
  reg [2:0] rx100_count_held;
  reg       rx100_bad, rx100_draining, rx100_bad_end;
  reg [1:0] rx100_skip;
  wire      rx100_crowded;
  wire      rx100_close = rx_eop || (rx_error && !rx_in_frame);
  wire      rx100_no_payload = (rx100_count_held <= {1'b0, rx_end_skip});
  wire      rx100_empty_error = rx100_close && rx_error && rx100_no_payload;
  wire      rx100_invalid = rx100_bad || !rx_valid;
  wire      rx100_shift = rx_group_valid && !rx100_close;
  wire      rx100_drain = rx100_draining && !rx100_crowded;
  wire      rx100_last = rx100_draining && (rx100_count_held == {1'b0, rx100_skip} + 3'd1);
  wire [1:0] rx100_oldest_index = rx100_count_held[1:0] - 2'd1;
  wire [4:0] rx100_oldest = rx100_history[rx100_oldest_index];
  wire       rx100_flip = rx100_last && rx100_bad_end && !rx100_oldest[4];
  wire       rx100_push = (rx100_shift && rx100_count_held == 4) || rx100_drain || rx100_empty_error;
  // Without a payload nibble, a broken delimiter produces one error nibble.
  wire [5:0] rx100_din = rx100_empty_error ? {2'b11, 4'h5} :
                          {rx100_last, rx100_oldest[4] || rx100_flip,
                          rx100_oldest[3:0] ^ {3'b0, rx100_flip}};

  // The entry is registered on its way into the buffer, to close 125 MHz
  // (issue #166). The buffer sees it one line clock later, so the drain
  // waits on `crowded`, which leaves room for the entry in flight.
  reg       rx100_push_q;
  reg [5:0] rx100_din_q;
  always @(posedge line_clk) begin
    rx100_push_q <= rst_n && rx100_push;
    rx100_din_q  <= rx100_din;
  end

  integer h;
  always @(posedge line_clk) begin
    if (!rst_n) begin
      rx100_count_held <= 0;
      rx100_bad        <= 0;
      rx100_draining   <= 0;
      rx100_bad_end    <= 0;
      rx100_skip       <= 0;
    end else if (rx100_close) begin
      rx100_bad      <= 0;
      rx100_bad_end  <= rx_error;
      rx100_skip     <= rx_end_skip;
      rx100_draining <= !rx100_no_payload;
      if (rx100_no_payload) rx100_count_held <= 0;
    end else if (rx100_shift) begin
      for (h = 3; h > 0; h = h - 1)
        rx100_history[h] <= rx100_history[h-1];
      rx100_history[0] <= rx100_invalid ? {1'b1, 4'h5} : {1'b0, rx_nibble};
      rx100_bad <= rx100_invalid;
      if (rx100_count_held < 4) rx100_count_held <= rx100_count_held + 1'b1;
    end else if (rx100_drain) begin
      rx100_count_held <= rx100_last ? 0 : rx100_count_held - 1'b1;
      rx100_draining <= !rx100_last;
    end
  end

  // ---------------------------------------------------------------- RX 100 Mb/s reader (ref_clk)
  wire [5:0] rx100_head, rx100_tail;
  wire [$clog2(RX100_DEPTH):0] rx100_count;
  wire       rx100_empty, rx100_overflow, rx100_pop;

  eth_rmii_fifo #(.WIDTH(6), .DEPTH(RX100_DEPTH), .TAIL_MASK(6'b100000)) u_rx100 (
      .wclk(line_clk), .wrst_n(rst_n), .push(rx100_push_q), .din(rx100_din_q),
      .full(), .crowded(rx100_crowded), .overflow(rx100_overflow),
      .rclk(ref_clk), .rrst_n(rst_n), .pop(rx100_pop),
      .dout(rx100_head), .empty(rx100_empty), .tail(rx100_tail), .count(rx100_count)
  );

  localparam [1:0] R_IDLE = 2'd0;   // track carrier while waiting for data
  localparam [1:0] R_PRE  = 2'd1;   // the regenerated preamble octet
  localparam [1:0] R_DATA = 2'd2;   // one di-bit per cycle, two per nibble

  reg [1:0] r100_state;
  reg [2:0] r100_pre;
  reg [5:0] r100_cur;        // the nibble whose di-bits are on the pins
  reg       r100_pair;       // the next cycle carries its high pair
  reg [1:0] rxd100;
  reg       crs100, er100, rx100_uf;
  reg       r100_carrier;
  wire      r100_live = r100_carrier && rx100_carrier_s[1];

  wire r100_start_ok = (rx100_count >= RX100_START) || rx100_tail[5];
  wire r100_starting = (r100_state == R_IDLE) && !rx100_empty && r100_start_ok;
  wire r100_switch   = (r100_state == R_DATA) && !rx100_empty && r100_pair && !r100_cur[5];

  assign rx100_pop = r100_starting || r100_switch;

  // Extend carrier-only presentation through the writer and pointer CDC.
  // Once carrier falls, keep it low for this frame even if the next SSD
  // arrives before the last buffered nibble.
  reg rx100_pending;
  reg [1:0] rx100_pending_s;
  always @(posedge line_clk)
    rx100_pending <= rst_n && ((rx100_count_held != 0) || rx100_push_q);
  always @(posedge ref_clk)
    rx100_pending_s <= rst_n ? {rx100_pending_s[0], rx100_pending} : 2'b00;

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      r100_state <= R_IDLE;
      r100_pre   <= 3'd0;
      r100_cur   <= 6'd0;
      r100_pair  <= 1'b0;
      rxd100     <= 2'b00;
      crs100     <= 1'b0;
      r100_carrier <= 1'b0;
      er100      <= 1'b0;
      rx100_uf   <= 1'b0;
    end else begin
      if (r100_starting || !rx100_carrier_s[1])
        r100_carrier <= rx100_carrier_s[1];
      if (rx100_pop)
        r100_cur <= rx100_head;
      case (r100_state)
        R_IDLE: begin
          rxd100 <= (rx100_carrier_s[1] && rx100_false_s[1]) ? 2'b10 : 2'b00;
          crs100 <= rx100_false_s[1] || r100_starting ||
                    (early_carrier && (rx100_carrier_s[1] || rx100_pending_s[1] || !rx100_empty));
          er100  <= 1'b0;
          if (r100_starting) begin
            r100_state <= R_PRE;
            r100_pre   <= 3'd4;
            r100_pair  <= 1'b0;
          end
        end
        R_PRE: begin
          rxd100   <= 2'b01;
          crs100   <= r100_live || (r100_pre == 3'd4) || r100_pre[0];
          er100    <= 1'b0;
          r100_pre <= r100_pre - 3'd1;
          if (r100_pre == 3'd1) r100_state <= R_DATA;
        end
        default: begin  // R_DATA
          rxd100 <= r100_pair ? r100_cur[3:2] : r100_cur[1:0];
          crs100 <= r100_live || r100_pair;
          er100  <= r100_cur[4];
          r100_pair <= ~r100_pair;
          if (r100_pair && (r100_cur[5] || rx100_empty)) begin
            r100_state <= R_IDLE;
            if (!r100_cur[5]) rx100_uf <= 1'b1;
          end
        end
      endcase
    end
  end

  // ---------------------------------------------------------------- TX 10 Mb/s (ten_clk)
  wire [2:0] tx10_head;
  wire       tx10_empty, tx10_pop;

  eth_rmii_fifo #(.WIDTH(3), .DEPTH(TX10_DEPTH), .TAIL_MASK(3'b0)) u_tx10 (
      .wclk(ref_clk), .wrst_n(rst_n), .push(tx10_push), .din(tx10_din),
      .full(), .overflow(),
      .rclk(ten_clk), .rrst_n(rst_n), .pop(tx10_pop),
      .dout(tx10_head), .empty(tx10_empty), .tail(), .count()
  );

  localparam [1:0] T10_IDLE = 2'd0;
  localparam [1:0] T10_WAIT = 2'd1;   // the line frame's delay after the MAC's start
  localparam [1:0] T10_PRE  = 2'd2;   // the line block sends its preamble and SFD
  localparam [1:0] T10_DATA = 2'd3;

  // eth_10baset's cell grid, counted from the same reset: tx_ph there.
  reg [$clog2(BIT_CYCLES)-1:0] cell_ph;
  // The cycle whose ending edge is the one before a cell start; values
  // loaded here are what the line block samples at that start.
  wire pre_cell = (cell_ph == BIT_CYCLES - 2);

  reg [1:0] t10_state;
  reg [2:0] t10_wait;
  reg [6:0] t10_pre;

  // Register head and availability together to break the read pointer ->
  // RAM -> pop -> pointer path. An arrival is visible one ten_clk later.
  // Only pre_cell can pop, so the new head settles before the next decision.
  reg [2:0] t10_head_q;
  reg       t10_empty_q;
  always @(posedge ten_clk) begin
    t10_head_q  <= tx10_head;
    t10_empty_q <= !rst_n || tx10_empty;
  end
  wire t10_start = !t10_empty_q && (t10_head_q[2:1] == K_START);
  wire t10_bit   = !t10_empty_q && (t10_head_q[2:1] == K_DATA);

  always @(posedge ten_clk) begin
    if (!rst_n) begin
      cell_ph      <= BIT_CYCLES - 1;
      tx_bit       <= 1'b0;
      tx_bit_valid <= 1'b0;
      t10_state    <= T10_IDLE;
      t10_wait     <= 3'd0;
      t10_pre      <= 7'd0;
    end else begin
      if (cell_ph == BIT_CYCLES - 1) cell_ph <= 0;
      else                           cell_ph <= cell_ph + 1'b1;

      if (pre_cell) begin
        case (t10_state)
          // The entry taken here leaves through assign tx10_pop below; a
          // bit with no start before it is dropped the same way.
          T10_IDLE: begin
            if (t10_start) begin
              t10_state <= T10_WAIT;
              t10_wait  <= TX10_DELAY;
            end
          end
          T10_WAIT: begin
            if (t10_wait == 3'd0) begin
              // The next cell is the line block's first preamble cell.
              tx_bit_valid <= 1'b1;
              t10_pre      <= PREAMBLE_CELLS_WIDE;
              t10_state    <= T10_PRE;
            end else begin
              t10_wait <= t10_wait - 3'd1;
            end
          end
          T10_PRE: begin
            t10_pre <= t10_pre - 7'd1;
            if (t10_pre == 7'd1) begin
              // The edge that ends the preamble's last cell is the first
              // data cell's start and samples tx_bit.
              if (t10_bit) begin
                tx_bit    <= t10_head_q[0];
                t10_state <= T10_DATA;
              end else begin
                tx_bit_valid <= 1'b0;
                t10_state    <= T10_IDLE;
              end
            end
          end
          default: begin  // T10_DATA
            if (t10_bit) begin
              tx_bit <= t10_head_q[0];
            end else begin
              // The frame ran dry one cell after its last bit.
              tx_bit_valid <= 1'b0;
              t10_state    <= T10_IDLE;
            end
          end
        endcase
      end
    end
  end

  // One entry leaves the FIFO per pre-cell edge that takes one.
  assign tx10_pop = pre_cell && !t10_empty_q && (
      (t10_state == T10_IDLE)
      || ((t10_state == T10_PRE) && (t10_pre == 7'd1) && t10_bit)
      || ((t10_state == T10_DATA) && t10_bit));

  // ---------------------------------------------------------------- RX 10 Mb/s writer (ten_clk)
  reg rx10_odd;     // the first bit of a pair is held in rx10_bit
  // rx_bit_error is emitted only after SFD, even with no payload bit.
  reg rx10_open, rx10_aborted;
  reg rx10_bit;
  reg rx10_push;
  reg [3:0] rx10_din;

  always @(posedge ten_clk) begin
    if (!rst_n) begin
      rx10_odd  <= 1'b0;
      rx10_bit  <= 1'b0;
      rx10_open <= 1'b0;
      rx10_aborted <= 1'b0;
      rx10_push <= 1'b0;
      rx10_din  <= 4'd0;
    end else begin
      rx10_push <= 1'b0;
      // The Manchester decoder returns to its hunt on an error. A second
      // SFD under the same squelch gate belongs to the aborted event.
      if (rx10_aborted) begin
        if (!rx_bit_carrier) rx10_aborted <= 1'b0;
      end else if (rx_bit_valid) begin
        rx10_open <= 1'b1;
        if (!rx10_odd) begin
          rx10_odd <= 1'b1;
          rx10_bit <= rx_bit;
        end else begin
          rx10_push <= 1'b1;
          rx10_din  <= {K_DATA, rx_bit, rx10_bit};
          rx10_odd  <= 1'b0;
        end
      end else if (rx_bit_error || (rx10_open && rx_bit_eop)) begin
        rx10_push <= 1'b1;
        // A dangling bit cannot be presented: the frame is an error one.
        rx10_din  <= (rx_bit_error || rx10_odd) ? {K_ERR, 2'b00} : {K_END, 2'b00};
        rx10_aborted <= rx_bit_carrier && (rx_bit_error || rx10_odd);
        rx10_open <= 1'b0;
        rx10_odd  <= 1'b0;
      end
    end
  end

  // ---------------------------------------------------------------- RX 10 Mb/s reader (ref_clk)
  wire [3:0] rx10_head;
  wire       rx10_empty, rx10_overflow, rx10_pop;

  eth_rmii_fifo #(.WIDTH(4), .DEPTH(RX10_DEPTH), .TAIL_MASK(4'b0)) u_rx10 (
      .wclk(ten_clk), .wrst_n(rst_n), .push(rx10_push), .din(rx10_din),
      .full(), .overflow(rx10_overflow),
      .rclk(ref_clk), .rrst_n(rst_n), .pop(rx10_pop),
      .dout(rx10_head), .empty(rx10_empty), .tail(), .count()
  );

  reg [3:0] slot_cnt;      // 0..9 within an RMII di-bit's ten cycles
  wire slot_end = (slot_cnt == 4'd9);

  localparam [1:0] T_IDLE = 2'd0;
  localparam [1:0] T_PRE  = 2'd1;
  localparam [1:0] T_DATA = 2'd2;
  localparam [1:0] T_ERR  = 2'd3;

  reg [1:0] r10_state;
  reg [5:0] r10_pre;
  reg       r10_second, r10_presenting, r10_carrier;
  reg [1:0] rxd10;
  reg       crs10, er10, rx10_uf;

  // Leave the first entry in the FIFO during the preamble. Thus even an
  // error immediately after SFD starts one receive event. Consume a marker
  // only after completing a partial nibble.
  wire [1:0] rx10_kind = rx10_head[3:2];
  wire r10_pad_before_error = (rx10_kind == K_ERR) && r10_second;
  assign rx10_pop = slot_end && (r10_state == T_DATA) && !rx10_empty && !r10_pad_before_error;

  reg rx10_pending;
  reg [1:0] rx10_pending_s;
  always @(posedge ten_clk)
    rx10_pending <= rst_n && (rx10_open || (rx_bit_error && !rx10_aborted) || rx10_push);
  always @(posedge ref_clk)
    rx10_pending_s <= rst_n ? {rx10_pending_s[0], rx10_pending} : 2'b00;

  // A new carrier can already be high when the previous frame ends.
  // Only the FIFO handoff can associate that carrier with a new frame.
  wire r10_live = r10_carrier && rx10_carrier_s[1];
  wire r10_starting = slot_end && (r10_state == T_IDLE) && !rx10_empty;
  wire r10_carrier_only = (r10_state == T_PRE) ||
                          (early_carrier && (rx10_carrier_s[1] || rx10_pending_s[1] || !rx10_empty));
  always @(posedge ref_clk) begin
    if (!rst_n || !rx10_carrier_s[1])
      r10_carrier <= 0;
    else if (r10_starting)
      r10_carrier <= 1;
  end

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      slot_cnt       <= 4'd0;
      r10_state      <= T_IDLE;
      r10_pre        <= 6'd0;
      r10_second     <= 1'b0;
      r10_presenting <= 1'b0;
      rxd10          <= 2'b00;
      crs10          <= 1'b0;
      er10           <= 1'b0;
      rx10_uf        <= 1'b0;
    end else if (!slot_end) begin
      slot_cnt <= slot_cnt + 1'b1;
    end else begin
      slot_cnt <= 0;
      r10_presenting <= (r10_state != T_IDLE);
      rxd10 <= 2'b00;
      crs10 <= r10_live || r10_second;
      er10 <= 1'b0;
      case (r10_state)
        T_IDLE: begin
          r10_second <= 0;
          if (r10_starting) begin
            r10_state <= T_PRE;
            r10_pre <= 6'd32;
          end
        end
        T_PRE: begin
          rxd10 <= (r10_pre == 1) ? 2'b11 : 2'b01;
          crs10 <= r10_live || (r10_pre == 32) || r10_pre[0];
          r10_pre <= r10_pre - 1'b1;
          if (r10_pre == 1) r10_state <= T_DATA;
        end
        T_DATA: begin
          r10_second <= !r10_second;
          if (rx10_empty) begin
            rx10_uf <= 1;
            r10_presenting <= 0;
            r10_state <= T_IDLE;
          end else if (rx10_kind == K_DATA) begin
            rxd10 <= rx10_head[1:0];
          end else if (rx10_kind == K_END) begin
            // An odd last di-bit needs a zero second half.
            r10_presenting <= r10_second;
            r10_state <= T_IDLE;
          end else if (!r10_second) begin
            er10 <= 1;
            r10_state <= T_ERR;
          end
        end
        T_ERR: begin
          er10 <= 1;
          r10_second <= !r10_second;
          // A decoder can abort while the medium is still active.
          if (r10_second && !r10_live) r10_state <= T_IDLE;
        end
      endcase
    end
  end

  // ---------------------------------------------------------------- outputs and faults (ref_clk)
  // A short gap may put the next carrier in the previous frame's drain.
  // After normal interpacket quiet, announce carrier immediately.
  // Otherwise wait for the FIFO handoff to keep the carrier-only prefix
  // of the next frame separate from the previous RX_DV interval.
  wire line_carrier = mode100 ? rx100_carrier_s[1] : rx10_carrier_s[1];
  wire starting = mode100 ? r100_starting : r10_starting;
  wire active_carrier = mode100 ? r100_live : r10_live;
  always @(posedge ref_clk) begin
    if (!rst_n)
      quiet_slots <= QUIET_DIBITS;
    else if (starting || active_carrier)
      quiet_slots <= 0;
    else if (!early_carrier && !line_carrier && (mode100 || slot_end))
      quiet_slots <= quiet_slots + 1'b1;
  end

  reg [1:0] rx100_overflow_s, rx10_overflow_s, tx100_uf_s;

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      rxd          <= 2'b00;
      crs_dv       <= 1'b0;
      rx_er        <= 1'b0;
      rx100_overflow_s <= 2'b00;
      rx10_overflow_s  <= 2'b00;
      tx100_uf_s   <= 2'b00;
      fault        <= 5'd0;
    end else begin
      rxd    <= mode100 ? rxd100 : rxd10;
      crs_dv <= mode100 ? crs100 : (r10_presenting ? crs10 : r10_carrier_only);
      rx_er  <= mode100 ? er100  : er10;

      rx100_overflow_s <= {rx100_overflow_s[0], rx100_overflow};
      rx10_overflow_s  <= {rx10_overflow_s[0], rx10_overflow};
      tx100_uf_s   <= {tx100_uf_s[0], tx100_uf};

      if (rx100_uf)                        fault[0] <= 1'b1;
      if (rx100_overflow_s[1])             fault[1] <= 1'b1;
      if (rx10_uf)                         fault[2] <= 1'b1;
      if (rx10_overflow_s[1])              fault[3] <= 1'b1;
      if (tx100_uf_s[1])                   fault[4] <= 1'b1;
    end
  end

endmodule

// ---------------------------------------------------------------- asynchronous FIFO
// One entry of WIDTH bits per push, DEPTH entries (a power of two), with
// gray-coded pointers crossed through two synchronizer stages per
// direction. A push while full is rejected and sets sticky overflow in
// the write domain. The read side sees the oldest entry (dout), the
// newest it knows of (tail, valid when count is not zero) and how many
// entries it has (count).
module eth_rmii_fifo #(
    parameter integer WIDTH = 6,
    parameter integer DEPTH = 8,
    parameter integer MARK  = 0,     // `short` is count < MARK
    parameter [WIDTH-1:0] TAIL_MASK = {WIDTH{1'b1}}  // bits needed by the reader
) (
    input  wire                   wclk,
    input  wire                   wrst_n,
    input  wire                   push,
    input  wire [WIDTH-1:0]       din,
    output wire                   full,
    output reg                    crowded,   // at the last wclk edge, under three free
    output reg                    overflow,
    input  wire                   rclk,
    input  wire                   rrst_n,
    input  wire                   pop,
    output wire [WIDTH-1:0]       dout,
    output wire                   empty,
    output wire [WIDTH-1:0]       tail,
    output wire [$clog2(DEPTH):0] count,
    output reg                    short
);
  localparam integer AW = $clog2(DEPTH);
  localparam [AW:0] CAPACITY = DEPTH;

  reg [WIDTH-1:0] mem [0:DEPTH-1];
  reg [AW:0] wbin, wgray, rbin, rgray;
  reg [AW:0] wgray_s1, wgray_s2_q, rgray_s1, rgray_s2_q;
  reg wseen, rseen;
  // Keep the two synchronizer flops directly connected. On a reset edge
  // the second stage can still contain an old pointer; mask it for that
  // cycle. On release the second stage samples the reset first stage.
  always @(posedge rclk) begin
    wgray_s2_q <= wgray_s1;
    rseen <= rrst_n;
  end
  always @(posedge wclk) begin
    rgray_s2_q <= rgray_s1;
    wseen <= wrst_n;
  end
  wire [AW:0] wgray_s2 = rseen ? wgray_s2_q : 0;
  wire [AW:0] rgray_s2 = wseen ? rgray_s2_q : 0;

  function [AW:0] gray_of;
    input [AW:0] bin;
    integer i;
    begin
      gray_of[AW] = bin[AW];
      for (i = AW - 1; i >= 0; i = i - 1) gray_of[i] = bin[i + 1] ^ bin[i];
    end
  endfunction

  function [AW:0] bin_of;
    input [AW:0] gray;
    integer i;
    begin
      bin_of[AW] = gray[AW];
      for (i = AW - 1; i >= 0; i = i - 1) bin_of[i] = bin_of[i + 1] ^ gray[i];
    end
  endfunction

  wire [AW:0] wbin_sync = bin_of(wgray_s2);   // the write pointer, as the read side sees it
  wire        wr_en     = push && !full;
  // Both pointers' next values are formed ahead, so push and pop, which
  // arrive late, only select between them (issue #166).
  wire [AW:0] wbin_up = wbin + 1'b1;
  wire [AW:0] rbin_up = rbin + 1'b1;

  // Full and empty compare the Gray pointers directly, without decoding them
  // first (issue #166): full is a distance of DEPTH, which in Gray code is
  // the other pointer with its top two bits inverted.
  localparam [AW:0] FULL_GRAY = CAPACITY | (CAPACITY >> 1);
  // When wseen is low the same reset edge cleared wbin and wgray. The
  // FIFO cannot be full then. Qualify the comparison once instead of
  // masking every synchronized bit on the RAM and pointer enable paths.
  assign full  = wseen && ((wgray ^ rgray_s2_q) == FULL_GRAY);
  // Sized to the pointers, so the distance wraps with them.
  localparam [AW:0] CROWDED_ABOVE = DEPTH - 3;
  wire [AW:0] wr_count = wbin - bin_of(rgray_s2);
  assign empty = (wgray_s2 == rgray);
  // Pointer distances are modulo twice the capacity, including after wrap.
  assign count = wbin_sync - rbin;
  // count < MARK, asked as "the write pointer is one of the MARK values from
  // the read pointer up": equality tests of Gray pointers instead of a
  // decode, a subtraction and a comparison, to close 125 MHz (issue #166).
  integer   n;
  reg [AW:0] ahead;
  always @(*) begin
    short = 1'b0;
    for (n = 0; n < MARK; n = n + 1) begin
      ahead = rbin + n[AW:0];
      if (wgray_s2 == gray_of(ahead)) short = 1'b1;
    end
  end

  assign dout  = mem[rbin[AW-1:0]];
  // Read from the synchronised pointer only: logic on a synchroniser's first
  // stage can sample a bit that has not yet resolved.
  assign tail = mem[wbin_sync[AW-1:0] - 1'b1] & TAIL_MASK;

  genvar addr;
  // Qualify each row locally. At row i the write pointer is either i or
  // i+DEPTH, so the Gray code of the opposite pointer is a constant in
  // each lap. This avoids a shared full-to-RAM write-enable path.
  generate for (addr = 0; addr < DEPTH; addr = addr+1) begin : ram_write
    localparam [AW:0] ROW = addr;
    wire blocked = wseen && (rgray_s2_q == (wbin[AW] ? gray_of(ROW)
                                                    : gray_of(ROW ^ CAPACITY)));
    always @(posedge wclk)
      if (wrst_n && push && (wbin[AW-1:0] == ROW[AW-1:0]) && !blocked)
        mem[addr] <= din;
  end endgenerate

  always @(posedge wclk) begin
    if (!wrst_n) begin
      wbin      <= 0;
      wgray     <= 0;
      rgray_s1  <= 0;
      overflow  <= 1'b0;
      crowded   <= 1'b0;
    end else begin
      crowded <= (wr_count > CROWDED_ABOVE);
      if (wr_en) begin
        wbin  <= wbin_up;
        wgray <= gray_of(wbin_up);
      end
      rgray_s1 <= rgray;
      if (push && full) overflow <= 1'b1;
    end
  end

  always @(posedge rclk) begin
    if (!rrst_n) begin
      rbin      <= 0;
      rgray     <= 0;
      wgray_s1  <= 0;
    end else begin
      if (pop) begin
        rbin  <= rbin_up;
        rgray <= gray_of(rbin_up);
      end
      wgray_s1 <= wgray;
    end
  end
endmodule

`default_nettype wire
