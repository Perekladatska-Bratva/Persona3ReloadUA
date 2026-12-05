import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev' / 'tools'))
from build.staging import prepare_staging  # noqa: E402


def make_tree(base: Path):
    root = base / 'project with spaces' / 'Проєкт'
    static = root / 'mod/static'
    font = static / 'P3R/Content/Xrd777/Font/F_Font.uasset'
    font.parent.mkdir(parents=True)
    font.write_bytes(b'font')
    build_root = root / 'build'
    build_root.mkdir()
    (root / 'mod/other.txt').write_text('x', encoding='utf-8')
    (root / 'elsewhere').mkdir()
    (root / 'elsewhere/keep.txt').write_text('keep', encoding='utf-8')
    return root, static, build_root


class Staging(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.static, self.build_root = make_tree(Path(self._tmp.name))

    def test_wipes_stale_files_and_copies_static(self):
        staging = self.build_root / 'staging'
        stale = staging / 'P3R/Content/old.uasset'
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b'old')
        n = prepare_staging(staging, self.static, self.build_root)
        self.assertFalse(stale.exists())
        self.assertEqual(n, 1)
        self.assertTrue((staging / 'P3R/Content/Xrd777/Font/F_Font.uasset').is_file())

    def test_creates_staging_when_absent(self):
        staging = self.build_root / 'staging'
        self.assertEqual(prepare_staging(staging, self.static, self.build_root), 1)

    def test_refuses_outside_build(self):
        with self.assertRaises(ValueError):
            prepare_staging(self.root / 'mod', self.static, self.build_root)
        self.assertTrue((self.root / 'mod/other.txt').exists())
        with self.assertRaises(ValueError):
            prepare_staging(self.build_root, self.static, self.build_root)
        with self.assertRaises(ValueError):
            prepare_staging(self.build_root / '..' / 'elsewhere', self.static, self.build_root)
        self.assertTrue((self.root / 'elsewhere/keep.txt').exists())

    def test_refuses_symlink_staging(self):
        (self.build_root / 'link').symlink_to(self.root / 'elsewhere')
        with self.assertRaises(ValueError):
            prepare_staging(self.build_root / 'link', self.static, self.build_root)
        self.assertTrue((self.root / 'elsewhere/keep.txt').exists())

    def test_refuses_symlink_parent(self):
        (self.build_root / 'linkdir').symlink_to(self.root / 'elsewhere')
        with self.assertRaises(ValueError):
            prepare_staging(self.build_root / 'linkdir' / 'staging', self.static, self.build_root)
        self.assertTrue((self.root / 'elsewhere/keep.txt').exists())

    def test_missing_static_is_an_error(self):
        staging = self.build_root / 'staging'
        staging.mkdir()
        (staging / 'a.txt').write_text('a', encoding='utf-8')
        with self.assertRaises(FileNotFoundError) as cm:
            prepare_staging(staging, self.root / 'mod/nostatic', self.build_root)
        self.assertIn('Немає mod/static', str(cm.exception))
        self.assertTrue((staging / 'a.txt').exists())  # nothing wiped

    def test_path_with_spaces_and_cyrillic(self):
        staging = self.build_root / 'staging'
        self.assertEqual(prepare_staging(staging, self.static, self.build_root), 1)
        self.assertTrue((staging / 'P3R/Content/Xrd777/Font/F_Font.uasset').is_file())

    def test_symlinked_build_root_with_resolved_staging(self):
        link_root = self.root / 'lnkroot'
        link_root.mkdir()
        real_build = link_root / 'real_build'
        real_build.mkdir()
        link_build = link_root / 'build'
        link_build.symlink_to(real_build)
        # staging resolved, build_root unresolved
        self.assertEqual(prepare_staging(real_build.resolve() / 'staging', self.static, link_build), 1)
        # staging via the symlink, build_root resolved
        self.assertEqual(prepare_staging(link_build / 'staging', self.static, real_build.resolve()), 1)
        self.assertTrue((real_build / 'staging/P3R/Content/Xrd777/Font/F_Font.uasset').is_file())

    def test_symlinked_build_root_still_rejects_escapes(self):
        link_root = self.root / 'lnkroot'
        link_root.mkdir()
        real_build = link_root / 'real_build'
        real_build.mkdir()
        link_build = link_root / 'build'
        link_build.symlink_to(real_build)
        (real_build / 'esc').symlink_to(self.root / 'elsewhere')
        for bad in (link_build / 'esc', link_build / 'esc' / 'staging', link_build,
                    link_build / '..' / 'x', self.root / 'elsewhere'):
            with self.assertRaises(ValueError):
                prepare_staging(bad, self.static, link_build)
        self.assertTrue((self.root / 'elsewhere/keep.txt').exists())

    def test_symlink_inside_static_is_copied_as_link(self):
        (self.static / 'P3R/lnk').symlink_to(self.root / 'elsewhere')
        staging = self.build_root / 'staging'
        prepare_staging(staging, self.static, self.build_root)
        self.assertTrue((staging / 'P3R/lnk').is_symlink())
        prepare_staging(staging, self.static, self.build_root)  # rewipe must not touch target
        self.assertTrue((self.root / 'elsewhere/keep.txt').exists())


if __name__ == '__main__':
    unittest.main()
