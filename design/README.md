# design

Schematics (xschem) and their netlists. Every netlist here is generated from
its schematic with `./netlist.sh <cell>` (`klt netlist --block`); never edit a
`.spice` file by hand. `./netlist.sh <cell> --check` is the staleness gate.

## Cells

- `eth_rx_fe` -- the 100BASE-TX receive front end of DR-0001 D9 (issue #49),
  schematic-level work in progress, no spec row claimed:
  - `eth_rx_fe.sch` / `eth_rx_fe.spice` -- `.subckt eth_rx_fe rxp rxn avdd vss
    vrefp vrefn b0 b1 eqp eqn sp sn`.
  - Two `nfet_06v0` source followers (`MFP`, `MFN`, W 100 um, L 0.7 um) take
    the RXP/RXN pins at rail common mode and shift the signal into the 3.3 V
    domain. The pin-facing devices are 6 V thick oxide, as D9 requires.
  - A `nfet_03v3` pair (`MEP`, `MEN`, W 100 um, L 0.5 um) with `ppolyf_u`
    loads is the continuous-time equalizer. Its degeneration is `RSA`/`RSB`
    (1 kohm each) with two switched resistor-capacitor branches in parallel,
    selected by the boost code `b1 b0`: 0 flat, 1 strong (`RZA1`, `CA1`), 2
    early zero (`RZA2`, `CA2`), 3 both. The switches are `nfet_03v3`.
  - Two slicers. Each is a signal pair, a reference pair and a `pfet_03v3`
    mirror load followed by an inverter. The reference pair puts the
    threshold at `v(vrefp) - v(vrefn)`; the second slicer has its inputs
    swapped, so its threshold is the negative.
  - The bias currents are ideal current sources in the subcircuit
    (`IFP`/`IFN` 200 uA, `IEQ` 1 mA, slicers 100 uA per pair). The threshold
    reference is an ideal voltage pair from the bench. Both are placeholders
    for the bias generator of a later record.

  Netlisting notes (gf180mcuD at open_pdks `f6eeac7`, xschem 3.4.7, klt
  0.10.11): the PDK symbol `cap_mim_2f0fF.sym` names a model
  `cap_mim_2f0fF` that the pinned kit does not define, so the schematic
  overrides it with `cap_mim_2f0_m3m4_noshield`; `klt netlist --block` drops
  anything a schematic's `format` places after `@pinlist`, so subcircuit
  parameters cannot be emitted that way; the `nfet_03v3` and `nfet_06v0`
  model bins cap W at 100 um per device.

  State at the last edit: the DC operating point stands at tt / 27 C /
  3.30 V (follower output 1.91 V, tail node 0.25 V, equalizer output common
  mode 2.24 V). The AC boost is **not yet verified with the MIM devices**:
  with ideal 153.6 pF capacitors in the `CA*`/`CB*` sockets the equalizer
  rises from 1.09 to 4.8 (13.4 dB) by 16 MHz, while the same netlist with the
  `cap_mim_2f0_m3m4_noshield` instances shows only 0.3 dB, although the same
  subcircuit measures 153.6 pF standalone. That discrepancy is open and is
  the first thing to resolve before any bench is recorded against this cell.
