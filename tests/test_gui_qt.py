"""Тести Qt-інтерфейсу (PySide6). Пропускаються без Qt; у CI (змінна CI) — помилка."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_support import qt_available, skip_reason, wait_until  # noqa: E402

QT = qt_available()

if QT:
    from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402
    from PySide6.QtGui import QPalette  # noqa: E402
    from core import parking  # noqa: E402
    from ui import style  # noqa: E402
    from ui.main_window import MainWindow  # noqa: E402
    from ui import runner as runner_mod  # noqa: E402
    from ui.runner import Runner, run_in_background  # noqa: E402
    from ui.settings_tab import SettingsTab  # noqa: E402

_CLEAN_ENV = {k: v for k, v in os.environ.items()
              if k not in ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')}


def _write_state(root: Path, phase='installed'):
    d = root / 'workspace' / 'parked-mod'
    d.mkdir(parents=True, exist_ok=True)
    st = {'phase': phase, 'mods_dir': str(root / 'mods'),
          'park_dir': str(d / '2026-12-05_14-03-07'), 'parked': [], 'test': []}
    (d / 'state.json').write_text(json.dumps(st), encoding='utf-8')


@unittest.skipUnless(QT, skip_reason())
class QtTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, _CLEAN_ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        # git-статус не потрібен у тестах вікна
        p = mock.patch('core.jobs.uncommitted_textures', return_value=['texture/a.png'])
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        for w in QApplication.topLevelWidgets():
            w.close()
            w.deleteLater()
        wait_until(lambda: False, 0.05)
        self._tmp.cleanup()


class MainWindowTests(QtTestCase):
    def test_tabs_have_ukrainian_names(self):
        w = MainWindow(self.root)
        names = [w.tabs.tabText(i) for i in range(w.tabs.count())]
        self.assertEqual(names, ['Тест текстур', 'Повна збірка', 'Налаштування'])
        self.assertIsInstance(w.settings_tab, SettingsTab)

    def test_banner_hidden_without_state(self):
        w = MainWindow(self.root)
        self.assertTrue(w.banner.isHidden())

    def test_banner_shown_with_state(self):
        _write_state(self.root)
        w = MainWindow(self.root)
        self.assertFalse(w.banner.isHidden())
        self.assertIn('запарковані о 14:03', w.banner_label.text())
        self.assertTrue(w.banner_button.isEnabled())

    def test_banner_corrupt_state(self):
        d = self.root / 'workspace' / 'parked-mod'
        d.mkdir(parents=True)
        (d / 'state.json').write_text('{', encoding='utf-8')
        w = MainWindow(self.root)
        self.assertFalse(w.banner.isHidden())
        self.assertIn('пошкоджено', w.banner_label.text())
        self.assertFalse(w.banner_button.isEnabled())

    def test_remove_test_runs_in_worker_and_refreshes(self):
        _write_state(self.root)
        w = MainWindow(self.root)
        calls = []

        def fake_remove(root):
            calls.append(Path(root))
            (Path(root) / 'workspace' / 'parked-mod' / 'state.json').unlink()

        with mock.patch.object(parking, 'remove_test', side_effect=fake_remove):
            w.banner_button.click()
            self.assertTrue(w.parking_busy)
            self.assertTrue(wait_until(lambda: not w.parking_busy))
        self.assertEqual(calls, [self.root])
        self.assertTrue(w.banner.isHidden())

    def test_remove_test_error_shows_message(self):
        _write_state(self.root)
        w = MainWindow(self.root)
        with mock.patch.object(parking, 'remove_test', side_effect=RuntimeError('зламано')), \
                mock.patch('ui.main_window.QMessageBox.critical') as crit:
            w.banner_button.click()
            self.assertTrue(wait_until(lambda: not w.parking_busy))
        self.assertIn('зламано', crit.call_args[0][2])
        self.assertFalse(w.banner.isHidden())
        self.assertTrue(w.banner_button.isEnabled())

    def test_set_texture_and_build_tabs(self):
        w = MainWindow(self.root)
        t, b = QLabel('t'), QLabel('b')
        w.set_texture_tab(t)
        w.set_build_tab(b)
        self.assertIs(w.tabs.widget(0), t)
        self.assertIs(w.tabs.widget(1), b)
        self.assertIs(w.texture_tab, t)
        self.assertEqual(w.tabs.tabText(0), 'Тест текстур')
        self.assertEqual(w.tabs.tabText(1), 'Повна збірка')
        self.assertEqual(w.tabs.count(), 3)

    def test_status_bar_text(self):
        w = MainWindow(self.root)
        self.assertTrue(wait_until(lambda: w.uncommitted is not None))
        self.assertEqual(w.status_paths.text(), 'Текстур: ? · GAME_PAKS ✗ · RETOC ✗ · FONT_PAK ✗')
        self.assertEqual(w.status_uncommitted.text(), 'Незакомічені зміни текстур: 1')
        w.set_texture_count(5)
        self.assertTrue(w.status_paths.text().startswith('Текстур: 5 · '))

    def test_log_toggle_and_append(self):
        w = MainWindow(self.root)
        self.assertTrue(w.log.isHidden())
        self.assertEqual(w.log_toggle.text(), 'Журнал ▴')
        w.log_toggle.click()
        self.assertFalse(w.log.isHidden())
        self.assertEqual(w.log_toggle.text(), 'Журнал ▾')
        w.append_log('рядок')
        self.assertIn('рядок', w.log.toPlainText())
        self.assertTrue(w.log.isReadOnly())


class SettingsTabTests(QtTestCase):
    def test_save_writes_config(self):
        paks = self.root / 'paks'
        paks.mkdir()
        (paks / 'pakchunk0-WindowsNoEditor.utoc').write_bytes(b'')
        tab = SettingsTab(self.root)
        saved = []
        tab.saved.connect(lambda: saved.append(True))
        tab.fields['GAME_PAKS'].setText(str(paks))
        tab.fields['RETOC'].setText('/nonexistent/retoc')
        self.assertTrue(tab.status_labels['GAME_PAKS'].text().startswith('✓'))
        self.assertEqual(tab.status_labels['RETOC'].text(), '✗ не існує')
        tab.save_button.click()
        text = (self.root / 'config.local.env').read_text(encoding='utf-8')
        self.assertIn(f'GAME_PAKS="{paks}"', text)
        self.assertIn('RETOC="/nonexistent/retoc"', text)
        self.assertEqual(saved, [True])

    def test_invalid_value_shows_message(self):
        tab = SettingsTab(self.root)
        tab.fields['RETOC'].setText('/a$b')
        with mock.patch('ui.settings_tab.QMessageBox.warning') as warn:
            tab.save_button.click()
        self.assertIn('недопустимий символ', warn.call_args[0][2])
        self.assertFalse((self.root / 'config.local.env').exists())

    def test_imports_legacy_on_start(self):
        ws = self.root / 'workspace'
        ws.mkdir()
        (ws / 'gui-settings.json').write_text(json.dumps({'retoc': '/opt/retoc'}),
                                              encoding='utf-8')
        tab = SettingsTab(self.root)
        self.assertEqual(tab.fields['RETOC'].text(), '/opt/retoc')

    def test_create_mods_dir(self):
        paks = self.root / 'paks'
        paks.mkdir()
        tab = SettingsTab(self.root)
        tab.fields['MODS_DIR'].setText(str(paks / '~mods'))
        self.assertTrue(tab.create_button.isEnabled())
        tab.create_button.click()
        self.assertTrue((paks / '~mods').is_dir())
        self.assertFalse(tab.create_button.isEnabled())
        self.assertEqual(tab.status_labels['MODS_DIR'].text(), '✓ ок')


class SettingsPersistenceTests(QtTestCase):
    def test_save_does_not_persist_env_or_defaults(self):
        cfg = self.root / 'config.local.env'
        cfg.write_text('GAME_PAKS="/g/Paks"\n', encoding='utf-8')
        with mock.patch.dict(os.environ, {'RETOC': '/env/retoc'}):
            tab = SettingsTab(self.root)
            self.assertNotEqual(tab.fields['RETOC'].text(), '/env/retoc')
            self.assertFalse(tab.fields['RETOC'].isEnabled())
            self.assertIn('RETOC', tab.override_label.text())
            self.assertEqual(tab.fields['MODS_DIR'].text(), str(Path('/g/Paks') / '~mods'))
            self.assertTrue(tab.save())
            self.assertEqual(cfg.read_text(encoding='utf-8'), 'GAME_PAKS="/g/Paks"\n')
            # MODS_DIR стежить за GAME_PAKS і не «заморожується»
            tab.fields['GAME_PAKS'].setText('/new/Paks')
            self.assertEqual(tab.fields['MODS_DIR'].text(), str(Path('/new/Paks') / '~mods'))
            self.assertTrue(tab.save())
            self.assertEqual(cfg.read_text(encoding='utf-8'), 'GAME_PAKS="/new/Paks"\n')
            tab.fields['FONT_PAK'].setText('/f.pak')
            self.assertTrue(tab.save())
            self.assertEqual(cfg.read_text(encoding='utf-8'),
                             'GAME_PAKS="/new/Paks"\nFONT_PAK="/f.pak"\n')


_IGNORE_TERM_TREE = (
    "import os, signal, subprocess, sys, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import signal, time; "
    "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'])\n"
    "print(child.pid, flush=True)\n"
    "time.sleep(120)\n")


def _alive(pid):
    try:
        with open(f'/proc/{pid}/status') as f:
            return 'State:\tZ' not in f.read()
    except FileNotFoundError:
        return False


class RunnerTests(QtTestCase):
    def _run(self, code, timeout=20):
        r = Runner()
        lines, events, done = [], [], []
        r.line.connect(lines.append)
        r.event.connect(events.append)
        r.finished.connect(done.append)
        r.start([sys.executable, '-c', code], self.root, None)
        self.assertTrue(wait_until(lambda: done, timeout))
        return r, lines, events, done

    def test_lines_and_events(self):
        code = ("import sys\n"
                "print('Привіт')\n"
                "print('@@P3R {\"event\": \"stage\", \"name\": \"x\"}')\n"
                "sys.stderr.write('помилка\\n'); sys.stderr.flush()\n"
                "sys.stdout.write('хвіст'); sys.exit(3)\n")
        _r, lines, events, done = self._run(code)
        self.assertEqual(done, [3])
        self.assertEqual(events, [{'event': 'stage', 'name': 'x'}])
        self.assertIn('Привіт', lines)
        self.assertIn('помилка', lines)
        self.assertEqual(lines[-1], 'хвіст')

    def test_env_overrides_and_cwd(self):
        code = "import os; print(os.environ['P3R_X'], os.getcwd())"
        r = Runner()
        lines, done = [], []
        r.line.connect(lines.append)
        r.finished.connect(done.append)
        r.start([sys.executable, '-c', code], self.root, {'P3R_X': 'так'})
        self.assertTrue(wait_until(lambda: done, 20))
        self.assertEqual(lines, [f'так {os.path.realpath(self.root)}'])

    def test_cancel(self):
        r = Runner()
        done = []
        r.finished.connect(done.append)
        r.start([sys.executable, '-c', 'import time; time.sleep(60)'], self.root, None)
        self.assertTrue(wait_until(r.is_running, 10))
        with self.assertRaises(RuntimeError):
            r.start([sys.executable, '-c', 'pass'], self.root, None)
        r.cancel()
        self.assertTrue(wait_until(lambda: done, 15))
        self.assertFalse(r.is_running())
        self.assertNotEqual(done[0], 0)

    @unittest.skipUnless(os.name == 'posix' and runner_mod._NEW_SESSION if QT else False,
                         'лише POSIX із QProcess.UnixProcessFlag.CreateNewSession')
    def test_cancel_kills_sigterm_ignoring_tree(self):
        r = Runner(kill_timeout_ms=500)
        lines, done = [], []
        r.line.connect(lines.append)
        r.finished.connect(done.append)
        r.start([sys.executable, '-c', _IGNORE_TERM_TREE], self.root, None)
        self.assertTrue(wait_until(lambda: lines, 15))
        grandchild = int(lines[0])
        self.assertTrue(_alive(grandchild))
        r.cancel()
        self.assertTrue(wait_until(lambda: done, 10))
        self.assertEqual(done, [-1])
        self.assertTrue(wait_until(lambda: not _alive(grandchild), 5))

    def test_failed_to_start(self):
        r = Runner()
        lines, done = [], []
        r.line.connect(lines.append)
        r.finished.connect(done.append)
        r.start([str(self.root / 'no-such-program')], self.root, None)
        self.assertTrue(wait_until(lambda: done, 10))
        self.assertEqual(done, [-1])
        self.assertTrue(any('Не вдалося запустити' in ln for ln in lines))


class CloseTests(QtTestCase):
    def test_close_waits_for_cancelled_runner(self):
        w = MainWindow(self.root)
        w.show()
        r = Runner(w, kill_timeout_ms=500)
        w.attach_runner(r)
        code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('go', flush=True); time.sleep(120)"
        started = []
        r.line.connect(started.append)
        r.start([sys.executable, '-c', code], self.root, None)
        self.assertTrue(wait_until(lambda: started, 15))
        from PySide6.QtWidgets import QMessageBox
        with mock.patch('ui.main_window.QMessageBox.question',
                        return_value=QMessageBox.StandardButton.Yes) as q:
            self.assertFalse(w.close())       # відмова: чекаємо завершення процесу
            self.assertTrue(w.isVisible())
            self.assertFalse(w.close())       # повторне закриття не питає вдруге
            self.assertEqual(q.call_count, 1)
        self.assertTrue(wait_until(lambda: not w.isVisible(), 10))
        self.assertFalse(r.is_running())

    def test_close_declined_keeps_running(self):
        w = MainWindow(self.root)
        w.show()
        r = Runner(w)
        w.attach_runner(r)
        r.start([sys.executable, '-c', 'import time; time.sleep(60)'], self.root, None)
        self.assertTrue(wait_until(r.is_running, 10))
        from PySide6.QtWidgets import QMessageBox
        with mock.patch('ui.main_window.QMessageBox.question',
                        return_value=QMessageBox.StandardButton.No):
            self.assertFalse(w.close())
        self.assertTrue(r.is_running())
        done = []
        r.finished.connect(done.append)
        r.cancel()
        self.assertTrue(wait_until(lambda: done, 15))


class BackgroundTests(QtTestCase):
    def test_ensure_bridge_refuses_worker_thread(self):
        import threading
        saved = runner_mod._bridge
        runner_mod._bridge = None
        errors = []
        try:
            t = threading.Thread(target=lambda: errors.append(_catch(runner_mod.ensure_bridge)))
            t.start()
            t.join()
            self.assertIsInstance(errors[0], RuntimeError)
            self.assertIsNone(runner_mod._bridge)
            runner_mod.ensure_bridge()
            self.assertIsNotNone(runner_mod._bridge)
        finally:
            if saved is not None:
                runner_mod._bridge = saved

    def test_result_and_error_delivered_in_gui_thread(self):
        import threading
        got = []
        main = threading.get_ident()
        run_in_background(lambda: 42, lambda v, e: got.append((v, e, threading.get_ident())))
        run_in_background(lambda: 1 / 0, lambda v, e: got.append((v, type(e), threading.get_ident())))
        self.assertTrue(wait_until(lambda: len(got) == 2))
        self.assertIn((42, None, main), got)
        self.assertIn((None, ZeroDivisionError, main), got)


class StyleTests(QtTestCase):
    def test_apply_sets_fusion_and_grey_palette(self):
        app = QApplication.instance()
        style.apply(app)
        self.assertEqual(app.style().name().lower(), 'fusion')
        for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Highlight,
                     QPalette.ColorRole.Button, QPalette.ColorRole.Text):
            c = app.palette().color(role)
            self.assertTrue(c.red() == c.green() == c.blue(), role)


def _catch(fn):
    try:
        fn()
    except BaseException as e:  # noqa: BLE001
        return e
    return None


if __name__ == '__main__':
    unittest.main()
