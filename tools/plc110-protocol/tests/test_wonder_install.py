"""Exercise the module selection guard used by the PLC110 installer."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALLER = ROOT / 'app/src/main/radio/install.sh'


class WonderInstallTests(unittest.TestCase):
    """The installer accepts the bundled module only when it has the identity parameter."""

    def test_guard_accepts_new_module_and_rejects_old_or_missing_module(self):
        """Exercise the actual shell guard with representative module contents."""
        source = INSTALLER.read_text()
        start = source.index('plc110_wonder_is_compatible() {')
        end = source.index('\n}\n', start) + 2
        guard = source[start:end]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'wonder.ko'
            def accepted():
                return subprocess.run(
                    ['sh', '-c', guard + '\nplc110_wonder_is_compatible "$1"', 'guard', str(path)],
                    capture_output=True,
                ).returncode == 0
            self.assertFalse(accepted())
            path.write_bytes(b'old module')
            self.assertFalse(accepted())
            path.write_bytes(b'\x7fELF\x00plc110_awdl_mac\x00')
            self.assertTrue(accepted())

    def test_installer_keeps_the_bundled_wonder_module(self):
        """The provider shim may be copied from KSU while Wonder remains bundled."""
        source = INSTALLER.read_text()
        self.assertIn('plc110_wonder_is_compatible "$STAGE/kernel/wonder.ko"', source)
        self.assertNotIn('cp -f "$KSU_MODULE/kernel/wonder.ko" "$STAGE/kernel/wonder.ko"', source)
        self.assertIn('cp -f "$KSU_MODULE/kernel/mtk_wonder_dev.ko" "$STAGE/kernel/mtk_wonder_dev.ko"', source)


if __name__ == '__main__':
    unittest.main()
