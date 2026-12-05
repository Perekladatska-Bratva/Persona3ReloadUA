import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RepositoryLayoutTests(unittest.TestCase):
    def test_docs_do_not_mention_reloaded(self):
        pattern = re.compile(r'UnrealEssentials|Reloaded|ModConfig|p3rpc\.essentials|UTOC\.Stream', re.I)
        docs = [ROOT / 'README.md', *ROOT.glob('docs/*.md'), *ROOT.glob('docs/*.txt'),
                ROOT / 'dev/gui/README.md', *ROOT.glob('dev/tools/*/*.txt')]
        for p in docs:
            if p.name == 'REPOSITORY_REORGANIZATION.md':
                continue  # історичний розділ дозволено
            m = pattern.search(p.read_text(errors='replace'))
            self.assertIsNone(m, msg=f'{p}: {m.group(0) if m else ""}')

    def test_root_has_no_reloaded_artifacts(self):
        for name in ('ModConfig.json', 'icon.png', 'UnrealEssentials'):
            self.assertFalse((ROOT / name).exists(), name)

    def test_static_font_is_present(self):
        self.assertTrue((ROOT / 'mod/static/P3R/Content/Xrd777/Font/Font_FOT-SkipStd-E_Font.uasset').is_file())

    def test_readme_documents_native_install(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('~mods/', text)
        self.assertIn('pakchunk999-Ukrainian_P', text)


if __name__ == '__main__':
    unittest.main()
