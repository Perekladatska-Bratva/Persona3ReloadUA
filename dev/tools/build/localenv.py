"""Читання config.local.env і налаштувань збірки."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Mapping

from .paths import ROOT

_STEAM_PAKS = ('.var/app/com.valvesoftware.Steam/data/Steam/steamapps/common/'
               'P3R/P3R/Content/Paks')


def defaults_for(root: Path) -> Dict[str, str]:
    root = Path(root)
    retoc = root / 'dev/tools/iostore/bin' / ('retoc.exe' if os.name == 'nt' else 'retoc')
    return {
        'RETOC': str(retoc),
        'GAME_PAKS': str(Path.home() / _STEAM_PAKS),
        'FONT_PAK': str(root / 'dev/tools/iostore/fonts.pak'),
    }


DEFAULTS: Dict[str, str] = defaults_for(ROOT)


def parse_env_file(text: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip('\r\n').strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[len('export '):].lstrip()
        if '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if not key:
            continue
        if value[:1] in ('"', "'") and value.find(value[0], 1) != -1:
            value = value[1:value.find(value[0], 1)]
        else:
            for i, ch in enumerate(value):
                if ch == '#' and i > 0 and value[i - 1] in ' \t':
                    value = value[:i].rstrip()
                    break
        result[key] = value
    return result


def load_settings(root: Path, environ: Mapping[str, str]) -> Dict[str, str]:
    """DEFAULTS < root/config.local.env < environ (ключі з файлу/DEFAULTS або P3R_*)."""
    root = Path(root)
    settings = defaults_for(root)
    cfg = root / 'config.local.env'
    if cfg.is_file():
        settings.update(parse_env_file(cfg.read_text(encoding='utf-8-sig')))
    for key, value in environ.items():
        if key in settings or key.startswith('P3R_'):
            settings[key] = value
    return settings
