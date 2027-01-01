# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide role.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

_None yet._

## Entries

### 2027-01-01

- **PR #201**: Verify the forced-vfb and 10BASE-T recommit grids against their fleet receipts (Part of #155)
- **PR #198**: Row 10 over M81, loaded RX and recommit / equilibrium checks (part of #155)
- **PR #196**: Re-collect bias and TX evidence on the merged trim netlist (part of #155)

### 2026-12-31

- **PR #173**: Trim the TX current reference on chip and provision it per process case (issue #155)
- **PR #193**: refactor: centralize JSON reads for TX waveform limits
- **PR #194**: Remove the unused jitter report setup and recursive read_submit patch from the clock abort test
- **PR #189**: Reuse the bias bench generator’s module loader in its tests
- **PR #191**: Remove the unused PDK map and unit ID helper from the clock campaign
- **PR #192**: Reuse the fleet runner for bias-generator and RX-front-end submissions
- **PR #190**: Grade MLT-3 units through the existing grade_waveform helper in tx_grade
- **PR #188**: Share the ideal current source emitter between the squelch and signal-detect generators
- **Issue #179** (closed): Share JSON file loading across the four TX waveform limit classes
- **Issue #184** (closed): Remove the unused jitter report setup and recursive read_submit patch from the clock abort test
- **Issue #168** (closed): Reuse the bias bench generator’s module loader in its tests
- **Issue #176** (closed): Remove the unused PDK map and unit ID helper from the clock campaign
- **Issue #171** (closed): Reuse the fleet runner for bias-generator and RX-front-end submissions
- **Issue #186** (closed): Grade MLT-3 units through the existing grade_waveform helper in tx_grade
- **Issue #180** (closed): Share the ideal current source emitter between the squelch and signal-detect sheet generators

### 2026-12-30

- **PR #185**: Fail the row 15 encoder bench on an unread payload, and accept long paths
- **PR #182**: Drop the unused testbench manifest allowlist override
- **PR #181**: Drop the implicit RMII detector fallback in cocotb CI
- **Issue #183** (closed): Row 15 Icarus testbench silently drops payloads from long paths
- **Issue #115** (closed): Drop the unused testbench manifest allowlist override
- **Issue #151** (closed): Drop the implicit RMII detector fallback in cocotb CI
- **PR #177**: Close 125 MHz line-clock timing at the GF180 slow corner
- **Issue #166** (closed): Close 125 MHz line_clk timing at the slow corner

### 2026-12-29

- **PR #175**: Improve line_clk worst setup slack by 0.58 ns toward 125 MHz
- **PR #174**: Shorten the 100BASE-TX receive paths toward 125 MHz without added latency (partial)
- **PR #170**: Separate thermal from flicker noise in the clock multiplier jitter bench and rerun the jitter points
- **PR #172**: Pipeline the 100BASE-TX receive path toward 125 MHz (partial)
- **PR #169**: Rerun the 10BASE-T squelch fleet campaign with deck binding (#66)
- **Issue #167** (closed): Separate thermal from flicker noise in the clock multiplier jitter bench and rerun the jitter points
- **Issue #66** (closed): Design the 10BASE-T receive comparator with squelch and bench it against the row 19 thresholds
- **PR #164**: Lock the clock multiplier's loop and measure its jitter (issue #131)
- **Issue #131** (closed): Close the loop of the 125 MHz clock multiplier and measure its transmit jitter

### 2026-12-28

