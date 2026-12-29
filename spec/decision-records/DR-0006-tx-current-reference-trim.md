# DR-0006: TX current reference — a switched reference resistor provisioned per process case

- **Status**: proposed — schematic measurements of the trimmed generator
  recorded on #155 (2026-12-29). Not yet shown: row 10 under mismatch Monte
  Carlo and on an extracted netlist, and the receive path at the reset code
  over the grid (see "Consequences").
- **Date**: 2026-12-29
- **Proposed in**: issue #155
- **Related**: [DR-0001](DR-0001-target-spec.md) D8 (on-chip amplitude trim,
  host-side factory calibration), D11 (reference and bias allowance), D12
  (the adopted bandgap and the current generators designed here);
  [DR-0004](DR-0004-tx-sink-vgd-at-unprovisioned-codes.md) (TX sinks at
  unprovisioned codes); [`spec/target-spec.md`](../target-spec.md) rows 9,
  10, 14 and section 6.3
- **Supersedes**: nothing. DR-0001 D8 ruled out "an external bias resistor in
  place of the on-chip trim"; the resistor here is on chip and is itself
  trimmed on chip, so that ruling stands.

## Context

The bias generator (`design/bias_gen.sch`) closes one loop: an OTA drives a
PMOS source until the voltage across an on-chip poly resistor `RREF` equals
the bandgap's `vref`, so the unit current is `vref / RREF` and every output is
a unit-ratio copy of it. The loop is not the problem: `vfb` sits within
0.3 mV of `vref` at all 81 M81 points with at least 64 dB of gain (record
[`20261228-121401-f816ac9`](../../sim/bias-gen/records/20261228-121401-f816ac9.md)).
The resistor is. The library's resistor sections set `rsh_ppolyf_u` to 280 /
350 / 420 ohm/sq at `res_ff` / typical / `res_ss`, so `RREF` reads 19.2 / 24.0
/ 28.8 kΩ and `iref100` spans 1.975 to 3.019 mA, 1.53×, while the MOS families
alone move it about 1 %. The resistor alone reproduces the 1.53×; the MOS
corners alone give 1.01×.

Row 10's 64-code amplitude ladder is graded around nominal: it must reach 0.6
and 1.4 of nominal with no step above 1.6 %. A ladder whose unit current
scales with its reference can do that only if the reference spans at most
(0.6 + 63 × 0.016) / 1.4 = 1.149×, whatever its offset, unit size or
weighting. With the ideal reference the driver meets row 10 at 90 of 90
point-modes; with the real generator it meets 54 of 90 and misses at every
`ff` and `ss` point in both modes (record
[`20261228-084333-d2f2dca`](../../sim/tx-line-driver/records/20261228-084333-d2f2dca.md),
kept as the baseline): at `ff` the range below nominal is 29.3 to 32.1 % and
the step 1.86 to 1.94 %, at `ss` the range above nominal 20.7 to 26.5 %.
Those misses are a decision on the reference, not a sizing of the driver.

DR-0001 D8 lets a resistor set an absolute value only behind the TX trim, and
DR-0001 also ruled out an external bias resistor. What is left is to trim the
reference resistor on chip, which is a new provisioning step and therefore a
spec change.

## Decisions

| # | Decision | Rows |
|---|---|---|
| R1 | The reference resistor is trimmed on chip: an 18.4 kΩ `ppolyf_u` base in series with five binary-weighted segments (437.5 Ω × 1 / 2 / 4 / 8 / 16), each shorted by an NMOS on its bit of a 5-bit code `rtrim[4:0]`; the unit current rises monotonically with the code, 0.75× to 1.31× nominal at the typical sheet | 9, 10, 14 |
| R2 | One reference code per process case, selected at 27 °C / 3.30 V as the code whose `iref100` is nearest 2.4 mA (the lower code when two are equally near) and held over temperature and supply, as section 6.3 holds the amplitude codes | 9, 10, 14 |
| R3 | The reference code is factory-measured with the two amplitude codes, written to a vendor MDIO shadow field, read back and committed with them; the line driver is enabled only after that commit | 9, 10, 14 |
| R4 | `rtrim` resets to 0: every segment in, the lowest current (0.63× to 0.94× nominal over the resistor corners at 27 °C / 3.30 V). Until the host writes the code the receive front end runs at that bias and the line driver stays disabled | — |
| R5 | The bandgap keeps its own trim at code 32 (untrimmed); the reference code absorbs its ±2 % spread, which the trim range reserves | — |
| R6 | Row 10's limits (monotonic, ≥ 40 % range each way, step ≤ 1.6 %) and its `grade_trim` screen are unchanged | 10 |

### R1 — Why a switched resistor and nothing else

Any current reference is a voltage over a resistor, so its absolute accuracy
is the resistor's unless the resistor is trimmed. An external bias resistor is
ruled out by DR-0001, a resistor type with a tighter absolute spread does not
exist in this PDK's corner set, and a wider or finer driver ladder cannot
cross the 1.149× bound derived above. The switched resistor is the smallest
change that closes the gap: six resistors and five NMOS shunts around the
existing loop, which is untouched.

