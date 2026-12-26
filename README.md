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

The target specification is proposed. The 10BASE-T and 100BASE-TX line coding,
Clause 22 management and Clause 28 auto-negotiation blocks have RTL and
block-level testbenches. Analog block schematics and benches are checked in.
Their results are indexed by spec row in [simulation coverage](sim/spec-coverage.md).
Full-PHY integration is pending.
See the [RTL inventory](rtl/README.md) and [verification benches](verification/README.md).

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

## Target specification (DRAFT, see issue #1)

The full [target specification](spec/target-spec.md) gives each row's
test conditions, models and corner coverage. [DR-0001](spec/decision-records/DR-0001-target-spec.md)
records the proposed targets and their rationale.

| Row | Parameter | Target | Stretch |
|---|---|---|---|
| 1 | Supply | 3.3 V ± 10 % (2.97–3.63 V), one rail for analog, digital and both transformer center taps | — |
| 2 | Temperature | −40 °C to +125 °C, functional and verification | — |
| 3 | PVT and statistical matrix | M45 for analog rows; M81 for rows 9, 10, 14, 17, 20, 26; 200-draw mismatch MC, 3σ, at every point for rows 9, 10, 11, 14, 17, 18, 19 | — |
| 4 | Signaling modes | 100BASE-TX (125 MBd MLT-3, 4B/5B, NRZI, scrambler) and 10BASE-T (10 Mb/s Manchester), half and full duplex | — |
| 5 | MAC interface | RMII Rev 1.2: 2-bit data, one 50 MHz REF_CLK, CRS_DV | MII pin-mux (16 signals) |
| 6 | Management interface | MDC/MDIO, IEEE 802.3 Clause 22 (registers 0–6) | — |
| 7 | Auto-Negotiation | IEEE 802.3 Clause 28: FLP transmit and receive, base page, parallel detection; advertises 10BASE-T and 100BASE-TX, half and full duplex | — |
| 8 | Reference clock | 50 MHz ± 50 ppm REF_CLK input, duty 35–65 % | 25 MHz reference input with a 50 MHz RMII clock output |
| 9 | 100BASE-TX TX differential peak voltage | 0.95–1.05 V peak (1.90–2.10 Vpp for symmetric levels) at the MDI into 100 Ω from the first transmission | 0.98–1.02 V peak |
| 10 | TX amplitude trim | Two independent monotonic 6-bit codes; correction range ≥ ±40 % of nominal and step ≤ 1.6 % of nominal in each mode; TX disabled until provisioned | — |
| 11 | 100BASE-TX TX voltage symmetry | 98–102 % (magnitude of +1 level over magnitude of −1 level) | 99–101 % |
| 12 | 100BASE-TX TX rise and fall time | 3.0–5.0 ns, 10 %–90 % of each 0 ↔ ±1 step; rise/fall mismatch ≤ 0.5 ns | 3.5–4.5 ns |
| 13 | 100BASE-TX TX jitter | ≤ 1.4 ns peak-to-peak transition jitter over one 2047-UI scrambled-IDLE cycle | ≤ 0.5 ns |
| 14 | 10BASE-T TX differential peak voltage | 2.2–2.8 V peak (4.4–5.6 Vpp for symmetric data) at the MDI into 100 Ω from the first transmission | 2.4–2.6 V peak |
| 15 | 10BASE-T TX rise/fall time and jitter | Rise/fall ≤ 25 ns (10 %–90 %); jitter ≤ 5 ns peak-to-peak | — |
| 16 | MDI return loss | ≥ 12 dB, 1–31.25 MHz, TX and RX pairs, with the reference network | ≥ 15 dB |
| 17 | 100BASE-TX RX cable reach and BER | Modeled RMII BER ≤ 10⁻¹⁰ through 100 m of Cat 5, excluding connectors and crosstalk | 120 m channel |
| 18 | 100BASE-TX signal detect | Asserts within 1 ms on minimum-launch 100BASE-TX IDLE through 100 m and on 0.50 Vpp IDLE at the RX pins; de-asserts within 350 µs below 0.20 Vpp; ignores 10BASE-T link pulses | — |
| 19 | 10BASE-T receiver | Zero errors in 2¹⁵ RMII payload bits per corner through 100 m; rejects excursions within ±300 mV and recognizes valid Manchester at ±585 mV differential peak at the RX pins | — |
| 20 | CDR lock and tracking | Locks unaided at ±100 ppm bit-rate offset within 10 µs; tracks 1.4 ns peak-to-peak sinusoidal input jitter over 1 kHz–10 MHz | ±200 ppm, 5 µs |
| 21 | RX elasticity | Absorbs ±100 ppm rate difference over a 1526-byte frame with no slip or drop inside the frame | — |
| 22 | Digital protocol conformance | cocotb bit-exact: 4B/5B, scrambler, NRZI and MLT-3 (Clause 24); Manchester, link integrity and jabber (Clause 14); FLP (Clause 28); MDC/MDIO (Clause 22); RMII timing | — |
| 23 | Active system power | 100BASE-TX ≤ 150 mW typical at 3.3 V; report 10BASE-T power at the same supply | 100BASE-TX ≤ 95 mW |
| 24 | AREA | ≤ 1.20 mm² (top-cell bounding box) | ≤ 0.95 mm² |
| 25 | AREA-EFF | `bbox_tightness` = 1.0; dead margins ≤ 10 µm per edge; largest empty region ≤ 10 % of the bounding box; utilization ≥ 0.40; economy-review verdict `pass` | Utilization ≥ 0.50 |
| 26 | Device terminal voltages and junction bias | Signed VGS, VGD, VGB, VDS, source/body and drain/body biases stay within each device's applicable PDK operating and reliability limits | — |
| 27 | Electromigration | Every current path within its PDK 125 °C limit for metal thickness, contact/via type and current direction | — |

Ratification requires a separate EE review and market review on the PR's
head from reviewers independent of the PR and design authors. The
operator then ratifies that head and the `2am/ratification` check must turn
green before merge. A push starts the applicable reviews again.

## Repo layout

```
design/        schematics (xschem)
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
sim/           analog testbenches + PVT corner results
spec/          target specification + decision records
verification/  cocotb testbenches
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
