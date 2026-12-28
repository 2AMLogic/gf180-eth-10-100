# DR-0004 — TX output sinks: the VGD excursion at the trim ladder's upper codes

**Status: proposed** · 2026-12-28 · Issue #142

[DR-0001 D8](DR-0001-target-spec.md#d8--line-driver-current-mode-center-tapped-primary-on-chip-trim)
sizes the output switches for a floating end of 5.03 V at the high rail and
maximum swing, and [D10](DR-0001-target-spec.md#d10--devices-and-metals)
screens their gates at 6.0 V. Record
[20261228-050549-b92b164](../../sim/tx-line-driver/records/20261228-050549-b92b164.md)
found the 100BASE-TX sinks of the trim sweep at −6.05 to −6.08 V VGD at the
ff corner, 3.63 V, on the real bias generator, without saying at which code.
This record attributes the excursion to its code, separates what adds up to
it, and scopes the row 26 TX fixture for this driver. It changes no limit.

## What the trim sweep measures, per code

The trim bench now takes every output sink's signed VGD and the pin's peak
over each code's slot ([`gen_benches.py`](../../sim/tx-line-driver/gen_benches.py),
`code_terminals`); the record's "Row 26 by trim code" table is read from
them. The 45-point grid of the ideal and the real bias is record
[20261228-064555-67f11b7](../../sim/tx-line-driver/records/20261228-064555-67f11b7.md)
(91 fleet units, all passed; the DUT is `tx_line_driver.spice` sha256
`7471007de9228c35`, unchanged from b92b164, whose traffic rows stand).

At ff / 27 C / 3.63 V on the real generator (the point of record b92b164):

| 10BASE-TX code | MDI | floating end, steady | floating end, peak | worst sink VGD | worst sink |
|---|---|---|---|---|---|
| 16 (provisioned at ff) | 2.52 V | 4.89 V | 5.31 V | −5.24 V | parked 100 n |
| 32 | 3.28 V | 5.27 V | 5.54 V | −5.46 V | parked 100 p |
| 59 | 4.53 V | 5.89 V | 5.99 V | −5.99 V | parked 100 n |
| **60** | 4.57 V | 5.92 V | 6.01 V | **−6.02 V** | parked 100 n |
| 63 | 4.71 V | 5.98 V | 6.08 V | **−6.08 V** | parked 100 n |

The 100BASE-TX sweep at the same point stays above −4.90 V at every code
(floating end 4.95 V at code 63). Over the grid, no ideal-bias point passes
the ceiling in either mode (worst at code 63 −5.64 V, 10BASE-TX); on the
real generator the ceiling is passed in 10BASE-TX only, at the three ff
points at 3.63 V, from code 60 (61 at −40 C); the worst VGD at code 63 is
−6.08 V and the worst VDS 6.09 V, inside D10's 6.6 V drain screen. At
2.97 V and 3.30 V, and in 100BASE-TX at every point, no code passes. At the
held codes the sinks are 651 mV (real) and 815 mV (ideal) inside the
ceiling at their worst point, ff / −40 C / 3.63 V.

## Attribution

A parked sink's gate is at vss, so its VGD is minus the floating end of the
center-tapped primary. Three things add up to it:

1. **Load swing** (DR-0001 D8). The floating end settles at
   `VDD + I_pin × 12.5 Ω = VDD + |V_MDI| / 2`, since the pin current is
   `2 |V_MDI| (1/R_back + n²/R_load)`. The record's "steady at 63" column
   is that value at the sampled MDI; the measured peak over it is the
   switching overshoot: +0.42 V at code 16 and +0.10 V at code 63 (0.086 to
   0.107 V over the ff points). It shrinks as the driven pin descends and
   the sink leaves saturation more slowly.
2. **Trim code.** The ladder adds `36 + code` units, so code 63 carries
   `(36 + 63) / (36 + 16) = 1.9×` the provisioned code's current, and
   `(36 + 63) / (36 + 32) = 1.46×` nominal.
3. **Reference current.** The real generator's unit current at ff is
   1.24× the ideal one (0.77 against 0.62 mA per unit at code 32, 27 C /
   3.63 V; 1.23× at code 63; the record's "Bias contribution" table gives
   1.229 to 1.240 over the ff points). At code 63 that alone moves the
   steady floating end from 5.54 V (ideal) to 5.98 V.

At 3.63 V the ceiling admits a steady floating end of `6.0 − 0.1 = 5.9 V`
after the code-63 overshoot, that is `(5.9 − 3.63) / 12.5 Ω = 182 mA`, or
`182 mA / (2.5 × 0.76 mA) = 96` 10BASE-TX units: code 60. The measured
first code is 60 at 27 C and 125 C (overshoot 0.10 and 0.11 V) and 61 at
−40 C, where the unit current (0.756 mA) and the overshoot (0.086 V) are
slightly smaller and code 60 sits 7 mV inside. At 3.30 V the budget is
120 units, above the ladder's top, which is why only the high rail passes.

## Decision

1. **Row 26's TX fixture for this driver is the maximum launch of the
   provisioned code, not the top of the trim ladder.** Section 6.6 says
   "at maximum launch"; D8 sizes the floating end at "maximum swing", the
   top of the row 9 and row 14 windows (1.05 V and 2.80 V MDI, 5.03 V
   floating end at 3.63 V). Row 10's ±40 % range is what puts code 63
   1.46× above nominal, past the window's top by design: the codes above
   what a part needs exist so that a part at the other end of the spread
   can be brought into the window, and a part is provisioned once, at
   27 C / 3.30 V, with TX disabled until then (row 10, D8). At every held
   code of the grid, in both modes and both biases, the sinks are inside
   D10's gate ceiling by at least 651 mV (the record's "What the codes
   say" gives the worst per mode and bias). The live sinks at the held
   code agree with b92b164's traffic grids within 15 mV at every ff point;
   the parked sinks, which the traffic benches do not probe, read 0.1 to
   0.33 V lower and are still inside. Row 26 is scored on that basis.

2. **The excursion is recorded, bounded and not waived.** The 6.0 V gate
   ceiling of D10 is unchanged. A part of the ff corner on the real
   generator, at 3.63 V, that is programmed to 10BASE-TX code 60 or above
   holds its parked 100BASE-TX output sink at −6.01 to −6.08 V VGD while
   it transmits, 13 to 83 mV beyond the ceiling, for as long as it
   transmits. The VDS screen (6.6 V) holds with 0.5 V margin; no junction
   is forward-biased. This condition is outside the provisioning envelope
   and cannot be reached by the §6.3 provisioning, which selects code 16 at
   ff; it is reached only by programming a code the provisioning did not
   choose. The trim sweep's own terminal checks keep reporting it as a
   failure at those points, so a change that moves it is seen.

3. **Headroom work is a follow-up, not a limit change.** Either the
   generator's ff spread (its 1.24× unit current against the ideal
   reference, 1.229 to 1.240 over the ff points) or the ladder's top can
   give the sweep its margin; both are sized by
   other rows (D12, row 10) and neither is changed here. Issue #149 carries
   the two options. Until one lands, the host must not program a 10BASE-TX
   code above 59 on a part that the §6.3 provisioning did not place there.

## Consequences

- Row 26's evidence for the TX half is the held-code traffic grid (the
  §6.6 fixture at the provisioned code) plus the trim sweep's per-code
  probes as the characterization of the ladder. The per-code probes stay
  in the bench so the first code past the ceiling is read, not inferred.
- The real generator's corner spread is now a row 26 input as well as a
  row 10 one: its quotient at ff sets the first code past the ceiling.
- This record changes no row and no bound. It scopes the row 26 test
  condition for this driver; whether that scoping is a spec-row change
  (EE and market review) or a process record (EE review) is for the
  reviewers, and both reviews are asked for until they say.
- Open: the fault and power-sequencing cases of §6.6 (open, shorted, ±20 %
  line-side load; reset and power-up ordering) remain unrun; the RX
  fixture is untouched.
