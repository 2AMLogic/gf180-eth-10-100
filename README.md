# gf180-eth-10-100

A 10/100BASE-TX Ethernet PHY on the [gf180mcu](https://github.com/google/gf180mcu-pdk) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — cocotb + Icarus and Yosys/OpenROAD on the digital side, xschem + ngspice
on the analog side.

It bridges a digital Ethernet MAC (MII/RMII) to an external 1:1 isolation transformer for 10BASE-T Manchester and 100BASE-TX MLT-3 twisted-pair links using 3.3 V `gf180mcuD` devices.

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Just opened, specification phase.** Nothing is designed yet, nothing has been
taped out, and nothing has been measured.

**Not being built yet:**
- **1000BASE-T Gigabit Ethernet.** PAM-5 four-pair hybrid echo/NEXT cancellation is out of scope for this block.
- **On-die isolation magnetics or RJ45 protection.** Assumes a standard off-chip 1:1 Ethernet pulse transformer and board-level surge network.
- **Auto-MDIX analog crossover switch** until unidirectional TX/RX compliance and 100 m cable-model eye/BER closure pass first.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using gf180mcu, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #1)

| Parameter | Target | Stretch |
|---|---|---|
| Supply (analog / I/O) | 3.3 V ± 10% (`gf180mcuD` 3.3 V devices) | — |
| Modes | 100BASE-TX (125 MBaud MLT-3, 4B/5B) and 10BASE-T (10 Mbps Manchester) | Auto-Negotiation (IEEE 802.3 Clause 28 FLP) |
| MAC interface | RMII (50 MHz reference) / MII | — |
| 100BASE-TX TX differential swing & rise/fall | 1.0 Vpp ± 5% into 100 Ω via 1:1 transformer, 3.0–5.0 ns | — |
| 100BASE-TX RX cable reach & BER | < 10⁻¹⁰ simulated BER over ANSI TP-PMD 100 m Cat-5 RLGC channel model + baseline wander | 120 m channel margin |
| Clock / data recovery | Locks from 25 MHz / 50 MHz reference within ±100 ppm frequency offset | — |
| Active power (100BASE-TX) | ≤ 150 mW typical at 3.3 V | ≤ 95 mW |
| Area (core macro) | ≤ 1.20 mm² | ≤ 0.75 mm² |

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read centrally pinned
instructions and record their reviews against the PR's current head; the
operator then ratifies, and the `2am/ratification` status turns green. The
review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
verification/  cocotb testbenches
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
