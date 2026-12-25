// Replays comparator outputs sampled from the SPICE transient through
// rtl/eth_10baset_squelch.v and rtl/eth_10baset.v (issue #66). Each line of
// the sample file is one 1 ns grid point: 3 bits per instance {dat,neg,pos}.
// The replay is repeated for every clock phase 0..9 ns.
`timescale 1ns/1ns
`default_nettype none

module squelch_tb;
  parameter integer N = 11;
  parameter integer SAMPLES = 11601;

  reg [3*N-1:0] mem [0:SAMPLES-1];
  reg [3*N-1:0] now_s;
  reg clk = 1'b0;
  reg rst_n = 1'b0;
  integer phase, cycle, idx;
  reg [1023:0] path;

  always #5 clk = ~clk;

  genvar k;
  generate
    for (k = 0; k < N; k = k + 1) begin : g
      wire rx_data, carrier, link_pulse, rx_bit, rx_valid, rx_eop, rx_error;
      reg [2:0] last;
      eth_10baset_squelch u_sq (
        .clk(clk), .rst_n(rst_n), .pos(now_s[3*k]), .neg(now_s[3*k+1]), .dat(now_s[3*k+2]),
        .rx_data(rx_data), .rx_carrier_sense(carrier), .link_pulse(link_pulse));
      eth_10baset u_rx (
        .clk(clk), .rst_n(rst_n), .tx_bit(1'b0), .tx_valid(1'b0), .tx_level(), .tx_en(),
        .rx_in(rx_data), .rx_bit(rx_bit), .rx_valid(rx_valid), .rx_eop(rx_eop), .rx_error(rx_error),
        .rx_carrier(), .link_up(), .jabber());
      always @(negedge clk) begin
        if (rst_n) begin
          if ({carrier, link_pulse, rx_data} !== last) begin
            $display("S %0d %0d %0d %b %b %b", phase, k, cycle, carrier, link_pulse, rx_data);
            last = {carrier, link_pulse, rx_data};
          end
          if (rx_valid) $display("B %0d %0d %0d %b", phase, k, cycle, rx_bit);
          if (rx_eop)   $display("E %0d %0d %0d", phase, k, cycle);
          if (rx_error) $display("X %0d %0d %0d", phase, k, cycle);
        end else begin
          last = 3'b000;
        end
      end
    end
  endgenerate

  initial begin
    if (!$value$plusargs("samples=%s", path)) $fatal(1, "no +samples");
    $readmemb(path, mem);
    for (phase = 0; phase < 10; phase = phase + 1) begin
      rst_n = 1'b0;
      now_s = 0;
      cycle = -1;
      repeat (4) @(negedge clk);
      #1 rst_n = 1'b1;
      for (cycle = 0; phase + 10 * cycle < SAMPLES; cycle = cycle + 1) begin
        idx = phase + 10 * cycle;
        now_s = mem[idx];
        @(negedge clk);
        #1;
      end
    end
    $finish;
  end
endmodule

`default_nettype wire
