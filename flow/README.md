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

`request-par.json` in this directory is the request that routed the digital top
`eth_10_100_top` for issue #213. Its `power` block carries
this PDK's PDN strap geometry (`power_net`/`ground_net` plus `straps[]`, layers
listed bottom-to-top: a `Metal1` follow-pin rail, `Metal4` and `Metal5` straps,
the via stack between `Metal1` and `Metal4` tuned with `max_columns 5` and
`ongrid`). It deliberately omits the ORFS `-split_cuts {Metal3 0.128}` tuning
the scaffold's starter carried: klayout-tools #4301 measured that tuning
DRC-dirty on this deck (2,624 hits over seven rules), klt's own
`gf180mcu_9t_6M` preset omits it, and without it the first route is
`klt drc`-clean (below). Its netlist, top-level module and clock constraints
name the integrated digital top (issue #51): the netlist is the one
`request-synth.json` writes into `.klt/synthesize/eth_10_100_top/`, a stable
`outputs.dir` so the pair re-runs once the directory is cleared, and
`constraints.clocks` declares the four clocks the top takes — `ref_clk` (RMII
REF_CLK, 50 MHz), `line_clk` (125 MHz), `ten_clk` (100 MHz) and `mdc` (at its
fastest, 20 MHz) — each asynchronous to the others (`clock_groups`), since the
derived clocks' phase relation to REF_CLK is the clock-multiplier record's to
fix (#50). `ref_clk` is the primary clock, so the RMII pin delays of
`rtl/constraints/rmii.sdc` (`input_delays`/`output_delays`, the same map
`request-sta-ref-clk.json` applies) are relative to it and every repair pass
sees them. Gates 2 and 3 have their own committed inputs: `request-lvs.json`
(a `klt lvs` request with `reference.form: "gate-level-verilog"` and
`options.power_connectivity`) and `erc-supply-spec.json` (a `klt erc` supply
spec).

## Slow-corner repair of `eth_10_100_top` (issue #213)

The [repair record](records/20270101-193453-5e8d6c9-route.md) compares the first
route, the netlist on `main` at `4d87581` and the repaired design. At
`ss_125C_3v00` with max RC, all four clocks have zero setup and hold
violations. The smallest margins are +0.050 ns setup on `line_clk` and
+1.041 ns hold on `ten_clk`. The fast/min-RC hold check also passes.
The repaired GDS passes all three power gates and the curated DRC deck
with zero violations across 92 checked rules.

Synthesis still maps at `tt_025C_3v30`. Placement, CTS and repair now target
`ss_125C_3v00`. The five-corner sweep reports timing. Only the slow, hot
3.00 V corner drives repair. The request uses a 50 % floorplan, estimated
wire RC of 0.32 Ω/µm and 0.21 fF/µm, and `buf_12` clock buffers. The
0.6 ns setup and 0.35 ns hold margins guide the resizer. The STA checks
keep the four original periods and all seven rising-edge pin budgets.

In a fresh run, follow `klt place-and-route` with [repair-route.sh](repair-route.sh).
It checks the input DEF hash before each sizing pass, archives the incoming
route, reroutes the changes and regenerates the GDS and SPEFs. The edits
depend on this netlist, placement and toolchain. Regenerate them from
extracted paths when the DEF changes. Use the final DEF, Verilog and GDS
in `.klt/place-and-route/` for the three gates and DRC.

[report-postroute.sh](report-postroute.sh) runs propagated-clock STA on that
DEF with slow/max RC and fast/min RC, then times all four asynchronous
domains together at slow/max RC. It saves reports and endpoint lists in
`.klt/reports/`. The single-clock runs isolate the paths of each domain.

## First route of `eth_10_100_top` (issue #208)

The first recorded route is
[`records/20270101-143346-e68bc63-route.md`](records/20270101-143346-e68bc63-route.md),
on the `917a63f` netlist (SHA-256 `330ecee9…`). The RTL and synthesis request are
those of `e68bc63` and the other requests are PR #211's; `8b176f8` holds both, so
reproduce from that commit. The following settings and results describe
that first route. It had **zero
unrouted nets, zero routing DRC errors, zero antenna violations, a
`klt drc`-clean GDS, and all three power gates passing.** The slow-corner
post-route timing misses are recorded below.

### Floorplan

- **Utilization 35 %, aspect ratio 1, core margin 4 µm, site
  `GF018hv5v_green_sc9`.** `initialize_floorplan -utilization 35` gives a
  1029.755 µm square die and a 1.039 mm² core (202 rows); after `tapcell`,
  CTS and fillers the placed utilization is 37.07 %. The figure is the
  scaffold's and is kept for the first route on purpose: the signal stack is
  `Metal2`–`Metal5` (`applied.signal_layers`), `Metal4` and `Metal5` also
  carry the PDN straps, and four asynchronous clock domains cross the block,
  so routability was worth more than density this early — global-route
  overflow is 0 at 7.72 % usage and the detailed router converged in five
  iterations (3677 → 759 → 593 → 5 → 0). The cost is area: DR-0001 D11's
  approximate digital planning allocation is 0.50 mm², and this core is
  1.039 mm²; a density target (roughly 70 % utilization) is a later route's
  to set once the slow-corner timing below has been repaired, since repair
  will change the cell count. A square block is kept because no neighbour has
  been fixed on the chip floorplan yet.
- **PDN**: the three strap layers and the `Metal1↔Metal4` via tuning of
  `request-par.json` (above). `tapcell` places `gf180mcu_fd_sc_mcu9t5v0__filltie`
  every 15 µm (7,140 of them) and `gf180mcu_fd_sc_mcu9t5v0__endcap` at every
  row end (404); `filler_placement` closes the rows with 31,984 `fill_*`
  cells. `power.unconnected_supplies` and `crossed_supplies` are both 0.
- **Clocks**: four asynchronous root clocks, `clock_mode: propagated` from
  `cts` on — every register is clocked (`timing_coverage.unclocked_registers`
  0: 586 / 309 / 634 / 247 per clock). The clocks are kept asynchronous
  here rather than generated from `ref_clk` as `rtl/constraints/rmii.sdc`
  has them, because the phase relation is the clock-multiplier record's to
  fix (#50); the crossings go through the dual-clock FIFOs and
  synchronizers of `eth_rmii.v`.
- **Repair corner**: `pdk.corner` is `tt_025C_3v30`, the synthesis corner, so
  `repair_design`/`repair_timing`/CTS optimize at typical; `pdk.sweep_corners`
  narrows the post-route sweep to DR-0001 D10's five 3.3 V corners (the
  library also ships 1.8 V and 5 V points, not this block's).

### I/O placement

- **`io.layer_h: Metal3`, `io.layer_v: Metal2`** — the two lowest signal
  layers, which leaves `Metal4`/`Metal5` to the straps and to a chip-level
  over-route. Both are inside the `Metal2`–`Metal5` signal range.
- **Edges are free.** No `io.pin_constraints`: the block's neighbours on
  the chip are not fixed, so `place_pins` chose — all 58 signal pins landed
  on the south edge on `Metal2`, and the two supply pins (`VDD`, `VSS`) on
  the north edge on `Metal5`, the strap layer (`pins[]` in the response).
  Pin-edge assignment is deferred to the chip floorplan; `io.pin_constraints`
  is the field for it.
- **RMII pin timing is a placement constraint, not only a check**: the
  `ref_clk` delays of `rmii.sdc` (4 ns setup / 2 ns hold at the inputs, 2–14
  ns output delay) are in the request, so timing-driven placement and
  `repair_timing` see the pin paths the pre-route record found failing.

### The three gates, DRC and timing, as recorded

| Check | Request | Record | Result |
|---|---|---|---|
| Route | `request-par.json` | `-route.json` | `unrouted_net_count: 0`; `power.pdn: true`; tapcell `__filltie` |
| Gate 2 | `request-lvs.json` (`--omit-net-correspondence`) | `-lvs.json` | `status: match`, `power_connectivity.status: match` over 50,627 instances |
| Gate 3 | `erc-supply-spec.json` (`--findings-only --compact`) | `-erc.json` | `VDD` and `VSS` one island each; 0 `missing_tie`, both tie checks `checked` |
| DRC | `request-drc.json` | `-drc.json` | `clean`, 0 violations, 92 rules checked |
| Post-route STA | `request-sta-postroute-{ref-clk,line-clk,ten-clk,mdc}.json` | `-sta-postroute-*.json` | `ss_125C_3v00`: only `mdc` meets |

**Post-route parasitics** come from `request-openrcx.json`: `klt extract`'s
`openrcx` engine (OpenROAD OpenRCX with the PDK's `rules.openrcx.gf180mcuD.*`
and the library's tech LEF) over the routed DEF, writing one SPEF per
interconnect corner under `.klt/openrcx/`; the STA requests read the `max` one
(worst case for setup at the slow library corner) with propagated clocks over
the routed DEF — the as-built netlist, clock trees included — and annotate
every design net (`spef_annotation.annotation_complete: true`). The in-flow
`post_route_spef` pass (klt's own `klt extract --parasitics` on the merged GDS)
is the other parasitics source klt offers; on this 1 mm² block it did not
finish within the measurement host's budget, so it is left out of the
committed request and the two are not mixed (klayout-tools #12521).
`klt sta` in `def` mode without a SPEF applies no wire parasitics at all — such
a run is not post-route timing.

**Timing at `ss_125C_3v00`** (setup WNS / violators, hold WNS / violators):
`ref_clk` **−9.20 ns / 50**, **−1.72 ns / 13**; `line_clk` **−5.04 ns / 192**,
+1.28 / 0; `ten_clk` **−8.20 ns / 407**, +1.31 / 0; `mdc` +16.76 / 0, +1.47 / 0.
Synthesis and repair ran at the typical corner, so the nominal in-flow numbers
meet (route stage setup +1.494 ns, hold +0.412 ns, 0 violators) and the slow
corner does not; the `ref_clk` hold miss is the RMII input against a
propagated tree (4.30 ns of latency versus the MAC's 2 ns hold), which the
ideal-clock pre-route estimate could not see. `ref_clk` and `ten_clk` already
missed setup pre-route on this netlist (−0.88 and −4.35 ns).
Slow-corner `fmax` was 34.2 / 76.7 / 54.9 MHz against 50 / 125 /
100 MHz, and 60.0 MHz for the 20 MHz `mdc`.

**Reading the status.** The route's `status` is `ok_partial`: OpenROAD's LEF
parser declines the four info-level `LEF58_EOLENCLOSURE` properties on
`Via1`–`Via4` (`lef_rule_coverage.skipped_rules`, nothing else). The curated
`gf180mcu` deck checked 92 rules on this stream and found nothing; it leaves
687 foundry rules unmodeled, so the clean DRC is a clean verdict over those 92.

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
  instantiates one `dlyc_4` after each rising-edge receive register
  (`rxd[1:0]`, `crs_dv`, `rx_er`). These four explicit cells supply the
  minimum pin delay even without an external load. The shorter cell
  replaced #207's `dlyd_4` to allow for the routed clock insertion delay.
  The PDK-free RTL benches
  use the equivalent non-inverting connections without timing delays.
- `request-sta-{ref-clk,line-clk,ten-clk,mdc}.json` — `klt sta` of that
  netlist at `ss_125C_3v00`, one request per clock: each declares its one
  clock, so the registers of the other domains are simply unclocked there
  and the reported worst paths are the domain's own (register to
  register, and for `ref_clk` the RMII pins with
  `rtl/constraints/rmii.sdc`'s numbers). `geometry_source` is
  `netlist_estimate`: no placement, no wire model, ideal clocks — an
  estimate, which `records/` labels as one.
- `request-sta-postroute-{ref-clk,line-clk,ten-clk,mdc}.json` — `klt sta` of
  the routed DEF (`def`, `geometry_source: "routed"`) with the OpenRCX SPEF
  of `request-openrcx.json` (`spef`), the same per-clock split and the same
  `ss_125C_3v00`, with `propagated_clock: true` so the built clock trees are
  in the numbers; `ref_clk` keeps `rmii.sdc`'s pin delays. This is the
  post-route record the route section above reads.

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

## Checking the requests offline

`python3 flow/validate_request.py flow/request-par.json` checks that the
place-and-route request is a structurally valid `klt.place_and_route.request/1` document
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
`flow/tests/test_request_par.py` also checks that the checking requests
name the route's own artifacts — `request-lvs.json` reads `gds_path` with
`verilog_path` as its gate-level reference, `request-drc.json` the same GDS,
the four post-route STA requests the routed DEF and its SPEF, every one at
the slow 3.3 V corner with the periods of `request-par.json` — and that the
`ref_clk` STA keeps `rmii.sdc`'s pin delays byte-identical to the pre-route
request; `test_corners.py` covers every request that names a Liberty corner
and pins `request-lvs.json` and `request-drc.json` to the `gf180mcuD` variant.
