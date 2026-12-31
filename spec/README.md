# spec

- [`target-spec.md`](target-spec.md) — the target specification: one row per
  parameter, each with its test condition, external model, corner binding and
  basis. `README.md` mirrors its table row for row.
- [`decision-records/`](decision-records/) — numbered decision records
  (`DR-NNNN`). [`DR-0001-target-spec.md`](decision-records/DR-0001-target-spec.md)
  sets every row and records the topology, device and sibling decisions behind
  it.
  [`DR-0002-clock-multiplier-oscillator.md`](decision-records/DR-0002-clock-multiplier-oscillator.md)
  records the clock multiplier's architecture, phase count, loop bandwidth
  range and jitter split, with its open-loop oscillator evidence.
  [`DR-0003-100basetx-cdr.md`](decision-records/DR-0003-100basetx-cdr.md)
  selects eight sampling phases for 100BASE-TX clock and data recovery
  and records the digital loop, phase wraps and timing reserve.
  [`DR-0004-tx-sink-vgd-at-unprovisioned-codes.md`](decision-records/DR-0004-tx-sink-vgd-at-unprovisioned-codes.md)
  attributes the TX output sinks' VGD excursion of the trim sweep to its
  codes and scopes the row 26 TX fixture to the provisioned code's maximum
  launch; no limit changes.
  [`DR-0005-clock-multiplier-loop.md`](decision-records/DR-0005-clock-multiplier-loop.md)
  closes the multiplier's loop (detector, pump, filter, dividers, phase
  buffers), states its bandwidth and damping at both oscillator gain
  extremes, its lock criterion and the method that measures the
  multiplier's part of row 13's jitter.
  [`DR-0006-tx-current-reference-trim.md`](decision-records/DR-0006-tx-current-reference-trim.md)
  trims the bias generator's reference resistor on chip with a 5-bit code
  per calibrated unit to bring the TX amplitude ladder of row 10 within its
  limits with the block's own reference. Measured so far on the thick-oxide
  shunt netlist (`bias_gen.spice` sha256 `04669181`, record
  `20261231-082830-7f80942`): reference calibration over
  M81, and 162 of 162 real-bias row 10 point-modes at the calibrated codes,
  all passed (schematic, no mismatch). Loaded RX is complete at `ff` and
  partial at `ss`; rows 9 and 14 and mismatch qualification are pending.
  Provisioning, reset behaviour and what is still open are recorded there
  (proposed). The bias netlist has since gained a series resistor at each
  shunt gate; those fleet results have to be re-collected on it.

A decision record is required whenever a value or approach in the target
table is set, changed or scoped. A ratified record is never rewritten or
deleted: supersede it with a new record. Changing a spec row or bound needs an
EE review and a market review; a process record (no spec row or bound) needs
only the EE review. The reviewers must be distinct, and neither may have
authored the PR or the design (`CLAUDE.md`).
