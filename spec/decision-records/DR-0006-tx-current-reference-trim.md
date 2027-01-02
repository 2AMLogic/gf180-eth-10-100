# DR-0006: TX current reference — a switched reference resistor provisioned per unit

- **Status**: proposed. The netlist of this record is now `29b0838c`, which adds a
  6 V-area series resistor at each shunt gate ([gate resistor record](../../sim/bias-gen/records/20261231-124000-9c7f88c-gate-resistor-6v-area-debug.md)).
  Record [`20270101-002943-56f239b`](../../sim/bias-gen/records/20270101-002943-56f239b.md)
  re-collects part of the evidence on it, and record
  [`20270101-033940-702f662`](../../sim/bias-gen/records/20270101-033940-702f662.md) completes row 10
  over M81 and adds loaded RX (see Consequences). Fleet
  results below that cite neither record are on the netlist before the
  change. The shunt and gate-resistor device choice of R1 is scoping only. On the thick-oxide shunt netlist without the resistors
  (`bias_gen.spice` sha256 `04669181`), the [held-code record](../../sim/bias-gen/records/20261231-082830-7f80942.md)
  has the nine nominal 32-code sweeps, the reference calibration over M81
  (81 of 81 op units) and row 10 with the real bias at the calibrated code
  over M81 on the fleet (162 of 162 point-modes pass, as do 162 ideal
  controls). Loaded RX has 54 of 54 units at `ff` and 33 of 54 at `ss`. The
  other 21 `ss` RX units, rows 9 and 14, start-up, dead-state and equilibrium,
  mismatch Monte Carlo, extracted verification and receive-path qualification
  over the grid at the reset code remain open. The initial thin-oxide
  measurements (2026-12-29) are history, not evidence for this netlist.
- **Date**: 2026-12-29
- **Proposed in**: issue #155
- **Related**: [DR-0001](DR-0001-target-spec.md) D8 (on-chip amplitude trim,
  host-side factory calibration), D11 (reference and bias allowance), D12
  (the adopted bandgap and the current generators designed here);
  [DR-0004](DR-0004-tx-sink-vgd-at-unprovisioned-codes.md) (TX sinks at
  unprovisioned codes); [`spec/target-spec.md`](../target-spec.md) rows 9,
  10, 14 and section 6.3
- **Supersedes**: nothing. DR-0001 D8 ruled out "an external bias resistor in
  place of the on-chip trim"; the resistor here is on chip and is itself
  trimmed on chip, so that ruling stands.

## Context

The bias generator (`design/bias_gen.sch`) closes one loop: an OTA drives a
PMOS source until the voltage across an on-chip poly resistor `RREF` equals
the bandgap's `vref`, so the unit current is `vref / RREF` and the outputs are
copies of it in the ratios 48:120:1 (`iref100` : `iref10` : `irx`). The loop is not the problem: `vfb` sits within
0.3 mV of `vref` at all 81 M81 points with at least 64 dB of gain (record
[`20261228-121401-f816ac9`](../../sim/bias-gen/records/20261228-121401-f816ac9.md)).
The resistor is. The library's resistor sections set `rsh_ppolyf_u` to 280 /
350 / 420 ohm/sq at `res_ff` / typical / `res_ss`, so `RREF` reads 19.2 / 24.0
/ 28.8 kΩ and `iref100` spans 1.975 to 3.019 mA, 1.53×, while the MOS families
alone move it about 1 %. The resistor alone reproduces the 1.53×; the MOS
corners alone give 1.01×.

Row 10's 64-code amplitude ladder is graded around nominal: it must reach 0.6
and 1.4 of nominal with no step above 1.6 %. A ladder whose unit current
scales with its reference can do that only if the reference spans at most
(0.6 + 63 × 0.016) / 1.4 = 1.149×, whatever its offset, unit size or
weighting. That is for the specified six-bit ladder's 63 intervals; `N`
intervals would admit (0.6 + 0.016 `N`) / 1.4. With the ideal reference the driver meets row 10 at 90 of 90
point-modes; with the real generator it meets 54 of 90 and misses at every
`ff` and `ss` point in both modes (record
[`20261228-084333-d2f2dca`](../../sim/tx-line-driver/records/20261228-084333-d2f2dca.md),
kept as the baseline): at `ff` the range below nominal is 29.3 to 32.1 % and
the step 1.86 to 1.94 %, at `ss` the range above nominal 20.7 to 26.5 %.
Those misses are a decision on the reference, not a sizing of the driver.

DR-0001 D8 lets a resistor set an absolute value only behind the TX trim, and
DR-0001 also ruled out an external bias resistor. What is left is to trim the
reference resistor on chip, which is a new provisioning step and therefore a
spec change.

## Decisions

| # | Decision | Rows |
|---|---|---|
| R1 | The reference resistor is trimmed on chip. An 18.4 kΩ `ppolyf_u` base is in series with five binary-weighted segments (437.5 Ω × 1 / 2 / 4 / 8 / 16), each shunted by a 6 V NMOS controlled by one bit of `rtrim[4:0]`. The shunt and gate-resistor device choice is scoping only, pending M81 stress and start-up runs. | 9, 10, 14 |
| R2 | One reference code per calibrated unit (in the bench: process case, mismatch draw and assembled magnetics case), selected at 27 °C / 3.30 V as the code whose `iref100` is nearest 2.4 mA (the lower code when two are equally near) and held over temperature and supply, as section 6.3 holds the amplitude codes | 9, 10, 14 |
| R3 | The reference code is factory-measured with the two amplitude codes, written to a vendor MDIO shadow field, read back and committed with them. TX and auto-negotiation require valid provisioning and settling. TX is inhibited through every subsequent speed change and its settling interval. | 7, 9, 10, 14 |
| R4 | `rtrim` resets to 0: with the shunt gates held low (a top-level clamp, not yet implemented), every segment in, the lowest current (0.63× to 0.94× nominal over the resistor corners at 27 °C / 3.30 V). The receive front end runs at that bias until a valid three-field commit. The line driver and auto-negotiation stay disabled through settling. | — |
| R5 | The bandgap keeps its own trim at code 32 (untrimmed); the reference code absorbs its ±2 % spread, which the trim range reserves | — |
| R6 | Row 10's limits (monotonic, ≥ 40 % range each way, step ≤ 1.6 %) and its `grade_trim` screen are unchanged | 10 |

### R1 — Why a switched resistor and nothing else

