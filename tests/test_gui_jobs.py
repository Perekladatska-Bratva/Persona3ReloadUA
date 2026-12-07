import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from core import jobs  # noqa: E402
import backend  # noqa: E402


def git(root, *args):
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                   check=True, capture_output=True)


class JobsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_parse_line(self):
        self.assertEqual(jobs.parse_line('@@P3R {"event":"stage","n":1}\n'), {'event': 'stage', 'n': 1})
        self.assertIsNone(jobs.parse_line('plain log'))
        self.assertIsNone(jobs.parse_line('@@P3R {broken'))
        self.assertIsNone(jobs.parse_line('@@P3R [1]'))
        self.assertIsNone(jobs.parse_line(' @@P3R {"a":1}'))
        self.assertIsNone(jobs.parse_line('@@P3R{"a":1}'))
        self.assertEqual(jobs.parse_line('@@P3R {"a":1}\r\n'), {'a': 1})

    def test_full_build_command(self):
        script = str(self.root / 'dev/tools/build/build_mod.py')
        self.assertEqual(jobs.full_build_command(self.root, partial=False, convert_png=False),
                         [sys.executable, '-u', script, '--json-events', '--skip-png'])
        self.assertEqual(jobs.full_build_command(self.root, partial=False, convert_png=True)[-1], '--convert-png')
        c = jobs.full_build_command(self.root, partial=True, convert_png=True)
        self.assertEqual(c[-1], '--partial')
        self.assertNotIn('--convert-png', c)

    def test_texture_publish_command(self):
        root = Path('/repo')
        cmd = jobs.texture_publish_command(root, ['A/b.dds', 'C/d.dds'])
        self.assertEqual(cmd, [sys.executable, '-u', str(root / 'dev/tools/dds_l10n/texture_cache.py'),
                               'publish', '--json-events', 'A/b.dds', 'C/d.dds'])

    def test_texture_test_command_job_file(self):
        png = self.root / 'a.png'
        png.write_bytes(b'x')
        settings = {'RETOC': '/r', 'GAME_PAKS': '/g', 'FONT_PAK': '/f.pak'}
        cmd, path = jobs.texture_test_command(self.root, settings, {'Xrd777/A.dds': png}, True)
        self.assertEqual(cmd, [sys.executable, '-u', str(self.root / 'dev/gui/backend.py'), str(path)])
        self.assertEqual(path.parent, self.root / 'build/gui-jobs')
        self.assertRegex(path.name, r'^\d{8}-\d{6}-[0-9a-f]{4}\.json$')
        job = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(job['mode'], 'textures')
        self.assertEqual(job['textures'], {'Xrd777/A.dds': str(png)})
        self.assertTrue(job['allow_texture_resize'])
        self.assertEqual((job['retoc'], job['game_paks'], job['font_pak']), ('/r', '/g', '/f.pak'))
        _, path2 = jobs.texture_test_command(self.root, settings, {'Xrd777/A.dds': png}, False)
        self.assertNotEqual(path, path2)

    def test_job_accepted_by_backend_preflight(self):
        (self.root / 'dev/tools/dds_l10n/source/Xrd777').mkdir(parents=True)
        (self.root / 'dev/tools/dds_l10n/source/Xrd777/A.uasset').write_bytes(b'')
        paks = self.root / 'paks'
        paks.mkdir()
        (paks / 'pakchunk0.utoc').write_bytes(b'')
        retoc, font = self.root / 'retoc', self.root / 'f.pak'
        retoc.write_bytes(b'')
        font.write_bytes(b'')
        png = self.root / 'a.png'
        png.write_bytes(b'x')
        _, path = jobs.texture_test_command(
            self.root, {'RETOC': str(retoc), 'GAME_PAKS': str(paks), 'FONT_PAK': str(font)},
            {'Xrd777/A.dds': png}, False)
        job = json.loads(path.read_text(encoding='utf-8'))
        with mock.patch.object(backend.subprocess, 'run') as run:
            run.return_value = mock.Mock(returncode=1, stdout='')
            self.assertEqual(backend.preflight(job), self.root.resolve())
        env = backend.environment(job)
        self.assertEqual(env['RETOC'], str(retoc))

    def test_uncommitted_textures(self):
        git(self.root, 'init', '-q')
        (self.root / 'texture/dds').mkdir(parents=True)
        (self.root / 'texture/dds/old name.dds').write_bytes(b'1' * 50)
        (self.root / 'texture/dds/keep.dds').write_bytes(b'2')
        (self.root / 'other.txt').write_text('x')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', 'i')
        self.assertEqual(jobs.uncommitted_textures(self.root), [])
        (self.root / 'texture/dds/keep.dds').write_bytes(b'3')
        (self.root / 'texture/dds/new.dds').write_bytes(b'4')
        (self.root / 'other.txt').write_text('y')
        git(self.root, 'mv', 'texture/dds/old name.dds', 'texture/dds/renamed.dds')
        self.assertEqual(sorted(jobs.uncommitted_textures(self.root)),
                         ['texture/dds/keep.dds', 'texture/dds/new.dds', 'texture/dds/renamed.dds'])

    def test_uncommitted_textures_new_directory(self):
        git(self.root, 'init', '-q')
        (self.root / 'texture').mkdir()
        (self.root / 'texture/a.dds').write_bytes(b'1')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', 'i')
        d = self.root / 'texture/dds/нова'
        d.mkdir(parents=True)
        (d / 'ф айл.dds').write_bytes(b'x')
        self.assertEqual(jobs.uncommitted_textures(self.root), ['texture/dds/нова/ф айл.dds'])

    def test_uncommitted_textures_unavailable(self):
        with mock.patch.object(jobs.subprocess, 'run', side_effect=FileNotFoundError):
            self.assertIsNone(jobs.uncommitted_textures(self.root))
        with mock.patch.object(jobs.subprocess, 'run',
                               side_effect=subprocess.TimeoutExpired('git', 60)):
            self.assertIsNone(jobs.uncommitted_textures(self.root))
        # не репозиторій (код 128)
        self.assertIsNone(jobs.uncommitted_textures(self.root / 'nonexistent'))

    def _mod(self, name, files=('a.pak', 'a.utoc', 'a.ucas')):
        m = self.root / 'dist' / name / 'mod'
        m.mkdir(parents=True)
        for f in files:
            (m / f).write_bytes(b'')
        return m

    def test_latest_mod_dir(self):
        self.assertIsNone(jobs.latest_mod_dir(self.root))
        self._mod('20260101-000000')
        newest = self._mod('20260102-000000')
        self._mod('20260103-000000.pending')
        self._mod('20260104-000000', files=('a.pak',))
        self.assertEqual(jobs.latest_mod_dir(self.root), newest)
        n2 = self._mod('20260102-000000-2')
        self.assertEqual(jobs.latest_mod_dir(self.root), n2)
        n10 = self._mod('20260102-000000-10')
        self._mod('20260102-000000-9')
        self.assertEqual(jobs.latest_mod_dir(self.root), n10)
        self._mod('garbage')
        n5 = self._mod('20260102-000005')
        self.assertEqual(jobs.latest_mod_dir(self.root), n5)


if __name__ == '__main__':
    unittest.main()
