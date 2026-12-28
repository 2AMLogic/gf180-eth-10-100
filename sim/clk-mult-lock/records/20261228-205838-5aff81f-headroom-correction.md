# 20261228-205838-5aff81f -- correction of the pump headroom reading at cf6f1d0

**Status**: correction
**Experiment**: clk-mult-headroom
**Claim**: None.

Record `20261228-141450-cf6f1d0-headroom` reads the source half as sinking 45 to
52 uA at VDD - 0.2 V. Its deck left the pump copies' supply floating, so that
reading comes from the bench. Commit `26a3ad9` reports that the same deck with
VDD connected returns 2.75 uA there (a probe, not a record). The old record is
kept. The current design's headroom is in `20261228-194603-671acc1-headroom`.