The trim needs two properties.

- **Range.** The nominal resistance the loop wants is 24 kΩ × (1 + bandgap
  error) / (sheet ratio × geometry error). Over the resistor corners the sheet
  ratio is 0.8 to 1.2; reserving ±2 % for the bandgap's untrimmed spread and a
  few per cent for geometry gives 19 kΩ to 32 kΩ. The string covers 18.4 kΩ
  (code 31) to 31.96 kΩ (code 0). On the grid the typical case sits at code
  18, `ff` and `res_ff` at 5 and 4, `ss` and `res_ss` at 27 and 28, leaving
  four steps down to 0 and three up to 31. Mismatch coverage is pending.
- **Resolution.** Around nominal the step is 1.6 to 1.8 % of current, so the
  residual after choosing the code is within ±0.9 %. The driver's largest step
  at nominal is 1.53 to 1.55 % against the 1.6 % limit (3 % of headroom), so
  the reference must stay within about +3 % of nominal; the residual and the
  held drift (−1.1 % at −40 °C from the poly's temperature coefficient, under
  0.1 % over supply) fit inside that with the current never above nominal by
  more than 0.9 %.

The shunts are NMOS with their gate at the bit's avdd level: about 20 Ω against
437 Ω for the least significant segment, which sits at vss where `VGS` is the
full rail, and under 1 % of the most significant segment at the top. Their
resistance is part of what the code is chosen against, so its own spread
matters only as drift: under 0.1 % of the reference over the grid.

### R2 — One code per process case, held

The selection is the reference's counterpart of section 6.3's rule for the
amplitude codes: choose once at the nominal supply and temperature for each
process case and hold. The code is a property of the die's sheet resistance,
not of the board, so the fixture measures it with the amplitude codes on the
same isolated board. Because the poly tracks itself, the held current moves
with the poly's temperature coefficient alone; over M81 that is −1.1 % at
−40 °C and under +0.1 % at 125 °C, and under 0.1 % over supply.

### R3 — Provisioning

The reference code joins the pair of amplitude codes in the same host-side
record and the same commit sequence: written to a vendor MDIO shadow field,
read back, committed together. Nothing changes in the reset handling of
section 6.3 except that the commit now carries three codes. Hardware enables
TX only after the commit and reference start-up complete, as before.

### R4 — Unprovisioned and reset behaviour

The integration must hold all five shunt gates low throughout the analog
supply ramp, including while the MDIO domain is off or in reset. The bias
generator exposes bare gate inputs. The top level must provide the clamp
and verify the handoff to a valid drive during power sequencing. Until
then the reset-current measurements assume driven gates.

`rtrim` resets to 0, which leaves every segment in the string and the current
at its lowest. Before the host writes the code the line driver is disabled, as
row 10 already requires, so no transmission depends on the reset code. The
receive front end, the squelch and the signal detector do see it: at 27 °C /
3.30 V `irx` is 31.5 µA at `ss`, 37.7 µA at `tt` and 47.0 µA at `ff` against
50 µA provisioned. Auto-negotiation therefore must not be enabled before the
reference code is committed. The RX dc/ac and terminal benches at `tt` with
the reset code are recorded beside the provisioned ones in the #155 record;
the receive rows over the grid at the reset code are not measured and are not
claimed.

### R5 — The bandgap stays untrimmed

The adopted bandgap has its own one-point trim (DR-0001 D12). Its output is
held at code 32 here, and the reference code absorbs whatever error that
leaves (±2 % untrimmed 3σ), because the reference code is chosen against the
current, not against the resistor. Trimming the bandgap as well would add a
second provisioning step for no row; if the bandgap is trimmed later, the
reference code is simply re-measured after it.

## Consequences

- Row 10 with the real generator: the reference current spans 1.53× untrimmed
  and about 1.0× trimmed; the real-bias trim sweep over M81 and its misses,
  if any, are in the #155 record. The baseline misses of record
  `20261228-084333-d2f2dca` stay as they were.
- Every other bias output moves with the reference: `iref10`, `irx` and the
  RX tails were 0.83× to 1.25× nominal over the resistor corners and are now
  within the residual of nominal after provisioning. The RX benches that
  depend on `irx` are measured with the provisioned and the reset code in the
  same record.
- A third code to provision. The fixture step and the host record gain one
  field; the MDIO shadow register map (DR-0001 D8, row 10) must carry it. The
  reset default is the lowest current, so the receive path before
  provisioning is biased below its characterized range (R4).
- Not covered by this record: mismatch Monte Carlo of row 10 with the trimmed
  reference (the kit's resistor mismatch envelope, spec section 2.2), the
  extracted netlist, the fixture and guard-band derivation for the reference
  code, and the receive rows at the reset code over the grid.
- The driver's step headroom at nominal stays at 3 %. A later driver resize
  that moves nominal from code 29 to 32 would widen it; that is not part of
  this record.
