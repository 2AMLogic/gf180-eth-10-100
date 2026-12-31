# Target specification: 10/100BASE-TX Ethernet PHY (gf180mcu)

- **Status**: proposed — DUT-backed evidence pending.
- **Date**: 2026-12-15 (issue #1)
- **PDK**: gf180mcu, open_pdks `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (variant
  `gf180mcuD`) for every device figure quoted here
- **Decision record**: [`decision-records/DR-0001-target-spec.md`](decision-records/DR-0001-target-spec.md)
- **Replaces**: the draft table that stood in `README.md` from the repository's
  first commit (per-row disposition in §8)

These are proposed design targets. The block has a harness and a pinned PDK.
Collect the DUT-backed evidence in §6.5 before preparing the ratifying
commit. That commit requires independent EE and market reviews, operator
approval and a green `2am/ratification` check before merge.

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

Every analog electrical row is verified over **M45**, the fleet's standard grid:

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

Digital timing uses the available standard-cell corners
(`tt_025C_3v30`, `ff_n40C_3v60`, `ff_125C_3v60`, `ss_n40C_3v00`,
`ss_125C_3v00`) and endpoint coverage at 2.97 V and 3.63 V. Characterize
early and late cell arcs, transition tables and sequential timing constraints
at both endpoints for the relevant process and temperature extremes.
Run setup and hold STA with endpoint libraries or validated early and late
bounds across the supply range. Bounds must cover the path's actual
slew/load domain and both data and clock arcs, with transistor-level
characterization as evidence. The shipped libraries cover 3.00–3.60 V.

### 2.2 Statistical rows

Use local mismatch (`sw_stat_mismatch=1`, `sw_stat_global=0`) for 200 draws
at **each point of the row's own M45 or M81 matrix**. Hold each draw's
device offsets and seed stream common across points for the same simulated
unit. Report the empirical distribution, sample extrema, mean and standard
deviation, and check both applicable sides of mean ± 3σ at each point.
For approximately normal draws, the relative standard error of the
sample standard deviation is about 5 % at N = 200. Qualify the shape of
the tails before using a Gaussian extrapolation.

The PDK resistor subcircuits set `mis_r=0`. For each statistical result
sensitive to resistor ratios, perturb the affected ratios over a
deterministic, layout-specific mismatch envelope supported by foundry or
test-structure data. Record the ratio bounds, their provenance, and the
worst shift at each corner, including adverse combinations. Check the
3σ result with that shift. A missing bound leaves the affected row open.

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
- **100BASE-TX amplitude.** Sample each polarity at the midpoint of the
  third UI of a level held for at least three UI in scrambled IDLE, and
  include the short levels in the edge and jitter tests.
- **10BASE-T amplitude.** For Manchester data, sample 25 ns after each
  half-bit boundary, including the 50 ns minimum plateaus. Score both
  polarities separately. For NLP and FLP, score the driven lobe at
  50 ns into each nominal 100 ns pulse. Characterize the pulse edges,
  overshoot and tail separately.
- **Rise and fall time.** Use 10 % and 90 % of the step between adjacent
  levels. MLT-3 steps are 0 ↔ +1 and 0 ↔ −1.
- **Unit interval (UI).** 8 ns at 125 MBd for 100BASE-TX and 100 ns per
  10BASE-T data bit.
- **Magnetics.** MDI bounds include the transformer and tolerances of
  §4.2–§4.3. Use die-side probes where a row names the RX pins or a device
  terminal.

## 3. Target table

Every row is for the block alone. The pad ring, ESD and package are the
integrator's. Test conditions name the external model of §4 and the method of
§6.

| # | Parameter | Target | Stretch | Test condition | Corner binding | Basis |
|---|---|---|---|---|---|---|
| 1 | Supply | 3.3 V ± 10 % (2.97–3.63 V), one rail for analog, digital and both transformer center taps | — | One source powers every rail; both device-side center taps sit at the analog supply potential | — (the range itself) | *PDK*: the 3.3 V devices are specified with Ioff at abs(Vds) = 3.63 V, i.e. VDD + 10 %. Same rail as every same-PDK sibling. [`DR-0001`](decision-records/DR-0001-target-spec.md) D1 resolves the draft's second range |
| 2 | Temperature | −40 °C to +125 °C, functional and verification | — | Every row over the matrix of row 3 | — | Fleet convention (−40/27/125 °C grid, `sim/harness/corners.py` defaults) |
| 3 | PVT and statistical matrix | M45 for analog rows; M81 for rows 9, 10, 14, 17, 20, 26; 200-draw mismatch MC, 3σ, at every point for rows 9, 10, 11, 14, 17, 18, 19 | — | §2.1, §2.2; digital timing includes both supply endpoints | — | Harness M45 defaults; M81, mismatch and endpoint coverage are engineering requirements |
| 4 | Signaling modes | 100BASE-TX (125 MBd MLT-3, 4B/5B, NRZI, scrambler) and 10BASE-T (10 Mb/s Manchester), half and full duplex | — | Row 22's benches | — | *standard-derived*: 100BASE-TX = 4B/5B + NRZI + MLT-3 at 125 MBd (Wikipedia, Fast Ethernet); 10BASE-T uses Manchester coding |
| 5 | MAC interface | RMII Rev 1.2: 2-bit data, one 50 MHz REF_CLK, CRS_DV | MII pin-mux (16 signals) | Row 22's benches | — | *standard-derived*: RMII carries 2 bits per 50 MHz cycle on 7 signals versus MII's 16 (TI AN-1405 SNLA076A) |
| 6 | Management interface | MDC/MDIO, IEEE 802.3 Clause 22 (registers 0–6) | — | Row 22's benches; MDC 2.5–20 MHz | — | *standard-derived*: SMI compatible with Clause 22 (DP83822 §7.2); MDC range per DP83825I T4. Needed by row 7 |
| 7 | Auto-Negotiation | IEEE 802.3 Clause 28: FLP transmit and receive, base page, parallel detection; advertises 10BASE-T and 100BASE-TX, half and full duplex | — | Row 22's benches with the Clause 28 timers of §6.4 | — | *standard-derived*: Clause 28 is where twisted-pair auto-negotiation is defined (Wikipedia, Autonegotiation). Promoted from the draft's stretch column: [`DR-0001`](decision-records/DR-0001-target-spec.md) D5 |
| 8 | Reference clock | 50 MHz ± 50 ppm REF_CLK input, duty 35–65 % | 25 MHz reference input with a 50 MHz RMII clock output | §4.5 clock-input test at both frequency and duty-cycle endpoints, with and without injected jitter | — | *standard-derived*: REF_CLK shall be 50 MHz ± 50 ppm, duty 35–65 % (AN-1405); ±50 ppm input tolerance (DP83825I). [`DR-0001`](decision-records/DR-0001-target-spec.md) D6 |
| 9 | 100BASE-TX TX differential peak voltage | 0.95–1.05 V peak (1.90–2.10 Vpp for symmetric levels) at the MDI into 100 Ω from the first transmission | 0.98–1.02 V peak | Both polarities in scrambled IDLE (§2.4); §4.2–§4.3 and row 10's provisioned code | M81 + mismatch MC | *standard-derived*: DP83848 VTPTD_100, DP83822 VOD and LAN8720A Table 5-5. [`DR-0001`](decision-records/DR-0001-target-spec.md) D2 |
| 10 | TX amplitude trim | Two independent monotonic 6-bit codes; correction range ≥ ±40 % of nominal and step ≤ 1.6 % of nominal in each mode; TX disabled until provisioned. The current reference behind them carries one 5-bit code per calibrated unit (`rtrim`, §6.3) | — | Sweep all codes into the nominal §4.2 load with the block's own reference at its provisioned code, then qualify the same provisioned pair over §6.3; check reset and first transmission | M81 + mismatch MC | *engineering target*: an 80 % span over 63 intervals averages 1.270 %; range and provisioning in DR-0001 D8; the reference code in DR-0006 (proposed) |
| 11 | 100BASE-TX TX voltage symmetry | 98–102 % (magnitude of +1 level over magnitude of −1 level) | 99–101 % | Symbol amplitude, IDLE traffic | M45 + mismatch MC | *standard-derived*: ±2 % (DP83848 VTPTDsym); 98/100/102 % (DP83822 VODsym) |
| 12 | 100BASE-TX TX rise and fall time | 3.0–5.0 ns, 10 %–90 % of each 0 ↔ ±1 step; rise/fall mismatch ≤ 0.5 ns | 3.5–4.5 ns | MDI; §2.4 edge convention; mismatch = max − min over all edges in the pattern | M45 | *standard-derived*: 3/4/5 ns at 10 % and 90 % of the +1 or −1 amplitude; mismatch 500 ps (DP83848 T2.8.1); 3 ns < Tr, Tf < 5 ns (DP83822 §7.4.3.1.4) |
| 13 | 100BASE-TX TX jitter | ≤ 1.4 ns peak-to-peak transition jitter over one 2047-UI scrambled-IDLE cycle | ≤ 0.5 ns | §4.2–§4.3; one full 11-bit scrambler period after settling, including both polarities and all transition classes; score separately over the §6.2 traffic patterns. At 50 % of each step, subtract the fitted 8 ns timing grid and take max − min of the residuals | M45 | *engineering target* for the pattern and window. DP83848 T2.8.2 and LAN8720A Table 5-5 list 1.4 ns; equivalence of the test windows remains open |
| 14 | 10BASE-T TX differential peak voltage | 2.2–2.8 V peak (4.4–5.6 Vpp for symmetric data) at the MDI into 100 Ω from the first transmission | 2.4–2.6 V peak | §2.4 data and NLP/FLP windows; §4.2–§4.3 and row 10's provisioned code | M81 + mismatch MC | *standard-derived* for data amplitude: DP83848 VTPTD_10 and LAN8720A Table 5-6. Pulse sampling is an engineering test |
| 15 | 10BASE-T TX rise/fall time and jitter | Rise/fall ≤ 25 ns (10 %–90 %); jitter ≤ 5 ns peak-to-peak | — | Manchester all-zero, all-one, alternating and pseudorandom 1024-bit payloads at the MDI; measure 50 % crossings against the 50 ns half-bit grid and remove frequency offset. Capture NLP/FLP separately for Clause 14/28 waveform checks | M45 | *engineering screening limits*; no matching limits verified. Clause 14 mask and fixture are required for conformance |
| 16 | MDI return loss | ≥ 12 dB, 1–31.25 MHz, TX and RX pairs, with the reference network | ≥ 15 dB | Sweep differential Sdd11 at the MDI normalized to 100 Ω; the complete powered port includes the extracted front end and §4.3 magnetics, with the opposite port terminated. Check RX active and TX quiescent states, and report the minimum over the swept band | M45 | *engineering screening limit*; a complete Clause 14/TP-PMD PHY mask remains to be confirmed. DP83822 Table 9-6 specifies the transformer |
| 17 | 100BASE-TX RX cable reach and BER | Modeled RMII BER ≤ 10⁻¹⁰ through 100 m of Cat 5, excluding connectors and crosstalk | 120 m channel | §4.4 launch/channel and §6.1 joint timing and voltage method at the recovered phase; count payload bits at RMII | M81 + mismatch MC at the slicer | *engineering target*: Draka Cat 5e attenuation fit; connector and crosstalk exclusions limit the claim to the modeled channel |
| 18 | 100BASE-TX signal detect | Asserts within 1 ms on minimum-launch 100BASE-TX IDLE through 100 m and on 0.50 Vpp IDLE at the RX pins; de-asserts within 350 µs below 0.20 Vpp; ignores 10BASE-T link pulses | — | §4.4 channel and direct-pin IDLE at rail common mode. Time assertion from the first valid IDLE at the RX pins and de-assertion from the last valid IDLE before the step below threshold. Apply minimum-launch data and §4.4 link pulses as separate stimulus cases | M45 + mismatch MC | *engineering target* for weak-input assertion. DP83848 SDTHon is 1.0 Vpp; SDTHoff and T2.21 supply the off threshold and timer references |
| 19 | 10BASE-T receiver | Zero errors in 2¹⁵ RMII payload bits per corner through 100 m; rejects excursions within ±300 mV and recognizes valid Manchester at ±585 mV differential peak at the RX pins | — | §4.4 10BASE-T source and direct-pin Manchester at both polarities. Check no carrier for valid timing at the lower amplitude and for either sign of isolated 25 ns noise pulses up to 585 mV. Check carrier and correct decode for valid Manchester at the upper amplitude | M45 + mismatch MC | LAN8720A §3.1.4.1 and Table 5-6 use differential voltage levels; DP83848 VTH1 is 585 mV at the PMD input. Symmetric ±300/585 mV signals are 600/1170 mVpp |
| 20 | CDR lock and tracking | Locks unaided at ±100 ppm bit-rate offset within 10 µs; tracks 1.4 ns peak-to-peak sinusoidal input jitter over 1 kHz–10 MHz | ±200 ppm, 5 µs | §6.2 acquisition and jitter sweep through the §4.4 channel; correct alignment and zero errors in 2¹⁵ RMII payload bits after lock | M81 | *engineering target*: references at opposite ±50 ppm extremes; acquisition, jitter band and error criterion require a CDR bench. No equivalent published receiver limit verified |
| 21 | RX elasticity | Absorbs ±100 ppm rate difference over a 1526-byte frame with no slip or drop inside the frame | — | RMII receive path; rate difference injected between the far-end source and REF_CLK | Digital corners with endpoint coverage (§2.1) | *engineering target*: 12,208 bit times at 100 ppm is 1.2 bits; slips are inserted or dropped only between frames |
| 22 | Digital protocol conformance | cocotb bit-exact: 4B/5B, scrambler, NRZI and MLT-3 (Clause 24); Manchester, link integrity and jabber (Clause 14); FLP (Clause 28); MDC/MDIO (Clause 22); RMII timing | — | §6.4 | Digital corners with endpoint coverage (§2.1) | *standard-derived*: code groups and control codes (DP83822 Table 7-7), scrambler sync after 88 scrambled IDLE bits (DP83822 §7.4.3.1.2), RMII setup 4 ns / hold 2 ns and output delay 2–14 ns (AN-1405; DP83848 T2.24, T2.25), FLP and link timers (Wikipedia, Autonegotiation) |
| 23 | Active system power | 100BASE-TX ≤ 150 mW typical at 3.3 V; report 10BASE-T power at the same supply | 100BASE-TX ≤ 95 mW | tt, 27 °C, 3.30 V; negotiated full duplex, RMII follower, 50 % offered traffic in each direction including IDLE between frames. Sum both die rails and both transformer center-tap supply branches without double counting; also report linked idle and worst M45 power in both modes | Nominal bound; all M45 corners reported | *engineering target*: DP83825I §5.5 has 135.3 mW at 50 % traffic in its power-optimized follower mode with 3.3 V I/O. DR-0001 D11 gives both budgets |
| 24 | AREA | ≤ 1.20 mm² (top-cell bounding box) | ≤ 0.95 mm² | `klt economy` `bbox_area_mm2` on the DRC-clean, LVS-matched top-level GDS; hierarchical geometry bounding box of the top cell, every drawn layer, excluding text, pad ring and sealring | — | *engineering target*: D11 gives a first-order budget and outstanding area gap. No comparable public padless macro footprint verified |
| 25 | AREA-EFF | `bbox_tightness` = 1.0; dead margins ≤ 10 µm per edge; largest empty region ≤ 10 % of the bounding box; utilization ≥ 0.40; economy-review verdict `pass` | Utilization ≥ 0.50 | One command on the same GDS: `klt economy --area-eff-require-bbox-tightness --area-eff-max-dead-margin-um 10 --area-eff-max-empty-region-fraction 0.10 --area-eff-min-utilization 0.40` | — | *engineering target* on the klayout-tools AREA-EFF convention: hard bounds on unambiguous waste, a calibrated utilization floor (0.40 is the low end of its 0.40–0.65 mixed-signal top-level range), and the judgment layer. [`DR-0001`](decision-records/DR-0001-target-spec.md) D11 |
| 26 | Device terminal voltages and junction bias | Signed VGS, VGD, VGB, VDS, source/body and drain/body biases stay within each device's applicable PDK operating and reliability limits | — | TX fault and reset cases plus the powered RX maximum-launch short-link test in §6.6. Record signed extrema, excursion duration and junction current | M81 | *PDK*: design manual §14.1 and per-device electrical specs. D10 defines conservative gate and drain limits |
| 27 | Electromigration | Every current path within its PDK 125 °C limit for metal thickness, contact/via type and current direction | — | `klt power` plus a branch-by-branch check using extracted current waveforms in both modes, including load faults and the maximum allowed trim | 125 °C junction; worst current over supply, process and §4 network | *PDK*: DRM tables 14.3 and 14.4; D10 gives the 130 mA provisional sizing check |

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
supply with 0.1 µF at each. **The MDI termination is external.** The ±1 %
external resistors follow the published reference network and set a known
resistive load for the broadband powered-port Sdd11 test in row 16. A purely
resistive 80 Ω termination against 100 Ω gives 19.1 dB return loss at DC.
Broadband return loss also depends on the die and package parasitics and
the transformer (DR-0001 D9).

### 4.2 TX test loads and MDI probe (rows 9–16)

Keep both 49.9 Ω ± 1 % device-side resistors and the bypassed center tap in
the circuit. Rows 9–15 use a separate 100 Ω ± 1 % differential line-side
load and probe directly across it. Row 16 substitutes the 100 Ω differential
network-analyzer port for that load. Use the same nonideal transformer and
tolerance matrix for all scored conditions. Sweep independent endpoint
combinations for the two back-termination resistors, the load and all
transformer parameters, plus nominal. Interior worst cases found in
sensitivity analysis also apply.

### 4.3 Transformer model (both transformers)

Use a center-tapped primary with a common ideal core, secondary-to-primary
voltage ratio n, full-primary magnetizing inductance across the winding,
series leakage split evenly between primary leads, and series DC resistance
split evenly between each winding's leads. Model the interwinding
capacitance as two equal capacitors between corresponding ends. Values
other than turns ratio are provisional engineering envelopes for the
reference network. The selected production part must fit the modeled
envelope or be requalified with its measured model.

| Element | Nominal | Verification limits |
|---|---|---|
| Secondary-to-primary turns ratio n | 1.00 | 0.98–1.02 (DP83822 Table 9-6) |
| Full-primary magnetizing inductance | 350 µH | 280–500 µH |
| Total primary-referred leakage inductance | 0.2 µH | 0.1–0.3 µH |
| Total interwinding capacitance | 50 pF | 25–75 pF |
| DC resistance per winding | 0.7 Ω | 0.4–1.0 Ω |

Record the differential insertion response and droop of the loaded
transformer. With an idealized matched 100 Ω source and load, 350 µH sees
about 50 Ω and gives a first-order pole near 23 kHz (7 µs). The TX current
estimate in DR-0001 D8 uses ideal coupling for a lower-order calculation.
Bench scoring uses the full model.

### 4.4 Channel and far-end sources (rows 17–21)

- **Channel:** 100 m of Cat 5. Characteristic impedance 100 Ω; propagation
  delay 530 ns; capacitance 52 pF/m; DC loop resistance 0.188 Ω/m.
  Attenuation α(f) = 1.84·√f + 0.023·f dB per 100 m with f in MHz fits
  the Draka SuperCat 5 24 Cat 5e points to within 0.4 dB over 1–125 MHz.
  Use a passive distributed model fitted to the delay, attenuation and DC
  resistance, with a causal response through the occupied band. At lower
  frequencies extend it using the DC resistance and capacitance. The
  stretch channel scales length to 120 m. Connectors and crosstalk are
  excluded.
- **Launch convention:** use a Thevenin source with a 100 Ω differential
  series impedance referenced at the far-end MDI, where the transmit
  waveform is defined after its transformer. Calibrate each waveform into
  100 Ω at that plane before connecting the channel. The ideal open-circuit
  voltage amplitude is twice the loaded value. Use the DUT's RX transformer
  and termination at the near end.
- **100BASE-TX:** nominal loaded launch 1.00 V peak, endpoints 0.95 and
  1.05 V peak; MLT-3 and 3–5 ns edges. Use row 13's timing convention
  and row 20's jitter injection as applicable. An 11 dB loss at 31.25 MHz
  gives about 0.28 V peak for a 1.0 V spectral component before the near-end
  transformer. The actual waveform and pin voltage come from the channel
  simulation.
- **10BASE-T:** nominal loaded launch 2.50 V peak, endpoints 2.20 and
  2.80 V peak; use Manchester data and separate 100 ns NLP/FLP templates
  at the applicable cadence (§6.4). Exercise both polarities and row 15's
  edges. The direct-pin threshold tests in rows 18–19 bypass the channel
  and magnetics and use the RX pin voltage itself as the stimulus reference.

### 4.5 Reference clock source

For other on-chip benches, use an ideal 50 MHz CMOS source with duty in the
35–65 % range unless the test specifies otherwise.

For row 8, drive REF_CLK at 49.9975 MHz and 50.0025 MHz (−50 and +50 ppm),
each at 35 % and 65 % duty. Run each combination with a clean clock and
with sinusoidal jitter. For cycle index k starting at zero and endpoint
frequency f, set the rising edge to k/f + 0.875 ns × sin(2πk/100,000).
Place the falling edge at the specified duty fraction of the interval to
the next rising edge. Measure rising edges at 50 % input swing. Over
100,000 consecutive cycles, subtract k/f from each rising-edge time and
take the maximum residual minus the minimum. The resulting 1.75 ns
peak-to-peak time-interval error is an engineering stimulus based on the
DP83825I input jitter tolerance.

Start each run with the selected clock applied. In both Ethernet modes,
check row 22's RMII timing against the applied REF_CLK edges and compare
at least 2¹⁵ RMII payload bits after link acquisition, with zero wrong,
missing or extra bits. Observe at least 100,000 cycles after acquisition
in every run. In 100BASE-TX, also apply row 20's lock criterion and check
for loss of lock during observation. Until that bench exists, row 8's
tolerance remains unexercised.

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

Use the channel and launch conditions of §4.4 for both checks.

1. **Modeled RMII BER.** At each corner and mismatch point, use the
   equalized waveform and actual recovered sampling phase for each UI.
   Model the joint distribution of timing offset Δt and slicer voltage
   noise. For both slicers, evaluate the probability of crossing a
   decision threshold on V(t_sample + Δt) with the noise distribution
   conditional on Δt. Include phase quantization, deterministic jitter,
   offset, pattern-dependent ISI and correlations. Integrate over the
   timing distribution and use a union bound for multiple slicer
   crossings if their dependence is unknown. Record the joint model,
   assumptions, margins and uncertainties. Independent voltage-only and
   timing-only tails cannot substitute for this calculation.
2. **Error propagation and pass criterion.** Trace slicer errors through
   MLT-3, NRZI, descrambling, 4B/5B, alignment and the RMII receive
   buffer. Bound the expected wrong, missing or extra payload bits per
   transmitted payload bit, including recovery after an error burst,
   slips and lost frames. A conservative method charges each decision
   error for every payload bit it could corrupt in a validated recovery
   window and sums the weighted error probabilities, plus an independent
   bound for loss of lock or slips outside that window. Apply the
   worst supported pattern and the §2.2 mismatch bound at each corner.
   The modeled upper bound must be ≤ 10⁻¹⁰. An unbounded failure class
   leaves the row open.
3. **Direct-count consistency check.** Compare at least 32,768 transmitted
   payload bits per corner with the corresponding RMII output, with
   zero wrong, missing or extra bits. Report the payload denominator
   and elapsed line UI separately. With independent trials the zero-error
   95 % upper bound is about 9.2 × 10⁻⁵. For correlated errors report
   the raw count and modeled results with their own assumptions.

### 6.2 Pattern set and CDR stimuli

Use scrambled IDLE and legal frames with pseudorandom, constant and
alternating payloads, including legal delimiter sequences and interpacket
gaps. Record the scrambler seed, packet lengths, and the patterns selected
for worst-case baseline wander and intersymbol interference. Use at least
2¹⁴ UI per pattern for the eye and the payload count of §6.1 for the
direct check.

For row 20, start unlocked. Sweep both signs of the rate offset up to the
limit and all initial phase bins, including halfway between adjacent phase
choices. First acquire with no injected jitter. Score lock at the first
correctly aligned receive sequence that remains aligned for at least 256 UI
and is followed by a correctly decoded frame. Measure 10 µs from the first
valid IDLE at the RX pins. For tracking, inject 0.7 ns × sin(2πft + φ) as
edge-time displacement at the far-end MDI. Sweep 1, 2 and 5 points per
decade from 1 kHz to 10 MHz, plus the loop bandwidth and any observed
peaking frequency. Run for at least ten jitter periods and 2¹⁵ transmitted
payload bits at each point. Check no loss of lock, slips or payload errors.

### 6.3 Trim rows (9, 10, 14)

The assembled PHY uses one factory-measured code per speed. With the
board isolated from a live link and attached to the §4.2 fixture, sweep
both polarities and select the code closest to 1.00 V or 2.50 V that
keeps both polarities within that speed's guard-banded window. The
fixture's calibration mode is separate from normal link operation.
Derive the production guard bands from characterized drift over voltage,
temperature, load and measurement uncertainty. Record the selected
pair (with, under DR-0006 (proposed), the reference code `rtrim`, the third
field), board identity and magnetics configuration in host-side nonvolatile
memory. A board without a qualified pair stays disabled.

On reset, Clause 22 MDIO is accessible while the line driver and link
pulse sequencer are disabled. Host firmware validates the calibration
record, writes the three fields (the 100BASE-TX amplitude code, the
10BASE-T amplitude code and, under DR-0006 (proposed), the reference code
`rtrim`) to vendor MDIO shadow fields, reads all three back, then commits
them together. Hardware enables TX only after that commit
and reference startup are complete, and only after a post-commit settling
wait, so the reference current has settled at the committed code. The length
of the wait is **not fixed** (DR-0006, proposed): it is set once transient
evidence covers the permitted code transitions in both speed modes over M81,
and the first emission is then checked against the commit time. The wait applies before the first NLP, FLP or data
emission, after every commit including a recommit. Reset clears the valid state.
Changing any code, the reference code below included, requires disabling
TX and recommitting the complete calibrated set: the amplitude pair and,
under DR-0006 (proposed), `rtrim`. Test
absent, invalid and interrupted provisioning and verify the first NLP,
FLP and data emissions in every relevant startup mode.

With valid provisioning, a speed change keeps all three codes committed.
The transmitter inhibits data and link pulses before changing the analog
bank select. After the new bank is selected, hold TX disabled through the
new bank's settling interval. Restart that interval if the bank changes
again. Release requires valid provisioning, reference startup, and
completion of both the last commit wait and the last bank-select wait.
Qualify both directions with the codes held and no recommit. Measure the
time from the bank-select edge to the first permitted emission at the
loaded MDI and grade it against row 9 or 14 for the new speed, including
the first link pulse where applicable. Derive the inhibit interval from
the passing transitions over M81 and the applicable mismatch and load
conditions.

In the bench, calibrate once at the nominal supply and temperature for
each simulated process, mismatch draw and assembled magnetics case.
Hold that unit's codes fixed while exercising the required voltage,
temperature and load conditions, including the first emission. Use the
same calibration and guard-band rule as the fixture. Process and
component variation across units enters through the initial calibration
cases. A part change requires a fresh qualification.

**Reference code (DR-0006, proposed).** The TX current reference is
trimmed on chip by a 5-bit code, `rtrim`, that switches segments of the
bias generator's reference resistor. It is measured with the two
amplitude codes, on the same isolated board: the code whose 100BASE-TX
reference current is nearest 2.4 mA at the nominal supply and
temperature, the lower code when two are equally near. One code per
unit, selected before that unit's amplitude codes; it is recorded with the
amplitude pair, written, read back and committed with them, and held over
voltage, temperature and load as they are. In the bench a unit is the one
of the calibration rule above (process case, mismatch draw and assembled
magnetics case): each selects `rtrim` from its own 32-code reference sweep
and then its amplitude codes at that `rtrim`. A code is never shared
between draws of a process case. Under the §2.2 resistor-ratio envelope,
each envelope case is a unit too: the ratios are perturbed before both
selections and stay perturbed for every held point. The nine codes in the
[held-code schematic record](../sim/bias-gen/records/20261231-082830-7f80942.md)
are corner-only measurements, one per process case without mismatch.

The record reads the reference current through an internal probe. How the
fixture measures that current, or a calibrated proxy, on the isolated board
and how its uncertainty enters the code selection are open (DR-0006 R3).

`rtrim` resets to 0. With the five shunt gates held low, every segment is
in and the current is at its lowest, which biases the receive front end
below its provisioned range. That holds only for driven gates: the bias
generator has no clamp on them. The top level must hold all five low
throughout the analog supply ramp, including while the MDIO domain is off
or in reset, and hand over to a valid drive (DR-0006 R4). Neither the clamp
nor the handoff is implemented or verified, and the reset current with
undriven gates is not established.

Until the commit the line driver is disabled and auto-negotiation stays
off, so an unprovisioned part reports no link. Reset clears the valid state
with the amplitude codes'.

### 6.4 Digital rows (5, 6, 7, 21, 22)

cocotb with Icarus, bit-exact against a golden model: 4B/5B code groups
including /J/, /K/, /T/, /R/, /I/ and /H/; the 11-bit scrambler with its
synchronisation rule; MLT-3 sequencing; Manchester coding and the 10BASE-T
start-of-frame; normal link pulse and FLP timing (100 ns nominal pulse width,
125 µs clock-pulse spacing ± 14 µs with data pulses at 62.5 µs, 17 to 33
pulses per burst, 16 ms ± 8 ms burst period, acknowledge after three identical
link code words, 50–150 ms link-failure window); jabber timers; Clause 22
read and write frames; RMII setup, hold and output delay at the digital
corners. Run setup and hold STA for RMII and MDIO with the endpoint
coverage of §2.1.

### 6.5 Signoff

Signoff requires: DRC and LVS clean on the extracted top level; every row
of §3 scored pass or fail on that netlist over its full matrix and indexed in
`sim/spec-coverage.md`; rows 24 and 25 from `klt economy` on the same GDS;
row 27 from `klt power` and extracted branch currents. Record analog PVT and
mismatch results, digital function and endpoint STA reports, and layout
metrics against their DUT commits. The IEEE waveform and return-loss masks,
production magnetics and resistor mismatch envelope need supporting records
before their dependent conformance or signoff claims are made.

### 6.6 Device terminal stress (row 26)

- **TX fixture.** Use §§4.2–4.3 at maximum launch in both modes and
  polarities, including reset and power sequencing. Exercise the nominal,
  open, shorted and ±20 % line-side load cases.
- **RX fixture.** Power the receive front end with its §4.1 center tap at
  AVDD. Calibrate the §4.4 far-end source into 100 Ω at the far-end
  MDI to 1.05 V differential peak for 100BASE-TX and 2.80 V for 10BASE-T.
  Replace the calibration load with an electrically short, lossless
  100 Ω link feeding the DUT's RX transformer and 49.9 Ω pair.
  Test both polarities of MLT-3 and Manchester data and both polarities
  of the separate NLP/FLP pulse templates. Capture the first pulse,
  settled signaling and transition overshoot. At 3.63 V, an ideal
  center-tapped 1:1 transformer gives pin extrema of 2.23 V and 5.03 V
  for the 2.80 V peak input. Use the loaded circuit waveforms to score
  the row. Across M81, sweep nominal and independent endpoint
  combinations of the §4.3 magnetics and §4.1 termination resistors.
  Include any interior worst cases found in sensitivity analysis.
- **Pass criterion.** On the extracted DUT, identify each device and
  terminal connected directly to RXP or RXN (DR-0001 D9–D10). Probe the
  pin-facing devices and the downstream stage receiving the shifted
  signal. For both fixtures, record signed VGS, VGD, VGB, VDS,
  source-to-well and drain-to-well voltages, any applicable well-to-substrate
  bias, and junction currents. Report extrema, time at stress and margins
  against the device-specific PDK operating and reliability limits for
  voltage, injection current and duration. Row 26 passes when all limits
  hold across M81 and the specified fixture cases.

## 7. Public sources and comparables

All read on 2026-12-15.

| Source | What this specification takes from it |
|---|---|
| TI DP83848J/H/K/M/T datasheet, SNLS250E (2008, rev. 2015), §5.5, §5.6, Table 7-4 | 100M transmit voltage 0.95/1/1.05 V and symmetry ±2 %; 10M transmit voltage 2.2/2.5/2.8 V; tR/tF 3–5 ns and 500 ps mismatch; transmit jitter 1.4 ns; signal-detect thresholds and timers; 10BASE-T receive threshold 585 mV; 81 mA at 100 Mb/s; magnetics requirements |
| TI DP83822 datasheet, SNLS505H (2016, rev. July 2026), §6.3, §6.5, §7.4.3, §9.2.1, §9.4.1.3 | VOD 0.95/1/1.05 Vpeak and symmetry 98–102 %; current-mode driver with the center tap at the analog supply; Figure 9-2 reference network; Table 9-5 transformer list; Table 9-6 transformer specification; 4B/5B table and scrambler synchronisation |
| TI DP83825I datasheet, SNLS638C (2018, rev. April 2026), §5.5, §5.6, Table 8-5 | 100BASE-TX differential output 1.0 V; ±50 ppm input clock tolerance and 1.75 ns jitter tolerance; 135.3 mW in power-optimized RMII follower mode at 50 % traffic; transformer specifications |
| [Microchip LAN8720A/LAN8720AI DS00002165B](https://ww1.microchip.com/downloads/en/DeviceDoc/00002165B.pdf), §3.1.4.1, Tables 5-5 and 5-6 | Loaded MDI amplitudes and differential squelch thresholds |
| TI AN-1405 SNLA076A, DP83848 RMII mode | REF_CLK 50 MHz ± 50 ppm, duty 35–65 %; 7 signals against MII's 16; RMII setup and hold |
| Wikipedia, *Ethernet over twisted pair*; *Fast Ethernet*; *Autonegotiation* | 10BASE-T ±2.5 V; 100BASE-TX +1/0/−1 V; 100 m segment; 4B/5B + NRZI + MLT-3 at 125 MBd; Clause 28 FLP and link-integrity timing; parallel detection assumes half duplex |
| Draka SuperCat 5 24 Cat 5e datasheet (22 July 2009) | Impedance, delay, capacitance, loop resistance and attenuation of the §4.4 channel |
| `google/gf180mcu-pdk`: `docs/analog/spice/elec_specs`, `docs/physical_verification/design_manual` tables; `sm141064.ngspice` | Device voltage grades, sheet resistances, standard-cell library corners, metal rules, electromigration limits |

The commercial datasheets support comparable MDI launch levels,
management and negotiation. The DP83825I power figure applies to the
stated follower workload. Exact 10BASE-T mask limits, complete MDI return
loss, receiver acquisition and jitter tolerance, and a like-for-like
padless macro footprint have no verified comparison in this record.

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
| Active power ≤ 150 mW, stretch ≤ 95 mW | 100BASE-TX limit kept; comparable workload, center-tap power and 10BASE-T reporting added | 23 |
| Area ≤ 1.20 mm², stretch ≤ 0.75 mm² | Target kept as a design goal with an open budget gap; stretch replaced by 0.95 mm²; AREA-EFF row added | 24, 25 |
| (not in the draft) | Device terminal voltages, electromigration, MDI return loss, digital conformance, PVT matrix | 3, 15, 16, 22, 26, 27 |
