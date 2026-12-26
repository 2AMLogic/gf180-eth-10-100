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
| 17 | 100BASE-TX RX cable reach and BER | interim (schematic) | [20261226-192858-12eb6c4](rx-front-end/records/20261226-192858-12eb6c4.md) | `12eb6c4` | The record does not claim this row and holds no BER estimate. On the netlist with the 41 um equalizer tail mirror (sha256 716ef4b0) the nominal sequence check passes at tt / 27 C / 3.30 V and 1.00 V peak: code 00 decodes all 2047 UIs at 0 m (1363 mV eye, 417 mV of slicing margin, 3 ns of timing margin) and code 10 all 2047 at 100 m (223 mV eye, 42 mV of slicing margin over 0.5 ns, 1 ns of timing margin); the full decks agree to 7 mV of eye height on those two codes (12.2 mV at most over all codes), and at 50 m codes 01 and 10 make 0 errors on the fleet. At 100 m code 10 makes 0 errors at 0.95 and 1.05 V peak. No one code covers the three lengths. All 175 units are graded. The line benches, full decks, AC grid and 31 replay decks were attached from [20261226-140241-5816e7c](rx-front-end/records/20261226-140241-5816e7c.md) and graded again on their fleet receipts. The terminal grid ran again on the fleet, and 64 replay decks came from admitted resume shards, including the 50 m deck. At 0 m code 00 makes 0 errors at every point (45 of 45); at 100 m code 10 does at 22 of 45 and code 01 at 17. By supply at 100 m, 14 of 15 points at 2.97 V, 8 of 15 at 3.30 V and 2 of 15 at 3.63 V have a code with zero errors, 9, 4 and 0 of them with a positive slicing margin on the same code. [20261226-190606-b2af775](rx-front-end/records/20261226-190606-b2af775.md) recorded 159 of 175 units on the same netlist before the last shard ran. |
| 18 | 100BASE-TX signal detect | interim (schematic) | [20261226-192402-4cbae21](rx-signal-detect/records/20261226-192402-4cbae21.md) | `4cbae21` | Part of #67 on the pinned netlist (DUT `42a90ded…`), the DUT-side decks pinned to one thread (the three `line` stimulus decks are not). Assertion from the first valid IDLE at the pins through 100 m took 20.5 µs (45 of 45 run pass, 0 pending; bound 1 ms), longest comparator hit gap 73 to 87 ns. At 0.50 Vpp at the pins assertion took 20.5 µs and release after the step to 0.19 Vpp 21.8 µs; both bounds pass at 9 of 9 run points, 36 pending. No NLP or FLP case at 2.80 V peak asserted at any point. The 0.18 Vpp replay held sd low and the forced-low control asserted at 9 of 9 run points. Terminal extrema at ±2.80 V with 3.63 V supply are inside the DR-0001 D10 limits at 3 of 3 run points. [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md) remains the record for the thresholds, the 0.18 Vpp replay and the terminal extrema at ss / 125 °C / 3.63 V on the same netlist; [20261225-154406-098d525](rx-signal-detect/records/20261225-154406-098d525.md) covers tt / 27 °C / 3.30 V before the slicer rename. |
| 19 | 10BASE-T receiver | interim (schematic) | [20261226-221817-eab5806](rx-squelch/records/20261226-221817-eab5806.md) | `eab5806` | Direct-pin cases on the fleet over M45 and the two resistor corners at 63 of 63 points (job klt-sim-8c9c79c7eb2d, DUT sha256 33e6a4b125665e18): no carrier, data or link-pulse output for ±300 mV Manchester or for 25 ns pulses at 585 mV of either sign, and carrier with matching half-bit levels at 585 mV (both edge rates) and 2.80 V at both polarities, at all ten clock phases; the exact payload decode is checked at normal polarity; the squelch-disabled control fails at every point; link pulse widths are 80 to 130 ns. The squelch threshold under mismatch is inside 300 to 585 mV at 3 sigma at 55 of 63 points (332 to 519 mV over all of them). Outside at 8 points, all at −40 °C with 3.30 V or 3.63 V supply: 44 of 37,800 measurements found no crossing within the ±0.8 V sweep, and one sample each at ff and res_ff / −40 °C / 3.30 V reaches 612 and 630 mV. Terminal voltages at the 2.80 V launch are inside the DR-0001 D10 limits at 58 of 63 points; at −40 °C / 3.63 V (ff, fs, sf, res_ff, tt) the second-stage gate reaches 3.632 to 3.635 V against 3.63 V. The resistor-ratio mismatch envelope is missing (section 2.2). Errors through 100 m are not tested. [20261225-194628-ce4cf7c](rx-squelch/records/20261225-194628-ce4cf7c.md) is the earlier one-point record (tt / 27 C / 3.30 V) on the same netlist in the previous Manchester order. |
| 20 | CDR lock and tracking | interim (schematic) | [20261226-001602-e8f047b](../verification/records/20261226-001602-e8f047b.md) | `e8f047b` | Digital RTL with ideal phases and slicer levels. All 32 starts locked within 284 ns. No slips or line decoder errors at 1.4 ns p-p over 20 frequencies at ±100 ppm. The §4.4 channel, RMII comparison, M81 and extracted top remain open. |
| 21 | RX elasticity | no evidence | — | — | No committed record. |
| 22 | Digital protocol conformance | no evidence | — | — | cocotb benches are in `verification/` (no RMII timing), but no result is recorded. |
| 23 | Active system power | no evidence | — | — | No power record. |
| 24 | AREA | no evidence | — | — | No layout. |
| 25 | AREA-EFF | no evidence | — | — | No layout. |
| 26 | Device terminal voltages and junction bias | interim (schematic) | [20261226-192858-12eb6c4](rx-front-end/records/20261226-192858-12eb6c4.md) | `12eb6c4` | RX front end, terminal grid of 30 decks run again on the fleet at 3.63 V on the 41 um equalizer tail mirror, each checked to have reached its stop time: the 1.05 V peak MLT-3 launch is inside the DR-0001 D10 limits at 15 of 15 points; the 2.80 V peak Manchester launch is outside at 13 of 15, where the equalizer pair's body-drain reaches −3.647 V against −3.63 V (1 to 17 mV past; issue #64); the 6 V followers are inside at every point. Signal detect pins and comparator inputs are inside the D10 limits with ±2.80 V at 3 of 3 run points at 3.63 V supply in [20261226-192402-4cbae21](rx-signal-detect/records/20261226-192402-4cbae21.md), and at ss / 125 °C / 3.63 V with ±2.80 V in [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md). TX normal traffic is within limits in [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) and [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md). TX fault and reset cases, the TX pre-driver devices, junction current, the NLP / FLP templates and the magnetics / termination sweeps are not covered. |
| 27 | Electromigration | no evidence | — | — | No bench and no layout. |
