"""Оркестратор повної збірки: етапи-заглушки, без dotnet/wine/гри."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev' / 'tools'))
sys.path.insert(0, str(ROOT / 'dev' / 'tools' / 'dds_l10n'))
from build.build_mod import (BuildFailed, log_error, plan_stages, stage_partial_dds,  # noqa: E402
                             texture_summary, validate_inputs, verify_package)
import readiness  # noqa: E402

DIAG = 'if [[ -n "${P3R_DIAGNOSTIC_ASSETS_FILE:-}" ]]; then echo leaked >> "$root/order"; exit 9; fi\n'


def make_fixture(folder, failure=None, game_running=False, with_wine=True, slow_dds=False):
    root = Path(folder) / 'project with spaces' / 'Проєкт'
    build_pkg = root / 'dev/tools/build'
    build_pkg.mkdir(parents=True)
    for f in (ROOT / 'dev/tools/build').glob('*.py'):
        shutil.copyfile(f, build_pkg / f.name)
    scripts = root / 'dev/scripts/linux'
    scripts.mkdir(parents=True)
    for p in ('translations/uk/xml', 'translations/uk/dt_xml', 'texture/dds',
              'dev/tools/dt/source', 'dev/tools/dds_l10n/source', 'mod/static/P3R/Content'):
        (root / p).mkdir(parents=True)
    for p in ('translations/uk/xml/a.xml', 'translations/uk/dt_xml/a.xml'):
        (root / p).write_text('<root/>')
    (root / 'texture/dds/a.dds').write_bytes(b'DDS ')
    (root / 'mod/static/P3R/Content/x.uasset').write_bytes(b'u')
    stale = root / 'build/staging/stale.txt'
    stale.parent.mkdir(parents=True)
    stale.write_text('old')
    # справжні readiness/texture_cache (оркестратор імпортує їх із кореня); лише precompile — заглушка
    for name in ('readiness.py', 'texture_cache.py'):
        shutil.copyfile(ROOT / 'dev/tools/dds_l10n' / name, root / 'dev/tools/dds_l10n' / name)
    with (root / 'dev/tools/dds_l10n/texture_cache.py').open('a', encoding='utf-8') as f:
        f.write("\n\ndef precompile(root, selected=None):\n"
                " with (Path(root)/'order').open('a') as f: f.write('png\\n')\n"
                + (" raise RuntimeError('conversion failed')\n" if failure == 'png' else ''))
    bin_dir = root / 'test-bin'
    bin_dir.mkdir()
    for command in ('dotnet', 'wine', 'winepath', 'timeout', 'prlimit'):
        if command == 'wine' and not with_wine:
            continue
        p = bin_dir / command
        p.write_text('#!/bin/sh\nexit 0\n')
        p.chmod(0o755)
    p = bin_dir / 'pgrep'
    p.write_text('#!/bin/sh\nexit %d\n' % (0 if game_running else 1))
    p.chmod(0o755)

    def stub(name, body):
        # без біта виконання: оркестратор запускає через bash
        (scripts / name).write_text('#!/usr/bin/env bash\nset -eu\n'
                                    'root=$(cd "$(dirname "$0")/../../.." && pwd)\n' + DIAG + body + '\n')
    stub('build_dt_tool.sh', 'echo tool >> "$root/order"')
    stub('repack_linux.sh', 'echo "$1" >> "$root/order"\n'
         'if [[ "$1" == dt && "$P3R_DT_TOOL_DLL" != "$root/dev/tools/dt/linux/P3RDtTool.dll" ]]; then exit 5; fi\n' +
         ('if [[ "$1" == dt ]]; then echo "Done: 3 errors"; exit 0; fi' if failure == 'summary' else
          'if [[ "$1" == bmd ]]; then exit 17; fi' if failure == 'exit' else 'true'))
    stub('repack_dds.sh', 'echo dds >> "$root/order"\n'
         '(cd "$1" && find . -type f | sort) > "$root/dds-input-list"\n' + ('sleep 30' if slow_dds else 'true'))
    stub('pack_linux.sh', '''echo pack >> "$root/order"
[[ "$1" == "$P3R_STAGING" ]] || exit 6
(cd "$P3R_STAGING" && find . -type f | sort) > "$root/staging-list"
mkdir -p "$root/dist/test/mod"
python3 - "$root" <<'EOF'
from pathlib import Path
import zipfile,sys
p=Path(sys.argv[1])/'dist/test'
with zipfile.ZipFile(p/'Persona3ReloadUA.zip','w') as z:
 for suffix in ('pak','ucas','utoc'):
  f=p/'mod'/('mod.'+suffix);f.write_bytes(b'test');z.write(f,f.name)
EOF
echo "Completed: THREE mod files in $root/dist/test/mod"''')
    return root, bin_dir


def fixture_env(bin_dir, minimal_path=False):
    path = str(bin_dir) if minimal_path else str(bin_dir) + os.pathsep + os.environ['PATH']
    env = dict(os.environ, PATH=path, P3R_DIAGNOSTIC_ASSETS_FILE='must-be-unset')
    env.pop('P3R_STAGING', None)
    return env


def run_fixture(folder, failure=None, flags=('--skip-png',), choice=None, **kw):
    minimal = kw.pop('minimal_path', False)
    root, bin_dir = make_fixture(folder, failure, **kw)
    env = fixture_env(bin_dir, minimal)
    master = slave = None
    try:
        if choice is not None:
            import pty
            master, slave = pty.openpty()
            os.write(master, (choice + '\n').encode())
        r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), *flags],
                           env=env, stdin=slave if slave is not None else subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30, cwd='/tmp')
    finally:
        if master is not None:
            os.close(master)
        if slave is not None:
            os.close(slave)
    return root, r


def order(root):
    p = root / 'order'
    return p.read_text().splitlines() if p.exists() else []


class Orchestrator(unittest.TestCase):
    def test_success_order_and_staging(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root), ['tool', 'dt', 'bmd', 'dds', 'pack'])
            self.assertIn('ГОТОВО:', r.stdout)
            listing = (root / 'staging-list').read_text().splitlines()
            self.assertIn('./P3R/Content/x.uasset', listing)
            self.assertNotIn('./stale.txt', listing)
            logs = list((root / 'build/logs').glob('full-build-*/pack.log'))
            self.assertEqual(len(logs), 1)

    def test_nonzero_exit_stops_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, 'exit')
            self.assertEqual(r.returncode, 17)
            self.assertEqual(order(root), ['tool', 'dt', 'bmd'])
            self.assertIn('ПОМИЛКА — 3/5', r.stderr)
            self.assertIn('bmd.log', r.stderr)

    def test_zero_exit_with_error_summary_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, 'summary')
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(order(root), ['tool', 'dt'])
            self.assertIn('2/5 — Імпорт DT XML', r.stderr)
            self.assertIn('Журнал:', r.stderr)

    def test_convert_png_runs_first(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=['--convert-png'])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root), ['png', 'tool', 'dt', 'bmd', 'dds', 'pack'])

    def test_png_conversion_failure_stops_before_dt(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, 'png', flags=['--convert-png'])
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(order(root), ['png'])
            self.assertIn('png-precompile.log', r.stderr)

    def test_terminal_choice_one_converts(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=[], choice='1')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root), ['png', 'tool', 'dt', 'bmd', 'dds', 'pack'])

    def test_terminal_enter_skips_conversion(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=[], choice='')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root), ['tool', 'dt', 'bmd', 'dds', 'pack'])

    def test_no_tty_skips_conversion(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=[])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root)[0], 'tool')

    def test_game_running_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, game_running=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(order(root), [])
            self.assertIn('Закрийте Persona 3 Reload', r.stderr)

    def test_diagnostic_env_is_unset(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn('leaked', order(root))

    def test_missing_command_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, with_wine=False, minimal_path=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('Не знайдено команду: ', r.stderr)
            self.assertEqual(order(root), [])

    def test_check_only_needs_no_tools_and_touches_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d, with_wine=False)
            shutil.rmtree(root / 'build')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--check-only'],
                               env=fixture_env(bin_dir, minimal_path=True), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse((root / 'build').exists())
            self.assertEqual(order(root), [])

    def test_check_only_reports_invalid_xml(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            (root / 'translations/uk/xml/a.xml').write_text('<root>')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--check-only'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('Некоректний XML', r.stderr)

    def test_missing_static_stops_before_stages(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            shutil.rmtree(root / 'mod/static')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--skip-png'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('mod/static', r.stderr)
            self.assertEqual(order(root), [])

    def test_json_events(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=['--skip-png', '--json-events'])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            events = [json.loads(line[len('@@P3R '):]) for line in r.stdout.splitlines()
                      if line.startswith('@@P3R ')]
            self.assertIn('@@P3R {"event": "stage"', r.stdout)
            stages = [e for e in events if e['event'] == 'stage']
            self.assertEqual([e['key'] for e in stages], ['dt-tool', 'dt', 'bmd', 'dds', 'pack'])
            self.assertEqual(stages[0]['index'], 1)
            self.assertEqual(stages[0]['total'], 5)
            self.assertEqual(stages[0]['title'], '1/5 — Збирання DT-інструмента')
            self.assertEqual(len([e for e in events if e['event'] == 'stage-done']), 5)
            self.assertEqual(events[-1]['event'], 'done')
            self.assertTrue(events[-1]['archive'].endswith('Persona3ReloadUA.zip'))
            self.assertTrue(events[-1]['mod_dir'].endswith('mod'))

    def test_json_error_event(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, 'exit', flags=['--skip-png', '--json-events'])
            events = [json.loads(line[len('@@P3R '):]) for line in r.stdout.splitlines()
                      if line.startswith('@@P3R ')]
            self.assertEqual(events[-1]['event'], 'error')
            self.assertEqual(events[-1]['key'], 'bmd')
            self.assertTrue(events[-1]['log'].endswith('bmd.log'))

    def test_interrupt_terminates_child(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d, slow_dds=True)
            p = subprocess.Popen([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--skip-png'],
                                 env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd='/tmp')
            deadline = time.time() + 20
            while 'dds' not in order(root) and time.time() < deadline:
                time.sleep(0.1)
            time.sleep(0.3)
            p.send_signal(signal.SIGINT)
            out, err = p.communicate(timeout=15)
            self.assertEqual(p.returncode, 130, out + err)
            self.assertIn('Збирання перервано. Етап: 4/5 — Імпорт DDS-текстур. Журнали: ', err)
            self.assertNotIn('pack', order(root))


    def test_events_are_utf8_regardless_of_locale_encoding(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            env = dict(fixture_env(bin_dir), PYTHONIOENCODING='cp1252', PYTHONUTF8='0')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'),
                                '--skip-png', '--json-events'],
                               env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
            out = r.stdout.decode('utf-8')
            err = r.stderr.decode('utf-8')
            events = [json.loads(line[len('@@P3R '):]) for line in out.splitlines()
                      if line.startswith('@@P3R ')]
            self.assertEqual([e for e in events if e['event'] == 'stage'][0]['title'], '1/5 — Збирання DT-інструмента')
            self.assertIn('Проєкт', events[-1]['archive'])
            self.assertIn('ГОТОВО:', out)

    def test_interrupt_during_png_prompt(self):
        import pty
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            master, slave = pty.openpty()
            try:
                p = subprocess.Popen([sys.executable, str(root / 'dev/tools/build/build_mod.py')],
                                     env=fixture_env(bin_dir), stdin=slave, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd='/tmp')
                lines = []
                while True:
                    line = p.stdout.readline().decode('utf-8')
                    lines.append(line)
                    if not line or line.startswith('2 або Enter'):
                        break
                time.sleep(0.3)
                p.send_signal(signal.SIGINT)
                out, err = p.communicate(timeout=15)
            finally:
                os.close(master)
                os.close(slave)
            err = err.decode('utf-8')
            self.assertEqual(p.returncode, 130, ''.join(lines) + err)
            self.assertIn('Збирання перервано. Етап: Підготовка', err)
            self.assertNotIn('Traceback', err)
            self.assertEqual(order(root), [])

    def test_sigterm_during_preflight(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            # pgrep, що «висить», — SIGTERM приходить під час перевірки гри
            (bin_dir / 'pgrep').write_text('#!/bin/sh\nsleep 30\nexit 1\n')
            p = subprocess.Popen([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--skip-png'],
                                 env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd='/tmp')
            time.sleep(1.0)
            p.terminate()
            out, err = p.communicate(timeout=40)
            self.assertEqual(p.returncode, 143, out + err)
            self.assertIn('Збирання припинено. Етап: Підготовка', err)
            self.assertNotIn('Traceback', err)

    def test_missing_dds_dir_fails_in_preflight(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            shutil.rmtree(root / 'texture/dds')
            (root / 'texture/png').mkdir()
            (root / 'texture/png/a.png').write_bytes(b'png')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--skip-png'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('Відсутня папка', r.stderr)
            self.assertIn('texture', r.stderr)
            self.assertEqual(order(root), [])

class Units(unittest.TestCase):
    def test_windows_plan_has_no_unix_tools(self):
        root = Path('/r o/Проєкт')
        st = plan_stages(root, 'nt', False, root / 'build/staging')
        self.assertEqual([s.key for s in st], ['dt-tool', 'dt', 'bmd', 'dds', 'pack'])
        self.assertFalse(any(a in ('bash', 'wine') or a.endswith('.sh') for s in st for a in s.argv))
        self.assertTrue(st[2].argv[-2].endswith('P3R/Content/L10N/en')
                        or st[2].argv[-2].endswith('P3R\\Content\\L10N\\en'))
        self.assertEqual(st[4].env['RAYON_NUM_THREADS'], '1')
        self.assertEqual(st[4].env['OMP_NUM_THREADS'], '1')
        for key in ('RETOC', 'GAME_PAKS', 'FONT_PAK'):
            self.assertIn(key, st[4].env)
        self.assertEqual(st[3].env['P3R_STAGING'], str(root / 'build/staging'))

    def test_posix_plan_shape(self):
        root = Path('/r o/Проєкт')
        st = plan_stages(root, 'posix', True, root / 'build/staging')
        self.assertEqual([s.key for s in st], ['png-precompile', 'dt-tool', 'dt', 'bmd', 'dds', 'pack'])
        self.assertEqual(st[0].title, 'PNG → DDS — Оновлення текстур перед збиранням')
        self.assertEqual(st[-1].title, '5/5 — Пакування мода')
        self.assertTrue(all(s.argv[0] == 'bash' for s in st[1:]))
        self.assertEqual(st[2].env['P3R_DT_TOOL_DLL'], str(root / 'dev/tools/dt/linux/P3RDtTool.dll'))
        self.assertEqual(st[-1].argv[-1], str(root / 'build/staging'))
        self.assertTrue(all(s.env['P3R_STAGING'] == str(root / 'build/staging') for s in st))

    def test_custom_dds_dir_reaches_dds_stage(self):
        root = Path('/r o/Проєкт')
        d = root / 'build/partial-dds'
        self.assertIn(str(d), plan_stages(root, 'posix', False, root / 'build/staging', d)[3].argv)
        self.assertEqual(plan_stages(root, 'nt', False, root / 'build/staging', d)[3].env['P3R_DDS_INPUT'], str(d))

    def test_log_error(self):
        self.assertEqual(log_error('ok\nDone: 3 errors\n'), 'Done: 3 errors')
        self.assertEqual(log_error('  ERROR: x\n'), '  ERROR: x')
        self.assertEqual(log_error('PARSE FAIL: y'), 'PARSE FAIL: y')
        self.assertIsNone(log_error('Done: 0 errors\nall fine'))

    def test_verify_package(self):
        import zipfile
        with tempfile.TemporaryDirectory() as d:
            mod = Path(d) / 'dist/t/mod'
            mod.mkdir(parents=True)
            with zipfile.ZipFile(mod.parent / 'Persona3ReloadUA.zip', 'w') as z:
                for s in ('pak', 'ucas', 'utoc'):
                    f = mod / ('m.' + s)
                    f.write_bytes(b'x')
                    z.write(f, f.name)
            log = f'x\nCompleted: THREE mod files in {mod}\n'
            self.assertEqual(verify_package(log), (mod, mod.parent / 'Persona3ReloadUA.zip'))
            with self.assertRaises(RuntimeError):
                verify_package('nothing')
            with self.assertRaises(RuntimeError):
                verify_package(log + log)
            (mod / 'extra.txt').write_text('x')
            with self.assertRaises(RuntimeError):
                verify_package(log)

    def test_validate_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root, _ = make_fixture(d)
            self.assertEqual(validate_inputs(root), [])
            (root / 'texture/dds/a.dds').unlink()
            shutil.rmtree(root / 'dev/tools/dt/source')
            errors = validate_inputs(root)
            self.assertEqual(len(errors), 2, errors)


def add_dds(root, name, data=b'DDS '):
    path = root / 'texture/dds' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def add_png(root, name, data=b'png'):
    path = (root / 'texture/png' / name).with_suffix('.png')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def events_of(out):
    return [json.loads(line[len('@@P3R '):]) for line in out.splitlines() if line.startswith('@@P3R ')]


class PartialBuild(unittest.TestCase):
    def test_partial_includes_only_ready(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            add_dds(root, 'b.dds')
            readiness.mark(root, ['a.dds'], 'ready', by='t')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--partial'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(order(root), ['tool', 'dt', 'bmd', 'dds', 'pack'])
            self.assertEqual((root / 'dds-input-list').read_text().split(), ['./a.dds'])
            report = json.loads((root / 'dist/test/reports/partial-textures.json').read_text(encoding='utf-8'))
            self.assertEqual(report, {'included': ['a.dds'], 'skipped': ['b.dds']})
            self.assertIn('Включено ready-текстур: 1, пропущено: 1', r.stdout)
            self.assertIn('Текстури: 2 (ready 1, tested 0, untested 1)', r.stdout)

    def test_partial_without_ready_fails_before_stages(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=['--partial'])
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(order(root), [])
            self.assertIn('Немає жодної ready-текстури', r.stderr)

    def test_partial_excludes_reset_ready(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            add_dds(root, 'b.dds')
            add_png(root, 'a.png', b'one')
            readiness.mark(root, ['a.dds', 'b.dds'], 'ready', by='t')
            add_png(root, 'a.png', b'two')  # PNG змінили після ready
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--partial'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((root / 'dds-input-list').read_text().split(), ['./b.dds'])

    def test_partial_rejects_convert_png(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=['--partial', '--convert-png'])
            self.assertEqual(r.returncode, 2)
            self.assertIn('not allowed with', r.stderr)
            self.assertEqual(order(root), [])

    def test_partial_not_blocked_by_unknown_dds_state(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            add_png(root, 'a.png')
            readiness.mark(root, ['a.dds'], 'ready', by='t')  # без workspace/texture-dds-cache
            self.assertFalse((root / 'workspace').exists())
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'), '--partial'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((root / 'dds-input-list').read_text().split(), ['./a.dds'])
            from unittest import mock
            import texture_cache
            with mock.patch.object(texture_cache, 'dds_state', return_value='unknown'):
                self.assertEqual(texture_summary(root)['stale'], [])

    def test_textures_event_precedes_first_stage(self):
        with tempfile.TemporaryDirectory() as d:
            root, r = run_fixture(d, flags=['--skip-png', '--json-events'])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            events = events_of(r.stdout)
            kinds = [e['event'] for e in events]
            self.assertEqual(kinds.count('textures'), 1)
            self.assertLess(kinds.index('textures'), kinds.index('stage'))
            self.assertEqual(events[kinds.index('textures')],
                             {'event': 'textures', 'mode': 'full', 'total': 1, 'ready': 0,
                              'tested': 0, 'untested': 1, 'stale': []})

    def test_check_only_prints_summary(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'),
                                '--check-only', '--json-events'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('Текстури: 1 (ready 0, tested 0, untested 1)', r.stdout)
            self.assertEqual([e['event'] for e in events_of(r.stdout)], ['textures'])

    def test_check_only_partial_without_ready_fails_and_wipes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            old = root / 'build/partial-dds/old.dds'
            old.parent.mkdir(parents=True)
            old.write_bytes(b'old')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'),
                                '--check-only', '--partial', '--json-events'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('Немає жодної ready-текстури', r.stderr)
            self.assertEqual([e['event'] for e in events_of(r.stdout)], ['textures', 'error'])
            self.assertEqual(old.read_bytes(), b'old')
            self.assertTrue((root / 'build/staging/stale.txt').is_file())
            self.assertEqual(order(root), [])

    def test_check_only_partial_with_ready_passes(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            readiness.mark(root, ['a.dds'], 'ready', by='t')
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'),
                                '--check-only', '--partial'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse((root / 'build/partial-dds').exists())

    def test_full_build_warns_about_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root, bin_dir = make_fixture(d)
            add_png(root, 'a.png')
            (root / 'workspace').mkdir()
            dds_hash = readiness.digest(root / 'texture/dds/a.dds')
            (root / 'workspace/texture-publications.json').write_text(
                json.dumps({'a.dds': {'dds_sha256': dds_hash, 'png_sha256': 'old'}}))
            r = subprocess.run([sys.executable, str(root / 'dev/tools/build/build_mod.py'),
                                '--skip-png', '--json-events'],
                               env=fixture_env(bin_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30, cwd='/tmp')
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('застарів', r.stdout)
            self.assertIn('a.dds', r.stdout)
            self.assertEqual([e for e in events_of(r.stdout) if e['event'] == 'textures'][0]['stale'], ['a.dds'])

    def test_validate_inputs_uses_custom_dds_dir(self):
        with tempfile.TemporaryDirectory() as d:
            root, _ = make_fixture(d)
            empty = root / 'build/partial-dds'
            empty.mkdir(parents=True)
            errors = validate_inputs(root, empty)
            self.assertEqual(len(errors), 1, errors)  # texture/dds не рахується, коли задано dds_dir
            (root / 'texture/dds/a.dds').unlink()
            self.assertEqual(len(validate_inputs(root, empty)), 1)
            (empty / 'x.dds').write_bytes(b'DDS ')
            self.assertEqual(validate_inputs(root, empty), [])
            self.assertTrue(validate_inputs(root, root / 'build/missing'))

    def test_stage_partial_dds_guards_and_wipes(self):
        with tempfile.TemporaryDirectory() as d:
            root, _ = make_fixture(d)
            add_dds(root, 'sub/b.dds')
            readiness.mark(root, ['sub/b.dds'], 'ready', by='t')
            out = root / 'build/partial-dds'
            (out).mkdir(parents=True)
            (out / 'old.dds').write_bytes(b'old')
            included, skipped = stage_partial_dds(root, out)
            self.assertEqual((included, skipped), (['sub/b.dds'], ['a.dds']))
            self.assertEqual(sorted(p.relative_to(out).as_posix() for p in out.rglob('*') if p.is_file()),
                             ['sub/b.dds'])
            with self.assertRaises(ValueError):
                stage_partial_dds(root, root / 'texture/dds')
            outside = root / 'outside'
            outside.mkdir()
            (outside / 'keep.txt').write_text('k')
            link = root / 'build/link'
            link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                stage_partial_dds(root, link)
            self.assertTrue((outside / 'keep.txt').exists())
            readiness.clear(root, ['sub/b.dds'])
            with self.assertRaises(BuildFailed):
                stage_partial_dds(root, out)
            self.assertTrue((out / 'sub/b.dds').exists())  # нічого не стирається, якщо збірка безглузда


if __name__ == '__main__':
    unittest.main()
