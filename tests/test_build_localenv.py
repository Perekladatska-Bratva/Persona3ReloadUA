import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev' / 'tools'))
from build import localenv, paths  # noqa: E402
from build.localenv import load_settings, parse_env_file  # noqa: E402
from build.paths import staging_dir  # noqa: E402


class LocalEnv(unittest.TestCase):
    def test_parses_comments_quotes_export_and_crlf(self):
        text = ('# c\r\nexport RETOC="/a b/retoc"\r\nGAME_PAKS=\'/g\'\r\n'
                '# FONT_PAK=/no\r\nP3R_PACK_TIMEOUT=900 # tail\r\n')
        self.assertEqual(parse_env_file(text), {
            'RETOC': '/a b/retoc', 'GAME_PAKS': '/g', 'P3R_PACK_TIMEOUT': '900'})

    def test_quoted_value_keeps_hash_and_no_substitution(self):
        self.assertEqual(parse_env_file('A="x # y"\nB=$HOME/z\n\n'),
                         {'A': 'x # y', 'B': '$HOME/z'})

    def test_precedence_env_over_file_over_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'config.local.env').write_text('RETOC=/file\nGAME_PAKS=/file-g\n', encoding='utf-8')
            s = load_settings(root, {'RETOC': '/env', 'UNRELATED': 'x', 'P3R_PACK_TIMEOUT': '5'})
            self.assertEqual(s['RETOC'], '/env')
            self.assertEqual(s['GAME_PAKS'], '/file-g')
            self.assertEqual(s['FONT_PAK'], str(root / 'dev/tools/iostore/fonts.pak'))
            self.assertEqual(s['P3R_PACK_TIMEOUT'], '5')
            self.assertNotIn('UNRELATED', s)

    def test_missing_file_gives_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            s = load_settings(root, {})
            self.assertEqual(set(s), {'RETOC', 'GAME_PAKS', 'FONT_PAK'})
            self.assertEqual(s['FONT_PAK'], str(root / 'dev/tools/iostore/fonts.pak'))
            self.assertIn('Steam/steamapps/common/P3R/P3R/Content/Paks', s['GAME_PAKS'].replace('\\', '/'))
            self.assertTrue(s['RETOC'].replace('\\', '/').startswith(str(root).replace('\\', '/')))

    def test_module_defaults(self):
        self.assertEqual(set(localenv.DEFAULTS), {'RETOC', 'GAME_PAKS', 'FONT_PAK'})

    def test_staging_override_must_stay_inside_build(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaises(ValueError):
                staging_dir({'P3R_STAGING': '/tmp/x'}, root)
            with self.assertRaises(ValueError):
                staging_dir({'P3R_STAGING': str(root / 'build/../mod')}, root)
            r = root.resolve()
            self.assertEqual(staging_dir({}, root), r / 'build/staging')
            self.assertEqual(staging_dir({'P3R_STAGING': str(root / 'build/alt')}, root),
                             r / 'build/alt')
            self.assertEqual(staging_dir({'P3R_STAGING': 'build/x'}, root), r / 'build/x')

    def test_staging_symlink_escape_rejected(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            root = Path(d)
            (root / 'build').mkdir()
            try:
                (root / 'build/link').symlink_to(out, target_is_directory=True)
            except OSError:
                self.skipTest('symlinks unavailable')
            with self.assertRaises(ValueError):
                staging_dir({'P3R_STAGING': str(root / 'build/link')}, root)

    def test_closing_quote_ends_value_and_trailing_comment_ignored(self):
        self.assertEqual(parse_env_file('A="x" # c\nB=\'y z\' tail\n'), {'A': 'x', 'B': 'y z'})

    def test_constants(self):
        self.assertEqual(paths.ROOT, ROOT)
        self.assertEqual(paths.BUILD_ROOT, ROOT / 'build')
        self.assertEqual(paths.STATIC, ROOT / 'mod/static')


if __name__ == '__main__':
    unittest.main()
