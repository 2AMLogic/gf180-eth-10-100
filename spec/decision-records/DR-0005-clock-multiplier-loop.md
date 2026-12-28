# DR-0005: Clock multiplier — detector, pump, filter, dividers, the closed loop and its jitter

- **Status**: proposed — closed-loop schematic measurements pending on #131.
- **Date**: 2026-12-28
- **Proposed in**: issue #131. Numbered DR-0004 while proposed; renumbered
  because `main` took that number first. Run records written before then cite
  it as DR-0004 and are left as written.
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
| L5 | The multiplier's part of row 13 is measured by injecting each delay cell's output-referred thermal noise across its differential port and scoring 2047 periods of the 125 MHz clock against the fitted timing grid, frequency offset reported separately | 13 |

### L1 — Detector, pump and filter

The detector is the conventional tri-state phase-frequency detector: two
master-slave flip-flops set by the divided reference and the divided
oscillator, cleared when both outputs are high or while `RST_N` is low. The
pump is sized for a 1:16 copy (3.125 µA) of the 50 µA bias unit. The source
mirror connects to VDD through its source terminal. The sink mirror has a
switch between its source and VSS. DR-0002 M4 headroom remains open. At
TT, 3.30 V supply and 3.10 V control, the held-on source mirror has
|VDS| ≈ 0.194 V against |VDSAT| ≈ 0.218 V, outside saturation. The
measured source and sink plateaus near 1.70 V control are about 2.94 µA and
3.45 µA respectively. The full control range across corners is unverified.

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
of this sizing has not been measured, and the lock bench does not measure it:
it records the end of the last wide pump pulse as a diagnostic, but pulses
narrow under 3.5 ns before the phase error meets L4's 2 ns. Measuring it needs
a sustained interval that satisfies L4 and is deferred. (The first fleet run
used a 0.5 µA pump with the filter miswired, and its figures do not carry
over.) Nothing in the spec bounds the multiplier's lock time.

### L2 — Dividers and buffers

The reference divider (÷2) and the feedback divider (a ÷5 counting 000, 001,
010, 011, 100) are built from a transmission-gate master-slave flip-flop with
an asynchronous clear, in 3.3 V CMOS. Eight identical differential-to-CMOS
buffers, one per phase, take the ring's outputs to the rails for the CDR and
the PCS and keep the ring's loading symmetric. They load the ring: at the
record's control voltage the buffered ring runs 24 % slower than the bare one
(95 MHz against 125 MHz at tt, 1.52 V), putting the estimated TT lock point about 0.2 V higher
than the bare-ring value. The lock bench measures the buffered gain and control
voltage (`kvco`, `vctl_avg`). The available control margin across corners
awaits those measurements and the M4 headroom check.

### L3 — Bandwidth and damping

The sizing estimates above use the drawn 3.125 µA. For each lock unit, the
bench measures the pre-step mean VCTL and NMOS/PMOS gate biases, then applies
them in a DC operating-point analysis to two isolated copies of the pump.
One sources continuously and the other sinks continuously. The report
evaluates crossover and ζ for each measured current with the point's measured
oscillator gain, R, C1 and C2. The 1.5 ns reference step checks the predicted
response. The bench pairs the divider edges in each of the first 128
comparison slots after the step (5.12 µs). It measures settling and overshoot
only with a fully paired response and pre-step baseline. Settling begins with
the first trailing sample in the 5% band (±75 ps about the pre-step phase
mean). If the final sample lies outside the band, the settling time is
censored at the end of the window.

Shorting the filter resistor removes the zero. The linear model predicts a
double integrator with ζ = 0 and a crossover of 185 kHz. The R = 0 twin
counts as evidence when it fails pre-step L4, shows sustained loss of lock, or
rings. The retention check uses the final 64 slots before hold-off. It detects
loss when no slot contains a uniquely paired comparison within 2 ns, when CLK0
supplies fewer than two edges, or when every observed CLK0 period lies on the
same side outside the 500 ppm band. Ringing requires at least two reversals
between opposite sides of the 5% band on the fully paired response. A monotonic return can produce a wide pulse immediately after the
commanded step. That pulse alone earns no control credit.

### L4 — The lock criterion

A pump pulse is the phase error plus the detector's reset delay (0.27 ns
measured on the cells). The bench discriminates on pulse width: a pulse still
high 3.5 ns after it began is a wide pulse. The lock bench scores the final 64
comparison slots before the reference step. The discriminator must stay low
throughout this interval. Each 40 ns slot must contain one REF-DIV and one
feedback rising edge, and their absolute separation must be within 2 ns (a
quarter of the 125 MHz unit interval). A slot with a missing or extra edge
fails the slip check. Every 256-period CLK0 mean bounded by crossings in this
interval must be within 500 ppm of 8 ns. The bench reports the mean with the
largest absolute error and preserves the sign of the error. If the interval
contains only 1 to 255 complete periods, it reports their mean and fails the
lock check.

