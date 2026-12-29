# DR-0005: Clock multiplier — detector, pump, filter, dividers, the closed loop and its jitter

- **Status**: proposed — closed-loop schematic measurements of the corrected
  pump recorded on #131 (2026-12-28): the loop locks at every measured point
  and the M4 upper control limit holds. Missed: M6's 200 kHz floor in the model
  at two points. The full M7 jitter allocation is **not shown**: the
  differential-port noise the bench injects stays under it at the four MOS
  points, and the tail transistor's share is unbounded (#167, 2026-12-29; L5).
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
| L3 | Loop crossover 358 kHz and damping 0.99 at the nominal oscillator gain; 204 kHz / 0.71 at the slow extreme and 581 kHz / 1.33 at the fast one, inside DR-0002 M6 (linear model, sizing values; the measured values under L3 are lower) | 13 |
| L4 | "Locked" means every pump pulse under 3.5 ns throughout the scoring window with no cycle slip inside it, with the mean clock period within 500 ppm of 8 ns and every comparison phase error within 2 ns | — |
| L5 | The multiplier's part of row 13 is measured by injecting each delay cell's output-referred thermal noise and, separately, its flicker noise across its differential port and scoring 2047 periods of the 125 MHz clock against the fitted timing grid, frequency offset reported separately | 13 |

### L1 — Detector, pump and filter

The detector is the conventional tri-state phase-frequency detector: two
master-slave flip-flops set by the divided reference and the divided
oscillator, cleared when both outputs are high or while `RST_N` is low. The
pump is a current-steering pair on each side of a 1:16 copy (3.125 µA) of the
50 µA bias unit: UP turns the source pair from a dummy node `dm` to the control
node, DN the sink pair. `dm` is held at the control voltage by a unity-gain
follower (two five-transistor amplifiers in parallel, NMOS and PMOS input, for
range) with a 2 pF MIM capacitor on it, so neither pair's common source moves
when its current changes sides. The follower is part of `pll_cp`.

Two earlier pumps failed, and are why the follower is there:

- A source switch in the mirror's drain path (lock record
  [`20261228-144205-cf6f1d0`](../../sim/clk-mult-lock/records/20261228-144205-cf6f1d0.md),
  headroom record
  [`20261228-141450-cf6f1d0`](../../sim/clk-mult-lock/records/20261228-141450-cf6f1d0-headroom.md))
  left the divided feedback 6.4 to 9.4 ns off at every start. That headroom
  record's deck left the copies' supply floating, so its reading that the
  source half sinks 45 to 52 µA at the limit is an artefact of the bench
  ([correction](../../sim/clk-mult-lock/records/20261228-205838-5aff81f-headroom-correction.md)).
- Current steering with a separate dummy load per half (commit `26a3ad9`,
  headroom record
  [`20261228-175236-26a3ad9`](../../sim/clk-mult-lock/records/20261228-175236-26a3ad9-headroom.md))
  did not lock in a local single-corner probe (not a record), about 17 ns
  off. An open-loop probe of that pump with 2 µm switches showed why: the sink
  mirror delivers about 0.5 µA more than the source mirror, the dummy nodes
  sit at ground, and each pulse charges the pairs' common sources from the
  filter, about 60 fC per comparison. With the follower the same probe reads
  charge linear in the phase offset at about 3 fC/ns, crossing zero within
  0.4 ns at all but ss / 125 °C / VDD − 0.2 V (about 1.5 ns). These probes
  are design aids, not evidence.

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
M6 in the linear model, with little margin at the slow end. The closed-loop
run of this sizing is below. The capacitor plates as drawn are about
0.0374 mm² of MIM before spacing (`cap_mim_2f0_m3m4_noshield`), 31 % of
DR-0001 D11's 0.12 mm²; the resistor is 8.3 squares of `ppolyf_u_3k`.

The filter brings the first resistor and MIM capacitor into the block, so the
loop corners include `res_ff`, `res_ss`, `mimcap_ff` and `mimcap_ss` (spec
§2.1); the bench measures R, C1 and C2 on copies inside every deck.

