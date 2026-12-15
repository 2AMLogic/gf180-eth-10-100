# Target specification: 10/100BASE-TX Ethernet PHY (gf180mcu)

- **Status**: PROPOSED — not yet binding. [`DR-0001`](decision-records/DR-0001-target-spec.md)
  carries `Status: proposed` and the `README.md` table keeps its `DRAFT` heading until
  this record is ratified.
- **Date**: 2026-12-15 (issue #1)
- **PDK**: gf180mcu, open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (variant
  `gf180mcuD`) for every device figure quoted here
- **Decision record**: [`decision-records/DR-0001-target-spec.md`](decision-records/DR-0001-target-spec.md)
- **Replaces**: the draft table that stood in `README.md` from the repository's
  first commit (per-row disposition in §8)

**What ratification means here.** These rows are design-to bounds. Nothing is
designed, simulated or measured yet: no schematic, no testbench and no record
exists. Ratifying a row commits the design to that bound; it does not claim
that any bound is met. No row is relaxed to make a result pass. A ratified row
is superseded only by a later decision record, never by editing this file.

**How to read a Basis cell.** Every value carries one of three grades:

- *standard-derived* — a public datasheet states it as the IEEE 802.3 or RMII
  requirement its part implements. The document is named; the grade applies to
  the number, not to a clause citation.
- *PDK* — the public gf180mcu documentation or the installed model kit states
  it (`docs/analog/spice/elec_specs` and `docs/physical_verification/design_manual`
  tables of `google/gf180mcu-pdk`, and `sm141064.ngspice` at the PDK commit above).
- *engineering target* — set by this record's own derivation, shown in
  [`DR-0001`](decision-records/DR-0001-target-spec.md), where no public source
  states a value.

The IEEE 802.3 text itself was not read for this draft: it is not freely
downloadable. A row marked **confirm** must be checked against the standard
before any record cites it as a standard citation rather than as this block's
engineering target. Until then it binds as written.

## 1. Scope

**Inside this block** — the whole PHY between the MAC and the isolation
transformers:

- PCS and PMA digital: 4B/5B coding, scrambling, NRZI, MLT-3 and Manchester
  coding, start and end of stream delimiters, link integrity, jabber
- the 100BASE-TX line driver and the 10BASE-T driver (one output stage, two
  amplitude ranges)
- the receive front end: equalizer, MLT-3 slicers, 10BASE-T receiver, signal
  detect and squelch
- clock and data recovery for 100BASE-TX, and the 125 MHz clock multiplier
- auto-negotiation (FLP transmit and receive) and the management interface
- the RMII interface with its transmit and receive elasticity buffers
- bias generation from one voltage reference

**Outside this block** — each needs its own decision record to add:

- 1000BASE-T and any PAM-5, four-pair or echo-cancelling mode
- on-die magnetics, the RJ45 connector, the pad ring and ESD structures, and
  the board-level surge network
- Auto-MDIX (IEEE 802.3 Clause 40)
- on-chip MDI termination (§4 makes the termination external)
- Energy-Efficient Ethernet (IEEE 802.3az) and power-down modes
- 100BASE-FX and the fiber signalling path
- a crystal oscillator circuit: the reference arrives as a CMOS clock (row 8)

## 2. Conventions

### 2.1 PVT corner matrix

Every electrical row is verified over **M45**, the fleet's standard grid:

| Axis | Points | Count |
|---|---|---|
| Process | `tt`, `ff`, `ss`, `fs`, `sf` (MOS corners) | 5 |
| Temperature | −40 °C, 27 °C, 125 °C | 3 |
| Supply | 2.97 V, 3.30 V, 3.63 V | 3 |
| **Total** | | **45** |

Rows whose value depends on an on-chip resistor or a MIM capacitor are
additionally verified over the passive corners `res_ff`, `res_ss`, `mimcap_ff`
and `mimcap_ss` (each with MOS at typical) at all nine temperature-supply
points: 45 + 36 = **M81**. The rows' Corner-binding cells say which applies.
A subset needs a justification in the record that uses it; a corner is never
dropped because it fails.

Digital timing is verified at the standard-cell library's 3.3 V timing corners
(`tt_025C_3v30`, `ff_n40C_3v60`, `ff_125C_3v60`, `ss_n40C_3v00`,
`ss_125C_3v00`), the set the library ships ([`DR-0001`](decision-records/DR-0001-target-spec.md) D10).

### 2.2 Statistical rows

A row marked *mismatch MC* is a statistical row. It is simulated with the
kit's local-mismatch models (`sw_stat_mismatch=1`, `sw_stat_global=0`) for
**N = 200 mismatch-only draws at every M45 point**, with a seed committed in
the testbench and held common across corners. The record reports 1σ and 3σ;
the row passes only if the 3σ value is inside its bound at **every** point.
Precision of a 3σ estimate at N = 200 is about 1/√(2N) = 5 % and is stated in
the record.

**Resistor mismatch is not simulated by this PDK.** Every resistor
subcircuit in the installed model kit carries `mis_r=0`, so a Monte Carlo run
says nothing about resistor-to-resistor mismatch. Where a statistical row
depends on it, the testbench carries that term as a written assumption with
its coefficient named, and the record labels it *assumed, not simulated*. A
Monte Carlo pass is never evidence for that term.

### 2.3 Pass criterion

A row passes when its bound holds at every corner of its matrix, with 3σ
statistics for a statistical row, on the DRC-clean, LVS-matched, extracted
top-level netlist. A schematic-level or pre-layout result is recorded as
interim evidence and scores no row. `sim/spec-coverage.md` indexes every row's
pass/fail against its latest record and records failures rather than hiding
them.

### 2.4 Measurement conventions

- **Probe location.** Transmit rows are measured at the **MDI**: the line side
  of the TX transformer, across the 100 Ω test load of §4.2. The die-side
  network of §4 is part of the test load, never of the device under test.
- **Differential voltage.** V(A) − V(B) of the pair, in volts. **Peak** is the
  magnitude of a single +1 or −1 symbol; **peak-to-peak** is twice that. A
  1.0 V peak MLT-3 signal is a 2.0 V peak-to-peak signal. Rows 9 and 14 are
  peak values.
- **Symbol amplitude.** The differential voltage sampled at the midpoint of a
  symbol that is held for at least three unit intervals (24 ns).
- **Rise and fall time.** Between 10 % and 90 % of the amplitude of the step
  being taken. MLT-3 steps are always between adjacent levels (0 ↔ +1 and
  0 ↔ −1), never +1 ↔ −1.
- **Unit interval (UI).** 8 ns at 125 MBd for 100BASE-TX; 100 ns at 10 Mb/s
  for 10BASE-T.
- **Ideal referral.** A row stated *at the MDI* is computed through the
  transformer model of §4.3; the transformer's turns-ratio tolerance is not
  included in an on-chip row (§4.5 lists what the external network adds).

## 3. Target table

Every row is for the block alone. The pad ring, ESD and package are the
integrator's. Test conditions name the external model of §4 and the method of
§6.

| # | Parameter | Target | Stretch | Test condition | Corner binding | Basis |
|---|---|---|---|---|---|---|
| 1 | Supply | 3.3 V ± 10 % (2.97–3.63 V), one rail for analog, digital and both transformer center taps | — | One source powers every rail; both device-side center taps sit at the analog supply potential | — (the range itself) | *PDK*: the 3.3 V devices are specified with Ioff at abs(Vds) = 3.63 V, i.e. VDD + 10 %. Same rail as every same-PDK sibling. [`DR-0001`](decision-records/DR-0001-target-spec.md) D1 resolves the draft's second range |
| 2 | Temperature | −40 °C to +125 °C, functional and verification | — | Every row over the matrix of row 3 | — | Fleet convention (−40/27/125 °C grid, `sim/harness/corners.py` defaults) |
| 3 | PVT and statistical matrix | M45 for every electrical row; M81 for resistor- and MIM-dependent rows (9, 14, 17, 20); 200-draw mismatch MC, 3σ, for statistical rows (9, 11, 14, 17, 18, 19) | — | §2.1, §2.2 | — | Harness defaults (`DEFAULT_SUPPLY_TOLERANCE` 0.10, `DEFAULT_TEMPERATURES_C`); resistor mismatch not modeled (§2.2) |
| 4 | Signaling modes | 100BASE-TX (125 MBd MLT-3, 4B/5B, NRZI, scrambler) and 10BASE-T (10 Mb/s Manchester), half and full duplex | — | Row 22's benches | — | *standard-derived*: 100BASE-TX = 4B/5B + NRZI + MLT-3 at 125 MBd (Wikipedia, Fast Ethernet); 10BASE-T uses Manchester coding |
| 5 | MAC interface | RMII Rev 1.2: 2-bit data, one 50 MHz REF_CLK, CRS_DV | MII pin-mux (16 signals) | Row 22's benches | — | *standard-derived*: RMII carries 2 bits per 50 MHz cycle on 7 signals versus MII's 16 (TI AN-1405 SNLA076A) |
| 6 | Management interface | MDC/MDIO, IEEE 802.3 Clause 22 (registers 0–6) | — | Row 22's benches; MDC 2.5–20 MHz | — | *standard-derived*: SMI compatible with Clause 22 (DP83822 §7.2); MDC range per DP83825I T4. Needed by row 7 |
| 7 | Auto-Negotiation | IEEE 802.3 Clause 28: FLP transmit and receive, base page, parallel detection; advertises 10BASE-T and 100BASE-TX, half and full duplex | — | Row 22's benches with the Clause 28 timers of §6.4 | — | *standard-derived*: Clause 28 is where twisted-pair auto-negotiation is defined (Wikipedia, Autonegotiation). Promoted from the draft's stretch column: [`DR-0001`](decision-records/DR-0001-target-spec.md) D5 |
| 8 | Reference clock | 50 MHz ± 50 ppm REF_CLK input, duty 35–65 % | 25 MHz reference input with a 50 MHz RMII clock output | Ideal CMOS source for every on-chip row (§4.6) | — | *standard-derived*: REF_CLK shall be 50 MHz ± 50 ppm, duty 35–65 % (AN-1405); ±50 ppm input tolerance (DP83825I). [`DR-0001`](decision-records/DR-0001-target-spec.md) D6 |
| 9 | 100BASE-TX TX differential peak voltage | 0.95–1.05 V peak (1.90–2.10 Vpp) at the MDI into 100 Ω, trimmed; 0.75–1.25 V untrimmed at the reset code | 0.98–1.02 V trimmed | IDLE traffic; symbol amplitude of the +1 and −1 levels; *trimmed* = the code row 10 selects for the corner | M81 + mismatch MC | *standard-derived*: 0.95/1.00/1.05 V (DP83848 VTPTD_100; DP83822 VOD 0.95/1/1.05 Vpeak; DP83825I 1.0 V; Wikipedia: +1 V, 0, −1 V). Draft's “1.0 Vpp” corrected to peak: [`DR-0001`](decision-records/DR-0001-target-spec.md) D2 |
| 10 | TX amplitude trim | 5 bits, range ≥ ±25 % of nominal, step ≤ 1.6 % | — | MDIO-controlled; both amplitude ranges of rows 9 and 14 | — | *engineering target*: ±25 % covers the kit's ±20 % sheet-resistance spread plus the reference's ±2 %; 32 steps over ±25 % give 1.56 % ([`DR-0001`](decision-records/DR-0001-target-spec.md) D8) |
| 11 | 100BASE-TX TX voltage symmetry | 98–102 % (magnitude of +1 level over magnitude of −1 level) | 99–101 % | Symbol amplitude, IDLE traffic | M45 + mismatch MC | *standard-derived*: ±2 % (DP83848 VTPTDsym); 98/100/102 % (DP83822 VODsym) |
| 12 | 100BASE-TX TX rise and fall time | 3.0–5.0 ns, 10 %–90 % of each 0 ↔ ±1 step; rise/fall mismatch ≤ 0.5 ns | 3.5–4.5 ns | MDI; §2.4 edge convention; mismatch = max − min over all edges in the pattern | M45 | *standard-derived*: 3/4/5 ns at 10 % and 90 % of the +1 or −1 amplitude; mismatch 500 ps (DP83848 T2.8.1); 3 ns < Tr, Tf < 5 ns (DP83822 §7.4.3.1.4) |
| 13 | 100BASE-TX TX jitter | ≤ 1.4 ns peak-to-peak transition jitter over ≥ 1000 UI of IDLE | ≤ 0.5 ns | MDI; transition instants at 50 % of the step against the ideal 8 ns grid, reference-frequency offset removed; ideal REF_CLK | M45 | *standard-derived*: 1.4 ns max (DP83848 T2.8.2). **confirm** the standard's measurement window |
| 14 | 10BASE-T TX differential peak voltage | 2.2–2.8 V peak (4.4–5.6 Vpp) at the MDI into 100 Ω, trimmed; 1.875–3.125 V untrimmed at the reset code | 2.4–2.6 V trimmed | 10BASE-T data and link pulses; symbol amplitude over ≥ 3 bit times of a constant level | M81 + mismatch MC | *standard-derived*: 2.2/2.5/2.8 V (DP83848 VTPTD_10); ±2.5 V (Wikipedia, Ethernet over twisted pair). Not in the draft: [`DR-0001`](decision-records/DR-0001-target-spec.md) D2 |
| 15 | 10BASE-T TX rise/fall time and jitter | Rise/fall ≤ 25 ns (10 %–90 %); jitter ≤ 5 ns | — | MDI; Manchester data at 10 Mb/s | M45 | *engineering target*: **confirm** against IEEE 802.3 Clause 14. Set from the 100 ns bit time and the half-bit 50 ns encoding interval |
| 16 | MDI return loss | ≥ 12 dB, 1–31.25 MHz, TX and RX pairs, with the reference network | ≥ 15 dB | S11 of the §4 network driven from the line side, pins modelled by the extracted front end | M45 | *engineering target*: **confirm** against the standard. The external ±1 % resistors dominate; the transformer alone is specified at 16 dB to 30 MHz (DP83822 Table 9-6) |
| 17 | 100BASE-TX RX cable reach and BER | BER ≤ 10⁻¹⁰ through the 100 m Cat 5 channel (semi-analytic, spec §6.1) | 120 m channel | §4.4 channel, §4.4 far-end source, §6.1 method; errors judged at the RMII interface | M81 + mismatch MC at the slicer | *engineering target*: the draft's row, method made explicit. 100 m is the standard segment length (Wikipedia). The 100 m channel attenuates 11.0 dB at the 31.25 MHz fundamental (Draka Cat 5e datasheet) |
| 18 | 100BASE-TX signal detect | Asserted within 1 ms for a compliant source through the 100 m channel; de-asserted within 350 µs for an input below 0.2 Vpp; never asserted by 10BASE-T link pulses | — | §4.4 channel; IDLE stream; amplitude measured at the RX pins | M45 + mismatch MC on the de-assert threshold | *standard-derived* for the timers and the de-assert threshold (DP83848 SDTHoff 200 mVpp, T2.21.1 1 ms, T2.21.2 350 µs). Assert is bound by stimulus: the datasheet's 1000 mVpp turn-on threshold exceeds what the 100 m channel delivers |
| 19 | 10BASE-T receiver | Zero errors in 2¹⁵ bits per corner for a compliant source through the 100 m channel; no carrier at or below 300 mVpp, carrier at or above 585 mVpp | — | §4.4 channel at 10 Mb/s; Manchester data | M45 + mismatch MC on the squelch threshold | *standard-derived* for the upper threshold (DP83848 VTH1 585 mV); 300 mVpp lower point is an *engineering target*: **confirm** against Clause 14 |
| 20 | CDR lock and tracking | Locks unaided at ±100 ppm bit-rate offset within 10 µs; tolerates 1.4 ns peak-to-peak input jitter | ±200 ppm, 5 µs | 100BASE-TX IDLE stream through the 100 m channel, bit rate offset by the reference; zero errors in 2¹⁵ bits after lock | M45 (loop filter on M81) | *engineering target*: ±100 ppm is two ±50 ppm references against each other (row 8); 1.4 ns is the worst compliant transmitter (row 13); the 10 µs is set against the millisecond link timers of rows 7 and 22. [`DR-0001`](decision-records/DR-0001-target-spec.md) D7 |
| 21 | RX elasticity | Absorbs ±100 ppm rate difference over a 1526-byte frame with no slip or drop inside the frame | — | RMII receive path; rate difference injected between the far-end source and REF_CLK | Digital corners | *engineering target*: 12,208 bit times at 100 ppm is 1.2 bits; slips are inserted or dropped only between frames |
| 22 | Digital protocol conformance | cocotb bit-exact: 4B/5B, scrambler, NRZI and MLT-3 (Clause 24); Manchester, link integrity and jabber (Clause 14); FLP (Clause 28); MDC/MDIO (Clause 22); RMII timing | — | §6.4 | Digital corners for timing | *standard-derived*: code groups and control codes (DP83822 Table 7-7), scrambler sync after 88 scrambled IDLE bits (DP83822 §7.4.3.1.2), RMII setup 4 ns / hold 2 ns and output delay 2–14 ns (AN-1405; DP83848 T2.24, T2.25), FLP and link timers (Wikipedia, Autonegotiation) |
| 23 | Active power (100BASE-TX) | ≤ 150 mW typical at 3.3 V | ≤ 95 mW | tt, 27 °C, 3.30 V; link up after auto-negotiation; transmitting IDLE; every block enabled; average supply current × 3.3 V; external network excluded. Worst corner reported, not bound | Nominal point; all M45 corners reported | *standard-derived* comparable: DP83825I 37.5 + 7.5 mA = 148.5 mW at 50 % traffic; DP83848 81 mA = 267 mW. Draft's row kept; [`DR-0001`](decision-records/DR-0001-target-spec.md) D11 budget |
| 24 | AREA | ≤ 1.20 mm² (top-cell bounding box) | ≤ 0.95 mm² | `klt economy` `bbox_area_mm2` on the DRC-clean, LVS-matched top-level GDS; hierarchical geometry bounding box of the top cell, every drawn layer, text never counted; no pad ring or sealring | — (not a PVT quantity) | *engineering target*: bottom-up budget of [`DR-0001`](decision-records/DR-0001-target-spec.md) D11. The draft's 0.75 mm² stretch is not supported by that budget and is replaced |
| 25 | AREA-EFF | `bbox_tightness` = 1.0; dead margins ≤ 10 µm per edge; largest empty region ≤ 10 % of the bounding box; utilization ≥ 0.40; economy-review verdict `pass` | Utilization ≥ 0.50 | One command on the same GDS: `klt economy --area-eff-require-bbox-tightness --area-eff-max-dead-margin-um 10 --area-eff-max-empty-region-fraction 0.10 --area-eff-min-utilization 0.40` | — | *engineering target* on the klayout-tools AREA-EFF convention: hard bounds on unambiguous waste, a calibrated utilization floor (0.40 is the low end of its 0.40–0.65 mixed-signal top-level range), and the judgment layer. [`DR-0001`](decision-records/DR-0001-target-spec.md) D11 |
| 26 | Device terminal voltages | Every 3.3 V-device terminal ≤ 3.63 V and every 6 V-device terminal ≤ 6.6 V, in every transient of the test condition | — | Driver and receive front end with the §4 network at row 14's maximum amplitude; line-side termination open, shorted, and ±20 %; transformer model corners of §4.3; every device terminal probed | M45 | *PDK*: Ioff specified at abs(Vds) = 3.63 V (3.3 V devices) and 6.6 V (6 V devices). The repository's standing discipline for this block |
| 27 | Electromigration | Every current path within the PDK's 125 °C limits: Metal1–Metal5 0.67 mA/µm unidirectional and 1.0 mA/µm bidirectional; contact and via 0.18 mA and 0.28 mA; MetalTop 5.37 mA/µm and 8.06 mA/µm | — | `klt power` EM verdict plus a hand check of the TX path at row 14's current | — (limits are already at 125 °C) | *PDK*: DRM tables 14.3 and 14.4 |

**Rows that bind the design.** Rows 12, 13 and 17 are expected to be the
hardest to meet: the 3.0 ns minimum edge and the 1.4 ns jitter both ride on the
clock multiplier and the driver, and the 100 m BER rides on the equalizer and
slicer offset. A verification plan addresses them first.

## 4. External models

Every analog bench uses these models. They are committed as files under
`sim/models/` by the first bench that needs one, and this section is what they
must contain.

### 4.1 Reference network

The network is the one TI publishes for its 10/100 twisted-pair interface
(DP83822 SNLS505H, Figure 9-2): two 1:1 transformers, one for TX and one for
RX; a 49.9 Ω ± 1 % resistor from each device-side line pin to that
transformer's device-side center tap; both center taps tied to the analog
supply with 0.1 µF at each. **The MDI termination is external.** This block
puts no termination resistor on chip: the kit's unsalicided poly resistors
spread ±20 %, which cannot hold a 100 Ω termination.

### 4.2 TX test load (rows 9–16)

Driver pins → 49.9 Ω ± 1 % to the device-side center tap at the analog
supply → TX transformer (§4.3) → line side: 100 Ω ± 1 % (two 49.9 Ω) across
the pair. The probe is across the line-side 100 Ω.

### 4.3 Transformer model (both transformers)

An ideal 1:1 transformer with these non-idealities. The minima and maxima
are the model corners: a bench runs the worst case in the direction that
hurts its row and says which it ran.

| Element | Value | Direction that hurts | Source grade |
|---|---|---|---|
| Turns ratio | 1:1, tolerance excluded from on-chip rows | — | *standard-derived*: ±2 % (DP83822 Table 9-6) |
| Magnetizing inductance (open-circuit) | 350 µH | low: droop and baseline wander | *engineering target*: representative of the transformer family TI lists (DP83822 Table 9-5); **confirm** against the chosen part's datasheet |
| Leakage inductance | 0.2 µH | high: edge slowing, overshoot | *engineering target*: **confirm** as above |
| Inter-winding capacitance | 50 pF | high: common-mode coupling | *engineering target*: **confirm** as above |
| Winding resistance | 0.7 Ω per winding | high: amplitude loss | *engineering target*: **confirm** as above |

With 100 Ω and 350 µH the transformer's high-pass corner is 45 kHz, a time
constant of 3.5 µs or 437 UI: this is what makes baseline wander a design
problem for the receive path.

### 4.4 Channel and far-end source (rows 17–21)

- **Channel**: 100 m of Cat 5. Characteristic impedance 100 Ω; propagation
  delay 530 ns over the 100 m; capacitance 52 pF/m; DC loop resistance
  0.188 Ω/m; attenuation α(f) = 1.84·√f + 0.023·f dB per 100 m with f in MHz,
  which fits the datasheet's points within 0.4 dB from 1 to 125 MHz (1.8,
  6.0, 11.0, 16.0, 20.7, 23.8 dB at 1, 10, 31.25, 62.5, 100, 125 MHz).
  *Standard-derived* from the Draka SuperCat 5 24 Cat 5e datasheet (22 July
  2009). Connectors and pair-to-pair crosstalk are not modelled: **confirm**
  whether the standard's reference link includes them before a record relies
  on that exclusion. The stretch channel is the same model at 120 m.
