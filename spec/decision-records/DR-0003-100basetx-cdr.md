# DR-0003 — 100BASE-TX clock and data recovery

**Status: proposed** · 2026-12-26 · Issue #47 · Feedback revised 2026-12-29 in #166

[DR-0001 D7](DR-0001-target-spec.md#d7--cdr-a-phase-picking-digital-loop)
calls for a free-running slicer and digital phase selection. This record
chooses eight phases, a transition detector and a phase accumulator with registered feedback
for [row 20](../target-spec.md#3-target-table). It confirms the phase count
assumed by [DR-0002 M2](DR-0002-clock-multiplier-oscillator.md) and changes
no target. The [registered-loop measurements](../../verification/records/20261229-234402-917a63f-cdr.md)
are interim under §2.3.

## Sampling clock

At 125 MBd a unit interval (UI) is 8 ns. With N evenly spaced phases the
tap spacing is 8/N ns and rounding to the nearest tap costs at most 4/N ns.
Each candidate below captures N two-bit levels in parallel and processes
one word per rising edge. The aggregate rate is N × 125 Msamples/s.

| Phases | Spacing | Half step | Word at 125 MHz | Aggregate | Multiplier and distribution |
|---|---|---|---|---|---|
| 4 | 2 ns | 1 ns | 8 bits | 0.5 Gsample/s | Buffer alternate outputs of the four-stage ring |
| **8** | **1 ns** | **0.5 ns** | **16 bits** | **1 Gsample/s** | Buffer both polarities of all four stages |
| 16 | 0.5 ns | 0.25 ns | 32 bits | 2 Gsample/s | Eight differential stages or interpolation, twice as many sampler clocks |

Eight is the smallest of these that keeps the half step below 0.1 UI.
It gets all taps directly from the proposed ring. Going to sixteen saves
another 250 ps of placement error but doubles the sampling and comparison
width. None of these choices requires a GHz logic clock.

The provisional §5 interface supplies the retimed word in time order,
tap 0 in `samples[1:0]`, through tap 7 in `samples[15:14]`. Codes 00, 01 and
11 denote zero, positive and negative as in the line decoder. Clock buffers,
sampler aperture, metastability containment and retiming into this domain
remain physical integration work. The 125 MHz logic has no derived clock.

## Edge measurement and update

1. Compare each pair of adjacent levels, including the previous word's last
   sample against tap 0. A change in either direction is a timing observation
   in MLT-3. If the first new level is at tap k, the crossing lies in
   (k − 1, k] ns, so use the midpoint k − 0.5 ns. Two changes can straddle
   a short UI in one word. Take the latest to use the freshest observation
   with at most one observation per word.
2. Aim 4 ns later. Store phase in 64ths of a nanosecond modulo 512, biased
   by half a tap so that the upper three bits choose the nearest tap. The
   biased target is (k − 0.5 + 4 + 0.5) × 64 modulo 512. Reset to tap 4
   (state 288) without any transmitter phase or rate information.
3. Subtract the current state from the target in nine bits. Signed
   interpretation gives the shortest error e in [−256, 255], resolving
   the antipodal tie toward earlier time. Register bits [8:2] of e, or
   zero for a word without a transition. On the following clock add
   `floor((e + 4) / 8)` modulo 512 to the current phase. This signed
   shift and round bounds the step at 32 counts (0.5 ns), so no update
   skips a tap. Rounding contributes at most half a count per update,
   or 4 counts (62.5 ps) at equilibrium. Asserting `freeze` holds the
   phase immediately and clears the pending step. Reset clears it too.
   Tie `freeze` low in service.

The registered error separates edge measurement from phase accumulation.
At 100 ppm the grid moves about 0.8 ps/UI, or 1 ns every 1,250 UI.
With nominal transition density ½ and gain ⅛ per observation the mean
coefficient is a = 1/16. The steady ramp lag is 0.8/a = 12.8 ps before
quantization. Following the last pending update, unchanged levels coast.
The bench times acquisition through the descrambler and frame decoder.

With input target x and phase p, the unquantized mean-density model is
`p[n+1] = p[n] + a (x[n−1] − p[n−1])`. The transfer function is
`H(z) = a z⁻² / (1 − z⁻¹ + a z⁻²)`. Both poles are inside the unit
circle (0.9330 and 0.0670). Writing u = 1 − cos ω, the half-power point
satisfies `4a u² + (2 − 6a) u = a²`. At 125 MHz the nominal bandwidth
is **1,379,448 Hz**, up from 1,284,399 Hz with same-word correction.
The selected tap is quantized and data dependent. With a 0.7 ns peak
tone, both the detector
and the output quantizer have 1 ns steps. Their measured fundamental
response can differ substantially from the linear model.

## Crossing a word boundary

The [CDR](../../rtl/eth_100basetx_cdr.v) uses the old pick to select this
word and registers the result for the next clock. The new pick in the table
includes the correction actually applied on this edge, measured one word
earlier. A frozen word uses its old pick and produces one symbol. An
earlier pick of 7 after 0 means that the next symbol center is at the far end of
this word. A later pick of 0 after 7 puts this symbol center in the next
word. At 100 ppm a clean stream gains or loses one UI per 10,000 local
clocks. A finite FIFO alone cannot absorb that difference indefinitely.

| Old → new pick | Symbols sent from this word | Effect |
|---|---|---|
| 0 → 7 | Tap 0 then tap 7 | Consume two, in order |
| 7 → 0 | None | Wait for tap 0 of the following word |
| Otherwise | Old pick | Consume one |

The [shared receiver](../../rtl/eth_100basetx_line.v) advances its entire
state once per supplied symbol. It clears event pulses once per local clock,
so an empty word cannot replay an event and a second step cannot erase an
event from the first. Two steps cannot complete two five-bit groups.
The existing fixed-rate line top always requests one step. TX is unchanged.
The [pre-route STA](../../flow/records/20261229-234402-917a63f-sta.md)
covers both symbol lanes at 125 MHz. The RMII receive FIFO crosses into
the reference-clock domain.

## Timing reserve and limits

The detector midpoint and tap selection can each cost 0.5 ns. As a planning
check, allowing the full 1.4 ns swing between a past observation and an
edge, plus 62.5 ps for arithmetic rounding, leaves 4 − 0.5 − 0.5 − 1.4 −
0.0625 = **1.5375 ns** before drift, sampling aperture or analog error.
This estimate assumes settled tracking on the same UI. It gives no bound
during transition starvation or after a wrong edge decision.

The bench measures the smaller distance to the two displaced UI boundaries
for every picked sample during tracking, including boundaries without a
transition. With registered correction the minimum margin was **2.6059 ns**
at 5 MHz and +100 ppm, 13.4 ps below the same-word result. The measured
peak gain was 1.0895 at 20 kHz and +100 ppm, with gain near 0.7 around
53–55 kHz in both campaigns. [Acquisition and jitter comparison](../../verification/records/20261229-234402-917a63f-cdr.md).

The reserve must cover
combined phase mismatch and clock noise, channel distortion, slicer timing
uncertainty and sampler setup/hold. Those effects can also change the
decisions themselves. Row 17 needs the joint voltage and timing experiment.
Row 20 still requires the §4.4 path, M81, RMII comparison and extracted
top level.
