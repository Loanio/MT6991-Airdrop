"""Guard versioned PLC110 KSU provider stages against payload collisions."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Plc110ModuleStageVersionTest(unittest.TestCase):
    """Keep changed WLAN payloads on new immutable provider stages."""

    def test_changed_provider_uses_a_new_stage(self):
        properties = (ROOT / ".github/ksu-module/module.prop").read_text()
        self.assertIn("version=1.71\nversionCode=105", properties)
        installer = (ROOT / ".github/ksu-module/customize.sh").read_text()
        self.assertIn("STAGE=/metadata/airdrop/ksu-wondertap-v171", installer)
        self.assertIn("PREVIOUS=/metadata/airdrop/ksu-wondertap-v170", installer)
        self.assertIn("WLAN provider stage differs; use a new module version", installer)
        self.assertIn('if [ -e "$STAGE" ]; then', installer)


if __name__ == "__main__":
    unittest.main()
