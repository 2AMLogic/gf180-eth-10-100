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
| 17 | 100BASE-TX RX cable reach and BER | interim (schematic) | [20261226-212532-68728da](rx-front-end/records/20261226-212532-68728da.md) | `68728da` | The record does not claim this row and holds no BER estimate. On the netlist with the output bleeds of issue #64 (sha256 0b2ada8b) the nominal sequence check passes at tt / 27 C / 3.30 V and 1.00 V peak: code 00 decodes all 2047 UIs at 0 m (1337 mV eye, 426 mV of slicing margin, 3 ns of timing margin), codes 01 and 10 at 50 m, and code 10 at 100 m (226 mV eye, 54 mV of slicing margin over 0.75 ns, 1 ns of timing margin; 223 mV and 42 mV on the superseded netlist), also at 0.95 and 1.05 V. The AC grid (45 of 45) and the terminal grid (30 of 30) are whole; the seven nominal replay decks ran in one fleet job and the line benches were attached, so 85 of 175 units are graded here. The other 88 replay decks and the two full decks were not re-run and stay graded on the superseded netlist in [20261226-192858-12eb6c4](rx-front-end/records/20261226-192858-12eb6c4.md): at 0 m code 00 made 0 errors at every point, at 100 m code 10 at 22 of 45 and code 01 at 17, with no code keeping a positive slicing margin at 3.63 V. No one code covers the three lengths. |
| 18 | 100BASE-TX signal detect | interim (schematic) | [20261227-021027-0d7714d](rx-signal-detect/records/20261227-021027-0d7714d.md) | `0d7714d` | Part of #67. At tt / 27 °C / 3.30 V, two runs reproduced all 200 mismatch draws. The four mean ± 3σ intervals span 116.620 to 200.800 mV peak. The other 44 seeded points are pending. The [preceding fleet record](rx-signal-detect/records/20261227-014150-d50b9d5.md) supplies the M45 nominal thresholds (167–180 mV peak assert and 138–150 mV release) and transient and terminal results. Assertion from the first valid IDLE at the pins through 100 m took 20.5 µs at all 45 M45 points (bound 1 ms), longest comparator hit gap 73 to 87 ns. At 0.50 Vpp at the pins assertion took 20.5 µs and release after the step to 0.19 Vpp 21.8 µs; both bounds pass at 45 of 45 points. No NLP or FLP case at 2.80 V peak asserted at any point. The 0.18 Vpp replay (65.6 µs analog, hit stream replayed to 2 ms) produced no comparator hit and held sd low, and the forced-low control asserted, at 45 of 45 points. Terminal extrema at ±2.80 V with 3.63 V supply are inside the DR-0001 D10 limits at 15 of 15 points. |
| 19 | 10BASE-T receiver | interim (schematic) | [20261226-221817-eab5806](rx-squelch/records/20261226-221817-eab5806.md) | `eab5806` | Direct-pin cases on the fleet over M45 and the two resistor corners at 63 of 63 points (job klt-sim-8c9c79c7eb2d, DUT sha256 33e6a4b125665e18): no carrier, data or link-pulse output for ±300 mV Manchester or for 25 ns pulses at 585 mV of either sign, and carrier with matching half-bit levels at 585 mV (both edge rates) and 2.80 V at both polarities, at all ten clock phases; the exact payload decode is checked at normal polarity; the squelch-disabled control fails at every point; link pulse widths are 80 to 130 ns. The [mismatch-method correction](rx-squelch/records/20261226-221817-eab5806.mc-crossing.md) scopes the DC results to a fixed 1.485 V comparator-output crossing. At that reference the squelch thresholds span 332 to 519 mV at mean ± 3σ over draws with a crossing. Both squelch outputs cross in every draw at 55 of 63 points. At the other eight, all at −40 °C and 3.30 V or 3.63 V, 44 of 37,800 measurements found no crossing in the ±0.8 V input sweep. Two positive samples at −40 °C and 3.30 V exceed 585 mV (ff, 612 mV and res_ff, 630 mV). The transient replay used each point’s AVDD/2. Terminal voltages at the 2.80 V launch are inside the DR-0001 D10 limits at 58 of 63 points; at −40 °C / 3.63 V (ff, fs, sf, res_ff, tt) the second-stage gate reaches 3.632 to 3.635 V against 3.63 V. The resistor-ratio mismatch envelope is missing (section 2.2). Errors through 100 m are not tested. [20261225-194628-ce4cf7c](rx-squelch/records/20261225-194628-ce4cf7c.md) is the earlier one-point record (tt / 27 C / 3.30 V) on the same netlist in the previous Manchester order. |
| 20 | CDR lock and tracking | interim (schematic) | [20261226-001602-e8f047b](../verification/records/20261226-001602-e8f047b.md) | `e8f047b` | Digital RTL with ideal phases and slicer levels. All 32 starts locked within 284 ns. No slips or line decoder errors at 1.4 ns p-p over 20 frequencies at ±100 ppm. The §4.4 channel, RMII comparison, M81 and extracted top remain open. |
| 21 | RX elasticity | no evidence | — | — | No committed record. |
| 22 | Digital protocol conformance | no evidence | — | — | cocotb benches are in `verification/` (no RMII timing), but no result is recorded. |
| 23 | Active system power | no evidence | — | — | No power record. |
| 24 | AREA | no evidence | — | — | No layout. |
| 25 | AREA-EFF | no evidence | — | — | No layout. |
| 26 | Device terminal voltages and junction bias | interim (schematic) | [20261226-212532-68728da](rx-front-end/records/20261226-212532-68728da.md) | `68728da` | RX front end, terminal grid of 30 decks on the fleet at 3.63 V on the netlist with the output bleeds of issue #64 (sha256 0b2ada8b), each checked to have reached its stop time: the 1.05 V peak MLT-3 and the 2.80 V peak Manchester launches are inside the DR-0001 D10 limits at 15 of 15 points each. The closest the equalizer pair's body-drain comes to the -3.63 V screen is -3.593 V, 37 mV below AVDD (ss / -40 C, 2.80 V launch), where the superseded netlist's reached 17 mV above it; 57 mV below on the 1.05 V launch; the 6 V followers are inside at every point. The record holds the equalizer pair's excursion duration (no drain above AVDD on any launch) and junction currents (2.5 to 5.9 pA of reverse leakage). Signal detect pins and comparator inputs are inside the D10 limits with ±2.80 V at 3.63 V supply at 15 of 15 M45 points in [20261227-014150-d50b9d5](rx-signal-detect/records/20261227-014150-d50b9d5.md), which completes the 3 of 3 points in [20261226-192402-4cbae21](rx-signal-detect/records/20261226-192402-4cbae21.md) and the ss / 125 °C point in [20261226-030210-ce4ad01](rx-signal-detect/records/20261226-030210-ce4ad01.md). TX normal traffic is within limits in [20261224-141917-96a7ae2](tx-line-driver/records/20261224-141917-96a7ae2.md) and [20261224-140729-42e7d63](tx-line-driver/records/20261224-140729-42e7d63.md). TX fault and reset cases, the TX pre-driver devices, the followers' junction currents, the NLP / FLP templates and the magnetics / termination sweeps are not covered. |
| 27 | Electromigration | no evidence | — | — | No bench and no layout. |
