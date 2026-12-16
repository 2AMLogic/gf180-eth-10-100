"""Block-specific measurement and grading layers for ``sim/``.

The generic PVT harness (``sim/harness/``) runs a deck and records scalar
ngspice expressions. This package holds what is specific to a 10/100BASE-TX
PHY's *waveforms*: measuring a differential transmit waveform and grading it
against thresholds that are read from a committed config, so the ratified
spec (issue #1) drops in by editing a JSON file rather than code. Every
module here is Python standard library only, like the harness, and carries
hermetic unit tests over synthetic waveforms under ``sim/tests/``.
"""

from __future__ import annotations

__all__ = ["tx_waveform"]
