`timescale 1ns/1ps
module signal_detect_tb;
    reg  clk, rst_n, dp, dn;
    wire sd;
    eth_signal_detect dut (.clk(clk), .rst_n(rst_n), .dp(dp), .dn(dn), .sd(sd));
endmodule
