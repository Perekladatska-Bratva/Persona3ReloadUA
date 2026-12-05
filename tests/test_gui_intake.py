import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'dev/gui'))
from core import intake  # noqa: E402
from core.catalog import TextureRow  # noqa: E402
from PIL import Image  # noqa: E402

REL = 'Xrd777/UI/T_UI_Battle_02_texture.dds'


def row(rel=REL, size=(8, 4)):
    return TextureRow(rel, str(Path(rel).parent), 'BC7', size, 'PNG', 'unknown',
                      'untested', None, '', '', '', None, None, None)


def png(path, size=(8, 4), color=(1, 2, 3, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGBA', size, color).save(path)
    return path


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.addCleanup(self._td.cleanup)

    def test_exact_and_case_insensitive(self):
        a = self.tmp/'T_UI_Battle_02_texture.png'
        b = self.tmp/'t_ui_battle_02_TEXTURE.PNG'
        r = intake.match([a, b], [row()])
        self.assertEqual(r.matched, {a: REL, b: REL})
        self.assertEqual((r.ambiguous, r.unmatched), ({}, []))

    def test_dds_accepted_other_ext_unmatched(self):
        a = self.tmp/'T_UI_Battle_02_texture.dds'
        p = self.tmp/'T_UI_Battle_02_texture.psd'
        r = intake.match([a, p], [row()])
        self.assertEqual(r.matched, {a: REL})
        self.assertEqual(r.unmatched, [p])

    def test_no_fuzzy(self):
        p = self.tmp/'T_UI_Battle_02_texture (1).png'
        r = intake.match([p], [row()])
        self.assertEqual(r.unmatched, [p])
        self.assertEqual(r.matched, {})

    def test_ambiguous(self):
        rows = [row(), row('Xrd777/Other/T_UI_Battle_02_texture.dds')]
        p = self.tmp/'T_UI_Battle_02_texture.png'
        r = intake.match([p], rows)
        self.assertEqual(r.ambiguous, {p: [rows[0].rel, rows[1].rel]})
        self.assertEqual((r.matched, r.unmatched), ({}, []))

    def test_size_warning(self):
        p = png(self.tmp/'a.png', (8, 4))
        self.assertIsNone(intake.size_warning(p, row(size=(8, 4))))
        self.assertIsNone(intake.size_warning(p, row(size=None)))
        w = intake.size_warning(p, row(size=(16, 8)))
        self.assertIn('8x4', w)
        self.assertIn('16x8', w)

    def test_size_warning_unreadable(self):
        p = self.tmp/'bad.png'
        p.write_bytes(b'not an image')
        self.assertIn('не вдалося прочитати', intake.size_warning(p, row()))

    def test_save_new_png(self):
        src = png(self.tmp/'in.png')
        root = self.tmp/'repo'
        root.mkdir()
        t = intake.save_to_repo(root, REL, src)
        self.assertEqual(t, root/'texture/png/Xrd777/UI/T_UI_Battle_02_texture.png')
        self.assertEqual(t.read_bytes(), src.read_bytes())
        self.assertFalse((root/'workspace/backups').exists())
        self.assertEqual([x.name for x in t.parent.iterdir()], [t.name])

    def test_save_dds(self):
        src = self.tmp/'in.dds'
        src.write_bytes(b'DDS data')
        root = self.tmp/'repo'
        t = intake.save_to_repo(root, REL, src)
        self.assertEqual(t, root/'texture/dds'/REL)
        self.assertEqual(t.read_bytes(), b'DDS data')

    def test_backup_on_replace(self):
        root = self.tmp/'repo'
        old = png(root/'texture/png/Xrd777/UI/T_UI_Battle_02_texture.png', color=(9, 9, 9, 255))
        old_bytes = old.read_bytes()
        src = png(self.tmp/'in.png')
        t = intake.save_to_repo(root, REL, src)
        self.assertEqual(t.read_bytes(), src.read_bytes())
        baks = list((root/'workspace/backups').glob(
            '*/texture/png/Xrd777/UI/T_UI_Battle_02_texture.png'))
        self.assertEqual(len(baks), 1)
        self.assertEqual(baks[0].read_bytes(), old_bytes)
        self.assertRegex(baks[0].parents[4].name, r'^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$')

    def test_identical_no_backup(self):
        root = self.tmp/'repo'
        src = png(self.tmp/'in.png')
        intake.save_to_repo(root, REL, src)
        intake.save_to_repo(root, REL, src)
        self.assertFalse((root/'workspace/backups').exists())

    def test_refuses_bad_rel(self):
        src = png(self.tmp/'in.png')
        for bad in ('/abs/x.dds', '../x.dds', 'a/../../x.dds', 'a/x.png', 'a/x'):
            with self.assertRaises(ValueError, msg=bad):
                intake.save_to_repo(self.tmp, bad, src)

    def test_refuses_bad_src_ext(self):
        src = self.tmp/'in.psd'
        src.write_bytes(b'x')
        with self.assertRaises(ValueError):
            intake.save_to_repo(self.tmp, REL, src)


if __name__ == '__main__':
    unittest.main()