- **PR #163**: Use one KLT error-envelope parser in two simulation campaigns
- **PR #162**: Record the lock, headroom and jitter campaigns of the clock multiplier (issue #131)
- **PR #152**: TX driver: widen the gate-drive path and pin its edge time with a slew MIM; attribute row 12 (issue #144)
- **PR #161**: test(sim): regenerate the tx-edge manifests and pin them to their generator (issue #160)
- **PR #158**: refactor(tx): unpack sink measurements and checks once per device in both bench generators
- **PR #156**: Attribute the TX driver's real-bias row 10 misses to the bias generator's reference resistor over M81 (issue #132)
- **PR #141**: Close the loop of the 125 MHz clock multiplier and its jitter benches (DR-0004)
- **PR #154**: Drop the RMII model's idle and receive-stream helpers that no bench calls
- **PR #153**: Drop six unused leftovers from the bench generators, the TX driver generator and the RMII model
- **PR #150**: test(tx): probe every output sink's VGD per trim code; attribute the ff / 3.63 V excursion (DR-0004)
- **PR #146**: Share fleet command execution and transcript capture across both TX campaigns (issue #140)
- **PR #145**: Drop three unused imports from the RX squelch campaign and record writer
- **PR #139**: Keep the TX driver's pull-up mirror in saturation so the slow corner reaches its amplitude
- **PR #138**: Record the 45-point MDI return-loss grid on the batch fleet with the bias generator (#134)
- **PR #137**: Record the digital rows' cocotb benches at main and index them (issue #135)
- **PR #136**: Add the 10BASE-TX edge and jitter bench for the transmitter (issue #133)
- **Issue #159** (closed): Use one KLT error-envelope parser in two simulation campaigns
- **Issue #144** (closed): TX driver: row 12 edge time and mismatch regress to 12 ns / 8.7 ns at the slow corner with the thick-oxide gate drive
- **Issue #160** (closed): Committed tx-edge tb.json manifests differ from their generator's output
- **Issue #157** (closed): Unpack TX sink measurements and checks once per device in both bench generators
- **Issue #132** (closed): Raise the transmit driver's output and trim range so that the slow corner reaches its amplitude
- **Issue #147** (closed): Drop the RMII model's idle and receive-stream helpers that no bench calls
- **Issue #148** (closed): Drop five unused leftovers from the bench generators, the TX driver generator and the RMII model
- **Issue #142** (closed): TX driver: real-bias ff / 3.63 V output-sink VGD exceeds the D10 6 V gate screen
- **Issue #140** (closed): Share fleet command execution and transcript capture across both TX campaigns
- **Issue #143** (closed): Drop three unused imports from the RX squelch campaign and record writer
- **Issue #134** (closed): Run the return-loss bench over its 45 points and commit the record
- **Issue #135** (closed): Commit recorded results for the digital rows: MAC interface, management, auto-negotiation, elasticity and protocol
- **Issue #133** (closed): Add the 10BASE-T edge and jitter bench for the transmitter

### 2026-12-27

- **PR #129**: Record the 45-point oscillator tuning grid on the batch fleet and cite it in DR-0002 (issue #50)
- **PR #128**: Integrate the digital top: RMII, 100BASE-TX with its CDR, 10BASE-TX, auto-negotiation, MDIO and the trim gate (issue #51)
- **PR #127**: Verify each detector receipt by the inputs it declares (issue #125)
- **PR #126**: Record the seeded 200-draw mismatch thresholds at all 45 M45 points on the fleet (issue #67)
- **PR #123**: Select each signal-detect pulse reference once and name the compared digests in the FFT manifest
- **PR #121**: Record M45 signal-detect transients and reproducible nominal-point mismatch draws
- **PR #119**: sim(rx-squelch): record the fleet campaign over M45 and the resistor corners (issue #66)
- **PR #120**: refactor(sim): share the staged unit lookup for bias and RX front-end local debugging (issue #117)
- **Issue #50** (closed): Start the 125 MHz clock multiplier: architecture record, multiphase oscillator and tuning range over corners
- **Issue #51** (closed): Build the digital top level and synthesize it at the 3.3 V corners in place of the smoke stub
- **Issue #125** (closed): Read each detector receipt once during collection
- **Issue #67** (closed): Run the 100BASE-TX signal-detect bench over M45 with mismatch Monte Carlo (row 18)
- **Issue #122** (closed): Reuse the compared pulse references in the signal-detect FFT manifest
- **Issue #117** (closed): Share staged unit lookup for bias and RX front-end local debugging

### 2026-12-26

