"""Qt-тести вкладки «Тест текстур». Пропускаються без Qt; у CI (змінна CI) — помилка."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_support import qt_available, skip_reason, wait_until  # noqa: E402
from test_gui_catalog import make_dds, make_template  # noqa: E402

QT = qt_available()

if QT:
    from PySide6.QtCore import Qt  # noqa: E402
    from PySide6.QtWidgets import QApplication  # noqa: E402
    from ui.main_window import MainWindow  # noqa: E402
    from ui.texture_tab import TextureTab  # noqa: E402
    from ui import texture_logic as tl  # noqa: E402
    from ui.intake_dialog import IntakeDialog  # noqa: E402
    import readiness  # noqa: E402

_CLEAN_ENV = {k: v for k, v in os.environ.items()
              if k not in ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')}


def make_png(path, w=8, h=4, value=200):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGBA', (w, h), (value, value, value, 255)).save(path)


def fixture(root: Path):
    """A/one.dds (DDS), A/B/two.dds (DDS+PNG), C/three.dds (лише PNG), C/T_X.dds (tested)."""
    for rel in ('A/one.dds', 'A/B/two.dds', 'C/T_X.dds'):
        make_dds(root / 'texture/dds' / rel)
    for rel in ('A/one.dds', 'A/B/two.dds', 'C/three.dds', 'C/T_X.dds'):
        make_template(root, rel)
    make_png(root / 'texture/png/A/B/two.png')
    make_png(root / 'texture/png/C/three.png')
    readiness.mark(root, ['C/T_X.dds'], 'tested', by='lead')


@unittest.skipUnless(QT, skip_reason())
class TextureTabTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        fixture(self.root)
        env = mock.patch.dict(os.environ, _CLEAN_ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        for target, value in (('core.jobs.uncommitted_textures', []),
                              ('readiness.current_user', 'tester')):
            p = mock.patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.window = MainWindow(self.root)
        self.tab = TextureTab(self.window)
        self.window.set_texture_tab(self.tab)
        self.warnings = []
        self.tab._warn = lambda title, text: self.warnings.append(text)
        self.assertTrue(self.wait_loaded())

    def tearDown(self):
        wait_until(lambda: not self.tab.busy() and not self.tab.loading, 10)
        for w in QApplication.topLevelWidgets():
            w.close()
            w.deleteLater()
        wait_until(lambda: False, 0.05)
        self._tmp.cleanup()

    # --- помічники -------------------------------------------------------------------------
    def wait_loaded(self):
        return wait_until(lambda: self.tab.loaded and not self.tab.loading, 15)

    def visible_rels(self):
        p = self.tab.proxy
        return sorted(p.index(i, 0).data() for i in range(p.rowCount()))

    def select(self, *rels):
        self.tab.select_rels(rels)
        self.tab._on_selection()

    def run_and_wait(self, fn):
        done = []
        self.tab.actionFinished.connect(lambda name, ok: done.append((name, ok)))
        fn()
        self.assertTrue(wait_until(lambda: bool(done), 15), 'дія не завершилась')
        self.assertTrue(self.wait_loaded())
        return done[0]

    def row(self, rel):
        return self.tab.model.row_at(self.tab.model.row_of(rel))

    # --- тести -----------------------------------------------------------------------------
    def test_model_shows_fixture_rows(self):
        self.assertIs(self.window.tabs.widget(0), self.tab)
        self.assertEqual(self.visible_rels(),
                         ['A/B/two.dds', 'A/one.dds', 'C/T_X.dds', 'C/three.dds'])
        self.assertEqual(self.window.texture_count, 4)
        m = self.tab.model
        self.assertEqual([m.headerData(c, Qt.Orientation.Horizontal) for c in range(6)],
                         ['Шлях', 'Формат', 'Джерело', 'DDS', 'Статус', 'Позначив'])
        r = m.row_of('C/T_X.dds')
        self.assertEqual(m.index(r, 4).data(), 'tested')
        self.assertTrue(m.index(r, 5).data().startswith('lead, '))
        self.assertEqual(m.index(m.row_of('C/three.dds'), 2).data(), 'PNG')
        self.assertEqual(self.tab.status_checks['tested'].text(), 'tested (1)')
        self.assertEqual(self.tab.status_checks['untested'].text(), 'untested (3)')

    def test_status_filter_and_reset_bold(self):
        self.tab.status_checks['untested'].setChecked(False)
        self.assertEqual(self.visible_rels(), ['C/T_X.dds'])
        self.tab.status_checks['untested'].setChecked(True)
        # Зміна DDS після позначки -> untested (скинуто), жирним
        make_dds(self.root / 'texture/dds/C/T_X.dds', w=16)
        self.tab.refresh()
        self.assertTrue(self.wait_loaded())
        m = self.tab.model
        idx = m.index(m.row_of('C/T_X.dds'), 4)
        self.assertEqual(idx.data(), 'untested (скинуто)')
        self.assertTrue(idx.data(Qt.ItemDataRole.FontRole).bold())
        self.tab.only_reset.setChecked(True)
        self.assertEqual(self.visible_rels(), ['C/T_X.dds'])

    def test_search_and_folder_filters(self):
        self.tab.search.setText('ONE')
        self.assertEqual(self.visible_rels(), ['A/one.dds'])
        self.tab.search.setText('')
        top = self.tab.tree.topLevelItem(0)
        self.assertEqual(top.text(0), 'Усі теки (4)')
        folder_c = [top.child(i) for i in range(top.childCount())
                    if top.child(i).text(0).startswith('C')][0]
        self.assertEqual(folder_c.text(0), 'C (2)')
        self.tab.tree.clearSelection()
        folder_c.setSelected(True)
        self.assertEqual(self.visible_rels(), ['C/T_X.dds', 'C/three.dds'])

    def test_mark_tested_updates_readiness_and_keeps_selection(self):
        self.select('A/one.dds')
        self.assertTrue(self.tab.action_buttons['mark_tested'].isEnabled())
        name, ok = self.run_and_wait(self.tab.mark_tested)
        self.assertTrue(ok)
        rec = readiness.load(self.root)['A/one.dds']
        self.assertEqual((rec.status, rec.by), ('tested', 'tester'))
        self.assertEqual([r.rel for r in self.tab.selected_rows()], ['A/one.dds'])
        self.assertEqual(self.row('A/one.dds').status, 'tested')

    def test_ready_with_stale_dds_publishes_before_mark(self):
        calls = []
        real_mark = readiness.mark

        def fake_publish(root, rels, log=print):
            calls.append(('publish', list(rels)))
            return {'updated': 1, 'unchanged': 0}

        def spy_mark(*a, **kw):
            calls.append(('mark', list(a[1])))
            return real_mark(*a, **kw)

        self.select('A/B/two.dds')
        self.tab._ask_note = lambda: 'перевірено'
        with mock.patch.object(tl.texture_cache, 'dds_state', return_value='stale'), \
                mock.patch.object(tl.texture_cache, 'publish', side_effect=fake_publish), \
                mock.patch.object(tl.readiness, 'mark', side_effect=spy_mark):
            _name, ok = self.run_and_wait(self.tab.mark_ready)
        self.assertTrue(ok)
        self.assertEqual(calls, [('publish', ['A/B/two.dds']), ('mark', ['A/B/two.dds'])])
        rec = readiness.load(self.root)['A/B/two.dds']
        self.assertEqual((rec.status, rec.note), ('ready', 'перевірено'))

    def test_publish_failure_keeps_status(self):
        self.select('A/B/two.dds')
        self.tab._ask_note = lambda: ''
        with mock.patch.object(tl.texture_cache, 'dds_state', return_value='stale'), \
                mock.patch.object(tl.texture_cache, 'publish', side_effect=RuntimeError('BC7 впав')):
            _name, ok = self.run_and_wait(self.tab.mark_ready)
        self.assertFalse(ok)
        self.assertNotIn('A/B/two.dds', readiness.load(self.root))
        self.assertTrue(any('BC7 впав' in w and 'статус не змінено' in w for w in self.warnings))

    def test_ready_note_cancel_does_nothing(self):
        self.select('A/one.dds')
        self.tab._ask_note = lambda: None
        self.tab.mark_ready()
        self.assertFalse(self.tab.busy())

    def test_intake_match_adds_override(self):
        src = self.root / 'incoming/t_x.png'
        make_png(src)
        self.tab._exec_dialog = lambda dlg: True
        accepted = self.tab.add_files([src, self.root / 'incoming/notes.txt'])
        self.assertEqual(accepted, {'C/T_X.dds': src})
        self.assertTrue(self.wait_loaded())
        self.assertEqual(self.row('C/T_X.dds').source, 'override')
        self.assertEqual(self.row('C/T_X.dds').override, src)
        self.assertEqual([r.rel for r in self.tab.selected_rows()], ['C/T_X.dds'])
        self.assertEqual(self.tab.build_button.text(), 'Зібрати тест (1)')
        # з підстановкою позначки вимкнені, збереження/скидання — увімкнені
        self.assertFalse(self.tab.action_buttons['mark_tested'].isEnabled())
        self.assertTrue(self.tab.save_button.isEnabled())
        self.tab.clear_overrides()
        self.assertTrue(self.wait_loaded())
        self.assertEqual(self.row('C/T_X.dds').source, 'DDS')

    def test_intake_dialog_flags_duplicates_and_manual_choice(self):
        a, b = self.root / 'in/T_X.png', self.root / 'in/T_X (1).png'
        make_png(a)
        make_png(b, w=16)
        rows = self.tab.model.rows()
        from core import intake
        entries = tl.intake_entries(intake.match([a, b], rows))
        dlg = IntakeDialog(entries, rows, self.tab)
        idx_b = [i for i, e in enumerate(entries) if e.path == b][0]
        self.assertEqual(entries[idx_b].kind, 'unmatched')
        self.assertTrue(dlg.ok_button.isEnabled())
        dlg.set_choice(idx_b, 'C/T_X.dds')
        self.assertFalse(dlg.ok_button.isEnabled())
        self.assertIn('ДУБЛІКАТ', dlg.table.item(idx_b, 3).text())
        self.assertIn('розмір 16x4', dlg.table.item(idx_b, 3).text())
        dlg.set_choice(idx_b, 'C/three.dds')
        self.assertTrue(dlg.ok_button.isEnabled())
        self.assertEqual(dlg.overrides(), {'C/T_X.dds': a, 'C/three.dds': b})
        dlg.deleteLater()

    def test_save_override_to_repo(self):
        src = self.root / 'incoming/two.png'
        make_png(src, value=10)
        self.tab.overrides['A/B/two.dds'] = src
        self.tab.refresh()
        self.assertTrue(self.wait_loaded())
        self.select('A/B/two.dds')
        self.tab._confirm = lambda *a: True
        _n, ok = self.run_and_wait(self.tab.save_overrides)
        self.assertTrue(ok)
        self.assertEqual((self.root / 'texture/png/A/B/two.png').read_bytes(), src.read_bytes())
        self.assertEqual(self.tab.overrides, {})
        self.assertEqual(self.row('A/B/two.dds').source, 'PNG')
        self.assertTrue(list((self.root / 'workspace/backups').rglob('two.png')))

    def test_preview_decodes_png(self):
        self.select('C/three.dds')
        pv = self.tab.preview
        self.assertTrue(wait_until(lambda: pv.image is not None or pv.message, 10))
        self.assertEqual(pv.kind, 'PNG')
        self.assertEqual((pv.image.width(), pv.image.height()), (8, 4))
        self.assertFalse(pv.kind_buttons['DDS'].isEnabled())
        pv.set_kind('оригінал гри')
        self.assertTrue(wait_until(lambda: not pv.pending, 10))
        self.assertIsNone(pv.image)
        self.assertIn('Оригіналу гри', pv.message)

    def test_preview_fit_toggle(self):
        pv = self.tab.preview
        self.assertEqual(pv.fit_button.text(), 'Вписати')
        pv.set_fit(False)
        self.assertEqual(pv.fit_button.text(), '100%')
        self.assertFalse(pv.scroll.widgetResizable())
        pv.set_fit(True)
        self.assertTrue(pv.scroll.widgetResizable())

    def test_drop_routes_to_intake(self):
        from PySide6.QtCore import QMimeData, QPointF, QUrl
        from PySide6.QtGui import QDropEvent
        src = self.root / 'incoming/T_X.png'
        make_png(src)
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(src))])
        ev = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, md,
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        self.tab._exec_dialog = lambda dlg: True
        self.tab.dropEvent(ev)
        self.assertEqual(self.tab.overrides, {'C/T_X.dds': src})

    def test_buttons_disabled_while_parking_or_closing(self):
        self.select('A/one.dds')
        self.assertTrue(self.tab.build_button.isEnabled())
        self.window._set_parking_busy(True)
        self.assertFalse(self.tab.build_button.isEnabled())
        self.assertFalse(self.tab.action_buttons['mark_tested'].isEnabled())
        self.window._set_parking_busy(False)
        self.assertTrue(self.tab.build_button.isEnabled())
        self.window._set_close_pending(True)
        self.assertFalse(self.tab.build_button.isEnabled())
        self.window._set_close_pending(False)

    def test_build_test_uses_effective_files(self):
        self.select('A/one.dds', 'A/B/two.dds')
        self.assertEqual(self.tab.build_button.text(), 'Зібрати тест (2)')
        ok = {k: (True, 'ок') for k in ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')}
        with mock.patch('ui.texture_tab.safe_validate', return_value=ok), \
                mock.patch('ui.texture_tab.settings.read',
                           return_value={'GAME_PAKS': 'g', 'RETOC': 'r', 'FONT_PAK': 'f'}), \
                mock.patch('ui.texture_tab.jobs.texture_test_command',
                           return_value=(['x'], Path('job.json'))) as cmd, \
                mock.patch.object(self.tab.runner, 'start') as start:
            self.tab.build_test()
        textures = cmd.call_args[0][2]
        self.assertEqual(textures, {'A/one.dds': self.root / 'texture/dds/A/one.dds',
                                    'A/B/two.dds': self.root / 'texture/png/A/B/two.png'})
        self.assertFalse(cmd.call_args[0][3])
        start.assert_called_once_with(['x'], self.root)

    def test_build_test_refuses_bad_settings(self):
        self.select('A/one.dds')
        with mock.patch.object(self.tab.runner, 'start') as start:
            self.tab.build_test()
        start.assert_not_called()
        self.assertTrue(any('Налаштування' in w for w in self.warnings))

    # --- тестова збірка: результат лише цього запуску ----------------------------------
    def make_mod(self, stamp):
        mod = self.root / 'dist' / stamp / 'mod'
        mod.mkdir(parents=True)
        for ext in ('pak', 'utoc', 'ucas'):
            (mod / f'x.{ext}').write_bytes(b'1')
        return mod

    def start_build(self, rel='A/one.dds'):
        """build_test з підробленими налаштуваннями й Runner (процес не запускається)."""
        self.select(rel)
        ok = {k: (True, 'ок') for k in ('GAME_PAKS', 'RETOC', 'FONT_PAK', 'MODS_DIR')}
        with mock.patch('ui.texture_tab.safe_validate', return_value=ok), \
                mock.patch('ui.texture_tab.settings.read', return_value={}), \
                mock.patch('ui.texture_tab.jobs.texture_test_command',
                           return_value=(['x'], Path('job.json'))), \
                mock.patch.object(self.tab.runner, 'start'):
            self.tab.build_test()

    def test_build_finished_enables_install_and_installs(self):
        self.make_mod('20261205-130000')            # стара збірка: не має бути вибрана
        self.start_build()
        mod = self.make_mod('20261205-140000')
        self.tab._on_build_line(f'Completed: THREE mod files in {mod}')
        self.tab._on_build_finished(0)
        self.assertEqual(self.tab.mod_dir, mod)
        self.assertTrue(self.tab.install_button.isEnabled())
        mods = self.root / 'mods'
        mods.mkdir()
        (mods / 'other.pak').write_bytes(b'2')
        seen = {}
        self.tab._confirm = lambda title, text, details='': seen.update(text=text, details=details) or True
        with mock.patch('ui.texture_tab.settings.read', return_value={'MODS_DIR': str(mods)}), \
                mock.patch('ui.texture_tab.parking.install_test', return_value={}) as inst:
            _n, ok = self.run_and_wait(self.tab.install_test)
        self.assertTrue(ok)
        self.assertEqual(seen['details'], 'other.pak')
        self.assertIn(str(mod.parent), seen['text'])
        inst.assert_called_once_with(self.root, mods, mod)
        opened = []
        self.tab._open_path = opened.append
        self.tab.open_result()
        self.assertEqual(opened, [mod.parent])

    def test_failed_rebuild_disables_install(self):
        self.start_build()
        mod = self.make_mod('20261205-140000')
        self.tab._on_build_line(f'Completed: THREE mod files in {mod}')
        self.tab._on_build_finished(0)
        self.assertTrue(self.tab.install_button.isEnabled())
        self.start_build()
        self.assertIsNone(self.tab.mod_dir)          # очищено на старті
        self.assertFalse(self.tab.install_button.isEnabled())
        self.assertEqual(self.tab.result_label.text(), '')
        self.tab._on_build_finished(1)
        self.assertIsNone(self.tab.mod_dir)
        self.assertFalse(self.tab.install_button.isEnabled())
        self.assertIn('не вдалася', self.window.status_label.text())

    def test_concurrent_unrelated_dist_not_picked(self):
        self.start_build()
        ours = self.make_mod('20261205-140000')
        self.make_mod('20261205-140500')             # повна збірка, що завершилась паралельно
        self.tab._on_build_line(f'Completed: THREE mod files in {ours}')
        self.tab._on_build_finished(0)
        self.assertEqual(self.tab.mod_dir, ours)
        # без рядка Completed і з двома новими теками — результат невизначений
        self.start_build()
        self.make_mod('20261205-150000')
        self.make_mod('20261205-150500')
        self.tab._on_build_finished(0)
        self.assertIsNone(self.tab.mod_dir)
        self.assertFalse(self.tab.install_button.isEnabled())

    def test_single_new_dist_folder_fallback(self):
        self.start_build()
        mod = self.make_mod('20261205-160000')
        self.tab._on_build_finished(0)
        self.assertEqual(self.tab.mod_dir, mod)

    def test_build_failure_keeps_no_result(self):
        self.tab._on_build_finished(1)
        self.assertIsNone(self.tab.mod_dir)
        self.assertFalse(self.tab.install_button.isEnabled())
        self.assertIn('не вдалася', self.window.status_label.text())

    # --- tested лише для актуального DDS; живі підстановки; одне декодування --------------
    def test_mark_tested_requires_current_dds(self):
        self.select('A/B/two.dds')                   # DDS+PNG без кешу: стан «невідомо»
        self.assertEqual(self.row('A/B/two.dds').dds_state, 'unknown')
        b = self.tab.action_buttons['mark_tested']
        self.assertFalse(b.isEnabled())
        self.assertEqual(b.toolTip(), 'Спершу опублікуйте DDS («Опублікувати DDS»)')
        self.assertTrue(self.tab.action_buttons['mark_ready'].isEnabled())
        self.select('A/one.dds')                     # DDS без PNG
        self.assertTrue(b.isEnabled())

    def test_buttons_use_live_overrides(self):
        self.select('A/one.dds')
        self.tab.overrides['A/one.dds'] = self.root / 'x.png'   # каталог ще не оновлено
        self.tab.update_buttons()
        self.assertFalse(self.tab.action_buttons['mark_tested'].isEnabled())
        self.assertTrue(self.tab.action_buttons['clear_override'].isEnabled())
        self.tab.overrides.clear()
        self.tab.update_buttons()
        self.assertTrue(self.tab.action_buttons['mark_tested'].isEnabled())

    def test_preview_decodes_once_per_selection_and_refresh(self):
        pv = self.tab.preview
        self.select('C/three.dds')
        self.assertTrue(wait_until(lambda: pv.image is not None, 10))
        n = pv.decode_count
        self.assertEqual(n, 1)   # selectionChanged + currentRowChanged -> одне декодування
        self.tab._on_selection()
        self.tab.refresh()
        self.assertTrue(self.wait_loaded())
        wait_until(lambda: False, 0.1)
        self.assertEqual(pv.decode_count, n)
        make_png(self.root / 'texture/png/C/three.png', w=4, value=5)   # файл змінився
        self.tab.refresh()
        self.assertTrue(self.wait_loaded())
        self.assertTrue(wait_until(lambda: pv.decode_count == n + 1 and not pv.pending, 10))
        self.assertEqual(pv.image.width(), 4)

if __name__ == '__main__':
    unittest.main()
