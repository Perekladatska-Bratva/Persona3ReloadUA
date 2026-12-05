"""Тести Qt-незалежних помічників GUI (dev/gui/ui/helpers.py) — працюють без PySide6."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from ui import helpers  # noqa: E402

OK = {'GAME_PAKS': (True, 'ок'), 'RETOC': (True, 'ок'), 'FONT_PAK': (True, 'ок'),
      'MODS_DIR': (True, 'ок')}


class PaletteTests(unittest.TestCase):
    def test_only_greys_in_both_schemes(self):
        for dark in (False, True):
            colors = helpers.palette_colors(dark)
            self.assertIn('Window', colors)
            self.assertIn('Highlight', colors)
            for group in (colors, helpers.disabled_palette_colors(dark)):
                for role, value in group.items():
                    self.assertRegex(value, r'^#[0-9a-f]{6}$', role)
                    r, g, b = value[1:3], value[3:5], value[5:7]
                    self.assertTrue(r == g == b, f'{role}={value} не сірий')

    def test_dark_window_darker_than_light(self):
        def lum(c):
            return int(c[1:3], 16)
        self.assertLess(lum(helpers.palette_colors(True)['Window']),
                        lum(helpers.palette_colors(False)['Window']))
        self.assertGreater(lum(helpers.palette_colors(True)['WindowText']),
                           lum(helpers.palette_colors(True)['Window']))


class StatusTextTests(unittest.TestCase):
    def test_full_text(self):
        self.assertEqual(
            helpers.status_text(12, OK, 3),
            'Текстур: 12 · GAME_PAKS ✓ · RETOC ✓ · FONT_PAK ✓ · Незакомічені зміни текстур: 3')

    def test_unknown_values(self):
        v = dict(OK, RETOC=(False, 'не існує'))
        self.assertEqual(
            helpers.status_text(None, v, None),
            'Текстур: ? · GAME_PAKS ✓ · RETOC ✗ · FONT_PAK ✓ · Незакомічені зміни текстур: ?')

    def test_parts(self):
        self.assertEqual(helpers.paths_status_text(0, {}),
                         'Текстур: 0 · GAME_PAKS ✗ · RETOC ✗ · FONT_PAK ✗')
        self.assertEqual(helpers.uncommitted_text(0), 'Незакомічені зміни текстур: 0')

    def test_validation_label(self):
        self.assertEqual(helpers.validation_label(True, 'ок'), '✓ ок')
        self.assertEqual(helpers.validation_label(False, 'не існує'), '✗ не існує')

    def test_log_toggle_text(self):
        self.assertEqual(helpers.log_toggle_text(False), 'Журнал ▴')
        self.assertEqual(helpers.log_toggle_text(True), 'Журнал ▾')

    def test_uncommitted_details(self):
        self.assertEqual(helpers.uncommitted_details(None), 'Git недоступний або ще не перевірено.')
        self.assertEqual(helpers.uncommitted_details([]), 'Незакомічених змін у texture/ немає.')
        text = helpers.uncommitted_details(['texture/a.png', 'texture/b.png'])
        self.assertEqual(text, 'texture/a.png\ntexture/b.png')


class BannerTextTests(unittest.TestCase):
    def test_installed(self):
        st = {'phase': 'installed', 'park_dir': '/r/workspace/parked-mod/2026-12-05_14-03-07'}
        self.assertEqual(helpers.banner_text(st),
                         'Основний мод і вміст ~mods запарковані о 14:03 (05.12.2026). '
                         'Зараз у грі тестовий пак.')

    def test_suffix_and_windows_path(self):
        st = {'phase': 'installed', 'park_dir': 'C:\\r\\parked-mod\\2026-01-02_03-04-05-2'}
        self.assertIn('о 03:04 (02.01.2026)', helpers.banner_text(st))

    def test_unknown_time(self):
        st = {'phase': 'installed', 'park_dir': '/x/weird'}
        self.assertIn('о невідомий час', helpers.banner_text(st))

    def test_interrupted(self):
        st = {'phase': 'parking', 'park_dir': '/p/2026-12-05_14-03-07'}
        text = helpers.banner_text(st)
        self.assertIn('перервано', text)
        self.assertIn('14:03', text)
        self.assertIn('«Прибрати тест і повернути»', text)


class LineSplitterTests(unittest.TestCase):
    def test_partial_lines_across_chunks(self):
        s = helpers.LineSplitter()
        self.assertEqual(s.feed(b'ab'), [])
        self.assertEqual(s.feed(b'c\nde'), ['abc'])
        self.assertEqual(s.feed(b'f\r\ng\n'), ['def', 'g'])
        self.assertEqual(s.flush(), [])

    def test_utf8_split_inside_character(self):
        data = 'Привіт\n'.encode('utf-8')
        s = helpers.LineSplitter()
        out = []
        for i in range(len(data)):
            out += s.feed(data[i:i + 1])
        self.assertEqual(out, ['Привіт'])

    def test_invalid_bytes_replaced(self):
        s = helpers.LineSplitter()
        self.assertEqual(s.feed(b'a\xffb\n'), ['a\ufffdb'])

    def test_flush_returns_tail(self):
        s = helpers.LineSplitter()
        s.feed(b'tail')
        self.assertEqual(s.flush(), ['tail'])
        self.assertEqual(s.flush(), [])

    def test_flush_incomplete_char(self):
        s = helpers.LineSplitter()
        s.feed('ї'.encode('utf-8')[:1])
        self.assertEqual(s.flush(), ['\ufffd'])


class ChildEnvTests(unittest.TestCase):
    def test_merges_and_forces_utf8(self):
        env = helpers.child_environment({'A': '1', 'PATH': '/bin'}, {'B': '2'})
        self.assertEqual(env['A'], '1')
        self.assertEqual(env['B'], '2')
        self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')
        self.assertEqual(env['PYTHONUNBUFFERED'], '1')

    def test_caller_overrides_win(self):
        env = helpers.child_environment({'PYTHONIOENCODING': 'x'}, {'PYTHONIOENCODING': 'cp1251'})
        self.assertEqual(env['PYTHONIOENCODING'], 'cp1251')
        env = helpers.child_environment({'PYTHONIOENCODING': 'latin-1'}, None)
        self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')


if __name__ == '__main__':
    unittest.main()
