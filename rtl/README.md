# rtl

Verilog sources.

- `eth_100basetx_line.v` -- the 100BASE-TX line-coding chain of the IEEE 802.3
  Clause 24 PCS: 4B/5B framing with the /J/ /K/, /T/ /R/ and /I/ code groups,
  the 11-bit side-stream scrambler, NRZI and MLT-3 on the transmit side, and
  the line decode, the descrambler with its synchronisation rule, /J/ /K/
  alignment and the 4B/5B decoder on the receive side, joined by a
  symbol-level loopback (`loopback_en`). It is the `hdl_toplevel` of
  `verification/request-pcs-line.json`; `verification/test_pcs_line.py`
  compares it bit for bit against `verification/pcs_line_model.py` at every
  stage, for proposed spec row 22 and section 6.4. No spec row is claimed as
  met by it. Yosys synthesizes it without a finding. Its port names, the
  nibble-wide MAC interface and its one-unit-interval clock are provisional
  until the spec is ratified (issue #1); the RMII/MII timing, 10BASE-T,
  auto-negotiation, the CDR, the elasticity buffer and the analog pin
  contract are not modelled.
- `eth_10_100_pcs.v` -- the minimal PCS smoke stub the digital harness
  bootstraps against: 4B/5B encode, a loopback mux, and a decoder that flags
  invalid code groups. It is the `hdl_toplevel` of
  `verification/request-pcs-loopback.json` and of the place-and-route starter
  `flow/request-par.json`. Not the 10/100BASE-TX PCS design: its port list is
  provisional until the spec is ratified (issue #1).
