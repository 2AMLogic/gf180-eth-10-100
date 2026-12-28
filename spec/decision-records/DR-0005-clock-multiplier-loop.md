# DR-0005: Clock multiplier — detector, pump, filter, dividers, the closed loop and its jitter

- **Status**: proposed — closed-loop schematic measurements recorded on #131
  (2026-12-28): the loop misses L4 at every measured point, the M4 upper
  control limit holds at none, and the one jitter point with an interval
  reads above its oscillator allocation; ratification waits on the pump
  correction.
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
mirror connects to VDD through its source terminal, and its switch sits in the
drain path, between the mirror and the control node; the sink mirror has a
switch between its source and VSS. **The DR-0002 M4 upper control limit does
not hold at any lock point.** In the headroom record
[`20261228-141450-cf6f1d0`](../../sim/clk-mult-lock/records/20261228-141450-cf6f1d0-headroom.md)
(held-on copies of both pump halves at the design's own 50 µA bias, DC
operating points on the batch fleet, job `klt-sim-d89ee3ba6b5e`) the source
mirror is in saturation from 0.9 V to 2.1 V at tt, ff and ss / 125 °C, but at
VDD − 0.2 V it is out of saturation at every point: |VDS| / |VDSAT| is 0.87 at
tt, 0.87 at ff, 0.74 at ss / 125 °C and 0.90 at ss / −40 °C, and the source
half then *sinks* 45 to 52 µA instead of sourcing about 3 µA. At ss / −40 °C /
2.97 V it leaves saturation already at 2.1 V (|VDS| 0.040 V against 0.227 V,
−1.3 µA), 0.2 V above that point's lock voltage. At the lock voltages the
delivered plateaus are 2.83 to 3.13 µA from the source and 3.25 to 3.70 µA
into the sink.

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
run of this sizing is below: it does not reach lock. The capacitor plates as drawn are about
0.0374 mm² of MIM before spacing (`cap_mim_2f0_m3m4_noshield`), 31 % of
DR-0001 D11's 0.12 mm²; the resistor is 8.3 squares of `ppolyf_u_3k`.

The filter brings the first resistor and MIM capacitor into the block, so the
loop corners include `res_ff`, `res_ss`, `mimcap_ff` and `mimcap_ss` (spec
§2.1); the bench measures R, C1 and C2 on copies inside every deck.

The acquisition is slew-limited while the detector slips cycles. **The loop
does not lock.** The lock record
[`20261228-144205-cf6f1d0`](../../sim/clk-mult-lock/records/20261228-144205-cf6f1d0.md)
(three fleet jobs, `klt-sim-35e100a1f5e4`, `klt-sim-3ad3964bfa6f` and
`klt-sim-4c9f1f2fb563`, ngspice-47, 18 decks) fails L4 at all eight near-lock
starts: the divided feedback runs 6.4 to 9.4 ns ahead of the divided
reference in every one of the 64 slots before the step, the DN pulse is 6.8 to
9.6 ns wide and the UP pulse is at the detector's reset width (0.19 to
0.37 ns), while the clock frequency is right (within 103 ppm) and the control
voltage steady (ripple 8 to 12 mV). At tt, ff / −40 °C / 3.63 V, ss / 125 °C /
3.63 V and ss / −40 °C / 2.97 V the phase error is −8.1, −9.4, −7.4 and
−6.4 ns and the control voltage 1.775, 1.333, 2.443 and 1.872 V; the four
passive corners at tt read −8.1 ns like tt. No unit sustains L4 for a
microsecond, let alone the 5 µs the bench requires, so no lock time can be
stated. The R = 0 twins never approach lock (frequency 0.9 to 2 % off, phase
excursions of 19 to 20 ns, slips in the baseline): the control shows the
effect of the resistor, on units that did not complete either. The two 0.9 V
starts at ss / −40 °C / 2.97 V stopped in the simulator at 31 to 32 µs, in
the pull-in and before their 42 µs step, and hold no reading.

