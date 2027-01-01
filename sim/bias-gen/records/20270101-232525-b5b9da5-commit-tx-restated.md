# First transmission after the reference-code commit, restated (#155)

- **Corrects** [20270101-223827-5c29a57-commit-tx](20270101-223827-5c29a57-commit-tx.md); reads its archive (SHA-256 `b2ea82d9d0f0733d3e94368b5fc1b884d74cb2c35f7856faca416332f674a904`) and runs nothing. 972 of 972 receipts and outputs re-read.
- Git commit `b5b9da51dfa9`. That archive was collected from a dirty tree at `5c29a5794215`.
- **Fleet jobs**: klt-sim-0fb52f5a63f6, klt-sim-120bfe5e8ff1, klt-sim-1acd4228c126, klt-sim-2b934e8923b1, klt-sim-3283637f063c, klt-sim-3594e305b30f, klt-sim-4bb39b220225, klt-sim-ab19dc8cb40d, klt-sim-b72beb09d533, klt-sim-c514fb7645af, klt-sim-c6380f3ded9f, klt-sim-f6119fb9e5ca.
- Schematic evidence. No spec row scored.

## What was wrong

- **The 100BASE-TX lobes were not read at the spec section 2.4 point.** That point is 20 ns (2.5 UI) after the entering edge's 50 % crossing. The samples were at fixed times from the scheduled edge, 24 ns for the first − lobe and 20 ns for the first +, late + and late − lobes, and the line follows its schedule by the driver's and the magnetics' delay. The archive does not hold the 50 % crossings. Two local debug runs of the corrected deck, which count nothing, put that delay at 5.2 ns (`ct-first-100-w250_ss_125c_2.97v`) and 3.0 ns (`ct-first-100-w1000_ff_-40c_3.63v`): there the first + lobe was read 14.8 and 17.0 ns into its hold, and the first − lobe 18.8 and 21.0 ns.
- **Nothing bounds the difference.** The record said the plateau extrema do. They hold only the largest magnitude; the tight margin at 250 ns is on the low side.
- **One timing column was mislabelled.** "First + lobe against its late value" held the worse of both polarities. The table below separates them. The 100BASE-TX − figures also compare a sample 24 ns after its scheduled edge with one at 20 ns.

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

- Inhibition, the reference's readiness at enable, the emission times and every 10BASE-TX reading do not use the MLT-3 samples. Ready at enable: 288 of 324 at 250 ns, 324 of 324 at 500 ns, 324 of 324 at 1000 ns.
- As read, every first lobe lies inside its row 9 or row 14 window at all three waits. 500 ns remains the smallest wait run at which all 81 points of both transitions and modes pass inhibition, readiness and the lobe windows as read.

## Left open on #155

- The 100BASE-TX lobes at the section 2.4 point, at all 81 points. At 250 ns the least − margin as read is under 1 mV, so that window result depends on a few ns of sample timing and supports no claim at the section 2.4 point. `commit_tx_check.py` now times each run's entering edge and samples 20 ns after it; its fleet run is not in this record.
- Every other limit the first record lists.
