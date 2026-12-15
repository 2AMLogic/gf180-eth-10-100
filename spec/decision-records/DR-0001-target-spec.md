# DR-0001: Target specification — topology, devices and sibling decisions behind the 10/100BASE-TX PHY

- **Status**: RATIFIED — by the two-key ceremony at the head of the pull
  request that carries this record: the non-author EE and market key reviews
  of that head, the operator's green `2am/ratification` check on it, and the
  pull request's merge as the record. The record opened at `Status:
  proposed`; the status lines, the README heading and its ratification
  sentence are the only changes between the two commits.
- **Date**: 2026-12-15
- **Decided by**: Builder agent, issue #1 (this proposal). Ratification is
  the pair of non-author key reviews — one EE, one market — recorded against
  the head of the pull request that carries this record, the operator's green
  `2am/ratification` check on that head, and that pull request's merge as the
  record. The reviewers follow centrally pinned instructions that are not
  stored in this repository.
- **Supersedes**: none — first record for this decision
- **Superseded by**: (none while this record stands)
- **Related**: issue #1; [`spec/target-spec.md`](../target-spec.md) (every row
  this record sets); `README.md` (the mirrored table)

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
derives it.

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
| 10BASE-T receive threshold | 585 mV upper point | 585 mV | — | 200–600 mV, programmable | — |
| Power, 100BASE-TX | ≤ 150 mW typical | 81 mA = 267 mW | — | 37.5 + 7.5 mA = 148.5 mW | — |
| Management, auto-negotiation | Clause 22, Clause 28 | yes | yes | yes | Clause 28 (Wikipedia) |
| Transformer | 1:1 ± 2 % | 1:1 ± 2 %, insertion loss −1 dB | Table 9-6 | Table 8-5 | — |
| Channel | 100 m Cat 5, 11.0 dB at 31.25 MHz | — | — | — | Draka Cat 5e datasheet |

The three TI datasheets are the comparables because they are the only 10/100
twisted-pair PHY datasheets that could be fetched in this pass; a competitor's
part was refused to an automated download. All three implement the same
electrical rows, which is the evidence that the rows above are the standard's
and not one vendor's choice.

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
| D10 | Devices and metals: 3.3 V FETs, 6 V FETs only on kicked terminals, the GF 5 V library at its 3.3 V corners for digital, poly resistors in ratios only | 26, 27 |
| D11 | Area and power budgets: AREA 1.20 mm² derived, AREA-EFF per the fleet convention, power 150 mW | 23–25 |
| D12 | Sibling decisions: bandgap adopted; PLL, comparator and LDO not adopted, each with its reason; the USB PHY's harness structure adopted | — |
| D13 | External models: TI's reference network, a four-element transformer model, a datasheet-fitted Cat 5 channel | 9–21 |
| D14 | BER is a semi-analytic figure with a direct-count consistency check | 17 |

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
  — the closest characterization points inside the wider range.
- The PDK grades its 3.3 V FET by Ioff at |Vds| = 3.63 V, so the upper edge
  of the wider range is the device's own specified limit (D10 and row 26).

### D2 — Amplitude convention, and the missing 10BASE-T rows

**Peak, not peak-to-peak.** Row 9 is 0.95–1.05 V *peak* at the MDI. §2.4 of
the specification defines where and how: the MDI probe across the 100 Ω test
load, the symbol amplitude sampled mid-symbol, edges measured 10 %–90 % on
adjacent-level steps, the transformer's turns-ratio tolerance excluded from
the on-chip row.

**10BASE-T transmits 2.2–2.8 V peak** (row 14), for data and for link
pulses, and its edge and jitter limits are row 15. Row 15's numbers are
engineering targets flagged for confirmation against the Clause 14 text: no
public datasheet fetched states them.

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
the link), tolerate the worst compliant transmitter's jitter, and hold a
zero-error stream — and leaves the phase count and loop constants to the
CDR's own record.

### D8 — Line driver: current mode, center-tapped primary, on-chip trim

The driver sinks a controlled current alternately from the two device-side
pins of a primary whose center tap is at the 3.3 V rail, behind the external
49.9 Ω resistors of the reference network. This is the topology the public
datasheets describe and it is the only one of the three considered that
reaches both amplitude ranges from one 3.3 V rail:

| Topology | 100BASE-TX, 1.0 V peak | 10BASE-T, 2.2–2.8 V peak | Amplitude control | Terminal voltages |
|---|---|---|---|---|
| Current mode, center tap at the rail (chosen) | I ≈ 10 mA through 2 × 49.9 Ω | I ≈ 25 mA | Current set by a trimmed reference: independent of supply | Idle pin rises to VDD + V_OD / 2: 4.16 V and 5.03 V worst case |
| Voltage-mode bridge from the rail | 3.30 V × 100 Ω / 199.8 Ω = 1.65 V through the reference network: needs about 115 Ω more series resistance per side and its own termination scheme | 2.97 V × 100 Ω / 199.8 Ω = 1.49 V: cannot reach 2.2 V | Proportional to supply: ±10 % against a ±5 % window | Within the rails |
| Voltage-mode bridge on a regulated rail | Feasible only with a different termination network | Needs a rail above 2.6 V | Set by the regulator | Within the rails |

- The idle-side kick is inherent: the center-tapped autotransformer moves the
  non-driven pin by the same amount as the driven pin, in the other direction.
  **The output switches are therefore 6 V FETs** (D10): a 3.3 V FET is
  specified to 3.63 V and the idle pin sits at 4.16 V (100BASE-TX) or 5.03 V
  (10BASE-T) at the top of the range. Row 26 makes this a verified row.
- **Amplitude is trimmed on chip** (row 10). The current
  reference needs an absolute resistance, and the kit's poly resistors spread
  ±20 %. A 5-bit trim over ±25 % in 1.56 % steps covers that spread and the
  reference's ±2 %. The alternative — an external 1 % bias resistor — is the
  commercial answer, and it is rejected here because it would add a pin and
  a component to the integrator's bill of materials for a function the PDK
  can trim on chip.

### D9 — Receive front end: external termination, continuous-time equalizer

- **External termination.** The 100 Ω MDI termination is the reference
  network's two 49.9 Ω ± 1 % resistors per pair, not an on-chip resistor:
  ±20 % on chip cannot hold a return loss.
- **Equalizer then two thresholds.** The 100 m channel removes 11 dB at the
  fundamental. A continuous-time equalizer with digitally adapted boost
  precedes two MLT-3 slicing thresholds and a separate 10BASE-T squelch
  comparator. The equalizer and slicers are *this block's* design; D12 says
  why the sibling comparator is not taken.

### D10 — Devices and metals

| Use | Choice | Why |
|---|---|---|
| Analog signal path | `nfet_03v3`, `pfet_03v3` | VT0 0.53–0.73 V / −0.85 to −0.61 V; 430–590 µA/µm at 3.3 V; specified to 3.63 V. The 3.3 V flavor every same-PDK sibling uses |
| TX driver output switches and anything else above 3.63 V | `nfet_06v0`, `pfet_06v0` | 0.7 / 0.55 µm gate, specified to 6.6 V, gate oxide rated 12 V. The only FET in the open kit above 3.3 V: the design manual lists 5 V devices but the model kit ships none |
| Digital | `gf180mcu_fd_sc_mcu9t5v0` at `tt_025C_3v30`, `ff_n40C_3v60`, `ff_125C_3v60`, `ss_n40C_3v00`, `ss_125C_3v00` | The only library with slow and fast timing models at 3.3 V: the OSU 3.3 V libraries ship one typical model. Same choice as gf180-usb2-phy's digital half |
| Resistors | `ppolyf_u` and its 1 kΩ, 2 kΩ, 3 kΩ sheet variants | Ratios only; never an absolute value without the trim of D8. The kit models no resistor mismatch (§2.2 of the specification), so ratio matching is an assumption that any record states |
| Capacitors | `cap_mim_2f0_m3m4` (2.0 fF/µm², up to 6 V) | Densest per area; the DRC deck's MIM option is pinned with the first layout run — gf180-pll's issue #753 shows the two options are not interchangeable |
| Current-carrying metal | Metal1–Metal5 at 0.28 µm minimum width; MetalTop where the driver current needs it | Row 27: the 25 mA 10BASE-T current needs ≥ 25 µm of Metal1–5 at the 125 °C bidirectional limit, or ≥ 4.7 µm of MetalTop, and about 90 contacts or vias per pin |

The starter `flow/request-par.json` already names this library; its corner
field says `tt_025C_1v80`, which is the 1.8 V point and must become
`tt_025C_3v30` when synthesis is wired. That edit belongs to the flow issue.

### D11 — Area and power budgets

**AREA ≤ 1.20 mm² (row 24), stretch ≤ 0.95 mm².** The draft's target is kept
and is now derived; the draft's stretch (0.75 mm²) is not supported and is
replaced. Bottom-up, on the same PDK:

| Sub-block | Basis | mm² |
|---|---|---|
| Clock multiplier: single band, N = 5, 125 MHz | ring of delay stages, phase-frequency detector and charge pump, loop filter; gf180-pll's `pfd_cp` cell alone measures 0.0256 mm² | 0.12 |
| Digital: PCS, PMA, CDR logic, auto-negotiation, management, RMII | about 9,500 gates, 1,800 flip-flops, in `gf180mcu_fd_sc_mcu9t5v0` (`nand2_1` 14.1 µm², `xor2_1` 33.9 µm², `dffnq_1` 84.7 µm² drawn): about 0.30 mm² of cells near 65 % utilization | 0.50 |
| Voltage reference: gf180-bandgap, adopted (D12) | its ratified row, < 0.066 mm² | 0.07 |
| TX line driver | 6 V output devices for 25 mA at 3.3 V gate drive, with the metal widths of D10 | 0.04 |
| Receive front end | equalizer, two thresholds, squelch, signal detect | 0.06 |
| CDR analog | phase generation and interpolation | 0.10 |
| Bias generation | from the reference | 0.02 |
| Top level | guard rings, decoupling, supply rails and inter-block routing, 15 % of the sum | 0.14 |
| **Sum** | | **1.05** |

1.05 mm² against 1.20 mm² is 14 % margin for a first layout in a 5.04 µm
standard-cell row. The stretch needs the digital half near 0.40 mm² and the
clock multiplier near 0.08 mm². Adopting gf180-pll instead of the local
multiplier (D12) would add 0.29 mm² and put the budget at 1.34 mm², over the
target.

**AREA-EFF (row 25)** follows the klayout-tools convention: three hard bounds
on unambiguous waste (`bbox_tightness` 1.0, dead margins ≤ 10 µm, largest
empty region ≤ 10 % of the bounding box), a utilization floor of 0.40 — the
low end of that document's 0.40–0.65 range for mixed-signal top levels, not
its digital 0.70 — and the economy-review verdict as the judgment layer for
what a number cannot see.

**Power ≤ 150 mW typical (row 23).** First-order budget at nominal: driver
and network 14 mW (10 mA at 2.8 V during the half of symbols at ±1), receive
front end 8 mW, clock multiplier 3 mW, CDR 5 mW, digital 20 mW, reference and
bias 1 mW: about 51 mW. The target leaves about three times margin and the
95 mW stretch about two; the figure that matters commercially is that 150 mW
matches DP83825I's 148.5 mW and beats DP83848's 267 mW.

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
- **Transformer:** ideal 1:1 plus 350 µH magnetizing, 0.2 µH leakage, 50 pF
  inter-winding, 0.7 Ω per winding. The turns-ratio tolerance is the
  datasheet's (±2 %). The four element values are representative of the parts
  TI lists and are flagged for confirmation against the chosen part's
  datasheet, which the vendors serve only through a script-rendered page.
- **Channel:** 100 m Cat 5 with the datasheet's impedance, delay, capacitance
  and loop resistance, and a two-coefficient attenuation law fitted to its
  published points. It is reproducible from one public document.
- **Source:** an ideal 1.0 V peak MLT-3 source with 3–5 ns edges behind 100 Ω.

### D14 — BER method

The draft's “< 10⁻¹⁰ simulated BER” cannot be produced by simulation alone:
80 s of simulated time per corner. Row 17 is scored as a semi-analytic
estimate from the simulated eye and the simulated noise (pass at an
eye-to-noise ratio of 6.36 or more at every corner), with a 32,768-bit direct
count as the consistency check and its 95 % upper bound of 9 × 10⁻⁵ stated so
that no record reads the count as the 10⁻¹⁰ claim.

## Alternatives considered

- **Adopt gf180-pll as the clock multiplier.** Rejected for the reasons in
  D12: area 3.4× this block's share, lock across PVT not yet shown, and a
  trim configuration a fixed-frequency consumer does not want. Adopting it
  would also push the area budget to 1.34 mm² and force the AREA row up
  before a single transistor is drawn.
- **Keep auto-negotiation as a stretch (the draft).** Rejected: it leaves the
  block's second speed usable only when forced, for the sake of about 2,000
  gates of digital logic that introduces no analog risk.
- **MII as the target, RMII as the stretch.** Rejected: nine more pads for no
  functional gain, and the RMII reference clock already provides the divided
  domains.
- **Voltage-mode line driver, from the rail or from a regulated rail.**
  Rejected: from the rail it cannot reach the 10BASE-T minimum from 2.97 V
  through the external termination and its amplitude follows the ±10 % supply;
  regulated, it needs a rail this PDK's LDO sibling does not provide and an
  external capacitor.
- **External 1 % bias resistor instead of the on-chip trim.** Rejected: one
  more pin and one more component on the integrator's board, against a 5-bit
  register and a ratio-defined ladder on chip.
- **On-chip MDI termination** (as DP83825I integrates). Rejected: ±20 %
  resistors cannot hold the return loss of row 16, and the external 1 %
  network is already the public reference circuit.
- **AREA stretch at the draft's 0.75 mm².** Rejected: it would leave the
  digital half about 0.20 mm², 40 % of its budget, for the same gate count
  with auto-negotiation included.
- **No utilization floor on AREA-EFF** (the sg13g2-sat-rx precedent). Not
  chosen: the issue asks for the AREA-EFF bounds to be defined, and the low
  end of the documented mixed-signal range is the defensible number.

## Consequences

- **Design may lock to §3 of the specification.** Each row's verification
  issue knows its matrix, its external model and its pass criterion.
- **The binding rows are known in advance.** TX jitter (row 13) and the 100 m
  BER (row 17) constrain the clock multiplier's phase noise and the slicer's
  offset and noise. They are addressed first.
- **New analog design work is created rather than borrowed:** the clock
  multiplier, the line driver, the receive front end and the slicers are
  designed here. This record is the written keep decision for each; a
  `reuse.lock.json` ledger opens with the first adopted artifact.
- **The driver's pins sit above the 3.3 V device limit in normal operation.**
  Any test, probe card or integration that assumes rail-limited pins must
  read row 26. The 6 V FETs cost area and, at a 3.3 V gate drive, deliver a
  fraction of their specified current: the driver is larger than its current
  alone suggests.
- **Auto-negotiation and management add about 2,500 gates and the Clause 22
  and Clause 28 verification campaigns** to the digital plan.
- **The integrator's bill of materials carries the network:** two
  transformers, four 49.9 Ω resistors in all (one per line pin) and the
  center-tap capacitors.
- **Values flagged for confirmation** (rows 13, 15, 16, 19 and the transformer
  elements) bind as written. If the standard text disagrees, the correction is
  a superseding record, never an edit to a passing result.
- **The area and power budgets are first-order estimates** from library cell
  areas and gate counts. They set targets; the first layout and the first
  power simulation will show where they were wrong, and the AREA row will be
  revisited by a record at that point if the layout measures over it.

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
- `README.md` — the draft table is replaced by the mirrored table under its
  `RATIFIED` heading (the heading carried `DRAFT` in the `proposed` commit)
