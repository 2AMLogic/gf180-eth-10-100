# verification

cocotb testbenches. Recorded results are append-only evidence: a re-run
mints a new record, and a correction cites the record it supersedes rather
than editing it.

## Contents

- `eth_10_100_pcs` loopback smoke -- the minimal PCS stub
  (`rtl/eth_10_100_pcs.v`: 4B/5B encode, loopback mux, decode; since
  issue #51 the runner's default request and a smoke test of the harness,
  no longer the toplevel of `flow/`):
  - `pcs_code_groups.py` -- the golden 4B/5B table (IEEE 802.3 Clause 24),
    written from the standard with no structure shared with the RTL, so
    comparing against it catches the RTL's mistakes rather than a shared one.
    Pure standard library, importable outside the simulator.
  - `test_pcs_loopback.py` -- the cocotb testbench: the encoder emits the
    standard's code groups; 512 random nibbles round-trip through the
    loopback unchanged; the loopback is a mux, not a short; control groups
    decode to neither data nor error and every invalid group raises
    `rx_error` (a planted fault the decoder must flag); reset clears every
    output register. Sampling follows `gf180-usb2-phy`'s testbenches: drive
    on a `FallingEdge`, read registered outputs on the `FallingEdge` after
    the `RisingEdge` that clocked them.
  - `request-pcs-loopback.json` -- the `klt.functional_verification.request/1`
    document for `klt functional-verification` (the sibling canary's runner,
    which yields the evidence envelope).
- `eth_100basetx_line` 100BASE-TX line coding -- the scrambler, NRZI and
  MLT-3 chain (`rtl/eth_100basetx_line.v`), for proposed spec row 22 and
  section 6.4 (no spec row is claimed as met):
  - `pcs_line_model.py` -- the golden model of the transmit and receive
    chain: 4B/5B framing with /J/ /K/, /T/ /R/ and /I/ on top of
    `pcs_code_groups.py`, the 11-bit side-stream scrambler (x^11 + x^9 + 1,
    reset value all ones) and its descrambler with the synchronisation rule,
    NRZI, and MLT-3 encode and decode. Plain functions and two small
    classes over bit lists, written from the coding rules with no structure
    shared with the RTL. Its docstring fixes the conventions a bit-exact
    comparison needs: serial bit order (Clause 24 table order, leftmost bit
    first), scrambler polynomial and seed, NRZI polarity, the initial
    MLT-3 state, the receiver's lock rule (11 bits of history and a 22-bit
    run, inside the 88-bit window row 22 cites), reacquisition when IDLE
    reveals a different phase during the delimiter hunt, and the level
    encoding on the RTL's ports.
  - `test_pcs_line.py` -- the cocotb testbench. The three transmit
    observables (scrambled bit, NRZI level, MLT-3 level) equal the model's
    on every unit interval over 2^14 symbols of scrambled IDLE and over
    framed pseudorandom, all-zero and alternating payloads with legal
    delimiters and interpacket gaps; the receiver's output registers equal
    the model's parse of the same stream on every unit interval, through the
    symbol loopback and from an external line the model drives from
    scrambler phases and line levels of its own (descrambler lock is
    measured against the 88-bit window). Literal wire vectors check transmit
    and external receive bit order and lock recovery after starting in
    payload. A corrupt in-frame group pulses `rx_error` while the receiver
    keeps its alignment through isolated /I/ and /T/ groups. Two aligned
    IDLE groups close a frame missing its delimiter with `rx_error`, and
    `rx_eop` is reserved for a complete /T/ /R/. After a lost MLT-3 symbol,
    the bench checks that independent scrambled IDLE restores lock and
    the next frame arrives intact. Reset clears the receive state.
  - `request-pcs-line.json` -- the request for that bench, separate from the
    smoke request so the two simulations stay reproducible apart.
