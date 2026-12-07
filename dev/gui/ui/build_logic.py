"""Qt-незалежна логіка вкладки «Повна збірка»: редʼюсер подій оркестратора, правила
доступності кнопок і тексти.

Модуль навмисно не імпортує PySide6, щоб тестуватися без Qt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

PENDING, RUNNING, DONE, FAILED = 'pending', 'running', 'done', 'failed'
STATE_LABELS = {PENDING: 'очікує', RUNNING: '▸', DONE: '✓', FAILED: '✗'}
PREFLIGHT_KEY = 'preflight'
PREFLIGHT_TITLE = 'Перевірка вхідних даних'
TEXTURE_BLOCK_TITLE = 'Текстури в моді'


@dataclass
class Stage:
    key: str
    title: str
    state: str = PENDING


@dataclass
class TexturesInfo:
    mode: str
    total: int
    ready: int
    tested: int
    untested: int
    stale: List[str] = field(default_factory=list)


@dataclass
class BuildState:
    stages: List[Stage] = field(default_factory=list)
    textures: Optional[TexturesInfo] = None
    error_key: Optional[str] = None
    error_message: Optional[str] = None
    error_log: Optional[str] = None
    mod_dir: Optional[Path] = None      # лише з події `done` цього запуску
    archive: Optional[str] = None
    finished: bool = False

    def stage(self, key: str) -> Optional[Stage]:
        return next((s for s in self.stages if s.key == key), None)

    @property
    def failed(self) -> bool:
        return self.error_message is not None


def _get_stage(state: BuildState, key: str, title: str = '') -> Stage:
    st = state.stage(key)
    if st is None:
        st = Stage(key, title or key)
        state.stages.append(st)
    elif title:
        st.title = title
    return st


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def apply_event(state: BuildState, ev: dict) -> BuildState:
    """Змінює й повертає state. Остання подія error/done авторитетна."""
    kind = ev.get('event')
    if kind == 'textures':
        stale = ev.get('stale') or []
        state.textures = TexturesInfo(
            mode=str(ev.get('mode', 'full')), total=_int(ev.get('total')),
            ready=_int(ev.get('ready')), tested=_int(ev.get('tested')),
            untested=_int(ev.get('untested')), stale=[str(s) for s in stale])
    elif kind == 'stage':
        key = str(ev.get('key', ''))
        if not key:
            return state
        for s in state.stages:       # попередній етап, що не завершився, більше не «виконується»
            if s.state == RUNNING and s.key != key:
                s.state = PENDING
        _get_stage(state, key, str(ev.get('title') or '')).state = RUNNING
    elif kind == 'stage-done':
        key = str(ev.get('key', ''))
        if key:
            _get_stage(state, key).state = DONE
    elif kind == 'error':
        key = ev.get('key')
        key = str(key) if key else None
        state.mod_dir = None
        state.archive = None
        state.error_key = key
        state.error_message = str(ev.get('message') or 'Збірка не вдалася.')
        log = ev.get('log')
        state.error_log = str(log) if log else None
        if key:
            st = _get_stage(state, key, PREFLIGHT_TITLE if key == PREFLIGHT_KEY else '')
            st.state = FAILED
    elif kind == 'done':
        state.error_key = state.error_message = state.error_log = None
        mod_dir = ev.get('mod_dir')
        state.mod_dir = Path(str(mod_dir)) if mod_dir else None
        state.archive = str(ev['archive']) if ev.get('archive') else None
    return state


def finish(state: BuildState, code: int, cancelled: bool = False) -> BuildState:
    """Підсумок після завершення процесу. Без підтвердженого `done` — немає mod_dir."""
    state.finished = True
    if cancelled or code != 0:
        state.mod_dir = None
        state.archive = None
    if cancelled:
        for s in state.stages:
            if s.state == RUNNING:
                s.state = PENDING
    elif code != 0:
        if not state.failed:
            state.error_message = f'Процес завершився з кодом {code}.'
            for s in state.stages:
                if s.state == RUNNING:
                    s.state = FAILED
    elif state.mod_dir is None and not state.failed:
        state.error_message = 'Збірка завершилась без події «done»: результат невідомий.'
    return state


def succeeded(state: BuildState) -> bool:
    return state.finished and state.mod_dir is not None and not state.failed


def stage_text(stage: Stage) -> str:
    return f'{STATE_LABELS[stage.state]}  {stage.title}'


def progress_of(state: BuildState) -> tuple:
    done = sum(1 for s in state.stages if s.state == DONE)
    return done, max(len(state.stages), done)


def mode_flags(partial: bool, convert_png: bool) -> Dict[str, bool]:
    """PNG→DDS недоступне (і знімається) у частковому режимі."""
    return {'convert_png_enabled': not partial,
            'convert_png': bool(convert_png) and not partial}


def build_enabled(*, running: bool, other_busy: bool, close_pending: bool) -> bool:
    return not (running or other_busy or close_pending)


def install_enabled(*, mod_dir: Optional[Path], parked: bool, busy: bool,
                    close_pending: bool) -> bool:
    return mod_dir is not None and not (parked or busy or close_pending)


def install_tooltip(*, mod_dir: Optional[Path], parked: bool, busy: bool) -> str:
    if parked:
        return 'Спершу поверніть запарковані файли (тест ще встановлено).'
    if busy:
        return 'Зачекайте: триває збірка або операція з ~mods.'
    if mod_dir is None:
        return 'Спершу виконайте успішну збірку.'
    return 'Скопіювати зібраний мод у ~mods (попередній вміст — у резервну копію).'


def textures_text(info: Optional[TexturesInfo]) -> str:
    if info is None:
        return 'Дані про текстури зʼявляться на початку збірки.'
    if info.mode == 'partial':
        head = 'Часткова збірка: лише ready-текстури'
    else:
        head = 'Повна збірка: усі текстури'
    return (f'{head}.\nУсього: {info.total}; ready: {info.ready}; tested: {info.tested}; '
            f'untested: {info.untested}.')


def stale_text(info: Optional[TexturesInfo]) -> str:
    """Список застарілих DDS; у частковому режимі позначено, що вони не входять у збірку."""
    if info is None or not info.stale:
        return ''
    head = f'Застарілий DDS відносно PNG: {len(info.stale)}'
    if info.mode == 'partial':
        head += ' (у часткову збірку може не входити)'
    return head + '\n' + '\n'.join(info.stale)


def backup_rule() -> str:
    return 'workspace/backups/<час>/mods/'


def install_text(mods_dir: str, mod_dir: Path) -> str:
    return (f'Встановити зібраний мод у {mods_dir}?\n'
            f'Збірка: {mod_dir}\n\n'
            f'Поточний вміст ~mods буде скопійовано в {backup_rule()} '
            'перед заміною файлів pakchunk999-Ukrainian_P.*.\n'
            'Збірка ≠ перевірка в грі: після встановлення перевірте мод у грі.')
