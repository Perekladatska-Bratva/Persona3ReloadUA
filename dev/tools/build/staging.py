"""Підготовка staging: повне перестворення з mod/static з захистом шляхів."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

MISSING_STATIC = 'Немає mod/static: статичні ресурси (шрифт CompositeFont) не будуть у моді'


def _check_staging(staging: Path, build_root: Path) -> None:
    staging_abs = Path(os.path.abspath(staging))
    build_abs = Path(os.path.abspath(build_root))
    if staging_abs == build_abs or build_abs not in staging_abs.parents:
        raise ValueError(f'staging має бути всередині {build_abs}: {staging}')
    resolved_build = build_abs.resolve()
    resolved = staging_abs.resolve()
    if resolved == resolved_build or resolved_build not in resolved.parents:
        raise ValueError(f'staging виходить за межі {resolved_build}: {staging}')
    p = staging_abs
    while p != build_abs:
        if p.is_symlink():
            raise ValueError(f'staging або його батько є symlink: {p}')
        p = p.parent


def prepare_staging(staging: Path, static: Path, build_root: Path) -> int:
    """Видаляє staging, створює заново, копіює static. Повертає кількість файлів."""
    staging, static, build_root = Path(staging), Path(static), Path(build_root)
    _check_staging(staging, build_root)
    if not static.is_dir():
        raise FileNotFoundError(MISSING_STATIC)
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copytree(static, staging, dirs_exist_ok=True)
    return sum(1 for f in staging.rglob('*') if f.is_file())
