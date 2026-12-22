"""Check the ordering of PLC110 provider and Wonder module builds."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/build-plc110-kmods-a15.yml"


class Plc110BuildOrderTest(unittest.TestCase):
    """Keep Wonder linked only after the MediaTek WLAN provider is built."""

    def test_wonder_build_follows_provider(self):
        """Require the generated WLAN symbol versions before linking Wonder."""
        workflow = WORKFLOW.read_text()
        generic = workflow.split("      - name: Build modules and verify imported symbol CRCs", 1)[1]
        generic, wlan = generic.split("      - name: Build Ace 5 Ultra WLAN with WonderTap", 1)
        wlan, wonder = wlan.split("      - name: Bind WonderTap to the exported MediaTek provider", 1)
        wonder = wonder.split("      - name: Package module build results", 1)[0]
        self.assertNotIn('M="$WONDER_SRC"', generic)
        self.assertNotIn('M="$WONDER_SRC"', wlan)
        self.assertIn('KBUILD_EXTRA_SYMBOLS="$WLAN_SRC/Module.symvers"', wonder)
        self.assertLess(wonder.index('test -s "$WLAN_SRC/Module.symvers"'),
                        wonder.index('M="$WONDER_SRC"'))
        self.assertIn("ieee80211_alloc_hw_nm", wonder)
        self.assertIn("Wonder symbol ABI mismatch", wonder)


if __name__ == "__main__":
    unittest.main()
