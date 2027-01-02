# Correction to first-emission evidence after a trim commit (#155)

Schematic evidence. No spec row scored. 972 of 1458 planned fleet units verified on gf180mcuD `4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67`.

- Git commit `d9dd17049d57`. No new fleet jobs counted.
- This corrects the [original report](20270102-080505-ad7b18b-first-emission.md). Its hand-picked MLT-3 pattern was not scrambled IDLE. The first-lobe magnitudes across both signs were 0.9785–1.0198 V. Those samples cannot establish the row 9 margin or the proposed 600 ns wait.
- 972 matching executions regraded from [the original archive](20270102-080505-ad7b18b-first-emission.json) (SHA-256 `50fb1b1407ece36a5dc3750f3a665dca741a9d019cde0437581999165e011bb8`). Each counted execution matches the complete plan, including the deck, all includes, calibration, PVT and worker stamp.
- **486 units pending.** This restatement uses archived executions only. All points of each unverified group below need new fleet measurements. No local results count toward the grid.

## Stimulus

The supply is up and TX disabled at the start of the transient. All three commits select the provisioned codes. The wait counts from the first committed edge, 100 ns into the transient.

- **first** commits from reset (all zeros) on simultaneous 1 ps edges.
- **recommit** starts at `rtrim` 31 and the complement of each provisioned amplitude word, also with simultaneous 1 ps edges.
- **skewed** starts at the complement of all three codes. All 17 bits switch, lowest bit first in each field, on 10 ns edges whose starts span 100 ns.

During inhibition the inputs request a 100 ns link pulse starting 30 ns after the commit, then data. The last request ends 56 or 60 ns before enable in 100BASE-TX (500 or 600 ns wait) and 70 ns before enable in 10BASE-T, at the input midpoints. The MDI measurement continues to the start of the enable ramp. The first driven edge follows 40 ns later.

100BASE-TX uses 60 UIs of scrambled IDLE from seed `0x7ff` and MLT-3 state 0. PCS +1 selects `pon` and drives the MDI negative. The first level lasts one UI. The first holds of at least three UIs start 64 ns (negative) and 240 ns (positive) after the pattern begins.

The two recommit decks at `ss_-40c_3.63v` in 100BASE-TX allow 500 µs for the transient operating point on the initial launch. The original report preserves the two rejected starts and their reruns.

## Screens

- **Inhibited** requires |MDI| at most 10 mV from 20 ns into the run to the start of the enable ramp.
- **Ready** requires the live reference to stay within 1 % of its late value from the start of the enable ramp onward.
- **On time** requires the first ±50 mV crossing after enable to fall between the first driven edge and its measured half-step crossing. The MDI extrema from enable to 1 ns before the pattern must also stay below 50 mV in magnitude.
- **In window** requires both graded lobes to have the driven sign and a magnitude in the row 9 (0.95–1.05 V) or row 14 (2.2–2.8 V) window at the section 2.4 point. Sample MLT-3 20 ns after ±0.5 V. Sample Manchester 25 ns after 1.25 V for the first half-bit from idle and after the zero crossing for the next. Sample link pulses 50 ns after 1.25 V.

| Commit | First emission | Wait (ns) | Planned | Verified | Inhibited | Ready | On time | In window | All four |
|---|---|---|---|---|---|---|---|---|---|
| first | mlt3 | 500 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| first | mlt3 | 600 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| first | manchester | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| first | manchester | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| first | link | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| first | link | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| recommit | mlt3 | 500 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| recommit | mlt3 | 600 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| recommit | manchester | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| recommit | manchester | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| recommit | link | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| recommit | link | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| skewed | mlt3 | 500 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| skewed | mlt3 | 600 | 81 | 0 | 0 | 0 | 0 | 0 | 0 |
| skewed | manchester | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| skewed | manchester | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| skewed | link | 500 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |
| skewed | link | 600 | 81 | 81 | 81 | 81 | 81 | 81 | 81 |

## Inhibition and timing

MDI extrema are in µV. The second range runs from enable to 1 ns before the pattern. Emission is the first ±50 mV crossing after enable.

| Commit | First emission | Wait (ns) | MDI while inhibited (µV) | MDI, enable to pattern (µV) | Slowest last entry into ±1 % (ns) | Least settling margin (ns) | Worst reference error at enable | Commit to emission (ns) | Enable to emission (ns) |
|---|---|---|---|---|---|---|---|---|---|
| first | manchester | 500 | -14.452 to 14.473 | -0.339 to 0.237 | 357.8 (`ss_125c_2.97v`) | 142.2 | 0.0166 % | 542.0 to 543.7 | 42.0 to 43.7 |
| first | manchester | 600 | -14.452 to 14.473 | -0.281 to 0.234 | 357.8 (`ss_125c_2.97v`) | 242.2 | 0.0053 % | 642.0 to 643.7 | 42.0 to 43.7 |
| first | link | 500 | -14.129 to 14.180 | -0.292 to 0.254 | 357.9 (`ss_125c_2.97v`) | 142.1 | 0.0171 % | 542.0 to 543.7 | 42.0 to 43.7 |
| first | link | 600 | -14.129 to 14.180 | -0.292 to 0.254 | 357.9 (`ss_125c_2.97v`) | 242.1 | 0.0056 % | 642.0 to 643.7 | 42.0 to 43.7 |
| recommit | manchester | 500 | -14.421 to 14.492 | -0.337 to 0.236 | 276.9 (`res_ff_125c_2.97v`) | 223.1 | 0.0020 % | 542.0 to 543.7 | 42.0 to 43.7 |
| recommit | manchester | 600 | -14.453 to 14.492 | -0.281 to 0.236 | 276.9 (`res_ff_125c_2.97v`) | 323.1 | 0.0005 % | 642.0 to 643.7 | 42.0 to 43.7 |
| recommit | link | 500 | -14.128 to 14.351 | -0.292 to 0.254 | 276.9 (`res_ff_125c_2.97v`) | 223.1 | 0.0017 % | 542.0 to 543.7 | 42.0 to 43.7 |
| recommit | link | 600 | -14.128 to 14.351 | -0.292 to 0.254 | 276.9 (`res_ff_125c_2.97v`) | 323.1 | 0.0002 % | 642.0 to 643.7 | 42.0 to 43.7 |
| skewed | manchester | 500 | -14.451 to 14.480 | -0.344 to 0.236 | 412.3 (`ss_125c_2.97v`) | 87.7 | 0.0782 % | 542.0 to 543.7 | 42.0 to 43.7 |
| skewed | manchester | 600 | -14.477 to 14.480 | -0.297 to 0.236 | 412.3 (`ss_125c_2.97v`) | 187.7 | 0.0082 % | 642.0 to 643.7 | 42.0 to 43.7 |
| skewed | link | 500 | -14.186 to 14.130 | -0.292 to 0.254 | 412.2 (`ss_125c_2.97v`) | 87.8 | 0.0760 % | 542.0 to 543.7 | 42.0 to 43.7 |
| skewed | link | 600 | -14.186 to 14.130 | -0.292 to 0.254 | 412.2 (`ss_125c_2.97v`) | 187.8 | 0.0086 % | 642.0 to 643.7 | 42.0 to 43.7 |

