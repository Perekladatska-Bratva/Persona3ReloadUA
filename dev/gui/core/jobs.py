"""Задачі GUI: команди збірки, події @@P3R, git-статус текстур (без Qt)."""
from __future__ import annotations

import json
import re
import secrets
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

EVENT_PREFIX = '@@P3R '
_MOD_SUFFIXES = ('.pak', '.utoc', '.ucas')


def parse_line(line: str) -> Optional[dict]:
    """JSON-подія з рядка `@@P3R {...}` або None (звичайний рядок журналу)."""
    line = line.rstrip('\r\n')
    if not line.startswith(EVENT_PREFIX):
        return None
    payload = line[len(EVENT_PREFIX):]
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def full_build_command(root, *, partial: bool, convert_png: bool) -> List[str]:
    cmd = [sys.executable, '-u', str(Path(root) / 'dev/tools/build/build_mod.py'), '--json-events']
    if partial:
        cmd.append('--partial')  # build_mod відхиляє --partial разом із --convert-png
    else:
        cmd.append('--convert-png' if convert_png else '--skip-png')
    return cmd


def texture_publish_command(root, rels) -> List[str]:
    """Публікація DDS окремим процесом (події @@P3R publish-*; скасування — вбити процес)."""
    return [sys.executable, '-u', str(Path(root) / 'dev/tools/dds_l10n/texture_cache.py'),
            'publish', '--json-events', *[str(r) for r in rels]]


def texture_test_command(root, settings: Dict[str, str], textures: Dict[str, Path],
                         allow_resize: bool):
    """Пише job-файл для dev/gui/backend.py. Ключі `textures` — шлях .dds
    відносно texture/dds (як у каталозі та в backend.textures)."""
    root = Path(root)
    jobs_dir = root / 'build' / 'gui-jobs'
    jobs_dir.mkdir(parents=True, exist_ok=True)
    job = {
        'mode': 'textures',
        'root': str(root),
        'retoc': settings['RETOC'],
        'game_paks': settings['GAME_PAKS'],
        'font_pak': settings['FONT_PAK'],
        'textures': {rel: str(path) for rel, path in textures.items()},
        'allow_texture_resize': bool(allow_resize),
    }
    while True:
        name = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.json"
        path = jobs_dir / name
        if not path.exists():
            break
    path.write_text(json.dumps(job, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return [sys.executable, '-u', str(root / 'dev/gui/backend.py'), str(path)], path


def uncommitted_textures(root) -> Optional[List[str]]:
    """Змінені/нові файли в texture/ (шляхи від кореня репозиторію); None — git недоступний."""
    try:
        proc = subprocess.run(['git', '-C', str(root), 'status', '--porcelain', '-z', '-uall', '--', 'texture/'],
                              capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    parts = proc.stdout.decode('utf-8', errors='replace').split('\0')
    result: List[str] = []
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        if 'R' in xy or 'C' in xy:
            i += 1  # наступне поле — старий шлях; беремо новий
        result.append(path)
    return result


_DIST_RE = re.compile(r'(\d{8}-\d{6})(?:-(\d+))?')


def _name_key(name: str):
    m = _DIST_RE.fullmatch(name)
    return (m.group(1), int(m.group(2) or 0)) if m else None


def latest_mod_dir(root) -> Optional[Path]:
    dist = Path(root) / 'dist'
    if not dist.is_dir():
        return None
    for d in sorted((p for p in dist.iterdir() if p.is_dir() and _name_key(p.name)),
                    key=lambda p: _name_key(p.name), reverse=True):
        mod = d / 'mod'
        if mod.is_dir() and all(any(f.suffix == s for f in mod.iterdir() if f.is_file())
                                for s in _MOD_SUFFIXES):
            return mod
    return None
