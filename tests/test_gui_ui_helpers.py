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


DEFAULTS = {'GAME_PAKS': '/home/u/Paks', 'RETOC': '/r/dev/tools/iostore/bin/retoc',
            'FONT_PAK': '/r/dev/tools/iostore/fonts.pak'}


class SettingsFormTests(unittest.TestCase):
    def test_keys_match_core(self):
        from core import settings
        self.assertEqual(helpers.SETTINGS_KEYS, settings.KEYS)

    def test_initial_values_from_file_and_defaults(self):
        v = helpers.initial_form_values({'GAME_PAKS': '/g/Paks'}, DEFAULTS)
        self.assertEqual(v, {'GAME_PAKS': '/g/Paks', 'RETOC': DEFAULTS['RETOC'],
                             'FONT_PAK': DEFAULTS['FONT_PAK'], 'MODS_DIR': '/g/Paks/~mods'})
        v = helpers.initial_form_values({'RETOC': '', 'MODS_DIR': '/m'}, DEFAULTS)
        self.assertEqual(v['RETOC'], '')
        self.assertEqual(v['MODS_DIR'], '/m')

    def test_env_overridden(self):
        self.assertEqual(helpers.env_overridden({'RETOC': '', 'MODS_DIR': '', 'X': '1'}), ['RETOC'])
        self.assertEqual(helpers.env_overridden({'MODS_DIR': '/m', 'FONT_PAK': 'f'}),
                         ['FONT_PAK', 'MODS_DIR'])

    def test_unchanged_form_writes_nothing(self):
        file_vals = {'GAME_PAKS': '/g/Paks'}
        initial = helpers.initial_form_values(file_vals, DEFAULTS)
        self.assertEqual(helpers.settings_updates(dict(initial), initial, file_vals, DEFAULTS,
                                                  {'RETOC': '/env/retoc'}), {})

    def test_env_overridden_key_never_written(self):
        file_vals = {}
        initial = helpers.initial_form_values(file_vals, DEFAULTS)
        form = dict(initial, RETOC='/typed/retoc')
        self.assertEqual(helpers.settings_updates(form, initial, file_vals, DEFAULTS,
                                                  {'RETOC': '/env/retoc'}), {})

    def test_changed_values_written(self):
        file_vals = {'GAME_PAKS': '/g/Paks'}
        initial = helpers.initial_form_values(file_vals, DEFAULTS)
        form = dict(initial, GAME_PAKS='/new/Paks', FONT_PAK='/f.pak')
        self.assertEqual(helpers.settings_updates(form, initial, file_vals, DEFAULTS, {}),
                         {'GAME_PAKS': '/new/Paks', 'FONT_PAK': '/f.pak'})

    def test_mods_dir_following_game_paks_not_frozen(self):
        file_vals = {'GAME_PAKS': '/g/Paks'}
        initial = helpers.initial_form_values(file_vals, DEFAULTS)
        # поле MODS_DIR оновилось автоматично (або не чіпалося) -> не пишемо
        for mods in ('/new/Paks/~mods', '/g/Paks/~mods'):
            form = dict(initial, GAME_PAKS='/new/Paks', MODS_DIR=mods)
            self.assertEqual(helpers.settings_updates(form, initial, file_vals, DEFAULTS, {}),
                             {'GAME_PAKS': '/new/Paks'})
        form = dict(initial, MODS_DIR='/other/~mods')
        self.assertEqual(helpers.settings_updates(form, initial, file_vals, DEFAULTS, {}),
                         {'MODS_DIR': '/other/~mods'})

    def test_value_equal_to_default_not_written(self):
        initial = helpers.initial_form_values({'RETOC': '/x'}, DEFAULTS)
        form = dict(initial, FONT_PAK=DEFAULTS['FONT_PAK'])
        self.assertEqual(helpers.settings_updates(form, initial, {'RETOC': '/x'}, DEFAULTS, {}), {})

    def test_cleared_field(self):
        file_vals = {'RETOC': '/x', 'MODS_DIR': '/m'}
        initial = helpers.initial_form_values(file_vals, DEFAULTS)
        form = dict(initial, RETOC='', MODS_DIR='', FONT_PAK='')
        # RETOC у файлі -> повертаємо типове значення; MODS_DIR "" -> «від GAME_PAKS»;
        # FONT_PAK не у файлі -> нічого
        self.assertEqual(helpers.settings_updates(form, initial, file_vals, DEFAULTS, {}),
                         {'RETOC': DEFAULTS['RETOC'], 'MODS_DIR': ''})

    def test_mods_default(self):
        self.assertEqual(helpers.mods_default('/g/Paks'), '/g/Paks/~mods')
        self.assertEqual(helpers.mods_default(''), '')


if __name__ == '__main__':
    unittest.main()
