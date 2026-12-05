"""Qt-незалежні помічники інтерфейсу: тексти, палітра, розбиття виводу процесу.

Модуль навмисно не імпортує PySide6, щоб його можна було тестувати без Qt.
"""
from __future__ import annotations

import codecs
import re
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

PATH_KEYS = ('GAME_PAKS', 'RETOC', 'FONT_PAK')  # шляхи, що показуються в рядку стану
SEP = ' · '

# Ролі QPalette (імена атрибутів QPalette.ColorRole) -> колір; лише сірі відтінки.
_LIGHT = {
    'Window': '#efefef', 'WindowText': '#1e1e1e', 'Base': '#ffffff',
    'AlternateBase': '#f5f5f5', 'ToolTipBase': '#ffffff', 'ToolTipText': '#1e1e1e',
    'PlaceholderText': '#8a8a8a', 'Text': '#1e1e1e', 'Button': '#e6e6e6',
    'ButtonText': '#1e1e1e', 'BrightText': '#000000', 'Light': '#ffffff',
    'Midlight': '#f2f2f2', 'Mid': '#b4b4b4', 'Dark': '#9a9a9a', 'Shadow': '#696969',
    'Highlight': '#5a5a5a', 'HighlightedText': '#ffffff', 'Link': '#3c3c3c',
    'LinkVisited': '#505050', 'Accent': '#5a5a5a',
}
_DARK = {
    'Window': '#2b2b2b', 'WindowText': '#e6e6e6', 'Base': '#1e1e1e',
    'AlternateBase': '#262626', 'ToolTipBase': '#353535', 'ToolTipText': '#e6e6e6',
    'PlaceholderText': '#8c8c8c', 'Text': '#e6e6e6', 'Button': '#353535',
    'ButtonText': '#e6e6e6', 'BrightText': '#ffffff', 'Light': '#4a4a4a',
    'Midlight': '#3c3c3c', 'Mid': '#2f2f2f', 'Dark': '#191919', 'Shadow': '#0a0a0a',
    'Highlight': '#a0a0a0', 'HighlightedText': '#111111', 'Link': '#d2d2d2',
    'LinkVisited': '#b4b4b4', 'Accent': '#a0a0a0',
}
_LIGHT_DISABLED = {'WindowText': '#9a9a9a', 'Text': '#9a9a9a', 'ButtonText': '#9a9a9a',
                   'Highlight': '#c8c8c8', 'HighlightedText': '#f0f0f0'}
_DARK_DISABLED = {'WindowText': '#6e6e6e', 'Text': '#6e6e6e', 'ButtonText': '#6e6e6e',
                  'Highlight': '#4a4a4a', 'HighlightedText': '#8c8c8c'}


def palette_colors(dark: bool) -> Dict[str, str]:
    """Кольори активної/неактивної групи палітри (ім'я ролі -> '#rrggbb')."""
    return dict(_DARK if dark else _LIGHT)


def disabled_palette_colors(dark: bool) -> Dict[str, str]:
    """Перевизначення для групи Disabled."""
    return dict(_DARK_DISABLED if dark else _LIGHT_DISABLED)


def _mark(ok: bool) -> str:
    return '✓' if ok else '✗'


def _num(value: Optional[int]) -> str:
    return '?' if value is None else str(value)


def paths_status_text(texture_count: Optional[int],
                      validation: Mapping[str, Tuple[bool, str]]) -> str:
    parts = [f'Текстур: {_num(texture_count)}']
    for key in PATH_KEYS:
        ok = bool(validation.get(key, (False, ''))[0])
        parts.append(f'{key} {_mark(ok)}')
    return SEP.join(parts)


def uncommitted_text(count: Optional[int]) -> str:
    return f'Незакомічені зміни текстур: {_num(count)}'


def status_text(texture_count: Optional[int], validation: Mapping[str, Tuple[bool, str]],
                uncommitted: Optional[int]) -> str:
    return paths_status_text(texture_count, validation) + SEP + uncommitted_text(uncommitted)


def uncommitted_details(paths: Optional[Sequence[str]]) -> str:
    if paths is None:
        return 'Git недоступний або ще не перевірено.'
    if not paths:
        return 'Незакомічених змін у texture/ немає.'
    return '\n'.join(paths)


def validation_label(ok: bool, reason: str) -> str:
    return f'{_mark(ok)} {reason}'


def log_toggle_text(visible: bool) -> str:
    return 'Журнал ▾' if visible else 'Журнал ▴'


_STAMP_RE = re.compile(r'(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})(?:-\d+)?$')


