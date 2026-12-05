"""Тести Qt-незалежної логіки вкладки «Тест текстур» (dev/gui/ui/texture_logic.py)."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev/gui'))
sys.path.insert(0, str(ROOT / 'tests'))
from core import catalog, intake  # noqa: E402
from ui import texture_logic as tl  # noqa: E402
from test_gui_catalog import make_dds, make_png, make_template  # noqa: E402
import readiness  # noqa: E402


def row(rel='A/B/x.dds', **kw):
    base = dict(rel=rel, folder=str(Path(rel).parent), fmt='BC7', size=(8, 4), source='DDS',
                dds_state='no-png', status='untested', previous=None, by='', at='', note='',
                png=None, dds=Path('/r/texture/dds') / rel, override=None)
    base.update(kw)
    return catalog.TextureRow(**base)


class TextTests(unittest.TestCase):
    def test_status_reset(self):
        self.assertEqual(tl.status_text(row()), 'untested')
        r = row(previous='ready')
        self.assertEqual(tl.status_text(r), 'untested (скинуто)')
        self.assertIn('було ready', tl.reset_reason(r))
        self.assertIn(('Причина скидання', tl.reset_reason(r)), tl.details(r))
        self.assertNotIn('Причина скидання', [k for k, _ in tl.details(row())])

    def test_dds_labels(self):
        self.assertEqual([tl.dds_text(c) for c in tl.DDS_STATES],
                         ['актуальний', 'застарів', 'немає', '—', 'невідомо'])

    def test_marked_text(self):
        self.assertEqual(tl.marked_text(row()), '')
        self.assertEqual(tl.marked_text(row(by='Tymotei', at='2026-12-05T14:03:00')),
                         'Tymotei, 05.12.2026')

    def test_cells_and_details(self):
        r = row(source='override', override=Path('/d/x.png'), size=(16, 8))
        self.assertEqual([tl.cell_text(r, c) for c in range(6)],
                         ['A/B/x.dds', 'BC7', 'override', '—', 'untested', ''])
        d = dict(tl.details(r))
        self.assertEqual(d['Розмір'], '16×8')
        self.assertEqual(d['Файл'], str(Path('/d/x.png')))
        r2 = row(png=Path('/r/texture/png/A/B/x.png'))
        self.assertEqual(dict(tl.details(r2, Path('/r')))['Файл'], 'texture/png/A/B/x.png')
        self.assertEqual(tl.display_path(None), '—')

    def test_sort_status(self):
        rows = [row('a.dds', status='ready'), row('b.dds', previous='tested'), row('c.dds')]
        got = sorted(rows, key=lambda r: tl.sort_key(r, 4))
        self.assertEqual([r.rel for r in got], ['b.dds', 'c.dds', 'a.dds'])


class FileTests(unittest.TestCase):
    def test_effective_file_priority(self):
        dds, png, ov = Path('/a.dds'), Path('/a.png'), Path('/o.png')
        self.assertEqual(tl.effective_file(row(dds=dds)), dds)
        self.assertEqual(tl.effective_file(row(dds=dds, png=png)), png)
        self.assertEqual(tl.effective_file(row(dds=dds, png=png, override=ov)), ov)
        self.assertIsNone(tl.effective_file(row(dds=None)))
        self.assertEqual(tl.textures_for_test([row('a.dds', dds=dds), row('b.dds', dds=None)]),
                         {'a.dds': dds})

    def test_preview_files(self):
        r = row(png=Path('/p.png'), override=Path('/o.dds'))
        f = tl.preview_files('/root', r)
        self.assertEqual(f['PNG'], Path('/p.png'))
        self.assertEqual(f['DDS'], Path('/o.dds'))
        self.assertEqual(f['оригінал гри'], Path('/root/texture/originals/A/B/x.dds'))
        self.assertEqual(tl.default_preview_kind(r), 'DDS')
        self.assertEqual(tl.default_preview_kind(row(png=Path('/p.png'))), 'PNG')
        self.assertEqual(tl.default_preview_kind(row(dds=None)), 'оригінал гри')


class CountTests(unittest.TestCase):
    def test_counts_and_texts(self):
        rows = [row('a.dds', status='ready'), row('b.dds', previous='ready'), row('c.dds')]
        self.assertEqual(tl.status_counts(rows),
                         {'untested': 2, 'tested': 0, 'ready': 1, 'reset': 1})
        self.assertEqual(tl.value_counts(rows, 'source'), {'DDS': 3})
        self.assertEqual(tl.with_count('ready', 1), 'ready (1)')
        self.assertEqual(tl.build_button_text(3), 'Зібрати тест (3)')
        self.assertEqual(tl.shown_text(2, 5, 1), 'Показано 2 з 5 · вибрано 1')

    def test_folder_tree(self):
        counts = catalog.folder_counts([row('X/b/1.dds'), row('X/a/2.dds'), row('Y/3.dds')])
        tree = tl.folder_tree(counts)
        self.assertEqual([(n.name, n.count) for n in tree], [('X', 2), ('Y', 1)])
        self.assertEqual([(n.name, n.path) for n in tree[0].children],
                         [('a', 'X/a'), ('b', 'X/b')])

    def test_stage_progress(self):
        self.assertEqual(tl.stage_progress('Етап 2/3: імпорт'), (1, 3))
        self.assertIsNone(tl.stage_progress('Етап: попередня'))
        self.assertIsNone(tl.stage_progress('Етап 5/3'))


class EnableTests(unittest.TestCase):
    def test_nothing_selected(self):
        e = tl.enabled_actions(tl.TabState(loaded=True))
        self.assertTrue(e['refresh'] and e['add_files'])
        for k in ('override', 'mark_tested', 'mark_ready', 'publish', 'build', 'install',
                  'remove_test', 'open_result', 'open_folder', 'save_repo'):
            self.assertFalse(e[k], k)

    def test_selection(self):
        sel = [row('a.dds', png=Path('/a.png')), row('b.dds')]
        e = tl.enabled_actions(tl.TabState(loaded=True, selected=sel))
        self.assertTrue(e['mark_tested'] and e['mark_ready'] and e['publish'] and e['build'])
        self.assertFalse(e['override'] or e['open_folder'] or e['clear_override'])

    def test_override_blocks_marks(self):
        sel = [row('a.dds', override=Path('/o.png'), source='override')]
        e = tl.enabled_actions(tl.TabState(loaded=True, selected=sel))
        self.assertFalse(e['mark_tested'] or e['mark_ready'])
        self.assertTrue(e['clear_override'] and e['save_repo'] and e['build'])

    def test_png_only_row_cannot_be_marked_tested(self):
        e = tl.enabled_actions(tl.TabState(loaded=True,
                                           selected=[row(dds=None, png=Path('/a.png'))]))
        self.assertFalse(e['mark_tested'])
        self.assertTrue(e['mark_ready'])

    def test_busy_disables_actions(self):
        st = tl.TabState(loaded=True, selected=[row(png=Path('/a.png'))], busy=True,
                         mod_dir=Path('/m'), parked=True)
        e = tl.enabled_actions(st)
        for k in ('refresh', 'add_files', 'override', 'mark_tested', 'mark_ready', 'publish',
                  'build', 'install', 'remove_test', 'save_repo'):
            self.assertFalse(e[k], k)
        self.assertTrue(e['open_result'] and e['open_folder'])

    def test_install_and_remove(self):
        e = tl.enabled_actions(tl.TabState(mod_dir=Path('/m')))
        self.assertTrue(e['install'] and not e['remove_test'])
        e = tl.enabled_actions(tl.TabState(mod_dir=Path('/m'), parked=True))
        self.assertTrue(e['remove_test'] and not e['install'])


class TestedGateTests(unittest.TestCase):
    def test_tested_only_for_current_or_no_png(self):
        for state, ok in (('current', True), ('no-png', True), ('stale', False),
                          ('unknown', False), ('missing', False)):
            st = tl.TabState(loaded=True, selected=[row(dds_state=state)])
            self.assertEqual(tl.enabled_actions(st)['mark_tested'], ok, state)
            self.assertEqual(tl.mark_tooltips(st)['mark_tested'], '' if ok else tl.STALE_TIP)
        self.assertEqual(tl.STALE_TIP, 'Спершу опублікуйте DDS («Опублікувати DDS»)')

    def test_live_overrides_win_over_row(self):
        r = row('a.dds', dds_state='current')
        st = tl.TabState(loaded=True, selected=[r], overrides={'a.dds': Path('/o.png')})
        e = tl.enabled_actions(st)
        self.assertFalse(e['mark_tested'] or e['mark_ready'])
        self.assertTrue(e['clear_override'] and e['save_repo'])
        self.assertEqual(tl.mark_tooltips(st)['mark_tested'], tl.OVERRIDE_TIP)
        stale = row('a.dds', override=Path('/o.png'))
        e = tl.enabled_actions(tl.TabState(loaded=True, selected=[stale], overrides={}))
        self.assertFalse(e['clear_override'])
        self.assertEqual(tl.textures_for_test([r], {'a.dds': Path('/o.png')}),
                         {'a.dds': Path('/o.png')})
        self.assertEqual(tl.textures_for_test([stale], {}), {'a.dds': stale.dds})


class ModDirTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.root = Path(self._d.name)

    def mod(self, stamp, complete=True):
        m = self.root / 'dist' / stamp / 'mod'
        m.mkdir(parents=True)
        for ext in (('pak', 'utoc', 'ucas') if complete else ('pak',)):
            (m / f'x.{ext}').write_bytes(b'1')
        return m

    def test_completed_line(self):
        self.assertEqual(tl.completed_mod_dir('Completed: THREE mod files in /d/x/mod\n'),
                         Path('/d/x/mod'))
        self.assertIsNone(tl.completed_mod_dir('Етап 1/3'))

    def test_pick_from_completed_line_ignores_other_new_dirs(self):
        before = tl.dist_dirs(self.root)
        ours, _other = self.mod('20261205-140000'), self.mod('20261205-140500')
        self.assertEqual(tl.pick_mod_dir(self.root, [ours], before), ours)
        self.assertIsNone(tl.pick_mod_dir(self.root, [ours, _other], before))
        self.assertIsNone(tl.pick_mod_dir(self.root, [self.root / 'missing'], before))

    def test_fallback_exactly_one_new_dir(self):
        self.mod('20261205-130000')
        before = tl.dist_dirs(self.root)
        self.assertIsNone(tl.pick_mod_dir(self.root, [], before))
        new = self.mod('20261205-140000')
        self.assertEqual(tl.pick_mod_dir(self.root, [], before), new)
        self.mod('20261205-140500')
        self.assertIsNone(tl.pick_mod_dir(self.root, [], before))

    def test_incomplete_dir_rejected(self):
        before = tl.dist_dirs(self.root)
        self.mod('20261205-140000', complete=False)
        self.assertIsNone(tl.pick_mod_dir(self.root, [], before))


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.rows = [row('X/T_A.dds'), row('Y/T_B.dds'), row('Z/T_B.dds')]

    def entries(self, names):
        return tl.intake_entries(intake.match([Path('/in') / n for n in names], self.rows))

    def test_kinds(self):
        es = {e.path.name: e for e in self.entries(['t_a.png', 'T_B.png', 'T_A (1).png'])}
        self.assertEqual((es['t_a.png'].kind, es['t_a.png'].choice), ('matched', 'X/T_A.dds'))
        self.assertEqual(es['T_B.png'].kind, 'ambiguous')
        self.assertIsNone(es['T_B.png'].choice)
        self.assertEqual(es['T_B.png'].candidates, ['Y/T_B.dds', 'Z/T_B.dds'])
        self.assertEqual(es['T_A (1).png'].kind, 'unmatched')
        self.assertIsNone(es['T_A (1).png'].choice)

    def test_options_candidates_first(self):
        e = [x for x in self.entries(['T_B.png'])][0]
        self.assertEqual(tl.choice_options(e, [r.rel for r in self.rows]),
                         ['Y/T_B.dds', 'Z/T_B.dds', 'X/T_A.dds'])

    def test_duplicates_flagged_and_rejected(self):
        es = self.entries(['T_A.png', 'T_A (1).png'])
        es.sort(key=lambda e: e.path.name != 'T_A.png')  # [точний збіг, копія]
        self.assertEqual(es[1].kind, 'unmatched')
        es[1].choice = 'X/T_A.dds'
        dups = tl.duplicate_targets(es)
        self.assertEqual(set(dups), {'X/T_A.dds'})
        note = tl.entry_note(es[0], dups, None)
        self.assertIn('ДУБЛІКАТ', note)
        self.assertIn('дублікатів: 1', tl.intake_summary(es))
        with self.assertRaises(ValueError):
            tl.accepted_overrides(es)
        es[0].choice = tl.SKIP
        self.assertEqual(tl.accepted_overrides(es), {'X/T_A.dds': es[1].path})

    def test_note_size_and_format(self):
        e = tl.IntakeEntry(Path('/in/a.jpg'), 'unmatched', [], 'X/T_A.dds')
        note = tl.entry_note(e, {}, 'розмір 1x1 не збігається')
        self.assertIn('розмір', note)
        self.assertIn('непідтримуваний', note)
        self.assertEqual(tl.accepted_overrides([e]), {})
        self.assertEqual(tl.droppable([Path('a.PNG'), Path('b.jpg'), Path('c.dds')]),
                         [Path('a.PNG'), Path('c.dds')])


class ReadyJobTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.root = Path(self._d.name)
        for rel in ('A/one.dds', 'A/two.dds'):
            make_dds(self.root / 'texture/dds' / rel)
            make_template(self.root, rel)
        make_png(self.root / 'texture/png/A/two.png')

    def test_publish_before_mark_when_not_current(self):
        calls = []
        with mock.patch.object(tl.texture_cache, 'dds_state',
                               side_effect=lambda root, rel, rec=None:
                               'no-png' if rel == 'A/one.dds' else 'stale'), \
                mock.patch.object(tl.texture_cache, 'publish',
                                  side_effect=lambda root, rels, log=print:
                                  calls.append(list(rels)) or {'updated': 1, 'unchanged': 0}):
            res = tl.ready_job(self.root, ['A/one.dds', 'A/two.dds'], 'ок', 'tester', log=lambda *_: None)
        self.assertEqual(calls, [['A/two.dds']])
        self.assertEqual(res['marked'], 2)
        rec = readiness.load(self.root)
        self.assertEqual(rec['A/two.dds'].status, 'ready')
        self.assertEqual(rec['A/two.dds'].note, 'ок')
        self.assertEqual(rec['A/two.dds'].by, 'tester')

    def test_no_publish_when_current(self):
        with mock.patch.object(tl.texture_cache, 'dds_state', return_value='current'), \
                mock.patch.object(tl.texture_cache, 'publish') as pub:
            tl.ready_job(self.root, ['A/two.dds'], '', 'tester', log=lambda *_: None)
        pub.assert_not_called()
        self.assertEqual(readiness.load(self.root)['A/two.dds'].status, 'ready')

    def test_publish_failure_leaves_status(self):
        with mock.patch.object(tl.texture_cache, 'dds_state', return_value='unknown'), \
                mock.patch.object(tl.texture_cache, 'publish', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                tl.ready_job(self.root, ['A/two.dds'], '', 'tester', log=lambda *_: None)
        self.assertEqual(readiness.load(self.root), {})


class DecodeTests(unittest.TestCase):
    def test_decode_png_rgba(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'a.png'
            Image.new('L', (3, 2), 128).save(p)
            data, w, h = tl.decode_image(p)
            self.assertEqual((w, h, len(data)), (3, 2, 24))
            with self.assertRaises(FileNotFoundError):
                tl.decode_image(Path(d) / 'none.png')


if __name__ == '__main__':
    unittest.main()