- [`request-cdr.json`](request-cdr.json) exercises `eth_100basetx_cdr` and
  the same line receiver under the proposed §6.2 acquisition and tracking
  stimuli. [`cdr_stimulus.py`](cdr_stimulus.py) samples an ideal continuous
  MLT-3 waveform on eight clock phases. [`test_cdr.py`](test_cdr.py) checks
  transmitted UI indices, line levels, descrambler alignment, decoded
  nibbles and frame boundaries. It includes directed phase wraps and
  negative controls for a frozen loop and excessive jitter. A directed
  check covers every signed correction and verifies the selected symbols
  and count across freeze and wrap. The 1 kHz point alone takes over 1.25
  million clocks per rate. See the [acquisition and jitter results](records/20261229-234402-917a63f-cdr.md)
  for the registered loop and the comparison with the original sweep.
- `eth_mdio` Clause 22 management slave (`rtl/eth_mdio.v`), for proposed
  spec row 6, row 22 and section 6.4 (no spec row is claimed as met):
  - `mdio_model.py` -- the golden model of the MDC/MDIO slave: a scanner
    over the station's bit stream that says what the PHY puts on MDIO after
    every rising edge, and the register table of registers 0 to 6 with
    their reset values, writable bits, latches and events. Written from
    the frame format and the register rules with no structure shared with
    the RTL. Its docstring records the bit-level rules and where each comes
    from (Clause 22 as the datasheets the spec's row 6 cites tabulate it:
    DP83822 SNLS505H Tables 8-1 to 8-7, DP83848C SNLS266E Tables 6-9 to
    6-16, and the SMI protocol table). Pure standard library.
  - `mdio_tb.v` -- the test-only top: the standalone runner takes no
    parameter overrides (`klt functional-verification` does accept
    `request.parameters`, but the two runners share one request), and the
    slave refuses to elaborate without its PHY address and identifier, so
    both are given here as fixtures of the
    bench (address 3, identifier `0x0BADC0DE`: neither half a palindrome,
    so a LSB-first read cannot pass for an MSB-first one). The slave's
    register extension (addresses 7 to 31, issue #51) is tied off here
    with `ext_rd_data` at 0, so the bench's model, which has those
    addresses read 0 and ignore writes, is unchanged.
  - `test_mdio.py` -- the cocotb testbench. The station drives MDIO on the
    falling edge of MDC and samples it on the rising edge; the PHY samples
    on the rising edge and launches on the falling edge, and both edges of
    every bit time are compared with the model, drive and release included
    (`mdio_oe` as well as the line: in Icarus a testbench deposit
    supersedes a DUT driver, so a wrongly driving PHY does not show as X).
    At 400 ns and 50 ns MDC periods (2.5 and 20 MHz) against the spec's
    50 MHz `clk`, a random mix of writes and reads over all 32 addresses
    matches bit for bit and the `clk`-domain copy of the register block
    follows every write with one pulse per reset or enabled restart request.
    Literal wire vectors check the frame, the turnaround zero, MSB-first
    data, the reset values and the writable masks without the model. A
    frame for another PHY address, a 31-bit preamble, start `00`, opcodes
    `00` and `11` and a read whose first turnaround bit is low are ignored
    and the next frame decodes with no reset in between; the reset bit
    restores the defaults and reads 0; read-only bits ignore writes; link
    status retains outages sampled on the PHY clock while MDC is stopped,
    and the fault events latch high until read; an
    asynchronous reset releases the line at once; 200 idle periods draw no
    drive and a 132-one preamble decodes.
  - `request-mdio.json` -- the request for that bench, naming `mdio_tb`.
- `eth_10baset` 10BASE-T line side (`rtl/eth_10baset.v`): Manchester coding,
  link integrity and jabber, for proposed spec row 22 and section 6.4 (no
  spec row is claimed as met):
  - `eth_10baset_model.py` -- the golden model: the preamble and SFD as
    wire-order bits, Manchester as half-bit levels, the start-of-idle, a
    decoder that starts at each transition and walks half-bit cells from
    the half bit before it, a transmitter
    written as a cell-level schedule builder (frames, link pulses on
    schedule, the jabber cut-off and release) and the link monitor as a
    per-cycle rule. Plain functions and three small classes over bit
    lists, written from the coding and timing rules with no structure
    shared with the RTL. Its docstring fixes the conventions a bit-exact
    comparison needs and names the source of every timer: the spec's
    100 ns and 16 ms link pulse and 50-150 ms link-failure window, and,
    marked **confirm**, the DP83848C datasheet's seven link pulses to link
    up, 85 ms and 500 ms jabber timers and 250 ns end-of-packet high time,
    and the choices (a 56-bit minimum preamble, 50-200 ns pulse
    recognition). The Manchester order is the IEEE 802.3 convention, a 1
    low then high, sourced in the docstring to Microchip AN2371 section
    2.2 and not marked confirm: issue #45 found the RTL sending the
    reverse, and the model with it. Pure standard library.
  - `eth_10baset_tb.v` -- the test-only top, the bench's `hdl_toplevel`:
    the standalone runner takes no parameter overrides, so the block's
    spec-timed parameters (16 ms, 64 ms, 85 ms and 500 ms are millions of
    cycles at its 100 MHz clock) are shortened here for the bench; the
    module's own defaults are checked against the spec's numbers by the
    hermetic suite.
  - `test_10baset.py` -- the cocotb testbench. The IEEE 802.3 Manchester
    order, a 1 low then high, is checked against nothing of the model's:
    a line and expectations written in the bench from the order alone show
    a 16-octet frame's every cell (the preamble's first 1 and the SFD
    included) and a frame started at the end of a start-of-idle sending
    the complement of each bit then the bit, and a 64-octet frame and one
    ending in a 1 coming back whole with an eop each, no error and the
    link up (the model had the order reversed with the RTL, issue #45;
    the hermetic suite reads from the bench's text that this test reaches
    nothing of the model). The transmitter's level,
    enable and jabber flag equal the model's schedule on every cycle for
    all-zero, all-one, alternating and pseudorandom frames offered off the
    cell grid, with the literal preamble, SFD, start-of-idle and link
    pulse schedule checked without the model; a frame held past the
    cut-off is cut off, flagged as a level and released only after the
    release time. The decoder recovers model-encoded frames bit for bit
    and flag for flag at all ten sampling phases (the line shifted 0 to 9
    ns against the clock), at 0 and +-100 ppm rate offset, with every
    transition jittered by +-2 ns; a (0,0) or (1,1) cell in the payload,
    an inverted frame, short preambles and a noise pulse do what the model
    says. `link_up` follows seven link pulses or a frame, drops one link
    failure time after the last activity, and ignores pulses of 20 ns and
    300 ns and one missing pulse, within four cycles of the model's rule.
  - `request-10baset.json` -- the request for that bench.
