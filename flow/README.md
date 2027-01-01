# flow

Synthesis and place-and-route recipes (Yosys, OpenROAD), driven through klt.

## Structural power delivery (T1 item 11)

**Every `klt place-and-route` request in this directory carries a `power`
block, and every digital claim built on one is gated on three reads, not
one.** Without `request.power`, `klt place-and-route` still reaches
`target_stage: "route"` and reports `status: "ok"` having run no `tapcell`,
no `global_connect`, no `pdngen` and no filler placement — the routed DEF
has no `SPECIALNETS` section at all, and gate-level LVS still reports
`match`, because a signal-only compare has nothing to say about power. That
is the exact shape `sky130-fpga#41` and `sky130-usb2-phy#59` shipped with.

**`power.row_rail.emitted: true` in a response is not evidence of a PDN
either.** It is a `sky130_fd_sc_hd`-only routing-obstruction fallback
(klayout-tools issue #1442): a real, drawn row-rail shape that keeps the
router from treating a standard cell's own `VPWR`/`VGND` rail as open space
even when `request.power` was omitted entirely. It draws no strap grid, runs
no `tapcell`, and inserts no filler — `emitted: true` only means the
fallback fired, never that a PDN exists.

The three gates, and where each is read:

1. **`power.pdn: true`** in the P&R response, with a named tapcell master.
2. **`power_connectivity.status: "match"`** in a `klt lvs` response — which
   requires `reference.form: "gate-level-verilog"`, the only reference form
   for which `klt lvs` runs the power/ground half of the compare at all.
   Gate on **both** `status` and `power_connectivity.status`; the exit code
   reflects the signal verdict only.
3. **A `klt erc` supply read** declaring `power_net`/`ground_net` as
   `"kind": "supply"` over every strap layer, reporting one electrical
   island per supply and zero `missing_tie`.

`request-par.json` in this directory is a starter request carrying this
PDK's default PDN strap geometry in its `power` block (`power_net`/
`ground_net` plus `straps[]`, layers listed bottom-to-top) — gate 1
above. Its netlist, top-level module and clock constraints name the
integrated digital top `eth_10_100_top` (issue #51): the netlist is the
one `request-synth.json` writes into `.klt/synthesize/eth_10_100_top/`, a
stable `outputs.dir` so the pair re-runs once the directory is cleared,
and `constraints.clocks` declares the four clocks the top takes —
`ref_clk` (RMII REF_CLK, 50 MHz), `line_clk` (125 MHz), `ten_clk`
(100 MHz) and `mdc` (at its fastest, 20 MHz) — each asynchronous to the
others (`clock_groups`), since the derived clocks' phase relation to
REF_CLK is the clock-multiplier record's to fix (#50). Floorplan
utilization and IO layers are still the starter's, to be set when
place-and-route is wired up; the `power` block itself needs no per-block
edits. Gates 2 and 3 still need their own requests — a `klt lvs` request
with `reference.form: "gate-level-verilog"` and
`options.power_connectivity`, and a `klt erc` supply spec — once there is
a routed layout to check.

## Synthesis and the pre-route timing estimate (issue #51)

- `request-synth.json` — `klt synthesize` of `rtl/eth_10_100_top.v` and
  the blocks under it against `gf180mcu_fd_sc_mcu9t5v0` at
  `tt_025C_3v30`, DR-0001 D10's nominal 3.3 V corner. The slave's PHY
  address and identifier are given as `parameters` (they have no
  default); `sv_frontend` is `sv2v` because a parameter without a default
  is SystemVerilog and the Yosys reader is Verilog-2005; `clock_period_ns`
  8.0 is ABC's one global delay target (`klt synthesize` takes no
  per-clock target), the 125 MHz line clock's. The response, the
  commit-safe Yosys script and the cell statistics are kept under
  `records/` with the synthesis record.
  `synthesis.abc_script` is `abc-delay.abc` (issue #166): a delay-oriented
  ABC script. After mapping it removes dangling gates, buffers to a fanout
  target of four and sizes cells over the near-critical paths. A custom
  script gets no delay target from `clock_period_ns`.
  `constraints.abc_constr` models a module input with `inv_1` and an
  output with 13.43 fF. The library exclusions reserve clock cells for clock
  networks, keep delay cells out of ABC mapping and select stronger equivalents for the
  weakest data buffer, two-input NOR and flip-flop. The flip-flop choice
  requires the dfflibmap exclusion fix in klayout-tools #12003. The
  synthesis response reports the cells actually excluded and mapped.
  The request defines `GF180_RMII_OUTPUT_DELAY` (#207) so the digital top
  instantiates one `dlyd_4` after each rising-edge receive register
  (`rxd[1:0]`, `crs_dv`, `rx_er`). These four explicit cells supply the
  minimum pin delay even without an external load. The PDK-free RTL benches
  use the equivalent non-inverting connections without timing delays.
- `request-sta-{ref-clk,line-clk,ten-clk,mdc}.json` — `klt sta` of that
  netlist at `ss_125C_3v00`, one request per clock: each declares its one
  clock, so the registers of the other domains are simply unclocked there
  and the reported worst paths are the domain's own (register to
  register, and for `ref_clk` the RMII pins with
  `rtl/constraints/rmii.sdc`'s numbers). `geometry_source` is
  `netlist_estimate`: no placement, no wire model, ideal clocks — an
  estimate, which `records/` labels as one.

The finding of the first synthesis that matters for the pad contract: the
management slave must hand the pad its tristate. Synthesized with its own
`inout`, Yosys — "only limited support for tri-state logic" — resolves
`assign mdio = driving ? mdio_out : 1'bz` into the read-data shift
register's top bit driving the line unconditionally and the receiver
reading that register back; the netlist has no unmapped cell to show for
it. `rtl/eth_mdio.v`'s `TRISTATE_PAD` at 0 and `rtl/eth_10_100_top.v`'s
`mdio_i`/`mdio_o`/`mdio_oe` ports are the consequence.

## 3.3 V corners only

The block has one 3.3 V supply (spec row 1) and DR-0001 D10 fixes the
digital library at its five 3.3 V corners. The scaffold's starter named
`tt_025C_1v80`, the same library's 1.8 V point; every request here now
names a 3.3 V corner, `validate_request.py` refuses any other corner of
this library (`corner_problems`), and `tests/test_corners.py` runs that
over every request with the negative control: restoring the `1v80`
corner fails it.

## Checking the starter request offline

`python3 flow/validate_request.py flow/request-par.json` checks that the
starter is a structurally valid `klt.place_and_route.request/1` document
with the Python standard library alone — the schema identifier, the required
fields and their types, the closed set of top-level keys (a misspelt key
would otherwise be dropped silently), the `power` block gate 1 above needs,
that the netlist stem names `hdl_toplevel`, the clocks in either form
`klt place-and-route` takes them, and that the library corner is one of
D10's 3.3 V corners. It resolves no PDK and no path, so a PDK-free CI leg
can run it (`flow/tests/test_request_par.py` and
`flow/tests/test_corners.py` do, with a planted fault for every field they
check). `klt place-and-route` runs the authoritative validation when it
executes; the test repeats that through klt's own request loader wherever
`klt` is installed.
