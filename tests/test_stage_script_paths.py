"""Stage scripts must write to build/staging (P3R_STAGING), never to UnrealEssentials."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DDS_SCRIPT = ROOT/'dev/tools/dds_l10n/repack_dds_all_l10n.py'
LOAD = (
    "import importlib.util,sys;"
    "s=importlib.util.spec_from_file_location('m',sys.argv[1]);"
    "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
    "print(m.OUT_CONTENT_ROOT);print(m.OUT_EN_ROOT)"
)


def load_paths(env_staging):
    env = {k: v for k, v in os.environ.items() if k != 'P3R_STAGING'}
    if env_staging is not None:
        env['P3R_STAGING'] = env_staging
    out = subprocess.run([sys.executable, '-c', LOAD, str(DDS_SCRIPT)], env=env,
                         capture_output=True, text=True, check=True).stdout.split('\n')
    return Path(out[0]), Path(out[1])


class StageScriptPaths(unittest.TestCase):
    def test_no_script_references_unrealessentials(self):
        files = [*ROOT.glob('dev/scripts/**/*.sh'), *ROOT.glob('dev/scripts/**/*.bat'),
                 DDS_SCRIPT, *ROOT.glob('dev/tools/build/*.py')]
        for p in files:
            self.assertNotIn('UnrealEssentials', p.read_text(errors='replace'), p)

    def test_dds_repack_output_follows_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp)/'build'/'staging'
            content, en = load_paths(str(staging))
            self.assertEqual(content, staging/'P3R'/'Content')
            self.assertEqual(en, staging/'P3R'/'Content'/'L10N'/'en')

    def test_dds_repack_output_defaults_to_build_staging(self):
        content, _ = load_paths(None)
        self.assertEqual(content, ROOT/'build'/'staging'/'P3R'/'Content')

    def test_shell_scripts_parse(self):
        for p in ROOT.glob('dev/scripts/**/*.sh'):
            subprocess.run(['bash', '-n', str(p)], check=True)

    def test_shell_scripts_use_staging_variable(self):
        for name in ('repack_linux.sh', 'repack_dds.sh', 'pack_linux.sh'):
            text = (ROOT/'dev/scripts/linux'/name).read_text()
            self.assertIn('P3R_STAGING', text, name)

    def test_bat_scripts_use_staging_and_keep_guard(self):
        for name in ('repack_bmd.bat', 'repack_dt.bat'):
            text = (ROOT/'dev/scripts/windows'/name).read_bytes().decode()
            self.assertIn('if not defined P3R_STAGING', text, name)
            self.assertIn('%P3R_STAGING%\\P3R\\Content\\L10N\\en', text, name)
            self.assertIn('L10N\\en', text.split('OUT_DIR:~-7')[1], name)
            self.assertNotIn('\n', text.replace('\r\n', ''), f'{name} must stay CRLF')


class PackLinuxPrecedence(unittest.TestCase):
    @unittest.skipUnless(sys.platform != 'win32', 'bash')
    def test_env_overrides_config_local_env(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            script = tmp/'dev/scripts/linux/pack_linux.sh'
            script.parent.mkdir(parents=True)
            shutil.copy2(ROOT/'dev/scripts/linux/pack_linux.sh', script)
            (tmp/'config.local.env').write_text('RETOC=/cfg/retoc\nGAME_PAKS=/cfg/paks\nFONT_PAK=/cfg/f.pak\n')
            base = {k: v for k, v in os.environ.items()
                    if k not in ('RETOC', 'GAME_PAKS', 'FONT_PAK', 'P3R_PACK_MEMORY_MB', 'P3R_PACK_TIMEOUT')}
            base['P3R_PRINT_SETTINGS'] = '1'

            def run(extra):
                return subprocess.run(['bash', str(script)], env={**base, **extra},
                                      capture_output=True, text=True, check=True).stdout.splitlines()
            out = run({})
            self.assertIn('RETOC=/cfg/retoc', out)
            self.assertIn('GAME_PAKS=/cfg/paks', out)
            out = run({'RETOC': '/env/retoc', 'P3R_PACK_TIMEOUT': '5'})
            self.assertIn('RETOC=/env/retoc', out)
            self.assertIn('GAME_PAKS=/cfg/paks', out)
            self.assertIn('P3R_PACK_TIMEOUT=5', out)


if __name__ == '__main__':
    unittest.main()
