"""Безпечне паркування `~mods` і встановлення тестової збірки (без Qt).

Принципи: перед будь-якою зміною файлів у `state.json` записано, що саме буде
зроблено (хеші); файли ніколи не видаляються до перевірки копії за SHA-256.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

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
    return json.loads(path.read_text(encoding='utf-8'))


def mods_listing(mods_dir) -> List[str]:
    base = Path(mods_dir)
    if not base.is_dir():
        return []
    return sorted(p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file())


def _copy_verified(src: Path, dst: Path, expected: Optional[str] = None) -> str:
    """Копія через `.part` з перевіркою SHA-256; повертає хеш."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + '.part')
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
    park_dir = _unique_dir(_parked_root(root))
    parked = [{'rel': rel, 'sha256': _sha256(mods_dir / rel)} for rel in mods_listing(mods_dir)]
    test = [{'rel': n, 'sha256': _sha256(mod_dir / n)} for n in MOD_NAMES]
    st: Dict = {'phase': 'parking', 'mods_dir': str(mods_dir), 'park_dir': str(park_dir),
                'parked': parked, 'test': test}
    park_dir.mkdir(parents=True, exist_ok=True)
    _write_state(root, st)
    for item in parked:
        _move(mods_dir / item['rel'], park_dir / item['rel'])
    for item in test:
        _copy_verified(mod_dir / item['rel'], mods_dir / item['rel'], item['sha256'])
    st['phase'] = 'installed'
    _write_state(root, st)
    return st


def remove_test(root) -> None:
    st = state(root)
    if st is None:
        raise RuntimeError('Немає встановленого тесту, який треба прибрати.')
    mods_dir, park_dir = Path(st['mods_dir']), Path(st['park_dir'])

    # 1. тестові файли: видаляємо лише ті, що збігаються за SHA-256
    to_delete, changed = [], []
    for item in st['test']:
        p = mods_dir / item['rel']
        if not p.is_file():
            continue
        (to_delete if _sha256(p) == item['sha256'] else changed).append(item['rel'])
    if changed:
        raise RuntimeError('Тестові файли в ~mods змінено після встановлення, нічого не '
                           'змінено: ' + ', '.join(changed))

    # 2. конфлікти для запаркованих файлів (до будь-яких змін)
    deleting = set(to_delete)
    conflicts, plan = [], []
    for item in st['parked']:
        rel, want = item['rel'], item['sha256']
        dest, src = mods_dir / rel, park_dir / rel
        if dest.is_file() and rel not in deleting:
            if _sha256(dest) == want:
                plan.append((rel, 'done'))
            else:
                conflicts.append(rel)
        elif src.is_file():
            plan.append((rel, 'restore'))
        else:
            conflicts.append(rel)
    if conflicts:
        raise RuntimeError('Не можна безпечно повернути файли (у ~mods є інший вміст або '
                           'файл втрачено), нічого не змінено: ' + ', '.join(conflicts))
    for rel, action in plan:
        if action == 'restore' and _sha256(park_dir / rel) != next(
                i['sha256'] for i in st['parked'] if i['rel'] == rel):
            raise RuntimeError(f'Запарковану копію {rel} пошкоджено (SHA-256), нічого не змінено.')

    # 3. зміни
    for rel in to_delete:
        (mods_dir / rel).unlink()
    for rel, action in plan:
        dest, src = mods_dir / rel, park_dir / rel
        if action == 'restore':
            _move(src, dest)
        elif src.is_file():  # лишилась копія після збою між копіюванням і видаленням
            src.unlink()

    # 4. прибирання порожніх тек і state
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