- **Far-end source**: an ideal MLT-3 voltage source per the transmit rows —
  1.0 V ± 5 % peak, 3–5 ns edges, jitter per row 13 — behind the 100 Ω of its
  own network, through its own transformer model.
- **What the receiver sees**: the 100 m channel attenuates the 31.25 MHz
  fundamental by 11.0 dB, so a 1.0 V peak source arrives at about 0.28 V
  peak. The equalizer restores this; the slicer offset and noise set row 17.

### 4.5 What the external network adds

An on-chip row is met at the MDI through an ideal transformer and ±1 %
resistors. The deployed link also carries the transformer's ±2 % turns ratio
and the resistors' ±1 %: an untrimmed system budget of about ±3 %, to be
added to rows 9 and 11 by the integrator, not by this block.

### 4.6 Reference clock source

An ideal 50 MHz CMOS source with 35–65 % duty for on-chip rows. The reference
the block must tolerate is ±50 ppm with 1.75 ns jitter accumulated over
100,000 cycles (DP83825I input clock tolerance).

## 5. Interface

| Port | Direction | Meaning |
|---|---|---|
| `ref_clk` | in | RMII REF_CLK: 50 MHz ± 50 ppm, duty 35–65 % (row 8) |
| `rst_n` | in | Asynchronous reset, active low |
| `mdc`, `mdio` | in, bidirectional | Clause 22 management (row 6) |
| `txd[1:0]`, `tx_en` | in | RMII transmit, sampled on the `ref_clk` rising edge |
| `rxd[1:0]`, `crs_dv`, `rx_er` | out | RMII receive, launched on the `ref_clk` rising edge |
| `txp`, `txn` | out (analog) | 100BASE-TX and 10BASE-T line driver outputs |
| `rxp`, `rxn` | in (analog) | Receive front-end inputs, high impedance (§4.1) |
| `avdd`, `vdd`, `vss` | power | One 3.3 V ± 10 % rail; `avdd` also feeds both center taps off chip |

