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

## Target specification (RATIFIED via DR-0001, see issue #1)

The full specification is [`spec/target-spec.md`](spec/target-spec.md): every
row's test condition, external model, corner binding and basis, and the
verification method behind it. This table mirrors it row for row. The
reasoning behind each row is
[`spec/decision-records/DR-0001-target-spec.md`](spec/decision-records/DR-0001-target-spec.md)
(`Status: RATIFIED`).

| Row | Parameter | Target | Stretch |
|---|---|---|---|
| 1 | Supply | 3.3 V ± 10 % (2.97–3.63 V), one rail for analog, digital and both transformer center taps | — |
| 2 | Temperature | −40 °C to +125 °C, functional and verification | — |
| 3 | PVT and statistical matrix | M45 for every electrical row; M81 for resistor- and MIM-dependent rows (9, 14, 17, 20); 200-draw mismatch MC, 3σ, for statistical rows (9, 11, 14, 17, 18, 19) | — |
| 4 | Signaling modes | 100BASE-TX (125 MBd MLT-3, 4B/5B, NRZI, scrambler) and 10BASE-T (10 Mb/s Manchester), half and full duplex | — |
| 5 | MAC interface | RMII Rev 1.2: 2-bit data, one 50 MHz REF_CLK, CRS_DV | MII pin-mux (16 signals) |
| 6 | Management interface | MDC/MDIO, IEEE 802.3 Clause 22 (registers 0–6) | — |
| 7 | Auto-Negotiation | IEEE 802.3 Clause 28: FLP transmit and receive, base page, parallel detection; advertises 10BASE-T and 100BASE-TX, half and full duplex | — |
| 8 | Reference clock | 50 MHz ± 50 ppm REF_CLK input, duty 35–65 % | 25 MHz reference input with a 50 MHz RMII clock output |
| 9 | 100BASE-TX TX differential peak voltage | 0.95–1.05 V peak (1.90–2.10 Vpp) at the MDI into 100 Ω, trimmed; 0.75–1.25 V untrimmed at the reset code | 0.98–1.02 V trimmed |
| 10 | TX amplitude trim | 5 bits, range ≥ ±25 % of nominal, step ≤ 1.6 % | — |
| 11 | 100BASE-TX TX voltage symmetry | 98–102 % (magnitude of +1 level over magnitude of −1 level) | 99–101 % |
| 12 | 100BASE-TX TX rise and fall time | 3.0–5.0 ns, 10 %–90 % of each 0 ↔ ±1 step; rise/fall mismatch ≤ 0.5 ns | 3.5–4.5 ns |
| 13 | 100BASE-TX TX jitter | ≤ 1.4 ns peak-to-peak transition jitter over ≥ 1000 UI of IDLE | ≤ 0.5 ns |
| 14 | 10BASE-T TX differential peak voltage | 2.2–2.8 V peak (4.4–5.6 Vpp) at the MDI into 100 Ω, trimmed; 1.875–3.125 V untrimmed at the reset code | 2.4–2.6 V trimmed |
| 15 | 10BASE-T TX rise/fall time and jitter | Rise/fall ≤ 25 ns (10 %–90 %); jitter ≤ 5 ns | — |
| 16 | MDI return loss | ≥ 12 dB, 1–31.25 MHz, TX and RX pairs, with the reference network | ≥ 15 dB |
| 17 | 100BASE-TX RX cable reach and BER | BER ≤ 10⁻¹⁰ through the 100 m Cat 5 channel (semi-analytic, spec §6.1) | 120 m channel |
| 18 | 100BASE-TX signal detect | Asserted within 1 ms for a compliant source through the 100 m channel; de-asserted within 350 µs for an input below 0.2 Vpp; never asserted by 10BASE-T link pulses | — |
| 19 | 10BASE-T receiver | Zero errors in 2¹⁵ bits per corner for a compliant source through the 100 m channel; no carrier at or below 300 mVpp, carrier at or above 585 mVpp | — |
| 20 | CDR lock and tracking | Locks unaided at ±100 ppm bit-rate offset within 10 µs; tolerates 1.4 ns peak-to-peak input jitter | ±200 ppm, 5 µs |
| 21 | RX elasticity | Absorbs ±100 ppm rate difference over a 1526-byte frame with no slip or drop inside the frame | — |
| 22 | Digital protocol conformance | cocotb bit-exact: 4B/5B, scrambler, NRZI and MLT-3 (Clause 24); Manchester, link integrity and jabber (Clause 14); FLP (Clause 28); MDC/MDIO (Clause 22); RMII timing | — |
| 23 | Active power (100BASE-TX) | ≤ 150 mW typical at 3.3 V | ≤ 95 mW |
| 24 | AREA | ≤ 1.20 mm² (top-cell bounding box) | ≤ 0.95 mm² |
| 25 | AREA-EFF | `bbox_tightness` = 1.0; dead margins ≤ 10 µm per edge; largest empty region ≤ 10 % of the bounding box; utilization ≥ 0.40; economy-review verdict `pass` | Utilization ≥ 0.50 |
| 26 | Device terminal voltages | Every 3.3 V-device terminal ≤ 3.63 V and every 6 V-device terminal ≤ 6.6 V, in every transient of the test condition | — |
| 27 | Electromigration | Every current path within the PDK's 125 °C limits: Metal1–Metal5 0.67 mA/µm unidirectional and 1.0 mA/µm bidirectional; contact and via 0.18 mA and 0.28 mA; MetalTop 5.37 mA/µm and 8.06 mA/µm | — |

Ratified with DR-0001 on the merge of the issue #1 pull request. Ratification
is a merged PR: a separate EE reviewer and a separate market reviewer,
neither the author of the PR or of the design, read centrally pinned
neither the author of the PR or of the design, read centrally pinned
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
