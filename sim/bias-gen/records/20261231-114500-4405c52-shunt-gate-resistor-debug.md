# Trim-shunt junction excursion with fast drive edges: series gate resistor (debug record)

- **Date**: 2026-12-31
- **Class**: local single-point diagnostics, schematic. Not fleet evidence; scores no row.
- **Source**: `4405c52` plus the change committed with this record.
  `design/netlist/bias_gen.spice` sha256 `04669181` (before) and `dcd83129` (after).
- **PDK**: the worker's `gf180mcuD` install, run with `ngspice -b`.

## Finding

The start-up bench drove each `rtrim` bit with a 10 ns ramp. A standard cell
switches in about 1 ns (PR #173 review). The edge couples through the shunt's
overlap capacitance into the segment node and forward-biases the junction,
past the -0.30 V screen on VDB and VSB.

## Change

A `ppolyf_u_1k` resistor (1 um x 20 um) sits between each `rtrim` port and its
shunt gate. The start-up bench now switches every bit with a 1 ps edge from an
ideal source, and takes the gate voltage behind the resistor.

## Transition replay

Supply up, `mode10` high, all bits switched at once with a 1 ps edge, 10 ps
maximum step, disabled TX and RX loads (the start-up bench's circuit).

| Netlist | Point | Code | Lowest VDB or VSB over the five shunts (V) | -0.30 V screen |
|---|---|---|---:|---|
| `04669181` | tt / 27 C / 3.63 V | 18 to 0 | -1.0012 | FAIL |
| `dcd83129` | tt / 27 C / 3.63 V | 18 to 0 | -0.1442 | pass |
| `dcd83129` | tt / 27 C / 3.63 V | 31 to 0 | -0.0663 | pass |
| `dcd83129` | tt / 27 C / 3.63 V | 0 to 31 | 0.0000 | pass |
| `dcd83129` | ff / -40 C / 3.63 V | 18 to 0 | -0.1347 | pass |

`iref10` before the 18 to 0 transition at tt is 5.9815 mA on both netlists.

## Full start-up bench, one point

`sim/bias-gen-startup` at tt / 27 C / 3.63 V with `rtrim = 18` (supply ramp,
commit, both speed changes, the recommits): all 101 measurements parsed, 0 of
61 checks failed, lowest VDB or VSB -0.0647 V, transient end 1200 us.

## Not covered

The M81 grid, mismatch and extracted parasitics. The fleet records collected on
netlist `04669181` (held codes, row 10, loaded RX) do not qualify netlist
`dcd83129`. The resistor carries no DC gate current, so no change in the DC results
is expected, but they have to be re-collected.
