"""Безпечне паркування `~mods` і встановлення тестової збірки (без Qt).

Принципи: перед будь-якою зміною файлів у `state.json` записано, що саме буде
зроблено (хеші); файли ніколи не видаляються до перевірки копії за SHA-256.

Модель відновлення (попередньо обчислений план + висновок за станом диска).
`state.json` містить повний план: `parked` (rel + SHA-256 файлів користувача) і
`test` (rel + SHA-256 тестових файлів). Про те, скільки кроків виконано до збою,
не записується нічого: `remove_test` виводить це з диска окремо для кожного rel:
  * у `~mods/rel` лежить файл із хешем з `parked` -> це файл користувача (ще не
    запаркований або вже повернений): лишаємо, копію в парковці прибираємо;
  * у `~mods/rel` лежить тестовий файл (хеш з `test`) -> видаляємо, але лише якщо
    rel не було в `parked`, або валідна (за SHA-256) запаркована копія є в park_dir;
  * `~mods/rel` відсутній -> повертаємо з park_dir (копія має збігатися за SHA-256);
  * будь-що інше -> RuntimeError, жодних змін.
Усі перевірки виконуються до першої зміни. Недокопійовані тимчасові файли `*.p3rua-part` прибираються
першими (але ніколи не файли з `parked`). Копіювання на інший диск: `.part` -> SHA-256 -> os.replace -> видалення
джерела, тож у кожен момент хоча б одна повна копія існує.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

PART = '.p3rua-part'
_PART_RE = re.compile(r'^(?P<base>.+)' + re.escape(PART) + r'(?:-\d+)?$')
_RESERVED: set = set()  # шляхи файлів користувача/тесту: тимчасові імена їх не займають
MOD_NAMES = tuple(f'pakchunk999-Ukrainian_P.{e}' for e in ('pak', 'utoc', 'ucas'))


def _parked_root(root) -> Path:
    return Path(root) / 'workspace' / 'parked-mod'


def _state_path(root) -> Path:
    return _parked_root(root) / 'state.json'


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _write_state(root, data: dict) -> None:
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def state(root) -> Optional[dict]:
    path = _state_path(root)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not all(
                k in data for k in ('phase', 'mods_dir', 'park_dir', 'parked', 'test')):
            raise ValueError('невірна структура')
    except (ValueError, OSError) as e:
        raise RuntimeError(f'Файл стану паркування пошкоджено: {path} ({e}). '
                           'Нічого не змінено; запарковані файли лежать у '
                           f'{path.parent}.') from e
    return data


def mods_listing(mods_dir) -> List[str]:
    base = Path(mods_dir)
    if not base.is_dir():
        return []
    return sorted(p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file())


def _copy_verified(src: Path, dst: Path, expected: Optional[str] = None) -> str:
    """Копія через `.part` з перевіркою SHA-256; повертає хеш."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + PART)
    n = 1
    while part.exists() or part in _RESERVED:  # не чіпаємо чужі файли з подібною назвою
        n += 1
        part = dst.with_name(f'{dst.name}{PART}-{n}')
    shutil.copy2(src, part)
    want = expected or _sha256(src)
    if _sha256(part) != want:
        try:
            part.unlink()
        except OSError:
            pass
        raise RuntimeError(f'Копія файлу {src.name} не збігається з оригіналом (SHA-256); '
                           'оригінал залишено на місці.')
    os.replace(part, dst)
    return want


