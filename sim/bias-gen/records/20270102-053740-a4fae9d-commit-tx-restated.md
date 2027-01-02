# First transmission after the reference-code commit, restated (#155)

- **Corrects** [20270101-223827-5c29a57-commit-tx](20270101-223827-5c29a57-commit-tx.md). This report rechecks all 972 receipts, outputs and grades from the archive (SHA-256 `b2ea82d9d0f0733d3e94368b5fc1b884d74cb2c35f7856faca416332f674a904`). No simulation was repeated.
- **Supersedes** the [earlier restatement](20270101-232525-b5b9da5-commit-tx-restated.md), which still placed the reference sample at enable and left the end of the MDI window unspecified.
- Git commit `a4fae9d202be`. That archive was collected from a dirty tree at `5c29a5794215`.
- The original fleet jobs were klt-sim-0fb52f5a63f6, klt-sim-120bfe5e8ff1, klt-sim-1acd4228c126, klt-sim-2b934e8923b1, klt-sim-3283637f063c, klt-sim-3594e305b30f, klt-sim-4bb39b220225, klt-sim-ab19dc8cb40d, klt-sim-b72beb09d533, klt-sim-c514fb7645af, klt-sim-c6380f3ded9f, klt-sim-f6119fb9e5ca.
- Schematic evidence. No spec row scored.

## What was wrong

- **The 100BASE-TX samples followed the schedule.** Spec section 2.4 calls for 20 ns (2.5 UI) after the entering edge's 50 % crossing. The archive lacks those crossings. The first − lobe was read 24 ns after its scheduled edge and the first +, late + and late − lobes after 20 ns. Two local debug runs of the corrected deck measured line delays of 5.2 ns (`ct-first-100-w250_ss_125c_2.97v`) and 3.0 ns (`ct-first-100-w1000_ff_-40c_3.63v`). At those points the first + lobe was read 14.8 and 17.0 ns into its hold and the first − lobe 18.8 and 21.0 ns. Those runs are excluded from the fleet counts.
- **Nothing bounds the difference.** The recorded plateau extrema hold only the largest magnitude. The tight margin at 250 ns is on the low side.
- **One timing column was mislabelled.** "First + lobe against its late value" held the worse of both polarities. The table below separates them. The 100BASE-TX − figures also compare a sample 24 ns after its scheduled edge with one at 20 ns.
- **10BASE-T samples also followed the schedule.** Manchester data were read 25 ns after the scheduled half-bit boundary and the NLP 50 ns after the scheduled pulse start. Line delay makes these earlier than the section 2.4 points by an unmeasured amount.

## Inhibition and readiness

The enable ramp starts at the 100 ns commit time plus the wait. The MDI extrema run from 20 ns to 1 ns before enable. The ±50 mV emission search starts at enable, leaving the final 1 ns of inhibition unchecked. The reference sample `ref_at_en` and its error also refer to 1 ns before enable. The archive gives no error value at enable.

The last column independently counts references whose last entry into the ±1 % band (`t_ready`) occurred by the start of the enable ramp. All times except the wait are from transient start.

| Wait (ns) | Enable (ns) | End of MDI window and reference sample (ns) | MDI min to max (µV) | Worst error at sample | Within 1 % at sample | Final entry by enable |
|---|---|---|---|---|---|---|
| 250 | 350 | 349 | -0.6682 to 0.5002 | 10.084 % | 288 of 324 | 288 of 324 |
| 500 | 600 | 599 | -0.6682 to 0.5002 | 0.135 % | 324 of 324 | 324 of 324 |
| 1000 | 1100 | 1099 | -0.6682 to 0.5002 | 0.001 % | 324 of 324 | 324 of 324 |

## Lobes as read

| Transition | Mode | Wait (ns) | Units | First + lobe (V) | First − lobe (V) | Least + margin (mV) | Least − margin (mV) | First + against late +, worst | First − against late −, worst |
|---|---|---|---|---|---|---|---|---|---|
| first | 100BASE-TX | 250 | 81 | 0.9677 to 1.0202 | -1.0162 to -0.9509 | 17.7 | 0.9 | 1.488 % | 2.515 % |
| first | 100BASE-TX | 500 | 81 | 0.9823 to 1.0202 | -1.0162 to -0.9784 | 29.8 | 28.4 | 0.045 % | 0.400 % |
| first | 100BASE-TX | 1000 | 81 | 0.9823 to 1.0202 | -1.0162 to -0.9784 | 29.8 | 28.4 | 0.045 % | 0.408 % |
| first | 10BASE-TX | 250 | 81 | 2.3508 to 2.5198 | -2.5354 to -2.3994 | 150.8 | 199.4 | 3.111 % | 1.047 % |
| first | 10BASE-TX | 500 | 81 | 2.4209 to 2.5198 | -2.5354 to -2.4243 | 220.9 | 224.3 | 0.690 % | 0.741 % |
| first | 10BASE-TX | 1000 | 81 | 2.4209 to 2.5198 | -2.5354 to -2.4242 | 220.9 | 224.2 | 0.690 % | 0.741 % |
| recommit | 100BASE-TX | 250 | 81 | 0.9823 to 1.0202 | -1.0161 to -0.9784 | 29.8 | 28.4 | 0.102 % | 0.684 % |
| recommit | 100BASE-TX | 500 | 81 | 0.9823 to 1.0202 | -1.0162 to -0.9784 | 29.8 | 28.4 | 0.045 % | 0.408 % |
| recommit | 100BASE-TX | 1000 | 81 | 0.9823 to 1.0202 | -1.0162 to -0.9784 | 29.8 | 28.4 | 0.045 % | 0.408 % |
| recommit | 10BASE-TX | 250 | 81 | 2.4206 to 2.5194 | -2.5354 to -2.4241 | 220.6 | 224.1 | 0.825 % | 0.741 % |
| recommit | 10BASE-TX | 500 | 81 | 2.4209 to 2.5198 | -2.5354 to -2.4242 | 220.9 | 224.2 | 0.690 % | 0.741 % |
| recommit | 10BASE-TX | 1000 | 81 | 2.4209 to 2.5198 | -2.5354 to -2.4242 | 220.9 | 224.2 | 0.690 % | 0.741 % |

## What stands

- Every measured MDI interval stayed within ±10 mV. Each first data lobe and NLP had the expected sign and fell inside its row 9 or row 14 window as read.
- 500 ns is the shortest wait tested at which all 81 points of both transitions and modes pass these screens and the reference is within 1 % at the sample. This does not establish a permitted wait.

## Left open on #155

- Inhibition during the last 1 ns before enable, the reference error at enable and the 10BASE-T lobes at the section 2.4 points.
- The 100BASE-TX lobes at the section 2.4 point, at all 81 points. At 250 ns the least − margin as read is under 1 mV, so that window result depends on a few ns of sample timing and supports no claim at the section 2.4 point. `commit_tx_check.py` now times each run's entering edge and samples 20 ns after it. This record contains no fleet results for that deck.
- Every other limit the first record lists.
