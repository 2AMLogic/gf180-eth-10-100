// eth_tx_trim.v -- the transmit amplitude trim provisioning of proposed
// spec row 10 and section 6.3: two vendor shadow registers, their commit,
// and the committed pair the line driver uses.
//
//   eth_mdio.v's extension --> ext_we, ext_addr, ext_data (clk) --> the shadow codes
//   ext_rd_addr (mdc) --> a read mux over MDC-domain copies --> ext_rd_data (mdc)
//   a commit --> code_100, code_10, committed (clk) --> the driver and the TX gate
//
// Vendor registers, the extension of eth_mdio.v (Clause 22 addresses):
//   16 (0x10) TRIM_100  [5:0] the 100BASE-TX amplitude code; 15:6 read 0
//   17 (0x11) TRIM_10   [5:0] the 10BASE-T amplitude code; 15:6 read 0
//   18 (0x12) TRIM      write TRIM_COMMIT (0xA5C1) to commit both codes,
//                        TRIM_DISABLE (0xA5C0) to disable. Read: [0] the
//                        pair is committed, [1] the reference is ready,
//                        [2] TX is enabled (both of the above), [3] a
//                        commit was rejected since reset, [4] both codes
//                        were written since reset; 15:5 read 0.
//   19 (0x13) STATUS    read-only: aux_status, which the top level fills
//                        with eth_rmii.v's fault bits.
//   7..15, 20..31       read 0, ignore writes.
//
// Provisioning (section 6.3). Host firmware writes both codes, reads them
// back, then commits them together. A commit is the key TRIM_COMMIT, it is
// taken only while nothing is committed and only once both codes have been
// written since reset; anything else is a rejected commit and sets the
// sticky [3]. The codes in use change at a commit and nowhere else: the
// shadows are staging only. Changing either code therefore requires
// disabling TX before another commit: TRIM_DISABLE clears the committed
// state, which the top level turns into TX disabled, and the next commit
// is taken. Reset (rst_n, or the register block's phy_reset pulse) clears
// everything, so a part that has lost its codes stays disabled until it is
// provisioned again. A wrong key to register 18 is an ignored write, as to
// any read-only register: a host that sweeps the register map with a
// pattern never commits by accident.
//
// Clocking. The registers live on clk (REF_CLK), where the TX gate is:
// writes reach it through eth_mdio.v's toggle, one pulse with the address
// and data. The read side is the MDC domain: every readable register
// crosses through two MDC stages, and the mux selects by ext_rd_addr,
// which the management slave holds for a MDC period before it takes the
// data. The registers change only at a write, a whole frame before any
// read of them, so the copies have settled.

`default_nettype none

module eth_tx_trim (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        phy_reset,        // one clk pulse: as rst_n

    // Writes, from eth_mdio.v's extension (clk).
    input  wire        ext_we,
    input  wire [4:0]  ext_addr,
    input  wire [15:0] ext_data,

    // Reads (MDC domain).
    input  wire        mdc,
    input  wire [4:0]  ext_rd_addr,
    output wire [15:0] ext_rd_data,

    // Read back in register 18 and 19 (clk).
    input  wire        ref_ready,
    input  wire        tx_enable,
    input  wire [15:0] aux_status,

    // The committed pair (clk).
    output wire        committed,
    output wire [5:0]  code_100,
    output wire [5:0]  code_10
);

  localparam [4:0]  A_TRIM_100 = 5'd16;
  localparam [4:0]  A_TRIM_10  = 5'd17;
  localparam [4:0]  A_TRIM     = 5'd18;
  localparam [4:0]  A_STATUS   = 5'd19;
  localparam [15:0] TRIM_COMMIT  = 16'hA5C1;
  localparam [15:0] TRIM_DISABLE = 16'hA5C0;

  wire reset = !rst_n || phy_reset;

  // ---------------------------------------------------------------- clk: registers

  reg [5:0]  shadow_100, shadow_10;
  reg        written_100, written_10;
  reg        committed_r, rejected;
  reg [5:0]  active_100, active_10;

  wire to_trim     = ext_we && (ext_addr == A_TRIM);
  wire do_commit   = to_trim && (ext_data == TRIM_COMMIT);
  wire do_disable  = to_trim && (ext_data == TRIM_DISABLE);
  wire commit_ok   = !committed_r && written_100 && written_10;

  always @(posedge clk) begin
    if (reset) begin
      shadow_100   <= 6'd0;
      shadow_10    <= 6'd0;
      written_100  <= 1'b0;
      written_10   <= 1'b0;
      committed_r  <= 1'b0;
      rejected     <= 1'b0;
      active_100   <= 6'd0;
      active_10    <= 6'd0;
    end else if (ext_we) begin
      case (ext_addr)
        A_TRIM_100: begin
          shadow_100  <= ext_data[5:0];
          written_100 <= 1'b1;
        end
        A_TRIM_10: begin
          shadow_10  <= ext_data[5:0];
          written_10 <= 1'b1;
        end
        A_TRIM: begin
          if (do_disable) begin
            committed_r <= 1'b0;
          end else if (do_commit) begin
            if (commit_ok) begin
              active_100  <= shadow_100;
              active_10   <= shadow_10;
              committed_r <= 1'b1;
              rejected    <= 1'b0;
            end else begin
              rejected <= 1'b1;
            end
          end
        end
        default: begin
        end
      endcase
    end
  end

  assign committed = committed_r;
  assign code_100  = active_100;
  assign code_10   = active_10;

  // ---------------------------------------------------------------- MDC: read side

  wire [15:0] trim_status = {11'b0, written_100 & written_10, rejected,
                             tx_enable, ref_ready, committed_r};

  reg [15:0] r100_s1, r100_s2, r10_s1, r10_s2, rst_s1, rst_s2, raux_s1, raux_s2;

  always @(posedge mdc or negedge rst_n) begin
    if (!rst_n) begin
      r100_s1 <= 16'd0;
      r100_s2 <= 16'd0;
      r10_s1  <= 16'd0;
      r10_s2  <= 16'd0;
      rst_s1  <= 16'd0;
      rst_s2  <= 16'd0;
      raux_s1 <= 16'd0;
      raux_s2 <= 16'd0;
    end else begin
      r100_s1 <= {10'b0, shadow_100};
      r100_s2 <= r100_s1;
      r10_s1  <= {10'b0, shadow_10};
      r10_s2  <= r10_s1;
      rst_s1  <= trim_status;
      rst_s2  <= rst_s1;
      raux_s1 <= aux_status;
      raux_s2 <= raux_s1;
    end
  end

  assign ext_rd_data = (ext_rd_addr == A_TRIM_100) ? r100_s2 :
                       (ext_rd_addr == A_TRIM_10)  ? r10_s2  :
                       (ext_rd_addr == A_TRIM)     ? rst_s2  :
                       (ext_rd_addr == A_STATUS)   ? raux_s2 : 16'h0000;

endmodule

`default_nettype wire