**Headroom.** In the headroom record
[`20261228-194603-671acc1`](../../sim/clk-mult-lock/records/20261228-194603-671acc1-headroom.md)
(held-on copies, DC, at the four MOS points) **the DR-0002 M4 upper control
limit holds at all four**: at VDD − 0.2 V the source mirror is in saturation
(|VDS| / |VDSAT| 1.45 tt, 1.66 ff, 1.22 ss / 125 °C, 1.65 ss / −40 °C) and
both halves deliver within 10 % of their 1.5 V current. The source half gives
2.86 to 3.45 µA and the sink half 3.39 to 3.93 µA from 0.9 V to the limit. The
idle follower holds `dm` within 15 mV of the control voltage.

**Lock.** The acquisition is slew-limited while the detector slips cycles.
In the lock record
[`20261228-195347-671acc1`](../../sim/clk-mult-lock/records/20261228-195347-671acc1.md)
**all eight near-lock starts meet L4**:

| point | lock time (µs) | mean phase error (ns) | largest (ns) | VCTL (V) | ripple (mV) |
|---|---|---|---|---|---|
| tt | 6.9 | 0.055 | 0.068 | 1.776 | 0.3 |
| ff / −40 °C / 3.63 V | 5.5 | −0.001 | 0.196 | 1.335 | 1.2 |
| ss / 125 °C / 3.63 V | 6.7 | −0.115 | 0.257 | 2.442 | 1.3 |
| ss / −40 °C / 2.97 V | 8.1 | −0.119 | 0.132 | 1.867 | 0.4 |
| res_ff, res_ss, mimcap_ff, mimcap_ss (tt) | 6.6 to 10.1 | 0.03 to 0.08 | at most 0.09 | 1.776 | 0.3 to 0.4 |

The R = 0 twin of every unit fails L4 on the same bench. Nothing in the spec
bounds the lock time.

**The 0.9 V start** at ss / −40 °C / 2.97 V reaches L4 40.7 µs after reset,
but that record's bench stepped the reference at 42 µs, which left 1.3 µs of
the 5 µs hold: **recorded as a miss** there. The step was moved to 52 µs and
the group run again (see below); the criterion is unchanged.

With the 52 µs step, record
[`20261228-203044-284724b`](../../sim/clk-mult-lock/records/20261228-203044-284724b.md)
passes as a whole: every near-lock start and the 0.9 V start meet L4 (the
latter after 40.7 µs, held 11.3 µs, mean phase error −0.12 ns, VCTL 1.867 V,
ripple 0.3 mV) and every R = 0 twin fails on the same bench and criterion. The
near-lock figures in the table above are unchanged in it. The netlist is the
same in both records.

### L2 — Dividers and buffers

The reference divider (÷2) and the feedback divider (a ÷5 counting 000, 001,
010, 011, 100) are built from a transmission-gate master-slave flip-flop with
an asynchronous clear, in 3.3 V CMOS. Eight identical differential-to-CMOS
buffers, one per phase, take the ring's outputs to the rails for the CDR and
the PCS and keep the ring's loading symmetric. They load the ring: at the
record's control voltage the buffered ring runs 24 % slower than the bare one
(95 MHz against 125 MHz at tt, 1.52 V), putting the estimated TT lock point
about 0.2 V higher than the bare-ring value. The lock bench measures the
buffered gain and control voltage (`kvco`, `vctl_avg`). In lock record
`20261228-203044-284724b` the control voltage is 1.776 V at tt, 1.335 V at
ff / −40 °C / 3.63 V, 2.442 V at ss / 125 °C / 3.63 V and 1.867 V at ss /
−40 °C / 2.97 V. By DR-0002 M4's reckoning, the span from 0.9 V to VDD − 0.2 V,
those leave 60 %, 83 %, 39 % and 48 % of the span above them and 40 %, 17 %,
61 % and 52 % below, every margin over M4's 10 %. The buffered gain is 99.9,
206.7, 76.7 and 117.7 MHz/V at those points, 30 to 40 % under the bare ring's
except at ss / 125 °C (8 % under).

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

**Measured.** Lock record `20261228-203044-284724b` gives, at each locked
point, the pump plateaus, the buffered gain, and R, C1 and C2 measured on
copies in the deck. The linear model on those values (lower figure with the
source current, upper with the sink current) gives:

| point | Kvco (MHz/V) | R (kΩ) / C1 / C2 (pF) | crossover (kHz) | ζ | step overshoot (ns) | 5 % settling (µs) |
|---|---|---|---|---|---|---|
| tt | 99.9 | 24.9 / 67.9 / 6.83 | 236 to 268 | 0.77 to 0.83 | 0.11 | 2.8 |
| fast gain, ff / −40 °C / 3.63 V | 206.7 | 21.1 / 61.0 / 6.14 | 432 to 477 | 0.94 to 1.00 | 0.48 | not settled in 5.12 µs |
| slow gain, ss / 125 °C / 3.63 V | 76.7 | 27.2 / 74.7 / 7.52 | 187 to 213 | 0.75 to 0.81 | 0.27 | not settled in 5.12 µs |
| ss / −40 °C / 2.97 V | 117.7 | 35.2 / 74.6 / 7.50 | 340 to 399 | 1.25 to 1.38 | 0.42 | 2.6 |
| res_ff (tt) | 99.3 | 18.7 / 67.9 / 6.83 | 197 to 221 | 0.58 to 0.62 | 0.10 | 4.4 |

The crossover is lower than the sizing estimate because the buffered gain is
lower. **At the slow gain extreme the source-current figure, 187 kHz, is under
DR-0002 M6's 200 kHz floor** (sink-current figure 213 kHz), and so is res_ff's
(197 kHz): a miss of M6 in the model on measured values. The fast extreme is
inside M6. The step response shows no unit ringing, which is consistent with
these damping values; no crossover or damping was fitted to it, and the ±75 ps
settling band is below the comparison-to-comparison scatter at some points
(largest pre-step error up to 0.26 ns), so "not settled" there does not
establish a slow loop.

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
high 3.5 ns after it began is a wide pulse (each pulse charges a capacitor to a
threshold; the ideal delay lines used before are gone, and no transient of the
fleet campaigns since stopped in the simulator). **Lock time.** The lock time is
the time from the reset release to the start of the final interval before the
reference step in which every comparison slot pairs one REF-DIV and one
feedback edge within 2 ns with no slip, every complete 256-period CLK0 mean
bounded by crossings in the interval lies within 500 ppm and no pump pulse is
wide; a discriminator still high at the step leaves no lock. The loop counts
as locked when that interval is at least 5 µs long (`lock_hold`); the near-
lock benches step at 20 µs and the 0.9 V starts at 52 µs. The lock bench scores the final 64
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
When a transient stops after the step, the readings taken before it are kept
and marked so; nothing after it is read.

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
A noise bench (the lock bench up to its reference step, then `.noise`)
measures the density at each point's locked common-mode and control voltage and
splits it: flicker is the sum of the seven cell MOSFETs' `.1overf` powers,
thermal the total less that. In noise record
[`20261229-040455-610656c-noise`](../../sim/clk-mult-lock/records/20261229-040455-610656c-noise.md):

| point | total at 10 MHz (A²/Hz) | thermal (A²/Hz) | flicker at 1 MHz (A²/Hz) | flicker share at 10 MHz |
|---|---|---|---|---|
| tt | 3.67e-24 | 2.58e-24 | 9.94e-24 | 29.8 % |
| ff / −40 °C / 3.63 V | 2.78e-24 | 1.98e-24 | 7.23e-24 | 28.7 % |
| ss / 125 °C / 3.63 V | 4.47e-24 | 3.19e-24 | 1.16e-23 | 28.7 % |
| ss / −40 °C / 2.97 V | 3.90e-24 | 2.45e-24 | 1.32e-23 | 37.3 % |

The split needs no fit. The per-device sum matches the reported total to
6e-16, the thermal part is the same at 1, 10 and 100 MHz to four digits, and
the flicker part follows `f^-0.957` to 0.33 % at 10 MHz.

**Injection.** The thermal source holds an independent normal draw for
NT = 100 ps with standard deviation `sqrt(S_th/(2 NT))`; its one-sided
spectrum is `S_th sinc²(π f NT)`, where sinc(x) = sin(x)/x. Flicker is added
as separate sources: per port, one seeded white current per decade through a
one-pole low-pass (corners 10 kHz to 1 GHz), whose sum follows the measured
power law within 10 % over 30 kHz to 300 MHz (ripple of the one-per-decade
spacing). The check record
[`20261229-040524-21a9cce-injection`](../../sim/clk-mult-jitter/records/20261229-040524-21a9cce-injection.md)
compares the spectrum of the deck's own source lines with the requested one:
measured over requested is 0.97 to 1.07 near 0.9, 10 and 98 MHz at all four
points.