The loop sets current from the ratio of the bandgap voltage to the effective
reference resistance. The untrimmed spread here is dominated by the resistor.
DR-0001 rules out an external bias resistor. Changing resistor type does not
remove the need to trim. In the pinned gf180mcuD corner model the sheet
resistance of `ppolyf_u` spans 280–420 Ω/□ (1.500×), of `npolyf_u` 250–370
(1.480×) and of `rm1` 0.078–0.102 (1.308×). The last two are tighter than
`ppolyf_u`, but all three exceed the 1.149× ladder bound derived above, and
resizing or reweighting the specified six-bit driver ladder cannot cross it.
DR-0001 D10 selects `ppolyf_u` and its 1 kΩ, 2 kΩ and 3 kΩ sheet variants for
resistors; this trim uses `ppolyf_u`. The switched resistor
adds six string resistors, five NMOS shunts and five gate resistors around the
existing loop. Each gate resistor (`ppolyf_u_1k_6p0`, 1 µm × 20 µm) sits between
an `rtrim` port and its shunt gate. Without it a fast edge on the port couples
into the segment node and forward-biases the shunt junction: an 18 → 0 step
with a 1 ps edge reached −1.00 V at `tt` / 27 °C / 3.63 V against the −0.30 V
screen, and −0.14 V with the resistor
([gate resistor record](../../sim/bias-gen/records/20261231-114500-4405c52-shunt-gate-resistor-debug.md)). The resistor is the 6 V-area device,
drawn under Dualgate in layout, because its terminals reach the 3.63 V port
level and 3.75 V on an 18 → 31 step
([6 V-area record](../../sim/bias-gen/records/20261231-124000-9c7f88c-gate-resistor-6v-area-debug.md)).
That record checked the junction screen with all bits switched together on
18 → 0, 31 → 0, 0 → 31 and 18 → 31 at `tt` / 27 °C / 3.63 V and on 18 → 0 at
`ff` / −40 °C / 3.63 V. The
[transition record](../../sim/bias-gen/records/20270101-092744-b0ed219-transition-summary.md)
has since taken all 992 ordered pairs of codes over M81 on a 1 ps edge.
At the recorded solver settings (Gear, default `reltol`, no explicit maximum
timestep), the fleet found shunt drains or sources below −0.30 V at 25 of
the 27 points at 3.63 V on recommits from 24, 25, 26 or 28 to 0. The lowest
values at 3.30 V and 2.97 V were −0.286 V and −0.252 V respectively. No
first commit from reset missed the screen.

The [solver sensitivity check][solver-sensitivity] changes the classification
of 28 → 0 at `tt` / −40 °C / 3.63 V in a local 100BASE-TX replay. Tightening
`reltol` to `1e-4` moves MNrt3 VDB from −0.30025 V to −0.29310 V. At
`sf` / 125 °C / 3.63 V it still reaches −0.31347 V. Treat the miss as
an open design risk. The [fleet releases][release-fleet] below give the
points and transitions that cross the screen at four solver settings.

With the fleet's default relative tolerance, a 1 ns edge on 28 → 0 misses at
16 points and a 10 ns edge reaches −0.180 V. With 1 ps edges, the
[corrected ripple results][skew-correction]
cover bits 2 → 3 → 4 and 4 → 3 → 2 at equal spacing. A total skew of 0.5 ns
misses at 20 and 19 points respectively. Neither order misses at 5 or 50 ns.
These results establish no safe skew threshold. A local debug replay at 10 ns total
skew missed when bits 3 and 4 fell together. Grouped and uneven releases
over M81 are in the [fleet releases][release-fleet]. On 31 → 0 the ripple
from bit 0 to bit 4 over 10 ns reaches −0.267 V. The gate resistor alone does
not hold the screen at the maximum supply.

The [direct-release diagnostics][release-check] measure diode currents and
duration at two points in both modes. On 28 → 0 at `sf` / 125 °C / 3.63 V,
with 1 ps edges, releasing bit 2 first and bits 3 and 4 together 10 ns
later reaches −0.315 V. The largest peak is 56.93 nA and the longest time
below −0.30 V is 1.332 ns. Separating the last two edges by 0.5 ns still
misses. Reversing either order stays inside. This rules out treating total
skew alone as protection. Both relative tolerances and both maximum
timesteps show the same classification. These local DC-start diagnostics
set no safe driver timing or injection limit.

