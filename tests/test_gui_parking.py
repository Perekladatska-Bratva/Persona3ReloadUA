import errno
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
from core import parking  # noqa: E402

_real_replace = os.replace


def _is_tmp(src):
    return re.search(r'\.p3rua-part(-\d+)?$', str(src)) is not None


def _exdev_replace(src, dst, *a, **k):
    """Імітує інший диск для переміщення файлів (не для службових .tmp/.part)."""
    if str(src).endswith('.tmp') or _is_tmp(src):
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

    def test_user_part_files_survive_roundtrip(self):
        files = {'a.pak': b'AAA', 'Mod.zip.part': b'USERDATA', 'a.pak.p3rua-part': b'X'}
        for rel, d in files.items():
            (self.mods / rel).write_bytes(d)
        for patch in (None, _exdev_replace):
            if patch:
                with mock.patch('os.replace', patch):
                    parking.install_test(self.root, self.mods, self.mod)
                    parking.remove_test(self.root)
            else:
                parking.install_test(self.root, self.mods, self.mod)
                parking.remove_test(self.root)
            self.assertEqual(self._snapshot(), files)

    def test_corrupt_state_gives_clear_error(self):
        sp = self.root / 'workspace/parked-mod/state.json'
        sp.parent.mkdir(parents=True)
        sp.write_text('{broken', encoding='utf-8')
        for call in (lambda: parking.state(self.root),
                     lambda: parking.install_test(self.root, self.mods, self.mod),
                     lambda: parking.remove_test(self.root),
                     lambda: parking.install_full(self.root, self.mods, self.mod)):
            with self.assertRaises(RuntimeError) as cm:
                call()
            self.assertIn('state.json', str(cm.exception))
        self.assertEqual(sp.read_text(encoding='utf-8'), '{broken')

    def test_symlinks_in_mods_are_refused(self):
        (self.mods / 'real.pak').write_bytes(b'R')
        os.symlink(self.mods / 'real.pak', self.mods / 'link.pak')
        with self.assertRaises(RuntimeError) as cm:
            parking.install_test(self.root, self.mods, self.mod)
        self.assertIn('link.pak', str(cm.exception))
        self.assertIsNone(parking.state(self.root))
        self.assertEqual((self.mods / 'real.pak').read_bytes(), b'R')


class _Crash(BaseException):
    pass


SCENARIOS = {
    'plain': lambda mod: {'a.pak': b'AAA', 'sub/c.ucas': b'CCC'},
    'same_name_diff': lambda mod: {'a.pak': b'AAA', parking.MOD_NAMES[0]: b'OLD0',
                                   'sub/' + parking.MOD_NAMES[1]: b'OLD1'},
    'user_part_files': lambda mod: {'a.pak': b'AAA', 'Mod.zip.part': b'USERDATA',
                                    'a.pak.part': b'P1', 'sub/b.pak.p3rua-part': b'PATH',
                                    'a.pak.p3rua-part': b'PATH2',
                                    parking.MOD_NAMES[0] + '.part': b'P2',
                                    parking.MOD_NAMES[0] + '.p3rua-part': b'P3'},
    'same_name_identical': lambda mod: {n: (mod / n).read_bytes() for n in parking.MOD_NAMES}
                                       | {'sub/x.pak': b'X'},
}


class CrashMatrixTests(unittest.TestCase):
    def _env(self, scenario):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        root, mods, mod = base / 'repo', base / 'game' / '~mods', base / 'build'
        for d in (root, mods, mod):
            d.mkdir(parents=True)
        for n in parking.MOD_NAMES:
            (mod / n).write_bytes(b'TEST-' + n.encode())
        files = SCENARIOS[scenario](mod)
        for rel, data in files.items():
            (mods / rel).parent.mkdir(parents=True, exist_ok=True)
            (mods / rel).write_bytes(data)
        return root, mods, mod, files

    @staticmethod
    def _snap(mods):
        return {p.relative_to(mods).as_posix(): p.read_bytes() for p in mods.rglob('*') if p.is_file()}

    def _run(self, fn, crash_at, exdev):
        """Виконує fn; кидає _Crash на операції №crash_at. Повертає (к-сть операцій, crashed)."""
        cnt = {'n': 0}

        def tick():
            cnt['n'] += 1
            if crash_at is not None and cnt['n'] == crash_at:
                raise _Crash()

        def replace(src, dst, *a, **k):
            tick()
            if exdev and not (str(src).endswith('.tmp') or _is_tmp(src)):
                raise OSError(errno.EXDEV, 'xdev')
            return _real_replace(src, dst, *a, **k)

        real_copy, real_unlink = parking.shutil.copy2, Path.unlink

        def copy(*a, **k):
            tick()
            return real_copy(*a, **k)

        def unlink(self, *a, **k):
            tick()
            return real_unlink(self, *a, **k)

        crashed = False
        with mock.patch('os.replace', replace), mock.patch('shutil.copy2', copy), \
                mock.patch.object(Path, 'unlink', unlink):
            try:
                fn()
            except _Crash:
                crashed = True
        return cnt['n'], crashed

    def _finish(self, root, mods, files):
        for _ in range(2):  # повторний запуск після відновлення теж безпечний
            if parking.state(root) is not None:
                parking.remove_test(root)
        self.assertIsNone(parking.state(root))
        self.assertEqual(self._snap(mods), files)

    def test_crash_in_install_at_every_operation(self):
        for scenario in SCENARIOS:
            for exdev in (False, True):
                root, mods, mod, files = self._env(scenario)
                total, _ = self._run(lambda: parking.install_test(root, mods, mod), None, exdev)
                self.assertGreater(total, 5)
                for n in range(1, total + 1):
                    with self.subTest(scenario=scenario, exdev=exdev, crash_at=n):
                        root, mods, mod, files = self._env(scenario)
                        _, crashed = self._run(lambda: parking.install_test(root, mods, mod), n, exdev)
                        self.assertTrue(crashed)
                        self._finish(root, mods, files)
                        # після відновлення можна встановити знову
                        parking.install_test(root, mods, mod)
                        parking.remove_test(root)
                        self.assertEqual(self._snap(mods), files)

    def test_crash_in_remove_at_every_operation(self):
        for scenario in SCENARIOS:
            for exdev in (False, True):
                root, mods, mod, files = self._env(scenario)
                parking.install_test(root, mods, mod)
                total, _ = self._run(lambda: parking.remove_test(root), None, exdev)
                self.assertGreater(total, 2)
                for n in range(1, total + 1):
                    with self.subTest(scenario=scenario, exdev=exdev, crash_at=n):
                        root, mods, mod, files = self._env(scenario)
                        parking.install_test(root, mods, mod)
                        _, crashed = self._run(lambda: parking.remove_test(root), n, exdev)
                        self.assertTrue(crashed)
                        self._finish(root, mods, files)


if __name__ == '__main__':
    unittest.main()
