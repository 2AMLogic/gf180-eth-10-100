# Loaded RX front end at the reset and provisioned reference codes over M81

Issue #155. Schematic evidence; this record scores no spec row and its benches
have no pass threshold. It summarizes the fleet record
[20270101-173554-f5c5fe0-rx-reset](20270101-173554-f5c5fe0-rx-reset.md), which
holds the per-point tables, and says what that record shows and what it leaves
open. `python3 sim/bias-gen/rx_check.py recheck
sim/bias-gen/records/20270101-173554-f5c5fe0-rx-reset.json` repeats the receipt
match and reproduces that record's Markdown.

Four results:

- The four provisioned DC/AC points that timed out in the
  [campaign record](20270101-033940-702f662.md) now have results, beside
  ideal-current controls.
- With all five trim gates low (`rtrim` = 0) the loaded DC/AC bench and both
  terminal modes are recorded at all 81 M81 points. `irx` is 31.02 to 47.33 µA
  there against 49.18 to 50.52 µA provisioned, and both slicers switch at every
  point at both codes.
- The equalizer tail device is out of saturation at 21 of the 81 provisioned
  points and at 4 of the 81 at code 0, every one at 2.97 V except three `ss`
  points at 3.30 V. The 104.4 µA tail at `ss` / −40 °C / 2.97 V is the worst
  of them, not an isolated point.
- The campaign record's −0.4954 V `sn` threshold and −1.314 V/V equalizer DC
  gain at code 0 are read from sweep samples the solver substituted. The
  values here are −0.3226 V and −1.425 V/V.

## Counts

| group | what runs | planned | verified | fleet time per unit, s |
|---|---|---|---|---|
| `reset-dc` | committed `bias-rx-ac`, code 0 | 81 | 63 | 4.1 to 259.4 |
| `reset-ramp` | ramp bench, code 0 | 81 | 81 | 20.9 to 97.6 |
| `reset-term-m0` | `bias-rx-term`, 100BASE-TX, code 0 | 81 | 81 | 33.4 to 83.5 |
| `reset-term-m1` | `bias-rx-term`, 10BASE-T, code 0 | 81 | 81 | 30.2 to 70.1 |
| `prov-ramp` | ramp bench, provisioned code | 81 | 81 | 20.5 to 99.0 |
| `ideal-dc` | committed `bias-rx-ac-ideal` | 4 | 4 | 0.6 to 1.1 |
| `ideal-ramp` | ideal-current ramp bench | 4 | 4 | 3.7 to 5.0 |

413 units planned, 395 verified. Every ramp, terminal and control unit
verified (332 of 332). The 18 units that did not are all the committed sweep
at 27 °C, stopped at its 420 s bound: `tt`, `ss`, `res_ss`, `mimcap_ff` and
`mimcap_ss` at all three supplies, `res_ff` at 2.97 and 3.30 V and `fs` at
3.30 V. The record lists each with what its partial log held.

One `klt sim` request of 413 decks ran as 11 fleet jobs on ngspice 47. The
submitting client was interrupted after it had collected six of them. The
other five kept running. All eleven were then collected by the launch's shard
map (`rx_check.py attach`), into a fresh tree, with nothing launched again.

## Why the ramp

The committed bench reads the slicer thresholds from a 1001-sample `dc` sweep
of the differential input. With the generator and the bandgap in the deck,
ngspice's DC stepping fails at many samples at 27 °C. Each failure costs a
10 µs transient run, and the solver takes the end of that run as the sample.
That is why the four provisioned units timed out in the campaign. It is not
specific to the provisioned code: the same sweep at code 0 timed out at 18
points here.

The ramp bench replaces the sweep with one 200 µs transient that ramps the
same input from −0.5 V to +0.5 V (5 mV/µs) and reads the same thresholds,
equalizer levels and slicer rails. Everything else in the deck is the
committed bench.

- **Against the sweep.** At the 62 points where the committed sweep found
  every sample by DC stepping, the ramp's thresholds differ from it by at most
  0.327 mV. For the ideal-current control the largest difference is 0.177 mV
  over the four points. The sweep is symmetric to 2.1 µV. The ramp's two
  thresholds differ in magnitude by up to 0.65 mV, because the input moves one
  way only.
- **A sweep with substituted samples.** One committed sweep verified with 29
  of its samples replaced (`res_ff` / 27 °C / 3.63 V). It reads +0.3206 V and
  −0.3235 V. The ramp reads +0.3207 V and −0.3205 V there. No sweep-derived
  value of that unit is used.
