import sys
from pathlib import Path

FLOW_DIR = Path(__file__).resolve().parents[1]

for entry in (FLOW_DIR, FLOW_DIR / "tests"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
