// encoder_tb.v -- drives rtl/eth_10baset.v (and, for a fast link pulse,
// rtl/eth_autoneg.v) in Icarus and prints the transmitter's two-level symbol
// as it changes, for the row 15 edge and jitter bench (issue #133). The
// printed stream is the pattern the SPICE deck is given: there is no second
// Manchester generator between the encoder and the line driver.
//
//   +mode=frame   one frame: +payload=<file of 0/1 lines> of +bits=<n> bits,
//                 offered after +idle=<cycles> of tx_valid low; the block adds
//                 the preamble, the SFD and the start-of-idle itself
//   +mode=link    no frame; the first fast link pulse of a burst and a normal
//                 link pulse. Both timers are shortened for the bench at
//                 compile time (iverilog -Pencoder_tb.<name>=<ns>), the pulse
//                 widths are the block's: NLP_PERIOD_NS (16 ms by default) and
//                 BREAK_LINK_NS (1.5 s by default).
//   +cycles=<n>   clock cycles to run after the reset
//
// Clocks: clk is the encoder's 100 MHz (CLK_PERIOD_NS 10, five cycles per
// half bit), fclk the auto-negotiation's 50 MHz. rst_n is released between
// the negedge at 25 ns and the posedge at 30 ns, which starts cycle 0. Every
// line is "T <time ns> <level> <en>" at a change of (level, en), the time
// being that of the clock edge that produced it: cycle k's posedge is at
// 30 + 10 k ns. level 1 is the positive MDI level (eth_10_100_top.v:
// tx_10_level), en the driver's symbol enable; the fast link pulse is
// positive too and never overlaps the encoder's output.
`timescale 1ns/1ns
`default_nettype none

module encoder_tb;
  parameter integer NLP_PERIOD_NS = 16_000_000;  // eth_10baset's default
  parameter integer BREAK_LINK_NS  = 1_500_000_000;  // eth_autoneg's default

  reg clk  = 1'b1;
  reg fclk = 1'b1;
  always #5  clk  = ~clk;    // posedges at 10, 20, 30, ... ns
  always #10 fclk = ~fclk;   // posedges at 20, 40, 60, ... ns

  reg  rst_n = 1'b0;
  reg  tx_valid = 1'b0, tx_bit = 1'b0;
  wire ten_level, ten_en;
  wire flp_pulse;
  reg  link_mode = 1'b0;
  wire out_en    = ten_en | flp_pulse;
  wire out_level = flp_pulse | (ten_en & ten_level);

  // The link code word of the fast link pulse bench: selector 802.3 (1),
  // 10BASE-T (D5) and 100BASE-TX (D7). The first pulse of a burst is its
  // first clock pulse and does not depend on it.
  localparam [15:0] ADVERTISEMENT = 16'h00a1;
  localparam integer PREAMBLE_SFD_CELLS = 64;   // 7 x 0x55 and the SFD, one cell each
  localparam integer BIT_CYCLES = 10;           // eth_10baset's, at CLK_PERIOD_NS 10

  eth_10baset #(
      .CLK_PERIOD_NS (10),
      .NLP_PERIOD_NS (NLP_PERIOD_NS)
  ) u_ten (
      .clk(clk), .rst_n(rst_n),
      .tx_bit(tx_bit), .tx_valid(tx_valid),
      .tx_level(ten_level), .tx_en(ten_en),
      .rx_in(1'b0), .rx_bit(), .rx_valid(), .rx_eop(), .rx_error(), .rx_carrier(),
      .link_up(), .jabber()
  );

  eth_autoneg #(
      .CLK_PERIOD_NS  (20),
      .FLP_WIDTH_NS   (100),
      .BREAK_LINK_NS  (BREAK_LINK_NS)
  ) u_an (
      .clk(fclk), .rst_n(rst_n),
      .control(16'h1000),              // bit 12: auto-negotiation enabled
      .an_advertisement(ADVERTISEMENT),
      .phy_reset(1'b0), .an_restart(1'b0),
      .link_up(), .an_complete(), .lp_ability(), .parallel_detect_fault(),
      .lp_next_page_able(), .page_received(), .lp_an_able(),
      .flp_pulse(flp_pulse), .rx_pulse(1'b0), .tx_enable(link_mode),
      .link_ready_100(1'b0), .link_ready_10(1'b0),
      .mode_valid(), .speed_100(), .full_duplex(),
      .an_state(), .rx_word(), .rx_word_valid(),
      .ability_match(), .acknowledge_match(), .consistency_match()
  );

  reg payload [0:1023];
  integer bits = 0, idle_cycles = 20, cycles = 320;
  integer k;
  string path;                 // a string: no cap on the path's length
  reg [1:0]  last = 2'b00;

  // The MAC's bit stream for the cycle whose posedge is next: tx_valid rises
  // at the first cell boundary at or after cycle `idle_cycles`, and a payload
  // bit is presented at each cell start after the preamble and SFD.
  task drive(input integer cycle);
    begin
      tx_valid = 1'b0;
      tx_bit   = 1'b0;
      if (!link_mode && (cycle >= idle_cycles) && (cycle < idle_cycles + (PREAMBLE_SFD_CELLS + bits) * BIT_CYCLES)
          && (cycle % BIT_CYCLES == 0)) begin
        tx_valid = 1'b1;
        if (cycle >= idle_cycles + PREAMBLE_SFD_CELLS * BIT_CYCLES)
          tx_bit = payload[(cycle - idle_cycles) / BIT_CYCLES - PREAMBLE_SFD_CELLS];
      end
    end
  endtask

  task report(input integer cycle);
    begin
      if ({out_level, out_en} !== last) begin
        $display("T %0d %0d %0d", 30 + 10 * cycle, out_level, out_en);
        last = {out_level, out_en};
      end
    end
  endtask

  initial begin
    reg [1023:0] mode;
    if (!$value$plusargs("mode=%s", mode)) $fatal(1, "encoder_tb: no +mode");
    if (mode == "link") begin
      link_mode = 1'b1;
    end else if (mode == "frame") begin
      if (!$value$plusargs("payload=%s", path)) $fatal(1, "encoder_tb: no +payload");
      if (!$value$plusargs("bits=%d", bits)) $fatal(1, "encoder_tb: no +bits");
      if (bits < 1 || bits > 1024) $fatal(1, "encoder_tb: +bits must be 1 to 1024");
      // Left x unless loaded: $readmemb only prints on a file it cannot open
      // or that runs short, and the run would send whatever the cells held.
      for (k = 0; k < 1024; k = k + 1) payload[k] = 1'bx;
      $readmemb(path, payload, 0, bits - 1);
      for (k = 0; k < bits; k = k + 1)
        if (payload[k] !== 1'b0 && payload[k] !== 1'b1)
          $fatal(1, "encoder_tb: payload bit %0d not loaded from +payload=%s", k, path);
    end else begin
      $fatal(1, "encoder_tb: +mode is frame or link");
    end
    void'($value$plusargs("idle=%d", idle_cycles));
    void'($value$plusargs("cycles=%d", cycles));
    rst_n = 1'b0;
    @(negedge clk);
    @(negedge clk);
    @(negedge clk);          // 25 ns: the posedge at 30 ns is cycle 0
    rst_n = 1'b1;
    for (k = 0; k < cycles; k = k + 1) begin
      drive(k);
      @(negedge clk);        // 35 + 10 k ns: cycle k's outputs are settled
      report(k);
    end
    $finish;
  end
endmodule

`default_nettype wire
