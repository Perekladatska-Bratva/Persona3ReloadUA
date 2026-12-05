import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'dev/gui'))
from core import catalog  # noqa: E402
from core import _paths  # noqa: E402,F401
import readiness  # noqa: E402


def make_dds(path, fmt='BC7', w=8, h=4):
    head = bytearray(128)
    head[0:4] = b'DDS '
    struct.pack_into('<I', head, 4, 124)
    struct.pack_into('<II', head, 12, h, w)
    struct.pack_into('<I', head, 76, 32)
    struct.pack_into('<I', head, 80, 4)
    data = b''
    if fmt == 'BC7':
        head[84:88] = b'DX10'
        data = struct.pack('<5I', 98, 3, 0, 1, 0)
    else:
        head[84:88] = fmt.encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(head)+data+b'\0'*16)


def make_png(path, w=8, h=4):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+struct.pack('>I', 13)+b'IHDR'
                     + struct.pack('>II', w, h)+b'\x08\x06\0\0\0'+b'\0'*8)


def make_template(root, rel):
    p = root/'dev/tools/dds_l10n/source'/Path(rel).with_suffix('.uasset')
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'x')


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.root = Path(self._d.name)
        self.addCleanup(self._d.cleanup)

    def rows(self, **kw):
        return {r.rel: r for r in catalog.build_catalog(self.root, **kw)}

    def test_union_of_dds_and_png_with_templates(self):
        make_dds(self.root/'texture/dds/A/one.dds'); make_template(self.root, 'A/one.dds')
        make_png(self.root/'texture/png/A/two.png'); make_template(self.root, 'A/two.dds')
        make_png(self.root/'texture/png/A/three.png')  # no template
        rows = self.rows()
        self.assertEqual(sorted(rows), ['A/one.dds', 'A/two.dds'])
        self.assertEqual(rows['A/two.dds'].fmt, '—')
        self.assertIsNone(rows['A/two.dds'].dds)
        self.assertEqual(rows['A/one.dds'].folder, 'A')

    def test_source_priority_and_override(self):
        for n in ('d', 'p', 'o'):
            make_dds(self.root/f'texture/dds/{n}.dds'); make_template(self.root, f'{n}.dds')
        make_png(self.root/'texture/png/p.png')
        make_png(self.root/'texture/png/o.png')
        ov = self.root/'artist.png'; make_png(ov)
        rows = self.rows(overrides={'o.dds': ov})
        self.assertEqual([rows[k].source for k in ('d.dds', 'p.dds', 'o.dds')],
                         ['DDS', 'PNG', 'override'])
        self.assertEqual(rows['o.dds'].override, ov)
        self.assertIsNone(rows['p.dds'].override)

    def test_format_and_size_from_header(self):
        make_dds(self.root/'texture/dds/a.dds', 'BC7', 16, 8); make_template(self.root, 'a.dds')
        make_dds(self.root/'texture/dds/b.dds', 'DXT5', 4, 4); make_template(self.root, 'b.dds')
        rows = self.rows()
        self.assertEqual((rows['a.dds'].fmt, rows['a.dds'].size), ('BC7', (16, 8)))
        self.assertEqual(rows['b.dds'].fmt, 'BC3')

    def test_truncated_headers_do_not_crash(self):
        (self.root/'texture/png/p').mkdir(parents=True)
        (self.root/'texture/png/p/t.png').write_bytes(b'\x89PNG\r\n\x1a\n'+b'\0'*5)
        make_template(self.root, 'p/t.dds')
        d = self.root/'texture/dds/p'; d.mkdir(parents=True)
        (d/'c.dds').write_bytes(b'DDS '+b'\0'*20)
        (d/'g.dds').write_bytes(b'garbage')
        for n in ('c', 'g'):
            make_template(self.root, f'p/{n}.dds')
        rows = self.rows()
        self.assertEqual(sorted(rows), ['p/c.dds', 'p/g.dds', 'p/t.dds'])
        self.assertIsNone(rows['p/t.dds'].size)
        for n in ('c', 'g'):
            self.assertEqual((rows[f'p/{n}.dds'].fmt, rows[f'p/{n}.dds'].size), ('—', None))

    def test_typeless_dxgi(self):
        make_dds(self.root/'texture/dds/a.dds'); make_template(self.root, 'a.dds')
        p = self.root/'texture/dds/a.dds'
        b = bytearray(p.read_bytes()); struct.pack_into('<I', b, 128, 97); p.write_bytes(bytes(b))
        self.assertEqual(self.rows()['a.dds'].fmt, 'BC7')

    def _sample(self):
        for rel in ('X/UI/a.dds', 'X/UI/b.dds', 'X/Menu/c.dds', 'Y/d.dds'):
            make_dds(self.root/'texture/dds'/rel); make_template(self.root, rel)
        return {r.rel: r for r in catalog.build_catalog(self.root)}

    def test_filters_combine(self):
        rows = self._sample()
        rows['X/UI/a.dds'].status = 'ready'
        rows['X/UI/b.dds'].status = 'untested'; rows['X/UI/b.dds'].previous = 'ready'
        rows['X/Menu/c.dds'].status = 'untested'; rows['X/Menu/c.dds'].previous = 'ready'
        lst = list(rows.values())
        F = catalog.FilterSpec
        self.assertEqual(len(catalog.apply(lst, F())), 4)
        self.assertEqual([r.rel for r in catalog.apply(lst, F(statuses=frozenset({'ready'})))], ['X/UI/a.dds'])
        self.assertEqual(len(catalog.apply(lst, F(only_reset=True))), 2)
        self.assertEqual([r.rel for r in catalog.apply(lst, F(only_reset=True, folder='X/UI', search='B.DDS'))],
                         ['X/UI/b.dds'])
        self.assertEqual(len(catalog.apply(lst, F(folder='X'))), 3)
        self.assertEqual(catalog.apply(lst, F(folder='X/U')), [])
        self.assertEqual(catalog.apply(lst, F(sources=frozenset({'PNG'}))), [])
        self.assertEqual(catalog.apply(lst, F(dds_states=frozenset({'current'}))), [])

    def test_folder_counts(self):
        rows = list(self._sample().values())
        self.assertEqual(catalog.folder_counts(rows),
                         {'X': 3, 'X/UI': 2, 'X/Menu': 1, 'Y': 1})

    def test_reset_row_keeps_who_marked(self):
        make_dds(self.root/'texture/dds/a.dds'); make_png(self.root/'texture/png/a.png')
        make_template(self.root, 'a.dds')
        readiness.mark(self.root, ['a.dds'], 'ready', by='me', note='ok')
        r = self.rows()['a.dds']
        self.assertEqual((r.status, r.by, r.note), ('ready', 'me', 'ok'))
        make_png(self.root/'texture/png/a.png', 9, 9)
        r = self.rows()['a.dds']
        self.assertEqual((r.status, r.previous, r.by), ('untested', 'ready', 'me'))

    @unittest.skipUnless((ROOT/'texture/dds').exists(), 'no real textures')
    def test_catalog_of_real_repo_has_492_rows(self):
        t = time.time()
        rows = catalog.build_catalog(ROOT)
        print(f'real catalog: {len(rows)} rows in {time.time()-t:.2f}s')
        self.assertGreaterEqual(len(rows), 492)
        self.assertTrue(all(r.fmt for r in rows))


if __name__ == '__main__':
    unittest.main()
