# Reference-code commit and recommit settling over M81

Issue #155. Schematic evidence; this record scores no spec row. It summarizes
the fleet record
[20270101-092425-b0ed219-transitions](20270101-092425-b0ed219-transitions.md),
which holds the per-point, per-pair and per-variant tables, and says what that
record bounds and what it does not.

Two results:

- With all five bits switching together, the reference current is inside
  ±1 % of its settled value within 0.4810 µs of the commit edge, for the first
  commit from reset and for every recommit, in both modes at all 81 points.
- The shunt junction screen of DR-0001 D10 is missed at the maximum supply.
  Recommits from 24, 25, 26 or 28 to 0 take a shunt drain or source below
  −0.30 V at 25 of the 27 points at 3.63 V, by at most 20.3 mV.

## Counts

| walk | mode | planned | verified | rejected, missing or failed | transitions timed |
|---|---|---|---|---|---|
| `pairs` | 100BASE-TX | 81 | 81 | 0 | 80,433 |
| `pairs` | 10BASE-T | 81 | 81 | 0 | 80,433 |
| `edges` | 100BASE-TX | 81 | 81 | 0 | 6,237 |
| `edges` | 10BASE-T | 81 | 81 | 0 | 6,237 |

One `klt sim` request of 324 decks ran as 12 fleet jobs of 27. The record
lists the job ids. A unit took 19 to 208 s on the fleet.

