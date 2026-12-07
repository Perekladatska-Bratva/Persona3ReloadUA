"""Qt-незалежна логіка вкладки «Тест текстур»: тексти, вибір файлу, правила кнопок,
модель діалогу приймання файлів, фонові задачі (позначка ready, декодування прев'ю).

Модуль навмисно не імпортує PySide6, щоб тестуватися без Qt.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core import _paths  # noqa: F401  (dev/tools у sys.path)
from core import intake
import readiness
import texture_cache

STATUSES = ('untested', 'tested', 'ready')
SOURCES = ('PNG', 'DDS', 'override')
SOURCE_LABELS = {'PNG': 'PNG', 'DDS': 'DDS', 'override': 'підставлений файл'}
DDS_STATES = ('current', 'stale', 'missing', 'no-png', 'unknown')
DDS_LABELS = {'current': 'актуальний', 'stale': 'застарів', 'missing': 'немає',
              'no-png': '—', 'unknown': 'невідомо'}
COLUMNS = ('Шлях', 'Формат', 'Джерело', 'DDS', 'Статус', 'Позначив')
# Не потребують публікації перед позначкою ready.
NO_PUBLISH_STATES = frozenset({'current', 'no-png'})
PREVIEW_KINDS = ('PNG', 'DDS', 'оригінал гри')
ORIGINALS = 'texture/originals'
SKIP = None  # вибір «не приймати» в діалозі приймання


# --- тексти рядка ----------------------------------------------------------------------------
def status_text(row) -> str:
    return f'{row.status} (скинуто)' if row.previous else row.status


def dds_text(code: str) -> str:
    return DDS_LABELS.get(code, code)


def marked_text(row) -> str:
    """«Ім'я, 05.12.2026» з by/at запису; порожньо, якщо позначки немає."""
    if not row.by and not row.at:
        return ''
    when = ''
    if row.at:
        try:
            when = datetime.fromisoformat(row.at).strftime('%d.%m.%Y')
        except ValueError:
            when = row.at
    return ', '.join(p for p in (row.by, when) if p)


def size_text(size: Optional[Tuple[int, int]]) -> str:
    return f'{size[0]}×{size[1]}' if size else '—'


def reset_reason(row) -> str:
    if not row.previous:
        return ''
    return (f'було {row.previous}: DDS або PNG змінився після позначки '
            '(хеш не збігається), потрібна повторна перевірка')


def cell_text(row, column: int) -> str:
    if column == 0:
        return row.rel
    if column == 1:
        return row.fmt
    if column == 2:
        return row.source
    if column == 3:
        return dds_text(row.dds_state)
    if column == 4:
        return status_text(row)
    if column == 5:
        return marked_text(row)
    return ''


def sort_key(row, column: int):
    if column == 4:
        return (STATUSES.index(row.status) if row.status in STATUSES else 99,
                0 if row.previous else 1, row.rel)
    if column == 3:
        return (DDS_STATES.index(row.dds_state) if row.dds_state in DDS_STATES else 99, row.rel)
    if column == 5:
        return (row.at or '', row.by or '', row.rel)
    return (cell_text(row, column).casefold(), row.rel)


def display_path(path: Optional[Path], root=None) -> str:
    """Шлях відносно кореня репозиторію, якщо файл у ньому; інакше — повний."""
    if path is None:
        return '—'
    if root is not None:
        try:
            return Path(path).relative_to(Path(root)).as_posix()
        except ValueError:
            pass
    return str(path)


def details(row, root=None) -> List[Tuple[str, str]]:
    """Пари (підпис, значення) для панелі деталей."""
    items = [
        ('Шлях', row.rel),
        ('Розмір', size_text(row.size)),
        ('Формат', row.fmt),
        ('Джерело', row.source),
        ('Файл', display_path(effective_file(row), root)),
        ('DDS', dds_text(row.dds_state)),
        ('Статус', status_text(row)),
    ]
    if row.previous:
        items.append(('Причина скидання', reset_reason(row)))
    if row.by or row.at:
        items.append(('Позначив', marked_text(row)))
    if row.note:
        items.append(('Примітка', row.note))
    return items


# --- файли ---------------------------------------------------------------------------------
def effective_file(row) -> Optional[Path]:
    """Файл для тесту: підстановка > PNG > DDS."""
    return row.override or row.png or row.dds


def live_override(row, overrides: Optional[Mapping[str, Path]] = None) -> Optional[Path]:
    """Підстановка з живого словника вкладки (каталог оновлюється із запізненням)."""
    if overrides is None:
        return row.override
    v = overrides.get(row.rel)
    return Path(v) if v is not None else None


