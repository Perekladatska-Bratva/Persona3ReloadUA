"""Qt-free texture catalog and filters for the GUI."""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from pathlib import Path

from . import _paths  # noqa: F401  (sys.path setup before the imports below)
import readiness
import texture_cache

SOURCES = frozenset({'PNG', 'DDS', 'override'})
DDS_STATES = frozenset({'current', 'stale', 'missing', 'no-png', 'unknown'})

_FOURCC = {b'DXT1': 'BC1', b'DXT2': 'BC2', b'DXT3': 'BC2', b'DXT4': 'BC3',
           b'DXT5': 'BC3', b'ATI1': 'BC4', b'BC4U': 'BC4', b'BC4S': 'BC4',
           b'ATI2': 'BC5', b'BC5U': 'BC5', b'BC5S': 'BC5'}
_DXGI = {71: 'BC1', 72: 'BC1', 74: 'BC2', 75: 'BC2', 77: 'BC3', 78: 'BC3',
         80: 'BC4', 81: 'BC4', 83: 'BC5', 84: 'BC5', 95: 'BC6H', 96: 'BC6H',
         98: 'BC7', 99: 'BC7', 70: 'BC1', 76: 'BC3', 79: 'BC4',
         82: 'BC5', 94: 'BC6H', 97: 'BC7', 28: 'RGBA8', 29: 'RGBA8', 87: 'BGRA8',
         91: 'BGRA8', 61: 'R8', 10: 'RGBA16F', 2: 'RGBA32F'}


@dataclass
class TextureRow:
    rel: str
    folder: str
    fmt: str
    size: tuple[int, int] | None
    source: str
    dds_state: str
    status: str
    previous: str | None
    by: str
    at: str
    note: str
    png: Path | None
    dds: Path | None
    override: Path | None


@dataclass
class FilterSpec:
    search: str = ''
    statuses: frozenset = frozenset(readiness.STATUSES)
    only_reset: bool = False
    sources: frozenset = SOURCES
    dds_states: frozenset = DDS_STATES
    folder: str = ''


def dds_header(path: Path) -> tuple[str, tuple[int, int] | None]:
    """(format name, (width, height)) from the DDS header; ('—', None) if unreadable."""
    try:
        with Path(path).open('rb') as f:
            head = f.read(148)
    except OSError:
        return '—', None
    if len(head) < 128 or head[:4] != b'DDS ':
        return '—', None
    try:
        height, width = struct.unpack_from('<II', head, 12)
        flags, fourcc = struct.unpack_from('<I4s', head, 80)
    except struct.error:
        return '—', None
    if flags & 0x4:  # DDPF_FOURCC
        if fourcc == b'DX10' and len(head) >= 148:
            dxgi = struct.unpack_from('<I', head, 128)[0]
            fmt = _DXGI.get(dxgi, f'DXGI {dxgi}')
        else:
            fmt = _FOURCC.get(fourcc, fourcc.decode('ascii', 'replace').strip('\0'))
    else:
        bits = struct.unpack_from('<I', head, 88)[0]
        fmt = {32: 'RGBA8', 24: 'RGB8', 16: 'RG16', 8: 'R8'}.get(bits, f'{bits}bpp')
    return fmt, (width, height)


def _png_size(path: Path) -> tuple[int, int] | None:
    try:
        with Path(path).open('rb') as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    try:
        return struct.unpack_from('>II', head, 16)
    except struct.error:
        return None


def _scan(base: Path, suffix: str) -> dict[str, Path]:
    """Map rel(.dds) -> file for files with `suffix`. os.walk avoids a stat per file
    (slow on mounted/VM filesystems)."""
    found = {}
    if not base.is_dir():
        return found
    for dirpath, _dirs, names in os.walk(base):
        for name in names:
            if name.lower().endswith(suffix):
                p = Path(dirpath)/name
                rel = p.relative_to(base)
                found[rel.with_suffix('.dds').as_posix()] = p
    return found


def build_catalog(root, overrides: dict[str, Path] | None = None) -> list[TextureRow]:
    root = Path(root)
    overrides = overrides or {}
    dds_files = _scan(root/'texture/dds', '.dds')
    png_files = _scan(root/'texture/png', '.png')
    templates = str(root/'dev/tools/dds_l10n/source')
    records = readiness.load(root)
    rows = []
    for rel in sorted(dds_files.keys() | png_files.keys()):
        if not os.path.isfile(os.path.join(templates, rel[:-4]+'.uasset')):
            continue
        dds, png = dds_files.get(rel), png_files.get(rel)
        override = Path(overrides[rel]) if rel in overrides else None
        source = 'override' if override else 'PNG' if png else 'DDS'
        fmt, size = dds_header(dds) if dds else ('—', None)
        if size is None:
            size = _png_size(override or png) if (override or png) else None
        eff = readiness.effective(root, rel, records)
        rec = eff.record
        rows.append(TextureRow(
            rel=rel, folder='' if Path(rel).parent.as_posix() == '.' else Path(rel).parent.as_posix(),
            fmt=fmt, size=size, source=source,
            dds_state=texture_cache.dds_state(root, rel, records),
            status=eff.status, previous=eff.previous,
            by=rec.by if rec else '', at=rec.at if rec else '', note=rec.note if rec else '',
            png=png, dds=dds, override=override))
    return rows


def apply(rows, spec: FilterSpec) -> list[TextureRow]:
    needle = spec.search.casefold()
    prefix = spec.folder.strip('/')
    out = []
    for r in rows:
        if needle and needle not in r.rel.casefold():
            continue
        if prefix and not (r.rel == prefix or r.rel.startswith(prefix + '/')):
            continue
        if r.status not in spec.statuses or r.source not in spec.sources:
            continue
        if r.dds_state not in spec.dds_states:
            continue
        if spec.only_reset and r.previous is None:
            continue
        out.append(r)
    return out


def folder_counts(rows) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        parts = r.rel.split('/')[:-1]
        for i in range(1, len(parts)+1):
            key = '/'.join(parts[:i])
            counts[key] = counts.get(key, 0) + 1
    return counts
