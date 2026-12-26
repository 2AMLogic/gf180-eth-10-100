# Spec coverage

One line per row of the target table in
[`spec/target-spec.md`](../spec/target-spec.md) section 3, indexed against its
latest committed record (section 2.3; signoff, section 6.5). **No row passes
or fails yet**: nothing has been run on an extracted netlist, and the spec
itself is `proposed`.

## States

| State | Meaning |
|---|---|
| no evidence | No committed record holds a result for the row. A bench alone does not count. |
| interim (schematic) | A committed schematic or pre-layout record holds a result bearing on the row. It scores nothing, whether or not the numbers meet the bound. |
| pass | The bound holds over the row's whole matrix, with its statistics, on the DRC-clean, LVS-matched, extracted top-level netlist. |
| fail | That same qualifying evidence misses the bound. |

## Updating

A change that commits a record updates the affected rows here, from the record.
A newer record does not always replace everything in an older one: where a miss
stands only in an earlier record, the note links it. `tests/test_spec_coverage.py`
holds the row numbers, names, states and links; it does not read results, so the
notes are only as good as the author's reading. **DUT commit** is the commit
the linked record was graded on. For a re-rendered record, use the grading
commit cited in its note. Links are relative to `sim/`.

## Rows

| # | Name | State | Latest record | DUT commit | Note |
|---|---|---|---|---|---|
| 1 | Supply | no evidence | — | — | A range condition, verified through the other rows. |
| 2 | Temperature | no evidence | — | — | A range condition, verified through the other rows. |
| 3 | PVT and statistical matrix | no evidence | — | — | The verification matrix; no row has run all of it. |
| 4 | Signaling modes | no evidence | — | — | A cocotb bench is in `verification/` (100BASE-TX line coding, 10BASE-T), but no result is recorded. |
| 5 | MAC interface | no evidence | — | — | No RMII interface or bench yet. |
| 6 | Management interface | no evidence | — | — | A cocotb bench is in `verification/` (MDC/MDIO), but no result is recorded. |
| 7 | Auto-Negotiation | no evidence | — | — | A cocotb bench is in `verification/` (auto-negotiation), but no result is recorded. |
| 8 | Reference clock | no evidence | — | — | No committed record. |
| 9 | 100BASE-TX TX differential peak voltage | interim (schematic) | [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) | `96a7ae2` | Misses the bound at ss / 125 °C / 2.97 V (+1 0.743 V, −1 0.746 V peak; no provisioned trim code there), recorded in [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md). The linked record holds tt only for this row, and it passes. Local points; 45-point grid pending, M81 and mismatch MC not run. |
| 10 | TX amplitude trim | interim (schematic) | [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) | `96a7ae2` | Misses the ≥ ±40 % range: above nominal is 36.8 % / 34.9 % (100 / 10 mode) at tt. [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md) also records misses at ss, fs and sf (negative range above nominal at ss / 125 °C / 2.97 V); ff passes. Grid, M81 and mismatch MC not run. |
| 11 | 100BASE-TX TX voltage symmetry | interim (schematic) | [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) | `96a7ae2` | Within bound at tt (linked) and at ff / −40 °C / 3.63 V and ss / 125 °C / 2.97 V ([20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md)). Local points only; 45-point grid and mismatch MC not run. |
| 12 | 100BASE-TX TX rise and fall time | interim (schematic) | [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) | `96a7ae2` | Passes at tt (linked). Misses away from tt, recorded in [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md): edges under 3.0 ns at ff / −40 °C / 3.63 V; edges 5.2–6.1 ns and mismatch 0.90 ns at ss / 125 °C / 2.97 V. 45-point grid pending. |
| 13 | 100BASE-TX TX jitter | no evidence | — | — | No bench. The [VCO record](vco-tuning/records/20261224-105306-b885f29.md) has status error and does not claim this row. |
| 14 | 10BASE-T TX differential peak voltage | interim (schematic) | [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) | `96a7ae2` | Misses the 2.2 V floor at ss / 125 °C / 2.97 V (data and NLP about 1.86 V); tt and ff pass. Local points; 45-point grid, M81 and mismatch MC not run. |
| 15 | 10BASE-T TX rise/fall time and jitter | no evidence | — | — | No bench. |
| 16 | MDI return loss | no evidence | — | — | A bench is in `mdi-return-loss/` (issue #68), but no record is committed: the M45 fleet launch was refused for capacity. |
| 17 | 100BASE-TX RX cable reach and BER | interim (schematic) | [20261226-012052-a5f662f](rx-front-end/records/20261226-012052-a5f662f.md) | `ddd1df7` | The record does not claim this row and holds no BER estimate. With mirrored tails at tt / 27 C / 3.30 V, code 00 decodes all 2047 UIs at 0 m at 0.95, 1.00 and 1.05 V peak. All four codes make errors in the nominal 100 m replay. Code 10 makes 11, 6 and 5 errors at those launch peaks, and code 11 makes 2, 2 and 3. The full deck agrees on code 10. Before the mirrored tails, [20261225-170957-86bd157](rx-front-end/records/20261225-170957-86bd157.md) had zero errors with code 10 at 100 m and 1.00 V peak. The M45 transient grid has 33 graded points at 0 m and 28 at 100 m. In the 100 m, 1.00 V-peak replay, at least one code decodes with zero errors at 9/9 points at 2.97 V, 1/10 at 3.30 V and 0/9 at 3.63 V. Requiring positive analog slicing margin on the same code gives 3/9, 0/10 and 0/9. The 3.30 V zero-error point is ss / 27 C, code 01, with 1 ns of timing margin and −44.9 mV of analog slicing margin. The rest of the grid is pending fleet capacity. The last complete M45 transient grid is [20261224-221956-c0592d3](rx-front-end/records/20261224-221956-c0592d3.md), on the first netlist (120 mV reference). M81 and mismatch MC remain pending. |
| 18 | 100BASE-TX signal detect | interim (schematic) | [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md) | `ce4ad01` | At ss / 125 °C / 3.63 V, assertion took 20.5 µs for both IDLE cases and release took 21.8 µs. All eight link-pulse cases and the 0.18 Vpp replay held sd low. The forced-low threshold asserted. The three-sigma range was 120–200 mV peak over 200 draws with ideal bias and reference levels. This netlist has results at 1/45 points. The [20261225-154406-098d525](rx-signal-detect/records/20261225-154406-098d525.md) record covers tt / 27 °C / 3.30 V before the slicer rename. |
| 19 | 10BASE-T receiver | interim (schematic) | [20261225-194628-ce4cf7c](rx-squelch/records/20261225-194628-ce4cf7c.md) | `ce4cf7c` | PARTIAL: one point only (tt / 27 C / 3.30 V), not M45. There the direct-pin cases pass (no activity at 300 mV; decode at 585 mV and 2.80 V; 25 ns noise rejected) and 200 mismatch draws put the squelch threshold at 393 to 451 mV (3 sigma). The M45 and resistor-corner grid was refused by the batch fleet and is pending. Errors through 100 m are not tested. |
| 20 | CDR lock and tracking | interim (schematic) | [20261226-001602-e8f047b](../verification/records/20261226-001602-e8f047b.md) | `e8f047b` | Digital RTL with ideal phases and slicer levels. All 32 starts locked within 284 ns. No slips or line decoder errors at 1.4 ns p-p over 20 frequencies at ±100 ppm. The §4.4 channel, RMII comparison, M81 and extracted top remain open. |
| 21 | RX elasticity | no evidence | — | — | No committed record. |
| 22 | Digital protocol conformance | no evidence | — | — | cocotb benches are in `verification/` (no RMII timing), but no result is recorded. |
| 23 | Active system power | no evidence | — | — | No power record. |
| 24 | AREA | no evidence | — | — | No layout. |
| 25 | AREA-EFF | no evidence | — | — | No layout. |
| 26 | Device terminal voltages and junction bias | interim (schematic) | [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md) | `ce4ad01` | RX front end misses in [20261226-012052-a5f662f](rx-front-end/records/20261226-012052-a5f662f.md): at 3.63 V with 2.80 V peak Manchester only 2 of 15 points are inside the DR-0001 D10 limits (equalizer body-drain down to −3.647 V against −3.63 V; issue #64); 1.05 V MLT-3 is inside at 15 of 15. Signal detect pins and comparator inputs are inside the D10 limits at ss / 125 °C / 3.63 V with ±2.80 V. The record covers 1/15 terminal points. The earlier [20261225-154406-098d525](rx-signal-detect/records/20261225-154406-098d525.md) record covers tt / 27 °C / 3.63 V before the slicer rename. TX normal traffic is within limits in [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) and [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md). TX fault and reset cases, the TX pre-driver devices and junction current are not covered. |
| 27 | Electromigration | no evidence | — | — | No bench and no layout. |
