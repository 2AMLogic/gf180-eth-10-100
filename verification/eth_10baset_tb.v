// eth_10baset_tb.v -- test-only top for the cocotb bench of rtl/eth_10baset.v.
//
// The bench's request names this module as its hdl_toplevel because the
// standalone runner (verification/run_cocotb.py) takes no parameter
// overrides (`klt functional-verification` does accept `request.parameters`,
// but the two runners share one request). The block's timers are its
// parameters, and their defaults are the spec's: a 16 ms link pulse period,
// a 64 ms link failure and 85 ms and 500 ms jabber timers are 1.6 million
// to 50 million cycles at the block's 100 MHz clock, too many for a bench
// that walks every cycle. They are shortened here so the bench can exercise
// them, with the link failure kept at five link pulse periods; the hermetic
// suite (verification/tests/test_10baset_model.py) checks the module's own
// defaults against the spec's numbers. The ports are the block's own,
// passed through unchanged.
`default_nettype none

module eth_10baset_tb (
    input  wire clk,
    input  wire rst_n,

    input  wire tx_bit,
    input  wire tx_valid,
    output wire tx_level,
    output wire tx_en,

    input  wire rx_in,
    output wire rx_bit,
    output wire rx_valid,
    output wire rx_eop,
    output wire rx_error,
    output wire rx_carrier,

    output wire link_up,
    output wire jabber
);

  localparam integer CLK_PERIOD_NS     = 10;
  localparam integer NLP_PERIOD_NS     = 2_000;    // 20 bit cells
  localparam integer LINK_FAIL_NS      = 10_000;   // five link pulse periods
  localparam integer JABBER_CUTOFF_NS  = 20_000;   // 200 bits: longer than any frame the bench sends whole
  localparam integer JABBER_RELEASE_NS = 10_000;
  localparam integer NLP_QUIET_NS      = 500;

  eth_10baset #(
      .CLK_PERIOD_NS     (CLK_PERIOD_NS),
      .NLP_PERIOD_NS     (NLP_PERIOD_NS),
      .LINK_FAIL_NS      (LINK_FAIL_NS),
      .JABBER_CUTOFF_NS  (JABBER_CUTOFF_NS),
      .JABBER_RELEASE_NS (JABBER_RELEASE_NS),
      .NLP_QUIET_NS      (NLP_QUIET_NS)
  ) u_dut (
      .clk        (clk),
      .rst_n      (rst_n),
      .tx_bit     (tx_bit),
      .tx_valid   (tx_valid),
      .tx_level   (tx_level),
      .tx_en      (tx_en),
      .rx_in      (rx_in),
      .rx_bit     (rx_bit),
      .rx_valid   (rx_valid),
      .rx_eop     (rx_eop),
      .rx_error   (rx_error),
      .rx_carrier (rx_carrier),
      .link_up    (link_up),
      .jabber     (jabber)
  );

endmodule

`default_nettype wire