That is 15 signal-level pads, 11 digital and 4 analog, plus 3 power pads. The
pad table is the integrator's. The pin contract between the digital and analog
halves is fixed by a later record when the first netlist exists.

## 6. Verification and signoff

### 6.1 BER method (row 17)

A bit error rate of 10⁻¹⁰ cannot be shown by counting errors in a transient
simulation: 10¹⁰ unit intervals is 80 s of simulated time. The claim is made
in two parts.

1. **Semi-analytic BER.** At each corner of row 17's matrix, with the §4.4 source and
   channel, the equalizer and slicers are simulated over the pattern set of
   §6.2. From the waveform at the CDR sampling phase the bench takes
   V_eye = the smallest vertical distance, over every UI of every pattern,
   between the nearest signal level and the slicing threshold it must cross.
   From a noise analysis at the same corner it takes σ_n = the RMS noise at
   the slicer input over the slicer's noise bandwidth. It reports
   BER_est = Q(V_eye / σ_n), with Q the standard normal tail. **Pass requires
   V_eye / σ_n ≥ 6.36, i.e. Q ≤ 10⁻¹⁰, at every corner**, with V_eye taken
   over the worst pattern of the set. The timing eye at the
   sampling phase is treated the same way with the recovered clock's RMS
   jitter, and the smaller of the two margins decides the row.
