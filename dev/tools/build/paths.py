"""Шляхи репозиторію для оркестратора збірки."""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

ROOT = Path(__file__).resolve().parents[3]
BUILD_ROOT = ROOT / 'build'
STATIC = ROOT / 'mod/static'


def staging_dir(environ: Optional[Mapping[str, str]] = None, root: Path = ROOT) -> Path:
    """Каталог staging: P3R_STAGING або <root>/build/staging.

    Перевизначення дозволене лише всередині <root>/build (після resolve()).
    """
    root = Path(root)
    override = (environ or {}).get('P3R_STAGING')
    candidate = root / (override or 'build/staging')  # відносний шлях - від root
    build = (root / 'build').resolve()
    resolved = candidate.resolve()
    if resolved == build or build not in resolved.parents:
        raise ValueError(f'P3R_STAGING має бути всередині {build}: {candidate}')
    return resolved
