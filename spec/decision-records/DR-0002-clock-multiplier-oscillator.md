# DR-0002: Clock multiplier — architecture, phase count, jitter split and the multiphase oscillator

- **Status**: proposed — schematic, open-loop evidence (`sim/vco-tuning`; the
  45-point record is `20261227-165121-de4e222`). No spec row is claimed; this
  is interim evidence under spec §2.3.
- **Date**: 2026-12-24
- **Proposed in**: issue #50
- **Related**: [DR-0001](DR-0001-target-spec.md) D6, D7, D11, D12;
  [`spec/target-spec.md`](../target-spec.md) row 13; issue #47 (CDR record, open)
- **Supersedes**: nothing. It is the first record for the block DR-0001 D12 says
  is designed here.

## Context

DR-0001 D6 fixes one reference input, 50 MHz REF_CLK, divided to 25 MHz and
multiplied by 5 to 125 MHz. D12 rules out adopting the sibling PLL (0.4078 mm²
assembled, no sustained lock over PVT shown) and leaves two choices to "the
clock multiplier's own record": whether to reuse gf180-pll's `pfd_cp` cell, and
the single-band design itself. D11 budgets 0.12 mm² for the whole multiplier,
loop filter included, and 3 mW of the 150 mW power row. Row 13 (TX jitter, at
most 1.4 ns peak-to-peak over one 2047-UI scrambled-IDLE cycle) "rides on the
clock multiplier and the driver" (spec §3), and D7's phase-picking CDR needs
several evenly spaced phases of the 125 MHz clock.

This record covers the first slice named in #50: the architecture, the phase
count, the loop bandwidth range and the jitter split, and the oscillator with
its control stage, measured open-loop on the schematic netlist. The phase
detector, charge pump, loop filter, feedback divider and the closed loop are
a later record.

## Decisions

| # | Decision | Rows |
|---|---|---|
| M1 | Charge-pump PLL: ÷2 from REF_CLK, ×5 to 125 MHz, single band, no trim | 13 (with M7) |
| M2 | Eight evenly spaced phases from a 4-stage differential ring; the count is an assumption for the CDR record | 20, 21 (through #47) |
| M3 | Differential Lee-Kim delay cell; the loop is closed with one output swap so the ring has no stable DC state and starts from its quiet operating point | 13 |
| M4 | The control voltage gates the four NMOS tails directly. Control range 0.9 V to VDD − 0.2 V; at least 10 % of the span must remain on each side of the 125 MHz point | 13 |
| M5 | `pfd_cp` is not reused; the detector and pump are drawn here in the closed-loop record | — |
| M6 | Loop bandwidth 200 kHz to 1 MHz, an assumption for the closed-loop record | 13, 20 |
| M7 | Row 13's 1.4 ns is split into named contributors; the oscillator's static phase-spacing limit is 100 ps | 13 |

### M1 — Architecture

A integer-N charge-pump loop multiplying the 25 MHz derived from REF_CLK by 5:
one fixed ratio, one band, no band-select or trim logic. That is the
configuration DR-0001 D6 and D12 ask for; the sibling's generality (N = 4–64,
eight bands, a trim that is "executable only in simulation") is cost without
benefit here. The divider that produces 25 MHz from REF_CLK, the ÷5 feedback
divider, the phase-frequency detector, the charge pump and the loop filter
belong to the closed-loop record.

### M2 — Eight phases (assumption, to be confirmed by the CDR record)

