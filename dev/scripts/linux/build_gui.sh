#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
if ! python3 -c "import PySide6, PIL" >/dev/null 2>&1; then
    echo "Потрібні PySide6 і Pillow: python3 -m pip install -r dev/gui/requirements.txt" >&2
    exit 1
fi
exec python3 "$root/dev/gui/app.py"
