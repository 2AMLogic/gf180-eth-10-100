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
// claims no spec row as met: row 5's setup, hold and output delay are
// written down as constraints (rtl/constraints/rmii.sdc) for later STA.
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
//            The writer holds the last nibble for delimiter validation.
//            A bad end delimiter corrupts that nibble and asserts rx_er.
//   RX 10 Mb/s.  eth_10baset delivers the bits after the SFD with rx_valid,
//            ends a frame with rx_eop or abandons it with rx_error. The RMII
//            frame starts with the first bit: the full preamble and SFD (64
//            bits) are regenerated while the payload fills the buffer, then
//            one di-bit is held for ten ref_clk cycles, bit 0 in rxd[0]. A
//            frame with a dangling bit or a receive error ends with the
//            an error slot (rxd 00, crs_dv 1, rx_er 1), the dangling bit dropped.
//   CRS_DV.  The registered port follows synchronized line-side activity,
//            with rxd 00 until the decoder has buffered data or rxd 10
//            for false carrier at 100 Mb/s. When carrier is lost, CRS_DV
//            is low for the first di-bit of a nibble and high for the
//            second while valid data drains, then
//            stays low. At 10 Mb/s each level lasts ten REF_CLK cycles.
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
//   5. Receive carrier, false carrier and line-domain faults into ref_clk:
//      two synchronizer stages each. Carrier stays low between frames,
//      and receive FIFO overflow is sticky in the FIFO's write domain.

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

    // 10BASE-T line side, synchronous to ten_clk.
    input  wire       ten_clk,
    output reg        tx_bit,
    output reg        tx_bit_valid,
    input  wire       rx_bit,
    input  wire       rx_bit_valid,
    input  wire       rx_bit_eop,
    input  wire       rx_bit_error,
    input  wire       rx_bit_carrier,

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

  // The interframe gap exceeds the receive buffering delay. These levels
  // announce carrier loss while the still-valid data is in the FIFOs.
  reg [1:0] rx100_carrier_s, rx100_false_s, rx10_carrier_s;
  always @(posedge ref_clk) begin
    if (!rst_n) begin
      rx100_carrier_s <= 2'b00;
      rx100_false_s   <= 2'b00;
      rx10_carrier_s  <= 2'b00;
    end else begin
      rx100_carrier_s <= {rx100_carrier_s[0], rx_carrier};
      rx100_false_s   <= {rx100_false_s[0], rx_false_carrier};
      rx10_carrier_s  <= {rx10_carrier_s[0], rx_bit_carrier};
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
  reg [5:0] tx100_din;

  reg [3:0] cell_cnt;      // 0..9 within a 10 Mb/s di-bit cell
  reg [5:0] dibit_cnt;     // di-bits of this frame at their mid-cell sample
  reg       push1;         // bit 0 of a di-bit was queued; bit 1 is due
  reg       tx10_push;
  reg [2:0] tx10_din;

  wire tx_start = tx_en & ~tx_en_q;
  wire tx_stop  = ~tx_en & tx_en_q;

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      tx_en_q      <= 1'b0;
      tx_mode100   <= 1'b0;
      skip_cnt     <= 3'd0;
      half_pending <= 1'b0;
      half         <= 2'b00;
      tx100_open   <= 1'b0;
      tx100_push   <= 1'b0;
      tx100_din    <= 6'd0;
      cell_cnt     <= 4'd0;
      dibit_cnt    <= 6'd0;
      push1        <= 1'b0;
      tx10_push    <= 1'b0;
      tx10_din     <= 3'd0;
    end else begin
      tx_en_q    <= tx_en;
      tx100_push <= 1'b0;
      tx10_push  <= 1'b0;

      if (tx_start) begin
        // The di-bit of this edge is the frame's first.
        tx_mode100   <= mode100;
        skip_cnt     <= 3'd3;
        half_pending <= 1'b0;
        tx100_open   <= 1'b0;
        cell_cnt     <= 4'd0;
        dibit_cnt    <= 6'd0;
        push1        <= 1'b0;
        if (!mode100) begin
          tx10_push <= 1'b1;
          tx10_din  <= {K_START, 1'b0};
        end
      end else if (tx_en) begin
        if (tx_mode100) begin
          if (skip_cnt != 3'd0) begin
            skip_cnt <= skip_cnt - 3'd1;
          end else if (!half_pending) begin
            half         <= txd;
            half_pending <= 1'b1;
          end else begin
            tx100_push   <= 1'b1;
            tx100_din    <= {K_DATA, txd, half};
            half_pending <= 1'b0;
            tx100_open   <= 1'b1;
          end
        end else begin
          if (cell_cnt == 4'd9) cell_cnt <= 4'd0;
          else                  cell_cnt <= cell_cnt + 4'd1;
          if (cell_cnt == 4'd5) begin
            if (dibit_cnt >= 6'd32) begin
              tx10_push <= 1'b1;
              tx10_din  <= {K_DATA, txd[0]};
              push1     <= 1'b1;
            end else begin
              dibit_cnt <= dibit_cnt + 6'd1;
            end
          end else if ((cell_cnt == 4'd6) && push1) begin
            tx10_push <= 1'b1;
            tx10_din  <= {K_DATA, txd[1]};
            push1     <= 1'b0;
          end
        end
      end

      if (tx_stop) begin
        half_pending <= 1'b0;
        push1        <= 1'b0;
        if (tx_mode100 && tx100_open) begin
          tx100_push <= 1'b1;
          tx100_din  <= {K_END, 4'h0};
        end
        tx100_open <= 1'b0;
      end
    end
  end

  // ---------------------------------------------------------------- TX 100 Mb/s (line_clk)
  wire [5:0] tx100_head, tx100_tail;
  wire [$clog2(TX100_DEPTH):0] tx100_count;
  wire       tx100_full, tx100_empty, tx100_pop;

  eth_rmii_fifo #(.WIDTH(6), .DEPTH(TX100_DEPTH)) u_tx100 (
      .wclk(ref_clk), .wrst_n(rst_n), .push(tx100_push), .din(tx100_din),
      .full(tx100_full), .overflow(),
      .rclk(line_clk), .rrst_n(rst_n), .pop(tx100_pop),
      .dout(tx100_head), .empty(tx100_empty), .tail(tx100_tail), .count(tx100_count)
  );

  wire [1:0] tx100_kind = tx100_head[5:4];
  reg        t100_in_frame;
  reg        tx100_uf;

  // The first nibble waits for TX100_START nibbles, or for the whole frame.
  wire t100_start_ok = (tx100_count >= TX100_START) || (tx100_tail[5:4] == K_END);
  wire t100_take = !tx100_empty && (t100_in_frame
                                    ? ((tx100_kind == K_DATA) || (tx100_kind == K_END))
                                    : ((tx100_kind != K_DATA) || t100_start_ok));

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
          if (!tx100_empty && (tx100_kind == K_DATA)) begin
            tx_nibble <= tx100_head[3:0];
            tx_valid  <= 1'b1;
          end else begin
            tx_valid <= 1'b0;
            if (tx100_empty) tx100_uf <= 1'b1;
            t100_in_frame <= 1'b0;
          end
        end else begin
          if (!tx100_empty && (tx100_kind == K_DATA) && t100_start_ok) begin
            tx_nibble     <= tx100_head[3:0];
            tx_valid      <= 1'b1;
            t100_in_frame <= 1'b1;
          end else begin
            tx_valid <= 1'b0;
          end
        end
      end
    end
  end

  assign tx100_pop = tx_ready && t100_take;

  // ---------------------------------------------------------------- RX 100 Mb/s writer (line_clk)
  reg rx100_pending;
  reg rx100_bad;
  reg [3:0] rx100_hold;
  reg rx100_push;
  reg [5:0] rx100_din;

  wire rx100_close = rx_eop || (rx_error && !rx_in_frame);
  wire rx100_bad_end = rx_error && !rx100_bad;

  always @(posedge line_clk) begin
    if (!rst_n) begin
      rx100_pending <= 1'b0;
      rx100_bad     <= 1'b0;
      rx100_hold    <= 4'h0;
      rx100_push    <= 1'b0;
      rx100_din     <= 6'd0;
    end else begin
      rx100_push <= 1'b0;
      if (rx100_close) begin
        // Keep the last nibble until /R/ resolves the packet. On a bad
        // delimiter, flip a bit of the held FCS so the MAC rejects it
        // even with RX_ER disconnected. A coding error already replaced it.
        rx100_push    <= rx100_pending || rx_error;
        rx100_din     <= {1'b1, rx100_bad || rx_error,
                          rx100_pending ? (rx100_hold ^ {3'b0, rx100_bad_end}) : 4'h5};
        rx100_pending <= 1'b0;
        rx100_bad     <= 1'b0;
      end else if (rx_valid || rx_error) begin
        rx100_push    <= rx100_pending;
        rx100_din     <= {1'b0, rx100_bad, rx100_hold};
        rx100_pending <= 1'b1;
        rx100_bad     <= rx100_bad || rx_error;
        rx100_hold    <= (rx100_bad || rx_error) ? 4'h5 : rx_nibble;
      end
    end
  end

  // ---------------------------------------------------------------- RX 100 Mb/s reader (ref_clk)
  wire [5:0] rx100_head, rx100_tail;
  wire [$clog2(RX100_DEPTH):0] rx100_count;
  wire       rx100_empty, rx100_overflow, rx100_pop;

  eth_rmii_fifo #(.WIDTH(6), .DEPTH(RX100_DEPTH)) u_rx100 (
      .wclk(line_clk), .wrst_n(rst_n), .push(rx100_push), .din(rx100_din),
      .full(), .overflow(rx100_overflow),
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

  wire r100_start_ok = (rx100_count >= RX100_START) || rx100_tail[5];
  wire r100_starting = (r100_state == R_IDLE) && r100_start_ok;
  wire r100_switch   = (r100_state == R_DATA) && r100_pair && !r100_cur[5];

  assign rx100_pop = !rx100_empty && (r100_starting || r100_switch);

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      r100_state <= R_IDLE;
      r100_pre   <= 3'd0;
      r100_cur   <= 6'd0;
      r100_pair  <= 1'b0;
      rxd100     <= 2'b00;
      crs100     <= 1'b0;
      er100      <= 1'b0;
      rx100_uf   <= 1'b0;
    end else begin
      if (rx100_pop)
        r100_cur <= rx100_head;
      case (r100_state)
        R_IDLE: begin
          rxd100 <= (rx100_carrier_s[1] && rx100_false_s[1]) ? 2'b10 : 2'b00;
          crs100 <= rx100_carrier_s[1];
          er100  <= 1'b0;
          if (rx100_pop) begin
            r100_state <= R_PRE;
            r100_pre   <= 3'd4;
            r100_pair  <= 1'b0;
          end
        end
        R_PRE: begin
          rxd100   <= 2'b01;
          crs100   <= rx100_carrier_s[1] || (r100_pre == 3'd4) || r100_pre[0];
          er100    <= 1'b0;
          r100_pre <= r100_pre - 3'd1;
          if (r100_pre == 3'd1) r100_state <= R_DATA;
        end
        default: begin  // R_DATA
          rxd100 <= r100_pair ? r100_cur[3:2] : r100_cur[1:0];
          crs100 <= rx100_carrier_s[1] || r100_pair;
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

  eth_rmii_fifo #(.WIDTH(3), .DEPTH(TX10_DEPTH)) u_tx10 (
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

  wire t10_start = !tx10_empty && (tx10_head[2:1] == K_START);
  wire t10_bit   = !tx10_empty && (tx10_head[2:1] == K_DATA);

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
                tx_bit    <= tx10_head[0];
                t10_state <= T10_DATA;
              end else begin
                tx_bit_valid <= 1'b0;
                t10_state    <= T10_IDLE;
              end
            end
          end
          default: begin  // T10_DATA
            if (t10_bit) begin
              tx_bit <= tx10_head[0];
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
  assign tx10_pop = pre_cell && !tx10_empty && (
      (t10_state == T10_IDLE)
      || ((t10_state == T10_PRE) && (t10_pre == 7'd1) && t10_bit)
      || ((t10_state == T10_DATA) && t10_bit));

  // ---------------------------------------------------------------- RX 10 Mb/s writer (ten_clk)
  reg rx10_odd;     // the first bit of a pair is held in rx10_bit
  reg rx10_open;
  reg rx10_bit;
  reg rx10_push;
  reg [3:0] rx10_din;

  always @(posedge ten_clk) begin
    if (!rst_n) begin
      rx10_odd  <= 1'b0;
      rx10_bit  <= 1'b0;
      rx10_open <= 1'b0;
      rx10_push <= 1'b0;
      rx10_din  <= 4'd0;
    end else begin
      rx10_push <= 1'b0;
      if (rx_bit_valid) begin
        rx10_open <= 1'b1;
        if (!rx10_odd) begin
          rx10_odd <= 1'b1;
          rx10_bit <= rx_bit;
        end else begin
          rx10_push <= 1'b1;
          rx10_din  <= {K_DATA, rx_bit, rx10_bit};
          rx10_odd  <= 1'b0;
        end
      end else if (rx10_open && (rx_bit_eop || rx_bit_error)) begin
        rx10_push <= 1'b1;
        // A dangling bit cannot be presented: the frame is an error one.
        rx10_din  <= (rx_bit_error || rx10_odd) ? {K_ERR, 2'b00} : {K_END, 2'b00};
        rx10_open <= 1'b0;
        rx10_odd  <= 1'b0;
      end
    end
  end

  // ---------------------------------------------------------------- RX 10 Mb/s reader (ref_clk)
  wire [3:0] rx10_head;
  wire       rx10_empty, rx10_overflow, rx10_pop;

  eth_rmii_fifo #(.WIDTH(4), .DEPTH(RX10_DEPTH)) u_rx10 (
      .wclk(ten_clk), .wrst_n(rst_n), .push(rx10_push), .din(rx10_din),
      .full(), .overflow(rx10_overflow),
      .rclk(ref_clk), .rrst_n(rst_n), .pop(rx10_pop),
      .dout(rx10_head), .empty(rx10_empty), .tail(), .count()
  );

  reg [3:0] slot_cnt;      // 0..9 within an RMII di-bit's ten cycles
  wire slot_end = (slot_cnt == 4'd9);

  localparam [2:0] T_IDLE = 3'd0;
  localparam [2:0] T_PRE  = 3'd1;
  localparam [2:0] T_DATA = 3'd2;
  localparam [2:0] T_PAD  = 3'd3;
  localparam [2:0] T_ERR  = 3'd4;

  reg [2:0] r10_state;
  reg [5:0] r10_pre;
  reg [1:0] r10_cur;
  reg [3:0] r10_nxt;
  reg       r10_have_nxt, r10_second;
  reg       r10_presenting;
  reg [1:0] rxd10;
  reg       crs10, er10, rx10_uf;

  wire [1:0] rx10_kind      = rx10_head[3:2];
  wire       rx10_have      = !rx10_empty;
  wire r10_starting = (r10_state == T_IDLE) && rx10_have && (rx10_kind == K_DATA);
  wire r10_discard  = (r10_state == T_IDLE) && rx10_have && (rx10_kind != K_DATA);
  wire r10_consuming = (r10_state == T_DATA) && r10_have_nxt && (r10_nxt[3:2] == K_DATA);
  wire r10_filling   = ((r10_state == T_PRE) && !r10_have_nxt && rx10_have)
                       || (r10_consuming && rx10_have);
  assign rx10_pop = slot_end && (r10_filling || r10_starting || r10_discard);

  always @(posedge ref_clk) begin
    if (!rst_n) begin
      slot_cnt      <= 4'd0;
      r10_state     <= T_IDLE;
      r10_pre       <= 6'd0;
      r10_cur       <= 2'b00;
      r10_nxt       <= 4'd0;
      r10_have_nxt  <= 1'b0;
      r10_second    <= 1'b0;
      r10_presenting <= 1'b0;
      rxd10         <= 2'b00;
      crs10         <= 1'b0;
      er10          <= 1'b0;
      rx10_uf       <= 1'b0;
    end else begin
      if (slot_end) slot_cnt <= 4'd0;
      else          slot_cnt <= slot_cnt + 4'd1;

      if (slot_end) begin
        r10_presenting <= (r10_state != T_IDLE);
        if (r10_filling) begin
          r10_nxt      <= rx10_head;
          r10_have_nxt <= 1'b1;
        end else if (r10_consuming) begin
          r10_have_nxt <= 1'b0;
        end
        if (r10_starting) begin
          r10_cur      <= rx10_head[1:0];
          r10_have_nxt <= 1'b0;
        end

        case (r10_state)
          T_IDLE: begin
            rxd10 <= 2'b00;
            crs10 <= 1'b0;
            er10  <= 1'b0;
            if (r10_starting) begin
              r10_state  <= T_PRE;
              r10_pre    <= 6'd32;
              r10_second <= 1'b0;
            end
          end
          T_PRE: begin
            // 7 x 0x55 then 0xD5, low di-bit first: 01 thirty-one times, then 11.
            rxd10   <= (r10_pre == 6'd1) ? 2'b11 : 2'b01;
            crs10   <= rx10_carrier_s[1] || (r10_pre == 6'd32) || r10_pre[0];
            er10    <= 1'b0;
            r10_pre <= r10_pre - 6'd1;
            if (r10_pre == 6'd1) r10_state <= T_DATA;
          end
          T_DATA: begin
            if (!r10_have_nxt) begin
              rxd10     <= 2'b00;
              crs10     <= 1'b0;
              er10      <= 1'b0;
              r10_state <= T_IDLE;
              rx10_uf   <= 1'b1;
            end else begin
              rxd10 <= r10_cur;
              crs10 <= rx10_carrier_s[1] || r10_second;
              er10  <= 1'b0;
              case (r10_nxt[3:2])
                K_DATA: begin
                  r10_cur    <= r10_nxt[1:0];
                  r10_second <= ~r10_second;
                end
                K_END:   r10_state <= r10_second ? T_IDLE : T_PAD;
                default: r10_state <= T_ERR;
              endcase
            end
          end
          T_PAD: begin
            rxd10     <= 2'b00;
            crs10     <= 1'b1;
            er10      <= 1'b0;
            r10_state <= T_IDLE;
          end
          default: begin  // T_ERR
            rxd10     <= 2'b00;
            crs10     <= 1'b1;
            er10      <= 1'b1;
            r10_state <= T_IDLE;
          end
        endcase
      end
    end
  end

  // ---------------------------------------------------------------- outputs and faults (ref_clk)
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
      crs_dv <= mode100 ? crs100 : (r10_presenting ? crs10 : rx10_carrier_s[1]);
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
    parameter integer DEPTH = 8
) (
    input  wire                   wclk,
    input  wire                   wrst_n,
    input  wire                   push,
    input  wire [WIDTH-1:0]       din,
    output wire                   full,
    output reg                    overflow,
    input  wire                   rclk,
    input  wire                   rrst_n,
    input  wire                   pop,
    output wire [WIDTH-1:0]       dout,
    output wire                   empty,
    output wire [WIDTH-1:0]       tail,
    output wire [$clog2(DEPTH):0] count
);
  localparam integer AW = $clog2(DEPTH);
  localparam [AW:0] CAPACITY = DEPTH;

  reg [WIDTH-1:0] mem [0:DEPTH-1];
  reg [AW:0] wbin, wgray, rbin, rgray;
  reg [AW:0] wgray_s1, wgray_s2, rgray_s1, rgray_s2;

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

  wire [AW:0] rbin_sync = bin_of(rgray_s2);   // the read pointer, as the write side sees it
  wire [AW:0] wbin_sync = bin_of(wgray_s2);   // the write pointer, as the read side sees it
  // Pointer distances are modulo twice the capacity, including after wrap.
  wire [AW:0] wr_count  = wbin - rbin_sync;
  wire [AW:0] wr_en     = push && !full;
  wire [AW:0] wbin_next = wbin + wr_en;
  wire [AW:0] rbin_next = rbin + pop;

  assign full  = (wr_count == CAPACITY);
  assign empty = (wbin_sync == rbin);
  assign count = wbin_sync - rbin;
  assign dout  = mem[rbin[AW-1:0]];
  assign tail  = mem[wbin_sync[AW-1:0] - 1'b1];

  always @(posedge wclk) begin
    if (!wrst_n) begin
      wbin      <= 0;
      wgray     <= 0;
      rgray_s1  <= 0;
      rgray_s2  <= 0;
      overflow  <= 1'b0;
    end else begin
      wbin  <= wbin_next;
      wgray <= gray_of(wbin_next);
      rgray_s1 <= rgray;
      rgray_s2 <= rgray_s1;
      if (wr_en) mem[wbin[AW-1:0]] <= din;
      if (push && full) overflow <= 1'b1;
    end
  end

  always @(posedge rclk) begin
    if (!rrst_n) begin
      rbin      <= 0;
      rgray     <= 0;
      wgray_s1  <= 0;
      wgray_s2  <= 0;
    end else begin
      rbin  <= rbin_next;
      rgray <= gray_of(rbin_next);
      wgray_s1 <= wgray;
      wgray_s2 <= wgray_s1;
    end
  end
endmodule

`default_nettype wire