## First lobes

Line delay is the entering edge at the MDI less its scheduled edge. The last column compares the first lobe with a later lobe of the same polarity, or the second link pulse with the first.

| Commit | First emission | Wait (ns) | Lobe | Line delay (ns) | MDI (V) | Least margin (mV) | Against the other, worst |
|---|---|---|---|---|---|---|---|
| first | manchester | 500 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.268 % |
| first | manchester | 500 | first_n | 3.64 to 5.84 | -2.5342 to -2.4344 | 234.4 (`ss_125c_2.97v`) | 0.049 % |
| first | manchester | 600 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.263 % |
| first | manchester | 600 | first_n | 3.64 to 5.84 | -2.5342 to -2.4343 | 234.3 (`ss_125c_2.97v`) | 0.045 % |
| first | link | 500 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.006 % |
| first | link | 500 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.006 % |
| first | link | 600 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| first | link | 600 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| recommit | manchester | 500 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.261 % |
| recommit | manchester | 500 | first_n | 3.64 to 5.84 | -2.5342 to -2.4343 | 234.3 (`ss_125c_2.97v`) | 0.044 % |
| recommit | manchester | 600 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.261 % |
| recommit | manchester | 600 | first_n | 3.64 to 5.84 | -2.5342 to -2.4343 | 234.3 (`ss_125c_2.97v`) | 0.044 % |
| recommit | link | 500 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| recommit | link | 500 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| recommit | link | 600 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| recommit | link | 600 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.001 % |
| skewed | manchester | 500 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.263 % |
| skewed | manchester | 500 | first_n | 3.64 to 5.84 | -2.5342 to -2.4345 | 234.5 (`ss_125c_2.97v`) | 0.052 % |
| skewed | manchester | 600 | first_p | 4.36 to 6.99 | 2.4193 to 2.5180 | 219.3 (`ff_-40c_2.97v`) | 0.265 % |
| skewed | manchester | 600 | first_n | 3.64 to 5.84 | -2.5342 to -2.4343 | 234.3 (`ss_125c_2.97v`) | 0.046 % |
| skewed | link | 500 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.011 % |
| skewed | link | 500 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.011 % |
| skewed | link | 600 | pulse_1 | 4.38 to 7.04 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.003 % |
| skewed | link | 600 | pulse_2 | 4.38 to 7.03 | 2.4108 to 2.5091 | 210.8 (`ff_-40c_2.97v`) | 0.003 % |

The MDI is within 0.005 mV of zero 10 ns before the second pulse of the burst.

## Candidate wait

- At **500 ns**, 486 of 729 planned units pass all four screens. Coverage is incomplete or a screen failed.
- At **600 ns**, 486 of 729 planned units pass all four screens. Coverage is incomplete or a screen failed.
- For 100BASE-TX the [pairs walk](20270101-092425-b0ed219-transitions.md) reaches the provisioned code from any of the other 31 codes within 421.0 ns (slowest from 0, `ss_125c_2.97v`). Edges there are simultaneous and 1 ps.
- For 10BASE-T the [pairs walk](20270101-092425-b0ed219-transitions.md) reaches the provisioned code from any of the other 31 codes within 387.0 ns (slowest from 0, `ss_125c_2.97v`). Edges there are simultaneous and 1 ps.
- The walk's [corrected maximum](20270101-092425-b0ed219-transitions-corrected.md) is 540.1 ns for the edges and skews through 100 ns it tested.

**No candidate.** A 500 ns wait falls short of the 540.1 ns skew result. A 600 ns wait leaves 59.9 ns above it but still requires passing first emissions in both modes at every point.

## Left open

- The wait itself. DR-0006 is proposed, and rows 9 and 14 are proposed.
- Skews above 100 ns, other bit orders with TX enabled, and a real register and level-shifter driver.
- Loads other than the nominal section 4.2 network, mismatch and extraction.
- A commit during the supply ramp or before the reference has settled at the held code.
- FLP pulses after the second. Each has the same width and spacing, and starts from the same idle line.
- Junction voltages on a release at 3.63 V, which are in the [shunt summary](20270101-153748-ba509f6-shunts-summary.md).

## Failures

None.

## Rejected units

None.
