"""Tests for the PLC110 Wonder action-frame routing port."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)

SOURCE = """uint32_t nicRxProcessActionFrame(struct ADAPTER *prAdapter,
        struct SW_RFB *prSwRfb)
{
    if (!nicIsActionFrameValid(prSwRfb))
        return WLAN_STATUS_INVALID_PACKET;
    prActFrame = (struct WLAN_ACTION_FRAME *) prSwRfb->pvHeader;
\tif (nicIsUnprotectedRobustActionFrame(prAdapter, prSwRfb)) {
        return WLAN_STATUS_INVALID_PACKET;
    }
    ordinary_wifi_dispatch();
#if CFG_SUPPORT_WONDERTAP
\tif (prAdapter->fgIsWONRegistered) {
\t\twonRxProcessActionFrame(prAdapter, prSwRfb);
\t\treturn WLAN_STATUS_PENDING;
\t}
#endif
    return WLAN_STATUS_SUCCESS;
}
"""

class WonderActionRoutingTest(unittest.TestCase):
    def test_routes_only_awdl_before_wifi_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nic_rx.c"
            path.write_text(SOURCE)
            PORT.route_wonder_action_frames(path)
            result = path.read_text()
            self.assertTrue(PORT.wonder_action_routed(result))
            self.assertFalse(PORT.wonder_action_routed(SOURCE))
            self.assertEqual(result.count("wonRxProcessActionFrame("), 1)
            self.assertIn("EQUAL_MAC_ADDR(prHdr->aucAddr3, aucAwdlBssid)", result)
            self.assertLess(result.index("nicIsActionFrameValid"), result.index("wonRxProcessActionFrame"))
            self.assertLess(result.index("wonRxProcessActionFrame"), result.index("nicIsUnprotectedRobustActionFrame"))
            self.assertLess(result.index("wonRxProcessActionFrame"), result.index("ordinary_wifi_dispatch"))

    def test_rejects_unexpected_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nic_rx.c"
            path.write_text(SOURCE.replace("fgIsWONRegistered", "other"))
            with self.assertRaises(SystemExit):
                PORT.route_wonder_action_frames(path)
            self.assertIn("other", path.read_text())

if __name__ == "__main__":
    unittest.main()
