// eth_mdio.v -- IEEE 802.3 Clause 22 management slave: the MDC/MDIO frame
// and registers 0 to 6.
//
// The management interface the station (the MAC) uses to configure the PHY
// and read its status, for proposed spec row 6 and section 6.4:
//
//   mdc   (from the station) --> serial engine --> register block 0..6
//   mdio  (bidirectional)   <-- read data, driven for a read's turnaround
//                               and data bits, released otherwise
//
// The digital harness verifies it bit for bit against
// verification/mdio_model.py, a golden model that shares no structure with
// this file (verification/test_mdio.py through the test-only top
// verification/mdio_tb.v, run by verification/run_cocotb.py or `klt
// functional-verification verification/request-mdio.json`). No spec row is
// claimed as met by it.
//
// Clocking. The serial engine is clocked by MDC itself: MDIO is sampled on
// the rising edge of MDC, as Clause 22 defines, and read data is launched
// on the falling edge so it is stable for the next rising edge. The spec's
// clocks (50 MHz REF_CLK, the 125 MHz multiplier) are too slow to sample a
// 20 MHz MDC, and MDC may stop between frames. `clk` is the clock of the
// rest of the PHY: the status inputs belong to it and the control outputs
// are returned to it. An asynchronous reset, active low, clears both.
//
// Frame. 32 ones of preamble (more accepted: the counter saturates), the
// start field 01, opcode 10 for a read and 01 for a write, the 5-bit PHY
// address and 5-bit register address (MSB first), 2 turnaround bits and
// 16 data bits (MSB first). A start field or opcode other than those ends
// the frame where it stands and the hunt for a preamble restarts at the
// next bit; so does a read whose first turnaround bit is low, an invalid
// turnaround, and no driving happens. A frame for another PHY address is
// consumed to its last bit without effect. Preamble suppression is not
// supported (status bit 1.6 reads 0). A released line reads as 1: the
// external pull-up.
//
// Turnaround. A read: the station releases the line for the first
// turnaround bit; the PHY drives 0 for the second bit and the 16 data
// bits, and releases the line after the last one. A write: the station
// drives both turnaround bits (00 or 10; the PHY takes no notice) and the
// PHY never drives.
//
// Register rules, from the Clause 22 register definitions as the datasheets
// the spec's row 6 cites tabulate them (TI DP83822 SNLS505H Tables 8-1 to
// 8-7; DP83848C SNLS266E Tables 6-9 to 6-16). The model's docstring holds
// the same list.
//
//   0  control   Bit 15 reset and bit 9 restart auto-negotiation: writing
//                1 self-clears (reads 0). Restart requires enable bit 12 in
//                the same write. Bits 14:10 and 8:7 read and write. Bits
//                6:0 are reserved and read 0. The reset value is 0x1000
//                (auto-negotiation enabled). A write with bit 15 set
//                restores every register regardless of the other bits.
//   1  status    Read-only. Bits 14:11 are 1 (100BASE-TX and 10BASE-T, full
//                and half duplex), bit 3 is 1 (auto-negotiation able),
//                and bit 0 is 1 (extended registers). Bits 15 and 10:6 are
//                0. Bit 5 follows an input. Link status (bit 2) latches low
//                on a link failure. A read while the link is up sets it
//                again. Bits 4 (remote fault) and 1 (jabber) latch high
//                and a read of this register clears them. Each read
//                returns the latched values before updating them.
//   2, 3         The PHY identifier, bits 31:16 and 15:0: OUI[21:0] in
//                31:10, the 6-bit model in 9:4, the 4-bit revision in 3:0.
//   4  AN advertisement   Bits 13, 11, 10, 8:5 and 4:0 read and write.
//                Bits 15, 14, 12 and 9 read 0 and ignore writes. This
//                base-page-only PHY cannot advertise next pages. Reset 0x01E1.
//   5  link partner ability   Read-only: the link code word received, bit
//                12 forced to 0.
//   6  AN expansion   Read-only. Bit 4 (parallel detection fault) and bit
//                1 (page received) latch high and a read clears them; bits
//                3 and 0 follow inputs; bit 2 and 15:5 are 0.
//   7..31        The register extension: read ext_rd_data by ext_rd_addr,
//                and an accepted write is ext_we, ext_addr and ext_data on
//                clk. With ext_rd_data at 0 they read 0 and ignore writes.
//
// The status inputs cross from clk to MDC through two stages (the link
// partner word is quasi-static: it changes only when the Clause 28
// receiver accepts a link code word). A link loss is captured on clk even
// while MDC is stopped and transferred to the latched-low status bit.
// The register block crosses back through a toggle. bmcr, anar and last_event
// stay stable until the next write a whole frame later. clk captures them
// within three edges of the toggle. Each reset or enabled restart request
// produces one clk pulse.
//
// Register extension (addresses 7 to 31). A design with vendor registers
// supplies their read data on ext_rd_data, selected by ext_rd_addr: the
// five register address bits of a read, valid from the edge after the
// address arrived until the edge that samples the first turnaround bit, a
// whole MDC period, so the data only has to be a function of registered
// values in the MDC domain. An accepted write to 7..31 reaches clk as one
// ext_we pulse with ext_addr and ext_data, through the same toggle as the
// register block, one frame after the write. With ext_rd_data tied to 0
// the extension reads 0 and ignores writes, as before.
//
// The pad. With TRISTATE_PAD at 1 (the default) the module drives the mdio
// inout itself: driving ? mdio_out : z, and a released line reads as 1 (the
// external pull-up), which is what a bench wants. At 0 the pad cell's
// tristate is outside: mdio_o and mdio_oe go to its output buffer and
// mdio_i is its input buffer, and nothing drives mdio. Synthesis needs the
// 0: Yosys has "only limited support for tri-state logic" and resolves the
// internal form into a direct driver on the line, so the integrated top
// hands the pad its three signals instead (flow/README.md).
//
// The port list is provisional until the spec is ratified (issue #1).
// The latch-high event inputs (remote_fault, jabber_detect,
// parallel_detect_fault, page_received) are sampled on MDC through two
// stages, so each must be held for at least two MDC rising edges (up to
// 800 ns at 2.5 MHz, and indefinitely while MDC is stopped); a one-clk
// pulse can be dropped.
// Integration into a top level, the pad (the pull-up, the tristate cell)
// and the Clause 28 state machine that would drive the status inputs are
// not modelled here.

