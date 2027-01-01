# Correction to the reference-code skew timings over M81

This corrects the 0 ↔ 28 ripple rows in the
[fleet tables](20270101-092425-b0ed219-transitions.md), 13 `slowest` entries
in the [JSON](20270101-092425-b0ed219-transitions.json) and the skew claims
in the [summary](20270101-092744-b0ed219-transition-summary.md).
All 324 fleet units recheck against the calibrated decks, walk fragments
and receipts. These are new calculations on the archived tables. No fleet
unit was rerun. The schematic results score no spec row.

## Which edges count

Each `transitions.txt` row times the last entry into ±1 % of the settled
current **from the start of the 5 µs segment**. The settled sample is at
4.9 µs into that segment. The five ripple slots span 1, 10 or 100 ns.
On 0 ↔ 28, bits 0 and 1 stay low. Only bits 2, 3 and 4 produce edges.

| Order | Edge starts for a five-slot span S | First-to-last skew |
|---|---|---|
| 2 → 3 → 4 | S/2, 3S/4, S | S/2 |
| 4 → 3 → 2 | 0, S/4, S/2 | S/2 |

Subtract the first or last **actual** start from the raw time for the two
columns below. For example, on 0 → 28 in 100BASE-TX at `ss_125c_2.97v`,
the +50, +75 and +100 ns edges give 0.5075 − 0.0500 = 0.4575 µs from the
first edge. The reverse bit order gives 0.4447 − 0.0500 = 0.3947 µs from
the last. This affects 12 of the 77 rows in each of 162 `edges` units,
or 1,944 rows. The extrema, simultaneous transitions and `pairs` walk
are unchanged.

## Corrected skew summary

These rows replace the three skew rows in the summary. Each spans M81 in
both directions and both tested orders. The 0.5, 5 and 50 ns rows cover
0 ↔ 28 only. The 1, 10 and 100 ns rows cover 0 ↔ 31, 15 ↔ 16 and 10 ↔ 21.
Times are maxima from the first edge. Excursions are maxima across both modes.

| Actual skew | 100BASE-TX, µs | 10BASE-T, µs | Largest overshoot / undershoot, % |
|---|---|---|---|
| 0.5 ns | 0.4487 | 0.4452 | 2.41 / 1.52 |
| 1 ns | 0.4807 | 0.4603 | 2.65 / 1.55 |
| 5 ns | 0.4615 | 0.4366 | 3.50 / 1.55 |
| 10 ns | 0.4972 | 0.4869 | 5.06 / 4.21 |
| 50 ns | 0.4575 | 0.4290 | 1.57 / 1.37 |
| 100 ns | 0.5401 | 0.4956 | 32.85 / 21.63 |

The longest time for the measured edges and skews through 10 ns remains
0.4972 µs (0 → 31), and for 100 ns it remains 0.5401 µs (31 → 0). The
longest time from the last edge remains 0.4946 µs. The 0 ↔ 28 runs have
no 100 ns skew result. The bench measures reference current only. The
post-commit wait for emission at the loaded MDI stays open.

## Junction screen on 28 → 0

The equal-spacing ripples used 1 ps edges. With 0.5 ns of total skew,
the −0.30 V screen is missed at 20 points with bit 2 first and 19 points
with bit 4 first in each mode. With 5 ns or 50 ns of total skew, neither
tested order misses. The minima across both orders and modes are −0.2696 V
and −0.0753 V respectively. These results give no minimum safe skew.
Other orderings, uneven spacing and grouped releases remain open for fleet
qualification, as do junction current and duration.

**Single-point debug only.** In ngspice 47 at 100BASE-TX, `sf_125c_3.63v`,
the original 77 rows reproduced with three more 0 → 28 → 0 cycles appended
to the same walk. The return steps used 1 ps edges. Delays on bits (2, 3, 4)
of (0, 5, 10) ns gave a lowest shunt node of −0.24625 V. At the same total
skew, (0, 10, 10) ns gave −0.32202 V and (0, 10, 9.99) ns gave −0.32238 V.
These extra steps are outside the fleet counts.

## Corrected ripple rows

The two tables retain the original columns and take each extreme over
the 81 verified points in that mode.

### 100BASE-TX

| transition | edge or skew | from the first bit's edge, us (point) | from the last bit's edge, us | largest overshoot, % | largest undershoot, % | lowest shunt node, V (point) | points below the screen |
|---|---|---|---|---|---|---|---|
| 0 to 28 | bit 2 first, bit 4 0.5 ns late | 0.4354 (ss_125c_2.97v) | 0.4349 | 0.483 | 0.258 | +0.0155 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 4 first, bit 2 0.5 ns late | 0.4388 (ss_125c_2.97v) | 0.4383 | 0.481 | 0.361 | +0.0156 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 2 first, bit 4 5 ns late | 0.4364 (ss_125c_2.97v) | 0.4314 | 0.422 | 0.291 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 4 first, bit 2 5 ns late | 0.4463 (ss_125c_2.97v) | 0.4413 | 0.430 | 0.807 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 2 first, bit 4 50 ns late | 0.4575 (ss_125c_2.97v) | 0.4075 | 0.364 | 0.242 | +0.0155 (res_ss_125c_3.63v) | 0 |
| 0 to 28 | bit 4 first, bit 2 50 ns late | 0.4447 (ss_125c_2.97v) | 0.3947 | 0.439 | 0.836 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 28 to 0 | bit 2 first, bit 4 0.5 ns late | 0.4487 (ss_125c_2.97v) | 0.4482 | 2.344 | 1.353 | -0.3182 (sf_125c_3.63v) | 20 |
| 28 to 0 | bit 4 first, bit 2 0.5 ns late | 0.4422 (ss_125c_2.97v) | 0.4417 | 2.183 | 1.394 | -0.3164 (ss_125c_3.63v) | 19 |
| 28 to 0 | bit 2 first, bit 4 5 ns late | 0.4615 (ss_125c_2.97v) | 0.4565 | 3.383 | 1.356 | -0.2696 (res_ff_27c_3.63v) | 0 |
| 28 to 0 | bit 4 first, bit 2 5 ns late | 0.4359 (ss_125c_2.97v) | 0.4309 | 2.241 | 1.283 | -0.2271 (ss_125c_3.63v) | 0 |
| 28 to 0 | bit 2 first, bit 4 50 ns late | 0.4534 (ss_125c_2.97v) | 0.4034 | 1.530 | 1.331 | -0.0641 (ss_125c_3.63v) | 0 |
| 28 to 0 | bit 4 first, bit 2 50 ns late | 0.4130 (ss_125c_2.97v) | 0.3630 | 0.993 | 1.205 | -0.0750 (ff_125c_3.63v) | 0 |

