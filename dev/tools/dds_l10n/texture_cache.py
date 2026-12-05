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
import importlib.metadata
sys.path.insert(0, str(Path(__file__).resolve().parent))


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def convert(root, png, relative, *, allow_resize=False):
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
                'png':digest(png),'dependencies':[[str(p.relative_to(root)),digest(p)] for p in deps]}
    key = hashlib.sha256(json.dumps(key_data,sort_keys=True).encode()).hexdigest()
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


def precompile(root, selected=None):
    """Publish selected repository PNGs, or all PNGs when selected is None."""
    root = Path(root)
    from readiness import is_ready, load as load_readiness
    approvals = load_readiness(root)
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
    publication_path = root/'workspace/texture-publications.json'
    publication_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        publications = json.loads(publication_path.read_text())
        if not isinstance(publications, dict):
            publications = {}
    except (OSError, ValueError):
        publications = {}
    updated = reused = 0
    for index, png in enumerate(files,1):
        relative = png.relative_to(png_root).with_suffix('.dds')
        print(f'PNG {index}/{len(files)}: {relative}',flush=True)
        # An explicitly game-approved DDS wins over its remaining PNG. Editing
        # either file invalidates that approval and allows normal conversion.
        if is_ready(root, relative.as_posix(), approvals):
            print(f'[ready DDS] skipping {relative}', flush=True)
            reused += 1
            continue
        cached = convert(root,png,relative)
        target = root/'texture/dds'/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        cached_hash = digest(cached)
        source_hash = digest(png)
        cache_metadata = json.loads(cached.with_suffix('.json').read_text())
        if source_hash != cache_metadata['key']['png'] or cached_hash != cache_metadata['dds_sha256']:
            raise RuntimeError(f'[PNG ERROR] Source or cache changed before publishing: {png}')
        if target.is_file() and digest(target) == cached_hash:
            # Keep the existing mtime; otherwise the GUI would show a false
            # "recently changed" DDS after every click on "all PNG".
            reused += 1
        else:
            # Replace only after a successful conversion; never truncate a DDS.
            with tempfile.NamedTemporaryFile(dir=target.parent,delete=False,suffix='.tmp') as f:
                pending = Path(f.name)
            try:
                shutil.copyfile(cached,pending)
                os.replace(pending,target)
                updated += 1
            finally:
                pending.unlink(missing_ok=True)
        publications[relative.as_posix()] = {'png_sha256':source_hash,'dds_sha256':cached_hash}
        # Store provenance only after the DDS exists, and replace the JSON
        # atomically so interrupted builds cannot leave a partial record.
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=publication_path.parent,delete=False) as f:
            pending = Path(f.name)
            json.dump(publications,f,ensure_ascii=False,indent=2)
        try:
            os.replace(pending,publication_path)
        finally:
            pending.unlink(missing_ok=True)
    print(f'PNG_PRECOMPILE_DONE: {len(files)}; updated={updated}; unchanged={reused}',flush=True)
    return len(files)