def textures_for_test(rows: Iterable,
                      overrides: Optional[Mapping[str, Path]] = None) -> Dict[str, Path]:
    out = {}
    for r in rows:
        f = live_override(r, overrides) or r.png or r.dds
        if f is not None:
            out[r.rel] = Path(f)
    return out


def preview_files(root, row) -> Dict[str, Optional[Path]]:
    """Файл для кожного режиму прев'ю (наявність перевіряє фонове декодування)."""
    ov = row.override
    png = ov if ov is not None and ov.suffix.lower() == '.png' else row.png
    dds = ov if ov is not None and ov.suffix.lower() == '.dds' else row.dds
    return {'PNG': png, 'DDS': dds, 'оригінал гри': Path(root) / ORIGINALS / row.rel}


def default_preview_kind(row) -> str:
    f = effective_file(row)
    if f is not None and f.suffix.lower() == '.png':
        return 'PNG'
    if f is not None:
        return 'DDS'
    return 'оригінал гри'


def folder_of(row) -> Optional[Path]:
    f = effective_file(row)
    return Path(f).parent if f is not None else None


# --- лічильники та підписи -------------------------------------------------------------------
def status_counts(rows: Sequence) -> Dict[str, int]:
    counts = {s: 0 for s in STATUSES}
    counts['reset'] = 0
    for r in rows:
        counts[r.status] = counts.get(r.status, 0) + 1
        if r.previous:
            counts['reset'] += 1
    return counts


