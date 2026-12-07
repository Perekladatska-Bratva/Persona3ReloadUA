"""Qt-free intake of artist files: exact matching to texture rows, size warnings, safe save."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import _paths  # noqa: F401
from . import catalog

ACCEPTED = frozenset({'.png', '.dds'})


@dataclass
class MatchResult:
    matched: dict[Path, str] = field(default_factory=dict)
    ambiguous: dict[Path, list[str]] = field(default_factory=dict)
    unmatched: list[Path] = field(default_factory=list)


def match(paths: list[Path], rows: list[catalog.TextureRow]) -> MatchResult:
    """Exact stem match (case-insensitive); no fuzzy matching."""
    by_stem: dict[str, list[str]] = {}
    for r in rows:
        by_stem.setdefault(Path(r.rel).stem.casefold(), []).append(r.rel)
    res = MatchResult()
    for p in paths:
        p = Path(p)
        hits = by_stem.get(p.stem.casefold(), []) if p.suffix.lower() in ACCEPTED else []
        if len(hits) == 1:
            res.matched[p] = hits[0]
        elif hits:
            res.ambiguous[p] = list(hits)
        else:
            res.unmatched.append(p)
    return res


def _image_size(path: Path) -> tuple[int, int] | None:
    if path.suffix.lower() == '.dds':
        return catalog.dds_header(path)[1]
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def size_warning(path: Path, row: catalog.TextureRow) -> str | None:
    if row.size is None:
        return None
    size = _image_size(Path(path))
    if size is None:
        return 'не вдалося прочитати зображення'
    if tuple(size) != tuple(row.size):
        return (f'розмір {size[0]}x{size[1]} не збігається з очікуваним '
                f'{row.size[0]}x{row.size[1]}')
    return None


def _validate_rel(rel: str) -> PurePosixPath:
    if not rel or PureWindowsPath(rel).is_absolute() or PurePosixPath(rel).is_absolute() \
            or PureWindowsPath(rel).drive:
        raise ValueError(f'шлях має бути відносним: {rel!r}')
    p = PurePosixPath(rel.replace('\\', '/'))
    if '..' in p.parts or p.suffix.lower() != '.dds':
        raise ValueError(f'недопустимий шлях текстури (потрібен відносний .dds без ".."): {rel!r}')
    return p


def _same_file(a: Path, b: Path) -> bool:
    if a.stat().st_size != b.stat().st_size:
        return False
    with a.open('rb') as fa, b.open('rb') as fb:
        while True:
            ca, cb = fa.read(1 << 20), fb.read(1 << 20)
            if ca != cb:
                return False
            if not ca:
                return True


def save_to_repo(root, rel: str, src: Path) -> Path:
    root, src = Path(root), Path(src)
    p = _validate_rel(rel)
    ext = src.suffix.lower()
    if ext == '.png':
        sub = Path('texture/png')/Path(*p.parts).with_suffix('.png')
    elif ext == '.dds':
        sub = Path('texture/dds')/Path(*p.parts)
    else:
        raise ValueError(f'непідтримуваний тип файлу: {src.suffix!r}')
    target = root/sub
    if target.exists():
        if _same_file(src, target):
            return target
        stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
        bak = root/'workspace/backups'/stamp/sub
        n = 0
        while bak.exists():
            n += 1
            bak = bak.with_name(f'{sub.stem}_{n}{sub.suffix}')
        bak.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, bak)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=target.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as out, src.open('rb') as f:
            shutil.copyfileobj(f, out)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target
