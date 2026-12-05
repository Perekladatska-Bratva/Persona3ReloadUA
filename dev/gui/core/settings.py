"""Налаштування GUI: читання/запис config.local.env (без Qt)."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Dict, Mapping, Optional

from . import _paths  # noqa: F401  (додає dev/tools у sys.path)
from build.localenv import load_settings, parse_env_file

KEYS = ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')
_LEGACY_MAP = {'game_paks': 'GAME_PAKS', 'retoc': 'RETOC', 'font_pak': 'FONT_PAK'}
_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_WIN_PATH_RE = re.compile(r'^(?:[A-Za-z]:\\|\\\\)')
_FORBIDDEN = ('"', '$', '`', '\\', '\n', '\r')


def _cfg(root) -> Path:
    return Path(root) / 'config.local.env'


def read(root, environ: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    if environ is None:
        environ = os.environ
    result = load_settings(Path(root), environ)
    if not result.get('MODS_DIR'):
        result['MODS_DIR'] = environ.get('MODS_DIR') or str(Path(result['GAME_PAKS']) / '~mods')
    elif environ.get('MODS_DIR'):
        result['MODS_DIR'] = environ['MODS_DIR']
    return result


def _clean(key: str, value) -> str:
    if not _KEY_RE.match(key):
        raise ValueError(f'Некоректне ім\'я параметра: {key!r}')
    value = str(value)
    if _WIN_PATH_RE.match(value):
        value = value.replace('\\', '/')
    for ch in _FORBIDDEN:
        if ch in value:
            shown = {'\n': 'перевід рядка', '\r': 'перевід рядка'}.get(ch, repr(ch))
            raise ValueError(f'Значення {key} містить недопустимий символ ({shown}); '
                             'заборонено: " $ ` \\ та переводи рядків')
    return value


def write(root, updates: Mapping[str, str]) -> None:
    cleaned = {k: _clean(k, v) for k, v in updates.items()}
    path = _cfg(root)
    raw = path.read_bytes().decode('utf-8-sig') if path.is_file() else ''
    eol = '\r\n' if '\r\n' in raw else '\n'
    lines = raw.splitlines()
    had_trailing = raw == '' or raw.endswith('\n')
    line_re = {k: re.compile(r'^(\s*(?:export\s+)?)' + re.escape(k) + r'\s*=') for k in cleaned}
    for key, value in cleaned.items():
        idx = None
        for i, line in enumerate(lines):
            if not line.lstrip().startswith('#') and line_re[key].match(line):
                idx = i  # останній збіг виграє (як у parse_env_file і bash)
        if idx is None:
            lines.append(f'{key}="{value}"')
        else:
            prefix = line_re[key].match(lines[idx]).group(1)
            lines[idx] = f'{prefix}{key}="{value}"'
    text = eol.join(lines) + (eol if had_trailing and lines else '')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.config.local.env.')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(text.encode('utf-8'))
        if path.exists():
            try:
                os.chmod(tmp, path.stat().st_mode & 0o7777)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def import_legacy(root) -> bool:
    legacy = Path(root) / 'workspace' / 'gui-settings.json'
    if not legacy.is_file():
        return False
    try:
        data = json.loads(legacy.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    cfg = _cfg(root)
    existing = parse_env_file(cfg.read_text(encoding='utf-8-sig')) if cfg.is_file() else {}
    updates = {}
    for old, new in _LEGACY_MAP.items():
        value = data.get(old)
        if not isinstance(value, str) or not value.strip() or new in existing:
            continue
        try:
            updates[new] = _clean(new, value.strip())
        except ValueError:
            continue
    if updates:
        write(root, updates)
    os.replace(legacy, legacy.with_name('gui-settings.json.imported'))
    return bool(updates)


def _check_dir(value: str, need_pak: bool):
    p = Path(value)
    if not p.exists():
        return False, 'не існує'
    if not p.is_dir():
        return False, 'це не тека'
    if need_pak and not any(p.glob('pakchunk*.utoc')):
        return False, 'немає pakchunk*.utoc'
    return True, 'ок'


def _check_file(value: str, executable: bool):
    p = Path(value)
    if not p.exists():
        return False, 'не існує'
    if not p.is_file():
        return False, 'це не файл'
    if executable and os.name != 'nt' and not os.access(p, os.X_OK):
        return False, 'не виконуваний'
    return True, 'ок'


def validate(values: Mapping[str, str]) -> Dict[str, tuple]:
    checks = {
        'GAME_PAKS': lambda v: _check_dir(v, True),
        'RETOC': lambda v: _check_file(v, True),
        'FONT_PAK': lambda v: _check_file(v, False),
        'MODS_DIR': lambda v: _check_dir(v, False),
    }
    out = {}
    for key in KEYS:
        value = (values.get(key) or '').strip()
        out[key] = (False, 'не задано') if not value else checks[key](value)
    return out
