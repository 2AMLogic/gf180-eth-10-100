# design

Schematics (xschem). Until a cell is captured in xschem and exported with
`klt netlist`, its schematic netlist is committed here by hand and frozen into
every `sim/` record that uses it through the manifest's `subckts`.

- [`clock_multiplier/vco.spice`](clock_multiplier/vco.spice) — the 125 MHz clock
  multiplier's multiphase oscillator ([DR-0002](../spec/decision-records/DR-0002-clock-multiplier-oscillator.md)):
  `vco` (four stages, eight phases, one control pin) and `vco_delay_cell`
  (NMOS pair, PMOS diode loads, cross-coupled PMOS latch). Sizing is the
  `.param` line in the cell. Simulated open-loop by `sim/vco-tuning/`.
