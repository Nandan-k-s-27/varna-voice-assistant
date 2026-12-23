import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Must be set before any VARNA module is imported: keeps logs, macros and the
# app index of a real installation out of the tests.
os.environ["VARNA_DATA_DIR"] = tempfile.mkdtemp(prefix="varna_test_")
