#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
staging=${P3R_STAGING:-"$root/build/staging"}
mode=${1:-bmd}
if [[ "$mode" != bmd && "$mode" != dt ]]; then
  echo 'Usage: ./dev/scripts/linux/repack_linux.sh bmd|dt [XML-directory] [--force]' >&2
  exit 2
fi
if pgrep -ix 'p3r.exe' >/dev/null; then
  echo 'Close Persona 3 Reload before building.' >&2
  exit 1
fi
if [[ "$mode" == bmd ]]; then
  tool="$root/dev/tools/bmd/P3RBmdTool.exe"
  source_dir="$root/dev/tools/dds_l10n/source"
  input_dir=${2:-"$root/translations/uk/xml"}
else
  tool="$root/dev/tools/dt/P3RDtTool.exe"
  source_dir="$root/dev/tools/dt/source"
  input_dir=${2:-"$root/translations/uk/dt_xml"}
fi
[[ -d "$input_dir" && -d "$source_dir" && -f "$tool" ]] || { echo 'Missing XML directory, source templates or compiler.' >&2; exit 1; }
native_dt=${P3R_DT_TOOL_DLL:-"$root/dev/tools/dt/linux/P3RDtTool.dll"}
if [[ "$mode" == dt && -f "$native_dt" ]]; then
  command -v dotnet >/dev/null || { echo '.NET 8 runtime is required for the native DT tool.' >&2; exit 1; }
  out="$staging/P3R/Content/L10N/en"
  mkdir -p "$out" "$root/build/logs"
  args=()
  if [[ ${3:-} == --force ]]; then args+=(--force); elif [[ -n ${3:-} ]]; then echo 'Unknown option' >&2; exit 2; fi
  DOTNET_GCHeapHardLimit=0x10000000 timeout --kill-after=5s 600s \
    dotnet "$native_dt" --batch-import-xml "$input_dir" "$source_dir" "$out" "${args[@]}" \
    2>&1 | tee "$root/build/logs/$mode-native-$(date +%Y%m%d-%H%M%S).log"
  exit 0
fi
command -v wine >/dev/null || { echo 'Wine is required.' >&2; exit 1; }
command -v winepath >/dev/null || { echo 'winepath is required.' >&2; exit 1; }
# Keep the compiler environment and logs inside this project.
export WINEPREFIX=${P3R_BUILD_WINEPREFIX:-"$root/.cache/wine-build-prefix"}
export WINEDEBUG=-all
out="$staging/P3R/Content/L10N/en"
mkdir -p "$out" "$root/build/logs"
[[ "$WINEPREFIX" == /* ]] || { echo 'P3R_BUILD_WINEPREFIX must be an absolute path.' >&2; exit 1; }
# Fresh clones do not contain the ignored .cache directory or a Wine prefix.
mkdir -p "$WINEPREFIX"
if [[ ! -f "$WINEPREFIX/system.reg" ]]; then
  command -v wineboot >/dev/null || { echo 'wineboot is required to initialize the build prefix.' >&2; exit 1; }
  echo "Initializing Wine build prefix: $WINEPREFIX"
  timeout --kill-after=10s 180s wineboot -u \
    2>&1 | tee "$root/build/logs/wine-init-$(date +%Y%m%d-%H%M%S).log"
  [[ -f "$WINEPREFIX/system.reg" ]] || { echo 'Wine prefix initialization failed (system.reg is missing).' >&2; exit 1; }
fi
args=()
if [[ ${3:-} == --force ]]; then args+=(--force); elif [[ -n ${3:-} ]]; then echo 'Unknown option' >&2; exit 2; fi
# Address-space limits cannot safely be used with Wine's large virtual reservations.
# Stop each build after ten minutes instead; start with a small XML subset.
input_win=$(winepath -w "$input_dir")
source_win=$(winepath -w "$source_dir")
out_win=$(winepath -w "$out")
timeout --kill-after=10s 600s wine "$tool" --batch-import-xml \
  "$input_win" "$source_win" "$out_win" "${args[@]}" 2>&1 | tee "$root/build/logs/$mode-$(date +%Y%m%d-%H%M%S).log"
