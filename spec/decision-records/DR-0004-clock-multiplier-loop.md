# DR-0004: Clock multiplier — detector, pump, filter, dividers, the closed loop and its jitter

- **Status**: proposed — closed-loop schematic evidence (`sim/clk-mult-lock`,
  `sim/clk-mult-jitter`; records under their `records/`). No spec row is
  claimed; this is interim evidence under spec §2.3.
- **Date**: 2026-12-28
- **Proposed in**: issue #131
- **Related**: [DR-0002](DR-0002-clock-multiplier-oscillator.md) (M1, M4, M5,
  M6, M7); [DR-0001](DR-0001-target-spec.md) D6, D7, D11, D12;
  [`spec/target-spec.md`](../target-spec.md) row 13
- **Supersedes**: nothing. It is the "closed-loop record" DR-0002 left open.

## Context

DR-0002 fixed the oscillator (a four-stage differential ring, eight phases,
controlled by one voltage on the NMOS tails) and the architecture (a
charge-pump loop from 25 MHz to 125 MHz), and left the detector, pump, filter,
dividers and buffers to this record. Row 13's 1.4 ns peak-to-peak transmit
jitter is split by DR-0002 M7 into contributors; 0.30 ns of it is the
oscillator's period jitter inside the loop bandwidth, and the loop this record
closes is what decides whether that allocation holds.

## Decisions

| # | Decision | Rows |
|---|---|---|
| L1 | Phase-frequency detector from two resettable flip-flops and a reset NAND; a 3.125 µA charge pump mirrored from the 50 µA unit; a passive filter at the control node, 6.8 pF in parallel with 25 kΩ in series with 68 pF | 13 |
| L2 | Reference ÷2 and feedback ÷5 as transmission-gate flip-flops in 3.3 V CMOS; eight differential-to-CMOS phase buffers | 13, 20 |
| L3 | Loop crossover 358 kHz and damping 0.99 at the nominal oscillator gain; 204 kHz / 0.71 at the slow extreme and 581 kHz / 1.33 at the fast one, inside DR-0002 M6 (linear model) | 13 |
| L4 | "Locked" means every pump pulse under 3.5 ns throughout the scoring window with no cycle slip inside it, with the mean clock period within 500 ppm of 8 ns and every comparison phase error within 2 ns | — |
| L5 | The multiplier's part of row 13 is measured by injecting the delay cell's output-referred thermal noise on the eight phase nodes and scoring 2047 periods of the 125 MHz clock against the fitted timing grid, frequency offset reported separately | 13 |

### L1 — Detector, pump and filter

The detector is the conventional tri-state phase-frequency detector: two
master-slave flip-flops set by the divided reference and the divided
oscillator, cleared when both outputs are high or while `RST_N` is low. The
pump has a mirror device at the supply side of each switch so it stays in
saturation over the whole control range (which confirms DR-0002 M4's
assumption about the top of the range). At 3.125 µA it is a 1:16 copy of the
bias generator's 50 µA unit, the bias entry being one NMOS diode on `IREF`.

The pump drives the control node itself. That node carries C2 to ground and,
in parallel, the series branch of R and C1, so that
`Z = (R + 1/sC1) || 1/sC2`; a test checks the drawn filter's AC response at
the control node against the modelled one. A tri-state detector turns the pump
on for 1/2π of a comparison cycle per radian of phase error, so its average
gain is `I_cp / 2π` A/rad against the oscillator's `2π K_vco` rad/s/V, and
with N = 5 the second-order model gives
`ω_n = sqrt(I_cp K_vco / (N (C1 + C2)))` (K_vco in Hz/V) and
`ζ = ω_n R C1 / 2`. A natural frequency of 185 kHz at the nominal gain
(162 MHz/V) and ζ = 1 ask for R = 2ζ / (ω_n C1) = 25 kΩ with C1 = 68 pF, and
C2 = C1/10 keeps the pole a decade above the zero. That places the crossover at
358 kHz at the nominal gain and, since the gain varies 3.5× over the record, at
204 kHz (ζ 0.71) at the slow extreme (ss, 125 °C, 3.63 V) and 581 kHz (ζ 1.33)
at the fast one (ff, −40 °C, 3.63 V): inside the 200 kHz to 1 MHz of DR-0002
M6 in the linear model, with little margin at the slow end; no closed-loop run
of this sizing has confirmed it yet. The capacitor plates as drawn are about
0.0374 mm² of MIM before spacing (`cap_mim_2f0_m3m4_noshield`), 31 % of
DR-0001 D11's 0.12 mm²; the resistor is 8.3 squares of `ppolyf_u_3k`.

The filter brings the first resistor and MIM capacitor into the block, so the
loop corners include `res_ff`, `res_ss`, `mimcap_ff` and `mimcap_ss` (spec
§2.1); the bench measures R, C1 and C2 on copies inside every deck.

The acquisition is slew-limited while the detector slips cycles. The lock time
of this sizing has not been measured (the first fleet run used a 0.5 µA pump
with the filter miswired, and its figures do not carry over). Nothing in the
spec bounds the multiplier's lock time.

### L2 — Dividers and buffers