- **Starting point.** Where DC stepping fails at an operating point, the ramp
  and terminal decks start from the end of a 500 µs transient run, not
  ngspice's default 10 µs. 17 verified ramp and terminal units did, all at
  27 °C. The 11 ramp units among them read `irx` within 17.4 ppm of the
  generator's op bench at the same point and code. The ramp units that
  started from DC are within 0.13 ppm. The terminal decks do not read `irx`.

Every unit that did not verify and every unit that needed a transient
operating point is at 27 °C. None is at −40 °C or 125 °C. This record does not
explain that.

## The four provisioned points that timed out

| point | setup | `irx`, µA | follower / equalizer / slicer tails, µA | equalizer tail node, V | equalizer output CM, V | code 11 at 62.5 MHz, dB | `sp` / `sn` thresholds, V |
|---|---|---|---|---|---|---|---|
| `ss` / 27 °C / 2.97 V | code 27 | 49.61 | 100.4 / 118.4 / 98.27 | 0.0554 | 2.305 | 13.43 | +0.3379 / −0.3376 |
| | ideal current | — | — | −0.2360 | 1.338 | 15.36 | +0.3195 / −0.3195 |
| `ss` / 27 °C / 3.30 V | code 27 | 49.65 | 101.3 / 165.4 / 98.26 | 0.0942 | 2.271 | 14.72 | +0.3212 / −0.3210 |
| | ideal current | — | — | −0.0280 | 1.668 | 15.63 | +0.3111 / −0.3111 |
| `ss` / 27 °C / 3.63 V | code 27 | 49.68 | 102.2 / 195.8 / 98.60 | 0.2009 | 2.366 | 15.36 | +0.3109 / −0.3106 |
| | ideal current | — | — | 0.1867 | 1.998 | 15.86 | +0.3041 / −0.3041 |
| `tt` / 27 °C / 3.30 V | code 18 | 49.84 | 103.2 / 199.4 / 99.00 | 0.2814 | 1.909 | 15.06 | +0.3149 / −0.3147 |
| | ideal current | — | — | 0.2825 | 1.938 | 15.34 | +0.3083 / −0.3083 |

The provisioned rows are the ramp bench and the ideal-current rows the
committed sweep. The ideal-current ramp agrees with that sweep as stated
above.

At `tt` the real generator and the ideal control agree closely: the tail node
within 1.1 mV, 0.28 dB less gain and thresholds 6.6 mV further out. At `ss` the two
part as the supply falls. At 2.97 V the equalizer tail carries 118.4 µA where
the mirror ratio asks for about 203 µA, the gain is 1.93 dB below the control
and the thresholds are 18.4 mV further out.

The control is not a physical reference at the two lower `ss` supplies. Its
ideal source holds the full current by taking the tail node to −0.236 V and
−0.028 V, below ground, which a tail transistor cannot do.

## Reset code 0 over M81

| quantity | minimum (point) | `tt` / 27 °C / 3.30 V | maximum (point) |
|---|---|---|---|
| `irx`, µA | 31.02 (`res_ss` / −40 °C / 2.97 V) | 37.66 | 47.33 (`res_ff` / 125 °C / 3.63 V) |
| follower tail, µA | 63.93 (`ss` / −40 °C / 2.97 V) | 78.42 | 99.26 (`ff` / 27 °C / 3.63 V) |
| equalizer tail, µA | 104.6 (`ss` / −40 °C / 2.97 V) | 152.2 | 194.9 (`ff` / 125 °C / 3.63 V) |
| slicer tail, µA | 61.67 (`res_ss` / −40 °C / 2.97 V) | 75.75 | 95.95 (`ff` / 27 °C / 3.63 V) |
| equalizer output common mode, V | 1.887 (`ff` / 125 °C / 2.97 V) | 2.225 | 2.912 (`res_ss` / 27 °C / 3.63 V) |
| gain, code 00 at 1 MHz, dB | 2.305 (`sf` / 125 °C / 2.97 V) | 3.090 | 3.732 (`fs` / −40 °C / 3.63 V) |
| gain, code 11 at 62.5 MHz, dB | 12.79 (`res_ff` / 125 °C / 2.97 V) | 14.39 | 15.63 (`fs` / −40 °C / 3.63 V) |
| `sp` threshold at the pins, V | +0.3086 (`ff` / −40 °C / 3.63 V) | +0.3229 | +0.3497 (`sf` / 125 °C / 2.97 V) |
| `sn` threshold at the pins, V | −0.3495 (`sf` / 125 °C / 2.97 V) | −0.3226 | −0.3083 (`ff` / −40 °C / 3.63 V) |
| 100BASE-TX, 1.05 V peak: lowest RXP pin, V | 2.426 | 2.756 | 3.087 |
| 100BASE-TX: equalizer tail node minimum, V | 0.0633 (`ss` / −40 °C / 2.97 V) | 0.3704 | 0.9190 (`ff` / 125 °C / 3.63 V) |
| 10BASE-T, 2.80 V peak: lowest RXP pin, V | 1.540 | 1.870 | 2.203 |
| 10BASE-T: equalizer tail node minimum, V | 0.0689 (`ss` / −40 °C / 2.97 V) | 0.3771 | 0.6791 (`res_ss` / 125 °C / 3.63 V) |

