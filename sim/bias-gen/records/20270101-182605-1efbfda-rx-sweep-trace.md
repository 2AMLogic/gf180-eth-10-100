# Sweep trace: `reset-dc_tt_27c_3.30v`

Record `20270101-182605-1efbfda`, commit `1efbfda`.

**A local diagnostic of one unit. It is not a fleet execution, it counts no unit and it scores no row.**
It runs the staged deck of `reset-dc_tt_27c_3.30v` (sha256 `6406f511dfcc99a447faae5236b4b1859448ce7e78c2372b3dd9cb62e698d101`, the deck the fleet
was sent) on this host with one added line, `wrdata sweep.txt v(sp00) v(sn00) deq`, after the deck's last sweep
measurement. Solver: ngspice-47 : Circuit level simulation program. The run took 1509 s.

- The sweep has 1001 samples. DC stepping failed 611 times, and the solver
  replaced 173 samples by the end of a transient operating point.
- 39 of those samples read a slicer output on the other side of 1.65 V from
  the nearest samples solved at DC on both sides, which agree with each other.
- 0 substituted samples have no sample solved at DC on one side.

| Reading | Every sample, as the deck measures | Samples solved at DC only | The deck's own scalar |
|---|---|---|---|
| `sp` threshold, V | +0.32275 | +0.32275 | +0.32275 |
| `sn` threshold, V | -0.49536 | -0.32275 | -0.49536 |
| equalizer DC gain, V/V | -1.31394 | -1.42501 | -1.31394 |
| rises of `sp` through the level | 14 | 1 |  |
| falls of `sn` through the level | 10 | 1 |  |

The thresholds are the first rise of `sp` and the first fall of `sn` through the level, interpolated
between neighbouring samples, as `meas ... WHEN` reads them. The gain is the equalizer output
difference between +0.3 V and −0.3 V of input over 0.6 V. The log, the written sweep and the
scalars are kept in the JSON beside this file.
