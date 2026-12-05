"""Hash-bound texture readiness tracker (untested / tested / ready).

A record is valid only while the DDS (and the PNG, if present) are byte-for-byte
the ones that were reviewed; any change silently resets the effective status to
``untested`` while remembering what it was before.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

READINESS = 'texture/readiness.json'
LEGACY = 'texture/approved.json'
STATUSES = ('untested', 'tested', 'ready')

_DIGESTS: dict[tuple, str] = {}


@dataclass(frozen=True)
class Record:
    status: str
    dds_sha256: str
    png_sha256: str | None
    by: str
    at: str
    note: str = ''


@dataclass(frozen=True)
class Effective:
    status: str
    previous: str | None
    record: Record | None


_RACY_NS = 2 * 1_000_000_000


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def digest(path) -> str:
    """SHA-256 of a file, memoized by (path, size, mtime, inode, ctime).

    Files modified within the last 2 seconds are always rehashed and never
    stored ("racy git" rule): a same-size rewrite inside the filesystem's
    timestamp granularity would otherwise return a stale hash.
    """
    path = Path(path).resolve()
    st = path.stat()
    if time.time_ns() - st.st_mtime_ns < _RACY_NS:
        return _hash_file(path)
    key = (str(path), st.st_size, st.st_mtime_ns, st.st_ino, st.st_ctime_ns)
    cached = _DIGESTS.get(key)
    if cached is None:
        cached = _DIGESTS[key] = _hash_file(path)
    return cached


def _legacy_records(path: Path) -> dict[str, Record]:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('очікувався JSON-об\'єкт')
        today = date.today().isoformat()
        return {name: Record('ready', rec['dds_sha256'], rec.get('png_sha256'),
                             'migrated', today, '')
                for name, rec in data.items()}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f'Пошкоджений файл {LEGACY}: {error}') from error


def load(root) -> dict[str, Record]:
    root = Path(root)
    path = root / READINESS
    if not path.is_file():
        legacy = root / LEGACY
        return _legacy_records(legacy) if legacy.is_file() else {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('очікувався JSON-об\'єкт')
        records = {}
        for name, rec in data.items():
            status = rec['status']
            if status not in STATUSES:
                raise ValueError(f'невідомий статус «{status}» для {name}')
            records[name] = Record(status, rec['dds_sha256'], rec.get('png_sha256'),
                                   rec.get('by', ''), rec.get('at', ''), rec.get('note', ''))
        return records
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f'Пошкоджений файл {READINESS}: {error}') from error


def save(root, records: dict[str, Record]) -> None:
    path = Path(root) / READINESS
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {name: asdict(rec) for name, rec in records.items()}
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n',
                                     dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(text)
        except BaseException:
            stream.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def migrate(root) -> int:
    root = Path(root)
    if (root / READINESS).exists():
        raise FileExistsError(f'{READINESS} вже існує')
    records = load(root)
    save(root, records)
    (root / LEGACY).unlink(missing_ok=True)
    return len(records)


def _png_path(root: Path, rel: str) -> Path:
    return (root / 'texture/png' / rel).with_suffix('.png')


def effective(root, rel: str, records: dict[str, Record]) -> Effective:
    root = Path(root)
    record = records.get(rel)
    if record is None:
        return Effective('untested', None, None)
    dds = root / 'texture/dds' / rel
    png = _png_path(root, rel)
    # A removed PNG keeps the status; a PNG that exists must match the record.
    changed = (not dds.is_file() or record.dds_sha256 != digest(dds)
               or (png.is_file() and (record.png_sha256 is None
                                      or record.png_sha256 != digest(png))))
    if changed:
        return Effective('untested', record.status, record)
    return Effective(record.status, None, record)


def is_ready(root, rel: str, records: dict[str, Record]) -> bool:
    return effective(root, rel, records).status == 'ready'


def _check_rel(name: str) -> Path:
    rel = Path(name)
    if rel.is_absolute() or '..' in rel.parts or rel.suffix.lower() != '.dds':
        raise ValueError(f'Некоректний шлях текстури: {name}')
    return rel


def mark(root, rels: list[str], status: str, *, by: str, note: str = '') -> int:
    if status not in ('tested', 'ready'):
        raise ValueError(f'Недопустимий статус для позначки: {status}')
    root = Path(root)
    names = sorted(set(rels))
    for name in names:  # validate the whole selection before touching the file
        rel = _check_rel(name)
        if not (root / 'texture/dds' / rel).is_file():
            raise FileNotFoundError(f'DDS не знайдено: {root / "texture/dds" / rel}')
    records = load(root)
    at = datetime.now().replace(microsecond=0).isoformat()
    for name in names:
        rel = _check_rel(name)
        png = _png_path(root, rel.as_posix())
        records[rel.as_posix()] = Record(
            status, digest(root / 'texture/dds' / rel),
            digest(png) if png.is_file() else None, by, at, note)
    save(root, records)
    return len(names)


def clear(root, rels: list[str]) -> int:
    root = Path(root)
    names = sorted(set(rels))
    for name in names:
        _check_rel(name)
    records = load(root)
    removed = sum(1 for name in names if records.pop(Path(name).as_posix(), None) is not None)
    if removed:
        save(root, records)
    return removed


def current_user(root) -> str:
    try:
        out = subprocess.run(['git', 'config', 'user.name'], cwd=str(root), text=True,
                             capture_output=True, timeout=10).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return getpass.getuser()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv != ['migrate']:
        print('Використання: readiness.py migrate', file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[3]
    try:
        count = migrate(root)
    except (FileExistsError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f'Мігровано записів: {count}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
