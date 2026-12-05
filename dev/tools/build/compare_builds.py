"""Порівняння двох збірок за каталогами dist/<час>/reports."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import List, Optional, Set


def _load(directory: Path, name: str):
    return json.loads((Path(directory) / name).read_text(encoding='utf-8'))


def _key(item) -> str:
    return item if isinstance(item, str) else json.dumps(item, sort_keys=True, ensure_ascii=False)


def _diff(label: str, old: Set, new: Set) -> List[str]:
    out = [f'{label}: лише в старій збірці: {x}' for x in sorted(old - new, key=str)]
    out += [f'{label}: лише в новій збірці: {x}' for x in sorted(new - old, key=str)]
    return out


def _load_optional(directory: Path, name: str):
    path = Path(directory) / name
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []


def read_expected_dropped(csv_path: Path) -> Set[str]:
    """Шляхи (у формі pack_linux) ресурсів з вердиктом identical у vanilla-check.csv."""
    with Path(csv_path).open(encoding='utf-8', newline='') as fh:
        return {'P3R/Content/' + r['path'] for r in csv.DictReader(fh) if r.get('verdict') == 'identical'}


def compare(old: Path, new: Path, expected_dropped: Optional[Set[str]] = None,
            filtered: Optional[List[str]] = None) -> List[str]:
    def repl(d):
        return {(r['input_path'], r['sha256']) for r in _load(d, 'replacements.json')}

    def additional(d):
        return {(r['path'], r['sha256']) for r in _load_optional(d, 'additional-assets.json')}
    messages = _diff('replacements (input_path, sha256)', repl(old), repl(new))
    messages += _diff('additional-assets (path, sha256)', additional(old), additional(new))
    dropped = expected_dropped or set()
    for name in ('unchanged-assets.json', 'excluded-assets.json'):
        o = {_key(x) for x in _load(old, name)}
        n = {_key(x) for x in _load(new, name)}
        skip = {x for x in o - n if x in dropped}
        if filtered is not None:
            filtered.extend(sorted(skip))
        messages += _diff(name, o - skip, n)
    return messages


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('old')
    ap.add_argument('new')
    ap.add_argument('--expected-dropped', help='vanilla-check.csv: identical-ресурси, яких немає в новій збірці за задумом')
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    for label, d in (('старої', args.old), ('нової', args.new)):
        if not d or not (Path(d) / 'replacements.json').is_file():
            print(f'Каталог звітів {label} збірки не існує або не містить replacements.json: "{d}"',
                  file=sys.stderr)
            raise SystemExit(2)
    dropped = read_expected_dropped(Path(args.expected_dropped)) if args.expected_dropped else None
    filtered: List[str] = []
    messages = compare(Path(args.old), Path(args.new), dropped, filtered)
    if args.expected_dropped:
        print(f'Відфільтровано очікуваних відсутніх identical-ресурсів: {len(filtered)}')
    for m in messages:
        print(m)
    if not messages:
        print('Збірки ідентичні.')
    return 1 if messages else 0


if __name__ == '__main__':
    sys.exit(main())
