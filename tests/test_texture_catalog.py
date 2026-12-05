import importlib.util
from pathlib import Path
from datetime import datetime, timedelta
import tempfile
import json
import hashlib
import sys
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('catalog',Path(__file__).resolve().parents[1]/'dev/gui/texture_catalog.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class CatalogTests(unittest.TestCase):
    def test_first_discovery_survives_refresh_and_new_file_is_dated_separately(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);a=root/'A.png';a.touch()
            with patch.object(m.time,'time',return_value=100):
                first=m.catalog(root,[str(a)])
            a.write_bytes(b'edit');b=root/'B.dds';b.touch()
            with patch.object(m.time,'time',return_value=200):
                second=m.catalog(root,[str(a),str(b)])
            self.assertEqual(first[str(a)]['seen'],100)
            self.assertEqual(second[str(a)]['seen'],100)
            self.assertEqual(second[str(b)]['seen'],200)
            self.assertEqual(second[str(a)]['modified'],a.stat().st_mtime)

    def test_format_override_search_date_and_sort(self):
        now=datetime(2026,10,27,12);old=(now-timedelta(days=40)).timestamp();new=now.timestamp()
        entries={'UI/A.dds':'A.png','UI/B.dds':'B.dds','Battle/C.dds':'C.png'}
        metadata={'A.png':{'seen':old,'modified':new},'B.dds':{'seen':new,'modified':old},
                  'C.png':{'seen':new,'modified':new},'override.dds':{'seen':new,'modified':new}}
        rows=m.select(entries,{},metadata,search='UI/',fmt='PNG',days=1,now=now)
        self.assertEqual([r[0] for r in rows],['UI/A.dds'])
        self.assertEqual(m.select(entries,{},metadata,search='UI/',fmt='PNG',days=7,date_kind='seen',now=now),[])
        rows=m.select(entries,{'UI/A.dds':'override.dds'},metadata,search='UI/',fmt='DDS',newest=True,now=now)
        self.assertEqual([r[0] for r in rows],['UI/A.dds','UI/B.dds'])
        self.assertEqual(len(m.select(entries,{},metadata,now=now)),3)

    def test_status_uses_published_hashes_and_does_not_guess_from_dates(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);png=root/'texture/png/A.png';dds=root/'texture/dds/A.dds'
            png.parent.mkdir(parents=True);dds.parent.mkdir(parents=True)
            png.write_bytes(b'image');dds.write_bytes(b'compiled')
            entries={'A.dds':'unused'}
            self.assertEqual(m.texture_status(root,entries)['A.dds'],'Не перевірено')
            publication=root/'workspace/texture-publications.json';publication.parent.mkdir()
            publication.write_text(json.dumps({'A.dds':{
                'png_sha256':hashlib.sha256(png.read_bytes()).hexdigest(),
                'dds_sha256':hashlib.sha256(dds.read_bytes()).hexdigest()}}))
            self.assertEqual(m.texture_status(root,entries)['A.dds'],'DDS відповідає PNG')
            png.write_bytes(b'new image')
            self.assertEqual(m.texture_status(root,entries)['A.dds'],'PNG змінено')
            png.unlink()
            self.assertEqual(m.texture_status(root,entries)['A.dds'],'Лише DDS')

    def test_manual_approval_tracks_reviewed_dds_and_source_changes(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dev/tools/dds_l10n'))
        from readiness import mark, clear as unmark, load
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);png=root/'texture/png/A.png';dds=root/'texture/dds/A.dds'
            png.parent.mkdir(parents=True);dds.parent.mkdir(parents=True)
            png.write_bytes(b'drawing');dds.write_bytes(b'reviewed result')
            mark(root,['A.dds'],'ready',by='test')
            self.assertEqual(m.texture_status(root,{'A.dds':'unused'})['A.dds'],'Готовий DDS')
            png.write_bytes(b'new drawing')
            self.assertEqual(m.texture_status(root,{'A.dds':'unused'})['A.dds'],'PNG змінено')
            png.write_bytes(b'drawing');dds.write_bytes(b'another DDS')
            self.assertEqual(m.texture_status(root,{'A.dds':'unused'})['A.dds'],'DDS змінено')
            self.assertEqual(unmark(root,['A.dds']),1)
            self.assertEqual(unmark(root,['A.dds']),0)
            self.assertEqual(load(root),{})
            self.assertEqual(png.read_bytes(),b'drawing')
            self.assertEqual(dds.read_bytes(),b'another DDS')
            self.assertEqual(m.texture_status(root,{'A.dds':'unused'})['A.dds'],'Не перевірено')

    def test_unmark_preserves_other_approvals(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dev/tools/dds_l10n'))
        from readiness import mark, clear as unmark, load
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name in ('A','B'):
                dds=root/'texture/dds'/f'{name}.dds'
                dds.parent.mkdir(parents=True,exist_ok=True)
                dds.write_bytes(name.encode())
            mark(root,['A.dds','B.dds'],'ready',by='test')
            self.assertEqual(unmark(root,['A.dds']),1)
            self.assertEqual(set(load(root)),{'B.dds'})


if __name__=='__main__':unittest.main()
