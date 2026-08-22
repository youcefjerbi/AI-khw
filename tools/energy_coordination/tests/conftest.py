"""Make the module importable as a top-level package (``energy_coordination``)
regardless of where it is dropped in a host repo."""
import sys
from pathlib import Path

PACKAGE_PARENT = Path(__file__).resolve().parents[2]
if str(PACKAGE_PARENT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_PARENT))