The record's per-point table gives all 81 points, with each tail's ratio to
`irx` and the tail node beside its saturation voltage.

- **`irx` by process case.** At 27 °C / 3.30 V the reset current is 31.53 µA
  at `ss`, 37.66 µA at `tt` and 46.99 µA at `ff`, as
  [DR-0006](../../../spec/decision-records/DR-0006-tx-current-reference-trim.md)
  R4 quotes from the op bench. Over M81 it is 0.619 to 0.947 of the
  provisioned current at the same point.
- **Followers and slicers track it.** Their tails stay in saturation at every
  point at both codes. The smallest margin of a slicer tail node over its
  saturation voltage is 0.128 V (`res_ss` / 125 °C / 2.97 V, provisioned) and
  of a follower tail 1.094 V.
- **Terminal extrema.** The equalizer tail node stays above ground at every
  point in both modes. The lowest RXP pin voltage is within 1.6 mV of the
  campaign record's provisioned bench at each of the 38 units the two share
  (`ff`, `ss` and `tt` / 27 °C / 3.30 V): the launch sets it, not the bias.
- **Against the provisioned code.** Provisioning moves the `sp` threshold in
  by 1.5 to 53.5 mV and lowers the equalizer output common mode by up to
  0.975 V (`res_ss` / 27 °C / 3.63 V). It raises the code 11 gain at 62.5 MHz
  by up to 1.31 dB (`ss` / 27 °C / 3.63 V).

### Values this record supersedes

The [campaign record](20270101-033940-702f662.md) lists the code 0 thresholds
at `tt` / 27 °C / 3.30 V as +0.3228 V and −0.4954 V and the equalizer DC gain
as −1.314 V/V, from the committed sweep. The ramp gives +0.3229 V and −0.3226 V,
and −1.425 V/V. The equalizer output at the `sn` threshold moves with the
threshold, from 0.663 V there to 0.460 V here. The other 91 scalars the two
units share agree within 0.05 %, or within 0.3 µV for the two slicer low
rails, which sit at ground.

The same sweep in this record's launch did not finish in 420 s at that point,
and its partial log held 57 substituted samples when it was stopped.

A [local trace](20270101-182605-1efbfda-rx-sweep-trace.md) of that sweep
shows where the readings that moved come from. The trace is one run of the
staged deck on the dispatch host, with one added line that writes the sweep
out. It ran for 1509 s on a shared host, where the fleet unit is bounded at
420 s. It is not a fleet execution and it counts no unit. Its two thresholds
and its DC gain equal the campaign record's to every digit that record holds.

- ngspice replaced 173 of the 1001 samples by the end of a 10 µs transient
  operating point.
- 39 of them read a slicer output on the other side of half supply from the
  samples solved at DC on both sides. The first is at −0.495 V, where `sn`
  reads 0.789 V and the sample before it, solved at DC, reads 3.173 V. The
  deck takes the first fall of `sn` as the threshold, so it reads −0.4954 V.
- The samples at +0.3 V and −0.3 V, which the DC gain is read from, are both
  substituted. Each is 33 mV off the line through its neighbours.
- Over the 828 samples solved at DC each slicer output crosses half supply
  once, at +0.3228 V and −0.3228 V, and the gain is −1.425 V/V.

The −0.4954 V threshold and the −1.314 V/V gain are substituted samples, not
properties of the receiver at code 0. `python3 sim/bias-gen/rx_check.py
retrace sim/bias-gen/records/20270101-182605-1efbfda-rx-sweep-trace.json`
repeats the reading from the archived log and sweep.

## The equalizer tail at `ss` / −40 °C / 2.97 V

The equalizer tail device should mirror 4.1 × `irx`. Where its drain (the
tail node) is above its saturation voltage it does: 3.76 to 4.14 × `irx` at
the 60 provisioned points in saturation.

