#!/usr/bin/env bash
# Тонка обгортка: уся логіка повної збірки в dev/tools/build/build_mod.py (--help проксується).
set -Eeuo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
exec python3 "$root/dev/tools/build/build_mod.py" "$@"