The [fleet releases][release-fleet] repeat the four releases to 0 in both
modes at all 81 points, at two relative tolerances and two maximum timesteps.
All 1,296 units verified over two launches ([first][release-first],
[second][release-second]). The misses at 3.63 V are not a solver artifact. 21
of the 27 points there have a junction below −0.30 V at all four solver
settings. The lowest is −0.3278 V, on 28 → 0 at `ss` / 125 °C with bit 2 first
and bits 3 and 4 last. No tested release misses at 3.30 V (lowest −0.2835 V)
or 2.97 V (−0.2433 V). Part of the walk's count was numerical. 24 → 0 stays
inside at every point, and 25 → 0 misses only when bit 0 falls before bits 3
and 4. One 10 ns fall of all released bits keeps at least 119.0 mV of margin
at every point, and a 1 ns fall still misses. Releasing bits 3 and 4 before
the low bit stays inside, with as little as 10.3 mV of margin. The opposite
order is the worst case measured, so total skew is not a usable limit. The
largest peak model diode current is 81.58 nA and the longest time below the
screen 2.213 ns, both at `ss` / 125 °C / 3.63 V. No current or duration limit
is characterized. Edges between 1 ns and 10 ns, other release sequences, other
starting codes under skew and a real driver were not run. The answer chosen
is a slowed release in the driver, in the [timing rule](#r1--timing-rule-for-the-rtrim-inputs)
below. Without it the releases to 0 miss the screen at the maximum supply.

The shunts are `nfet_06v0`, a departure from the device table of DR-0001 D10,
which lists the 6 V devices for the TX output switches and the RXP/RXN inputs
only. The thin-oxide shunts exceeded the 3.63 V screen during a mode change
([debug record](../../sim/bias-gen/records/20261230-044700-b4e1d60-rtrim-shunts.md)).

- **Range.** The nominal resistance the loop wants is 24 kΩ × (1 + bandgap
  error) / (sheet ratio × geometry error). Over the resistor corners the sheet
  ratio is 0.8 to 1.2; reserving ±2 % for the bandgap's untrimmed spread and a
  few per cent for geometry gives 19 kΩ to 32 kΩ. With ideal switches the
  nominal string spans 18.4 kΩ (code 31) to 31.96 kΩ (code 0), implying
  0.751× to 1.304× of 2.4 mA at a 1.2 V reference and a 48:1 mirror ratio.
  The [initial thin-oxide schematic sweep][trim-record] at `tt` / 27 °C /
  3.30 V measured 1.807 and 3.105 mA (0.753× and 1.294× nominal). Finite shunt on-resistance adds to the
  effective resistance at code 31. In the calibration sweeps on the
  [thick-oxide netlist][held-code-record], `tt` selects code 18, `ff` and
  `res_ff` both 4 (`ff` was 5 on the thin-oxide netlist), `ss` and `res_ss`
  27 and 28, leaving four steps down to 0 and three up to 31. Mismatch coverage is pending.
- **Resolution.** In the [thick-oxide fleet sweep][held-code-record] at
  `ss`, codes 27 and 28 bracket 2.4 mA at 2.38280 and 2.44010 mA, a step of
  2.39 % of the 2.4 mA target. Across the nine process sweeps at 27 °C /
  3.30 V, the selected codes give residuals of −0.717 % to +0.991 % relative
  to 2.4 mA. In the same record at `tt` / 27 °C / 3.30 V with `rtrim = 18`,
  both polarities were measured through all 64 codes of each amplitude
  ladder. The maximum amplitude steps are 1.52319 % in 100BASE-TX and
  1.51356 % in 10BASE-T, against the 1.6 % limit.

At the 3.63 V rail, a speed change drives the MSB drain below ground while its
gate is high. The thin-oxide shunt reached +3.630681 V VGD at `tt` during the
100BASE-TX to 10BASE-T transition, beyond the DR-0001 D10 screen. The five
shunts now use `nfet_06v0` (96 µm / 0.7 µm). Their gate drive still comes
from the avdd-level `rtrim` bits. In a local replay of that operating point,
the peak was +3.630842 V against the 6.0 V gate limit. The
[shunt stress record][shunt-record] gives signed extrema over startup, both
speed changes and the recommits. The revised shunt resistance contributes
to effective resistance, so select new reference and amplitude codes before
qualifying the revised DUT over the grid.

**Scoping only.** The `nfet_06v0` shunts and the `ppolyf_u_1k_6p0` gate
resistors are not qualified devices. On the netlist with the gate resistors
(`29b0838c`) the start-up and shunt-voltage benches have run over M81 (schematic record
`20270101-002943-56f239b`). Junction current and duration have only the
[two-point diagnostics][release-check]. Mismatch and layout remain open. The choice stands for further evaluation.

The gate resistor is also not sized against a physical edge rate. The 1 ps
edge is an idealised stimulus, and the records give no excursion without the
resistor at a standard-cell edge of about 1 ns, so its necessity there is not
shown.

The 5-bit range is provisional too. It rests on corner evidence with no
mismatch Monte Carlo, with three codes of margin at `res_ss`; mismatch may
require a different range.

### R1 — Timing rule for the `rtrim` inputs

Issue #221 takes the voltage-screen route with a rule on the driver. The
netlist stays at `29b0838c`. Nothing here qualifies a current or a duration
of forward bias, so the −0.30 V screen of DR-0001 D10 still applies as it is.

**The rule.** At the bias generator's `rtrim[4:0]` ports, for every change of
code while the supply is up:

| Item | Limit |
|---|---|
| Edge | Each switching bit takes 10 to 20 ns rail to rail. At no point in its swing is it steeper than the 10 ns ramp, 0.363 V/ns at 3.63 V. |
| Skew | Every switching bit starts within 10 ns after the commit, so the last has finished 30 ns after it. |
| Order | Any, for rising and falling bits alike. |

**What the driver must do.** The `rtrim` driver is the top-level level shifter
and clamp of R4. It is not designed yet. It has to meet the rule by
construction:

- Each bit has the same output stage with its slew limited by a current or an
  RC. A plain standard-cell output does not comply. Its edge is about 1 ns,
  and 1 ns edges miss the screen ([fleet releases][release-fleet]).
- All five bits are retimed on one clock edge, which is the commit, and have
  matched paths to the ports. The code does not glitch between commits.
- A reset or a clamp that forces `rtrim` to 0 while the supply is up is a
  release like any other and goes through the same slew-limited stage.
- The driver's own bench shows the limits at the ports, loaded by the gate
  resistors and shunts, over M81 with mismatch and then extracted. It reports
  the steepest slew, the longest edge and the largest spread between bits.

Until that bench exists the rule is a requirement on the top level, not a
demonstrated property of it. The supply ramp, where the gates must be held low
(R4), is outside the rule.

**Evidence.** The [timing-rule check](../../sim/bias-gen/release_rule.py) ran
these five groups on the fleet, on the unchanged netlists. Every planned unit
is verified against its worker's receipt.

| Record | Units | What it shows |
|---|---|---|
| [Releases][rule-release] | 432 of 432 | 24, 25, 26 and 28 → 0 from settled starts at the 27 points at 3.63 V in both modes, all 216 combinations. 5,184 releases on a 5 ns lattice of start times that covers every order, with finer starts and slow, mixed and bent edges. Each ran at two relative tolerances and two maximum timesteps. |
| [Between the lattice points][rule-scan] | 216 of 216 | The same 216 combinations in 9,072 more releases: finer starts and low-bit edges around the lowest lattice release, and 32 seeded random legal releases per code. One solver setting. |
| [Transition walk][rule-walk] | 486 of 486 | The first commit from reset and all 992 recommits over M81 in both modes, on one fast and two slow stimuli. |
| [First emission][rule-emit] | 1,944 of 1,944 | TX enabled 250, 500 or 1000 ns after a commit from reset or from code 31, over M81 in both modes, on the two slow stimuli. |
| [Scrambled IDLE, Manchester and link pulses][rule-traffic] | 1,944 of 1,944 | The first emission again in the corrected #155 bench, 500 or 600 ns after a commit from reset or from code 31, over M81, on the same two stimuli. |

- **Junctions.** All 51,840 junction comparisons of the lattice releases are
  inside the −0.30 V screen with the solver spread added. None is uncertain.
  The lowest is −0.2056 V, 94.4 mV inside, on 28 → 0 at `ss` / 125 °C with
  bits 3 and 4 starting 7.5 ns after bit 2. The four solver settings move no
  minimum by more than 0.054 mV. Between the lattice points the lowest is
  −0.2073 V, 92.7 mV inside, with bits 3 and 4 starting 6 to 6.5 ns after
  bit 2. The lowest random release reaches −0.1504 V. No junction spends time
  below the screen, and the peak model diode current is 2.911 nA. Every other
  shunt terminal stays inside its D10 screen.
- **Other codes.** The walk finds no junction below −0.30 V on any of its
  482,598 transitions (lowest −0.2050 V, 28 → 0). 30, 29 and 31 → 0 are within
  8 mV of that. The walk ran at one solver setting, and the fast stimulus is
  one skew, so these codes are less closely covered than the four above.
- **Settling.** The walk's 519.2 ns on 31 → 0 is a conservative estimate
  from interpolating absolute error. The [signed-current replay][rule-settling]
  puts the last entry into ±1 % at 491.4 ns for that step and 475.7 ns
  for 30 → 0. Both stay inside from 500 ns through the 4.9 µs reading.
  **0 → 31** is still outside at 500 ns on both slow orders in 100BASE-TX
  at `ss` / 125 °C / 2.97 V. The errors are −1.094 % with bit 4 last and
  −1.090 % with bit 4 first. Both enter at 503.9 ns. The fast stimulus
  enters at 497.4 ns. These results apply to the walk's Gear
  settings with default `reltol` and no explicit maximum step. A tighter
  single-point diagnostic put 0 → 31 inside by 480 ns. That leaves 500 ns
  unqualified over M81. The first commit from reset takes at most 437.8 ns
  by the original estimate. R3's candidate remains 600 ns from the commit.
- **First emission, hand-picked pattern.** At 500 and 1000 ns all 1,296
  units pass inhibition,
  readiness and the first-lobe windows. The worst reference error 1 ns before
  enable is 0.183 % and the least lobe margin 28.5 mV. The reference enters
  ±1 % by 409.2 ns. At 250 ns, 91 of 648 units are outside ±1 % at 1 ns before
  enable (up to 11.883 % error), and two of them also miss the row 9 window by
  up to 7.0 mV. In 89 of the 91 the final ±1 % entry comes after enable. The 1 ps commits failed at that wait too. The wait must stay above
  250 ns, and R3's candidate does.
- **First emission, section 2.4 stimuli.** With scrambled IDLE, Manchester or
  a link pulse first, all 1,944 units pass every screen at 500 and 600 ns:
  inhibition up to enable, readiness from enable on, first-edge timing, both
  graded lobes and, in 100BASE-TX, the scheduled holds. The reference makes
  its last ±1 % entry within 409.1 ns of the commit (`ss` / 125 °C / 2.97 V).
  Its error at enable is at most 0.178 % at 500 ns and 0.024 % at 600 ns. The first
  ±50 mV crossing follows enable by 41.6 to 43.7 ns. Sampled from their own
  entry at the MDI, the lobes keep at least 27.5 mV to the row 9 window and
  210.8 mV to the row 14 window. These commits go from reset or code 31 to
  the calibrated code (27 at `ss`). They do not test the walk's 0 → 31
  recommit with TX enabled.

**Between tested settings.** The lowest release has the fastest legal edges on
bits 3 and 4, both late and together. Slowing them, or moving them apart,
raises the minimum: with 20 ns edges on all bits the lowest is −0.0848 V. In 24 → 0
the two bits are worst together. The scan moved the lowest minimum by 1.7 mV
from the lattice's, against 92.7 mV of margin. The slew limit matters as much
as the edge time. In a local debug replay reported in the review of PR #228, a
28 → 0 release at `ss` / 125 °C / 3.63 V with 10 ns falls that take 98 % of
the swing in 1 ns reached −0.339 V. The rule excludes that edge. This is sampled evidence and
not a proof over every waveform the rule allows.

**Earlier cases.** No netlist changed, so each earlier record still matches its
own inputs. Results with a held code do not depend on the commit edge and
stand as they are: row 10, start-up before the commit, equilibria, speed
changes and loaded RX. The simultaneous 10 ns edges of the
[fleet releases][release-fleet] and the [edge walk][skew-correction] are inside
the rule, and the new releases repeat the 119.0 mV. The other commits in those
records, in the start-up bench and in the [first emission][first-emission] use
edges or skews the rule forbids, mostly 1 ps edges. They describe a driver
without the rule, and the records above replace them for a driver that meets
it. The [scrambled-IDLE first emission][first-emission-full]
commits on 1 ps edges or over 100 ns of skew, both outside the rule. The
[repeat on the rule's edges][rule-traffic] keeps that bench, its readings and
its screens and moves only the five reference bits, for the commits from reset
and from code 31. The hand-picked emission check has no scrambled IDLE, no
link pulse and no 600 ns wait, and samples 10BASE-T from the schedule. It stands
only as the diagnostic of the 250 ns wait. The amplitude words still switch on
1 ps edges at the commit, because the rule covers `rtrim` only.

**Scope.** The rule meets the voltage screen in the merged schematic, with ideal
sources behind the gate resistors. It qualifies the releases tested here at
3.63 V, not the shunt or gate-resistor devices. Driver impedance, supply and
ground bounce, mismatch and extracted parasitics are not modelled. A driver
that cannot meet the rule reopens this decision.

### R2 — One code per unit, held

The selection is the reference's counterpart of section 6.3's rule for the
amplitude codes. Choose once at the nominal supply and temperature for each
unit and hold. A bench unit is a process case, a mismatch draw and an
assembled magnetics case, as section 6.3 defines it. Each unit selects
`rtrim` from its own 32-code sweep, then its amplitude codes at that code.
Draws of one process case do not share a code: the fixture measures every
board, so reusing the corner's code would grade a residual current that no
provisioned part has. Under the section 2.2 resistor-ratio envelope, which
covers the base and segment ratios the models do not vary, each envelope
case is a unit too: the ratios are perturbed before both selections and
stay perturbed at every held point. The codes quoted in this record are one
per process case without mismatch. They are corner-only evidence and are
not the codes of any mismatch unit. The selection accounts for the die's effective
reference resistance and bandgap voltage. The fixture selects it on the same
isolated board used to calibrate the amplitude codes.

The loop gives approximately `iref100 = 48 × vref / Reffective`. In the
[initial thin-oxide sweep][trim-record] at `tt` and 3.30 V, `vref` falls
from 1.20198 V at 27 °C to 1.19728 V at 125 °C.
Both the bandgap and effective resistance therefore contribute to drift.
At 3.30 V, relative to each process case's own 27 °C current, measured
`iref100` changes by −1.105 % to −0.755 % at −40 °C and −0.417 % to
+0.125 % at 125 °C. The largest measured change between the 2.97 V and
3.63 V endpoints is at `ss` / 125 °C, from 2.37286 to 2.37588 mA, or
+0.127 % relative to the 2.97 V current. With the proposed 6 V shunts and
code 27, the [held-code record][held-code-record] gives 2.37497 to 2.37887 mA
at the same `ss` / 125 °C endpoints, a rise of +0.165 %.

### R3 — Provisioning

The reference code joins the pair of amplitude codes in the same host-side
record and the same commit sequence: written to a vendor MDIO shadow field,
read back, committed together. At reset, the host must check that all three
fields are present and valid before attempting the commit. Hardware enables
TX and auto-negotiation receive arbitration only after the commit, reference
start-up and post-commit settling wait.

A commit moves the reference current after power-up is long over: at `ss` /
27 °C / 3.30 V, code 0 to 27 steps `iref100` from 1.513 to 2.380 mA, and a
local single-point startup transient (debug, not evidence) enters the final
±1 % band 0.318 µs after the commit. The hardware therefore waits after every
commit, the first and each recommit, before the first NLP, FLP or data
emission. This record does not fix the length of that wait: the single points
here are not a bound. It is set from the startup bench over M81.

The startup bench commits the process case's code from reset in 100BASE-TX,
then recommits the string's end codes. In 10BASE-T the transitions are the
selected code to 31 (27 to 31 at `ss`) and 31 to 0. In 100BASE-TX they are 0 to
31, 31 to 0 and 0 to 31. That bench does not exercise 0 to 31 in 10BASE-T;
the [separate M81 recommit check](../../sim/bias-gen/records/20270101-070534-2d702f7-recommit10.md)
does, verified against its fleet receipts. Both time each recommit into the
±1 % band of the live output. At
`ss` / 27 °C / 3.30 V, a local single-point run (debug, not evidence) settles
every recommit within 0.42 µs. The M81 runs are listed under
Consequences.
The [transition record](../../sim/bias-gen/records/20270101-092744-b0ed219-transition-summary.md)
times the first commit from reset in each mode and every ordered pair of
codes over M81, with all bits together on a 1 ps edge. The longest time into
±1 % is 0.4810 µs (0 to 31 in 100BASE-TX at `ss` / 125 °C / 2.97 V). The first
commit from reset takes at most 0.4207 µs in 100BASE-TX and 0.3867 µs in
10BASE-T. Steps that move the shunts in opposite directions are not slower:
15 to 16 and back settle within 0.1010 µs. The [corrected skew tables][skew-correction]
time both directions of 0 ↔ 31, 15 ↔ 16 and 10 ↔ 21 at 1, 10 and 100 ns
of skew and 0 ↔ 28 at 0.5, 5 and 50 ns. From the first changing bit's edge,
the longest measured times are 0.4972 µs for edges and skews through 10 ns,
0.4575 µs at 50 ns and 0.5401 µs at 100 ns. The other 984 ordered pairs
have only simultaneous 1 ps measurements. The benches time the current
only.

The [first-emission record][first-emission] enables the real driver into
the section 4.2 load 250, 500 or 1000 ns after the commit, from reset and
from code 31, in both modes at all 81 points (972 of 972 fleet units
verified). The [restated report][first-emission-restated] places the MDI
extrema from 20 ns to 1 ns before enable. Over that interval |MDI| stayed
below 0.67 µV. The ±50 mV emission search starts with the enable ramp,
leaving the final 1 ns of inhibition unchecked. The first crossings follow
enable by 73.6–75.0 ns in 100BASE-TX and 42.0–43.7 ns in 10BASE-T.

The reference error was sampled 1 ns before enable (349, 599 or 1099 ns
from transient start). At the 250 ns wait, 36 of 324 samples exceed 1 %
error, including 29 first commits at `ss` and `res_ss` and 7 recommits from
31 at `ff` and `res_ff`. The worst error is 10.084 % at `ss` / 125 °C /
2.97 V. At 500 and 1000 ns the worst errors round to 0.135 % and 0.001 %.
Independently, the last entry into the final ±1 % band occurred by enable
for the same 288, 324 and 324 units out of 324. The archive gives no error
value at enable.

The first +, − and NLP lobes as read lie inside the row 9 and row 14 windows
at all three waits. The least margins round to 0.9 mV at 250 ns and 28.4 mV
at 500 and 1000 ns. The 100BASE-TX samples followed the schedule. Spec
section 2.4 calls for 20 ns after the entering edge. At two debug points,
the first + lobe was read 14.8 and 17.0 ns after entry and the first − lobe
18.8 and 21.0 ns after entry. Nothing bounds the difference, so the 0.9 mV
at 250 ns supports no claim at the section 2.4 point. The
10BASE-TX lobes were also read at fixed times, 25 ns after the scheduled
half-bit boundary and 50 ns after the scheduled pulse start, so the line
delay puts them earlier in each lobe than section 2.4 asks. That difference
is unmeasured. The least margin as read is 150.8 mV at 250 ns and
211.6 mV at 500 and 1000 ns.

With TX enabled, the reference enters its final ±1 % band within 393.4 ns of
a first commit and 302.8 ns of a recommit from 31. The walk's slowest steps,
0 to 31 and the skewed commits to 0.5401 µs, were not run with TX enabled,
and that record has no wait between 500 and 1000 ns.

A [later run][first-emission-edges] reads the MDI and the reference up to the
start of the enable ramp at waits of 500 and 600 ns from the first committed
edge. It commits all three codes from reset, from `rtrim` 31 with complementary
amplitude words, and from the complement of all three codes with edge starts
spread over 100 ns. The inputs request a link pulse and then data while TX is
disabled. The last request ends 56 or 60 ns before enable in 100BASE-TX and
70 ns before enable in 10BASE-T, measured at the input midpoints. In the
original run |MDI| stays below 15 µV from 20 ns into the transient until
enable. The reference settles within 445.1 ns of the first committed edge.

The [correction][first-emission-idle] retains all 972 matching 10BASE-T fleet
executions. The first ±50 mV crossing follows enable by 42.0–43.7 ns, after
the first driven edge at 40 ns and before its 1.25 V crossing. Timed from each
lobe's own entering edge, the first Manchester half-bits, the link pulse and a
pulse at the next FLP position meet the section 2.4 windows with at least
210.8 mV of margin. These runs time |MDI|, so the crossing carries no sign.
The original MLT-3 stimulus used hand-picked runs. Its 0.9785–1.0198 V
magnitudes across both signs cannot establish the row 9 margin in scrambled
IDLE.

The [complete record][first-emission-full] adds the 486 corrected 100BASE-TX
units, which drive scrambled IDLE from the PCS reset seed, so all 1,458 planned
fleet units are verified. Every unit passes every screen at both waits. In
100BASE-TX the first ±50 mV crossing follows enable by 41.6–43.0 ns with the
sign of the first driven level. The first holds of at least three UIs of each
sign read 0.9776–1.0209 V, at least 27.6 mV inside the row 9 window. The
reference settles within 445.0 ns of the first committed edge, and is within
0.36 % of its late value at enable.

For simultaneous 1 ps edges the walk reaches the provisioned code from any
of the other 31 codes within 0.4210 µs. The longest time for the edges and
skews through 100 ns it tested is 0.5401 µs. That exceeds 500 ns and leaves
59.9 ns at 600 ns. **The candidate wait is 600 ns from the first committed
edge**, for edge starts that span at most 100 ns. This record does not fix it.
The bench uses the nominal section 4.2 load, ideal code sources and no mismatch
or extraction.

A later speed change activates the parked TX current mirror even when the
committed reference code and both amplitude codes stay fixed. The speed
controller must inhibit both TX data paths and the link-pulse sequencer
before it changes the analog bank select. It must keep TX inhibited until
the new bank settles, restarting that interval on another bank change.
Provisioning validity and the post-commit wait still govern release. The
real-bias traffic benches start in the opposite speed and switch banks
with all three codes held. They screen the inhibited MDI and first
permitted MLT-3 hold or Manchester half-bit at a candidate 2.1 µs wait.
The interval for the implementation remains open pending loaded-MDI
qualification and measurement of the first allowed emission at each
required condition.

The digital top implements provisioning for the two amplitude codes.
`rtl/eth_tx_trim.v` takes a commit once `TRIM_100` and `TRIM_10` have been
written, and `rtl/eth_10_100_top.v` enables TX on that commit and reference
ready. Its TX gate also allows receive arbitration to advance on an
unprovisioned PHY. With a peer forced to 100 Mb/s, the PR review observed
parallel detect setting MDIO auto-negotiation complete and partner ability
while the trim status still showed uncommitted and TX was disabled.
The integration and verification work includes:

- a third shadow field for `rtrim`, with readback, and its committed output to
  the bias generator, reset to 0;
- one atomic commit of all three codes, rejected unless all three were written;
- a provisioning gate for TX and auto-negotiation receive arbitration that
  holds both through the reference-start and post-commit settling wait,
  including on recommit. While held, clear negotiation complete and link
  status, keep the MDIO link partner ability at its reset value, and discard
  any received pulse or parallel-detect state so negotiation starts fresh
  when the gate releases;
- an integration bench with a live peer. Exercise incoming FLPs and a forced
  100 Mb/s peer that drives parallel detect. At reset, after incomplete shadow
  writes and after a rejected two-word commit, verify no negotiation progress,
  no negotiated speed or partner ability reported through MDIO, link and
  auto-negotiation complete clear, and no TX emission. Repeat the checks
  through the settling wait after a valid commit. After release, verify
  negotiation starts with fresh peer activity and time the first permitted
  emission in each startup mode. Include a valid recommit;
- with the same live peer and all three codes held, exercise both speed
  changes without issuing a commit. Verify inhibition starts before bank
  selection, remains in force on a repeated speed request during the wait,
  and releases only once the active bank has settled. Measure the first
  permitted emission at the loaded MDI against row 9 or 14, including the
  first applicable link pulse and data emission. Use the results to set
  the bank-select-to-enable interval.

Provisioning and the two settling intervals remain open until the
integration bench covers those sequences.

The schematic bench reads `iref100` through the internal zero-volt probe
`Vi100`. Fixture qualification must demonstrate how the isolated board
measures that current or a calibrated proxy, with measurement uncertainty
accounted for when selecting `rtrim` before selecting either amplitude code.

### R4 — Unprovisioned and reset behaviour

The integration must hold all five shunt gates low throughout the analog
supply ramp, including while the MDIO domain is off or in reset. The bias
generator's inputs reach the gates through series resistors only and have no clamp. The top level must provide the clamp
and verify the handoff to a valid drive during power sequencing. Until
then the reset-current measurements assume driven gates.

`rtrim` resets to 0, which leaves every segment in the string and the current
at its lowest. Before the host writes the code the line driver is disabled, as
row 10 already requires, so no transmission depends on the reset code. The
receive front end does see it, through its `ibias` port: at 27 °C / 3.30 V
`irx` is 31.5 µA at `ss`, 37.7 µA at `tt` and 47.0 µA at `ff` against 50 µA
provisioned. Auto-negotiation therefore must not be enabled before the
reference code is committed. The squelch and the signal detector do not take
`irx` in the current netlists: neither has a bias input, and their tail
currents are ideal 100 µA sources. Integrating their bias, and verifying it
at the reset code if it comes from this generator, are pending. The RX dc/ac and terminal benches at `tt` with
the reset code are recorded beside the provisioned ones in the #155 record;
the receive rows over the grid at the reset code are not measured and are not
claimed. The [loaded RX correction][rx-reset] retains the reset terminal
measurements and ramp thresholds over M81. Both slicers switch at every
point and the `sp` threshold sits 1.5 to 53.5 mV further out than at the
provisioned code. At the 73 reset points with usable zero-input DC and AC
results, `irx` is 31.02 to 47.33 µA. No receive row is graded.

### R5 — The bandgap stays untrimmed

The adopted bandgap has its own one-point trim (DR-0001 D12). Its output is
held at code 32 here, and the reference code absorbs whatever error that
leaves (±2 % untrimmed 3σ), because the reference code is chosen against the
current, not against the resistor. Trimming the bandgap as well would add a
second provisioning step for no row; if the bandgap is trimmed later, the
reference code is simply re-measured after it.

## Consequences

- The [untrimmed bias record](../../sim/bias-gen/records/20261228-121401-f816ac9.md) measures 1.53× reference-current
  spread untrimmed. With held codes the thick-oxide netlist spans 1.027× over
  M81, read from each op unit's 32-code sweep
  ([held-code record](../../sim/bias-gen/records/20261231-082830-7f80942.md)). Row 10 with the real bias passes all 162
  point-modes at the calibrated codes, which includes the `ff` and `ss` points
  missed in the baseline record `20261228-084333-d2f2dca`. The largest step is
  1.561 % (`res_ss` / 27 °C / 3.63 V, 100BASE-TX) against the 1.6 % limit and
  the smallest range on either side of nominal is 41.8 % against 40 %. These
  are schematic runs without mismatch.
- In the [#155 schematic record][trim-record], `iref10` and `irx` track `iref100` over the 81 operating
  points. They span 5.895 to 6.053 mA and 49.13 to 50.45 µA,
  respectively. The loaded RX equalizer tail spans 104.4 to 208.3 µA,
  including 104.4 µA at `ss` / −40 °C / 2.97 V versus 199.2 µA at
  `tt` / 27 °C / 3.30 V. Generator output tracking does not bound the
  current in that tail transistor. The same record gives the RX dc/ac and
  terminal comparison at `tt` with the provisioned and reset codes.
  The revised netlist's [local corner diagnostics](../../sim/bias-gen/records/20261231-073800-2c44ec2-corner-debug.md)
  measured 202.94 µA at `ff` / 27 °C / 3.30 V and 104.39 µA at
  `ss` / −40 °C / 2.97 V. On the fleet ([held-code record](../../sim/bias-gen/records/20261231-082830-7f80942.md)) the
  equalizer tail spans 197.2 to 205.6 µA over the nine `ff` points and 104.4 to
  197.9 µA over the five `ss` points collected; four `ss` points are pending in
  part or in full.
- Supply power against D11 (about 1 mW for reference and bias): the
  [held-code record][held-code-record] tallies it only at reset code 0, where
  the total, delivered reference currents included, is 9.18× (100BASE-TX) and
  21.6× (10BASE-T) that figure at its maximum, with 0.367 to 0.771 mW left after
  subtracting those currents. It has not been tallied at the calibrated codes,
  where slow cases deliver more current, so the D11 and row 23 effect is open.
- A third code to provision. The fixture step and the host record gain one
  field; the MDIO shadow register map (DR-0001 D8, row 10) must carry it. The
  reset default is the lowest current, so the receive path before
  provisioning is biased below its characterized range (R4).
- On the merged netlist `29b0838c`, record
  [`20270101-002943-56f239b`](../../sim/bias-gen/records/20270101-002943-56f239b.md) covers over M81:
  - start-up: 81 of 81 points settle (at reset code 0, 25.8 to 44.1 µs from
    the ramp; after the commit, at most 0.43 µs; after a recommit or speed
    switch, at most 0.52 µs, current only);
  - shunt terminal voltages: 81 of 81 within the DR-0001 D10 screen for the
    transitions that bench exercises;
  - dead-state recovery: 81 of 81;
  - speed change: the first emission passes at 81 of 81 points in each
    direction with a 2.1 µs wait, on the schematic MDI load.
- Record [`20270101-033940-702f662`](../../sim/bias-gen/records/20270101-033940-702f662.md)
  ([per-point tables](../../sim/bias-gen/records/20270101-033940-702f662-row10-points-corrected.md)) adds, on the
  same netlist:
  - row 10: 162 of 162 point-modes pass with the real bias and 162 of 162 with
    the ideal bias over M81. At all 64 codes in both modes, including parked
    sinks, the signed VGD minima stay above −6 V (−5.5656 V real and
    −5.5786 V ideal). The [signed screen][signed-vgd] bounds the maxima at
    +0.8538 V real and +0.8504 V ideal using the same runs. Each bank
    sink shares its gate with a selector drain and its drain with the
    fixed sink. The difference between maximum gate and minimum drain
    voltage gives a conservative bound over both modes and all codes.
  - loaded RX with the held code: 54 of 54 `ff` and 51 of 54 `ss` units (three
    `ss` / 27 C DC/AC benches timed out). The equalizer tail current is as low
    as about 104 µA at `ss` / -40 C / 2.97 V, about half its `ff` value, with
    its node a few tens of mV above ground; these benches have no limit, so
    this is a receive qualification gap, not a pass;
  - reset code 0 at tt / 27 C / 3.30 V only; its comparison DC/AC bench at the
    provisioned code timed out. The reset code over M81 is not run.
- Both follow-up fleet checks are verified against the original jobs' receipts
  ([summary](../../sim/bias-gen/records/20270101-072925-2894678-followup-verified.md)):
  24 of 24 forced-vfb units and 81 of 81 recommit units, none rejected. The
  [review](../../sim/bias-gen/records/20270101-040954-69e45d2-followup-checks.md)
  had left them provisional because the archives held neither receipts nor
  outputs. The records now keep both.
- Equilibria at the 12 points that had counted more than one
  ([record](../../sim/bias-gen/records/20270101-072712-e3f2abf-eq-vref-check.md)):
  with vref held, exactly one crossing at each. With the bandgap in the sweep,
  every extra crossing sits at a sample where ngspice's DC stepping failed and
  it substituted the end of a 10 µs transient run, which the bandgap's start-up
  outlasts: 101 such samples against 101 transient ops in the logs. With those
  set aside, or with a 500 µs window that lets the substitute settle, each
  sweep has exactly one crossing, within 24.60 nA of the held sweep at every
  sample. At `ff` / −40 °C / 3.30 V this accounts for the four crossings and
  the 1.815 to 1.845 V bracket of the earlier 10 mV classification. Not
  established: whether the pinned bandgap has another DC state, which a
  forced-vfb sweep does not search.
- For the 0 to 31 10BASE-T recommit
  ([record](../../sim/bias-gen/records/20270101-070534-2d702f7-recommit10.md)),
  the reference current enters its final ±1 % band within 0.4536 µs at 81 of
  81 points, with 0.28 % to 0.58 % overshoot. Every shunt terminal stays
  within the D10 screen over the whole waveform (smallest margin 0.2139 V).
- Every reference-code transition is timed over M81 in both modes
  ([summary](../../sim/bias-gen/records/20270101-092744-b0ed219-transition-summary.md),
  [record](../../sim/bias-gen/records/20270101-092425-b0ed219-transitions.md),
  [skew correction][skew-correction]).
  All 324 fleet units verified. With all bits together the reference
  current is inside ±1 % within 0.4810 µs for the first commit from reset and
  all 992 recommits, and goes at most 2.8 % beyond its start and settled
  values. Gate and drain-source terminals of the shunts keep at least 2.139 V
  of margin. At the recorded solver settings, four recommits to code 0
  missed the junction screen across 25 of the 27 points at 3.63 V (lowest
  −0.3203 V, 28 to 0 at `sf` / 125 °C / 3.63 V). The [sensitivity
  check][solver-sensitivity] showed that this count depends on the solver
  settings, and the [direct-release checks][release-check] added local
  current, duration and release-order comparisons for 28 → 0.
- The [fleet releases][release-fleet] repeat that count over M81 in both modes
  at four solver settings (1,296 of 1,296 units verified). 21 of the 27 points
  at 3.63 V have a confirmed miss on a release from 25, 26 or 28 to 0, lowest
  −0.3278 V, with at most 81.58 nA of peak model diode current and 2.213 ns
  below the screen. No release misses at 3.30 V or 2.97 V, and one 10 ns fall
  of all released bits stays inside everywhere. Release order decides the
  outcome, not total skew (R1).
- The [loaded RX correction][rx-reset] narrows the conclusions from the
  [original fleet tables][rx-reset-fleet] (395 of 413 executions verified).
  - The 200 µs ramp reads thresholds within 0.33 mV of the committed sweep
    where both converge by DC stepping. The 18 timeouts were all committed
    sweeps at code 0 and 27 °C. Both terminal modes ran over M81 at code 0.
  - During solver fallback the original ramp source could drive −0.5 V at
    an operating point, which left eleven ramp runs with local diagnostics
    only. The [replacement ramps][rx-replacement] ran on the fleet at all 162
    real-bias and four ideal points, each counted on its worker's receipt.
    Every ramp read 0 V at both operating points. Eleven start from a settled
    500 µs transient operating point where DC stepping fails, all at 27 °C.
    The three `ss` campaign timeouts now have provisioned, reset and
    ideal-current fleet readings at 2.97, 3.30 and 3.63 V. At `ss` / 27 °C
    the provisioned code 11 gain at 62.5 MHz is 13.78, 14.92 and 15.51 dB
    against 15.36, 15.63 and 15.86 dB on the ideal current.
  - The equalizer tail device is out of saturation at 21 of 81 provisioned
    points (18 at 2.97 V and three at 3.30 V) and 4 of 81 reset points, all at
    2.97 V. At `ss` / −40 °C / 2.97 V it carries 104.6 µA at code 0 and
    104.4 µA at code 27 while `irx` rises from 31.19 to 49.18 µA. Limited
    headroom prevents reference trim from restoring the nominal current. The
    record defines no limit for receive qualification.
  - The −0.4954 V `sn` threshold and the −1.314 V/V equalizer DC gain that
    record
    [`20270101-033940-702f662`](../../sim/bias-gen/records/20270101-033940-702f662.md)
    lists at code 0 are read from sweep samples the solver substituted, as a
    [local trace of that sweep][rx-trace] shows. The ramp reads −0.3226 V and
    −1.425 V/V.
- The [first emission after the commit][first-emission] is measured at the
  loaded MDI over M81 (972 of 972 fleet units verified, from reset and from
  code 31, both modes, waits of 250, 500 and 1000 ns). The [corrected
  timings][first-emission-restated] show |MDI| below 0.67 µV from 20 ns to
  1 ns before enable. At that endpoint 36 references exceed 1 % error for
  the 250 ns wait. At 500 and 1000 ns all references are within 1 % and the
  first lobes as read are inside the row 9 and row 14 windows.
- At 500 and 600 ns, the [complete first-emission record][first-emission-full]
  verifies all 1,458 planned fleet units. Scrambled IDLE, Manchester and link
  pulses pass inhibition, readiness, first-edge timing and lobe amplitude at
  all 81 points for all three commits. With the 0.5401 µs skew result this
  supports 600 ns as the candidate wait, not 500 ns.
- The 3.63 V junction-screen misses are answered by a timing rule on the
  `rtrim` driver (R1, issue #221), with no netlist change. Within it
  [all 216 releases to 0][rule-release] stay at least 94.4 mV inside the
  screen on the lattice and 92.7 mV [between its points][rule-scan]. The
  top level must build a slew-limited, retimed driver and show that it meets
  the rule. On its edges the [first emission][rule-traffic] with scrambled
  IDLE, Manchester and link pulses passes every screen in all 1,944 units at
  500 and 600 ns. The [signed-current replay][rule-settling] of the walk
  still finds 0 → 31 outside ±1 % at 500 ns at the recorded settings.
- Still open on that netlist are commits skewed by more than 100 ns or driven
  by the real register and level shifters, and
  receive qualification where the equalizer tail runs out of headroom (issue
  #222). The 18 committed zero-input sweeps at
  code 0 and 27 °C still time out; the ramp replaces them. The length of the
  post-commit wait is still not fixed here.
- The row 16 return-loss bench uses the `tt` reference code (18) at every
  process corner. Results outside `tt` are diagnostic until the bench
  applies each process case's calibrated code.
- Not covered by this record: mismatch Monte Carlo of row 10 with the trimmed
  reference (the kit's resistor mismatch envelope, spec section 2.2), the
  extracted netlist, the fixture and guard-band derivation for the reference
  code, and the receive rows at the reset code over the grid.

[held-code-record]: ../../sim/bias-gen/records/20261231-082830-7f80942.md
[trim-record]: ../../sim/bias-gen/records/20261229-084701-0b8c5d8.md
[shunt-record]: ../../sim/bias-gen/records/20261230-044700-b4e1d60-rtrim-shunts.md
[skew-correction]: ../../sim/bias-gen/records/20270101-092425-b0ed219-transitions-corrected.md
[solver-sensitivity]: ../../sim/bias-gen/records/20270101-092425-b0ed219-transitions-sensitivity.md
[release-check]: ../../sim/bias-gen/records/20270101-123635-f9dee39-shunt-debug.md
[release-fleet]: ../../sim/bias-gen/records/20270101-153748-ba509f6-shunts-summary.md
[release-first]: ../../sim/bias-gen/records/20270101-145416-acefc9d-shunts.md
[release-second]: ../../sim/bias-gen/records/20270101-153748-ba509f6-shunts.md
[signed-vgd]: ../../sim/bias-gen/records/20270101-123635-f9dee39-signed-vgd.md
[rx-reset]: ../../sim/bias-gen/records/20270101-192421-f2a22f4-rx-zero-input.md
[rx-reset-fleet]: ../../sim/bias-gen/records/20270101-173554-f5c5fe0-rx-reset.md
[rx-trace]: ../../sim/bias-gen/records/20270101-182605-1efbfda-rx-sweep-trace.md
[rx-replacement]: ../../sim/bias-gen/records/20270101-211737-742af76-rx-reset.md
[first-emission]: ../../sim/bias-gen/records/20270101-223827-5c29a57-commit-tx.md
[first-emission-restated]: ../../sim/bias-gen/records/20270102-053740-a4fae9d-commit-tx-restated.md
[first-emission-edges]: ../../sim/bias-gen/records/20270102-080505-ad7b18b-first-emission.md
[first-emission-idle]: ../../sim/bias-gen/records/20270102-101155-d9dd170-first-emission-restated.md
[rule-release]: ../../sim/bias-gen/records/20270102-164719-f61b89b-rule-release.md
[rule-scan]: ../../sim/bias-gen/records/20270102-170503-b012ebf-rule-scan.md
[rule-walk]: ../../sim/bias-gen/records/20270102-170421-babb32d-rule-walk.md
[rule-settling]: ../../sim/bias-gen/records/20270102-194346-aa07dca-walk-settling.md
[rule-emit]: ../../sim/bias-gen/records/20270102-171617-9627415-rule-emit.md
[rule-traffic]: ../../sim/bias-gen/records/20270102-190109-8ccb185-rule-traffic.md
[first-emission-full]: ../../sim/bias-gen/records/20270102-134313-6145bfa-first-emission.md
