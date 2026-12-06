"""Content-addressed PNG conversion cache shared by CLI and GUI builds."""
from pathlib import Path
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import importlib.metadata
sys.path.insert(0, str(Path(__file__).resolve().parent))


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


import readiness


def cache_key(root, png, relative, *, allow_resize=False):
    """Return (key, key_data) identifying the DDS produced from these inputs."""
    root, png, relative = Path(root), Path(png), Path(relative).with_suffix('.dds')
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Invalid texture resource path')
    asset = (root/'dev/tools/dds_l10n/source'/relative).with_suffix('.uasset')
    if not asset.is_file():
        raise ValueError(f'[PNG ERROR] Missing original UAsset for {relative}: {asset}')
    deps = [asset]
    deps += [asset.with_suffix(ext) for ext in ('.ubulk','.uptnl','.uexp') if asset.with_suffix(ext).exists()]
    src = root/'dev/tools/UE4-DDS-Tools/src'
    deps += [p for p in [root/'dev/tools/dds_l10n/image_to_dds.py',src/'p3rtex.py',
                         src/'directx/texconv.py',src/'directx/dds.py',
                         src/'directx'/('texconv.dll' if os.name=='nt' else 'libtexconv.so')] if p.is_file()]
    # Hash the PNG, game template and converter implementation. A cache hit
    # is safe only when all inputs affecting DDS bytes still match.
    key_data = {'version':2,'quality':'normal','allow_resize':allow_resize,'platform':os.name,'pillow':importlib.metadata.version('Pillow'),'resource':relative.as_posix(),
                'png':readiness.digest(png),'dependencies':[[str(p.relative_to(root)),readiness.digest(p)] for p in deps]}
    key = hashlib.sha256(json.dumps(key_data,sort_keys=True).encode()).hexdigest()
    return key, key_data


def lookup(root, png, relative):
    """Cached DDS for these inputs if its metadata and bytes verify; never converts."""
    root = Path(root)
    try:
        key, key_data = cache_key(root, png, relative)
    except (ValueError, OSError):
        return None
    cache = root/'workspace/texture-dds-cache'
    output, metadata = cache/(key+'.dds'), cache/(key+'.json')
    try:
        data = json.loads(metadata.read_text())
        if data['key']==key_data and output.is_file() and data['dds_sha256']==readiness.digest(output):
            return output
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def convert(root, png, relative, *, allow_resize=False):
    root, png, relative = Path(root), Path(png), Path(relative).with_suffix('.dds')
    key, key_data = cache_key(root, png, relative, allow_resize=allow_resize)
    src = root/'dev/tools/UE4-DDS-Tools/src'
    asset = (root/'dev/tools/dds_l10n/source'/relative).with_suffix('.uasset')
    cache = root/'workspace/texture-dds-cache'
    cache.mkdir(parents=True,exist_ok=True)
    output, metadata = cache/(key+'.dds'), cache/(key+'.json')
    try:
        data = json.loads(metadata.read_text())
        if data['key']==key_data and output.is_file() and data['dds_sha256']==digest(output):
            print(f'[PNG cache] {relative}',flush=True)
            return output
    except (OSError,ValueError,KeyError):
        pass
    sys.path.insert(0,str(src))
    import p3rtex
    with tempfile.TemporaryDirectory(prefix='pending-',dir=cache) as tmp:
        tmp = Path(tmp)
        snapshot = tmp/'input.png'
        # Work from a snapshot so the artist cannot change a PNG halfway
        # through a slow BC7 encode without us noticing.
        shutil.copyfile(png,snapshot)
        if digest(snapshot)!=key_data['png']:
            raise RuntimeError(f'[PNG ERROR] File changed during conversion: {png}')
        reference, generated = tmp/'reference.dds', tmp/'result.dds'
        with contextlib.redirect_stdout(io.StringIO()):
            _, tex = p3rtex._load_texture(str(asset))
            if tex is None:
                raise ValueError(f'[PNG ERROR] Not a texture: {asset}')
            tex.get_dds().save(str(reference))
        print(f'[PNG -> DDS] {relative}',flush=True)
        # A 2048×2048 BC7 texture on Linux uses the CPU codec and can exceed
        # ten minutes at normal quality. Keep the timeout configurable, while
        # allowing an hour by default for large assets. GUI cancellation still
        # terminates the child process group before this limit.
        timeout_seconds = int(os.environ.get('P3R_TEXTURE_TIMEOUT','3600'))
        if timeout_seconds <= 0:
            raise ValueError('P3R_TEXTURE_TIMEOUT must be positive')
        print(f'[PNG -> DDS] maximum wait: {timeout_seconds}s (normal-quality BC7 can be slow)',flush=True)
        try:
            subprocess.run([sys.executable,'-u',str(root/'dev/tools/dds_l10n/image_to_dds.py'),
                            '--quality','normal',*(['--allow-resize'] if allow_resize else []),
                            str(snapshot),str(reference),str(generated)],check=True,
                           timeout=timeout_seconds,
                           env=dict(os.environ,OMP_NUM_THREADS='1'))
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f'[PNG ERROR] {relative}: normal-quality conversion exceeded {timeout_seconds}s. '
                'Existing DDS was kept. Retry only this PNG or raise P3R_TEXTURE_TIMEOUT.'
            ) from error
        except subprocess.CalledProcessError as error:
            raise RuntimeError(f'[PNG ERROR] Conversion failed for {png} ({relative}): {error}') from error
        data = {'key':key_data,'dds_sha256':digest(generated)}
        if digest(png)!=key_data['png']:
            raise RuntimeError(f'[PNG ERROR] File changed during conversion: {png}')
        pending = tmp/'metadata.json'
        pending.write_text(json.dumps(data,ensure_ascii=False,indent=2))
        os.replace(generated,output)
        os.replace(pending,metadata)
    return output


