"""Підготовка staging: повне перестворення з mod/static з захистом шляхів."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

MISSING_STATIC = 'Немає mod/static: статичні ресурси (шрифт CompositeFont) не будуть у моді'


def _check_staging(staging: Path, build_root: Path) -> None:
    build_res = Path(build_root).resolve()
    staging_abs = Path(os.path.abspath(staging))
    staging_res = staging_abs.resolve()
    if staging_res == build_res or build_res not in staging_res.parents:
        raise ValueError(f'staging має бути всередині {build_res}: {staging}')
    # Іти вгору від staging до першого предка, що резолвиться в build_root;
    # жоден компонент на шляху (включно зі staging) не може бути symlink.
    p = staging_abs
    while p.resolve() != build_res:
        if p.is_symlink():
            raise ValueError(f'staging або його батько є symlink: {p}')
        if p == p.parent:
            raise ValueError(f'staging не веде до {build_res}: {staging}')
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
    shutil.copytree(static, staging, symlinks=True, dirs_exist_ok=True)
    return sum(1 for f in staging.rglob('*') if f.is_file())