**What the method leaves out.** The density is that of one cell at a balanced
DC bias, not over the switching cycle, so upconversion through the periodic
waveform is represented only as far as a current at the output port produces
it. The differential port rejects the tail transistor's noise, thermal and
flicker, which modulates the delay as control-voltage noise does; it is not
injected. A local single-point estimate at TT (not a record) puts its effect at
a few ps rms after the loop. No record bounds its contribution to the
closed-loop peak-to-peak residual, and M7 allots the 0.30 ns to the whole
oscillator, tail devices included, so the allocation is **not shown**. The
figures below are the differential-port part only. The densities are the PDK model's, not checked
against silicon. Jitter from the driver, PCS and reference is outside this
measurement.

The adaptive step, not the maximum timestep, sets the simulator's step count:
a 100 ps and a 200 ps bound give the same count at `reltol` 1e-4, about
75,000 steps per simulated microsecond, which is what outran the first
launch's unit timeout. Both benches therefore run at ngspice's default
`reltol` 1e-3 (about 45,000 steps per microsecond), and the jitter deck's
tighter control is `reltol` 1e-4: the TT nominal unit and the `fine` unit use
the same recorded seed, sampling interval, source order and 50 ps bound. A
zero-current unit (`floor`, at 1e-3) runs the same loop with no noise source
and so holds the bench's noise-off residual, and `floorfine` repeats it at
1e-4. Each of the four MOS points has four independent realizations (seeds
131001 to 131004); the record states the mean peak-to-peak residual with the
two-sided 95 % Student-t interval of that mean over the realizations, and
lists the per-realization values, because the peak-to-peak residual of one
2047-period window is itself a random variable. The fast-cold point has
16 realizations (seeds 131001 to 131016), because four left its interval
straddling the allocation. The thermal amplitude at each point is the noise
record's thermal density over twice the sample interval.
The ss decks run at 1e-4: at 1e-3 the six of the first launch stopped 8 to
11 µs into the pull-in with a timestep too small at the pump output node
([launch record](../../sim/clk-mult-jitter/records/20261228-142714-cf6f1d0-launch.md)).
The free-running TT unit holds the detector in reset and keeps both filter
nodes clamped at the start bias. It extracts the same 2,048 CLK0 crossings
with a longer capture sized for rates down to 100 MHz. The control runs at
about 115 MHz at that bias and supplies context for the locked-loop result.
The window opens at 12 µs.

**Measured.** The jitter record
[`20261229-045632-21a9cce`](../../sim/clk-mult-jitter/records/20261229-045632-21a9cce.md)
returned all 32 units; every closed-loop one is in lock over its 2047-period
window. Schematic, multiplier-only evidence:

| point | realizations | mean p-p (ps) | 95 % interval (ps) | share of row 13's 1.4 ns | differential-port part against 0.30 ns |
|---|---|---|---|---|---|
| tt | 4 | 142.8 | ± 26.2 | 10 % | inside (upper bound 169) |
| ff / −40 °C / 3.63 V | 16 | 233.2 | ± 14.7 | 17 % | inside (upper bound 248; largest realization 277.8) |
| ss / 125 °C / 3.63 V | 4 | 136.6 | ± 15.9 | 10 % | inside (upper bound 153) |
| ss / −40 °C / 2.97 V | 4 | 151.8 | ± 35.5 | 11 % | inside (upper bound 187) |

**Method error, at TT.** The noise-off floor is 42.6 ps peak-to-peak at
`reltol` 1e-3 (the nominal units) and 14.4 ps at 1e-4. The nominal
realization reads 134.6 ps at 1e-3 and 137.7 ps at 1e-4 (`fine`). The floor
was not measured at the other points. The free-running oscillator reads
320.8 ps at its start bias, where it runs near 115 MHz.