- **PR #118**: RX front end: output bleeds hold the cut-off equalizer output below AVDD (issue #64)
- **PR #116**: refactor(verification): reuse the shared request writer for the RMII regression mutations (issue #113)
- **PR #112**: Run the 100BASE-TX signal-detect bench over M45 (issue #67)
- **PR #114**: Complete the RX front end record: the last replay shard ran on the fleet (issue #55)
- **PR #110**: refactor(sim): import the shared TX grader without loading the line-driver campaign (issue #102)
- **PR #109**: Attach the fleet's finished RX campaign jobs; complete record of 175 units on the 41 um tail mirror (issue #55)
- **PR #106**: refactor(sim): share the RX pin and MDI extrema definitions and compute each full bench window once (issue #105)
- **PR #108**: refactor(sim): remove the unused extra_subckts injection hook from the harness (issue #71)
- **PR #107**: refactor(sim): remove the single-point rx-fe-dc-ac bench, which duplicates rx-fe-ac-grid
- **PR #103**: refactor(verification): share RMII far-end MLT-3 stimulus generation
- **Issue #111** (closed): Use the shared single-unit runner for 100BASE-TX signal-detect debugging
- **Issue #64** (closed): RX front end: the 2.80 V 10BASE-TX launch pushes the equalizer output up to 17 mV past the D10 VBD screen
- **Issue #113** (closed): Reuse the shared request writer for RMII regression mutations
- **Issue #102** (closed): Import shared TX grading without loading the line-driver campaign
- **Issue #55** (closed): Verify the 100BASE-TX receive front end through the 100 m channel: eye, sequence, grid and terminal voltages
- **Issue #105** (closed): Share RX pin and MDI extrema definitions and compute each full bench window once
- **Issue #71** (closed): Remove the unused extra_subckts injection hook from the sim harness
- **Issue #79** (closed): Remove the single-point rx-fe-dc-ac bench, which duplicates rx-fe-ac-grid
- **Issue #98** (closed): Share RMII far-end MLT-3 stimulus generation for frames and malformed symbols
- **PR #97**: Re-run the RX front end campaign on the fleet and grade only trees that ran the staged decks (issue #55)
- **PR #100**: perf(sim): load each bias-generator testbench once per stage (issue #99)
- **PR #101**: refactor(sim): run the squelch campaign's debug unit through harness.batch.run_local
- **PR #96**: refactor(verification): share one scratch request builder across the four RTL fault regressions (issue #87)
- **PR #94**: refactor(sim): use the harness PVT grid in five analog campaigns
- **PR #92**: feat(rtl): RMII Rev 1.2 MAC interface with golden model, bench and CI job (issue #46)
- **PR #93**: sim(rx-squelch): launch the fleet job without blocking, name refused launches, sweep the data check (issue #66)
- **PR #90**: refactor(sim): share the campaigns' run_local and fleet_summary through harness.batch
- **PR #91**: Equalizer tail mirror at 41/40 um restores the nominal 100 m decode; RX campaign record (issue #55)
- **PR #89**: test(sim): characterize signal detect at the hot slow corner
- **PR #82**: sim(rx-front-end): record on the mirrored-tail netlist; the 100 m sequence check fails
- **PR #84**: fix(sim): batch submit hands klt the harness's PDK install; VCO bench checks the staircase rises (issue #50)
- **PR #85**: feat: recover 100BASE-TX data with an eight-phase digital CDR
- **PR #86**: fix: drive the squelch bench in receiver Manchester order
- **PR #83**: fix(rtl): 10BASE-T Manchester in IEEE 802.3 order, a 1 low then high (issue #45)
- **Issue #74** (closed): Remove the unused *_spread_pct check kinds and allow_unswept_axes from the sim harness
- **Issue #73** (closed): Remove the unfilled layout/toolchain.json starter pin, which no layout runner reads
- **Issue #99** (closed): Load each bias-generator testbench once per stage instead of 496 times
- **Issue #95** (closed): Reuse the harness single-unit runner for 10BASE-T squelch debug runs
- **Issue #87** (closed): Share the scratch request builder for four cocotb RTL fault regressions
- **Issue #88** (closed): Use the harness PVT grid in five analog campaigns
- **Issue #46** (closed): Add the RMII interface with TX and RX elasticity buffers, and run the cocotb benches in CI
- **Issue #81** (closed): Share the copied run_local and fleet_summary helpers across the sim campaigns
- **Issue #47** (closed): Design the 100BASE-TX phase-picking CDR: decision record, RTL and lock and jitter bench
- **Issue #45** (closed): 10BASE-T Manchester polarity is reversed relative to IEEE 802.3 (transmit, receive and golden model)

### 2026-12-25

- **PR #78**: 10BASE-T receive comparator with squelch and bench (tt only; M45 grid pending)
- **PR #80**: feat(sim): MDI return-loss bench for spec row 16 (M45 record pending)
- **PR #76**: Add 100BASE-TX signal detect circuit, filter and bench (first point only; grid pending)
- **PR #75**: feat(design): RX slicer threshold at 450 mV; 100 m sequence record is on the ideal-tail netlist (issue #55, partial)
- **PR #77**: feat(analog): bias generator from the pinned bandgap (M81 campaign pending)
- **PR #72**: docs(sim): index all 27 spec rows in sim/spec-coverage.md, with a test
- **Issue #68** (closed): Add an MDI return-loss bench for the TX and RX pairs over 1 to 31.25 MHz (spec row 16)
- **Issue #65** (closed): Design the bias generator from the pinned gf180-bandgap reference and replace the ideal current sources
- **Issue #69** (closed): Add sim/spec-coverage.md indexing all 27 spec rows, with a test that keeps it complete