The steady offset is where the pump's two halves deliver equal charge per
comparison: a 6.8 to 9.6 ns sink pulse against a source pulse at the reset
width. The source half's charge does not follow its pulse width. Its switch
sits between the mirror's drain and the control node, so between UP pulses the
drain node rises to VDD, and each UP pulse pours that node's charge into the
filter before the mirror's own current arrives; the sink half, switched at
its source, has no such step. About 28 fC per UP pulse (what the measured DN
pulses remove) is some 20 fF charged to the 1.5 V between VDD and the control
voltage. That is the likely mechanism, not a measurement: a pump with the
source switch at the mirror's source, or a current-steering pump, is the
correction to test. Every transient also stopped after the step (22 to 33 µs,
timestep too small at a pump node), so the step response, the buffered gain
and the filter capacitances were not read; the readings taken before the step
are kept and the rest are absent. Nothing in the spec bounds the
multiplier's lock time.

### L2 — Dividers and buffers

The reference divider (÷2) and the feedback divider (a ÷5 counting 000, 001,
010, 011, 100) are built from a transmission-gate master-slave flip-flop with
an asynchronous clear, in 3.3 V CMOS. Eight identical differential-to-CMOS
buffers, one per phase, take the ring's outputs to the rails for the CDR and
the PCS and keep the ring's loading symmetric. They load the ring: at the
record's control voltage the buffered ring runs 24 % slower than the bare one
(95 MHz against 125 MHz at tt, 1.52 V), putting the estimated TT lock point
about 0.2 V higher than the bare-ring value. The lock bench measures the
buffered gain and control voltage (`kvco`, `vctl_avg`). In the lock record the
loop settles at the right frequency with the control voltage 0.26 V above the
bare-ring 125 MHz point at tt (1.775 V), 0.15 V at ff / −40 °C / 3.63 V
(1.333 V), 0.41 V at ss / 125 °C / 3.63 V (2.443 V) and 0.23 V at ss / −40 °C
/ 2.97 V (1.872 V). By DR-0002 M4's reckoning, the span from 0.9 V to
VDD − 0.2 V, those leave 60 %, 83 %, 39 % and 48 % of the span above them
(the bare ring: 72 %, 89 %, 55 % and 60 %) and 40 %, 17 %, 61 % and 52 %
below, every margin still over M4's 10 %, the tightest being the low one at
ff / −40 °C / 3.63 V. But M4's upper limit is the pump's headroom, and it
does not hold (L1). The buffered
gain was not read: the transients stopped before the gain windows.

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

**Measured.** The lock record gives the pump plateaus and the filter resistor
at each point. With DR-0002's bare-ring gain and the drawn capacitances they
place the model at 339 to 388 kHz and ζ 0.96 to 1.04 at tt (2.94 / 3.45 µA,
24.9 kΩ), 523 to 601 kHz and ζ 1.12 to 1.22 at the fast extreme ff / −40 °C /
3.63 V (3.13 / 3.70 µA, 21.1 kΩ, 291 MHz/V), 199 to 223 kHz and ζ 0.74 to
0.79 at the slow extreme ss / 125 °C / 3.63 V (2.83 / 3.25 µA, 27.2 kΩ,
84 MHz/V) and 435 to 514 kHz and ζ 1.37 to 1.53 at ss / −40 °C / 2.97 V
(2.93 / 3.64 µA, 35.2 kΩ, 168 MHz/V). The lower figure goes with the source
current and the upper with the sink current, since the two bound the model for
an asymmetric pump. The fast extreme sits inside DR-0002 M6; at the slow
extreme the source current places the model at 199 kHz, 0.6 kHz under M6's
200 kHz floor, where the sizing estimate with the drawn current had 204 kHz
and little margin. All of this is on the bare-ring gain and the drawn
capacitances, because the buffered gain and C1 and C2 lie after the step
where every transient stopped. The step response was not
measured for the same reason, so no measured bandwidth or damping is claimed:
the loop did not lock, and a model of an unlocked loop describes nothing it
does.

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
high 3.5 ns after it began is a wide pulse. **Lock time.** The lock time is
the time from the reset release to the start of the final interval before the
reference step in which every comparison slot pairs one REF-DIV and one
feedback edge within 2 ns with no slip, every complete 256-period CLK0 mean
bounded by crossings in the interval lies within 500 ppm and no pump pulse is
wide; a discriminator still high at the step leaves no lock. The loop counts
as locked when that interval is at least 5 µs long (`lock_hold`); the near-
lock benches step at 20 µs and the 0.9 V starts at 42 µs. In the lock record
no unit holds the interval at all. The lock bench scores the final 64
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
The initial 10 MHz current-density estimates at TT, fast-cold, slow-hot and
slow-cold are 3.9, 6.3, 2.6 and 3.7 × 10⁻²⁴ A²/Hz. The lock deck measures
the density at the observed common-mode and control voltage for comparison.

