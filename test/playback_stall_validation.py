"""Validate D-070 stall detection (pre-D-070 evidence remains in artifacts)."""
import sys,unittest
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parent)]
from d070_validation import D070RuntimeTests
if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([D070RuntimeTests("test_01_detects_stall_and_recovers")]))
    raise SystemExit(0 if result.wasSuccessful() else 1)
