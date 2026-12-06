import json
import os
import sys
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/tools/dds_l10n'))
import readiness  # noqa: E402
from readiness import Effective, Record, clear, effective, is_ready, load, mark, migrate, save  # noqa: E402

REL = 'A/T.dds'


def make(root, dds=b'dds', png=b'png'):
    d = root / 'texture/dds' / REL
    d.parent.mkdir(parents=True, exist_ok=True)
    d.write_bytes(dds)
    if png is not None:
        p = root / 'texture/png/A/T.png'
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(png)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def legacy(self):
        p = self.root / readiness.LEGACY
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            'B/X.dds': {'dds_sha256': 'a', 'png_sha256': 'b', 'review': 'confirmed-in-game'},
            'A/Y.dds': {'dds_sha256': 'c', 'png_sha256': None, 'review': 'confirmed-in-game'},
        }), encoding='utf-8')

    def test_migrates_legacy_records_as_ready(self):
        self.legacy()
        records = load(self.root)
        self.assertEqual(set(records), {'B/X.dds', 'A/Y.dds'})
        for r in records.values():
            self.assertEqual((r.status, r.by), ('ready', 'migrated'))
        self.assertIsNone(records['A/Y.dds'].png_sha256)
        self.assertFalse((self.root / readiness.READINESS).exists())

    def test_migrate_writes_file_and_removes_legacy(self):
        self.legacy()
        self.assertEqual(migrate(self.root), 2)
        self.assertFalse((self.root / readiness.LEGACY).exists())
        text = (self.root / readiness.READINESS).read_text(encoding='utf-8')
        self.assertTrue(text.endswith('\n'))
        data = json.loads(text)
        self.assertEqual(list(data), sorted(data))
        self.assertEqual(text, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        self.assertEqual(set(data['A/Y.dds']), {'status', 'dds_sha256', 'png_sha256', 'by', 'at', 'note'})
        with self.assertRaises(FileExistsError):
            migrate(self.root)

    def test_png_change_resets_with_previous(self):
        make(self.root)
        mark(self.root, [REL], 'ready', by='x')
        self.assertTrue(is_ready(self.root, REL, load(self.root)))
        (self.root / 'texture/png/A/T.png').write_bytes(b'new')  # same size as b'png'
        self.assertEqual(effective(self.root, REL, load(self.root)), Effective('untested', 'ready', ANY))

    def test_dds_change_resets(self):
        make(self.root)
        mark(self.root, [REL], 'tested', by='x')
        (self.root / 'texture/dds' / REL).write_bytes(b'other')
        self.assertEqual(effective(self.root, REL, load(self.root)), Effective('untested', 'tested', ANY))

    def test_removed_png_keeps_status(self):
        make(self.root)
        mark(self.root, [REL], 'ready', by='x')
        (self.root / 'texture/png/A/T.png').unlink()
        self.assertEqual(effective(self.root, REL, load(self.root)).status, 'ready')

    def test_png_added_after_mark_without_png_resets(self):
        make(self.root, png=None)
        mark(self.root, [REL], 'ready', by='x')
        make(self.root)
        self.assertEqual(effective(self.root, REL, load(self.root)), Effective('untested', 'ready', ANY))

    def test_no_record_is_untested(self):
        make(self.root)
        self.assertEqual(effective(self.root, REL, {}), Effective('untested', None, None))

    def test_mark_validates_whole_selection_first(self):
        make(self.root)
        with self.assertRaises(FileNotFoundError):
            mark(self.root, [REL, 'A/Missing.dds'], 'ready', by='x')
        self.assertFalse((self.root / readiness.READINESS).exists())

    def test_mark_rejects_untested_and_bad_paths(self):
        make(self.root)
        with self.assertRaises(ValueError):
            mark(self.root, [REL], 'untested', by='x')
        for bad in ('../x.dds', '/abs/x.dds', 'A/T.png'):
            with self.assertRaises(ValueError):
                mark(self.root, [bad], 'ready', by='x')

    def test_mark_records_and_clear(self):
        make(self.root)
        self.assertEqual(mark(self.root, [REL], 'ready', by='me', note='ok'), 1)
        r = load(self.root)[REL]
        self.assertEqual((r.status, r.by, r.note), ('ready', 'me', 'ok'))
        self.assertEqual(r.dds_sha256, readiness.digest(self.root / 'texture/dds' / REL))
        self.assertEqual(clear(self.root, [REL, 'nope.dds']), 1)
        self.assertEqual(load(self.root), {})

    def _pair(self):
        png = self.root / 'texture/png/A/T.png'
        return (readiness.digest(self.root / 'texture/dds' / REL),
                readiness.digest(png) if png.is_file() else None)

    def test_mark_expected_records_exactly_given_hashes(self):
        make(self.root)
        pair = self._pair()
        self.assertEqual(mark(self.root, [REL], 'ready', by='me', expected={REL: pair}), 1)
        r = load(self.root)[REL]
        self.assertEqual((r.dds_sha256, r.png_sha256), pair)
        self.assertTrue(is_ready(self.root, REL, load(self.root)))

    def test_mark_expected_rejects_png_changed_after_publish(self):
        make(self.root, png=b'png-1')
        pair = self._pair()
        make(self.root, png=b'png-2')   # художник зберіг PNG між публікацією й позначкою
        with self.assertRaises(RuntimeError) as ctx:
            mark(self.root, [REL], 'ready', by='me', expected={REL: pair})
        self.assertIn('змінився', str(ctx.exception))
        self.assertFalse((self.root / readiness.READINESS).exists())

    def test_mark_expected_rejects_dds_change_and_writes_nothing_for_any(self):
        make(self.root, dds=b'dds-1')
        other = self.root / 'texture/dds/B/U.dds'
        other.parent.mkdir(parents=True)
        other.write_bytes(b'u')
        save(self.root, {'B/U.dds': Record('tested', 'old', None, 'x', 't')})
        before = (self.root / readiness.READINESS).read_bytes()
        pair = self._pair()
        make(self.root, dds=b'dds-2')
        with self.assertRaises(RuntimeError):
            mark(self.root, ['B/U.dds', REL], 'ready', by='me',
                 expected={REL: pair, 'B/U.dds': (readiness.digest(other), None)})
        self.assertEqual((self.root / readiness.READINESS).read_bytes(), before)

    def test_mark_expected_png_appeared_or_vanished(self):
        make(self.root, png=None)
        no_png = self._pair()
        make(self.root)   # з'явився PNG
        with self.assertRaises(RuntimeError):
            mark(self.root, [REL], 'tested', by='me', expected={REL: no_png})
        with self.assertRaises(RuntimeError):   # очікували PNG, а його вже немає
            (self.root / 'texture/png/A/T.png').unlink()
            mark(self.root, [REL], 'tested', by='me', expected={REL: (no_png[0], 'abc')})
        self.assertFalse((self.root / readiness.READINESS).exists())

    def test_mark_expected_must_cover_selection(self):
        make(self.root)
        with self.assertRaises(ValueError):
            mark(self.root, [REL], 'ready', by='me', expected={})

    def test_save_load_roundtrip(self):
        rec = {REL: Record('tested', 'h', None, 'u', '2026-01-01T00:00:00', 'n')}
        save(self.root, rec)
        self.assertEqual(load(self.root), rec)

    def test_corrupt_json_raises(self):
        p = self.root / readiness.READINESS
        p.parent.mkdir(parents=True)
        p.write_text('{oops', encoding='utf-8')
        with self.assertRaises(ValueError):
            load(self.root)

    def test_same_size_rewrite_returns_new_hash(self):
        f = self.root / 'f.bin'
        f.write_bytes(b'aaaa')
        d1 = readiness.digest(f)
        f.write_bytes(b'bbbb')
        self.assertNotEqual(readiness.digest(f), d1)

    def test_old_mtime_file_is_memoized(self):
        f = self.root / 'f.bin'
        f.write_bytes(b'aaaa')
        past = time.time() - 3600
        os.utime(f, (past, past))
        d1 = readiness.digest(f)
        self.assertIn(d1, readiness._DIGESTS.values())
        calls = []
        orig = readiness._hash_file
        readiness._hash_file = lambda p: calls.append(p) or orig(p)
        try:
            self.assertEqual(readiness.digest(f), d1)
        finally:
            readiness._hash_file = orig
        self.assertEqual(calls, [])

    def test_recent_file_is_not_stored(self):
        f = self.root / 'f.bin'
        f.write_bytes(b'cccc')
        d = readiness.digest(f)
        self.assertNotIn(d, readiness._DIGESTS.values())


if __name__ == '__main__':
    unittest.main()