### 10BASE-T

| transition | edge or skew | from the first bit's edge, us (point) | from the last bit's edge, us | largest overshoot, % | largest undershoot, % | lowest shunt node, V (point) | points below the screen |
|---|---|---|---|---|---|---|---|
| 0 to 28 | bit 2 first, bit 4 0.5 ns late | 0.3918 (ss_125c_2.97v) | 0.3913 | 0.597 | 0.260 | +0.0156 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 4 first, bit 2 0.5 ns late | 0.4001 (ss_125c_2.97v) | 0.3996 | 0.603 | 0.367 | +0.0156 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 2 first, bit 4 5 ns late | 0.4156 (ss_125c_2.97v) | 0.4106 | 0.597 | 0.297 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 4 first, bit 2 5 ns late | 0.4206 (ss_125c_2.97v) | 0.4156 | 0.659 | 0.818 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 0 to 28 | bit 2 first, bit 4 50 ns late | 0.4290 (ss_125c_2.97v) | 0.3790 | 0.547 | 0.245 | +0.0155 (res_ss_125c_3.63v) | 0 |
| 0 to 28 | bit 4 first, bit 2 50 ns late | 0.4014 (ss_125c_2.97v) | 0.3514 | 0.561 | 0.854 | +0.0157 (res_ss_125c_2.97v) | 0 |
| 28 to 0 | bit 2 first, bit 4 0.5 ns late | 0.4452 (ss_125c_2.97v) | 0.4447 | 2.410 | 1.516 | -0.3182 (sf_125c_3.63v) | 20 |
| 28 to 0 | bit 4 first, bit 2 0.5 ns late | 0.4109 (ss_125c_3.63v) | 0.4104 | 2.240 | 1.389 | -0.3164 (ss_125c_3.63v) | 19 |
| 28 to 0 | bit 2 first, bit 4 5 ns late | 0.4366 (res_ss_125c_3.30v) | 0.4316 | 3.505 | 1.553 | -0.2696 (res_ff_27c_3.63v) | 0 |
| 28 to 0 | bit 4 first, bit 2 5 ns late | 0.4352 (ss_125c_3.63v) | 0.4302 | 2.299 | 1.484 | -0.2271 (ss_125c_3.63v) | 0 |
| 28 to 0 | bit 2 first, bit 4 50 ns late | 0.4180 (ss_27c_2.97v) | 0.3680 | 1.567 | 1.365 | -0.0641 (ss_125c_3.63v) | 0 |
| 28 to 0 | bit 4 first, bit 2 50 ns late | 0.4095 (ss_27c_2.97v) | 0.3595 | 1.020 | 1.247 | -0.0753 (ff_125c_3.63v) | 0 |

## Corrected slowest recommit per affected unit

Each of these units previously ranked 28 → 0 with bit 2 first using the
time from the segment start. In 12 cases a different transition is slowest.
All other per-unit summaries stand.

| Unit | Transition | Order and skew | From first edge, µs |
|---|---|---|---|
| `tr-edges-10_tt_125c_3.30v` | 31 to 0 | bit 4 first, bit 0 1 ns late | 0.4247 |
| `tr-edges-10_tt_125c_3.63v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.4259 |
| `tr-edges-100_ff_-40c_3.30v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.3394 |
| `tr-edges-10_ff_-40c_3.63v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.3110 |
| `tr-edges-10_ss_27c_2.97v` | 31 to 0 | bit 4 first, bit 0 10 ns late | 0.4656 |
| `tr-edges-100_fs_27c_3.30v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.3982 |
| `tr-edges-100_sf_-40c_2.97v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.4294 |
| `tr-edges-10_sf_125c_3.63v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.4049 |
| `tr-edges-100_res_ff_125c_3.63v` | 0 to 31 | bit 0 first, bit 4 100 ns late | 0.3395 |
| `tr-edges-10_mimcap_ff_125c_3.30v` | 31 to 0 | bit 4 first, bit 0 1 ns late | 0.4232 |
| `tr-edges-100_mimcap_ff_125c_3.63v` | 28 to 0 | bit 2 first, bit 4 50 ns late | 0.3802 |
| `tr-edges-10_mimcap_ff_125c_3.63v` | 31 to 0 | bit 0 first, bit 4 100 ns late | 0.4242 |
| `tr-edges-10_mimcap_ss_125c_3.30v` | 31 to 0 | bit 0 first, bit 4 1 ns late | 0.4324 |

`transition_check.py recheck` verifies the summaries as originally stored,
including their segment timing. The corrected rows above use
`transition_check.derive` with the switching bits as the timing reference.
Run `python3 -m pytest -q sim/tests/test_transition_check.py` to verify both
the original archive and this correction.