The same 64 slots bound the VCTL ripple and mean, the cell and pump bias
averages, and the average supply current. Each reported UP or DN width uses
the last pulse with both edges inside that interval. In every complete CLK0
cycle there, the spacing check compares all eight adjacent buffered-phase
intervals with one eighth of that cycle's period and reports the worst error.
The pre-step L4 flag identifies which of these readings characterize lock.

The post-step wide-pulse and slip checks score the step response separately.
The last-wide-pulse timestamp is −1 in the raw measurements if the
discriminator never falls after reset. All 50 % crossings use half of the
point's supply. The acquisition bench releases both filter nodes at 50 ns.
It exercises near-lock starts at TT, the gain extremes, ss / −40 °C / 2.97 V
and the four passive corners at TT. A separate slow-cold unit starts at
0.9 V on both nodes, the bias where the bare oscillator ran at about 3 MHz.
Every start has an R = 0 twin.

For jitter, the first and last of the 2048 measured CLK0 edges bound all
four L4 checks. The mean period uses their actual elapsed time. Each rising
edge of either divider in this interval needs exactly one partner within
half a comparison period, with absolute time difference at most 2 ns.
The pairing includes potential partners just outside the endpoints. The bench
exports the number of captured CLK0 crossings. An incomplete capture fails the
window check, including for the free-running control, and yields no jitter fit.
The lock and jitter decks use `-1e30` for an unavailable conditional scalar in
ngspice's numeric export. The campaign omits those values from measurements
and reports incomplete windows alongside the electrical checks.

### L5 — The jitter method

Row 13 is defined at the MDI on the transmit waveform; applied to the 125 MHz
clock it is the peak-to-peak residual of the 50 % crossings against the fitted
timing grid (phase and period both fitted) over 2047 periods; the offset of the
fitted period from 8 ns is reported separately. Each of the four delay cells has one independent
Gaussian current source across its complementary outputs (PH0–PH4 through
PH3–PH7). This is the same two-terminal port as the 1 A AC probe used in
`.noise`. For differential transimpedance Z, injecting the input-referred
current density Sᵢ produces a differential voltage density |Z|² Sᵢ.
The initial 10 MHz current-density estimates at TT, fast-cold, slow-hot and
slow-cold are 3.9, 6.3, 2.6 and 3.7 × 10⁻²⁴ A²/Hz. The lock deck measures
the density at the observed common-mode and control voltage for comparison.

The source holds an independent normal draw for NT = 100 ps with standard
deviation `sqrt(Sᵢ/(2 NT))`. Its one-sided spectrum is
`Sᵢ sinc²(π f NT)`, where sinc(x) = sin(x)/x. This models the white
component at the calibration frequency. Flicker noise and jitter from the
driver, PCS and reference are outside this measurement. The TT nominal and
25 ps maximum-timestep units use the same recorded ngspice seed, sampling
interval and source order. A zero-current unit measures the numerical floor.
The free-running TT unit holds the detector in reset and keeps both filter
nodes clamped at the start bias. It extracts the same 2,048 CLK0 crossings
with a longer capture sized for rates down to 100 MHz. The control runs at
about 115 MHz at that bias and supplies context for the locked-loop result.

## Evidence

The fleet records dated 2026-12-28 at `41588ec` describe the netlist and benches
before review corrections (filter wiring, pump current, several measurements;
see `sim/clk-mult-lock/records/20261228-042000-5e8ded8.md`). No closed-loop
result exists yet for the design as described here.

- `design/clock_multiplier/pll.spice` — the hand-netlisted loop blocks:
  logic cells, `pll_pfd`, `pll_cp`, `pll_bias`, `pll_lf`, `pll_div2`,
  `pll_div5`, `pll_phbuf` and the top `clock_multiplier` (ports `ref iref
  rst_n vdd vss vctl vz ph0..7 clk0..7`). `vco.spice` is DR-0002's.
- `sim/clk-mult/` — `gen_tb.py` (both benches from one definition),
  `loopmath.py` (the linear loop maths), `campaign.py` (stage, submit, attach,
  collect on the batch fleet). `sim/tests/test_clk_mult.py`.
- `sim/clk-mult-lock/records/` — lock, phase error, ripple, pump currents,
  the step response, the gain at lock, the filter as modelled and the noise
  density. The staged campaign includes eight near-lock starts, the slow-cold
  floor start and their R = 0 twins.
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
