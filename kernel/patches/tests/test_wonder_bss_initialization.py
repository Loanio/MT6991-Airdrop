"""Tests for initializing the PLC110 Wonder BSS with its final addresses."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)

SOURCE = """static uint8_t wonFsmInit(struct ADAPTER *prAdapter, uint8_t aucMacAddr[]);
void init(void) {
\tif (!IS_BSS_INDEX_WON(prAdapter,
\t\tprNetDevPriv->ucBssIdx)) {
\t\tprNetDevPriv->ucBssIdx =
\t\t\twonFsmInit(prAdapter, aucMacAddr);
\t}
}
static uint8_t wonFsmInit(
\tstruct ADAPTER *prAdapter,
\tuint8_t aucMacAddr[])
{
\tCOPY_MAC_ADDR(prWonBssInfo->aucOwnMacAddr,
\t\t      aucMacAddr);
\tnicUpdateBss(prAdapter, prWonBssInfo->ucBssIndex);
\tnicActivateNetwork(prAdapter, prWonBssInfo->ucBssIndex);
}
int glSetupWON(void) {
\tprNetDevPriv->ucBssIdx = wonFsmInit(prAdapter, aucIntfMac);
\tif (prNetDevPriv->ucBssIdx == MAX_BSSID_NUM)
\t\tDBGLOG(WON, ERROR, "wonFsmInit failed.\\n");
\t/* Currently wpasupplicant can't support create interface. */
\t/* so initial the corresponding data structure here. */
\twlanBindBssIdxToNetInterface(
\t\tprGlueInfo,
\t\tprNetDevPriv->ucBssIdx,
\t\t(void *) prWONInfo->aprRoleHandler);
}
"""


class WonderBssInitializationTest(unittest.TestCase):
    def test_addresses_precede_firmware_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            path.write_text(SOURCE)
            PORT.defer_wonder_bss_initialization(path)
            result = path.read_text()
            self.assertIn("wonFsmInit(prAdapter, aucMacAddr, params->bssid)", result)
            self.assertIn("COPY_MAC_ADDR(prWonBssInfo->aucBSSID, aucBssid)", result)
            self.assertLess(result.index("COPY_MAC_ADDR(prWonBssInfo->aucBSSID"),
                            result.index("nicUpdateBss("))
            self.assertNotIn("wonFsmInit(prAdapter, aucIntfMac)", result)
            self.assertIn("return WONDERTAP_STATUS_FAIL", result)
            self.assertIn("prNetDevPriv->ucBssIdx >= MAX_BSSID_NUM", result)

    def test_unexpected_vendor_layout_is_left_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            path.write_text(SOURCE.replace("aucIntfMac", "changed"))
            original = path.read_text()
            with self.assertRaises(SystemExit):
                PORT.defer_wonder_bss_initialization(path)
            self.assertEqual(path.read_text(), original)


if __name__ == "__main__":
    unittest.main()
