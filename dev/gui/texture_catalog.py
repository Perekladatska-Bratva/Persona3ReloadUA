"""Texture filtering; discovery time is explicitly distinct from creation time."""
from pathlib import Path
from datetime import datetime, timedelta
import json
import os
import tempfile
import time
import hashlib
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools/dds_l10n'))
from readiness import effective, load as load_approvals


def _digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def texture_status(root, entries):
    """Report known publication provenance without guessing from modification times."""
    root = Path(root)
    try:
        published = json.loads((root/'workspace/texture-publications.json').read_text())
        if not isinstance(published, dict):
            published = {}
    except (OSError, ValueError):
        published = {}
    # Two independent facts: approval means a human checked this DDS in game;
    # publication only proves that DDS bytes came from the recorded PNG.
    approvals = load_approvals(root)
    result = {}
    for relative in entries:
        png = (root/'texture/png'/relative).with_suffix('.png')
        dds = root/'texture/dds'/relative
        state = effective(root, relative, approvals)
        if state.status == 'ready':
            result[relative] = 'Готовий DDS'
            continue
        approval = state.record if state.previous == 'ready' else None
        if approval is not None and dds.is_file():
            # Do not keep showing "ready" after the reviewed bytes change.
            if png.is_file() and approval.png_sha256 != _digest(png):
                result[relative] = 'PNG змінено'
            else:
                result[relative] = 'DDS змінено'
            continue
        if not png.is_file():
            result[relative] = 'Лише DDS' if dds.is_file() else 'Немає файлів'
        elif not dds.is_file():
            result[relative] = 'Потрібен DDS'
        else:
            record = published.get(relative)
            if not isinstance(record, dict) or not {'png_sha256','dds_sha256'} <= record.keys():
                result[relative] = 'Не перевірено'
            elif _digest(png) != record['png_sha256']:
                result[relative] = 'PNG змінено'
            elif _digest(dds) != record['dds_sha256']:
                result[relative] = 'DDS змінено'
            else:
                result[relative] = 'DDS відповідає PNG'
    return result


def catalog(root, filenames):
    """Remember first discovery, not filesystem creation time.

    Linux birth times and copied file metadata are inconsistent. The first
    scan is predictable across both supported platforms.
    """
    path = Path(root)/'workspace/texture-discovery.json'
    try:
        seen = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(seen, dict):
            seen = {}
    except (OSError, ValueError):
        seen = {}
    result = {}
    for filename in filenames:
        file = Path(filename)
        try:
            stat = file.stat()
        except OSError:
            continue
        key = str(file.resolve())
        stamp = seen.get(key)
        if not isinstance(stamp, (int, float)):
            stamp = time.time()
        seen[key] = stamp
        result[str(filename)] = {'seen': stamp, 'modified': stat.st_mtime}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
        pending = Path(f.name)
        json.dump(seen, f, ensure_ascii=False)
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)
    return result


def select(entries, overrides, metadata, search='', fmt='Усі', days=0,
           date_kind='modified', newest=False, now=None):
    now = now or datetime.now()
    cutoff = (now.replace(hour=0, minute=0, second=0, microsecond=0)
              if days == 1 else now-timedelta(days=days)).timestamp() if days else None
    rows = []
    for relative, original in entries.items():
        source = overrides.get(relative, original)
        info = metadata.get(str(source))
        if info is None:
            continue
        if search and search.casefold() not in relative.casefold():
            continue
        if fmt != 'Усі' and Path(source).suffix.upper() != '.'+fmt:
            continue
        stamp = info[date_kind]
        if cutoff is not None and stamp < cutoff:
            continue
        rows.append((relative, source, stamp))
    return sorted(rows, key=(lambda row: (-row[2], row[0])) if newest else lambda row: row[0])