The CDR record (#47) is expected to set the number of phases and has not
merged, so the count is an assumption here. Basis: one 125 MBd unit interval is
8 ns, and a phase-picking loop can place its sampling edge only on an offered
phase, so its worst-case static sampling offset is half the phase step. Eight
phases give a 1 ns step and a worst offset of 0.5 ns (6.25 % of a UI); four
would give 1 ns (12.5 %) and sixteen 0.25 ns (3.1 %). Eight is the smallest
count that keeps the quantization under one tenth of a UI, and it comes from a
4-stage ring. Sixteen phases need eight stages of the same cell and about
twice the oscillator current. If #47 asks for another count this decision is
superseded, not amended.

### M3 — Oscillator topology and start-up

A four-stage differential ring of Lee-Kim delay cells: an NMOS pair with a
tail current source, PMOS diode loads and a cross-coupled PMOS latch, all
3.3 V devices (`nfet_03v3`, `pfet_03v3`, DR-0001 D10). The loop is closed with
one stage's inputs swapped. That wiring is what makes the ring start: with an
even number of stages and no swap, the single-ended paths form two even
inverters loops, each a latch with two stable states, and a ring of
pseudo-differential CMOS inverters has the same stable common-mode states. With
the swap the differential loop gain is negative at DC, the only DC solution is
the balanced one, and it is unstable, so the ring leaves it from numerical
noise alone. The bench therefore starts every point from a quiet state — every
source at zero, no `.ic`, no `uic` — and ramps the supply in 20 ns; the
criterion it checks is that a full-swing PH0 crossing appears within 100 ns.
The sibling's single-ended ring needs a `.ic` on every stage to start
(`gf180-pll` `sim/vco-tuning-range/testbench/tb_vco_tuning.spice` lines 113
to 119); this one does not.

The same rotational symmetry that removes the stable states makes the phases
even. Each stage's two outputs are complementary, so the eight outputs are
four rising edges spaced T/4 and their complements: eight phases spaced T/8.
A single-ended ring offers both edges too, but its rising-in to falling-out
delay differs from the reverse by the NMOS/PMOS strength ratio, which the
`fs` and `sf` corners skew by design; its spacing error is a PVT quantity.
Here the spacing error measured on the schematic is below 1 ps at every
control step from the second one up, at all 45 points of the record
`20261227-165121-de4e222` (the limit is 100 ps, M7); at the lowest control
voltage the slow cold corners run at the edge of oscillation and that step's
reported error is not clean (M7). In silicon the error will be set by device
mismatch, which no corner simulates (spec §2.2).

Each output swings between `VDD − VGS` of the diode load and `VDD` (about
1.3 V at the nominal 125 MHz point, 2.6 V differentially), not rail to rail. Each phase needs a differential to
CMOS buffer before the CDR or the PCS can use it; those buffers are not
designed and are an open item.

### M4 — Control stage and control range

The control voltage gates the four NMOS tails directly: there is no mirror, no
second bias pin and no resistor. The tail current is
½·β·(W/L)·(VCTL − VTH)², the delay is roughly C·ΔV/I, and the measured tuning
curve is close to linear in VCTL around 125 MHz, with a gain of 84 MHz/V at
the slow extreme (ss, 125 °C, 3.63 V) and 291 MHz/V at the fast one
(ff, −40 °C, 3.63 V) over the 45 points of the record
`20261227-165121-de4e222`.

The control range is 0.9 V to VDD − 0.2 V:

- 0.9 V was chosen as the lowest control voltage at which the slowest point
  the single-point probes covered (ss, 125 °C) still oscillates with a period
  the loop can count, 12 MHz there in the record; below it the tail's
  overdrive disappears at that corner. The record shows the slowest lowest
  step is elsewhere: at ss, −40 °C and 2.97 V the ring settles at 3.07 MHz
  (a 325 ns period, which it reaches by 105 ns) and at ss, 27 °C at about
  6.9 MHz, because VTH rises at cold and the overdrive at 0.9 V shrinks with
  it. The ring still oscillates there and the frequency still rises at every
  step (`n_rise` is 6 of 6 at 45 of 45 points), so 0.9 V stands; whether the
  loop acquires lock from a 3 MHz start is for the closed-loop record. The
  bench measures that step in 1.5 µs half-windows: the 400 ns windows of the
  first fleet run, `20261227-163012-4077917`, could not hold three of its
  periods at nine points (ss at −40 °C and 27 °C, sf at −40 °C).
- VDD − 0.2 V leaves the PMOS current source of a charge pump its saturation
  headroom at the top of the range. It is an assumption about the charge pump,
  to be confirmed by the closed-loop record.

The loop must find 125 MHz with room on both sides, so at least 10 % of the
range span must remain below and above the control voltage that reaches
125 MHz, at every point. Over the 45 points of `20261227-165121-de4e222` that
control voltage spans 1.18 V (ff, −40 °C, 3.63 V) to 2.10 V (ss, 125 °C,
2.97 V); the low margin is 11.1 % at the first of those points, the tightest
of the grid, and the high margin 36 % at the second, so every point keeps at
least 10 % on each side. Ten percent is 0.19 V at the lowest supply, about a
fifth of the whole PVT spread of that control voltage. The 10 % figure is set
at the level the first schematic design meets at its worst point (11.1 % at
ff, −40 °C, 3.63 V); mismatch
Monte Carlo is not in this slice and the closed-loop record must revisit it.

### M5 — `pfd_cp`: not reused

Read live at `2AMLogic/gf180-pll` `main` `68356d34` on 2026-12-24.

- It exposes four external bias-current pins (`IBN`, `ICN`, `IBP`, `ICP`) and
  two trim bits (`B0`, `B1`). This block has one rail and no external bias; a
  reuse would have to generate four currents and a trim code the single-band
  loop does not need.
- Upstream commits no `pfd_cp` netlist; `design/netlist.sh` exports one per
  evidence record. A pinned reuse needs a file to pin, and there is none, so
  `reuse.lock.json` would have nothing to lock for simulation.
- Its 0.0256 mm² is 21 % of the 0.12 mm² budget for the whole multiplier.

The detector and pump are drawn here in the closed-loop record. If gf180-pll
publishes a netlisted release of the cell, a later record may adopt it.

### M6 — Loop bandwidth: 200 kHz to 1 MHz (assumption)

The loop's unity-gain frequency scales with the product of charge-pump
current, divider ratio and oscillator gain (M4). Over the 45 points that gain
varies by 3.5× (84 to 291 MHz/V, `20261227-165121-de4e222`), so the
charge-pump current is chosen for the highest-gain point and the bandwidth is
checked at the lowest. The range keeps
the loop slow against the 25 MHz comparison frequency (a ratio of at least
25:1, so the reference ripple is filtered by a second-order loop filter) and
fast enough to track the ±100 ppm of row 20 (12,208 bit times at 100 ppm is
1.2 UI, spec row 21) within the 10 µs acquisition of row 20. These are
planning bounds for the closed-loop record, not verified values.

### M7 — Row 13's 1.4 ns, split into named contributors

Row 13 is measured at the MDI over one 2047-UI scrambled-IDLE cycle, so its
jitter has contributors outside the multiplier (#48 and the PCS among them).
The split is an engineering allocation, summed linearly, which is
conservative against independent contributors; none of it is measured here
and no row is claimed.

| Contributor | Allocation (ns p-p) | Where it is settled |
|---|---|---|
| Oscillator period jitter inside the loop bandwidth | 0.30 | closed-loop record, jitter simulation |
| Static phase-spacing error at the transmit clock edge | 0.10 | this record's limit (below) |
| Supply pushout and reference spur | 0.10 | closed-loop record with the loop filter |
| Line driver, termination and magnetics | 0.60 | #48 |
| PCS launch, clock distribution and RMII timing | 0.20 | the PCS integration record |
| Margin | 0.10 | — |
| **Sum** | **1.40** | row 13 |

The phase-spacing limit follows from the second row: if the transmit clock's
edges may sit at most 0.10 ns peak-to-peak off their ideal grid, each
adjacent-phase interval may deviate from T/8 by at most 100 ps (two edges at
opposite extremes). That is the limit `sim/vco-tuning` checks at the control
step that brackets 125 MHz, where the loop locks; the largest checked error
over the 45 points of `20261227-165121-de4e222` is 0.096 ps (sf, −40 °C,
3.30 V). The same error at the
other six steps is reported but not checked: at the lowest control voltage
the slow cold corners run at the edge of oscillation and that step's
crossings are not clean (144 to 244 ns at ss, −40 °C, where the period is
300 to 330 ns; 2 to 13 ns at ss, 27 °C; 24 to 235 ps at sf, −40 °C). At every
other step of every point it is below 0.7 ps. A single-ended ring's
spacing error (M3) would be a PVT quantity against this limit; this ring's
schematic error is below 0.1 ps at every operating step.

## Evidence

- `design/clock_multiplier/vco.spice` — the hand-netlisted schematic netlist
  (`vco`, `vco_delay_cell`); sizing is the cell's `.param` line. No xschem
  capture yet.
- `sim/vco-tuning/` — the open-loop bench: one transient per point, a VCTL
  staircase of seven steps from 0.9 V to VDD − 0.2 V, each with a second
  half-window at VDD − 0.1 V (the lowest step in 1.5 µs half-windows, the
  other six in 400 ns), giving the tuning curve, the control voltage and
  margins at 125 MHz, the gain, the phase-spacing error, the supply
  sensitivity and the current at every point. Corners: M45. The design has no
  resistor and no MIM capacitor, so the passive corners of spec §2.1 do not
  apply to it; the loop filter of the closed-loop record will.
- **The M45 record is
  [`sim/vco-tuning/records/20261227-165121-de4e222.md`](../../sim/vco-tuning/records/20261227-165121-de4e222.md)**
  (status pass, 45 of 45 points completed; batch job `klt-sim-26f083489ae8`,
  ngspice 47 on a worker whose PDK stamp and toolchain pins are satisfied).
  It ran the bench above on this design at commit `de4e222`, which does not
  change `vco.spice`, and reports per point:
  - the control voltage that reaches 125 MHz: 1.18 V (ff, −40 °C, 3.63 V) to
    2.10 V (ss, 125 °C, 2.97 V);
  - the low and high control-range margins: at least 11.1 % and 36 % of the
    span (11.1 % at ff, −40 °C, 3.63 V; 36 % at ss, 125 °C, 2.97 V), so every
    point passes the 10 % check;
  - the gain there: 84 to 291 MHz/V;
  - the phase-spacing error at the operating step: at most 0.096 ps against
    the 100 ps limit (M7);
  - the supply sensitivity there: 1.06 to 14.8 MHz/V;
  - the current at 125 MHz: 27 to 206 µA;
  - the start-up check (the first PH0 crossing 20.1 to 31.8 ns after the
    start of the 20 ns supply ramp, within 100 ns at every point) and the
    staircase check (the frequency rises at all six steps of every point).

  It also gives each point's lowest and highest control-step frequency: at
  0.9 V from 3.07 MHz (ss, −40 °C, 2.97 V) to 50.4 MHz (ff, 125 °C, 3.63 V),
  at VDD − 0.2 V from 179 MHz (ss, 125 °C, 2.97 V) to 561 MHz (ff, −40 °C,
  3.63 V). The record supersedes `20261227-163012-4077917`, the first fleet
  run of 2026-12-27 (36 of 45 completed: at the nine slow cold points the
  lowest step ran at 3.1 to 7.1 MHz and three periods did not fit the 400 ns
  window, so that step reported no value), which supersedes
  `20261224-105306-b885f29`, the record of the fleet's capacity refusals of
  2026-12-24 (`batch_no_capacity`: 0 of 45 points simulated; its PDK and
  toolchain lines describe the submitting host, not a simulation). The grid
  was never run on a dispatch worker.
- **Single-point probes of the committed design** (unrecorded local runs of
  2026-12-24, one PVT point each, on this bench before its lowest step's
  windows were lengthened). They sized the design before the fleet admitted
  the grid; the record's rows at the same three points equal them to the
  digits quoted, and the record is the evidence.

  | Point | VCTL at 125 MHz | Margin low / high | Gain (MHz/V) | Supply sensitivity (MHz/V) | Current at 125 MHz | Phase-spacing error | First crossing after the ramp |
  |---|---|---|---|---|---|---|---|
  | tt, 27 °C, 3.3 V | 1.52 V | 28 % / 72 % | 162 | 4.1 | 79 µA | < 1 ps | 22 ns |
  | ff, −40 °C, 3.63 V | 1.18 V | 11 % / 89 % | 291 | 1.1 | 27 µA | < 1 ps | 20 ns |
  | ss, 125 °C, 2.97 V | 2.10 V | 64 % / 36 % | 85 | 10.3 | 162 µA | < 1 ps | 26 ns |

  The fast, cold, high-supply point is the one that sets the tail sizing: at
  2.0 µm its low margin was 9.8 %, at 1.8 µm it is 11 % (11.1 % in the
  record, the lowest of the 45 points). The lowest staircase step oscillates
  at every point (3.07 to 50.4 MHz), so the control range's lower edge is
  inside the oscillator's working region everywhere; at the slow cold corners
  that region starts near 3 MHz (M4).
- Negative controls (`sim/tests/test_vco_tuning.py`, one point each): one
  stage output loaded with 30 fF fails the phase-spacing check; a staircase
  capped at 1.3 V, below the 125 MHz point, fails the control-range margin
  check. The nominal point passes every check of the bench.

## Consequences

- Row 13 is not claimed. The split above is an allocation, and the jitter
  contributors are measured only in the closed-loop and driver records.
- Open for later records: the phase buffers (M3), the charge pump, detector,
  dividers, loop filter and the closed loop (M1, M5, M6), the loop filter's
  MIM capacitor (which brings the M81 passive corners with it), xschem capture
  and `klt netlist` export of the schematic, layout, and mismatch Monte Carlo
  for the phase spacing (M3, M4).
- The oscillator's current at the 125 MHz point is 27 to 206 µA over the 45
  points (the most at ss, 125 °C, 3.30 V), under 0.7 mW, within the 3 mW
  allowance of DR-0001 D11; the cell uses no capacitor, so the multiplier's
  area will be set by the loop filter.
- The lowest control step at the slow cold corners runs at 3 to 7 MHz, below
  what the single-point probes showed (M4). Whether the loop acquires lock
  from there is for the closed-loop record.
- The acceptance criteria of #50 that needed the 45-point record are met by
  `20261227-165121-de4e222`: 125 MHz is reached inside the control range at
  every point with at least 11 % of the span on each side, and the gain,
  phase-spacing error, supply sensitivity and current are reported per point.
- If the CDR record (#47) sets a phase count other than eight, M2 is
  superseded by a new record; the delay cell and the control stage carry over.
