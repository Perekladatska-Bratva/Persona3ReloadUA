"""Explicit, hash-guarded in-game approval of finished texture DDS files."""
from pathlib import Path
import hashlib
import json
import os
import tempfile


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def load(root):
    """Read the shared review record; absent or invalid JSON means no approvals."""
    path = Path(root) / 'texture/approved.json'
    try:
        records = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(records, dict):
            return records
    except (OSError, ValueError):
        pass
    return {}


def approved(root, relative, records=None):
    """Return true only while the reviewed DDS and optional PNG are unchanged."""
    root, relative = Path(root), Path(relative)
    record = (records if records is not None else load(root)).get(relative.as_posix())
    if not isinstance(record, dict):
        return False
    dds = root / 'texture/dds' / relative
    png = (root / 'texture/png' / relative).with_suffix('.png')
    # Removing a finished PNG is allowed. If it remains, its hash must still
    # match the art that was present when this DDS passed the in-game review.
    return (dds.is_file() and record.get('dds_sha256') == digest(dds)
            and (not png.is_file() or record.get('png_sha256') == digest(png)))


def mark(root, relatives):
    """Approve all selected DDS files atomically after checking each exists."""
    root = Path(root)
    names = sorted(set(relatives))
    records = load(root)
    # Validate the entire selection before changing the approval file.
    updates = {}
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or relative.suffix.lower() != '.dds':
            raise ValueError(f'Invalid texture path: {name}')
        dds = root / 'texture/dds' / relative
        png = (root / 'texture/png' / relative).with_suffix('.png')
        if not dds.is_file():
            raise FileNotFoundError(f'Cannot approve missing DDS: {dds}')
        updates[relative.as_posix()] = {
            'dds_sha256': digest(dds),
            'png_sha256': digest(png) if png.is_file() else None,
            'review': 'confirmed-in-game',
        }
    records.update(updates)
    path = root / 'texture/approved.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        json.dump(records, stream, ensure_ascii=False, indent=2, sort_keys=True)
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)
    return len(updates)


def unmark(root, relatives):
    """Remove only the selected review marks, leaving PNG and DDS untouched."""
    root = Path(root)
    names = sorted(set(relatives))
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or relative.suffix.lower() != '.dds':
            raise ValueError(f'Invalid texture path: {name}')
    records = load(root)
    removed = 0
    for name in names:
        if records.pop(Path(name).as_posix(), None) is not None:
            removed += 1
    if removed == 0:
        return 0
    path = root / 'texture/approved.json'
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        json.dump(records, stream, ensure_ascii=False, indent=2, sort_keys=True)
    try:
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)
    return removed
