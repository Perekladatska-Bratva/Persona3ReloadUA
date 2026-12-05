"""Make dev/tools helpers importable from GUI core modules (Qt-free, idempotent)."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
for _p in (REPO/'dev/tools', REPO/'dev/tools/dds_l10n'):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)
