"""Порівняння двох збірок за каталогами dist/<час>/reports."""
from __future__ import annotations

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


def compare(old: Path, new: Path) -> List[str]:
    def repl(d):
        return {(r['input_path'], r['sha256']) for r in _load(d, 'replacements.json')}
    messages = _diff('replacements (input_path, sha256)', repl(old), repl(new))
    for name in ('unchanged-assets.json', 'excluded-assets.json'):
        messages += _diff(name, {_key(x) for x in _load(old, name)}, {_key(x) for x in _load(new, name)})
    return messages


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print('Використання: compare_builds.py <old-reports> <new-reports>', file=sys.stderr)
        return 2
    messages = compare(Path(argv[0]), Path(argv[1]))
    for m in messages:
        print(m)
    if not messages:
        print('Збірки ідентичні.')
    return 1 if messages else 0


if __name__ == '__main__':
    sys.exit(main())
