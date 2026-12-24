"""Guard versioned PLC110 KSU provider stages against payload collisions."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Plc110ModuleStageVersionTest(unittest.TestCase):
    """Keep changed WLAN payloads on new immutable provider stages."""

    def test_changed_provider_uses_a_new_stage(self):
        """Retain the failed v1.73 payload as rollback while staging v1.74."""
        properties = (ROOT / ".github/ksu-module/module.prop").read_text()
        self.assertIn("version=1.74\nversionCode=108", properties)
        installer = (ROOT / ".github/ksu-module/customize.sh").read_text()
        self.assertIn("STAGE=/metadata/airdrop/ksu-wondertap-v174", installer)
        self.assertIn("PREVIOUS=/metadata/airdrop/ksu-wondertap-v173", installer)
        self.assertIn("WLAN provider stage differs; use a new module version", installer)
        self.assertIn('if [ -e "$STAGE" ]; then', installer)
        self.assertIn('if [ -f "$PREVIOUS/boot-pending" ]; then', installer)
        self.assertIn('if [ -f "$PENDING_STAGE/boot-pending" ]; then', installer)
        self.assertIn('rm -f "$PENDING_STAGE/boot-pending"', installer)

    def test_preinit_and_service_share_the_v174_marker(self):
        """Preinit and service must agree on the immutable stage for each boot."""
        preinit = (ROOT / ".github/ksu-module/preinit/preinit.conf").read_text()
        service = (ROOT / ".github/ksu-module/service.sh").read_text()
        self.assertIn("/metadata/airdrop/ksu-wondertap-v174", preinit)
        self.assertIn("ksu-wondertap-v174/boot-pending", service)
        fallback = service.index("if ! provider_bound;")
        provider_wait = service.index('while [ "$i" -lt 45 ]; do', fallback)
        branch = service[fallback:provider_wait]
        self.assertIn("plc110_wait_for_stable_boot boot_confirmed", branch)
        self.assertIn('rm -f "$PENDING"', branch)
        self.assertIn("provider will retry on the next boot", branch)
        self.assertIn("exit 0", branch)
        success_path = branch[branch.index('echo "Stock WLAN fallback confirmed'):branch.index("exit 0")]
        self.assertNotIn('touch "$MODDIR/disable"', success_path)
        self.assertIn('touch "$MODDIR/disable"', branch)


if __name__ == "__main__":
    unittest.main()
