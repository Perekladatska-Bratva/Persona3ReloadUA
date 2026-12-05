"""Аудит cooked-ресурсів: інвентаризація, перевірка відносно гри, наповнення mod/static."""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple, Union

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CATEGORIES = ('gen-bmd', 'gen-dt', 'gen-dds', 'gen-pack', 'vanilla-template',
              'font-duplicate', 'unknown')
PACK_SIMPLE = 'L10N/en/Xrd777/UI/Message/Layout/DT_UILayout_MsgProcWindowSIMPLE.uasset'
SAVE_LOCALIZE = ('Xrd777/UI/Tables/SaveDataLocalize/', 'Astrea/UI/Tables/SaveDataLocalize/')
EN_PREFIX = 'L10N/en/'


@dataclass(frozen=True)
class AssetRow:
    path: str      # відносно <source>/P3R/Content
    culture: str   # 'base' або назва культури
    category: str
    size: int


def _culture(path: str) -> str:
    parts = path.split('/')
    if len(parts) > 2 and parts[0] == 'L10N':
        return parts[1]
    return 'base'


def _rels(directory: Path, suffixes: Tuple[str, ...]) -> set:
    out = set()
    if directory.is_dir():
        for p in directory.rglob('*'):
            if p.is_file() and p.suffix in suffixes:
                out.add(p.relative_to(directory).with_suffix('').as_posix())
    return out


def _same(a: Path, b: Path) -> bool:
    return b.is_file() and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()


def classify(root: Path, source: Path) -> List[AssetRow]:
    root, source = Path(root), Path(source)
    content = source / 'P3R' / 'Content'
    bmd = _rels(root / 'translations/uk/xml', ('.xml',))
    dt = set()
    dt_root = root / 'translations/uk/dt_xml'
    if dt_root.is_dir():
        for cat in dt_root.iterdir():
            if cat.is_dir():
                dt |= _rels(cat, ('.xml',))
    dds_tpl = root / 'dev/tools/dds_l10n/source'
    dds = {rel for rel in _rels(root / 'texture/dds', ('.dds',)) | _rels(root / 'texture/png', ('.png',))
           if (dds_tpl / (rel + '.uasset')).is_file()}
    templates = [dds_tpl, root / 'dev/tools/dt/source', root / 'dev/tools/dt/save-localize-source']
    font_ref = root / 'dev/tools/iostore/font-reference/P3R/Content'
    rows: List[AssetRow] = []
    for f in sorted(p for p in content.rglob('*') if p.is_file()):
        path = f.relative_to(content).as_posix()
        culture = _culture(path)
        is_en = path.startswith(EN_PREFIX)
        tail = path[len(EN_PREFIX):] if is_en else path
        stem = str(Path(tail).with_suffix('').as_posix())
        category = 'unknown'
        if path == PACK_SIMPLE or (culture in ('base', 'en') and tail.startswith(SAVE_LOCALIZE)):
            category = 'gen-pack'
        elif is_en and f.suffix == '.uasset' and stem in bmd:
            category = 'gen-bmd'
        elif is_en and f.suffix == '.uasset' and stem in dt:
            category = 'gen-dt'
        elif culture in ('base', 'en') and f.suffix in ('.uasset', '.ubulk') and stem in dds:
            category = 'gen-dds'
        elif culture in ('base', 'en') and any(_same(f, t / tail) for t in templates):
            category = 'vanilla-template'
        elif _same(f, font_ref / path):
            category = 'font-duplicate'
        rows.append(AssetRow(path, culture, category, f.stat().st_size))
    return rows


def parse_retoc_listing(text: str) -> Dict[str, str]:
    hashes: Dict[str, str] = {}
    for line in text.splitlines():
        fields = line.split(maxsplit=4)
        if len(fields) != 5:
            continue
        hashes[fields[4].removeprefix('../../../').casefold()] = fields[2][:40]
    return hashes