At `ss` / −40 °C / 2.97 V there is no room for it. With the pins at the
supply, the stack below them at the provisioned code is:

| node | voltage, V |
|---|---|
| RX pins | 2.970 |
| follower output (follower gate-source 1.560 V) | 1.410 |
| equalizer pair sources (pair gate-source 1.042 V) | 0.368 |
| tail node (0.329 V across the source resistors at 104.4 µA) | 0.039 |
| tail device saturation voltage | 0.109 |

The tail node sits 71 mV below the device's saturation voltage, so the device
is in its linear region and carries 104.4 µA, 2.12 × `irx`. By proportion the
full 202 µA would need about 0.64 V across the source resistors, where the
pair's sources offer 0.37 V before the tail takes any.

Three consequences are measured:

- **The reference does not set this current.** From code 0 to code 27 `irx`
  rises 57.7 % (31.19 to 49.18 µA) and the equalizer tail current changes by
  −0.25 % (104.65 to 104.39 µA). Provisioning the reference cannot correct it.
  The follower and slicer tails do follow (63.9 to 100.2 µA and 61.7 to
  97.1 µA).
- **The equalizer runs at half bias.** Its input transconductance is 0.883 mS
  against 1.231 mS at `tt` / 27 °C / 3.30 V. The code 11 gain at 62.5 MHz is
  14.23 dB against 15.06 dB there, and the thresholds sit at ±0.333 V against
  ±0.315 V. The [campaign record](20270101-033940-702f662.md)'s ideal-current
  control at this point reads 16.08 dB, with its tail node at −0.297 V: it is
  not reachable.
- **The bias moves with the signal.** A device in its linear region passes a
  current that follows its drain voltage. In the campaign record's provisioned
  terminal benches at this point the tail node spans 20.7 to 74.0 mV through
  the 1.05 V peak 100BASE-TX launch and 17.1 to 84.0 mV through the 2.80 V
  peak 10BASE-T launch. The benches did not record the tail current.

It is not one corner. At the provisioned code the tail is out of saturation
at every temperature for `ss` at 2.97 and 3.30 V, and for `tt`, `sf`,
`res_ss`, `mimcap_ff` and `mimcap_ss` at 2.97 V: 18 of the 27 points at
2.97 V, 3 of the 27 at 3.30 V and none at 3.63 V. Its ratio to `irx` there
runs from 2.12 to 3.86. `ff`, `fs` and `res_ff` stay in saturation at every
point. At code 0 the lower current leaves more room and only four points are
out (`ss` and `sf` at −40 and 27 °C, 2.97 V).

## What this supports

- Results for the four timed-out provisioned points, with controls.
- The loaded DC/AC bench and both terminal modes at code 0 at all 81 points:
  `irx`, tail currents and their headroom, gain, slicer thresholds and
  terminal extrema.
- The ramp as a replacement for the `dc` sweep in these decks, within
  0.33 mV on the thresholds where the two can be compared.
- That the equalizer tail current at low supply is set by headroom, not by
  the reference, at the points listed.

## What it does not support

- **No receive row.** Rows 17 to 19 are not qualified at code 0, and nothing
  here grades reach, signal detect or the 10BASE-T receiver. DR-0006 R4's rule
  that auto-negotiation waits for the committed code stands unchanged.
- **The threshold reference is ideal.** Each instance's `vrefp` / `vrefn`
  tracks its own equalizer output common mode at ±0.225 V. That common mode
  spans 1.508 to 2.487 V provisioned and 1.887 to 2.912 V at code 0. A real
  reference that does not track it would move the thresholds, and these
  benches cannot show by how much.
- **One ramp rate.** The thresholds are read at 5 mV/µs in one direction.
- **Terminal benches at the provisioned code** are the campaign record's, at
  `ff`, `ss` and `tt` / 27 °C / 3.30 V only. This record runs them at code 0.
- **The committed sweep** in `bias-rx-ac` is unchanged and still does not
  finish at 27 °C for most process cases. The campaign's carried units are
  bound to that bench, so replacing it is separate work.
- **Why 27 °C** is the only temperature with DC-stepping failures.
- **One traced sweep.** The trace is one local unit at `tt` / 27 °C / 3.30 V.
  The other 17 sweeps that did not finish were not traced, and no
  sweep-derived value of any of the 18 is used.
- Mismatch, extraction, the squelch and signal-detect bias, and any limit for
  the equalizer tail. Whether the equalizer needs more headroom at 2.97 V is a
  design question this record raises and does not answer.