2. **Direct-count consistency check.** The same runs are checked bit by bit
   at the RMII interface for zero errors over at least 2¹⁵ = 32,768 UI per
   corner. Zero errors in 32,768 bits gives a 95 % upper confidence bound of
   9 × 10⁻⁵ on the true BER: this check proves the receiver is decoding, and
   it is never reported as demonstrating 10⁻¹⁰.

**Confidence criterion.** The 10⁻¹⁰ figure is the semi-analytic estimate
under the worst-case rule of §2.3: no averaging across corners, no
typical-case σ. A record states N for the mismatch runs, the noise-analysis
settings, and the pattern set length.

### 6.2 Pattern set

IDLE (scrambled ones), scrambled frames of pseudo-random nibbles, and the
DC-heavy code-group sequences that maximise baseline wander and intersymbol
interference: long runs of the /I/ code group and alternating /J/ /K/.
Each pattern runs for at least 2¹⁴ UI per corner for the eye and 2¹⁵ UI for
the direct count.

### 6.3 Trim rows (9, 10, 14)

For each corner the bench finds the trim code whose amplitude lands nearest
the nominal and scores the row at that code. Separately it verifies that the
reset code's amplitude lies inside the trim range at every corner, so that a
valid code exists everywhere. No trim is calibrated against an external
standard: its step and range are ratio-defined on chip (row 10).

