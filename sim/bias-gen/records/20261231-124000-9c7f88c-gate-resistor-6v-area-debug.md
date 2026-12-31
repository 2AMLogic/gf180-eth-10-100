# Trim-shunt gate resistors on 6 V-area poly (debug record)

- **Date**: 2026-12-31
- **Class**: local single-point diagnostics, schematic. Not fleet evidence; scores no row.
- **Source**: `9c7f88c` plus the change committed with this record.
  `design/netlist/bias_gen.spice` sha256 `29b0838c`.
- **PDK**: gf180mcuD, model stamp `4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67`;
  ngspice 47.

## Why

PR #173 review: on netlist `dcd83129` the terminals of XRG0 to XRG4, drawn as
3.3 V-area `ppolyf_u_1k`, pass 3.3 V against the grounded substrate (3.63 V
supply, plus the coupled edge). The five resistors are now
`ppolyf_u_1k_6p0`, the same size (1 um x 20 um), as the TX driver's RB is.
Layout must draw them under Dualgate. This supersedes the `dcd83129` device
choice of
[the gate resistor record](20261231-114500-4405c52-shunt-gate-resistor-debug.md).

## Transition replay

Command, one point per run (10 ps maximum step, 1 ps edges, all bits at once,
supply up, `mode10` high):

    python3 sim/bias-gen/replay_shunt.py --from-code 18 --to-code 0 [--corner ff --temp -40] [--netlist FILE]

The replay stops 290 ns after the edge (the earlier record's text does not give
its window). "Terminals" is the range of the gate resistors' two terminals
against the substrate.

| Netlist | Point | Code | Lowest VDB or VSB (V) | -0.30 V screen | Terminals (V) |
|---|---|---|---:|---|---|
| `04669181` | tt / 27 C / 3.63 V | 18 to 0 | -1.0012 | FAIL | port only |
| `29b0838c` | tt / 27 C / 3.63 V | 18 to 0 | -0.1442 | pass | -0.1013 to 3.6300 |
| `29b0838c` | tt / 27 C / 3.63 V | 31 to 0 | -0.0663 | pass | -0.0013 to 3.6300 |
| `29b0838c` | tt / 27 C / 3.63 V | 0 to 31 | 0.0000 | pass | 0.0000 to 3.6301 |
| `29b0838c` | tt / 27 C / 3.63 V | 18 to 31 | 0.0000 | pass | 0.0000 to 3.7453 |
| `29b0838c` | ff / -40 C / 3.63 V | 18 to 0 | -0.1347 | pass | -0.0990 to 3.6300 |

`04669181` is `design/netlist/bias_gen.spice` at `4405c52` (no gate resistors).

## Full start-up bench, one point

`sim/bias-gen-startup` at tt / 27 C / 3.63 V with `rtrim = 18`, netlist
`29b0838c`: 101 measurements parsed, 0 of 61 checks failed, lowest VDB or VSB
-0.0647 V, shunt VGB -0.034 to 3.738 V, transient end 1200 us.

## Not covered

Other transitions, bit skew, the M81 grid, mismatch and extracted parasitics.
The fleet records on netlist `04669181` do not qualify netlist `29b0838c`.
