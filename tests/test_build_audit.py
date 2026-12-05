import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'dev' / 'tools'))
from build import audit, compare_builds  # noqa: E402
from build.audit import (AssetRow, aggregate_listings, classify,  # noqa: E402
                         compare_with_game, parse_retoc_listing, populate_static)


def put(path: Path, data: bytes = b'x') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_tree(root: Path) -> Path:
    put(root / 'translations/uk/xml/A/B.xml')
    put(root / 'translations/uk/dt_xml/text/A/C.xml')
    put(root / 'texture/dds/A/T.dds')
    put(root / 'dev/tools/dds_l10n/source/A/T.uasset', b'tpl-T')
    put(root / 'dev/tools/dds_l10n/source/A/V.uasset', b'vanilla-V')
    put(root / 'dev/tools/iostore/font-reference/P3R/Content/Xrd777/Font/F.ufont', b'font')
    c = root / 'src/P3R/Content'
    put(c / 'L10N/en/A/B.uasset', b'b')
    put(c / 'L10N/en/A/C.uasset', b'c')
    put(c / 'A/T.uasset', b't1')
    put(c / 'A/T.ubulk', b't2')
    put(c / 'L10N/en/A/T.uasset', b't3')
    put(c / 'L10N/en/A/V.uasset', b'vanilla-V')
    put(c / 'L10N/de/A/V.uasset', b'de-different')
    put(c / 'Xrd777/Font/F.ufont', b'font')
    put(c / 'Xrd777/Font/F_Font.uasset', b'ff')
    put(c / 'L10N/en/Xrd777/UI/Message/Layout/DT_UILayout_MsgProcWindowSIMPLE.uasset', b'p')
    put(c / 'Xrd777/UI/Tables/SaveDataLocalize/DT_X.uasset', b'p2')
    return root / 'src'


