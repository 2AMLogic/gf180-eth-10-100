# rtl

Verilog sources.

- `eth_10_100_pcs.v` -- the minimal PCS smoke stub the digital harness
  bootstraps against: 4B/5B encode, a loopback mux, and a decoder that flags
  invalid code groups. It is the `hdl_toplevel` of
  `verification/request-pcs-loopback.json` and of the place-and-route starter
  `flow/request-par.json`. Not the 10/100BASE-TX PCS design: its port list is
  provisional until the spec is ratified (issue #1).
