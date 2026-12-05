import errno
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from core import parking  # noqa: E402

_real_replace = os.replace


def _exdev_replace(src, dst, *a, **k):
    """Імітує інший диск для переміщення файлів (не для службових .tmp/.part)."""
    if str(src).endswith(('.tmp', '.part')):
        return _real_replace(src, dst, *a, **k)
    raise OSError(errno.EXDEV, 'Invalid cross-device link')


class ParkingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.root = base / 'repo'
        self.mods = base / 'game' / '~mods'
        self.mod = base / 'build'
        self.root.mkdir()
        self.mods.mkdir(parents=True)
        self.mod.mkdir()
        for n in parking.MOD_NAMES:
            (self.mod / n).write_bytes(b'TEST-' + n.encode())

    def _user_files(self):
        files = {'a.pak': b'AAA', 'b.utoc': b'BBB', 'sub/c.ucas': b'CCC'}
        for rel, data in files.items():
            p = self.mods / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        return files

    def _snapshot(self):
        return {p.relative_to(self.mods).as_posix(): p.read_bytes()
                for p in self.mods.rglob('*') if p.is_file()}

    def test_install_and_remove_roundtrip_restores_exact_bytes(self):
        files = self._user_files()
        st = parking.install_test(self.root, self.mods, self.mod)
        self.assertEqual(st['phase'], 'installed')
        self.assertEqual(sorted(self._snapshot()), sorted(parking.MOD_NAMES))
        self.assertEqual(parking.state(self.root)['phase'], 'installed')
        parking.remove_test(self.root)
        self.assertEqual(self._snapshot(), files)
        self.assertIsNone(parking.state(self.root))
        self.assertFalse((self.root / 'workspace/parked-mod/state.json').exists())

    def test_install_refuses_when_already_parked(self):
        self._user_files()
        parking.install_test(self.root, self.mods, self.mod)
        with self.assertRaises(RuntimeError):
            parking.install_test(self.root, self.mods, self.mod)

    def test_remove_refuses_if_test_file_changed(self):
        files = self._user_files()
        parking.install_test(self.root, self.mods, self.mod)
        changed = self.mods / parking.MOD_NAMES[0]
        changed.write_bytes(b'user edited')
        before = self._snapshot()
        park_dir = Path(parking.state(self.root)['park_dir'])
        parked_before = sorted(p.name for p in park_dir.rglob('*') if p.is_file())
        with self.assertRaises(RuntimeError) as cm:
            parking.remove_test(self.root)
        self.assertIn(parking.MOD_NAMES[0], str(cm.exception))
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(sorted(p.name for p in park_dir.rglob('*') if p.is_file()), parked_before)
        self.assertIsNotNone(parking.state(self.root))
        self.assertEqual(len(files), 3)

    def test_recovery_from_crash_mid_parking(self):
        files = {'a.pak': b'AAA', 'b.utoc': b'BBB'}
        for rel, d in files.items():
            (self.mods / rel).write_bytes(d)
        calls = {'n': 0}
        real_move = parking._move

        def crashing(src, dst):
            calls['n'] += 1
            if calls['n'] == 2:
                raise KeyboardInterrupt('kill')
            return real_move(src, dst)

        with mock.patch.object(parking, '_move', crashing):
            with self.assertRaises(KeyboardInterrupt):
                parking.install_test(self.root, self.mods, self.mod)
        st = parking.state(self.root)
        self.assertEqual(st['phase'], 'parking')
        self.assertEqual(len(list(self.mods.iterdir())), 1)  # один ще на місці
        parking.remove_test(self.root)
        self.assertEqual(self._snapshot(), files)
        self.assertIsNone(parking.state(self.root))

    def test_cross_device_move_copies_verifies_then_deletes(self):
        files = self._user_files()
        with mock.patch('os.replace', _exdev_replace):
            parking.install_test(self.root, self.mods, self.mod)
            self.assertEqual(sorted(self._snapshot()), sorted(parking.MOD_NAMES))
            park_dir = Path(parking.state(self.root)['park_dir'])
            parked = {p.relative_to(park_dir).as_posix(): p.read_bytes()
                      for p in park_dir.rglob('*') if p.is_file()}
            self.assertEqual(parked, files)
            parking.remove_test(self.root)
        self.assertEqual(self._snapshot(), files)

    def test_cross_device_corrupt_copy_keeps_source(self):
        (self.mods / 'a.pak').write_bytes(b'AAA')
        real_copy = parking.shutil.copy2

        def bad_copy(s, d, *a, **k):
            real_copy(s, d, *a, **k)
            Path(d).write_bytes(b'XXX')

        with mock.patch('os.replace', _exdev_replace), \
                mock.patch.object(parking.shutil, 'copy2', bad_copy):
            with self.assertRaises(RuntimeError):
                parking.install_test(self.root, self.mods, self.mod)
        self.assertEqual((self.mods / 'a.pak').read_bytes(), b'AAA')

    def test_empty_mods_dir_parks_nothing(self):
        st = parking.install_test(self.root, self.mods, self.mod)
        self.assertEqual(st['parked'], [])
        parking.remove_test(self.root)
        self.assertEqual(self._snapshot(), {})

    def test_missing_mods_dir_raises(self):
        with self.assertRaises(FileNotFoundError):
            parking.install_test(self.root, self.mods / 'nope', self.mod)
        self.assertIsNone(parking.state(self.root))

    def test_remove_conflict_with_new_user_file_stops(self):
        self._user_files()
        parking.install_test(self.root, self.mods, self.mod)
        (self.mods / 'a.pak').write_bytes(b'NEW')
        with self.assertRaises(RuntimeError) as cm:
            parking.remove_test(self.root)
        self.assertIn('a.pak', str(cm.exception))
        self.assertEqual((self.mods / 'a.pak').read_bytes(), b'NEW')
        self.assertIsNotNone(parking.state(self.root))
        self.assertTrue(all((self.mods / n).exists() for n in parking.MOD_NAMES))

    def test_same_name_user_file_is_parked_and_restored(self):
        n = parking.MOD_NAMES[0]
        (self.mods / n).write_bytes(b'OLD RELEASE')
        parking.install_test(self.root, self.mods, self.mod)
        parking.remove_test(self.root)
        self.assertEqual(self._snapshot(), {n: b'OLD RELEASE'})

    def test_mods_listing(self):
        self._user_files()
        self.assertEqual(parking.mods_listing(self.mods), ['a.pak', 'b.utoc', 'sub/c.ucas'])

    def test_install_full_backs_up_and_refuses_while_parked(self):
        files = self._user_files()
        backup = parking.install_full(self.root, self.mods, self.mod)
        self.assertEqual({p.relative_to(backup / 'mods').as_posix(): p.read_bytes()
                          for p in (backup / 'mods').rglob('*') if p.is_file()}, files)
        for n in parking.MOD_NAMES:
            self.assertEqual((self.mods / n).read_bytes(), (self.mod / n).read_bytes())
        self.assertEqual(backup.parent, self.root / 'workspace/backups')
        self.assertIsNone(parking.state(self.root))
        parking.install_test(self.root, self.mods, self.mod)
        with self.assertRaises(RuntimeError):
            parking.install_full(self.root, self.mods, self.mod)


if __name__ == '__main__':
    unittest.main()