- `eth_autoneg` Clause 28 auto-negotiation (`rtl/eth_autoneg.v`): FLP
  bursts, the base-page exchange, arbitration and parallel detection, for
  proposed spec rows 7 and 22 and section 6.4 (no spec row is claimed as
  met):
  - `autoneg_model.py` -- the golden model: the link code word as wire-order
    bits, a burst as a list of pulse start times, the receiver as a walk
    over pulse times against the inclusive clock and data windows, the
    ability, acknowledge and consistency matches as functions over word
    lists, priority resolution as a scan of the priority list, and
    parallel detection. Pure standard library. Plain functions over lists
    and one parameter class, written from the burst format and the rules with no
    structure shared with the RTL. Its docstring names the source of every
    rule and timer: the spec's section 6.4 numbers, and, marked
    **confirm**, the UNH-IOL Clause 28 knowledge base (pulse positions,
    three consecutive consistent bursts), the DP83848C datasheet (priority
    order, parallel detection, a break link time of about 1500 ms), an
    IEEE 802.3cg presentation quoting the 1200 to 1500 ms break link
    timer, and the [UNH-IOL Clause 28 Auto-Negotiation State Machine Base
    Page Exchange Test Suite, v6.4](https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/State_Machine_Suite/IEEE802.3_CL28_BPE_TestPlan_rev6.4.pdf).
    The four project defaults below remain **confirm** against IEEE 802.3.

    - Test 28.3.2 gives 500 to 1000 ms for a single ready link in parallel
      detection. The block waits 750 ms before sampling the ready inputs.
    - Test 28.1.6, results (a) and (b), gives 750 to 1000 ms for 10BASE-T
      and 100BASE-TX. The block allows the resolved link 800 ms to come up.
    - Test 28.2.11 gives 50 to 150 ms from one burst's end to the next
      burst's start. The block uses a separate no-word timeout of 64 ms
      (four nominal burst periods) to break a match run.
    - Test 28.2.4 counts 6 to 8 additional transmitted acknowledge bursts
      after the match. The block sends eight after receiving the three
      matching acknowledge words.
  - `autoneg_tb.v` -- the test-only top, the bench's `hdl_toplevel`: `u_a`
    and `u_b` with shortened timers joined back to back, `u_mdio`
    (`rtl/eth_mdio.v`) as the register side of `u_a` when `mdio_sel` is 1,
    and `u_def`, whose section 6.4 timers are the module's defaults (only
    the three arbitration timers section 6.4 does not give are shortened,
    so that it starts sending within reach). It generates the 50 MHz clock
    itself and clocks only the instances a test uses, so that 19 ms at the
    default timers costs the bench no event per cycle; `pma_en` stands in
    for the two technologies' link monitors (a technology is ready at both
    ends while both enable it), and `naive_en` adds at each end a 10BASE-T
    link monitor that counts every pulse as a link pulse, fast ones
    included.
  - `test_autoneg.py` -- the cocotb testbench, driven by events rather than
    by every cycle. Transmit: every burst of one-hot, extreme and
    pseudorandom words equals the model's schedule pulse start for pulse
    start, with the pulse width and the burst period, and literal
    positions. Defaults: `u_def` sends 100 ns pulses, 17 clock pulses
    125 us apart, data pulses 62.5 us after their clock pulse, 22 and 31
    pulses for two words and bursts 16 ms apart, all against literals, and
    its receiver takes bursts at 111 and 139 us and at 55.5 and 69.5 us
    and rejects a pulse 20 ns outside either window. Receive: both ends of
    both windows are taken in every interval tried and the first
    representable time outside is not; 16 and 18 clock pulses, a second
    data pulse, a pulse after the last clock pulse and link pulses a burst
    period apart are no word, and a marker burst after each case is taken.
    Acknowledge, with no link selected: two identical words and a changed
    third draw none, the third of three does (on the wire and on
    `ability_match`); the acknowledge bit is ignored for that match and
    required three times running for the next; acknowledging words that
    differ from the word acknowledged restart the exchange; exactly eight
    acknowledging bursts follow; a rejected burst breaks a run; a silent
    partner restarts it after the idle time; the partner's next page bit
    is reported and none is sent. Back to back: all 225 pairs
    of non-empty advertisements over the four modes, the second instance
    restarted a varying time after the first, resolve at both ends to the
    model's mode and to literal vectors, with the other's word and a
    link, or -- with nothing in common, or different selectors -- complete
    the exchange, enable nothing and restart. Parallel detection: one
    ready link gives that speed at half duplex after exactly the wait
    time, two give the fault for the break link time, again while both
    stay ready; an unadvertised half duplex mode gives no link and a burst
    during the wait returns to the exchange. Fast link pulses: a ready
    level that rises in the middle of a burst starts no parallel
    detection and the burst's word still counts, and with a link monitor
    that counts fast link pulses at both ends, restarted together and
    apart, the exchanges resolve as before with no parallel detection.
    Management: through
    `rtl/eth_mdio.v` at 2.5 and 20 MHz MDC, registers 1, 5 and 6 read
    nothing before the exchange, a parallel detection fault latched until
    read, and the result with its latches after the exchange,
    register 4 sets what the partner receives, register 0 restarts,
    resets and disables, and with MDC stopped through an exchange only the
    page received latch is missing. Restart, reset, the register block's
    reset pulse and a disable each clear every result at once, and words
    received before a restart do not count after it.
  - `request-autoneg.json` -- the request for that bench, naming
    `autoneg_tb`.
  - `run_cocotb.py` -- the runner that needs no `klt` and no PDK: it reads a
    request, checks its optional `iverilog` version with `iverilog -V`,
    builds with Icarus and runs cocotb's first-party `Runner` API, and
    derives the verdict from the run's `results.xml`, never from the
    simulator's exit code. Exit `0` pass, `1` fail or could not run, `77`
    skipped when a prerequisite is missing or the installed version differs
    from the requested version. Both `--check` and the simulation report the
    reason. The standalone runner accepts `requires_tools` entries with an
    `iverilog` name and an optional version. It defaults to the smoke
    request; pass `--request` for the line bench.