def park_time(park_dir: str) -> Optional[str]:
    """«14:03 (05.12.2026)» з назви теки паркування `<YYYY-MM-DD_HH-mm-ss>[-N]`."""
    name = re.split(r'[\\/]', str(park_dir).rstrip('\\/'))[-1]
    m = _STAMP_RE.fullmatch(name)
    if not m:
        return None
    y, mo, d, h, mi, _s = m.groups()
    return f'{h}:{mi} ({d}.{mo}.{y})'


def banner_text(st: Mapping) -> str:
    when = park_time(st.get('park_dir', '')) or 'невідомий час'
    if st.get('phase') != 'installed':
        return (f'Паркування ~mods о {when} було перервано: частина файлів уже в парковці. '
                'Натисніть «Прибрати тест і повернути», щоб повністю відновити ~mods.')
    return (f'Основний мод і вміст ~mods запарковані о {when}. '
            'Зараз у грі тестовий пак.')


class LineSplitter:
    """Розбиває потік байтів (UTF-8, помилки -> U+FFFD) на рядки без `\\r\\n`."""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self._buf = ''

    def feed(self, data: bytes) -> List[str]:
        self._buf += self._decoder.decode(bytes(data))
        if '\n' not in self._buf:
            return []
        *lines, self._buf = self._buf.split('\n')
        return [ln[:-1] if ln.endswith('\r') else ln for ln in lines]

    def flush(self) -> List[str]:
        self._buf += self._decoder.decode(b'', final=True)
        self._decoder.reset()
        tail, self._buf = self._buf, ''
        if tail.endswith('\r'):
            tail = tail[:-1]
        return [tail] if tail else []


def child_environment(base: Mapping[str, str],
                      overrides: Optional[Mapping[str, str]]) -> Dict[str, str]:
    """Оточення дочірнього процесу: base + примусовий UTF-8/небуферизований вивід Python
    + перевизначення викликача (мають пріоритет)."""
    env = dict(base)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    if overrides:
        env.update({str(k): str(v) for k, v in overrides.items()})
    return env


# --- форма налаштувань ---------------------------------------------------------------------
SETTINGS_KEYS = ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')  # = core.settings.KEYS


def mods_default(game_paks: str) -> str:
    """Типова тека ~mods (як у core.settings.read): <GAME_PAKS>/~mods."""
    return str(Path(game_paks) / '~mods') if game_paks else ''


def env_overridden(environ: Mapping[str, str]) -> List[str]:
    """Ключі, які змінні оточення перевизначають (семантика core.settings.read:
    GAME_PAKS/RETOC/FONT_PAK — навіть порожнім значенням, MODS_DIR — лише непорожнім)."""
    return [k for k in SETTINGS_KEYS
            if (environ.get(k) if k == 'MODS_DIR' else k in environ)]


def initial_form_values(file_vals: Mapping[str, str],
                        defaults: Mapping[str, str]) -> Dict[str, str]:
    """Значення полів: config.local.env + типові значення, БЕЗ змінних оточення."""
    out = {k: (file_vals[k] if k in file_vals else defaults.get(k, ''))
           for k in SETTINGS_KEYS if k != 'MODS_DIR'}
    out['MODS_DIR'] = file_vals.get('MODS_DIR') or mods_default(out['GAME_PAKS'])
    return out


def settings_updates(form: Mapping[str, str], initial: Mapping[str, str],
                     file_vals: Mapping[str, str], defaults: Mapping[str, str],
                     environ: Mapping[str, str]) -> Dict[str, str]:
    """Що записати в config.local.env: лише змінене користувачем.

    * ключ, перевизначений оточенням, не пишеться ніколи;
    * ключ уже у файлі — пишеться, якщо значення відрізняється; порожнє поле означає
      «типове значення» (для MODS_DIR — порожній рядок, тобто «від GAME_PAKS»);
    * ключа у файлі немає — пишеться, лише якщо значення непорожнє, змінене відносно
      початкового і не дорівнює типовому/обчисленому (типові значення не «заморожуються»)."""
    computed = {k: defaults.get(k, '') for k in SETTINGS_KEYS if k != 'MODS_DIR'}
    computed['MODS_DIR'] = mods_default((form.get('GAME_PAKS') or '').strip())
    skip = set(env_overridden(environ))
    updates: Dict[str, str] = {}
    for key in SETTINGS_KEYS:
        if key in skip:
            continue
        value = (form.get(key) or '').strip()
        if key in file_vals:
            if not value and key != 'MODS_DIR':
                value = computed[key]
            if value != file_vals[key]:
                updates[key] = value
        elif value and value != initial.get(key) and value != computed[key]:
            updates[key] = value
    return updates