A `pairs` unit times 993 transitions: the first commit from reset (0 to the
process case's code) and each of the 992 ordered pairs of codes once. An
`edges` unit times 77: the first commit, four linking steps and 72 variants.
The codes are the calibrated ones of
[20270101-002943-56f239b](20270101-002943-56f239b.md): 18 at `tt`, `fs`, `sf`,
`mimcap_ff` and `mimcap_ss`, 4 at `ff` and `res_ff`, 27 at `ss` and 28 at
`res_ss`.

## The bench

The circuit and loads are the start-up bench's: the bandgap, the bias
generator, the disabled TX driver on both reference outputs and the RX front
end on `irx`. Three things differ from it.

- The speed mode is held from the supply ramp. The mode pin stays low for
  100BASE-TX and follows the supply for 10BASE-T, so the 10BASE-T first commit
  is from a reset that never saw the other mode.
- After the first commit at 200 µs a transition follows every 5 µs. The
  settled value of each is read 4.9 µs after its edge.
- Each transition has its own row: time from the commit edge to the last entry
  into ±1 % of the settled value of the live output (`iref100` or `iref10`),
  that value, the current's maximum and minimum, and the lowest voltage on any
  shunt's drain or source.

Five microseconds is enough. A code reached from each of the other 31 reads
the same current within 6 ppm at every point. The 100BASE-TX first commit
equals the start-up bench's at 81 of 81 points, and the
10BASE-T 0 to 31 recommit is within 0.50 ns of
[20270101-070534-2d702f7-recommit10](20270101-070534-2d702f7-recommit10.md) at
81 of 81. Both of those used 100 µs segments.

## What ties each counted result to its execution

As for the two earlier follow-up checks. A unit counts only if the report row
and the worker's receipt describe the same completed run, the receipt's deck
and include digests are the staged deck's, its output digests are the
collected files', the deck's model sections, temperature and supply are the
unit's PVT point, the deck carries the calibration code of the source record,
and the job's worker reports `gf180mcuD` at model stamp `4ca10280ae9f293a`.
The JSON keeps each unit's job id, receipt and both output texts.
`transition_check.py recheck` repeats the match and the derivation from the
record alone, and `sim/tests/test_transition_check.py` runs it on the
committed record.

The walk itself is an include of each deck, one generated fragment per walk,
mode and code (16 in all), hashed in the receipt like the netlists.

## Settling with all bits together

Time from the commit edge to the last entry into ±1 %, µs, on a 1 ps edge.

| | 100BASE-TX | 10BASE-T |
|---|---|---|
| First commit from reset, shortest | 0.0441 (`ff` / −40 °C / 3.63 V) | 0.0429 (`ff` / −40 °C / 3.63 V) |
| First commit from reset, longest | 0.4207 (`ss` / 125 °C / 2.97 V) | 0.3867 (`ss` / 125 °C / 2.97 V) |
| Longest recommit of the 992 | 0.4810 (0 to 31, `ss` / 125 °C / 2.97 V) | 0.4735 (31 to 1, `ss` / 125 °C / 2.97 V) |
| Longest with bits moving both ways (570 pairs) | 0.4633 (1 to 30, `ss` / 125 °C / 2.97 V) | 0.4376 (1 to 30, `ss` / 125 °C / 2.97 V) |
| 15 to 16 | 0.0070 to 0.0610 | 0.0080 to 0.0680 |
| 16 to 15 | 0.0440 to 0.1010 | 0.0440 to 0.0990 |

The table the issue carries, with its two empty cells filled (longest over
M81, µs):

| mode | first commit, 0 to the process case's code | that code to 31 | 0 to 31 | 31 to 0 |
|---|---|---|---|---|
| 100BASE-TX | 0.4207 | 0.3382 | 0.4810 | 0.4705 |
| 10BASE-T | 0.3867 | 0.3119 | 0.4540 | 0.4726 |

- **Limiting point**: `ss` / 125 °C / 2.97 V in both modes. The next slowest
  points are `ss` / 27 °C / 2.97 V (0.4705 µs) in 100BASE-TX and `ss` / 125 °C
  / 3.63 V (0.4726 µs) in 10BASE-T.
- **Limiting transitions**: steps between the two ends of the string. The ten
  slowest pairs of each mode all run between a code of 0 to 3 and one of 29 to
  31. The slowest pair differs by point: it is 31 to 0 at 38 points in
  100BASE-TX and at 37 in 10BASE-T.
- **Steps that move bits both ways are not slower.** Their longest time is
  0.4633 µs against 0.4810 µs. The carry into the top bit, 15 to 16 and back,
  settles within 0.1010 µs. The final current of such a step is one code from
  its start, and the transient stays near it.
- A first commit to a code other than the nine selected is the recommit from
  0 to that code. The first commit and the same step repeated later as a
  recommit agree within 0.5 ns at all 162 point-modes, so the 31 recommits
  from 0 stand for first commits to any code.

The time into a band is not a smooth function of the waveform. Where an
undershoot sits near 1 %, the last entry moves between two crossings. The same
1 ps step timed in both walks agrees within 0.1 ns at the median, within
3.9 ns everywhere in 100BASE-TX, and differs by 52.3 ns at one 10BASE-T
point (31 to 0, `res_ss` / 125 °C / 2.97 V). The maxima above are therefore
measured maxima of this bench. They are not a guaranteed limit.

## Current excursions

Overshoot is the maximum above the larger of the start and settled values,
undershoot the minimum below the smaller, both as a fraction of the settled
value.

| | 100BASE-TX | 10BASE-T |
|---|---|---|
| First commit, largest overshoot | 0.454 % | 0.723 % |
| First commit, largest undershoot | 0.827 % | 0.842 % |
| Recommit, largest overshoot | 2.694 % (16 to 15, `res_ss` / −40 °C / 3.63 V) | 2.759 % (16 to 15, `res_ss` / −40 °C / 3.63 V) |
| Recommit, largest undershoot | 1.367 % (31 to 1, `ff` / −40 °C / 3.63 V) | 1.702 % (31 to 0, `fs` / −40 °C / 3.63 V) |

With the bits together the current goes at most 2.8 % of its settled value
beyond the range between its start and settled values. Skewed bits take the
string through intermediate codes, and the excursion grows with the skew
(next section).

## Edge rate and bit skew

The `edges` walk repeats 0 ↔ 31, 15 ↔ 16, 10 ↔ 21 and 0 ↔ 28 with a 1 ns and a
10 ns edge, and with the bits skewed by 1, 10 and 100 ns. Where bits move both
ways the rising or the falling bits are late together. Where they move one way
the bits ripple from bit 0 or from bit 4, evenly spaced. Longest time over M81
from the first bit's edge, µs, and the largest excursion in either mode, both
over these eight transitions:

| stimulus | 100BASE-TX | 10BASE-T | largest overshoot / undershoot, % |
|---|---|---|---|
| 1 ps edge, bits together | 0.4806 | 0.4737 | 2.76 / 1.70 |
| 1 ns edge | 0.4844 | 0.4717 | 2.59 / 1.63 |
| 10 ns edge | 0.4946 | 0.4642 | 3.59 / 1.62 |
| 1 ns skew | 0.4807 | 0.4603 | 2.65 / 1.55 |
| 10 ns skew | 0.4972 | 0.4869 | 5.06 / 4.21 |
| 100 ns skew | 0.5401 | 0.4956 | 32.85 / 21.63 |

- Edges and skews up to 10 ns add at most 16.6 ns to the longest time. A
  100 ns skew adds 59.5 ns, less than the skew, because the first bits have
  moved the current part of the way by the time the last one switches.
- From the last bit's edge the longest time is 0.4946 µs (0 to 31 on a 10 ns
  edge, timed from the start of that edge).
- At one point a slower edge can move a time either way by as much as
  0.10 µs, for the reason given above. The maxima move much less.
- With 100 ns of skew the current visits the intermediate code for long
  enough to approach its level: 16 to 15 with the falling bits late passes
  through 31 and overshoots by 32.85 %, and 15 to 16 with the rising bit late
  passes through 0 and undershoots by 21.63 %.