### 6.4 Digital rows (5, 6, 7, 21, 22)

cocotb with Icarus, bit-exact against a golden model: 4B/5B code groups
including /J/, /K/, /T/, /R/, /I/ and /H/; the 11-bit scrambler with its
synchronisation rule; MLT-3 sequencing; Manchester coding and the 10BASE-T
start-of-frame; normal link pulse and FLP timing (100 ns nominal pulse width,
125 µs clock-pulse spacing ± 14 µs with data pulses at 62.5 µs, 17 to 33
pulses per burst, 16 ms ± 8 ms burst period, acknowledge after three identical
link code words, 50–150 ms link-failure window); jabber timers; Clause 22
read and write frames; RMII setup, hold and output delay at the digital
corners. Static timing at the 3.3 V library corners covers the RMII and
MDIO timing.

### 6.5 Signoff

Signoff requires: DRC and LVS clean on the extracted top level; every row
of §3 scored pass or fail on that netlist over its full matrix and indexed in
`sim/spec-coverage.md`; rows 24 and 25 from `klt economy` on the same GDS;
row 27 from `klt power`. Layout hygiene is a signoff condition regardless of
PVT.

## 7. Public sources and comparables

All read on 2026-12-15.

| Source | What this specification takes from it |
|---|---|
| TI DP83848J/H/K/M/T datasheet, SNLS250E (2008, rev. 2015), §5.5, §5.6, Table 7-4 | 100M transmit voltage 0.95/1/1.05 V and symmetry ±2 %; 10M transmit voltage 2.2/2.5/2.8 V; tR/tF 3–5 ns and 500 ps mismatch; transmit jitter 1.4 ns; signal-detect thresholds and timers; 10BASE-T receive threshold 585 mV; 81 mA at 100 Mb/s; magnetics requirements |
| TI DP83822 datasheet, SNLS505H (2016, rev. July 2026), §6.3, §6.5, §7.4.3, §9.2.1, §9.4.1.3 | VOD 0.95/1/1.05 Vpeak and symmetry 98–102 %; current-mode driver with the center tap at the analog supply; Figure 9-2 reference network; Table 9-5 transformer list; Table 9-6 transformer specification; 4B/5B table and scrambler synchronisation |
| TI DP83825I datasheet, SNLS638C (2018, rev. April 2026), §5.5, §5.6, Table 8-5 | 100BASE-TX differential output 1.0 V; ±50 ppm input clock tolerance and 1.75 ns jitter tolerance; 148.5 mW at 50 % traffic; transformer electrical specification |
| TI AN-1405 SNLA076A, DP83848 RMII mode | REF_CLK 50 MHz ± 50 ppm, duty 35–65 %; 7 signals against MII's 16; RMII setup and hold |
| Wikipedia, *Ethernet over twisted pair*; *Fast Ethernet*; *Autonegotiation* | 10BASE-T ±2.5 V; 100BASE-TX +1/0/−1 V; 100 m segment; 4B/5B + NRZI + MLT-3 at 125 MBd; Clause 28 FLP and link-integrity timing; parallel detection assumes half duplex |
| Draka SuperCat 5 24 Cat 5e datasheet (22 July 2009) | Impedance, delay, capacitance, loop resistance and attenuation of the §4.4 channel |
| `google/gf180mcu-pdk`: `docs/analog/spice/elec_specs`, `docs/physical_verification/design_manual` tables; `sm141064.ngspice` | Device voltage grades, sheet resistances, standard-cell library corners, metal rules, electromigration limits |