**Against the earlier records.** Record
[`20261228-205751-c2b27dd`](../../sim/clk-mult-jitter/records/20261228-205751-c2b27dd.md)
injected the total 10 MHz density, flicker included, as white noise, and read
203.5 ± 46.1, 273.9 ± 53.3, 153.3 ± 26.0 and 157.0 ± 27.9 ps in the same
order. The new means are lower at every point; white noise at the thermal
density is about 30 % less power above the flicker corner, and four
realizations leave the point-by-point differences poorly resolved. Flicker's
own share of the new figures was not isolated. The record before that,
[`20261228-200850-671acc1`](../../sim/clk-mult-jitter/records/20261228-200850-671acc1.md),
used a standalone probe's densities.

## Evidence

Records of the current design (follower pump), all from the batch fleet:

- `sim/clk-mult-lock/records/20261228-194603-671acc1-headroom` — pump halves
  and follower from 0.9 V to VDD − 0.2 V at the four MOS points (L1).
- `sim/clk-mult-lock/records/20261228-195347-671acc1` — lock at the four MOS
  and four passive points with R = 0 twins, and the 0.9 V start with the 42 µs
  step (L1, L3).
- `sim/clk-mult-lock/records/20261228-203044-284724b` — the same group with
  the 0.9 V start's step at 52 µs: the lock record of this design (L1, L3).
- `sim/clk-mult-lock/records/20261229-040455-610656c-noise` — thermal and flicker densities at the
  four MOS lock points (L5).
- `sim/clk-mult-jitter/records/20261229-040524-21a9cce-injection` — injected spectrum against the requested
  one (L5).
- `sim/clk-mult-jitter/records/20261229-045632-21a9cce` — all 32 jitter units with thermal and
  flicker noise injected separately: the jitter record of this design (L5).
- `sim/clk-mult-jitter/records/20261228-205751-c2b27dd` — 20 jitter units with
  the total 10 MHz density as white noise; superseded for the figures, kept
  (L5).
- `sim/clk-mult-jitter/records/20261228-200850-671acc1` — all 20 jitter units,
  with the noise densities of the standalone probe; superseded for the figures,
  kept (L5).

Records of earlier designs, not evidence for this one: the `41588ec` launches
(see `sim/clk-mult-lock/records/20261228-042000-5e8ded8.md`), the `cf6f1d0`
lock, headroom and jitter records and the `26a3ad9` headroom record.

- `design/clock_multiplier/pll.spice` — the hand-netlisted loop blocks:
  logic cells, `pll_pfd`, `pll_cp`, `pll_follow`, `pll_bias`, `pll_lf`,
  `pll_div2`, `pll_div5`, `pll_phbuf` and the top `clock_multiplier` (ports
  `ref iref rst_n vdd vss vctl vz ph0..7 clk0..7`). `vco.spice` is DR-0002's.
- `sim/clk-mult/` — `gen_tb.py` (both benches from one definition, the step
  time per unit), `loopmath.py` (the linear loop maths), `campaign.py` (stage,
  submit, attach and collect on the batch fleet, six or seven decks per job so
  that no job outlasts the fleet's whole-job ceiling), `headroom.py` (the pump
  headroom decks). `sim/tests/test_clk_mult.py`.

## Consequences

- The loop locks on the schematic netlist at every point measured, the 0.9 V
  start included, and the DR-0002 M4 upper control limit holds at the four MOS
  points.
- Row 13 is not claimed. DR-0002 M7's 0.30 ns oscillator allocation is **not
  shown**. The differential-port noise L5 injects passes it at all four MOS
  points (schematic); the tail transistor's noise is not injected and no record
  bounds it.
- **Missed in the linear model: DR-0002 M6's 200 kHz floor**, with the source
  current, at the slow gain extreme (187 kHz) and at res_ff (197 kHz). The
  sink current gives 213 and 221 kHz. The buffered gain is lower than the
  bare-ring gain the filter was sized with; resizing the pump or filter is
  follow-up work.
- The multiplier should be held in reset until the reference is stable; a
  fast-lock path is a follow-up if the system needs a shorter one.
- The phase buffers load the ring by about a quarter of its frequency; the
  control voltage at lock is the buffered ring's and the DR-0002 M4 numbers
  describe the bare one.
- The follower adds two tails of about 10 µA each; the loop's measured supply
  current is 0.8 to 1.6 mA.
- Open: layout, mismatch Monte Carlo for the phase spacing, the pump and the
  follower's offset, xschem capture and `klt netlist` export, the thermal-only
  the tail transistor's
  noise in the jitter bench, and the jitter the driver, the PCS and the reference clock add.