class Classify(unittest.TestCase):
    def test_classify_categories(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            rows = classify(root, src)
            cats = {r.path: r.category for r in rows}
            self.assertEqual(cats['L10N/en/A/B.uasset'], 'gen-bmd')
            self.assertEqual(cats['L10N/en/A/C.uasset'], 'gen-dt')
            self.assertEqual(cats['A/T.uasset'], 'gen-dds')
            self.assertEqual(cats['A/T.ubulk'], 'gen-dds')
            self.assertEqual(cats['L10N/en/A/T.uasset'], 'gen-dds')
            self.assertEqual(cats['L10N/en/A/V.uasset'], 'vanilla-template')
            self.assertEqual(cats['L10N/de/A/V.uasset'], 'unknown')
            self.assertEqual(cats['Xrd777/Font/F.ufont'], 'font-duplicate')
            self.assertEqual(cats['Xrd777/Font/F_Font.uasset'], 'unknown')
            self.assertEqual(cats['L10N/en/Xrd777/UI/Message/Layout/DT_UILayout_MsgProcWindowSIMPLE.uasset'], 'gen-pack')
            self.assertEqual(cats['Xrd777/UI/Tables/SaveDataLocalize/DT_X.uasset'], 'gen-pack')
            by = {r.path: r for r in rows}
            self.assertEqual(by['L10N/de/A/V.uasset'].culture, 'de')
            self.assertEqual(by['A/T.uasset'].culture, 'base')
            self.assertEqual(by['L10N/en/A/B.uasset'].culture, 'en')
            self.assertEqual(by['A/T.uasset'].size, 2)

    def test_inventory_csv(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            out = root / 'out/inv.csv'
            audit.write_csv(classify(root, src), out)
            lines = out.read_text(encoding='utf-8').splitlines()
            self.assertEqual(lines[0], 'path,culture,category,size')
            self.assertIn('A/T.uasset,base,gen-dds,2', lines)


def listing_line(name: str, data: bytes) -> str:
    return f'x 00aa02 {hashlib.sha1(data).hexdigest()}00000000 ExportBundleData ../../../P3R/Content/{name}\n'


class Vanilla(unittest.TestCase):
    def test_retoc_listing_and_verdicts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            rows = classify(root, src)
            text = listing_line('L10N/de/A/V.uasset', b'de-different') + 'garbage line\n'
            hashes = parse_retoc_listing(text)
            self.assertEqual(list(hashes), ['p3r/content/l10n/de/a/v.uasset'])
            v = dict(compare_with_game(src, rows, hashes))
            self.assertEqual(v['L10N/de/A/V.uasset'], 'identical')
            self.assertEqual(v['Xrd777/Font/F_Font.uasset'], 'missing-in-game')
            self.assertNotIn('L10N/en/A/B.uasset', v)
            put(src / 'P3R/Content/L10N/de/A/V.uasset', b'de-changed')
            v = dict(compare_with_game(src, rows, hashes))
            self.assertEqual(v['L10N/de/A/V.uasset'], 'modified')

    def test_casefold_match(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            rows = classify(root, src)
            hashes = parse_retoc_listing(listing_line('Xrd777/FONT/f_font.uasset', b'ff'))
            self.assertEqual(dict(compare_with_game(src, rows, hashes))['Xrd777/Font/F_Font.uasset'], 'identical')

    def test_multi_toc_identical_only_if_equal_in_every_container(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            rows = classify(root, src)
            base = listing_line('L10N/de/A/V.uasset', b'older-version')
            patch = listing_line('L10N/de/A/V.uasset', b'de-different')
            agg = aggregate_listings({'pakchunk0.utoc': base, 'pakchunk1.utoc': patch})
            self.assertEqual(len(agg['p3r/content/l10n/de/a/v.uasset']), 2)
            self.assertEqual(dict(compare_with_game(src, rows, agg))['L10N/de/A/V.uasset'], 'modified')
            agg = aggregate_listings({'a': patch, 'b': patch})
            self.assertEqual(dict(compare_with_game(src, rows, agg))['L10N/de/A/V.uasset'], 'identical')

    def test_empty_listing_is_error(self):
        with self.assertRaises(ValueError):
            aggregate_listings({'pakchunk0.utoc': listing_line('A/B.uasset', b'x'), 'pakchunk1.utoc': 'no entries\n'})

    def test_sidecars_share_worst_verdict(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            c = src / 'P3R/Content'
            put(c / 'Z/S.uasset', b'owner')
            put(c / 'Z/S.ubulk', b'bulk')
            rows = classify(root, src)
            game = parse_retoc_listing(listing_line('Z/S.uasset', b'owner') + listing_line('Z/S.ubulk', b'other'))
            v = dict(compare_with_game(src, rows, game))
            self.assertEqual((v['Z/S.uasset'], v['Z/S.ubulk']), ('modified', 'modified'))
            game = parse_retoc_listing(listing_line('Z/S.uasset', b'owner'))
            v = dict(compare_with_game(src, rows, game))
            self.assertEqual((v['Z/S.uasset'], v['Z/S.ubulk']), ('missing-in-game', 'missing-in-game'))
            game = parse_retoc_listing(listing_line('Z/S.uasset', b'old') + listing_line('Z/S.ubulk', b'bulk'))
            v = dict(compare_with_game(src, rows, game))
            self.assertEqual((v['Z/S.uasset'], v['Z/S.ubulk']), ('modified', 'modified'))

    def test_populate_static_copies_only_modified_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            static = root / 'static'
            verdicts = [('L10N/de/A/V.uasset', 'identical'),
                        ('Xrd777/Font/F_Font.uasset', 'missing-in-game'),
                        ('L10N/en/A/V.uasset', 'modified')]
            copied = populate_static(src, verdicts, static)
            self.assertEqual(sorted(copied), ['L10N/en/A/V.uasset', 'Xrd777/Font/F_Font.uasset'])
            self.assertTrue((static / 'P3R/Content/Xrd777/Font/F_Font.uasset').is_file())
            self.assertFalse((static / 'P3R/Content/L10N/de/A/V.uasset').exists())
            populate_static(src, verdicts, static)  # ідемпотентно
            put(static / 'P3R/Content/Xrd777/Font/F_Font.uasset', b'other')
            with self.assertRaises(FileExistsError):
                populate_static(src, verdicts, static)

    def test_populate_static_skips_font_duplicates_and_always_copies_composite_font(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = make_tree(root)
            put(src / 'P3R/Content/Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset', b'composite')
            static = root / 'static'
            verdicts = [('Xrd777/Font/F.ufont', 'missing-in-game'),
                        ('Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset', 'identical')]
            cats = {'Xrd777/Font/F.ufont': 'font-duplicate'}
            copied = populate_static(src, verdicts, static, cats)
            self.assertEqual(copied, ['Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset'])
            self.assertFalse((static / 'P3R/Content/Xrd777/Font/F.ufont').exists())
            # навіть без рядка у звіті; різний файл у static - помилка
            static2 = root / 'static2'
            self.assertEqual(populate_static(src, [], static2, {}), ['Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset'])
            put(static2 / 'P3R/Content/Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset', b'other')
            with self.assertRaises(FileExistsError):
                populate_static(src, [], static2, {})


class CompareBuilds(unittest.TestCase):
    def _reports(self, base: Path, sha: str = 'aa', unchanged=('u1',), excluded=('e1',)):
        base.mkdir(parents=True)
        (base / 'replacements.json').write_text(json.dumps(
            [{'path': 'P3R/Content/A.uasset', 'input_path': 'P3R/Content/A.uasset', 'sha256': sha}]))
        (base / 'unchanged-assets.json').write_text(json.dumps(list(unchanged)))
        (base / 'excluded-assets.json').write_text(json.dumps(list(excluded)))

    def test_compare_builds_detects_replacement_hash_change(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._reports(root / 'o')
            self._reports(root / 'n')
            self.assertEqual(compare_builds.compare(root / 'o', root / 'n'), [])
            self._reports(root / 'n2', sha='bb')
            msgs = compare_builds.compare(root / 'o', root / 'n2')
            self.assertEqual(len(msgs), 2)
            self.assertTrue(all('P3R/Content/A.uasset' in m for m in msgs))
            self._reports(root / 'n3', unchanged=('u2',), excluded=())
            msgs = compare_builds.compare(root / 'o', root / 'n3')
            self.assertTrue(any('u1' in m for m in msgs))
            self.assertTrue(any('u2' in m for m in msgs))
            self.assertTrue(any('e1' in m for m in msgs))

    def test_additional_assets_compared(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._reports(root / 'o')
            self._reports(root / 'n')
            (root / 'o' / 'additional-assets.json').write_text(json.dumps(
                [{'path': 'P3R/Content/X.uasset', 'template': 't', 'chunk': 'c', 'sha256': 'h1'}]))
            msgs = compare_builds.compare(root / 'o', root / 'n')  # відсутній файл = порожня множина
            self.assertTrue(any('additional-assets' in m and 'X.uasset' in m for m in msgs))
            (root / 'n' / 'additional-assets.json').write_text(json.dumps(
                [{'path': 'P3R/Content/X.uasset', 'template': 't2', 'chunk': 'c2', 'sha256': 'h1'}]))
            self.assertEqual(compare_builds.compare(root / 'o', root / 'n'), [])
            (root / 'n' / 'additional-assets.json').write_text(json.dumps(
                [{'path': 'P3R/Content/X.uasset', 'sha256': 'h2'}]))
            self.assertEqual(len(compare_builds.compare(root / 'o', root / 'n')), 2)

    def test_expected_dropped_filters_only_identical_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._reports(root / 'o', unchanged=('P3R/Content/A/V.uasset', 'P3R/Content/A/W.uasset'),
                          excluded=('P3R/Content/A/V.uasset',))
            self._reports(root / 'n', unchanged=(), excluded=())
            csv_path = root / 'v.csv'
            csv_path.write_text('path,culture,category,size,verdict\n'
                                'A/V.uasset,en,vanilla-template,1,identical\n'
                                'A/W.uasset,en,unknown,1,modified\n', encoding='utf-8')
            dropped = compare_builds.read_expected_dropped(csv_path)
            self.assertEqual(dropped, {'P3R/Content/A/V.uasset'})
            filtered = []
            msgs = compare_builds.compare(root / 'o', root / 'n', dropped, filtered)
            self.assertEqual(len(filtered), 2)
            self.assertEqual(len(msgs), 1)
            self.assertIn('W.uasset', msgs[0])
            # без фільтра - три розбіжності
            self.assertEqual(len(compare_builds.compare(root / 'o', root / 'n')), 3)
            self.assertEqual(compare_builds.main([str(root / 'o'), str(root / 'n'), '--expected-dropped', str(csv_path)]), 1)


class InputValidation(unittest.TestCase):
    def test_vanilla_rejects_empty_retoc(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaises(SystemExit) as cm:
                audit._game_hashes(root, {'RETOC': '', 'GAME_PAKS': d})
            self.assertIn('RETOC', str(cm.exception))

    def test_vanilla_rejects_missing_retoc_file(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit) as cm:
                audit._game_hashes(Path(d), {'RETOC': str(Path(d) / 'nope'), 'GAME_PAKS': d})
            self.assertIn('RETOC', str(cm.exception))

    def test_vanilla_rejects_bad_game_paks(self):
        with tempfile.TemporaryDirectory() as d:
            retoc = put(Path(d) / 'retoc')
            with self.assertRaises(SystemExit) as cm:
                audit._game_hashes(Path(d), {'RETOC': str(retoc), 'GAME_PAKS': str(Path(d) / 'none')})
            self.assertIn('GAME_PAKS', str(cm.exception))

    def test_compare_builds_missing_dir_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            put(root / 'o/replacements.json', b'[]')
            for argv in ([str(root / 'o'), str(root / 'missing')], ['', str(root / 'o')],
                         [str(root / 'o'), str(root)]):
                with self.assertRaises(SystemExit) as cm:
                    compare_builds.main(argv)
                self.assertEqual(cm.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
