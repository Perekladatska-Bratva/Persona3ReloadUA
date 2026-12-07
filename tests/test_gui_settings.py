import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from core import settings  # noqa: E402
from build.localenv import parse_env_file  # noqa: E402


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.cfg = self.root / 'config.local.env'

    def test_write_preserves_comments_order_and_unknown_keys(self):
        self.cfg.write_text('# my comment\nOTHER=1\nGAME_PAKS="/old"\n\nRETOC=/r # c\n', encoding='utf-8')
        settings.write(self.root, {'GAME_PAKS': '/new', 'FONT_PAK': '/f.pak'})
        text = self.cfg.read_text(encoding='utf-8')
        self.assertEqual(text, '# my comment\nOTHER=1\nGAME_PAKS="/new"\n\nRETOC=/r # c\nFONT_PAK="/f.pak"\n')
        self.assertEqual(parse_env_file(text)['GAME_PAKS'], '/new')

    def test_write_creates_file(self):
        settings.write(self.root, {'RETOC': '/x/retoc'})
        self.assertEqual(self.cfg.read_text(encoding='utf-8'), 'RETOC="/x/retoc"\n')

    def test_write_keeps_export_prefix_and_crlf(self):
        self.cfg.write_bytes(b'export RETOC=/a\r\nX=1\r\n')
        settings.write(self.root, {'RETOC': '/b', 'MODS_DIR': '/m'})
        self.assertEqual(self.cfg.read_bytes(), b'export RETOC="/b"\r\nX=1\r\nMODS_DIR="/m"\r\n')

    def test_write_no_trailing_newline_preserved(self):
        self.cfg.write_bytes(b'X=1')
        settings.write(self.root, {'RETOC': '/b'})
        self.assertEqual(self.cfg.read_bytes(), b'X=1\nRETOC="/b"')

    def test_write_rejects_dangerous_values_atomically(self):
        self.cfg.write_text('X=1\n', encoding='utf-8')
        for bad in ('a"b', 'a$b', 'a`b', 'a\\b', 'a\nb', 'a\rb'):
            with self.assertRaises(ValueError):
                settings.write(self.root, {'RETOC': '/ok', 'GAME_PAKS': bad})
        self.assertEqual(self.cfg.read_text(encoding='utf-8'), 'X=1\n')

    def test_write_rejects_bad_key(self):
        with self.assertRaises(ValueError):
            settings.write(self.root, {'BAD KEY': 'x'})

    def test_write_normalises_windows_paths(self):
        settings.write(self.root, {'RETOC': 'C:\\Games\\retoc.exe', 'GAME_PAKS': '\\\\srv\\share\\Paks'})
        v = parse_env_file(self.cfg.read_text(encoding='utf-8'))
        self.assertEqual(v['RETOC'], 'C:/Games/retoc.exe')
        self.assertEqual(v['GAME_PAKS'], '//srv/share/Paks')

    def test_read_defaults_file_environ_and_mods_dir(self):
        s = settings.read(self.root, {})
        self.assertEqual(s['MODS_DIR'], str(Path(s['GAME_PAKS']) / '~mods'))
        settings.write(self.root, {'GAME_PAKS': '/g'})
        s = settings.read(self.root, {})
        self.assertEqual(s['GAME_PAKS'], '/g')
        self.assertEqual(s['MODS_DIR'], str(Path('/g') / '~mods'))
        settings.write(self.root, {'MODS_DIR': '/custom'})
        self.assertEqual(settings.read(self.root, {})['MODS_DIR'], '/custom')
        self.assertEqual(settings.read(self.root, {'MODS_DIR': '/env'})['MODS_DIR'], '/env')
        self.assertEqual(settings.read(self.root, {'GAME_PAKS': '/e'})['GAME_PAKS'], '/e')
        self.assertEqual(tuple(settings.KEYS), ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR'))

    def test_read_uses_os_environ_when_none(self):
        old = os.environ.get('RETOC')
        os.environ['RETOC'] = '/from/env'
        try:
            self.assertEqual(settings.read(self.root)['RETOC'], '/from/env')
        finally:
            if old is None:
                del os.environ['RETOC']
            else:
                os.environ['RETOC'] = old

    def test_import_legacy_only_missing_keys_and_rename(self):
        self.cfg.write_text('GAME_PAKS="/keep"\n', encoding='utf-8')
        legacy = self.root / 'workspace/gui-settings.json'
        legacy.parent.mkdir(parents=True)
        legacy.write_text(json.dumps({'root': '/x', 'game_paks': '/legacy', 'retoc': '/lr', 'font_pak': ''}),
                          encoding='utf-8')
        self.assertTrue(settings.import_legacy(self.root))
        v = parse_env_file(self.cfg.read_text(encoding='utf-8'))
        self.assertEqual(v, {'GAME_PAKS': '/keep', 'RETOC': '/lr'})
        self.assertFalse(legacy.exists())
        self.assertTrue((legacy.parent / 'gui-settings.json.imported').exists())
        self.assertFalse(settings.import_legacy(self.root))

    def test_import_legacy_absent_or_corrupt(self):
        self.assertFalse(settings.import_legacy(self.root))
        legacy = self.root / 'workspace/gui-settings.json'
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{bad', encoding='utf-8')
        self.assertFalse(settings.import_legacy(self.root))
        self.assertTrue(legacy.exists())

    def test_validate_reasons(self):
        paks = self.root / 'paks'
        paks.mkdir()
        retoc = self.root / 'retoc'
        retoc.write_text('x')
        font = self.root / 'f.pak'
        font.write_text('x')
        empty = self.root / 'empty'
        empty.mkdir()
        v = settings.validate({'GAME_PAKS': '', 'RETOC': str(self.root / 'nope'),
                               'FONT_PAK': str(empty), 'MODS_DIR': str(self.root / 'nomods')})
        self.assertEqual(v['GAME_PAKS'], (False, 'не задано'))
        self.assertEqual(v['RETOC'], (False, 'не існує'))
        self.assertFalse(v['FONT_PAK'][0])
        self.assertEqual(v['MODS_DIR'], (False, 'не існує'))
        self.assertEqual(settings.validate({'GAME_PAKS': str(paks)})['GAME_PAKS'][0], False)
        self.assertEqual(settings.validate({'GAME_PAKS': str(retoc)})['GAME_PAKS'][0], False)
        (paks / 'pakchunk0-Windows.utoc').write_text('x')
        v = settings.validate({'GAME_PAKS': str(paks), 'RETOC': str(retoc), 'FONT_PAK': str(font),
                               'MODS_DIR': str(paks)})
        self.assertTrue(v['GAME_PAKS'][0])
        self.assertTrue(v['FONT_PAK'][0])
        self.assertTrue(v['MODS_DIR'][0])
        self.assertEqual(set(v), set(settings.KEYS))
        if os.name != 'nt':
            self.assertFalse(v['RETOC'][0])
            retoc.chmod(retoc.stat().st_mode | stat.S_IXUSR)
            self.assertTrue(settings.validate({'RETOC': str(retoc)})['RETOC'][0])
        else:
            self.assertTrue(v['RETOC'][0])


if __name__ == '__main__':
    unittest.main()
