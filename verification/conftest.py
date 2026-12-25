from pathlib import Path

# Every top-level test_*.py here is a cocotb bench, run by run_cocotb.py; the
# pytest suites live in verification/tests/. Derived so a new bench is excluded.
collect_ignore = sorted(p.name for p in Path(__file__).parent.glob("test_*.py"))
