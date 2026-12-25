// Replays the analog half's simulated hit intervals into rtl/eth_signal_detect.v
// and prints every change of sd (sim/rx-signal-detect/campaign.py writes the
// event file). Each line is "<time in ps> <code>": bit 0 dp low, bit 1 dn low
// of the instance at the assert threshold, bits 2 and 3 the same at the release
// threshold. sd selects which pair reaches the RTL, as sel does in the circuit.
`timescale 1ps/1ps
module cosim_tb;
    reg        clk = 1'b0;
    reg        rst_n = 1'b0;
    reg  [3:0] code = 4'b0;
    wire       sd;
    wire       dp = sd ? ~code[2] : ~code[0];
    wire       dn = sd ? ~code[3] : ~code[1];
    eth_signal_detect dut (.clk(clk), .rst_n(rst_n), .dp(dp), .dn(dn), .sd(sd));

    always #10000 clk = ~clk;   // 50 MHz REF_CLK

    integer fd, n, c;
    reg [63:0] t, stop;
    reg [4095:0] events;

    always @(sd) $display("SD %0d %b", $time, sd);

    initial begin
        if (!$value$plusargs("events=%s", events) || !$value$plusargs("stop=%d", stop)) $fatal;
        #20000 rst_n = 1'b1;      // on a falling edge, clear of posedge clk
        fd = $fopen(events, "r");
        if (fd == 0) $fatal;
        n = $fscanf(fd, "%d %d\n", t, c);
        while (n == 2) begin
            if (t > $time) #(t - $time);
            code = c[3:0];
            n = $fscanf(fd, "%d %d\n", t, c);
        end
        if (stop > $time) #(stop - $time);
        $display("END %0d %b", $time, sd);
        $finish;
    end
endmodule