def _publications(root):
    try:
        data = json.loads((Path(root)/'workspace/texture-publications.json').read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def dds_state(root, relative, records=None):
    """current / stale / missing / no-png / unknown for one published DDS."""
    root = Path(root)
    rel = Path(relative)
    png = (root/'texture/png'/rel).with_suffix('.png')
    dds = root/'texture/dds'/rel
    if not png.is_file():
        return 'no-png'
    if not dds.is_file():
        return 'missing'
    cached = lookup(root, png, rel)
    if cached is not None:
        return 'current' if readiness.digest(dds)==readiness.digest(cached) else 'stale'
    dds_hash, png_hash = readiness.digest(dds), readiness.digest(png)
    entry = _publications(root).get(rel.as_posix())
    if isinstance(entry, dict) and entry.get('dds_sha256')==dds_hash:
        return 'current' if entry.get('png_sha256')==png_hash else 'stale'
    if records is None:
        records = readiness.load(root)
    record = records.get(rel.as_posix())
    if record is not None and record.dds_sha256==dds_hash and record.png_sha256==png_hash:
        return 'current'
    return 'unknown'


def _check_dds_rel(name):
    rel = Path(name)
    if rel.is_absolute() or '..' in rel.parts or rel.suffix.lower() != '.dds':
        raise ValueError(f'Invalid DDS selection: {name}')
    return rel


def _backup_dds(root, relative, stamp):
    """Копія робочого DDS у workspace/backups/<stamp>/texture/dds/<rel> (без перезапису)."""
    sub = Path('texture/dds')/relative
    bak = Path(root)/'workspace/backups'/stamp/sub
    n = 0
    while bak.exists():
        n += 1
        bak = bak.with_name(f'{sub.stem}_{n}{sub.suffix}')
    bak.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(root)/sub, bak)
    return bak