### 2026-12-24

- **PR #63**: feat(sim): RX front end through the channel: the whole campaign on the batch fleet, every grid graded (issue #55)
- **PR #62**: refactor(sim): stage the campaigns' decks through harness.batch.relocate
- **Issue #61** (closed): Replace the two copied transport_deck() functions in the sim campaigns with harness.batch.relocate()
- **PR #59**: feat(sim): RX front end through the 100 m channel: line/replay transient benches, terminal bench, AC grid and grader (issue #55)
- **PR #57**: fix(sim): TX line driver -- score the NLP, fix the 10BASE-TX bench bias, re-size the pre-driver and trim ladder (#54)
- **PR #56**: feat(design): 100BASE-TX receive front end with a 2-bit equalizer and MLT-3 slicers, single-corner record
- **PR #53**: Clock multiplier: DR-0002, multiphase oscillator and open-loop bench (M45 record blocked on fleet capacity)
- **PR #52**: feat(design): current-mode TX line driver with 6-bit trim, benches and schematic evidence
- **Issue #54** (closed): Close the open TX line driver work from #48: rows 10/12/14 failures, 45-point grid, negative controls
- **Issue #49** (closed): Draw the 100BASE-TX receive equalizer and MLT-3 slicers with a single-corner DC and AC record
- **Issue #48** (closed): Draw the current-mode TX line driver with 6-bit amplitude trim and simulate it into the reference network

### 2026-12-22

- **PR #42**: docs: source Clause 28 arbitration defaults
- **Issue #41** (closed): Source the provisional Clause 28 arbitration timers and acknowledge burst count
- **PR #40**: feat(rtl): add Clause 28 auto-negotiation with FLP bursts, arbitration and parallel detection
- **Issue #36** (closed): Add Clause 28 auto-negotiation: FLP bursts, arbitration and parallel detection
- **PR #38**: feat(rtl): add the 10BASE-T digital line side with Manchester coding, link integrity and jabber
- **Issue #35** (closed): Add 10BASE-T digital line side: Manchester coding, link integrity and jabber

### 2026-12-21

- **PR #33**: docs: write the roadmap

### 2026-12-20

- **PR #32**: feat: add the Clause 22 management slave, model and cocotb bench
- **Issue #31** (closed): Add the Clause 22 MDC/MDIO management interface (registers 0-6) with a golden model and cocotb bench
- **PR #29**: feat: add the 100BASE-TX line-coding chain with its golden model and bench
- **Issue #18** (closed): 100BASE-TX line coding chain: golden model, RTL and cocotb bench for scrambler, NRZI and MLT-3 (spec row 22, section 6.4)

### 2026-12-19

- **PR #27**: fix: reject unsupported suffixes in the SPICE value helper
- **Issue #26** (closed): spice_value silently reads an unsupported SPICE suffix as no suffix
- **PR #24**: fix: correct tera and giga multipliers in SPICE value helper
- **Issue #23** (closed): Fix giga and tera multipliers in external-model SPICE value tests
- **PR #22**: feat: add the spec section 4 external models under sim/models
- **Issue #17** (closed): Commit the spec section 4 external models under sim/models/ (reference network, center-tapped transformer, Cat 5 channel with loss fit, Thevenin launch)
- **PR #20**: fix: grade the TX waveform on peak levels, symmetry and edge mismatch
- **Issue #16** (closed): Re-source the TX waveform limits and grader from proposed spec rows 9, 11 and 12 (peak amplitude, symmetry, edge mismatch)

### 2026-12-18

- **PR #7**: docs: propose the 10/100BASE-TX target spec and DR-0001
- **Issue #1** (closed): Draft and ratify the target spec

### 2026-12-17

- **PR #13**: Bump Repo Skills 0.29.15 -> 0.29.20

### 2026-12-16

- **PR #11**: fix: run all pytest suites in CI and fail on an empty test suite
- **Issue #6** (closed): CI unit-test discovery never descends into sim/, verification/ or views/
- **PR #8**: feat: add analog channel and digital verification harness layers
- **Issue #3** (closed): Bootstrap block-specific simulation and verification harness extensions
- **PR #5**: chore: add signoff manifest, repo hygiene checks and CI workflow
- **Issue #2** (closed): Bootstrap T1 item 10 signoff manifest and CI workflow
