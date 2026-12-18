# DR-0001: Target specification — topology, devices and sibling decisions behind the 10/100BASE-TX PHY

- **Status**: proposed — DUT-backed evidence pending.
- **Date**: 2026-12-15
- **Proposed in**: issue #1. Keep issue #1 open through evidence collection
  and close it on the ratifying merge.
- **Related**: [`spec/target-spec.md`](../target-spec.md) and the [README table](../../README.md).

## Context

`README.md` has carried a draft target table since the repository's first
commit: eight rows, most of them one-line phrases, none with a test condition,
an external model or a corner binding. Issue #1 asks for a specification that
design and verification can lock to, ratified through this record, and names
five questions the draft leaves open: the two different supply ranges it
implies, where and how the transmit swing and edge rates are measured, whether
Clause 28 auto-negotiation is a target or a stretch, RMII versus MII, and a
reuse-or-local-design decision for each same-PDK sibling.

Three things forced a correction rather than a restatement of the draft:

1. **The draft's transmit amplitude has the wrong convention.** It says
   “1.0 Vpp ± 5 %”. The public datasheets state 0.95, 1.00 and 1.05 V
   *peak* for the +1 and −1 MLT-3 symbols (DP83848 VTPTD_100; DP83822 VOD in
   Vpeak), and the encyclopedic description of the line code is +1 V, 0, −1 V.
   The line signal is 2.0 V peak-to-peak. A driver designed to 1.0 Vpp would
   be 6 dB under the standard.
2. **The 10BASE-T half had no electrical rows at all.** 10BASE-T transmits
   ±2.5 V (2.2 to 2.8 V peak), more than twice the 100BASE-TX swing, from the
   same 3.3 V rail and the same 1:1 transformer. That single number selects
   the driver topology and its devices.
3. **The open PDK has no precise absolute component.** Unsalicided poly
   resistors spread ±20 % and carry no mismatch model (`mis_r=0`), and the
   3.3 V FET is specified to 3.63 V while the driver's idle pin rises above
   the rail. The standard's ±5 % amplitude and the repository's standing
   device-rating discipline both have to be met on those facts.

The draft's area row (≤ 1.20 mm², stretch ≤ 0.75 mm²) was never derived from
anything; sibling experience (gf180-pll's area record, gf180-bandgap's two
area amendments) shows an underived number gets amended later. This record
gives a planning estimate and the remaining area gap.

Every sibling was read live at its `main` on 2026-12-15 at the commits named
in D12. The PDK figures are from the public `google/gf180mcu-pdk`
documentation and the installed model kit at open_pdks
`f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`.

## Public datasheet and literature comparison

| Parameter | This block | DP83848 (SNLS250E) | DP83822 (SNLS505H) | DP83825I (SNLS638C) | Other public source |
|---|---|---|---|---|---|
| 100BASE-TX TX amplitude | 0.95–1.05 V peak | 0.95 / 1.00 / 1.05 V | 0.95 / 1 / 1.05 Vpeak | 1.0 V | +1 V, 0, −1 V (Wikipedia) |
| TX voltage symmetry | 98–102 % | ±2 % | 98 / 100 / 102 % | — | — |
| TX rise/fall | 3.0–5.0 ns, mismatch ≤ 0.5 ns | 3 / 4 / 5 ns; 500 ps | 3 ns < Tr, Tf < 5 ns | — | — |
| TX jitter | ≤ 1.4 ns p-p | 1.4 ns max | — | — | — |
| 10BASE-T TX amplitude | 2.2–2.8 V peak | 2.2 / 2.5 / 2.8 V | (10BASE-Te: 1.54 / 1.75 / 1.96 Vpeak) | (10BASE-Te: 1.75 V) | ±2.5 V (Wikipedia) |
| Driver topology | Current mode, center tap at the rail | — | “current mode line driver”, center tap at AVD | Integrated MDI termination | — |
| Reference network | 2 × 49.9 Ω ± 1 % per pair to the center tap | Magnetics table | Figure 9-2 | Transformer table | — |
| Reference clock | 50 MHz ± 50 ppm, duty 35–65 % | 25 MHz crystal ± 50 ppm; RMII 50 MHz | 25 MHz or 50 MHz | ±50 ppm; 1.75 ns jitter tolerance | AN-1405 |
| Signal detect (100BASE-TX) | 1 ms assert, 350 µs de-assert, 0.2 Vpp de-assert threshold | 1000 mVpp on, 200 mVpp off; 1 ms, 350 µs | — | — | — |
| 10BASE-T receive threshold | Reject ≤ 300 mV magnitude; valid Manchester recognized at ≥ 585 mV magnitude | 585 mV differential at PMD pins | — | 200–600 mV, programmable | LAN8720A §3.1.4.1 and Table 5-6 |
| Power, 100BASE-TX | ≤ 150 mW typical, including center-tap feeds | 81 mA = 267 mW; different workload | — | 37.5 + 3.5 mA = 135.3 mW at 3.3 V, 50 % traffic, power-optimized RMII follower | — |
| Management, auto-negotiation | Clause 22, Clause 28 | yes | yes | yes | Clause 28 (Wikipedia) |
| Transformer | 1:1 ± 2 % | 1:1 ± 2 %, insertion loss −1 dB | Table 9-6 | Table 8-5 | — |
| Channel | 100 m Cat 5, 11.0 dB at 31.25 MHz | — | — | — | Draka Cat 5e datasheet |