`default_nettype none

module eth_mdio #(
    // No default on purpose: the address is the board's strap and the
    // identifier is assigned to the design, so a design that leaves either
    // out does not elaborate (Icarus -g2012, Yosys read_verilog -sv).
    parameter [4:0]  PHY_ADDR,
    parameter [31:0] PHY_ID,
    // 1: the module drives the mdio inout (a bench, a pull-up outside).
    // 0: the pad cell's tristate is outside; mdio_i, mdio_o and mdio_oe
    // are its buffers.
    parameter TRISTATE_PAD = 1
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mdc,
    inout  wire        mdio,
    // 1 while this PHY drives mdio: a read's turnaround zero and data bits.
    output wire        mdio_oe,
    // The pad cell's buffers when TRISTATE_PAD is 0 (mdio_o is the data
    // the line would carry; unused at 1).
    input  wire        mdio_i,
    output wire        mdio_o,

    // The register extension, addresses 7 to 31 (see the header).
    input  wire [15:0] ext_rd_data,        // MDC domain, by ext_rd_addr
    output wire [4:0]  ext_rd_addr,        // MDC domain
    output reg         ext_we,             // clk: one pulse per accepted write
    output reg  [4:0]  ext_addr,           // clk
    output reg  [15:0] ext_data,           // clk

    // Status inputs, synchronous to clk.
    input  wire        link_up,               // 1.2, latched low
    input  wire        an_complete,           // 1.5
    input  wire        remote_fault,          // 1.4, latched high until read
    input  wire        jabber_detect,         // 1.1, latched high until read
    input  wire [15:0] lp_ability,            // register 5
    input  wire        parallel_detect_fault, // 6.4, latched high until read
    input  wire        lp_next_page_able,     // 6.3
    input  wire        page_received,         // 6.1, latched high until read
    input  wire        lp_an_able,            // 6.0

    // The register block as the rest of the PHY sees it, synchronous to clk.
    output reg  [15:0] control,               // register 0
    output reg  [15:0] an_advertisement,      // register 4
    output reg         phy_reset,             // one clk pulse per 0.15 write
    output reg         an_restart             // one clk pulse per enabled restart request
);

  localparam [15:0] BMCR_RESET    = 16'h1000;  // auto-negotiation enabled, nothing else
  localparam [15:0] BMCR_WRITABLE = 16'h7D80;  // bits 14:10 and 8:7
  localparam [15:0] ANAR_RESET    = 16'h01E1;  // every 10/100 ability, selector 00001
  localparam [15:0] ANAR_WRITABLE = 16'h2DFF;  // 13, 11, 10, 8:5 and the selector
  localparam [15:0] BMSR_ABILITIES = 16'h7809; // 10/100 full and half duplex, auto-negotiation, extended registers

  localparam [1:0] HUNT  = 2'd0;   // counting the preamble
  localparam [1:0] START = 2'd1;   // the 0 of the start field arrived; its 1 is next
  localparam [1:0] FIELD = 2'd2;   // opcode, addresses, turnaround, data

  localparam [1:0] EVT_NONE    = 2'd0;
  localparam [1:0] EVT_RESET   = 2'd1;
  localparam [1:0] EVT_RESTART = 2'd2;

  // ---------------------------------------------------------------- MDC domain

  // The line as the receiver sees it: with the pad's tristate inside, a
  // released line reads as 1 (the pull-up); with it outside, the pad's
  // input buffer.
  wire mdio_in = TRISTATE_PAD ? ((mdio === 1'b0) ? 1'b0 : 1'b1) : mdio_i;

  reg [1:0]  state;
  reg [5:0]  ones;         // consecutive ones of the preamble, 0..32
  reg [4:0]  count;        // field bits received, 0..29
  reg [28:0] hist;         // the field bits so far, the newest in bit 0
  reg        go;           // a read of this PHY passed its turnaround: driving from the next falling edge
  reg [15:0] value;        // the word that read returns

  reg [15:0] bmcr;
  reg [15:0] anar;
  reg        link_latched, remote_fault_latched, jabber_latched, parallel_fault_latched, page_latched;

  // The status inputs through two stages on MDC. flags: link_up, an_complete,
  // remote_fault, jabber_detect, parallel_detect_fault, lp_next_page_able,
  // page_received, lp_an_able, MSB first.
  wire [7:0]  flags = {link_up, an_complete, remote_fault, jabber_detect,
                       parallel_detect_fault, lp_next_page_able, page_received, lp_an_able};
  reg  [7:0]  flags_s1, flags_s2;
  reg  [15:0] lp_s1, lp_s2;

  // A clk-domain loss request stays put until MDC has sampled it. The
  // third MDC stage acknowledges the event after it reaches the latch.
  reg         loss_request;
  reg [2:0]   loss_sync;
  wire        link_ok = flags_s2[7] && (loss_sync[1] == loss_sync[2]);

  // The field bits with the one being sampled: the k bits received most
  // recently are rx[k-1:0], the oldest in the highest bit.
  wire [29:0] rx = {hist, mdio_in};

  function hit;
    input [4:0] phyad;
    begin
      hit = (phyad == PHY_ADDR);
    end
  endfunction

  wire [4:0]  ta_regad   = rx[5:1];
  wire        ta_read    = (rx[12:11] == 2'b10) && hit(rx[10:6]);
  wire [15:0] wr_data    = rx[15:0];
  wire [4:0]  wr_regad   = rx[22:18];
  wire        wr_write   = (rx[29:28] == 2'b01) && hit(rx[27:23]);
  wire        op_bad     = (rx[1:0] != 2'b01) && (rx[1:0] != 2'b10);

  function [15:0] read_value;
    input [4:0] address;
    begin
      case (address)
        5'd0:    read_value = bmcr;
        5'd1:    read_value = BMSR_ABILITIES | {10'b0, flags_s2[6], remote_fault_latched, 1'b0,
                                               (link_latched && link_ok), jabber_latched, 1'b0};
        5'd2:    read_value = PHY_ID[31:16];
        5'd3:    read_value = PHY_ID[15:0];
        5'd4:    read_value = anar;
        5'd5:    read_value = lp_s2 & 16'hEFFF;   // bit 12 is reserved
        5'd6:    read_value = {11'b0, parallel_fault_latched, flags_s2[2], 1'b0, page_latched, flags_s2[0]};
        default: read_value = ext_rd_data;
      endcase
    end
  endfunction

  // The extension's read address: the five register bits, in hist[4:0]
  // from the edge after they arrived until the edge that samples the first
  // turnaround bit and takes read_value.
  assign ext_rd_addr = hist[4:0];

  reg        write_toggle;   // flips at every write this PHY accepts
  reg [1:0]  last_event;          // the event of the last accepted write

  // The last accepted write, for the extension: whether it was to 7..31,
  // its address and its data, held until the next write.
  reg        ext_wr_hit;
  reg [4:0]  ext_wr_addr;
  reg [15:0] ext_wr_data;

  always @(posedge mdc or negedge rst_n) begin
    if (!rst_n) begin
      state <= HUNT;
      ones  <= 6'd0;
      count <= 5'd0;
      hist  <= 29'd0;
      go    <= 1'b0;
      value <= 16'd0;
      bmcr  <= BMCR_RESET;
      anar  <= ANAR_RESET;
      link_latched           <= 1'b0;
      remote_fault_latched   <= 1'b0;
      jabber_latched         <= 1'b0;
      parallel_fault_latched <= 1'b0;
      page_latched           <= 1'b0;
      loss_sync    <= 3'b000;
      flags_s1     <= 8'd0;
      flags_s2     <= 8'd0;
      lp_s1        <= 16'd0;
      lp_s2        <= 16'd0;
      write_toggle <= 1'b0;
      last_event   <= EVT_NONE;
      ext_wr_hit   <= 1'b0;
      ext_wr_addr  <= 5'd0;
      ext_wr_data  <= 16'd0;
    end else begin
      go <= 1'b0;

      loss_sync <= {loss_sync[1:0], loss_request};
      flags_s1 <= flags;
      flags_s2 <= flags_s1;
      lp_s1    <= lp_ability;
      lp_s2    <= lp_s1;

      // The latches, from the synchronized inputs as they stand.
      if (!link_ok)     link_latched <= 1'b0;
      if (flags_s2[5])  remote_fault_latched <= 1'b1;
      if (flags_s2[4])  jabber_latched <= 1'b1;
      if (flags_s2[3])  parallel_fault_latched <= 1'b1;
      if (flags_s2[1])  page_latched <= 1'b1;

      case (state)
        HUNT:
          if (mdio_in) begin
            if (ones != 6'd32) ones <= ones + 6'd1;
          end else if (ones == 6'd32) begin
            state <= START;
          end else begin
            ones <= 6'd0;
          end
        START:
          if (mdio_in) begin
            state <= FIELD;
            count <= 5'd0;
            hist  <= 29'd0;
          end else begin
            state <= HUNT;
            ones  <= 6'd0;
          end
        FIELD: begin
          hist  <= {hist[27:0], mdio_in};
          count <= count + 5'd1;
          if (count == 5'd1 && op_bad) begin
            state <= HUNT;
            ones  <= 6'd0;
          end else if (count == 5'd12 && ta_read) begin
            if (mdio_in) begin
              go    <= 1'b1;
              value <= read_value(ta_regad);
              if (ta_regad == 5'd1) begin
                link_latched <= flags_s2[7];
                if (!flags_s2[5]) remote_fault_latched <= 1'b0;
                if (!flags_s2[4]) jabber_latched <= 1'b0;
              end
              if (ta_regad == 5'd6) begin
                if (!flags_s2[3]) parallel_fault_latched <= 1'b0;
                if (!flags_s2[1]) page_latched <= 1'b0;
              end
            end else begin
              state <= HUNT;   // invalid turnaround
              ones  <= 6'd0;
            end
          end else if (count == 5'd29) begin
            state <= HUNT;
            ones  <= 6'd0;
            if (wr_write) begin
              write_toggle <= ~write_toggle;
              ext_wr_hit   <= (wr_regad >= 5'd7);
              ext_wr_addr  <= wr_regad;
              ext_wr_data  <= wr_data;
              case (wr_regad)
                5'd0: if (wr_data[15]) begin
                  bmcr <= BMCR_RESET;
                  anar <= ANAR_RESET;
                  last_event <= EVT_RESET;
                  link_latched           <= 1'b0;
                  remote_fault_latched   <= 1'b0;
                  jabber_latched         <= 1'b0;
                  parallel_fault_latched <= 1'b0;
                  page_latched           <= 1'b0;
                end else begin
                  bmcr <= wr_data & BMCR_WRITABLE;
                  last_event <= (wr_data[12] && wr_data[9]) ? EVT_RESTART : EVT_NONE;
                end
                5'd4: begin
                  anar <= wr_data & ANAR_WRITABLE;
                  last_event <= EVT_NONE;
                end
                default: last_event <= EVT_NONE;
              endcase
            end
          end
        end
        default: state <= HUNT;
      endcase
    end
  end

  // Read data leaves on the falling edge: the turnaround zero after the
  // first turnaround bit was sampled, then a data bit per falling edge, and
  // the line is released after the last data bit was sampled.
  reg        driving;
  reg        mdio_out;
  reg [15:0] tx_shift;
  reg [4:0]  tx_count;

  always @(negedge mdc or negedge rst_n) begin
    if (!rst_n) begin
      driving    <= 1'b0;
      mdio_out <= 1'b0;
      tx_shift <= 16'd0;
      tx_count <= 5'd0;
    end else if (go && !driving) begin
      driving  <= 1'b1;
      mdio_out <= 1'b0;                // the second turnaround bit
      tx_shift <= value;
      tx_count <= 5'd0;
    end else if (driving) begin
      if (tx_count == 5'd16) begin
        driving <= 1'b0;               // the last data bit was just sampled
      end else begin
        mdio_out <= tx_shift[15];
        tx_shift <= {tx_shift[14:0], 1'b0};
        tx_count <= tx_count + 5'd1;
      end
    end
  end

  // The pad's tristate, when it is this module's; otherwise the pad cell
  // takes the output enable and the data.
  generate
    if (TRISTATE_PAD) begin : g_pad
      assign mdio = driving ? mdio_out : 1'bz;
    end
  endgenerate
  assign mdio_oe = driving;
  assign mdio_o  = mdio_out;

  // ---------------------------------------------------------------- clk domain

  // Remember a falling link even when there is no MDC. Only one request
  // crosses at a time, so two flaps between polls cannot cancel each other.
  // A further loss during the round trip waits for the acknowledgement.
  reg       link_was_up, loss_pending;
  reg [1:0] loss_ack_sync;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      link_was_up   <= 1'b0;
      loss_request  <= 1'b0;
      loss_pending  <= 1'b0;
      loss_ack_sync <= 2'b00;
    end else begin
      link_was_up   <= link_up;
      loss_ack_sync <= {loss_ack_sync[0], loss_sync[2]};
      if ((link_was_up && !link_up) || loss_pending) begin
        if (loss_ack_sync[1] == loss_request) begin
          loss_request <= ~loss_request;
          loss_pending <= 1'b0;
        end else begin
          loss_pending <= 1'b1;
        end
      end
    end
  end

  // write_toggle through two stages and a delay for the edge detect; the
  // words are stable from the toggle's edge until the next write.
  reg [2:0] write_sync;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      write_sync       <= 3'b000;
      control          <= BMCR_RESET;
      an_advertisement <= ANAR_RESET;
      phy_reset        <= 1'b0;
      an_restart       <= 1'b0;
      ext_we           <= 1'b0;
      ext_addr         <= 5'd0;
      ext_data         <= 16'd0;
    end else begin
      write_sync <= {write_sync[1:0], write_toggle};
      phy_reset  <= 1'b0;
      an_restart <= 1'b0;
      ext_we     <= 1'b0;
      if (write_sync[1] != write_sync[2]) begin
        control          <= bmcr;
        an_advertisement <= anar;
        phy_reset        <= (last_event == EVT_RESET);
        an_restart       <= (last_event == EVT_RESTART);
        ext_we           <= ext_wr_hit;
        ext_addr         <= ext_wr_addr;
        ext_data         <= ext_wr_data;
      end
    end
  end

endmodule

`default_nettype wire
