"""Повна збірка мода: PNG → DDS (опційно), DT, BMD, DDS, пакування з build/staging."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build.localenv import load_settings  # noqa: E402
from build.paths import BUILD_ROOT, ROOT, STATIC, staging_dir  # noqa: E402
from build.staging import MISSING_STATIC, _check_staging, prepare_staging  # noqa: E402

HELP = '''Джерела: translations/uk/dt_xml, translations/uk/xml та texture/dds і texture/png у репозиторії.
Послідовність: DT-інструмент → DT → BMD → DDS → пакування (з build/staging).
Перед збиранням: 1 — оновити DDS із PNG (звичайна якість), 2 або Enter — пропустити.
Без термінала запит пропускається; --convert-png явно вмикає конвертацію.
--partial: до збірки входять лише DDS зі статусом ready, решта текстур лишається ванільною (текст завжди повний).
При помилці збирання зупиняється; етап і його журнал показуються в повідомленні.
Результат: dist/<час>/Persona3ReloadUA.zip і mod/ із трьома файлами.'''
DIAGNOSTIC_ENV = ('P3R_DIAGNOSTIC_ASSETS_FILE', 'P3R_EXTRA_EXCLUSIONS_FILE',
                  'P3R_EXCLUSIONS_FILE', 'P3R_INCLUDE_DT_TEXT')
REQUIRED = {'posix': ('python3', 'dotnet', 'wine', 'winepath', 'timeout', 'prlimit'), 'nt': ('dotnet',)}
PNG_TITLE = 'PNG → DDS — Оновлення текстур перед збиранням'
TITLES = {'dt-tool': '1/5 — Збирання DT-інструмента', 'dt': '2/5 — Імпорт DT XML',
          'bmd': '3/5 — Імпорт BMD XML', 'dds': '4/5 — Імпорт DDS-текстур', 'pack': '5/5 — Пакування мода'}
ERROR_COUNT = re.compile(r'\b[1-9][0-9]*\s+errors?\b', re.I)
ERROR_PREFIX = re.compile(r'\s*(?:ERROR:|FAIL:|READ FAIL:|PARSE FAIL:|EXPORT FAIL:)')
COMPLETED = 'Completed: THREE mod files in '
EVENT_PREFIX = '@@P3R '
PNG_CODE = ('import sys; from pathlib import Path; root=Path(sys.argv[1]); '
            'sys.path.insert(0,str(root/"dev/tools/dds_l10n")); '
            'from texture_cache import precompile; precompile(root)')


@dataclass
class Stage:
    key: str
    title: str
    argv: List[str]
    env: Dict[str, str] = field(default_factory=dict)


class BuildFailed(Exception):
    def __init__(self, key: str, title: str, message: str, log: Optional[Path] = None, code: int = 1):
        super().__init__(message)
        self.key, self.title, self.message, self.log, self.code = key, title, message, log, code


def plan_stages(root: Path, platform: str, convert_png: bool, staging: Path,
                dds_dir: Optional[Path] = None) -> List[Stage]:
    root, staging = Path(root), Path(staging)
    dds_dir = Path(dds_dir) if dds_dir is not None else root / 'texture/dds'
    dll = root / 'dev/tools/dt/linux/P3RDtTool.dll'
    base = {'P3R_STAGING': str(staging)}
    stages: List[Stage] = []
    if convert_png:
        stages.append(Stage('png-precompile', PNG_TITLE, [sys.executable, '-u', '-c', PNG_CODE, str(root)],
                            dict(base, PYTHONIOENCODING='utf-8')))
    if platform == 'nt':
        out = str(staging / 'P3R/Content/L10N/en')
        py = dict(base, PYTHONIOENCODING='utf-8')
        settings = load_settings(root, os.environ)
        argvs = {
            'dt-tool': ['dotnet', 'build', str(root / 'dev/instruments/P3RDtTool/P3RDtTool.Linux.csproj'),
                        '-c', 'Release', '-o', str(dll.parent), '--ignore-failed-sources', '-p:NuGetAudit=false',
                        '-p:BaseIntermediateOutputPath=' + str(root / 'build/dt-tool/obj') + os.sep],
            'dt': ['dotnet', str(dll), '--batch-import-xml', str(root / 'translations/uk/dt_xml'),
                   str(root / 'dev/tools/dt/source'), out, '--force'],
            'bmd': [str(root / 'dev/tools/bmd/P3RBmdTool.exe'), '--batch-import-xml',
                    str(root / 'translations/uk/xml'), str(root / 'dev/tools/dds_l10n/source'), out, '--force'],
            'dds': [sys.executable, '-u', str(root / 'dev/tools/dds_l10n/repack_dds_all_l10n.py')],
            'pack': [sys.executable, '-u', str(root / 'dev/tools/iostore/pack_linux.py'), str(staging)],
        }
        envs = {'dt-tool': base, 'dt': base, 'bmd': base, 'dds': dict(py, P3R_DDS_INPUT=str(dds_dir)),
                'pack': dict(py, RAYON_NUM_THREADS='1', OMP_NUM_THREADS='1',
                             **{k: settings[k] for k in ('RETOC', 'GAME_PAKS', 'FONT_PAK')})}
    else:
        scripts = root / 'dev/scripts/linux'
        argvs = {
            'dt-tool': ['bash', str(scripts / 'build_dt_tool.sh')],
            'dt': ['bash', str(scripts / 'repack_linux.sh'), 'dt', str(root / 'translations/uk/dt_xml'), '--force'],
            'bmd': ['bash', str(scripts / 'repack_linux.sh'), 'bmd', str(root / 'translations/uk/xml'), '--force'],
            'dds': ['bash', str(scripts / 'repack_dds.sh'), str(dds_dir)],
            'pack': ['bash', str(scripts / 'pack_linux.sh'), str(staging)],
        }
        envs = {k: base for k in argvs}
        envs['dt'] = dict(base, P3R_DT_TOOL_DLL=str(dll))
    stages += [Stage(k, TITLES[k], argvs[k], dict(envs[k])) for k in TITLES]
    return stages


def log_error(text: str) -> Optional[str]:
    for line in text.splitlines():
        if ERROR_COUNT.search(line) or ERROR_PREFIX.match(line):
            return line
    return None


def verify_package(pack_log: str) -> Tuple[Path, Path]:
    dirs = [Path(line[len(COMPLETED):].strip()) for line in pack_log.splitlines() if line.startswith(COMPLETED)]
    if len(dirs) != 1:
        raise RuntimeError('Не знайдено підтвердження успішної збірки в журналі')
    mod = dirs[0]
    files = [p for p in mod.iterdir() if p.is_file()] if mod.is_dir() else []
    if len(files) != 3 or {p.suffix for p in files} != {'.pak', '.ucas', '.utoc'}:
        raise RuntimeError('Папка mod не містить очікуваних трьох файлів')
    archive = mod.parent / 'Persona3ReloadUA.zip'
    try:
        with zipfile.ZipFile(archive) as z:
            names = [n for n in z.namelist() if not n.endswith('/')]
    except (OSError, zipfile.BadZipFile) as error:
        raise RuntimeError(f'Не вдалося прочитати архів {archive}: {error}') from error
    if len(names) != 3 or {Path(n).name for n in names} != {p.name for p in files}:
        raise RuntimeError('Вміст архіву не відповідає трьом файлам мода')
    return mod, archive


def validate_inputs(root: Path, dds_dir: Optional[Path] = None) -> List[str]:
    root = Path(root)
    errors: List[str] = []
    dds_dir = Path(dds_dir) if dds_dir is not None else root / 'texture/dds'
    for folder in (dds_dir, root / 'dev/tools/dt/source', root / 'dev/tools/dds_l10n/source'):
        if not folder.is_dir():
            errors.append(f'Відсутня папка: {folder}')
    for rel in ('translations/uk/dt_xml', 'translations/uk/xml'):
        files = sorted((root / rel).rglob('*.xml')) if (root / rel).is_dir() else []
        if not files:
            errors.append('Немає XML у ' + rel)
        for path in files:
            try:
                ET.parse(path)
            except ET.ParseError as error:
                errors.append(f'Некоректний XML: {path}: {error}')
    if not any(p.is_file() and p.suffix.lower() in ('.dds', '.png')
               for folder in (dds_dir, root / 'texture/png') if folder.is_dir()
               for p in folder.rglob('*')):
        errors.append(f'У {dds_dir} та texture/png немає текстур')
    return errors


def _texture_modules(root: Path):
    folder = str(Path(root) / 'dev/tools/dds_l10n')
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import readiness  # noqa: PLC0415
    import texture_cache  # noqa: PLC0415
    return readiness, texture_cache


def _dds_files(root: Path) -> List[str]:
    base = Path(root) / 'texture/dds'
    if not base.is_dir():
        return []
    return sorted(p.relative_to(base).as_posix() for p in base.rglob('*')
                  if p.is_file() and p.suffix.lower() == '.dds')


def texture_summary(root: Path) -> dict:
    """Підсумок готовності texture/dds/**/*.dds: ready/tested/untested і застарілі DDS."""
    readiness, texture_cache = _texture_modules(root)
    records = readiness.load(root)
    files = _dds_files(root)
    counts = {'ready': 0, 'tested': 0, 'untested': 0}
    stale: List[str] = []
    for rel in files:
        counts[readiness.effective(root, rel, records).status] += 1
        try:
            state = texture_cache.dds_state(root, rel, records)
        except Exception:  # noqa: BLE001 — стан кешу не повинен ламати збірку
            state = 'unknown'
        if state == 'stale':
            stale.append(rel)
    return {'total': len(files), **counts, 'stale': stale}


NO_READY = 'Немає жодної ready-текстури: часткова збірка не має сенсу'


def stage_partial_dds(root: Path, out: Path) -> Tuple[List[str], List[str]]:
    """Копіює лише ready DDS у out (стирається; тільки всередині root/build)."""
    root, out = Path(root), Path(out)
    readiness, _ = _texture_modules(root)
    _check_staging(out, root / 'build')
    records = readiness.load(root)
    included: List[str] = []
    skipped: List[str] = []
    for rel in _dds_files(root):
        (included if readiness.is_ready(root, rel, records) else skipped).append(rel)
    if not included:
        raise BuildFailed('preflight', 'Підготовка', NO_READY)
    if out.exists():
        shutil.rmtree(out)
    for rel in included:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / 'texture/dds' / rel, target)
    return included, skipped


def game_running(platform: str) -> bool:
    try:
        if platform == 'nt':
            r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq P3R.exe', '/NH'],
                               capture_output=True, text=True, errors='replace')
            return 'p3r.exe' in r.stdout.lower()
        return subprocess.run(['pgrep', '-ix', 'p3r.exe'], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


class Runner:
    def __init__(self, json_events: bool):
        self.json_events = json_events
        self.current = 'Підготовка'
        self.current_key = 'preflight'
        self.log_dir: Optional[Path] = None

    def emit(self, **event) -> None:
        if self.json_events:
            print(EVENT_PREFIX + json.dumps(event, ensure_ascii=False), flush=True)

    def make_log_dir(self) -> Path:
        base = BUILD_ROOT / 'logs' / ('full-build-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
        candidate, n = base, 1
        while True:
            try:
                candidate.mkdir(parents=True)
                self.log_dir = candidate
                return candidate
            except FileExistsError:
                n += 1
                candidate = base.with_name(f'{base.name}-{n}')

    def run(self, stage: Stage, index: int, total: int, env: Dict[str, str]) -> Path:
        self.current, self.current_key = stage.title, stage.key
        assert self.log_dir is not None
        log = self.log_dir / (stage.key + '.log')
        print(f'\n=== {stage.title} ===', flush=True)
        self.emit(event='stage', key=stage.key, index=index, total=total, title=stage.title)
        try:
            proc = subprocess.Popen(stage.argv, cwd=ROOT, env=dict(env, **stage.env), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding='utf-8', errors='replace')
        except OSError as error:
            log.write_text(str(error) + '\n', encoding='utf-8')
            raise BuildFailed(stage.key, stage.title, f'Не вдалося запустити: {error}', log)
        try:
            with log.open('w', encoding='utf-8') as out:
                assert proc.stdout is not None
                for line in proc.stdout:
                    out.write(line)
                    out.flush()
                    sys.stdout.write(line)
                    sys.stdout.flush()
            code = proc.wait()
        except BaseException:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise
        if code != 0:
            raise BuildFailed(stage.key, stage.title, f'Команда завершилася з кодом {code}.', log,
                              code if code > 0 else 128 - code)
        bad = log_error(log.read_text(encoding='utf-8', errors='replace'))
        if bad is not None:
            print('Інструмент повідомив про помилку: ' + bad, file=sys.stderr)
            raise BuildFailed(stage.key, stage.title,
                              'Інструмент повідомив про помилки, попри нульовий код завершення.', log)
        self.emit(event='stage-done', key=stage.key)
        return log


def ask_png() -> bool:
    print('\nОновити DDS із PNG перед збиранням?\n'
          '1 — Так, конвертувати всі PNG (звичайна якість BC7; може тривати довго).\n'
          '2 або Enter — Ні, використати готові DDS.', flush=True)
    while True:
        try:
            choice = input('Ваш вибір [2]: ').strip()
        except EOFError:
            return False
        if choice == '1':
            return True
        if choice in ('2', ''):
            return False
        print('Введіть 1 або 2.', flush=True)


class Terminated(Exception):
    """SIGTERM під час збирання."""


def _terminate(signum, frame):
    raise Terminated()


def _utf8_streams() -> None:
    # GUI читає події з каналу; без цього Windows кодує ANSI-сторінкою.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def _fail(runner: 'Runner', error: BuildFailed) -> int:
    print(f'\nПОМИЛКА — {error.title}\n{error.message}', file=sys.stderr)
    if error.log is not None:
        print(f'Журнал: {error.log}', file=sys.stderr)
    print('Наступні етапи не запускалися.', file=sys.stderr, flush=True)
    runner.emit(event='error', key=error.key, message=error.message,
                log=str(error.log) if error.log is not None else None)
    return error.code


def _build(args: argparse.Namespace, runner: 'Runner', platform: str) -> int:
    prep = ('preflight', 'Підготовка')
    if game_running(platform):
        raise BuildFailed(*prep, 'Закрийте Persona 3 Reload перед збиранням.')
    if not args.check_only:
        for command in REQUIRED[platform]:
            if shutil.which(command) is None:
                raise BuildFailed(*prep, f'Не знайдено команду: {command}')
    errors = validate_inputs(ROOT)
    if not STATIC.is_dir():
        errors.append(MISSING_STATIC)
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        raise BuildFailed(*prep, 'Перевірка вхідних файлів не пройшла.')
    try:
        staging = staging_dir(os.environ)
    except ValueError as error:
        raise BuildFailed(*prep, str(error)) from error
    try:
        summary = texture_summary(ROOT)
    except (ValueError, OSError) as error:
        raise BuildFailed(*prep, f'Не вдалося прочитати стан текстур: {error}') from error
    print(f"Текстури: {summary['total']} (ready {summary['ready']}, tested {summary['tested']}, "
          f"untested {summary['untested']})", flush=True)
    if summary['stale'] and not args.partial:
        print(f"Увага: застарів DDS відносно PNG ({len(summary['stale'])}): "
              + ', '.join(summary['stale']), flush=True)
    runner.emit(event='textures', mode='partial' if args.partial else 'full', **summary)
    if args.partial and not summary['ready']:
        raise BuildFailed(*prep, NO_READY)   # і для --check-only; нічого ще не стерто
    if args.check_only:
        print(f'Перевірку пройдено: XML, текстури, mod/static. Staging: {staging}')
        return 0
    convert = args.convert_png
    if args.partial:
        print('Часткова збірка: PNG → DDS не виконується, до пакета входять лише ready-текстури.')
    else:
        if not (args.convert_png or args.skip_png) and sys.stdin is not None and sys.stdin.isatty():
            convert = ask_png()
        if not convert:
            print('PNG → DDS пропущено: повний білд використовує готові DDS перед PNG.')
    dds_dir = None
    included: List[str] = []
    skipped: List[str] = []
    if args.partial:
        dds_dir = ROOT / 'build/partial-dds'
        try:
            included, skipped = stage_partial_dds(ROOT, dds_dir)
        except (ValueError, OSError) as error:
            raise BuildFailed(*prep, f'Не вдалося підготувати часткові DDS: {error}') from error
    log_dir = runner.make_log_dir()
    try:
        count = prepare_staging(staging, STATIC, BUILD_ROOT)
    except (ValueError, OSError) as error:
        raise BuildFailed(*prep, f'Не вдалося підготувати staging: {error}') from error
    (staging / 'P3R/Content/L10N/en').mkdir(parents=True, exist_ok=True)
    print(f'Staging: {staging} ({count} статичних файлів)', flush=True)
    stages = plan_stages(ROOT, platform, convert, staging, dds_dir)
    env = dict(os.environ)
    log = None
    for index, stage in enumerate(stages, 1):
        log = runner.run(stage, index, len(stages), env)
    assert log is not None
    try:
        mod_dir, archive = verify_package(log.read_text(encoding='utf-8', errors='replace'))
    except (RuntimeError, OSError) as error:
        raise BuildFailed('pack', 'Фінальна перевірка комплекту', str(error), log) from error
    if args.partial:
        reports = mod_dir.parent / 'reports'
        reports.mkdir(parents=True, exist_ok=True)
        (reports / 'partial-textures.json').write_text(
            json.dumps({'included': sorted(included), 'skipped': sorted(skipped)},
                       ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'Включено ready-текстур: {len(included)}, пропущено: {len(skipped)}', flush=True)
    print(f'\nГОТОВО: {archive}\nФайли мода: {mod_dir}\nЖурнали всіх етапів: {log_dir}', flush=True)
    runner.emit(event='done', mod_dir=str(mod_dir), archive=str(archive))
    return 0


def main(argv: List[str]) -> int:
    _utf8_streams()
    parser = argparse.ArgumentParser(prog='build_mod.py', description=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    png = parser.add_mutually_exclusive_group()
    png.add_argument('--convert-png', action='store_true', help='оновити DDS із PNG перед збиранням')
    png.add_argument('--skip-png', action='store_true', help='використати готові DDS')
    parser.add_argument('--partial', action='store_true',
                        help='лише ready-текстури (решта лишається ванільною); несумісно з --convert-png')
    parser.add_argument('--check-only', action='store_true', help='лише перевірити вхідні файли')
    parser.add_argument('--json-events', action='store_true', help='рядки @@P3R {...} для GUI')
    args = parser.parse_args(argv)
    if args.partial and args.convert_png:
        parser.error('argument --partial: not allowed with argument --convert-png')
    platform = 'nt' if os.name == 'nt' else 'posix'
    runner = Runner(args.json_events)
    try:
        if platform == 'posix':
            signal.signal(signal.SIGTERM, _terminate)
        for name in DIAGNOSTIC_ENV:
            os.environ.pop(name, None)
        return _build(args, runner, platform)
    except BuildFailed as error:
        return _fail(runner, error)
    except (KeyboardInterrupt, Terminated) as error:
        code, verb = (143, 'припинено') if isinstance(error, Terminated) else (130, 'перервано')
        logs = f' Журнали: {runner.log_dir}' if runner.log_dir is not None else ''
        print(f'\nЗбирання {verb}. Етап: {runner.current}.{logs}', file=sys.stderr, flush=True)
        runner.emit(event='error', key=runner.current_key, message=f'Збирання {verb}',
                    log=str(runner.log_dir) if runner.log_dir is not None else None)
        return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