def publish(root, relatives, *, log=print):
    """Convert (through the cache) and atomically publish DDS files.

    Повертає {'updated', 'unchanged', 'published': {rel: (dds_sha256, png_sha256)},
    'backups': [шляхи]}: ``published`` — саме та пара, що записана в
    workspace/texture-publications.json (DDS, отриманий із цього PNG). Наявний DDS,
    що відрізняється від результату конвертації (напр. DDS від художника), перед
    заміною копіюється в workspace/backups/<YYYY-MM-DD_HH-mm-ss>/texture/dds/<rel>.
    """
    root = Path(root)
    rels = [_check_dds_rel(n) for n in sorted(set(relatives))]
    pngs = [(r, (root/'texture/png'/r).with_suffix('.png')) for r in rels]
    pngs = [(r, p) for r, p in pngs if p.is_file()]
    publication_path = root/'workspace/texture-publications.json'
    publication_path.parent.mkdir(parents=True, exist_ok=True)
    publications = _publications(root)
    updated = unchanged = 0
    published, backups = {}, []
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    for index, (relative, png) in enumerate(pngs, 1):
        log(f'PNG {index}/{len(pngs)}: {relative.as_posix()}')
        cached = convert(root, png, relative)
        target = root/'texture/dds'/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        cached_hash = digest(cached)
        source_hash = digest(png)
        cache_metadata = json.loads(cached.with_suffix('.json').read_text())
        if source_hash != cache_metadata['key']['png'] or cached_hash != cache_metadata['dds_sha256']:
            raise RuntimeError(f'[PNG ERROR] Source or cache changed before publishing: {png}')
        if target.is_file() and digest(target) == cached_hash:
            # Keep the existing mtime so unchanged DDS are not shown as modified.
            unchanged += 1
        else:
            if target.is_file():
                bak = _backup_dds(root, relative, stamp)
                backups.append(str(bak))
                log(f'Резервна копія DDS: {bak}')
            # Replace only after a successful conversion; never truncate a DDS.
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, suffix='.tmp') as f:
                pending = Path(f.name)
            try:
                shutil.copyfile(cached, pending)
                os.replace(pending, target)
                updated += 1
            finally:
                pending.unlink(missing_ok=True)
        publications[relative.as_posix()] = {'png_sha256':source_hash,'dds_sha256':cached_hash}
        published[relative.as_posix()] = (cached_hash, source_hash)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=publication_path.parent, delete=False) as f:
            pending = Path(f.name)
            json.dump(publications, f, ensure_ascii=False, indent=2)
        try:
            os.replace(pending, publication_path)
        finally:
            pending.unlink(missing_ok=True)
    return {'updated': updated, 'unchanged': unchanged, 'published': published, 'backups': backups}


def precompile(root, selected=None):
    """Publish selected repository PNGs, or all PNGs when selected is None."""
    root = Path(root)
    approvals = readiness.load(root)
    png_root = root/'texture/png'
    if selected is None:
        files = sorted(png_root.rglob('*.png'))
    else:
        files = []
        for name in sorted(set(selected)):
            relative = Path(name)
            if relative.is_absolute() or '..' in relative.parts or relative.suffix.lower() != '.png':
                raise ValueError(f'Invalid PNG selection: {name}')
            png = png_root/relative
            if not png.is_file():
                raise FileNotFoundError(png)
            files.append(png)
    todo, skipped = [], 0
    for png in files:
        relative = png.relative_to(png_root).with_suffix('.dds').as_posix()
        # An explicitly game-approved DDS wins over its remaining PNG. Editing
        # either file invalidates that approval and allows normal conversion.
        if readiness.is_ready(root, relative, approvals):
            print(f'[ready DDS] skipping {relative}', flush=True)
            skipped += 1
        else:
            todo.append(relative)
    result = publish(root, todo, log=lambda m: print(m, flush=True))
    print(f'PNG_PRECOMPILE_DONE: {len(files)}; updated={result["updated"]}; unchanged={result["unchanged"]+skipped}',flush=True)
    return len(files)
