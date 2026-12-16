// eth_10_100_pcs.v -- minimal PCS smoke stub.
//
// The top level the digital harness bootstraps against: the cocotb + Icarus
// loopback test (verification/test_pcs_loopback.py, run by
// verification/run_cocotb.py or `klt functional-verification
// verification/request-pcs-loopback.json`) and the `hdl_toplevel` named by the
// place-and-route starter request (flow/request-par.json). It exists so those
// have a real module to elaborate; it is NOT the 10/100BASE-TX PCS design.
//
// What it does: the one function every 100BASE-TX PCS has, 4B/5B coding, on
// both sides of a loopback mux:
//
//   tx_nibble --> 4B/5B encode --> tx_code --+--> decode --> rx_nibble
//                                            |                 ^
//   rx_code_in (external) -------------------+ (loopback_en selects) --+
//
// The data code groups are the 16 of IEEE 802.3 Clause 24 / ANSI X3.263; the
// decoder also recognises the seven control groups (I, J, K, T, R, S, H) as
// "neither data nor an error" and raises rx_error for every other 5-bit word.
// Every output is registered off clk with a synchronous, active-low reset;
// tx_ready is constant (the stub applies no back-pressure), and tx_valid to
// rx_valid through the loopback passes exactly two register stages.
//
// What it deliberately leaves to the real design and the ratified spec
// (issue #1): the nibble interface's width, clocking and rate (RMII 50 MHz
// versus MII 25 MHz), 10BASE-T Manchester coding, the scrambler, MLT-3
// encoding, the receiver CDR / descrambler, and auto-negotiation. Treat the
// port list as provisional until the spec lands.

`default_nettype none

module eth_10_100_pcs (
    input  wire       clk,
    input  wire       rst_n,

    // TX nibble stream in, 4B/5B code groups out (to the scrambler / MLT-3
    // encoder, which are not modelled here).
    input  wire [3:0] tx_nibble,
    input  wire       tx_valid,
    output wire       tx_ready,
    output reg  [4:0] tx_code,
    output reg        tx_code_valid,

    // RX code groups: the loopback mux takes tx_code when loopback_en is set,
    // otherwise rx_code_in.
    input  wire       loopback_en,
    input  wire [4:0] rx_code_in,
    input  wire       rx_code_in_valid,

    // RX nibble stream out. rx_valid marks a data code group; rx_error marks
    // a code group that is neither data nor one of the control groups.
    output reg  [3:0] rx_nibble,
    output reg        rx_valid,
    output reg        rx_error
);

  localparam [4:0] CODE_I = 5'b11111;
  localparam [4:0] CODE_J = 5'b11000;
  localparam [4:0] CODE_K = 5'b10001;
  localparam [4:0] CODE_T = 5'b01101;
  localparam [4:0] CODE_R = 5'b00111;
  localparam [4:0] CODE_S = 5'b11001;
  localparam [4:0] CODE_H = 5'b00100;

  function [4:0] encode_4b5b;
    input [3:0] nibble;
    begin
      case (nibble)
        4'h0: encode_4b5b = 5'b11110;
        4'h1: encode_4b5b = 5'b01001;
        4'h2: encode_4b5b = 5'b10100;
        4'h3: encode_4b5b = 5'b10101;
        4'h4: encode_4b5b = 5'b01010;
        4'h5: encode_4b5b = 5'b01011;
        4'h6: encode_4b5b = 5'b01110;
        4'h7: encode_4b5b = 5'b01111;
        4'h8: encode_4b5b = 5'b10010;
        4'h9: encode_4b5b = 5'b10011;
        4'hA: encode_4b5b = 5'b10110;
        4'hB: encode_4b5b = 5'b10111;
        4'hC: encode_4b5b = 5'b11010;
        4'hD: encode_4b5b = 5'b11011;
        4'hE: encode_4b5b = 5'b11100;
        4'hF: encode_4b5b = 5'b11101;
        default: encode_4b5b = 5'b11110;
      endcase
    end
  endfunction

  assign tx_ready = 1'b1;

  always @(posedge clk) begin
    if (!rst_n) begin
      tx_code       <= 5'b00000;
      tx_code_valid <= 1'b0;
    end else begin
      tx_code       <= encode_4b5b(tx_nibble);
      tx_code_valid <= tx_valid;
    end
  end

  wire [4:0] rx_code       = loopback_en ? tx_code : rx_code_in;
  wire       rx_code_valid = loopback_en ? tx_code_valid : rx_code_in_valid;
  wire       rx_code_is_control = (rx_code == CODE_I) || (rx_code == CODE_J) ||
                                 (rx_code == CODE_K) || (rx_code == CODE_T) ||
                                 (rx_code == CODE_R) || (rx_code == CODE_S) ||
                                 (rx_code == CODE_H);

  reg [3:0] decoded_nibble;
  reg       decoded_is_data;
  always @(*) begin
    case (rx_code)
      5'b11110: begin decoded_nibble = 4'h0; decoded_is_data = 1'b1; end
      5'b01001: begin decoded_nibble = 4'h1; decoded_is_data = 1'b1; end
      5'b10100: begin decoded_nibble = 4'h2; decoded_is_data = 1'b1; end
      5'b10101: begin decoded_nibble = 4'h3; decoded_is_data = 1'b1; end
      5'b01010: begin decoded_nibble = 4'h4; decoded_is_data = 1'b1; end
      5'b01011: begin decoded_nibble = 4'h5; decoded_is_data = 1'b1; end
      5'b01110: begin decoded_nibble = 4'h6; decoded_is_data = 1'b1; end
      5'b01111: begin decoded_nibble = 4'h7; decoded_is_data = 1'b1; end
      5'b10010: begin decoded_nibble = 4'h8; decoded_is_data = 1'b1; end
      5'b10011: begin decoded_nibble = 4'h9; decoded_is_data = 1'b1; end
      5'b10110: begin decoded_nibble = 4'hA; decoded_is_data = 1'b1; end
      5'b10111: begin decoded_nibble = 4'hB; decoded_is_data = 1'b1; end
      5'b11010: begin decoded_nibble = 4'hC; decoded_is_data = 1'b1; end
      5'b11011: begin decoded_nibble = 4'hD; decoded_is_data = 1'b1; end
      5'b11100: begin decoded_nibble = 4'hE; decoded_is_data = 1'b1; end
      5'b11101: begin decoded_nibble = 4'hF; decoded_is_data = 1'b1; end
      default:  begin decoded_nibble = 4'h0; decoded_is_data = 1'b0; end
    endcase
  end

  always @(posedge clk) begin
    if (!rst_n) begin
      rx_nibble <= 4'h0;
      rx_valid  <= 1'b0;
      rx_error  <= 1'b0;
    end else begin
      rx_nibble <= decoded_nibble;
      rx_valid  <= rx_code_valid && decoded_is_data;
      rx_error  <= rx_code_valid && !decoded_is_data && !rx_code_is_control;
    end
  end

endmodule

`default_nettype wire
