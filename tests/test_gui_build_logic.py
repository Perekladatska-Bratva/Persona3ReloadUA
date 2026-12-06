"""Тести Qt-незалежної логіки вкладки «Повна збірка» (dev/gui/ui/build_logic.py)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from ui import build_logic as bl  # noqa: E402

ST = lambda key, i=1, n=3, title=None: {'event': 'stage', 'key': key, 'index': i, 'total': n,
                                         'title': title or key.upper()}  # noqa: E731
DN = lambda key: {'event': 'stage-done', 'key': key}  # noqa: E731


def run(*events, code=None):
    s = bl.BuildState()
    for e in events:
        bl.apply_event(s, e)
    if code is not None:
        bl.finish(s, code)
    return s


class ReducerTests(unittest.TestCase):
    def test_stage_lifecycle_and_unknown_keys_appended(self):
        s = run(ST('dt'), DN('dt'), ST('weird', title='Дивний'))
        self.assertEqual([(x.key, x.state) for x in s.stages],
                         [('dt', bl.DONE), ('weird', bl.RUNNING)])
        self.assertEqual(bl.stage_text(s.stages[1]), '▸  Дивний')
        self.assertEqual(bl.stage_text(bl.Stage('a', 'A')), 'очікує  A')

    def test_error_after_stage_done_is_authoritative(self):
        s = run(ST('pack'), DN('pack'),
                {'event': 'error', 'key': 'pack', 'message': 'verify', 'log': None}, code=1)
        self.assertEqual(s.stage('pack').state, bl.FAILED)
        self.assertEqual(s.error_message, 'verify')
        self.assertIsNone(s.mod_dir)
        self.assertFalse(bl.succeeded(s))

    def test_preflight_error_creates_failed_row(self):
        s = run({'event': 'error', 'key': 'preflight', 'message': 'нема retoc'}, code=1)
        self.assertEqual(s.stages[0].state, bl.FAILED)
        self.assertEqual(s.error_log, None)

    def test_done_gives_mod_dir_only_on_success(self):
        s = run(ST('pack'), DN('pack'),
                {'event': 'done', 'mod_dir': '/r/dist/x/mod', 'archive': '/r/dist/x.zip'}, code=0)
        self.assertTrue(bl.succeeded(s))
        self.assertEqual(s.mod_dir, Path('/r/dist/x/mod'))

    def test_done_without_event_or_nonzero_code_means_no_mod_dir(self):
        self.assertFalse(bl.succeeded(run(ST('dt'), code=0)))
        s = run({'event': 'done', 'mod_dir': '/m'}, code=3)
        self.assertIsNone(s.mod_dir)
        self.assertTrue(s.failed)

    def test_crash_marks_running_stage_failed_and_cancel_resets(self):
        s = run(ST('dds'), code=-1)
        self.assertEqual(s.stage('dds').state, bl.FAILED)
        s = run(ST('dds'))
        bl.finish(s, -1, cancelled=True)
        self.assertEqual(s.stage('dds').state, bl.PENDING)
        self.assertFalse(s.failed)

    def test_textures_event_and_texts(self):
        s = run({'event': 'textures', 'mode': 'partial', 'total': 5, 'ready': 2, 'tested': 1,
                 'untested': 2, 'stale': ['a.dds']})
        self.assertIn('ready: 2', bl.textures_text(s.textures))
        self.assertIn('Часткова', bl.textures_text(s.textures))
        self.assertIn('може не входити', bl.stale_text(s.textures))
        self.assertEqual(bl.stale_text(None), '')
        full = run({'event': 'textures', 'mode': 'full', 'total': 1, 'ready': 0, 'tested': 0,
                    'untested': 1, 'stale': []})
        self.assertEqual(bl.stale_text(full.textures), '')


class RulesTests(unittest.TestCase):
    def test_mode_flags(self):
        self.assertEqual(bl.mode_flags(True, True),
                         {'convert_png_enabled': False, 'convert_png': False})
        self.assertEqual(bl.mode_flags(False, True),
                         {'convert_png_enabled': True, 'convert_png': True})

    def test_install_enabled(self):
        m = Path('/m')
        ok = dict(mod_dir=m, parked=False, busy=False, close_pending=False)
        self.assertTrue(bl.install_enabled(**ok))
        for k, v in (('mod_dir', None), ('parked', True), ('busy', True), ('close_pending', True)):
            self.assertFalse(bl.install_enabled(**{**ok, k: v}), k)

    def test_build_enabled_and_install_text(self):
        self.assertTrue(bl.build_enabled(running=False, other_busy=False, close_pending=False))
        self.assertFalse(bl.build_enabled(running=False, other_busy=True, close_pending=False))
        t = bl.install_text('/g/~mods', Path('/r/dist/x/mod'))
        self.assertIn('/r/dist/x/mod', t)
        self.assertIn('workspace/backups/<час>/mods/', t)


if __name__ == '__main__':
    unittest.main()
