// mdio_tb.v -- test-only top for the cocotb bench of rtl/eth_mdio.v.
//
// The bench's request names this module as its hdl_toplevel because the
// standalone runner (verification/run_cocotb.py) takes no parameter
// overrides: the Clause 22 slave refuses to elaborate without its PHY
// address and identifier, so they are given here, explicitly. (`klt
// functional-verification` does accept `request.parameters`, but the two
// runners share one request.) Both values are fixtures of the bench, not the
// PHY's: the address is whatever the board straps, and the identifier is
// assigned when the design has one. The ports are the slave's own, passed
// through unchanged; the status inputs are the block's (synchronous to clk).
// The register extension is tied off (ext_rd_data 0): addresses 7 to 31
// read 0 and ignore writes here, as the bench's model has them, and the
// slave drives the mdio inout itself (TRISTATE_PAD at its default).
`default_nettype none

module mdio_tb (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mdc,
    inout  wire        mdio,
    output wire        mdio_oe,

    input  wire        link_up,
    input  wire        an_complete,
    input  wire        remote_fault,
    input  wire        jabber_detect,
    input  wire [15:0] lp_ability,
    input  wire        parallel_detect_fault,
    input  wire        lp_next_page_able,
    input  wire        page_received,
    input  wire        lp_an_able,

    output wire [15:0] control,
    output wire [15:0] an_advertisement,
    output wire        phy_reset,
    output wire        an_restart
);

  localparam [4:0]  PHY_ADDR = 5'b00011;
  localparam [31:0] PHY_ID   = 32'h0BADC0DE;

  eth_mdio #(
      .PHY_ADDR (PHY_ADDR),
      .PHY_ID   (PHY_ID)
  ) u_phy (
      .clk               (clk),
      .rst_n             (rst_n),
      .mdc               (mdc),
      .mdio              (mdio),
      .mdio_oe           (mdio_oe),
      .mdio_i            (1'b0),
      .mdio_o            (),
      .ext_rd_data       (16'h0000),
      .ext_rd_addr       (),
      .ext_we            (),
      .ext_addr          (),
      .ext_data          (),
      .link_up           (link_up),
      .an_complete       (an_complete),
      .remote_fault      (remote_fault),
      .jabber_detect     (jabber_detect),
      .lp_ability        (lp_ability),
      .parallel_detect_fault (parallel_detect_fault),
      .lp_next_page_able (lp_next_page_able),
      .page_received     (page_received),
      .lp_an_able        (lp_an_able),
      .control           (control),
      .an_advertisement  (an_advertisement),
      .phy_reset         (phy_reset),
      .an_restart        (an_restart)
  );

endmodule

`default_nettype wire