## Shunt terminals against D10

Signed extrema over the whole waveform of all 324 units are in the record,
per shunt and per terminal.

- **Gate and drain-source**: VGS, VGD and VGB stay between −1.4716 V (MNrt4
  VGD, `res_ss` / −40 °C / 3.63 V) and +3.8605 V (MNrt2 VGB, `ff` / 125 °C /
  3.63 V), at least 2.139 V inside ±6 V. VDS stays between −0.2465 and
  +0.7607 V against ±6.6 V.
- **Junction screen** (drain and source no lower than −0.30 V against the
  grounded body, the screen of the RX bench): missed by 100 of 324 units. They
  are all four walks at 25 of the 27 points at 3.63 V. The two 3.63 V points
  inside it are `fs` / −40 °C (−0.2987 V) and `res_ss` / −40 °C (−0.2966 V).
  No unit misses at 3.30 V or 2.97 V.

Which transitions, from the `pairs` walk (the same counts in both modes):

| transition | points below −0.30 V | |
|---|---|---|
| 28 to 0 | 25 | lowest −0.3203 V, `sf` / 125 °C / 3.63 V |
| 26 to 0 | 20 | |
| 24 to 0 | 13 | |
| 25 to 0 | 2 | |

That is 60 of 80,433 timed transitions per mode. Lowest by supply, all on 28
to 0: −0.2516 V at 2.97 V, −0.2862 V at 3.30 V and −0.3203 V at 3.63 V.

- All four start from a code with shunts 4 and 3 on and at most one of the
  other three, and release them together. The full-scale step 31 to 0 reaches
  only −0.0861 V. A likely cause, not isolated here: the falling gates couple
  into the segment nodes, and with most of the lower shunts off little holds
  those nodes to ground.
- None of these four transitions is in an earlier record. Those exercised 18
  to 0, 31 to 0, 0 to 31, 18 to 31 and the selected code to 31.
- No first commit comes near it. Rising gates push the nodes up, and the
  lowest node during any first commit is +0.0007 V.
- Edge rate on 28 to 0: a 1 ns edge still misses at 16 points (lowest
  −0.3124 V). A 10 ns edge reaches −0.1795 V and misses nowhere.
- Skew on 28 to 0: 1 ns misses at 19 or 20 points. 10 ns reaches −0.2696 V and
  100 ns −0.0753 V, with no miss.
- Skew can also make a benign step worse. 31 to 0 with bit 0 first and bit 4
  10 ns late passes through 30, 28, 24 and 16 and reaches −0.2666 V.

The screen is a voltage screen. The bench records neither junction current
nor how long a node stays below it, which row 26 asks for. DR-0006 R1 already
calls the gate resistor scoping only. This record does not choose between an
edge-rate requirement, a larger gate resistor and a junction-current
qualification.

## What is and is not covered

- **Every pair, bits together on a 1 ps edge**: measured. No pair of codes is
  left out at any of the 81 points in either mode.
- **Slower edges and skew on the other 984 ordered pairs**: not measured. The
  argument for them is that a skewed or slow commit is a sequence of partial
  steps through codes whose bits are each at the old or the new value, and
  every such step is one of the 992 timed pairs. The eight measured
  transitions are consistent with it: from the last bit's edge none exceeds
  0.4946 µs. It is an argument supported by eight transitions, not a
  measurement of each pair, and the intermediate steps start from a current
  that has not settled.
- **The junction screen under skew**: the argument cuts the other way. A skew
  of 10 ns or more turns a step into its intermediate steps, and those
  include the four that miss. Only the eight transitions above were run with
  skew.
- **Not covered**: skew above 100 ns, edges above 10 ns, a real driver, supply
  or ground bounce from the digital side, a mode change during a transition,
  a commit before the reference has started, mismatch and extraction. The
  bench times the reference current and does not observe the MDI.

## What this gives the post-commit wait

The reference current needs 0.4810 µs with the bits together, 0.4972 µs with
edges and skews up to 10 ns, and 0.5401 µs with 100 ns of skew, from the
first bit's edge. The 2.1 µs wait of the traffic benches starts at bank
selection with all three codes held, so it is not a measurement of this
interval. The wait stays open until the first emission at the loaded MDI is
timed against a commit.

## Open on issue #155

- TX inhibition through the wait and the first emission at the loaded MDI
  after a first commit and a recommit.
- Loaded RX: the four timed-out `bias-rx-ac` units against their ideal
  controls, and reset code 0 over M81.
- The positive output-sink VGD extreme against +6 V.
- The junction-screen misses above need a design decision and, whichever way
  it goes, junction current and duration.