def value_counts(rows: Sequence, attr: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for r in rows:
        v = getattr(r, attr)
        counts[v] = counts.get(v, 0) + 1
    return counts


def with_count(label: str, n: int) -> str:
    return f'{label} ({n})'


def build_button_text(n: int) -> str:
    return f'Зібрати тест ({n})'


def shown_text(shown: int, total: int, selected: int) -> str:
    return f'Показано {shown} з {total} · вибрано {selected}'


@dataclass
class TreeNode:
    name: str
    path: str
    count: int
    children: List['TreeNode'] = field(default_factory=list)


def folder_tree(counts: Mapping[str, int]) -> List[TreeNode]:
    """Вузли дерева тек із `catalog.folder_counts` (відсортовані за назвою)."""
    nodes: Dict[str, TreeNode] = {}
    roots: List[TreeNode] = []
    for path in sorted(counts, key=lambda p: (p.count('/'), p)):
        parent, _, name = path.rpartition('/')
        node = TreeNode(name, path, counts[path])
        nodes[path] = node
        (nodes[parent].children if parent in nodes else roots).append(node)
    for n in nodes.values():
        n.children.sort(key=lambda c: c.name.casefold())
    roots.sort(key=lambda c: c.name.casefold())
    return roots


_STAGE_RE = re.compile(r'Етап\s+(\d+)\s*/\s*(\d+)')


def stage_progress(line: str) -> Optional[Tuple[int, int]]:
    """(виконано етапів, всього) з рядка «Етап 2/3: …» бекенда."""
    m = _STAGE_RE.search(line)
    if not m:
        return None
    n, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or not 1 <= n <= total:
        return None
    return n - 1, total


# --- правила кнопок --------------------------------------------------------------------------
@dataclass
class TabState:
    loaded: bool = False
    selected: Sequence = ()
    busy: bool = False          # фонова дія, Runner, операція паркування або закриття вікна
    parked: bool = False
    mod_dir: Optional[Path] = None
    overrides: Optional[Mapping[str, Path]] = None   # живі підстановки (None — з рядків)


# tested засвідчує байти texture/dds: дозволено лише для актуального DDS (або DDS без PNG).
TESTED_DDS_STATES = frozenset({'current', 'no-png'})
OVERRIDE_TIP = ('Спершу збережіть підстановку в репозиторій: позначка стосується файлів '
                'у texture/.')
STALE_TIP = 'Спершу опублікуйте DDS («Опублікувати DDS»)'


def mark_tooltips(st: TabState) -> Dict[str, str]:
    """Пояснення, чому позначки вимкнені (порожньо — без пояснення)."""
    sel = list(st.selected)
    if any(live_override(r, st.overrides) is not None for r in sel):
        return {'mark_tested': OVERRIDE_TIP, 'mark_ready': OVERRIDE_TIP}
    tested = STALE_TIP if any(r.dds_state not in TESTED_DDS_STATES for r in sel) else ''
    return {'mark_tested': tested, 'mark_ready': ''}


ACTIONS = ('refresh', 'add_files', 'override', 'clear_override', 'mark_tested', 'mark_ready',
           'publish', 'open_folder', 'save_repo', 'build', 'install', 'remove_test',
           'open_result')


def enabled_actions(st: TabState) -> Dict[str, bool]:
    sel = list(st.selected)
    n = len(sel)
    free = not st.busy
    has_override = any(live_override(r, st.overrides) is not None for r in sel)
    # Позначка стосується файлів у репозиторії: з підстановкою вона була б неправдивою.
    markable = n > 0 and not has_override
    return {
        'refresh': free,
        'add_files': free and st.loaded,
        'override': free and n == 1,
        'clear_override': free and has_override,
        'mark_tested': free and markable and all(r.dds is not None
                                                  and r.dds_state in TESTED_DDS_STATES
                                                  for r in sel),
        'mark_ready': free and markable and all(r.dds is not None or r.png is not None
                                                 for r in sel),
        'publish': free and n > 0 and any(r.png is not None for r in sel),
        'open_folder': n == 1 and folder_of(sel[0]) is not None,
        'save_repo': free and has_override,
        'build': free and n > 0 and all((live_override(r, st.overrides) or r.png or r.dds)
                                        is not None for r in sel),
        'install': free and st.mod_dir is not None and not st.parked,
        'remove_test': free and st.parked,
        'open_result': st.mod_dir is not None,
    }


# --- результат тестової збірки -------------------------------------------------------------
COMPLETED = 'Completed: THREE mod files in '  # = build_mod.COMPLETED (рядок pack_linux)
_MOD_SUFFIXES = ('.pak', '.utoc', '.ucas')


def completed_mod_dir(line: str) -> Optional[Path]:
    """Тека mod/ з рядка пакувальника «Completed: THREE mod files in <dist>/<час>/mod»."""
    line = line.strip()
    if not line.startswith(COMPLETED):
        return None
    rest = line[len(COMPLETED):].strip()
    return Path(rest) if rest else None


def mod_dir_ok(path: Optional[Path]) -> bool:
    if path is None or not Path(path).is_dir():
        return False
    found = {p.suffix for p in Path(path).iterdir() if p.is_file()}
    return all(s in found for s in _MOD_SUFFIXES)


def dist_dirs(root) -> set:
    dist = Path(root) / 'dist'
    try:
        return {p.name for p in dist.iterdir() if p.is_dir()}
    except OSError:
        return set()


def pick_mod_dir(root, completed: Sequence[Path], before: set,
                 after: Optional[set] = None) -> Optional[Path]:
    """Тека результату саме цього запуску: рядок «Completed…» (рівно один), інакше рівно
    одна нова тека dist/<час>, що з'явилась під час запуску; інакше None."""
    if completed:
        if len(set(completed)) != 1:
            return None
        mod = Path(completed[0])
        if not mod.is_absolute():
            mod = Path(root) / mod
        return mod if mod_dir_ok(mod) else None
    new = (dist_dirs(root) if after is None else set(after)) - set(before)
    if len(new) != 1:
        return None
    mod = Path(root) / 'dist' / next(iter(new)) / 'mod'
    return mod if mod_dir_ok(mod) else None


# --- приймання файлів ------------------------------------------------------------------------
@dataclass
class IntakeEntry:
    path: Path
    kind: str                     # 'matched' | 'ambiguous' | 'unmatched'
    candidates: List[str]
    choice: Optional[str]         # rel або SKIP

    @property
    def kind_text(self) -> str:
        return {'matched': 'знайдено', 'ambiguous': 'кілька збігів — виберіть рядок',
                'unmatched': 'не знайдено — виберіть рядок'}[self.kind]


def intake_entries(result: 'intake.MatchResult') -> List[IntakeEntry]:
    entries = [IntakeEntry(Path(p), 'matched', [rel], rel) for p, rel in result.matched.items()]
    entries += [IntakeEntry(Path(p), 'ambiguous', list(c), SKIP)
                for p, c in result.ambiguous.items()]
    entries += [IntakeEntry(Path(p), 'unmatched', [], SKIP) for p in result.unmatched]
    entries.sort(key=lambda e: e.path.name.casefold())
    return entries


def choice_options(entry: IntakeEntry, all_rels: Sequence[str]) -> List[str]:
    """Варіанти вибору рядка: спершу кандидати, далі всі інші рядки каталогу."""
    first = list(entry.candidates)
    seen = set(first)
    return first + [r for r in all_rels if r not in seen]


def duplicate_targets(entries: Sequence[IntakeEntry]) -> Dict[str, List[Path]]:
    """Рядки, до яких зіставлено більше одного файлу."""
    by_rel: Dict[str, List[Path]] = {}
    for e in entries:
        if e.choice is not SKIP:
            by_rel.setdefault(e.choice, []).append(e.path)
    return {rel: paths for rel, paths in by_rel.items() if len(paths) > 1}


def entry_note(entry: IntakeEntry, duplicates: Mapping[str, List[Path]],
               size_warning: Optional[str]) -> str:
    parts = []
    if entry.choice is not SKIP and entry.choice in duplicates:
        others = [p.name for p in duplicates[entry.choice] if p != entry.path]
        parts.append('ДУБЛІКАТ: той самий рядок, що й ' + ', '.join(others))
    if size_warning:
        parts.append(size_warning)
    if entry.path.suffix.lower() not in intake.ACCEPTED:
        parts.append('непідтримуваний формат (потрібен PNG або DDS)')
    return '; '.join(parts)


def accepted_overrides(entries: Sequence[IntakeEntry]) -> Dict[str, Path]:
    dups = duplicate_targets(entries)
    if dups:
        raise ValueError('Кілька файлів зіставлено з тим самим рядком: ' + ', '.join(sorted(dups)))
    return {e.choice: e.path for e in entries
            if e.choice is not SKIP and e.path.suffix.lower() in intake.ACCEPTED}


def intake_summary(entries: Sequence[IntakeEntry]) -> str:
    chosen = sum(1 for e in entries if e.choice is not SKIP)
    dups = duplicate_targets(entries)
    text = f'Файлів: {len(entries)} · буде підставлено: {chosen} · пропущено: {len(entries) - chosen}'
    if dups:
        text += f' · дублікатів: {len(dups)} — виправте перед прийняттям'
    return text


def droppable(paths: Iterable[Path]) -> List[Path]:
    return [Path(p) for p in paths if Path(p).suffix.lower() in intake.ACCEPTED]


# --- фонові задачі (виконуються поза GUI-потоком) ----------------------------------------------
DDS_OVER_PNG_WARNING = ('PNG має пріоритет: цей DDS буде перезаписано під час публікації з PNG '
                        '(«Позначити ready», «Опублікувати DDS», повна збірка з «Оновити DDS із '
                        'PNG»). Попередній DDS тоді буде скопійовано в workspace/backups/<час>/.\n\n'
                        'Зберегти DDS усе одно?')


def backups_text(result) -> str:
    """Хвіст повідомлення про публікацію: скільки замінених DDS скопійовано в бекап."""
    n = len((result or {}).get('backups') or [])
    return f', резервних копій DDS: {n} (workspace/backups/)' if n else ''


def disk_pair(root, rel: str) -> Tuple[Optional[str], Optional[str]]:
    """(sha256 DDS | None, sha256 PNG | None) файлів репозиторію для rel — зараз."""
    root = Path(root)
    dds = root / 'texture/dds' / rel
    png = (root / 'texture/png' / rel).with_suffix('.png')
    return (readiness.digest(dds) if dds.is_file() else None,
            readiness.digest(png) if png.is_file() else None)


def _checked_pairs(root: Path, rels: Sequence[str], records) -> Tuple[Dict[str, tuple], List[str]]:
    """Пари хешів, обчислені ДО перевірки стану, для рядків зі станом DDS ∈ NO_PUBLISH_STATES;
    решта — у другому списку. Якщо файл зміниться після перевірки, readiness.mark(expected=…)
    це помітить і нічого не запише."""
    pairs: Dict[str, tuple] = {}
    other: List[str] = []
    for rel in rels:
        pair = disk_pair(root, rel)
        if texture_cache.dds_state(root, rel, records) in NO_PUBLISH_STATES:
            pairs[rel] = pair
        else:
            other.append(rel)
    return pairs, other


@dataclass
class ReadyPlan:
    """План позначки ready: rels (унікальні, відсортовані), pairs — пари хешів рядків, що
    не потребують публікації (перевірені до стану), need — rel для публікації DDS."""
    rels: List[str]
    pairs: Dict[str, tuple]
    need: List[str]


def ready_plan(root, rels: Sequence[str]) -> ReadyPlan:
    root = Path(root)
    names = sorted(set(rels))
    pairs, need = _checked_pairs(root, names, readiness.load(root))
    return ReadyPlan(names, pairs, need)


def ready_mark(root, plan: ReadyPlan, note: str, by: str, published: Optional[dict]) -> dict:
    """Позначка ready після публікації: записуються саме опубліковані (``published`` —
    результат texture_cache.publish або подія publish-done) чи перевірені пари хешів.
    Якщо PNG/DDS змінилися після публікації чи перевірки — виняток, жодної позначки."""
    pairs = dict(plan.pairs)
    if plan.need:
        done = (published or {}).get('published') or {}
        missing = [rel for rel in plan.need if rel not in done]
        if missing:
            raise RuntimeError('DDS не опубліковано (немає PNG?): ' + ', '.join(sorted(missing))
                               + '. Позначку не записано.')
        pairs.update({rel: tuple(done[rel]) for rel in plan.need})
    count = readiness.mark(root, list(plan.rels), 'ready', by=by, note=note, expected=pairs)
    return {'marked': count, 'published': published, 'publish_needed': list(plan.need)}


def ready_job(root, rels: Sequence[str], note: str, by: str,
              log: Callable[[str], None] = print) -> dict:
    """Позначка ready одним викликом (план → публікація в цьому процесі → позначка).
    GUI публікує окремим процесом (скасовуваним) і викликає ready_plan/ready_mark."""
    root = Path(root)
    plan = ready_plan(root, rels)
    published = None
    if plan.need:
        log(f'Публікація DDS перед позначкою ready: {len(plan.need)}')
        published = texture_cache.publish(root, plan.need, log=log)
    return ready_mark(root, plan, note, by, published)


# --- прогрес публікації (події @@P3R publish-* від texture_cache.py publish) ----------------
def elapsed_text(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f'{h} год {m:02d} хв'
    if m:
        return f'{m} хв {sec} с'
    return f'{sec} с'


def _int(value) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass
class PublishProgress:
    total: int = 0
    index: int = 0
    rel: str = ''
    width: Optional[int] = None
    height: Optional[int] = None
    fmt: Optional[str] = None
    result: Optional[dict] = None
    error: Optional[str] = None

    def feed(self, ev: Mapping) -> None:
        kind = ev.get('event')
        if kind == 'publish-start':
            self.total = _int(ev.get('total')) or 0
        elif kind == 'publish-item':
            index, total = _int(ev.get('index')), _int(ev.get('total'))
            if index is None or total is None:
                return
            self.index, self.total = index, total
            self.rel = str(ev.get('rel') or '')
            self.width, self.height = _int(ev.get('width')), _int(ev.get('height'))
            fmt = ev.get('format')
            self.fmt = str(fmt) if fmt else None
        elif kind == 'publish-done':
            result = ev.get('result')
            self.result = result if isinstance(result, dict) else {}
            self.index = self.total
        elif kind == 'error':
            self.error = str(ev.get('message') or 'невідома помилка')

    def bar(self) -> Tuple[int, int]:
        """(значення, максимум) для прогрес-бару: завершені конвертації з total."""
        if self.total <= 0:
            return 0, 0
        if self.result is not None:
            return self.total, self.total
        return max(0, min(self.index - 1, self.total)), self.total

    def text(self, elapsed: float) -> str:
        if not self.index or self.result is not None:
            return f'Публікація DDS: підготовка… · {elapsed_text(elapsed)}'
        parts = [f'PNG → DDS {self.index}/{self.total}: {Path(self.rel).name}']
        if self.width and self.height:
            parts.append(f'{self.width}×{self.height}')
        if self.fmt:
            parts.append(self.fmt)
        return ' '.join(parts) + f' · {elapsed_text(elapsed)}'


PUBLISH_CANCELLED = 'Публікацію скасовано; статус не змінено.'


def publish_failure(progress: PublishProgress, code: int) -> str:
    """Текст помилки процесу публікації (подія error має пріоритет)."""
    if progress.error:
        return progress.error
    if code == 0:
        return 'процес публікації завершився без результату (немає події publish-done)'
    return f'процес публікації завершився з кодом {code}'


def tested_job(root, rels: Sequence[str], by: str) -> int:
    """Позначка tested лише для актуальних DDS (стан ∈ {current, no-png}) — перевірка
    у фоновій задачі, а не за станом каталогу; записується перевірена пара хешів."""
    root = Path(root)
    pairs, bad = _checked_pairs(root, rels, readiness.load(root))
    if bad:
        raise RuntimeError('DDS неактуальний (застарів, немає або невідомо) — спершу '
                           'опублікуйте DDS: ' + ', '.join(sorted(bad)) + '. Позначку не записано.')
    return readiness.mark(root, list(rels), 'tested', by=by, expected=pairs)


def decode_image(path) -> Tuple[bytes, int, int]:
    """Декодує PNG/DDS через Pillow у RGBA8: (байти, ширина, висота)."""
    from PIL import Image
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f'файлу немає: {path}')
    with Image.open(path) as im:
        im.load()
        rgba = im.convert('RGBA')
    return rgba.tobytes(), rgba.width, rgba.height