The source holds an independent normal draw for NT = 100 ps with standard
deviation `sqrt(Sᵢ/(2 NT))`. Its one-sided spectrum is
`Sᵢ sinc²(π f NT)`, where sinc(x) = sin(x)/x. This models the white
component at the calibration frequency. Flicker noise and jitter from the
driver, PCS and reference are outside this measurement.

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
2047-period window is itself a random variable. The noise amplitude at each
point is the lock record's density at 10 MHz over twice the sample interval.
The ss decks run at 1e-4: at 1e-3 the six of the first launch stopped 8 to
11 µs into the pull-in with a timestep too small at the pump output node
([launch record](../../sim/clk-mult-jitter/records/20261228-142714-cf6f1d0-launch.md)).
The free-running TT unit holds the detector in reset and keeps both filter
nodes clamped at the start bias. It extracts the same 2,048 CLK0 crossings
with a longer capture sized for rates down to 100 MHz. The control runs at
about 115 MHz at that bias and supplies context for the locked-loop result.
The window opens at 12 µs.

**Measured.** The jitter record
[`20261228-152622-cf6f1d0`](../../sim/clk-mult-jitter/records/20261228-152622-cf6f1d0.md)
(three fleet jobs, `klt-sim-638c32da796a`, `klt-sim-4ec39cb9b403` and
`klt-sim-b43b73b03a19`, ngspice-47, 20 decks) returned 6 of its 20 units. The
other 14 stopped in the simulator 7.8 to 18.2 µs into the pull-in, timestep
too small at the pump's sense branch, at the reference source's branch or at
the reset source's branch, and hold no reading. Every noise-off deck
returned; the stops are all on noise-on decks, six at `reltol` 1e-3 and eight
at 1e-4 (the TT `fine` unit and seven ss decks, 7.9 to 12.1 µs in), so the
tolerance is not what cures them. At ff / −40 °C / 3.63 V three of four realizations returned, 353.8,
389.3 and 353.4 ps peak-to-peak: mean 365.5 ps, 95 % interval ± 51.2 ps, rms
59.0 ± 13.5 ps. That is **above the DR-0002 M7 0.30 ns allocation**, since
its lower bound is 314 ps, and about a quarter of row 13's 1.4 ns. At ss /
−40 °C / 2.97 V one realization returned, 214.3 ps peak-to-peak, inside the
allocation and without an interval. At TT and at ss / 125 °C / 3.63 V no
realization returned. Every returned unit holds its frequency within 11 ppm
at the unlocked phase the lock record describes (6.4 to 9.6 ns), so these are
residuals of a loop that L4 rejects. The noise-off floor is 50.2 ps
peak-to-peak at `reltol` 1e-3 and 85.6 ps at 1e-4 (rms 11.3 and 20.4 ps): not
thermal, so the unlocked loop's pump ripple at the comparison rate is its
likely source, which the control does not separate. The floor is 14 to 40 %
of the returned figures, which are therefore upper bounds on the thermal part
and not values of it. The free-running control and the `fine` unit did not
return, so the noise-on reading has no tolerance control.

## Evidence

The fleet records dated 2026-12-28 at `41588ec` describe the netlist and benches
before review corrections (filter wiring, pump current, several measurements;
see `sim/clk-mult-lock/records/20261228-042000-5e8ded8.md`) and are not
evidence for the design as described here. The records of the corrected
benches at `cf6f1d0` (2026-12-28) are:

- `sim/clk-mult-lock/records/20261228-144205-cf6f1d0` — the lock campaign:
  the lock time and hold, phase error, ripple, pump currents, supply current,
  phase spacing and the noise density at the four MOS points and the four
  passive corners, with their R = 0 twins and the two 0.9 V starts. Every unit
  fails L4 (L1); the step response, the buffered gain and the capacitances
  were not read.
- `sim/clk-mult-lock/records/20261228-141450-cf6f1d0-headroom` — the pump
  halves' saturation margins from 0.9 V to VDD − 0.2 V at the four MOS points
  (L1).
- `sim/clk-mult-jitter/records/20261228-152622-cf6f1d0` — the jitter campaign:
  the 2047-period fitted-grid residual at the four MOS points, four
  realizations each, with the noise-off floor at both tolerances, the `fine`
  tolerance control and the free-running context (L5). Six of twenty decks
  returned; ff / −40 °C / 3.63 V reads 365.5 ± 51.2 ps peak-to-peak, above
  the 0.30 ns allocation, on a loop that is not locked.
- `sim/clk-mult-jitter/records/20261228-142714-cf6f1d0-launch` — the first
  launch of the corrected jitter bench, whose six ss decks stopped in the
  simulator at `reltol` 1e-3; superseded by the record above and kept for the
  deck digests.
- `design/clock_multiplier/pll.spice` — the hand-netlisted loop blocks:
  logic cells, `pll_pfd`, `pll_cp`, `pll_bias`, `pll_lf`, `pll_div2`,
  `pll_div5`, `pll_phbuf` and the top `clock_multiplier` (ports `ref iref
  rst_n vdd vss vctl vz ph0..7 clk0..7`). `vco.spice` is DR-0002's.
- `sim/clk-mult/` — `gen_tb.py` (both benches from one definition, the step
  time per unit), `loopmath.py` (the linear loop maths), `campaign.py` (stage,
  submit, attach and collect on the batch fleet, six or seven decks per job so
  that no job outlasts the fleet's whole-job ceiling), `headroom.py` (the pump
  headroom decks). `sim/tests/test_clk_mult.py`.

## Consequences

- Row 13 is not claimed. The jitter figure is the multiplier's part on the
  schematic netlist with thermal noise only, and it is read on a loop that
  holds its frequency at a phase the L4 criterion rejects. At the one point
  with an interval, ff / −40 °C / 3.63 V, it is 365.5 ± 51.2 ps peak-to-peak
  over 2047 periods, above the 0.30 ns that DR-0002 M7 allots to the
  oscillator inside the loop bandwidth; ss / −40 °C / 2.97 V has one
  realization, 214.3 ps, and TT and ss / 125 °C / 3.63 V have none. The
  noise-off floor of the same bench is 50 to 86 ps, so each figure is an upper
  bound on the thermal part. The allocation is not shown to hold, and the
  measurement is made again on the corrected pump.
- The pump must be corrected before the loop can lock: the source half's
  switch in the mirror's drain path gives every UP pulse a charge that does
  not follow its width, and the M4 upper control limit does not hold. The
  loop's lock time, step response, buffered gain and the filter capacitances
  are measured again on the corrected pump.
- The simulator stops are recorded as misses, not as results. Every lock
  transient stopped after its reference step at a pump node, and 14 of the 20
  noise-on jitter decks stopped in the pull-in at both tolerances while both
  noise-off decks finished. Whether the cause is the bench (the sampled noise
  against the adaptive step, or the 0 V sense branch in the pump's switching
  path) or the design is not established; a corrected pump that locks is
  measured with that resolved, and until then no jitter point at TT or
  ss / 125 °C / 3.63 V and no tolerance control of the noise-on reading
  exists.
- The multiplier should be held in reset until the reference is stable; a
  fast-lock path is a follow-up if the system needs a shorter one.
- The phase buffers load the ring by about a quarter of its frequency; the
  control voltage at lock is the buffered ring's and the DR-0002 M4 numbers
  describe the bare one.
- Open: layout, mismatch Monte Carlo for the phase spacing and the pump,
  xschem capture and `klt netlist` export, flicker noise, and the jitter the
  driver, the PCS and the reference clock add.