- `test_10baset_squelch.py` -- the cocotb bench for
  `rtl/eth_10baset_squelch.v` (issue #66): a pulse under three clock periods
  never passes and one over four always does; link pulses give one output
  each and no carrier; alternating excursions raise carrier before the data
  comes out, with the whole level sequence, including a first half bit too
  narrow for the width filter; slow alternation never raises carrier.
  - `request-squelch.json` -- the request for that bench.
- `tests/` -- the pytest suite. Hermetic: the golden models (`test_pcs_code_groups.py`,
  `test_pcs_line_model.py`: every data and control code group, MLT-3 output
  that never steps straight between +1 and -1, the 2047-bit minimum period of
  the scrambled IDLE bitstream against the 8188-bit period of its MLT-3
  levels, descrambler lock inside the 88-bit window from every scrambler
  phase, frames recovered unchanged; `test_mdio_model.py`: the frame as
  literal bit strings, the turnaround zero and MSB-first read data, every
  malformed frame dropped with the next one decoded, the register reset
  values, masks, latches and events against literals from the datasheet
  tables), request validation, the verdict read from `results.xml` (a
  passing run, a planted failure, an all-skipped and an empty regression)
  and the skip path, every planted fault still in its one place in the
  10BASE-T RTL, and the 10BASE-T order test reaching nothing of the golden
  model, read from the bench's text; `test_10baset_model.py`: the
  preamble and SFD and the Manchester cells as literals, the decoded bits
  of round-tripped frames, inverted, short-preamble and violated streams,
  the transmitter's schedule written out cycle by cycle for a small
  configuration (link pulses, frame start off the grid, start-of-idle,
  jabber cut-off, release and restart), the link rule's change points,
  and the module's own parameter defaults read from the RTL's text
  against the spec's numbers; `test_autoneg_model.py`: the burst schedule
  as literal pulse times, both ends of both receive windows and one cycle
  outside each, bursts of the wrong length, the three match rules, all 16
  sets of common modes against their highest, parallel detection, the
  module's own parameter defaults read from the RTL's text against the
  section 6.4 numbers in nanoseconds and in 50 MHz cycles, and the bench
  top leaving those defaults alone on `u_def`. Marked `simulator`: all five
  committed requests run clean through cocotb + Icarus, a planted failing
  testbench is reported as a failure, a temporary fault in each line-coding
  stage (scrambler tap, NRZI polarity, MLT-3 state) fails the line bench
  with the transmit comparisons and leaves the external-line tests passing,
  a temporary fault in the management slave (a turnaround that drives 1,
  LSB-first read data, an ignored PHY address, an accepted 31-bit preamble)
  fails the management bench on the tests that look at that behaviour and
  no other, a temporary fault in the 10BASE-T block (inverted Manchester
  polarity on the payload or at the start of a frame, a hunt that takes
  the first transition for a cell boundary, every other link pulse
  missing, the jabber timer disabled, the decoder inverting its bits)
  fails the 10BASE-T
  bench on the tests that look at that behaviour and no other, a temporary
  fault in the auto-negotiation block (an acknowledge after two words,
  10BASE-T full duplex ranked above 100BASE-TX half duplex, data pulses in
  swapped positions, a ready link acted on in the middle of a burst) fails
  the auto-negotiation bench on the tests that look at that behaviour and
  no other, the slave
  refuses to elaborate when its instantiation leaves
  out the PHY address or the identifier, and -- where `klt` is installed --
  every request passes through `klt functional-verification`. These skip,
  with the reason, when `iverilog`, `cocotb` or `klt` is absent.

The port lists are provisional: the nibble interface's width, clocking and
rate (RMII 50 MHz vs MII 25 MHz), the 10BASE-T block's MAC-side bit
stream, its own 100 MHz clock, the receiver CDR and the auto-negotiation
block's clock, timers and line-side pulse and link-ready ports belong to
the real design and the ratified spec (issue #1).

## Digital top level (issue #51)

`test_top.py` with `eth_top_tb.v` and `request-top.json` benches
`rtl/eth_10_100_top.v`, the integrated top, as two PHYs back to back: the
one under test (`u_a`, with its management station) and a link partner
(`u_b`, with its own station). The 10BASE-T channel and the signal detect
comparators are wired in the test-only top and each mdio line goes through
that file's model of the pad cell (the top hands the pad `mdio_i`,
`mdio_o` and `mdio_oe`); the 100BASE-TX channel is the bench's sampler,
which hands each PHY the far side's symbol stream as the eight slicer
samples of every 125 MHz clock, the symbol changing 3 ns into the word, so
the CDR inside each PHY tracks a phase. The timers are shortened as
`autoneg_tb.v` and `eth_10baset_tb.v` shorten them, with the fast link
pulse position kept longer than the 10BASE-T link monitor's quiet time so
that monitor still counts fast link pulses as link pulses, as it does on
the spec's timers. Proposed spec rows 5 to 7, 10 and 21 and section 6.3;
no spec row is claimed as met. The [record](records/20261227-091212-0ba17cf.md)
lists the results; [synthesis](../flow/records/20261227-082924-0ba17cf-synthesis.md)
and the [pre-route STA estimate](../flow/records/20261227-083037-0ba17cf-sta.md)
are under `flow/records/`.

- TX disabled until provisioned (section 6.3): with nothing written, with
  a wrong commit key and with a commit before both codes were written, the
  driver stays off in forced 100BASE-TX, forced 10BASE-TX and enabled
  auto-negotiation (the arbitration reaches its transmit state and sends
  nothing for three burst periods); both codes written, read back and
  committed bring it on, and the first emission in each mode is whole: the
  idle stream from a quiet line under the MLT-3 cycle, a complete normal
  link pulse a period ahead of the next, and a first fast link pulse burst
  that is `autoneg_model.py`'s schedule of the advertisement pulse for
  pulse. A sequence cut by reset commits nothing; a second commit while
  committed is rejected and a shadow write changes nothing in use;
  disable, write and commit change one code; a hardware reset and
  register 0's reset each clear the committed state. The reference start-up
  gates the transmitter with the commit, and losing it silences the line.
- Two links: both PHYs provisioned and advertising every mode negotiate
  100BASE-TX full duplex through the channel (signal detect and
  descrambler lock inside each PHY); then register 4 restricted to
  10BASE-TX on both sides and a restart through register 0 drop the link
  and negotiate 10BASE-TX full duplex, the RMII speed following. At each
  speed frames of 64, 65 and 300 (150 at 10 Mb/s) bytes pass A to B and
  B to A: a MAC decode of each RMII interface (RX_DV the OR of the two
  CRS_DV samples of a nibble, di-bits paired from each frame's own first
  di-bit, the zero di-bits under carrier before a preamble and the
  false-carrier indication dropped) recovers exactly the frames the other
  MAC sent, with no error flag and no `eth_rmii.v` fault bit. For each
  link register 1 reads auto-negotiation complete with the link latched
  low then up, register 4 as written, register 5 the partner's word with
  its acknowledge bit, register 6 page received latched then cleared, the
  vendor status registers clean, and register 0 exactly `0x1000`: the
  negotiated speed and duplex are in no bit of registers 0 to 6 but in
  register 5 and the top's `speed_100`/`full_duplex`, which equal
  `autoneg_model.resolve` of the two words. When the partner's 100BASE-TX
  driver goes silent at the restart, the PHY whose driver just stopped
  sees the receiver still descrambler-locked for the 20 us its signal
  detect takes to release, and its RMII shows the false-carrier
  indication (RXD 10 under CRS_DV) meanwhile; a MAC discards it.

## Signal detect (issue #67)

`test_signal_detect.py` with `signal_detect_tb.v`, `signal_detect_model.py`
and `request-signal-detect.json` benches `rtl/eth_signal_detect.v`: assert and
release times with 1 ns pulses on either input; no assertion for NLPs or FLP
bursts; release with only FLP-spaced pulses present; random active / quiet
window runs against the model.

## RMII MAC interface (issue #46)

`test_rmii.py` with `rmii_tb.v`, `rmii_model.py` and `request-rmii.json`
benches `rtl/eth_rmii.v` beside the two line blocks it serves: the cocotb
bench acts as the channel and an ideal CDR on the 100BASE-TX side (it hands
`eth_100basetx_rx` the symbols whose unit-interval centres fell in each
125 MHz clock: zero, one or two) and puts a far-end `eth_10baset` on its
own clock at the rate offset on the 10BASE-T side. `rmii_model.py` is the
golden model: the RMII cycles of a frame as plain lists, written from the
RMII and Ethernet rules with no structure shared with the RTL.

- Transmit at 100 Mb/s: the first preamble octet is consumed, the nibbles
  the line block accepts are the model's, and through the line block's
  loopback the frame returns on RMII as the model lists it.
- Transmit at 10 Mb/s: the preamble and SFD are consumed, the bits the
  10BASE-T block samples at its cell starts are the model's, and the
  far-end block at +100 ppm recovers the frame bit for bit.
- A transmit frame starting one REF_CLK period after an idle speed change
  reaches the newly selected line path in both directions.
- Receive elasticity (proposed row 21): the source at +100 ppm and at
  -100 ppm over two 1526-byte frames and a short one at each speed, every
  RMII cycle as the model lists it and no `fault` bit set; a buffer cut
  below what the path needs fails these tests (the negative control in
  `tests/test_run_cocotb.py`).
- At both speeds the bench decodes MAC RX_DV from pairs of CRS_DV samples
  for two valid-FCS frames with 36-, 60- and 96-bit gaps. It checks two
  distinct receive intervals, every di-bit and the spacing between
  preambles. At 100 Mb/s the two /T/R/ groups add eight bit times to
  the specified IDLE interval.
- The bench observes line-side carrier onset and loss independently and
  checks early `crs_dv`, toggling as ordinary frames drain, and the final
  di-bit padding of a six-bit 10 Mb/s frame. The real 10BASE-T squelch
  provides the timing reference for a 32-bit preamble without SFD. Frames
  with a single 100 Mb/s nibble or two 10 Mb/s bits keep carrier continuous
  through the FIFO handoff. Isolated zeros in 100 Mb/s IDLE stay quiet.
  A bad SSD reports false carrier until IDLE, including over an embedded SSD.
- A fill–drain–refill sequence checks that a full FIFO rejects a write
  after pointer wrap and preserves the unread data. Both receive FIFOs
  report a single dropped write that falls between REF_CLK edges.
- An invalid 100 Mb/s code group replaces the rest of the frame with
  `01` di-bits. A bad /R/ corrupts a valid FCS and asserts `rx_er`.
  Single-bit substitutions of /I/ and /T/ for data have the same error
  extent. Manchester violations after zero, one, 200 and 202 payload bits
  end on complete error nibbles with ordinary drain timing. Both receivers
  accept the following clean frame. A second preamble and SFD within
  the same 10 Mb/s carrier event after an error must leave the FIFO free
  of stale data for the next event.
- The ideal CDR hands off each source symbol once at shifted simulation
  start times. Reset clears the RMII outputs.

## Running it

From the repository root:

```
python3 verification/run_cocotb.py --check
python3 verification/run_cocotb.py
python3 verification/run_cocotb.py --request verification/request-pcs-line.json --build-dir verification/_build/pcs-line
python3 verification/run_cocotb.py --request verification/request-cdr.json --build-dir verification/_build/cdr
python3 verification/run_cocotb.py --request verification/request-mdio.json --build-dir verification/_build/mdio
python3 verification/run_cocotb.py --request verification/request-10baset.json --build-dir verification/_build/10baset
python3 verification/run_cocotb.py --request verification/request-autoneg.json --build-dir verification/_build/autoneg
python3 verification/run_cocotb.py --request verification/request-signal-detect.json --build-dir verification/_build/signal-detect
python3 verification/run_cocotb.py --request verification/request-squelch.json --build-dir verification/_build/squelch
python3 verification/run_cocotb.py --request verification/request-rmii.json --build-dir verification/_build/rmii
python3 verification/run_cocotb.py --request verification/request-top.json --build-dir verification/_build/top
klt functional-verification verification/request-pcs-loopback.json --format json
klt functional-verification verification/request-pcs-line.json --format json
klt functional-verification verification/request-mdio.json --format json
klt functional-verification verification/request-10baset.json --format json
klt functional-verification verification/request-autoneg.json --format json
klt functional-verification verification/request-rmii.json --format json
pytest verification/tests -m "not simulator"
pytest verification/tests
python3 tools/run_cocotb_ci.py            # every committed request; a skip (exit 77) is a failure
python3 tools/run_cocotb_ci.py --negative-control --request verification/request-rmii.json
python3 tools/run_cocotb_ci.py --planted-faults   # the requests, then the planted-fault regressions of tests/
python3 tools/run_cocotb_ci.py --icarus-tests     # the requests, then the sim unit tests marked iverilog
```

CI runs all committed requests and then the Icarus-gated unit tests of
`sim/tests`, then repeats RMII with the receive bits swapped on a scratch
copy. The negative control checks `results.xml` for the 100 Mb/s loopback's
RXD mismatch on the first preamble di-bit.

`--icarus-tests` (issue #160) runs `sim/tests` under `-m iverilog` after the
requests -- the row 15 edge benches' committed-equals-generated guard and
the encoder checks, which the unit-test job skips because it installs no
Icarus -- and fails if any test there is skipped, failed or errored or none
ran. The interpreter needs `pytest` importable and Icarus on PATH.

`--planted-faults` is the one command behind the
[records](records/20261228-011605-44597cc.md) of the digital rows (issue
#135): after the requests it runs `verification/tests/test_run_cocotb.py`
under `-m simulator` with the `klt` pass-through tests deselected, and
fails if any test there is skipped, failed or errored, as a skipped request
fails the first half. The interpreter needs `pytest` importable as well as
`cocotb` and Icarus 13.0 on PATH; the run is serial and takes about an hour
on an unloaded host.

`run_cocotb.py` writes its build and test directories under
`verification/_build/` (git-ignored); pass `--build-dir` / `--test-dir` to
put them elsewhere. The management bench needs no clock other than the
spec's 50 MHz `clk`: the slave's serial engine is clocked by MDC. Keep
copies of the cocotb testbench modules out of `verification/` when
collecting with pytest: a scratch copy of a `test_*.py` under
`verification/_build/` is collected as a second module of the same name.
