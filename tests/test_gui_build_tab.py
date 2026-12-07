"""Qt-тести вкладки «Повна збірка». Пропускаються без Qt; у CI (змінна CI) — помилка."""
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
    from PySide6.QtWidgets import QApplication  # noqa: E402
    from ui.main_window import MainWindow  # noqa: E402
    from ui.build_tab import BuildTab  # noqa: E402
    from ui import build_logic as bl  # noqa: E402

_CLEAN_ENV = {k: v for k, v in os.environ.items()
              if k not in ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')}

FAKE = r'''
import json, sys
def ev(**k): print('@@P3R ' + json.dumps(k), flush=True)
mode = sys.argv[1]
ev(event='textures', mode='full', total=3, ready=1, tested=1, untested=1, stale=['a.dds'])
ev(event='stage', key='dt', index=1, total=2, title='DT')
ev(event='stage-done', key='dt')
ev(event='stage', key='pack', index=2, total=2, title='Pack')
ev(event='stage-done', key='pack')
if mode == 'ok':
    ev(event='done', mod_dir=sys.argv[2], archive='x.zip')
else:
    ev(event='error', key='pack', message='verify failed', log=None)
    sys.exit(1)
'''


@unittest.skipUnless(QT, skip_reason())
class BuildTabTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, _CLEAN_ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        p = mock.patch('core.jobs.uncommitted_textures', return_value=[])
        p.start()
        self.addCleanup(p.stop)
        self.window = MainWindow(self.root)
        self.tab = BuildTab(self.window)
        self.window.set_build_tab(self.tab)
        self.warnings = []
        self.tab._warn = lambda t, x: self.warnings.append(x)
        self.mod = self.root / 'dist/20260101-000000/mod'

    def tearDown(self):
        wait_until(lambda: not self.tab.running(), 10)
        for w in QApplication.topLevelWidgets():
            w.close()
            w.deleteLater()
        wait_until(lambda: False, 0.05)
        self._tmp.cleanup()

    def run_fake(self, mode):
        fake = self.root / 'fake.py'
        fake.write_text(FAKE)
        argv = [sys.executable, '-u', str(fake), mode, str(self.mod)]
        done = []
        self.tab.buildFinished.connect(done.append)
        with mock.patch('core.jobs.full_build_command', return_value=argv):
            self.tab.start_build()
        self.assertTrue(wait_until(lambda: bool(done), 15))
        return done[0]

    def test_command_for_both_modes(self):
        seen = []
        self.tab.runner.start = lambda argv, cwd, env=None: seen.append(argv)
        self.tab.start_build()
        self.assertIn('--skip-png', seen[0])
        self.tab.convert_png.setChecked(True)
        self.tab.start_build()
        self.assertIn('--convert-png', seen[1])
        self.tab.partial_radio.setChecked(True)
        self.assertFalse(self.tab.convert_png.isChecked())
        self.assertFalse(self.tab.convert_png.isEnabled())
        self.tab.start_build()
        self.assertIn('--partial', seen[2])
        self.assertNotIn('--convert-png', seen[2])

    def test_success_sets_mod_dir_and_enables_install(self):
        self.assertFalse(self.tab.install_button.isEnabled())
        self.assertTrue(self.run_fake('ok'))
        self.assertEqual(self.tab.mod_dir, self.mod)
        self.assertEqual([self.tab.stage_list.item(i).text() for i in range(2)],
                         ['✓  DT', '✓  Pack'])
        self.assertIn('ready: 1', self.tab.textures_label.text())
        self.assertFalse(self.tab.stale_view.isHidden())
        self.assertTrue(self.tab.install_button.isEnabled())

    def test_error_after_stage_done_shows_failure(self):
        self.assertFalse(self.run_fake('fail'))
        self.assertEqual(self.tab.stage_list.item(1).text(), '✗  Pack')
        self.assertIn('verify failed', self.tab.result_label.text())
        self.assertIsNone(self.tab.mod_dir)
        self.assertFalse(self.tab.install_button.isEnabled())

    def test_new_run_clears_previous_mod_dir(self):
        self.run_fake('ok')
        self.run_fake('fail')
        self.assertIsNone(self.tab.mod_dir)

    def test_install_disabled_while_parked_or_busy(self):
        self.run_fake('ok')
        self.tab.parked = True
        self.tab.update_buttons()
        self.assertFalse(self.tab.install_button.isEnabled())
        self.tab.parked = False
        self.window.parking_busy = True
        self.tab.update_buttons()
        self.assertFalse(self.tab.install_button.isEnabled())
        self.window.parking_busy = False
        self.window._close_pending = True
        self.tab.update_buttons()
        self.assertFalse(self.tab.install_button.isEnabled())
        self.window._close_pending = False
        self.tab.update_buttons()
        self.assertTrue(self.tab.install_button.isEnabled())

    def test_install_calls_install_full_with_confirmation(self):
        self.run_fake('ok')
        mods = self.root / 'mods'
        mods.mkdir()
        texts = []
        self.tab._confirm = lambda t, x: texts.append(x) or True
        backup = self.root / 'workspace/backups/b'
        with mock.patch('core.settings.read', return_value={'MODS_DIR': str(mods)}), \
                mock.patch('core.parking.install_full', return_value=backup) as m:
            self.tab.install()
            self.assertTrue(wait_until(lambda: not self.window.parking_busy, 10))
        m.assert_called_once_with(self.root, mods, self.mod)
        self.assertIn(str(self.mod), texts[0])
        self.assertIn('workspace/backups/<час>/mods/', texts[0])

    def test_install_declined_does_nothing(self):
        self.run_fake('ok')
        self.tab._confirm = lambda t, x: False
        with mock.patch('core.settings.read', return_value={'MODS_DIR': '/x'}), \
                mock.patch('core.parking.install_full') as m:
            self.tab.install()
        m.assert_not_called()

    def test_open_dist(self):
        opened = []
        self.tab._open_path = opened.append
        self.tab.open_dist()
        self.assertEqual(opened, [self.root / 'dist'])

    def test_texture_tab_runner_blocks_build(self):
        from ui.runner import Runner
        r = Runner(self.window)
        self.window.attach_runner(r)
        r.start([sys.executable, '-c', 'import time; time.sleep(2)'], self.root)
        try:
            self.assertFalse(self.tab.build_button.isEnabled())
        finally:
            r.cancel()
            wait_until(lambda: not r.is_running(), 15)
        self.assertTrue(self.tab.build_button.isEnabled())


    def test_texture_action_blocks_build_and_install(self):
        self.run_fake('ok')
        self.assertTrue(self.tab.build_button.isEnabled())
        self.assertTrue(self.tab.install_button.isEnabled())
        self.window.set_texture_action_busy(True)
        self.assertTrue(self.tab._other_busy())
        self.assertFalse(self.tab.build_button.isEnabled())
        self.assertFalse(self.tab.install_button.isEnabled())
        self.window.set_texture_action_busy(False)
        self.assertTrue(self.tab.build_button.isEnabled())
        self.assertTrue(self.tab.install_button.isEnabled())

if __name__ == '__main__':
    unittest.main()