def _move(src, dst) -> None:
    """Переміщення; на іншому диску — копія, перевірка SHA-256, видалення джерела."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        _copy_verified(src, dst)
        src.unlink()


def _reserve(st: dict) -> None:
    _RESERVED.clear()
    for item in st['parked'] + st['test']:
        _RESERVED.add(Path(st['mods_dir']) / item['rel'])
        _RESERVED.add(Path(st['park_dir']) / item['rel'])


def _unlink_quiet(p: Path) -> None:
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def _stamp() -> str:
    return datetime.now().strftime('%Y-%m-%d_%H-%M-%S')


def _unique_dir(parent: Path) -> Path:
    base = _stamp()
    cand, n = parent / base, 1
    while cand.exists():
        n += 1
        cand = parent / f'{base}-{n}'
    return cand


def _check_mod_dir(mod_dir: Path) -> None:
    missing = [n for n in MOD_NAMES if not (Path(mod_dir) / n).is_file()]
    if missing:
        raise FileNotFoundError('У теці збірки немає файлів: ' + ', '.join(missing))


def _check_not_parked(root) -> None:
    if state(root) is not None:
        raise RuntimeError('Тест уже встановлено: спершу поверніть запарковані файли '
                           '(«Повернути»).')


def install_test(root, mods_dir: Path, mod_dir: Path) -> dict:
    mods_dir, mod_dir = Path(mods_dir), Path(mod_dir)
    _check_not_parked(root)
    if not mods_dir.is_dir():
        raise FileNotFoundError(f'Теки ~mods не існує: {mods_dir}')
    _check_mod_dir(mod_dir)
    links = []
    for cur, dirs, files in os.walk(mods_dir, followlinks=False):
        for n in dirs + files:
            if os.path.islink(os.path.join(cur, n)):
                links.append(os.path.relpath(os.path.join(cur, n), mods_dir))
    if links:
        raise RuntimeError('У ~mods є символьні посилання, паркування їх не підтримує: '
                           + ', '.join(sorted(links)))
    park_dir = _unique_dir(_parked_root(root))
    parked = [{'rel': rel, 'sha256': _sha256(mods_dir / rel)} for rel in mods_listing(mods_dir)]
    test = [{'rel': n, 'sha256': _sha256(mod_dir / n)} for n in MOD_NAMES]
    st: Dict = {'phase': 'parking', 'mods_dir': str(mods_dir), 'park_dir': str(park_dir),
                'parked': parked, 'test': test}
    park_dir.mkdir(parents=True, exist_ok=True)
    _write_state(root, st)
    _reserve(st)
    try:
        for item in parked:
            _move(mods_dir / item['rel'], park_dir / item['rel'])
        for item in test:
            _copy_verified(mod_dir / item['rel'], mods_dir / item['rel'], item['sha256'])
    finally:
        _RESERVED.clear()
    st['phase'] = 'installed'
    _write_state(root, st)
    return st


def remove_test(root) -> None:
    st = state(root)
    if st is None:
        raise RuntimeError('Немає встановленого тесту, який треба прибрати.')
    _reserve(st)
    try:
        _remove_test(root, st)
    finally:
        _RESERVED.clear()


def _remove_test(root, st: dict) -> None:
    mods_dir, park_dir = Path(st['mods_dir']), Path(st['park_dir'])

    # 0. недокопійовані тимчасові файли (лише наш суфікс; ніколи не rel із parked)
    protected = {i['rel'] for i in st['parked']}
    known = protected | {i['rel'] for i in st['test']}

    def sweep(base: Path, only_known: bool):
        if not base.is_dir():
            return
        for p in list(base.rglob('*')):
            m = _PART_RE.match(p.name)
            if not m or not p.is_file() or p.is_symlink():
                continue
            rel = p.relative_to(base).as_posix()
            if rel in protected:
                continue
            if only_known and p.with_name(m.group('base')).relative_to(base).as_posix() not in known:
                continue
            _unlink_quiet(p)

    sweep(mods_dir, True)
    sweep(park_dir, False)

    # 1. план за станом диска (без змін)
    parked = {i['rel']: i['sha256'] for i in st['parked']}
    test = {i['rel']: i['sha256'] for i in st['test']}
    conflicts, plan = [], []

    def valid_park(rel):
        p = park_dir / rel
        return p.is_file() and _sha256(p) == parked[rel]

    for rel, ps in parked.items():
        dest = mods_dir / rel
        if dest.is_file():
            h = _sha256(dest)
            if h == ps:
                plan.append((rel, 'keep'))
            elif test.get(rel) == h and valid_park(rel):
                plan.append((rel, 'swap'))
            else:
                conflicts.append(rel)
        elif dest.exists():
            conflicts.append(rel)
        elif valid_park(rel):
            plan.append((rel, 'restore'))
        else:
            conflicts.append(rel)
    for rel, ts in test.items():
        if rel in parked:
            continue
        dest = mods_dir / rel
        if dest.is_file():
            if _sha256(dest) == ts:
                plan.append((rel, 'delete'))
            else:
                conflicts.append(rel)
        elif dest.exists():
            conflicts.append(rel)
    if conflicts:
        raise RuntimeError('Файли в ~mods змінено після встановлення тесту або втрачено, '
                           'нічого не змінено: ' + ', '.join(sorted(conflicts)))

    # 2. зміни
    for rel, action in plan:
        dest, src = mods_dir / rel, park_dir / rel
        if action == 'delete':
            dest.unlink()
        elif action == 'swap':
            dest.unlink()
            _move(src, dest)
        elif action == 'restore':
            _move(src, dest)
        elif action == 'keep' and src.is_file() and _sha256(src) == parked[rel]:
            src.unlink()

    # 3. прибирання порожніх тек і state
    if park_dir.is_dir():
        for d in sorted((p for p in park_dir.rglob('*') if p.is_dir()), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
        try:
            park_dir.rmdir()
        except OSError:
            pass
    _state_path(root).unlink()


def install_full(root, mods_dir, mod_dir) -> Path:
    mods_dir, mod_dir = Path(mods_dir), Path(mod_dir)
    _check_not_parked(root)
    if not mods_dir.is_dir():
        raise FileNotFoundError(f'Теки ~mods не існує: {mods_dir}')
    _check_mod_dir(mod_dir)
    backup = _unique_dir(Path(root) / 'workspace' / 'backups')
    for rel in mods_listing(mods_dir):
        _copy_verified(mods_dir / rel, backup / 'mods' / rel)
    (backup / 'mods').mkdir(parents=True, exist_ok=True)
    for n in MOD_NAMES:
        _copy_verified(mod_dir / n, mods_dir / n)
    return backup
