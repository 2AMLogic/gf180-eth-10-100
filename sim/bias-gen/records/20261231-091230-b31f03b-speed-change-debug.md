# Local first-emission replay after a held-code speed change

Two single-point schematic replays at `tt`, 27 °C and 3.30 V used
ngspice 47 and the §4.2 transformer and termination. Both amplitude codes
were 30 and the reference code was 18, selected by the
[thick-oxide fleet calibration](20261231-082830-7f80942.md). The codes were
held throughout. TX enable stayed low during the speed change and for
2.1 µs from the end of the mode-select edge.

| Change | First emission | Time from TX enable | Peak at MDI | Proposed peak window | Maximum absolute MDI with TX inhibited |
|---|---|---:|---:|---:|---:|
| 10BASE-T to 100BASE-TX | First qualifying MLT-3 hold | 95.796 ns | 1.003026 V | 0.95–1.05 V | 3.71 nV |
| 100BASE-TX to 10BASE-T | First Manchester half-bit | 65 ns | 2.485846 V | 2.2–2.8 V | 0.523 nV |

Both directions passed the pre-enable reference and inhibited-MDI
checks. The 10BASE-T bench also passed its subsequent NLP check. In
the 100-to-10 replay with `speed_wait_ns=0`, the first half-bit measured
0.208 mV and row 14 failed. The 2.1 µs interval remains a candidate for
M81 and mixed-signal integration qualification. The M81 request was staged
and verified for all 162 units. The local session lacked the batch
launcher configuration, so the fleet submission stopped before launch.

## Simulation inputs

- Bench commit `b31f03bd68d926a0069c8450adcdabf847d0ef06`
- Bias generator SHA-256 `046691815a7d75b618792cf93ca17061556be342b69ccb91f4d4c47b2102a4d7`
- Bandgap SHA-256 `ccd11d76155a08324e6ecba8e84f7f2893968debde8a3888c20dcf7737028119`
- TX driver SHA-256 `6830f9db04008358478e55ca03a376411604bb6c52a217fe6d423739de17092d`
- gf180mcuD `SOURCES` SHA-256 `4ca10280ae9f293aa1ff69f0060a52e0026929111bda881503717469b429ce67`
- Staged 100BASE-TX deck SHA-256 `406fe264fb0c18de228456a2055780b08d689b23c6ca81a441cac8f1d20cd3e5`
- Staged 10BASE-T deck SHA-256 `d339590a2b83b9b986ba5c7842acd43485106e4965398b78b52f0391f4b48051`
- Zero-wait 10BASE-T debug deck SHA-256 `d0532ef181d2ac018f9aeb0cefae590616e7151aa070f2d9a53e095bdcbe451e`
