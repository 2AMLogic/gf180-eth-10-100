import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]

for entry in (SIM_DIR, SIM_DIR / "common", SIM_DIR / "models"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