The reference divider (÷2) and the feedback divider (a ÷5 counting 000, 001,
010, 011, 100) are built from a transmission-gate master-slave flip-flop with
an asynchronous clear, in 3.3 V CMOS. Eight identical differential-to-CMOS
buffers, one per phase, take the ring's outputs to the rails for the CDR and
the PCS and keep the ring's loading symmetric. They load the ring: at the
record's control voltage the buffered ring runs 24 % slower than the bare one
(95 MHz against 125 MHz at tt, 1.52 V), so the loop locks about 0.2 V higher
than DR-0002 M4's control voltage and the gain at the lock point is a little
lower; the lock record measures both (`kvco`, `vctl_avg`). The control range
still holds: the lock point moves away from the floor and the ceiling margin
stays above a quarter of the span at the slow corner.

### L3 — Bandwidth and damping

Stated above and recorded per point from the as-measured pump current,
oscillator gain and filter values (`f_c`, `ζ` columns of the lock record),
with the loop's own response to a 1.5 ns reference step (overshoot and 5 %
settling) as the cross-check. The R = 0 control (the filter resistor shorted)
removes the zero: a double integrator with no damping, crossover 185 kHz and
ζ = 0; no lock record shows yet what it does. The control counts only if it
returns a valid measurement that fails a lock criterion.

### L4 — The lock criterion

A pump pulse is the phase error plus the detector's reset delay (0.27 ns
measured on the cells). The bench discriminates on pulse width: a pulse still
high 3.5 ns after it began is a wide pulse. The loop is locked when no wide
pulse is present anywhere in the scoring window (one that stays asserted counts
too), the mean clock period over 256 cycles is within 500 ppm of 8 ns, every
comparison phase error over 64 cycles is within 2 ns (a quarter of the 125 MHz
unit interval) and no cycle slips inside the window. Phase error pairs the
reference and feedback edges counted from the start of the window, so a slip
during startup is not read as static error. All 50 % crossings use half of the
point's supply. The loop is started with both filter nodes clamped just under
the lock point and released at 50 ns; the corner set is tt, both gain extremes
and ss / −40 °C / 2.97 V (the point whose oscillator starts at 3 MHz), each
with an R = 0 twin, plus the four passive corners at tt.

### L5 — The jitter method

Row 13 is defined at the MDI on the transmit waveform; applied to the 125 MHz
clock it is the peak-to-peak residual of the 50 % crossings against the fitted
timing grid (phase and period both fitted) over 2047 periods; the offset of the
fitted period from 8 ns is reported separately. The jitter bench injects noise where the
oscillator's own noise is: one `trnoise` current source per phase node, each
carrying the delay cell's output-referred noise current at its locked
operating point, from a `.noise` run with a 1 A AC probe across the cell's
differential output (the lock record's `s_in` columns; tt 3.9e-24, ff / −40 °C
6.3e-24, ss / 125 °C 2.6e-24, ss / −40 °C 3.7e-24 A²/Hz at 10 MHz). The
amplitude is `sqrt(S1 / (2 NT))` for a 100 ps sample interval (the
one-sided density of ngspice's `trnoise`). Only the white part is injected;
the cells' flicker (3.5× the white density at 1 MHz) is not, and inside the
loop bandwidth the loop suppresses slow noise anyway, so the figure is the
thermal contribution. The number is the multiplier's contribution only, not a
row 13 result at the MDI, which also carries the driver, the PCS and the
reference. Its method error is checked two ways in the same grid: the same
deck with the sources at zero amplitude (the numerical floor) and with the
maximum timestep halved at tt; the free-running oscillator with the same
sources at tt shows what the loop suppresses.

## Evidence

The fleet records dated 2026-12-28 at `41588ec` describe the netlist and benches
before review corrections (filter wiring, pump current, several measurements;
see `sim/clk-mult-lock/records/20261228-042000-5e8ded8.md`). No closed-loop
result exists yet for the design as described here.

- `design/clock_multiplier/pll.spice` — the hand-netlisted loop blocks:
  logic cells, `pll_pfd`, `pll_cp`, `pll_bias`, `pll_lf`, `pll_div2`,
  `pll_div5`, `pll_phbuf` and the top `clock_multiplier` (ports `ref iref
  rst_n vdd vss vctl cpi ph0..7 clk0..7`). `vco.spice` is DR-0002's.
- `sim/clk-mult/` — `gen_tb.py` (both benches from one definition),
  `loopmath.py` (the linear loop maths), `campaign.py` (stage, submit, attach,
  collect on the batch fleet). `sim/tests/test_clk_mult.py`.
- `sim/clk-mult-lock/records/` — lock, phase error, ripple, pump currents,
  the step response, the gain at lock, the filter as modelled and the noise
  density, at the eight points and the R = 0 twins.
- `sim/clk-mult-jitter/records/` — the jitter over 2047 periods at the four
  MOS points, one realization each, with the floor and timestep controls
  and the free-running context.

## Consequences

- Row 13 is not claimed. The jitter figure is the multiplier's part on the
  schematic netlist with thermal noise only.
- The multiplier should be held in reset until the reference is stable; its
  lock time is to be measured, and a fast-lock path is a follow-up if the system
  needs a shorter one.
- The phase buffers load the ring by about a quarter of its frequency; the
  gain and control voltage at lock are those of the buffered ring and the
  DR-0002 M4 numbers describe the bare one.
- Open: layout, mismatch Monte Carlo for the phase spacing and the pump,
  xschem capture and `klt netlist` export, flicker noise, and the jitter the
  driver, the PCS and the reference clock add.
