"""Wrappers must only delegate to the cross-platform orchestrator."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BuildWrapperTests(unittest.TestCase):
    def test_build_mod_sh_delegates(self):
        text = (ROOT/'dev/scripts/linux/build_mod.sh').read_text(encoding='utf-8')
        self.assertIn('dev/tools/build/build_mod.py', text)
        self.assertIn('"$@"', text)
        self.assertIn('exec python3', text)

    def test_build_mod_sh_help_exits_zero(self):
        result = subprocess.run(['bash', str(ROOT/'dev/scripts/linux/build_mod.sh'), '--help'],
                                capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('usage', result.stdout.lower())

    def test_build_mod_bat_exists_and_delegates(self):
        raw = (ROOT/'dev/scripts/windows/build_mod.bat').read_bytes()
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))
        text = raw.decode('utf-8')
        for needle in ('chcp 65001 >nul', 'cd /d "%~dp0..\\..\\.."',
                       'py -3 dev\\tools\\build\\build_mod.py %*', 'pause', 'exit /b'):
            self.assertIn(needle, text)

    def test_gui_requirements_pinned(self):
        lines = (ROOT/'dev/gui/requirements.txt').read_text(encoding='utf-8').split()
        self.assertEqual(lines, ['PySide6-Essentials>=6.7,<7', 'Pillow>=11,<14'])

    def test_gui_bat_checks_pyside6_not_tkinter(self):
        for name in ('build_gui.bat', 'install_gui_dependencies.bat'):
            raw = (ROOT/'dev/scripts/windows'/name).read_bytes()
            self.assertNotIn(b'\n', raw.replace(b'\r\n', b''), name)
            self.assertNotIn('tkinter', raw.decode('utf-8').lower(), name)
        text = (ROOT/'dev/scripts/windows/build_gui.bat').read_text(encoding='utf-8')
        self.assertIn('import PySide6', text)
        self.assertIn('PIL', text)
        self.assertIn('dev\\gui\\app.py', text)
        self.assertIn('-r dev\\gui\\requirements.txt',
                      (ROOT/'dev/scripts/windows/install_gui_dependencies.bat').read_text(encoding='utf-8'))

    def test_gui_sh_runs_app(self):
        text = (ROOT/'dev/scripts/linux/build_gui.sh').read_text(encoding='utf-8')
        self.assertIn('dev/gui/app.py', text)
        self.assertNotIn('tkinter', text.lower())
        self.assertIn('PySide6', text)


if __name__ == '__main__':
    unittest.main()