**Commercial comparables.** Every 10/100 twisted-pair PHY datasheet read for
this draft — DP83848, DP83822, DP83825I — implements both modes with
auto-negotiation and a Clause 22 management interface, sources 1.0 V peak
MLT-3, and (where a power figure is given) draws 150 to 270 mW. Rows 4 to 9,
11 to 14 and 23 put this block at that baseline; rows 24 and 25 are where an
open PDK with 5.04 µm standard-cell rows cannot follow a 40 nm part.

## 8. Disposition of the README draft rows

| Draft row | Outcome | Row |
|---|---|---|
| Supply 3.3 V ± 10 % | Kept; the second range in the issue (3.0–3.6 V) is not adopted | 1 |
| Modes 100BASE-TX and 10BASE-T | Kept; 10BASE-T now has transmit and receive rows | 4, 14, 15, 19 |
| MAC interface RMII / MII | RMII is the target, MII the stretch | 5 |
| Auto-Negotiation (stretch) | Promoted to target; management interface added | 6, 7 |
| TX swing and rise/fall | “1.0 Vpp” corrected to 1.0 V peak; symmetry, jitter and trim rows added | 9–13 |
| RX cable reach and BER | Kept; method, channel and confidence criterion defined | 17 |
| Clock / data recovery | ±100 ppm kept as the tracked bit-rate offset; lock time and jitter tolerance added; reference clock row added | 8, 20, 21 |
| Active power ≤ 150 mW, stretch ≤ 95 mW | Kept; test condition defined | 23 |
| Area ≤ 1.20 mm², stretch ≤ 0.75 mm² | Target kept and derived; stretch replaced by 0.95 mm²; AREA-EFF row added | 24, 25 |
| (not in the draft) | Device terminal voltages, electromigration, MDI return loss, digital conformance, PVT matrix | 3, 15, 16, 22, 26, 27 |
