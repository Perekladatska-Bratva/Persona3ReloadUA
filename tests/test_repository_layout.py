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
            self.assertIsNone(pattern.search(p.read_text(errors='replace')), p)


if __name__ == '__main__':
    unittest.main()
