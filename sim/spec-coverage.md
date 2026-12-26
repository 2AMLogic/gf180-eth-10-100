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
| 17 | 100BASE-TX RX cable reach and BER | interim (schematic) | [20261226-052205-29bb988](rx-front-end/records/20261226-052205-29bb988.md) | `29bb988` | The record does not claim this row and holds no BER estimate. On the netlist with the equalizer tail mirror at 41/40 um the nominal sequence check passes: at tt / 27 C / 3.30 V and 1.00 V peak, code 00 decodes all 2047 UIs at 0 m (fleet deck; 1363 mV eye, 3 ns of timing margin) and code 10 all 2047 at 100 m (one local deck; 223 mV eye, 42 mV of slicing margin over 0.5 ns, 1 ns of timing margin), where [20261226-012052-a5f662f](rx-front-end/records/20261226-012052-a5f662f.md) failed in every code: that mirror delivered 195.3 uA of the 200 uA the pair was sized for. At 0 m code 00 makes 0 errors at 0.95 and 1.05 V peak. The record is incomplete (96 of 175 units): the AC grid is 45 of 45, the 0 m replay 29 of 45 points (code 00 zero errors at all 29) and the 100 m replay 18 of 45 (a zero-error code at 6 of 18 points at 1.00 V, code 10 at all six), so one fixed setting does not cover 0 to 100 m. The full decks, the terminal grid, the 50 m bench and deck and 46 replay decks are pending fleet capacity. M81 and mismatch MC remain pending. |
| 18 | 100BASE-TX signal detect | interim (schematic) | [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md) | `ce4ad01` | At ss / 125 °C / 3.63 V, assertion took 20.5 µs for both IDLE cases and release took 21.8 µs. All eight link-pulse cases and the 0.18 Vpp replay held sd low. The forced-low threshold asserted. The three-sigma range was 120–200 mV peak over 200 draws with ideal bias and reference levels. This netlist has results at 1/45 points. The [20261225-154406-098d525](rx-signal-detect/records/20261225-154406-098d525.md) record covers tt / 27 °C / 3.30 V before the slicer rename. |
| 19 | 10BASE-T receiver | interim (schematic) | [20261225-194628-ce4cf7c](rx-squelch/records/20261225-194628-ce4cf7c.md) | `ce4cf7c` | PARTIAL: one point only (tt / 27 C / 3.30 V), not M45. There the direct-pin cases pass (no activity at 300 mV; decode at 585 mV and 2.80 V; 25 ns noise rejected) and 200 mismatch draws put the squelch threshold at 393 to 451 mV (3 sigma). The M45 and resistor-corner grid was refused by the batch fleet and is pending. Errors through 100 m are not tested. |
| 20 | CDR lock and tracking | interim (schematic) | [20261226-001602-e8f047b](../verification/records/20261226-001602-e8f047b.md) | `e8f047b` | Digital RTL with ideal phases and slicer levels. All 32 starts locked within 284 ns. No slips or line decoder errors at 1.4 ns p-p over 20 frequencies at ±100 ppm. The §4.4 channel, RMII comparison, M81 and extracted top remain open. |
| 21 | RX elasticity | no evidence | — | — | No committed record. |
| 22 | Digital protocol conformance | no evidence | — | — | cocotb benches are in `verification/` (no RMII timing), but no result is recorded. |
| 23 | Active system power | no evidence | — | — | No power record. |
| 24 | AREA | no evidence | — | — | No layout. |
| 25 | AREA-EFF | no evidence | — | — | No layout. |
| 26 | Device terminal voltages and junction bias | interim (schematic) | [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md) | `ce4ad01` | RX front end: the terminal grid of [20261226-052205-29bb988](rx-front-end/records/20261226-052205-29bb988.md), on the 41 um equalizer tail mirror, did not run (the fleet refused all 30 decks). The last RX terminal evidence is on the preceding netlist with the same equalizer pair and followers, [20261226-012052-a5f662f](rx-front-end/records/20261226-012052-a5f662f.md): at 3.63 V with 2.80 V peak Manchester only 2 of 15 points are inside the DR-0001 D10 limits (equalizer body-drain down to −3.647 V against −3.63 V; issue #64); 1.05 V MLT-3 is inside at 15 of 15. Signal detect pins and comparator inputs are inside the D10 limits at ss / 125 °C / 3.63 V with ±2.80 V. The record covers 1/15 terminal points. The earlier [20261225-154406-098d525](rx-signal-detect/records/20261225-154406-098d525.md) record covers tt / 27 °C / 3.63 V before the slicer rename. TX normal traffic is within limits in [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) and [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md). TX fault and reset cases, the TX pre-driver devices and junction current are not covered. |
| 27 | Electromigration | no evidence | — | — | No bench and no layout. |
