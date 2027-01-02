# Correction to the 500 ns settling check on the R1 walk

The [fleet walk](20270102-170421-babb32d-rule-walk.md) used the absolute
current error at each sample to time entry into ±1 %. Its **519.2 ns on
31 → 0 is a conservative estimate**. In the signed trace that step enters
at 491.4 ns and stays in band. **0 → 31** is still outside at 500 ns on
both slow orders at the walk's solver settings. Keep 600 ns as the candidate
in DR-0006. This correction leaves the junction results unchanged and scores
no spec row.

## Which steps need a second look

On a straight line between two signed samples, the absolute error cannot
exceed the straight line between their magnitudes. Interpolating magnitudes
can therefore delay the apparent entry when the samples straddle the target.
For example, on 31 → 0 the errors at 451.084 and 551.084 ns are +2.028 %
and −0.519 %. Using +0.519 % for the second sample moves the +1 % crossing
past 500 ns.

Of the 482,598 timings in the [archive](20270102-170421-babb32d-rule-walk.json),
five read 500 ns or more, including a rounded 500.0 ns. The largest remaining
reading is 496.4 ns. All five are in 100BASE-TX at `ss` / 125 °C / 2.97 V.
The table uses time from the commit and signed error relative to the live
current at 4.9 µs. The range includes both endpoints and every intervening
sample. The final entry interpolates through the +1 % or −1 % boundary on
the side of the last outside sample.

| Stimulus | Step | Commit (µs) | Filed (ns) | Signed entry (ns) | At 500 ns (%) | Range from 500 ns to 4.9 µs (%) |
|---|---|---:|---:|---:|---:|---:|
| Slow, bit 4 last | 31 → 0 | 470 | 519.2 | 491.4 | +0.782 | −0.533 to +0.782 |
| Slow, bit 4 last | 30 → 0 | 770 | 506.9 | 475.7 | +0.477 | −0.582 to +0.477 |
| Slow, bit 4 last | 0 → 31 | 5125 | 504.0 | 503.9 | −1.094 | −1.094 to +0.342 |
| Slow, bit 4 first | 0 → 31 | 5125 | 504.0 | 503.9 | −1.090 | −1.090 to +0.354 |
| Fast, bits 3 and 4 late | 0 → 31 | 5125 | 500.0 | 497.4 | −0.946 | −0.946 to +0.360 |

## Replay and scope

These are local diagnostics on one corner. The original 486 of 486 verified
fleet units stand. No new fleet units are counted. TX stays disabled. The
[first emissions](20270102-190109-8ccb185-rule-traffic.md) at this corner
commit to the calibrated code 27 from reset or code 31, so they do not
exercise the 0 → 31 recommit.

The decks use ngspice 47, Gear, default `reltol` (1e-3), `abstol=1e-10`,
`wnflag=1` and `tran 0.1u 5165u` with no explicit maximum step. The
gf180mcuD model stamp is
`4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67`.
The unchanged netlists are bias `29b0838c`, bandgap `ccd11d76`, TX
`6830f9db` and RX `0b2ada8b`.

To reproduce the [signed samples](20270102-194346-aa07dca-walk-settling.json),
use `python3 sim/bias-gen/release_rule.py stage walk` at `aa07dcacf9bb`.
Take `walk-{last,first,fast}-100_ss_125c_2.97v` from
`sim/bias-gen/_build/release-rule/walk/stage`, one deck and its includes
per empty directory. Check their hashes against the fleet archive, expand
`$PDK_ROOT` and insert these lines after `let c = i(vi100)`.

```spice
set numdgt=16
wrdata current.txt i(vi100)
set numdgt=10
```

Run each deck with `ngspice -b`. The companion JSON gives the SHA-256 of
each full `current.txt` and keeps the samples bracketing each affected
segment, keyed by zero-based step index. The commit is at 200 + 5 × index
in µs. Linearly interpolate the current at both window endpoints.

All three runs reproduced both `transitions.txt` and `scalars.txt` byte
for byte. Applying the corrected ngspice measurement to the three full
current traces agreed with independent linear interpolation within 0.002 ns
over all 2,979 steps. The [regression test](../../tests/test_release_rule.py)
checks the 500 ns decision from the signed samples and the fleet archive.

The [review diagnostic](https://github.com/2AMLogic/gf180-eth-10-100/pull/228#issuecomment-8314978031)
with a 1 ns maximum step and `reltol=1e-5` put 0 → 31 inside by 480 ns.
That single point leaves 500 ns unqualified across M81. These measurements
do not establish a solver-independent minimum wait.