_SEVERITY = {'identical': 0, 'modified': 1, 'missing-in-game': 2}


def aggregate_listings(listings: Dict[str, str]) -> Dict[str, List[str]]:
    """{ім'я toc: текст listing} -> {ключ: [sha1 у кожному контейнері, що містить ресурс]}.

    Порожній розбір listing (зміна формату або помилка з кодом 0) - помилка.
    """
    merged: Dict[str, List[str]] = {}
    for name, text in listings.items():
        parsed = parse_retoc_listing(text)
        if not parsed:
            raise ValueError(f'Listing {name} не містить жодного запису (формат retoc змінився?)')
        for key, sha in parsed.items():
            merged.setdefault(key, []).append(sha)
    return merged


def compare_with_game(source: Path, rows: Iterable[AssetRow],
                      game_hashes: Dict[str, Union[str, List[str]]]) -> List[Tuple[str, str]]:
    """Вердикти для не-gen рядків.

    identical лише якщо хеш збігається в КОЖНОМУ контейнері, що містить ресурс
    (як у pack_linux). Файли з однаковим stem (.uasset/.ubulk/...) діляться
    найгіршим вердиктом, щоб копіюватися разом.
    """
    content = Path(source) / 'P3R' / 'Content'
    verdicts: List[Tuple[str, str]] = []
    for row in rows:
        if row.category.startswith('gen-'):
            continue
        game = game_hashes.get(('p3r/content/' + row.path).casefold())
        if isinstance(game, str):
            game = [game]
        if not game:
            verdict = 'missing-in-game'
        else:
            sha = hashlib.sha1((content / row.path).read_bytes()).hexdigest()
            verdict = 'identical' if all(sha == g for g in game) else 'modified'
        verdicts.append((row.path, verdict))
    worst: Dict[str, str] = {}
    for path, v in verdicts:
        k = str(Path(path).with_suffix(''))
        if _SEVERITY[v] > _SEVERITY.get(worst.get(k, 'identical'), 0):
            worst[k] = v
    return [(p, worst.get(str(Path(p).with_suffix('')), v)) for p, v in verdicts]


COMPOSITE_FONT = 'Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset'


def populate_static(source: Path, verdicts: Iterable[Tuple[str, str]], static: Path,
                    categories: Optional[Dict[str, str]] = None) -> List[str]:
    """Копіює modified/missing-in-game у static.

    Рядки категорії font-duplicate пропускаються (.ufont надходять з FONT_PAK,
    див. spec 6.3.1). CompositeFont .uasset копіюється завжди.
    """
    content = Path(source) / 'P3R' / 'Content'
    target_root = Path(static) / 'P3R' / 'Content'
    categories = categories or {}
    todo = [p for p, v in verdicts
            if v in ('modified', 'missing-in-game') and categories.get(p) != 'font-duplicate']
    if COMPOSITE_FONT not in todo and (content / COMPOSITE_FONT).is_file():
        todo.append(COMPOSITE_FONT)
    for p in todo:  # спочатку перевірка, щоб не копіювати частково
        dst = target_root / p
        if dst.exists() and dst.read_bytes() != (content / p).read_bytes():
            raise FileExistsError(f'У static уже інший файл: {dst}')
    for p in todo:
        dst = target_root / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(content / p, dst)
    return todo


def write_csv(rows: Iterable[AssetRow], out: Path, verdicts: Optional[Dict[str, str]] = None) -> None:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    header = ['path', 'culture', 'category', 'size'] + (['verdict'] if verdicts is not None else [])
    with out.open('w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh, lineterminator='\n')
        w.writerow(header)
        for r in rows:
            line = [r.path, r.culture, r.category, r.size]
            if verdicts is not None:
                line.append(verdicts.get(r.path, ''))
            w.writerow(line)


def _read_csv(path: Path) -> List[dict]:
    with Path(path).open(encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh))


