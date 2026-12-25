"""Exercise the module selection guard used by the PLC110 installer."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALLER = ROOT / 'app/src/main/radio/install.sh'
KSU_SERVICE = ROOT / '.github/ksu-module/service.sh'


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
            path.write_bytes(b'\x7fELF\x00plc110_awdl_mac')
            self.assertTrue(accepted())

    def test_installer_keeps_the_bundled_wonder_module(self):
        """The provider shim may be copied from KSU while Wonder remains bundled."""
        source = INSTALLER.read_text()
        self.assertIn('plc110_wonder_is_compatible "$STAGE/kernel/wonder.ko"', source)
        self.assertNotIn('cp -f "$KSU_MODULE/kernel/wonder.ko" "$STAGE/kernel/wonder.ko"', source)
        self.assertIn('cp -f "$KSU_MODULE/kernel/mtk_wonder_dev.ko" "$STAGE/kernel/mtk_wonder_dev.ko"', source)


class RadioReadyTests(unittest.TestCase):
    """Check provider validation, including v1.73 fallback recovery."""

    def test_running_provider_prerequisites(self):
        """Require the running WLAN and CCCI providers and the Wonder symbol."""
        script = (ROOT / 'app/src/main/radio/plc110-radio-ready.sh').read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modules = root / 'modules'
            symbols = root / 'kallsyms'
            shim = root / 'shim.ko'
            wonder = root / 'wonder.ko'
            ksu = root / 'ksu'
            module = ksu / 'mt6991_z_airdrop_wondertap'
            (module / 'kernel').mkdir(parents=True)
            (module / 'kernel/mtk_wonder_dev.ko').write_bytes(b'shim')
            (module / 'kernel/wonder.ko').write_bytes(b'wonder')
            (module / 'kernel.release').write_text('6.6.89')
            script = (script.replace('/data/adb/modules', str(ksu))
                      .replace('/proc/modules', str(modules))
                      .replace('/proc/kallsyms', str(symbols))
                      .replace('/sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready',
                               str(root / 'ccci-marker')))
            path = root / 'ready.sh'
            path.write_text(script)

            def status():
                return subprocess.run(['sh', str(path), str(shim), str(wonder)],
                                      capture_output=True).returncode

            self.assertEqual(status(), 78)
            shim.write_bytes(b'shim')
            wonder.write_bytes(b'wonder')
            self.assertEqual(status(), 78)
            wlan = 'wlan_drv_gen4m_6991_6653 1 0 - Live 0x0\n'
            modules.write_text(wlan)
            self.assertEqual(status(), 78)
            modules.write_text(wlan + 'ccci_md_all 1 0 - Live 0x0\n')
            self.assertEqual(status(), 78)
            symbols.write_text('00000000 T dhd_wonder_priv [other_module]\n')
            self.assertEqual(status(), 78)
            symbols.write_text('00000000 T dhd_wonder_priv [wlan_drv_gen4m_6991_6653]\n')
            self.assertEqual(status(), 0)
            modules.write_text('ccci_md_all 1 0 - Live 0x0\n')
            self.assertEqual(status(), 78)

    def test_stock_fallback_clears_pending_before_provider_timeout(self):
        """A healthy rollback boot clears pending and leaves KSU enabled for retry."""
        source = KSU_SERVICE.read_text()
        match = re.search(r'PENDING=(/metadata/airdrop/ksu-wondertap-v\d+)/boot-pending', source)
        self.assertIsNotNone(match)
        pending = source.index(f'PENDING={match.group(1)}/boot-pending')
        fallback = source.index('if ! provider_bound;', pending)
        next_candidate = source.index('\n\n    if ! plc110_wait_for_stable_boot boot_confirmed', fallback)
        branch = source[fallback:next_candidate]
        self.assertLess(pending, fallback)
        self.assertIn('plc110_wait_for_stable_boot boot_confirmed', branch)
        self.assertIn('rm -f "$PENDING"', branch)
        self.assertIn('provider will retry on the next boot', branch)
        self.assertIn('touch "$MODDIR/disable"', branch)
        success = branch.index('echo "Stock WLAN fallback confirmed; provider will retry on the next boot"')
        success_exit = branch.index('exit 0', success)
        self.assertNotIn('touch "$MODDIR/disable"', branch[success:success_exit])

    def test_awdl_mss_matches_protocol_and_fits_interface_mtu(self):
        """Keep SYN/SYN-ACK MSS at the receiver's 1344-byte AWDL limit."""
        session = (ROOT / 'app/src/main/radio/plc110-session.sh').read_text()
        self.assertIn('PLC110_AWDL_TCP_MSS=1344', session)
        self.assertEqual(session.count('--set-mss "$PLC110_AWDL_TCP_MSS"'), 2)
        self.assertNotIn('--set-mss 600', session)
        self.assertLessEqual(40 + 60 + 1344, 1450)

    def test_install_and_session_check_before_starting(self):
        """Reject an unavailable provider before stopping or starting the radio."""
        installer = INSTALLER.read_text()
        session = (ROOT / 'app/src/main/radio/plc110-session.sh').read_text()
        package = (ROOT / 'app/src/main/radio/package-mt6991.py').read_text()
        self.assertLess(installer.index('sh "$STAGE/bin/plc110-radio-ready.sh"'),
                        installer.index('STOPPED=1'))
        self.assertLess(session.index('sh "$D/bin/plc110-radio-ready.sh"'),
                        session.index('sh "$D/bin/stack.sh" up'))
        self.assertIn('"plc110-radio-ready.sh"', package)


if __name__ == '__main__':
    unittest.main()