The TI devices and [Microchip LAN8720A](https://ww1.microchip.com/downloads/en/DeviceDoc/00002165B.pdf)
provide public loaded-amplitude and protocol comparables. The 10BASE-T
waveform mask, complete port return-loss mask, CDR acquisition and jitter
curve, and padless macro area lack like-for-like verified comparables.
Clause 14 and TP-PMD references remain requirements to confirm with the
corresponding test fixture and procedure.

## Decision summary

| # | Decision | Rows |
|---|---|---|
| D1 | Supply is 3.3 V ± 10 % for operation and for verification | 1 |
| D2 | Amplitudes are peak values: 1.0 V peak for 100BASE-TX; 10BASE-T rows added at 2.2–2.8 V peak | 9, 14, 15 |
| D3 | RMII Rev 1.2 is the MAC interface; MII is the stretch | 5 |
| D4 | MDC/MDIO Clause 22 is a target | 6 |
| D5 | Clause 28 auto-negotiation is a target, not a stretch | 7 |
| D6 | One reference input: 50 MHz REF_CLK | 8 |
| D7 | The CDR is a phase-picking digital loop | 20, 21 |
| D8 | The line driver is a current-mode MLT-3 stage with a center-tapped primary and an on-chip amplitude trim | 9–15 |
| D9 | MDI termination is external; the receive front end is a continuous-time equalizer with two slicing thresholds | 16–19 |
| D10 | Devices and metals: 3.3 V FETs, 6 V FETs on the TX outputs and RX input stage, the GF 5 V library at its 3.3 V corners for digital, poly resistors in ratios only | 26, 27 |
| D11 | Area and power budgets: AREA 1.20 mm² design goal, AREA-EFF per the fleet convention, power 150 mW | 23–25 |
| D12 | Sibling decisions: bandgap adopted; PLL, comparator and LDO not adopted, each with its reason; the USB PHY's harness structure adopted | — |
| D13 | External models: TI's reference network, a four-element transformer model, a datasheet-fitted Cat 5 channel | 9–21 |
| D14 | BER is a joint timing-and-voltage estimate with a direct-count consistency check | 17 |

## Decision

### D1 — Supply: 3.3 V ± 10 %, one range

The draft and every same-PDK sibling state 3.3 V ± 10 % (2.97–3.63 V). The
issue text adds a 3.0–3.6 V range for the PVT set. **3.3 V ± 10 % is the
operating range and the verification range**; 3.0–3.6 V is not adopted.

- 3.0–3.6 V is a subset of 2.97–3.63 V: a part verified over the wider range
  is verified over the narrower one by inclusion. Nothing is gained by
  sweeping less.
- The harness default already sweeps ±10 % (`sim/harness/corners.py`), and
  the standard-cell library's 3.3 V timing corners are 3.00, 3.30 and 3.60 V
  — the closest characterization points inside the wider range. Section 2.1
  requires endpoint characterization or validated early/late bounds and
  setup/hold STA before a timing pass.
- The PDK characterizes 3.3 V FET leakage at |Vds| = 3.63 V. Terminal
  stress uses D10's per-device reliability limits.

### D2 — Amplitude convention, and the missing 10BASE-T rows

Row 9 uses 0.95–1.05 V differential peak at the MDI into 100 Ω.
Section 2.4 of the spec defines the sampling window and edge convention.
The loaded measurement includes the turns-ratio and component tolerances
of §4.2–§4.3.

Row 14 uses 2.2–2.8 V differential peak at the MDI. Manchester half-bit
windows and NLP/FLP windows are scored independently. Row 15 sets the
proposed edge and jitter screening bounds. The full Clause 14 waveform
mask and fixture remain a conformance dependency.

### D3 — MAC interface: RMII, with MII as the stretch

RMII Rev 1.2 is the target. It moves 2 bits per 50 MHz cycle on 7 signals
(8 with `rx_er`), where MII needs 16; one reference clock times both
directions; and the same 50 MHz clock divides to the 25 MHz and 10 MHz
domains the two speeds need. MII is a digital-only pin multiplex and stays
the stretch.

### D4 — Management interface: Clause 22

MDC/MDIO with registers 0 to 6 is a target. Auto-negotiation (D5) and the
amplitude trim (D8) are both programmed through it, and every comparable part
has it.

### D5 — Auto-negotiation: target

The draft lists Clause 28 as a stretch. **It is a target.**

- A block that supports two speeds delivers that capability only if it can
  choose the speed with its partner. Without auto-negotiation the partner
  falls back to parallel detection, which cannot learn the duplex mode and
  assumes half (Wikipedia, *Autonegotiation*); most equipment runs
  auto-negotiation by default. A 10/100 PHY without it is a forced-mode part.
- The cost is digital and bounded: FLP transmit reuses the 10BASE-T pulse
  driver that row 14 already needs; FLP receive reuses the 10BASE-T squelch
  comparator of row 19 plus timing counters; the link-code-word logic and the
  state machine are about 2,000 gates, verified bit-exact in cocotb. It adds
  no analog row and no pin.
- Every public comparable implements it.

Auto-MDIX (Clause 40) stays out of scope as the README states.

### D6 — Reference clock: 50 MHz REF_CLK only

One clock input, 50 MHz ± 50 ppm, as RMII requires. The block divides it to
25 MHz and 10 MHz and multiplies the divided 25 MHz by 5 to 125 MHz. A 25 MHz
crystal reference with a 50 MHz RMII clock output would need a 250 MHz
oscillator or a second loop (125 MHz × 2.5 is not an integer ratio), which is
beyond what this PDK's ring oscillators have shown; it is the stretch.

### D7 — CDR: a phase-picking digital loop

The receiver slices the equalized signal continuously and samples the sliced
data with several evenly spaced phases of the 125 MHz clock, picking the
phase with the best margin; the loop filter and the phase selection are
digital logic. A clock and data recovery loop needs transitions from the
data before it is locked, so the slicer runs free-running and its output is
sampled, never triggered by a recovered clock. Row 20 states what the loop
must do — lock unaided within ±100 ppm (a ±50 ppm reference at each end of
the link), track the specified 1.4 ns sinusoidal jitter sweep and hold a
zero-error stream — and leaves the phase count and loop constants to the
CDR's own record.

### D8 — Line driver: current mode, center-tapped primary, on-chip trim


The current-mode driver sinks current at one primary pin at a time with
the center tap held at the rail. For a first-order steady-symbol
calculation, let R_back = 99.8 Ω, R_load = 100 Ω and n = V_MDI/V_primary.
The reflected load is R_load/n² and parallels R_back. The voltage across
the driven half-winding is V_primary/2, so the active output pin sinks

```text
I_pin = (2 × |V_MDI| / n) × (1/R_back + n²/R_load)
```

With ideal coupling at n = 1, the effective differential load is
49.95 Ω. A 1.0 V 100BASE-TX symbol requires 40.0 mA and a 2.5 V 10BASE-T
symbol requires 100.1 mA. The ideal floors at the maximum swings are
42.0 and 112.1 mA respectively. For initial sizing, reserve 50 mA for
100BASE-TX and 130 mA for 10BASE-T. The reserve approximates the ideal
corner with ±1 % terminations, then allows about 1 dB additional loss.
Transient and fault current require separate waveform checks. The §4
transformer bench must verify compliance current at the 2.97 V endpoint,
where the ideal 2.8 V secondary peak leaves about 1.57 V at the driven
pin for the current sink and switch. Size the transistors at actual
VGS, available VDS and worst process and temperature.

The floating end of the primary rises by half the differential primary
voltage in the ideal case, reaching about 4.16 V in 100BASE-TX and 5.03 V
in 10BASE-T at the high rail and maximum swing. Leakage and load
transients can add overshoot. The output switches use the 6 V devices
and must meet the signed terminal and junction checks of D10.

Each mode has a monotonic 6-bit ladder with at least ±40 % correction
around nominal. Its 64 codes form 63 intervals, so the minimum span
requires an average step of 80/63 = 1.270 %. The 1.6 % maximum is checked
per interval. As a first-order range check, +20 % resistance, −2 %
reference, a 1 % load factor and 1 dB loss require a correction factor
of about 1.39. The reverse resistance/reference corner with a 1 % load
factor needs about 0.78. These estimates support the proposed range.
Production guard bands and fixed-code validity require the §6.3 bench.

Use two factory-measured codes stored in the host's nonvolatile
calibration record for the assembled PHY and magnetics. Clause 22
vendor registers load and commit the pair before the first normal
transmission. This requires production fixture time and a provisioning
step in the host. The analog driver must keep the same qualified codes
across its stated operating range.

### D9 — Receive front end: external termination, continuous-time equalizer

- **External termination.** The 100 Ω MDI termination is the reference
  network's two 49.9 Ω ± 1 % resistors per pair, not an on-chip resistor.
  The DC tolerance alone would not forbid on-chip termination: an 80 Ω
  termination (−20 %) against 100 Ω gives 19.1 dB return loss, and row 16's
  12 dB admits 59.8–167.1 Ω. The reason is that the external 1 % network is
  the public reference circuit, and that broadband powered-port Sdd11, with
  die-side parasitics and package, is not predictable from a DC resistor
  value; an on-chip resistor adds that uncertainty to the bound.
- **Equalizer then two thresholds.** The 100 m channel removes 11 dB at the
  fundamental. A continuous-time equalizer with digitally adapted boost
  precedes two MLT-3 slicing thresholds and a separate 10BASE-T squelch
  comparator. The equalizer and slicers are *this block's* design; D12 says
  why the sibling comparator is not taken.
- **Pin-facing devices.** Use 6 V thick-oxide MOS gate inputs
  (`nfet_06v0` or `pfet_06v0`, selected for the input bias) at RXP/RXN
  in the first equalizer stage. Use the same device grade for any
  signal-detect or squelch branch connected directly to either pin.
  Shift the signal into the 3.3 V operating envelope before it reaches
  thin-oxide devices. The rail-biased input can rise to 5.03 V in the
  ideal short-link case. Qualify the device and well connections with
  the loaded maximum-launch test in spec §6.6.

### D10 — Devices and metals

| Use | Choice | Why |
|---|---|---|
| Analog signal path | `nfet_03v3`, `pfet_03v3` | VT0 0.53–0.73 V / −0.85 to −0.61 V; 430–590 µA/µm at 3.3 V; specified to 3.63 V. The 3.3 V flavor every same-PDK sibling uses |
| TX driver output switches and directly connected RXP/RXN MOS inputs | `nfet_06v0`, `pfet_06v0` | 0.7 / 0.55 µm gate, specified to 6.6 V for the drain-bias screening ceiling; 6.0 V gate-node operating ceiling per the design manual |
| Digital | `gf180mcu_fd_sc_mcu9t5v0` at `tt_025C_3v30`, `ff_n40C_3v60`, `ff_125C_3v60`, `ss_n40C_3v00`, `ss_125C_3v00` | The only library with slow and fast timing models at 3.3 V: the OSU 3.3 V libraries ship one typical model. Same choice as gf180-usb2-phy's digital half |
| Resistors | `ppolyf_u` and its 1 kΩ, 2 kΩ, 3 kΩ sheet variants | Ratios only; never an absolute value without the trim of D8. The kit omits resistor mismatch. Apply the supported deterministic ratio envelope from spec §2.2 |
| Capacitors | `cap_mim_2f0_m3m4` (2.0 fF/µm², up to 6 V) | Densest per area; the DRC deck's MIM option is pinned with the first layout run — gf180-pll's issue #753 shows the two options are not interchangeable |
| Current-carrying metal | Metal1–Metal4 and 11 kÅ Metal5 (MetalTop) in gf180mcuD | Use the branch current and direction from row 27 with DRM Tables 14.3 and 14.4 |

For terminal stress record signed VGS, VGD, VGB and VDS, and both
junction biases relative to their wells or substrates over the row 26
TX and RX fixtures. Apply the lower applicable device-specific limit. Use
|gate-to-node| ≤ 3.63 V for thin oxide and ≤ 6.0 V for the 6 V thick oxide
throughout the waveform (DRM §14.1.4.2). Screen |VDS| at 3.63/6.6 V by
device grade and check both junctions against their reverse limits and
forward-injection limits, with no forward conduction beyond characterized
safe bias, current and duration. The Ioff characterization and oxide
breakdown figures are different from the terminal operating envelope.

For a 130 mA continuous sizing check, the output sink, common supply and
return segments use unidirectional limits. At 125 °C this implies at
least 194.1 µm aggregate Metal1–Metal4 width (0.67 mA/µm), or 86.7 µm
of 11 kÅ MetalTop (1.50 mA/µm), and at least 723 COMP contacts or vias
per full-current level (0.18 mA each). Even sharing is an assumption of
these entry calculations. For a confirmed reversing branch use its
PDK directional average; at the same 130 mA it would require 130 µm
on the lower metals, 59.1 µm on MetalTop (2.20 mA/µm), or 465 cuts
at 0.28 mA each. Use the applicable POLY2 contact ratings separately
(0.14/0.21 mA). Record each branch's current direction, extracted sharing,
temperature and peak-current/IR-drop checks. The 11 kÅ option follows the
[pinned gf180mcuD build definition](https://github.com/RTimothyEdwards/open_pdks/blob/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/gf180mcu/Makefile.in)
and the [GF180MCU EM tables](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_14_2.html).

The starter `flow/request-par.json` already names this library; its corner
field says `tt_025C_1v80`, which is the 1.8 V point and must become
`tt_025C_3v30` when synthesis is wired. That edit belongs to the flow issue.

### D11 — Area and power budgets

**AREA ≤ 1.20 mm² (row 24), stretch ≤ 0.95 mm².** These are design
goals. The padless planning budget uses the same PDK:

| Sub-block | Basis | mm² |
|---|---|---|
| Clock multiplier: single band, N = 5, 125 MHz | ring of delay stages, phase-frequency detector and charge pump, loop filter; gf180-pll's `pfd_cp` cell alone measures 0.0256 mm² | 0.12 |
| Digital: PCS, PMA, CDR logic, auto-negotiation, management, RMII | about 9,500 gates, 1,800 flip-flops, in `gf180mcu_fd_sc_mcu9t5v0` (`nand2_1` 14.1 µm², `xor2_1` 33.9 µm², `dffnq_1` 84.7 µm² drawn): about 0.30 mm² of cells near 65 % utilization | 0.50 |
| Voltage reference: gf180-bandgap, adopted (D12) | its ratified row, < 0.066 mm² | 0.07 |
| TX line driver | Planning proxy: scale the original 0.04 mm² allowance by 130/25, then verify sizing with the D8 gate-drive/headroom and D10 routing constraints | 0.21 |
| Receive front end | equalizer, two thresholds, squelch, signal detect | 0.06 |
| CDR analog | phase generation and interpolation | 0.10 |
| Bias generation | from the reference | 0.02 |
| Top level | guard rings, decoupling, supply rails and inter-block routing, 15 % of the 1.08 mm² subtotal | 0.16 |
| **Sum** | | **1.24** |


The revised estimate is 0.04 mm² above the target. The driver would need
about 0.173 mm² or less if the other allocations hold. Verify that
allocation with a device sweep and a routed driver floorplan; first-pass
closure can also come from reducing the digital or clock allocation.
The 0.95 mm² stretch needs further reductions across multiple sub-blocks.
A 0.29 mm² larger PLL would raise the planning total to about 1.57 mm²
with overhead. No comparable public padless macro footprint was verified.

**AREA-EFF (row 25)** follows the klayout-tools convention: three hard bounds
on unambiguous waste (`bbox_tightness` 1.0, dead margins ≤ 10 µm, largest
empty region ≤ 10 % of the bounding box), a utilization floor of 0.40 — the
low end of that document's 0.40–0.65 range for mixed-signal top levels, not
its digital 0.70 — and the economy-review verdict as the judgment layer for
what a number cannot see.


**Power (row 23).** Include both die rails and both external center-tap
feeds in the system measurement. Use the 50 % offered full-duplex traffic
workload, with the PHY in RMII follower mode. The 100BASE-TX target is
150 mW at nominal conditions, with a 95 mW stretch. Use 37 mW as a rough
starting allowance for the RX front end (8), PLL (3), CDR (5), digital
(20), and reference/bias (1). At 3.3 V, the first-order contribution of
the TX center tap is about 66 mW for 40 mA active current and 50 % MLT-3
nonzero occupancy, or 74 mW for a 45 mA nominal loss allowance. Total
planning power is about 103–111 mW; measure symbol occupancy, static
driver bias and switching current in the bench. The resulting estimate is
above the 95 mW stretch.

In 10BASE-T, continuous Manchester data drives one polarity nearly the
whole time. At nominal launch the TX center tap requires about 330 mW
for 100 mA, or about 370 mW for 112 mA with a nominal loss allowance.
Using the same rough other-block budget gives about 367–407 mW during
a continuous frame stream. At 50 % offered load with a quiet interframe
gap, the corresponding first-order values are 202–222 mW, before link
pulse and dynamic overhead. Report both the measured 50 %-traffic result
and continuous-data thermal load. DP83825I's 135.3 mW is for 100BASE-TX
in power-optimized RMII follower mode at 50 % traffic, at 3.3 V for both
supplies (37.5 mA AVDD3 + 3.5 mA VDDIO). Its 10BASE-Te numbers apply to
a lower launch amplitude.

### D12 — Sibling adopt-or-keep decisions

The fleet's rule is that a block is designed once: adopt the sibling by
pinned reference, or write down why not. Each sibling was read at its `main`
on 2026-12-15.

| Sibling (commit read) | What this block needs from it | What it offers | Decision |
|---|---|---|---|
| **gf180-bandgap** (`83c660c`) | A 1.2 V reference within ±2 % for the bias generator and the trim reference of D8; 2.97–3.63 V; high-impedance load only | 1.20 V ±2 % untrimmed 3σ, 1-point trim to ±0.5 %, < 50 µA, self-starting < 1 ms, ratified; its load row is open and allows an unbuffered high-impedance load | **Adopt**, pinned, as the voltage reference. A unity-gain buffer and the current generators are designed here |
| **gf180-pll** (`18184d6`) | 125 MHz from a 25 MHz reference (N = 5), a fixed single band, no trim burden, ≤ 0.12 mm², sustained lock over PVT | 10–200 MHz in eight bands, N = 4–64, 1–25 MHz reference; 0.4078 mm² assembled against its own 0.30 mm² row; its README states the full-grid campaigns “do not yet show sustained lock across PVT”; a lock-detector trim that is “executable only in simulation”; four external bias-current pins; no power-down | **Not adopted; designed here.** It misses this block's area share by 3.4× and its generality is cost without benefit for one fixed frequency. Its `pfd_cp` cell (DRC-clean, LVS-matched, 0.0256 mm²) is the named candidate for the local loop's detector and charge pump, decided by the clock multiplier's own record |
| **gf180-comparator** (`ef26d52`) | Continuous-time slicing at a common mode set by the transformer center tap (the rail), free-running before CDR lock, two thresholds plus squelch, low input capacitance | A clocked dynamic comparator (`clk` low = reset, high = evaluate) characterized at one point, `dut_vcm = 1.65 V`; decision time misses its own row at 7 of 45 post-layout corners; kickback misses at every post-layout corner; 0.0206 mm² per instance | **Not adopted as the slicer; designed here.** A rail-common-mode continuous-time slicer is a different cell. A later record may adopt it for any clocked comparison the block grows (a calibration converter, for instance) |
| **gf180-ldo** (`1b95e6c`) | Nothing: the block has one rail, and a regulated driver rail for the voltage-mode alternative of D8 would need above 2.6 V | 1.8 V fixed output, 0–50 mA, stable only with an external 1 µF and ≥ 200 mΩ ESR; outputs above about 2.5 V deferred to a 5 V variant | **Not adopted.** Its rail is not one this block uses, and its external capacitor would be a bill-of-materials item the reference network does not have |
| **gf180-usb2-phy** (`c5e6df8`) | The harness structure the repository's instructions name: an analog TX/RX corner runner, cocotb digital verification, append-only evidence, a per-row coverage index | Spec ratified; digital half DRC-clean and LVS-matched in the same standard-cell library; analog half with 45-corner sweeps; `sim/harness/`, evidence records, `sim/spec-coverage.md`, a digital-analog pin contract | **Adopt the structure, not a circuit.** The 12 Mb/s driver and receivers have no element a 125 MBd MLT-3 line shares. Its digital place-and-route (340 logic instances in 34,881 µm² at 43.7 % utilization) calibrates the per-instance overhead of D11's digital line |

Two consequences follow from the gf180-pll decision and are recorded so they
are not rediscovered:

- The local clock multiplier is new design work with a closed-loop PVT
  campaign of its own. That work is not avoided by adoption: the sibling has
  not shown sustained lock across PVT, so adopting it would not remove the
  risk, only the visibility of it.
- If gf180-pll publishes a release that holds 125 MHz over the full grid in a
  single static configuration and measures under 0.15 mm² assembled, a later
  record should adopt it and retire the local multiplier.

### D13 — External models

- **Reference network:** TI's published twisted-pair interface network
  (DP83822 Figure 9-2), the only complete public network found: two 1:1
  transformers, 49.9 Ω ± 1 % from each pin to the center tap, center taps at
  the analog supply. It fixes the termination question for every bench.

- **Transformer:** §4.3 specifies the turns-ratio tolerance and the
  provisional ranges for magnetizing inductance, leakage, capacitance and
  winding resistance. Use that same model at the TX MDI and qualify the
  production part. The transformer return-loss table alone cannot
  establish the powered PHY port's Clause 14 or TP-PMD return loss.
- **Channel:** 100 m Cat 5 with the datasheet's impedance, delay,
  capacitance, loop resistance and attenuation fit. Connector and
  crosstalk effects are outside the modeled BER.
- **Sources:** distinct MLT-3 and Manchester/pulse waveforms calibrated
  into 100 Ω at the far-end MDI. The Thevenin open-circuit voltage is
  twice the loaded voltage. Use direct-pin stimuli for signal detect and
  squelch to make the amplitude reference unambiguous.

### D14 — BER method

At the recovered phase, integrate the joint timing-offset and slicer
noise distribution against the simulated waveform and thresholds. Use
the resulting decision-error probabilities and a conservative recovery
analysis through the line decoder, descrambler, PCS and RMII
(§6.1). Include a bound for slips, lost frames and acquisition losses
or leave the BER target open. Check 32,768 transmitted payload bits
directly as a functional consistency check alongside the estimate.

## Alternatives considered

- **Adopt gf180-pll as the clock multiplier.** Rejected for the reasons in
  D12: area 3.4× this block's share, lock across PVT not yet shown, and a
  trim configuration a fixed-frequency consumer does not want. Adopting it
  would also push the area budget to about 1.57 mm² and force the AREA row up
  before a single transistor is drawn.
- **Keep auto-negotiation as a stretch (the draft).** Rejected: it leaves the
  block's second speed usable only when forced, for the sake of about 2,000
  gates of digital logic that introduces no analog risk.
- **MII as the target, RMII as the stretch.** Rejected: nine more pads for no
  functional gain, and the RMII reference clock already provides the divided
  domains.
- **Voltage-mode line driver, from the rail or from a regulated rail.**
  A voltage-mode stage would need a separate termination design and a
  supply/ratiometric amplitude scheme to hit both ranges. The local
  regulated alternative adds a regulator and potentially a board capacitor.
- **External 1 % bias resistor instead of the on-chip trim.** Rejected: one
  more pin and one more component on the integrator's board, against per-mode 6-bit ladders and a host-side production record.
- **On-chip MDI termination** (as DP83825I integrates). Rejected: the
  external 1 % network is already the public reference circuit and keeps
  broadband Sdd11 with parasitics out of the on-chip tolerance. A ±20 %
  resistor alone would still clear row 16's 12 dB (≥ 19 dB).
- **AREA stretch at the draft's 0.75 mm².** Rejected: it would leave the
  digital half about 0.20 mm², 40 % of its budget, for the same gate count
  with auto-negotiation included.
- **No utilization floor on AREA-EFF** (the sg13g2-sat-rx precedent). Not
  chosen: the issue asks for the AREA-EFF bounds to be defined, and the low
  end of the documented mixed-signal range is the defensible number.

## Consequences

- **Review DUT evidence before ratification.** The [recorded sequencing
  decision](https://github.com/2AMLogic/gf180-eth-10-100/pull/7#issuecomment-7759595962)
  allows design and bench work against the proposal. Keep the status
  proposed and the README marked DRAFT while collecting the §6.5 evidence
  against pinned DUT commits. When the evidence is ready, set the status
  to RATIFIED and update the README on the intended ratifying commit.
  Obtain fresh EE and market reviews at that head from two distinct
  non-authors, followed by operator approval and a green
  `2am/ratification` check. Repeat applicable reviews after any further
  push. Merge and close issue #1 only after those steps.
- **The binding rows are known in advance.** TX jitter (row 13) and the 100 m
  BER (row 17) constrain the clock multiplier's phase noise and the slicer's
  offset and noise. They are addressed first.
- **New analog design work is created rather than borrowed:** the clock
  multiplier, the line driver, the receive front end and the slicers are
  designed here. This record is the written keep decision for each; a
  `reuse.lock.json` ledger opens with the first adopted artifact.
- **TX and RX pins can exceed the supply in normal operation.** Test both
  paths under row 26. The 6 V TX FETs cost area and, at a 3.3 V gate drive,
  deliver a fraction of their specified current: the driver is larger than
  its current alone suggests.
- **Auto-negotiation and management add about 2,500 gates and the Clause 22
  and Clause 28 verification campaigns** to the digital plan.
- **The integrator's bill of materials carries the network:** two
  transformers, four 49.9 Ω resistors in all (one per line pin) and the
  center-tap capacitors.
- **Conformance evidence still needs the Clause 14 and TP-PMD test
  fixtures and masks.** Characterize the chosen magnetics, the resistor
  mismatch envelope and digital timing at both supply endpoints.
- **Accepted open gap: planning area 1.24 mm² against row 24's 1.20 mm².**
  The record proposes a bound its own budget misses by 0.04 mm². Position:
  keep the bound; the gap is accepted as open until a routed driver
  floorplan or a digital/clock reduction closes it (the driver fits at
  0.173 mm² or less if other allocations hold).
- **Position on row 16 (return loss).** Row 16 stays a screening limit of
  ≥ 12 dB over 1–31.25 MHz, looser than the ≥ 16 dB over 2–30 MHz (tested to
  80 MHz) in a published comparable guide. It is retained because no
  complete Clause 14/TP-PMD mask has been verified and the 12 dB bound
  needs the extracted powered-port Sdd11 to be scored. It is not claimed
  competitive. Binding the full per-mode, per-pair mask, or tightening to
  16 dB, is a decision for the operator after the first extracted Sdd11.
- **Position on row 10 (TX provisioning).** The chosen path is host-side
  factory calibration (D8, §6.3), not a reset-strap default. Its production
  cost (one fixture pass, host NVM, two codes re-written after each reset)
  is accepted for a first silicon-class canary block; it is uncompetitive
  against strap-startup parts, and a qualified default startup path is not
  in this record's scope.
- **The area and power budgets are first-order estimates** from cell areas,
  gate counts and driver current. Device sizing and a routed driver
  floorplan will determine whether the area gap can be closed.

## Spec lines affected

Every line is new: no specification existed before this record.

- `spec/target-spec.md` §3 rows 1–3 — environment and matrix — new (D1, D10)
- `spec/target-spec.md` §3 rows 4–8 — modes, interfaces, auto-negotiation,
  reference clock — new (D3–D6)
- `spec/target-spec.md` §3 rows 9–15 — transmit line — new (D2, D8)
- `spec/target-spec.md` §3 rows 16–21 — receive line and CDR — new (D7, D9)
- `spec/target-spec.md` §3 rows 22–23 — digital conformance and power — new (D11)
- `spec/target-spec.md` §3 rows 24–25 — AREA and AREA-EFF — new (D11)
- `spec/target-spec.md` §3 rows 26–27 — device terminal voltages and
  electromigration — new (D10)
- `spec/target-spec.md` §4 — external models — new (D13)
- `spec/target-spec.md` §6.1 — BER method — new (D14)
- `README.md` — the draft heading accompanies the mirrored target table
