"""Save-name conversion must preserve every original language and row identity."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as E

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'dev/tools/dt'))
from save_place_localization import build_converter, read_place_table, read_conversion_table
PLACE=ROOT/'dev/tools/dt/source/Xrd777/Field/Data/DataTable/Texts/DT_FldPlaceName.uasset'
CONVERTER=ROOT/'dev/tools/dt/save-localize-source/Xrd777/UI/Tables/SaveDataLocalize/DT_FldPlaceNameConvert.uasset'
STAGING=ROOT/'build/staging/P3R/Content/L10N/en'
DT_REL='Xrd777/Field/Data/DataTable/Texts/DT_FldPlaceName.uasset'
DLL=ROOT/'dev/tools/dt/linux/P3RDtTool.dll'
TRANSLATED=STAGING/DT_REL

def dt_tool_available():
    return DLL.is_file() and shutil.which('dotnet') is not None

def require_dt_tool(test):
    # Locally a missing tool skips; in CI it must fail so tests never go silent.
    if dt_tool_available():
        return
    message='P3RDtTool.dll або dotnet недоступні'
    if os.environ.get('CI'):
        raise AssertionError(message+' (CI: тест не може бути пропущений)')
    test.skipTest(message)

class SavePlaceTest(unittest.TestCase):
    translated=TRANSLATED
    _tmp=None

    @classmethod
    def setUpClass(cls):
        # The translated table is build output; use staging when present,
        # otherwise generate it from the Ukrainian DT XML with the DT tool.
        if TRANSLATED.is_file():
            return
        if not dt_tool_available():
            if os.environ.get('CI'):
                raise AssertionError('P3RDtTool.dll або dotnet недоступні (CI: тест не може бути пропущений)')
            cls.translated=None
            return
        cls._tmp=tempfile.TemporaryDirectory()
        out=Path(cls._tmp.name)/'L10N/en'
        out.mkdir(parents=True)
        result=subprocess.run(['dotnet',str(DLL),'--batch-import-xml',str(ROOT/'translations/uk/dt_xml'),
                               str(ROOT/'dev/tools/dt/source'),str(out),'--force'],capture_output=True,text=True)
        if result.returncode!=0:
            raise RuntimeError('DT import failed: '+result.stdout+result.stderr)
        cls.translated=out/DT_REL

    @classmethod
    def tearDownClass(cls):
        if cls._tmp is not None:
            cls._tmp.cleanup()

    def test_no_translation_preserves_converter_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'converter.uasset'
            result=build_converter(PLACE,PLACE,CONVERTER,target)
            self.assertEqual(result['translated_mappings_added'],0)
            self.assertEqual(target.read_bytes(),CONVERTER.read_bytes())

    def test_original_languages_and_school_mapping_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'converter.uasset'
            if self.translated is None:
                require_dt_tool(self)
            result=build_converter(PLACE,self.translated,CONVERTER,target)
            _,_,before=read_conversion_table(CONVERTER.read_bytes())
            _,_,after=read_conversion_table(target.read_bytes())
            self.assertEqual([r['bytes'] for r in before],[r['bytes'] for r in after[:len(before)]])
            pairs={(r['number'],r['name']) for r in after}
            self.assertIn((2,'Будівля школи'),pairs)
            self.assertIn((3,'Будівля школи'),pairs)
            self.assertIn((24,'Станція «Іватодай»'),pairs)
            _,_,place_rows=read_place_table(self.translated.read_bytes())
            self.assertEqual(next(r['value'] for r in place_rows if r['index']==2),'Будівля школи')
            self.assertTrue(result['original_rows_byte_identical'])
            self.assertEqual(len({r['key'] for r in after}),len(after))

    def test_scanner_recovers_school_building_and_noop_is_identical(self):
        require_dt_tool(self)
        with tempfile.TemporaryDirectory() as folder:
            xml=Path(folder)/'export.xml';output=Path(folder)/'noop.uasset'
            def run(*args):
                result=subprocess.run(['timeout','40s','dotnet',str(ROOT/'dev/tools/dt/linux/P3RDtTool.dll'),*map(str,args)],capture_output=True,text=True,env={**os.environ,'DOTNET_GCHeapHardLimit':'0x10000000'})
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            run('--export-text-xml',PLACE,xml)
            nodes=E.parse(xml).getroot().findall('Text')
            restored=next(e for e in nodes if e.get('offset')=='0xC2C')
            self.assertEqual(restored.findtext('Source'),'School Building')
            self.assertEqual(restored.get('role'),'value')
            run('--import-text-xml',PLACE,xml,output)
            self.assertEqual(output.read_bytes(),PLACE.read_bytes())

if __name__=='__main__':unittest.main()
