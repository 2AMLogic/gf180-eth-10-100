// SPDX-License-Identifier: Apache-2.0
//
// 100BASE-TX signal detect, digital half (spec row 18; issue #67).
//
// The analog half (design/eth_sig_det.sch) pulls dp or dn low while the
// differential pin voltage is beyond the threshold; those pulses are a few
// nanoseconds wide and asynchronous to clk. This block turns them into one
// level, sd, which also drives the analog half's threshold select (sel):
// sd low compares against the assert threshold, sd high against the release
// threshold.
//
//   capture   a flop set asynchronously by a hit and cleared on every clk
//             edge without one, then a two-flop synchronizer
//   window    WINDOW_CYCLES clk cycles; a window is active if it saw a hit
//   assert    sd rises after ON_WINDOWS consecutive active windows
//   release   sd falls after OFF_WINDOWS consecutive quiet windows
//
// At the 50 MHz REF_CLK the defaults are a 1.28 us window and 16 windows
// (20.48 us) each way. A link pulse (10BASE-T NLP or an FLP burst pulse,
// at least 55 us from the next) touches at most two windows, so it never
// accumulates toward ON_WINDOWS; OFF_WINDOWS * WINDOW_CYCLES is shorter
// than that spacing, so link pulses do not hold sd up either.
//
// sd is not a 10BASE-T rejector for data: a Manchester frame longer than
// the assert time asserts it.

module eth_signal_detect #(
    parameter integer WINDOW_CYCLES = 64,
    parameter integer ON_WINDOWS    = 16,
    parameter integer OFF_WINDOWS   = 16
) (
    input  wire clk,
    input  wire rst_n,
    input  wire dp,     // low while v(rxp) - v(rxn) is above +threshold
    input  wire dn,     // low while v(rxp) - v(rxn) is below -threshold
    output reg  sd
);

    localparam integer LONGEST = (ON_WINDOWS > OFF_WINDOWS) ? ON_WINDOWS : OFF_WINDOWS;

    wire hit = ~(dp & dn);

    // No reset: the flop flushes on the first clk edge without a hit.
    reg caught;
    always @(posedge clk or posedge hit)
        if (hit) caught <= 1'b1;
        else     caught <= 1'b0;

    reg meta, seen;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) {seen, meta} <= 2'b00;
        else        {seen, meta} <= {meta, caught};

    reg [$clog2(WINDOW_CYCLES)-1:0] cycle;
    reg [$clog2(LONGEST)-1:0]       run;     // consecutive windows toward a change
    reg                             active;  // this window has seen a hit

    wire window_end    = (cycle == WINDOW_CYCLES - 1);
    wire window_active = active | seen;
    // A window counts toward a change when it disagrees with sd.
    wire toward_change = (window_active != sd);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cycle  <= 0;
            run    <= 0;
            active <= 1'b0;
            sd     <= 1'b0;
        end else if (!window_end) begin
            cycle  <= cycle + 1'b1;
            active <= window_active;
        end else begin
            cycle  <= 0;
            active <= 1'b0;
            if (!toward_change) begin
                run <= 0;
            end else if (run == (sd ? OFF_WINDOWS : ON_WINDOWS) - 1) begin
                run <= 0;
                sd  <= ~sd;
            end else begin
                run <= run + 1'b1;
            end
        end
    end

endmodule