def _game_hashes(root: Path, settings: Dict[str, str]) -> Dict[str, List[str]]:
    retoc = settings.get('RETOC', '')
    if not retoc or not Path(retoc).is_file():
        raise SystemExit(f'RETOC не задано або файл не існує: "{retoc}". '
                         'Вкажіть шлях до retoc у config.local.env (RETOC=...).')
    game_paks = settings.get('GAME_PAKS', '')
    if not game_paks or not Path(game_paks).is_dir():
        raise SystemExit(f'GAME_PAKS не задано або це не каталог: "{game_paks}". '
                         'Вкажіть каталог Paks гри у config.local.env (GAME_PAKS=...).')
    sys.path.insert(0, str(root / 'dev/tools/iostore'))
    from pack_linux import KEY  # noqa: E402
    from platform_process import run  # noqa: E402
    budget = int(settings.get('P3R_PACK_MEMORY_MB') or 1536) * 1024 * 1024
    seconds = int(settings.get('P3R_PACK_TIMEOUT') or 900)
    logs = root / 'workspace/audit'
    logs.mkdir(parents=True, exist_ok=True)
    tocs = sorted(Path(settings['GAME_PAKS']).glob('pakchunk*.utoc'))
    if not tocs:
        raise SystemExit(f'Немає pakchunk*.utoc у GAME_PAKS: {settings["GAME_PAKS"]}')
    listings: Dict[str, str] = {}
    for toc in tocs:
        log_path = logs / f'retoc-list-{toc.stem}.log'
        args = ['--aes-key', KEY, 'list', '--hash', '--path', str(toc)]
        with log_path.open('wb') as log:
            r = run(settings['RETOC'], args, budget, seconds, log)
        if r.returncode:
            raise SystemExit(f'retoc list не вдався ({r.returncode}) для {toc.name}; журнал: {log_path}')
        listings[toc.name] = log_path.read_text(errors='replace')
    try:
        return aggregate_listings(listings)
    except ValueError as e:
        raise SystemExit(str(e))


def main(argv: Optional[List[str]] = None) -> int:
    from build.paths import ROOT, STATIC
    from build.localenv import load_settings
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('inventory', help='класифікувати cooked-ресурси')
    a.add_argument('--source', required=True, help='cooked asset directory (містить P3R/Content)')
    a.add_argument('--out', required=True)
    b = sub.add_parser('vanilla', help='порівняти не-gen ресурси з пакетами гри')
    b.add_argument('--source', required=True, help='cooked asset directory (містить P3R/Content)')
    b.add_argument('--out', required=True)
    c = sub.add_parser('populate-static', help='скопіювати modified/missing у mod/static')
    c.add_argument('--source', required=True, help='cooked asset directory (містить P3R/Content)')
    c.add_argument('--report', required=True)
    args = ap.parse_args(argv)
    source = Path(args.source).resolve()
    if args.cmd == 'inventory':
        rows = classify(ROOT, source)
        write_csv(rows, Path(args.out))
        counts = {c: 0 for c in CATEGORIES}
        for r in rows:
            counts[r.category] += 1
        print(', '.join(f'{k} {v}' for k, v in counts.items()), f'(усього {len(rows)})')
    elif args.cmd == 'vanilla':
        rows = classify(ROOT, source)
        verdicts = compare_with_game(source, rows, _game_hashes(ROOT, load_settings(ROOT, os.environ)))
        write_csv([r for r in rows if not r.category.startswith('gen-')], Path(args.out), dict(verdicts))
        summary: Dict[str, int] = {}
        for _, v in verdicts:
            summary[v] = summary.get(v, 0) + 1
        print(', '.join(f'{k} {v}' for k, v in sorted(summary.items())))
    else:
        report = _read_csv(Path(args.report))
        verdicts = [(r['path'], r['verdict']) for r in report]
        categories = {r['path']: r.get('category', '') for r in report}
        copied = populate_static(source, verdicts, STATIC, categories)
        print(f'Скопійовано у {STATIC}: {len(copied)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
