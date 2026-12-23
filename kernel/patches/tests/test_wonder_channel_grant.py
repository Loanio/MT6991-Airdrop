"""Tests for the PLC110 Wonder channel grant renewal port."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)

SOURCE = """void wonFsmRunEventTimeout(struct ADAPTER *prAdapter, uintptr_t ptr)
{
\t\tif (prWonChnlReqInfo->fgIsChannelRequested)
\t\t\twonFuncReleaseCh(prAdapter, ucBssIndex,
\t\t\t\tprWonChnlReqInfo);
}
static void wonStartBssReqCh(struct ADAPTER *prAdapter)
{
\tprChnlReqInfo->u4MaxInterval = 500; /* ms */
}
void wonChGrant(struct ADAPTER *prAdapter, struct MSG_HDR *prMsgHdr)
{
\tnicUpdateBssEx(prAdapter, prMsgChGrant->ucBssIndex, FALSE);
}
"""


class WonderChannelGrantTest(unittest.TestCase):
    """Validate the generated channel request lifecycle."""

    def test_renews_only_active_normal_state_and_matching_grants(self):
        """The generated code checks state, BSS and token before renewal."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            path.write_text(SOURCE)
            PORT.renew_wonder_channel_grant(path)
            result = path.read_text()
            self.assertIn("u4MaxInterval = PLC110_WON_LEASE_MS", result)
            self.assertIn("eCurrentState == WON_ROLE_STATE_NORMAL_TR", result)
            self.assertIn("fgIsWONRunning && IS_BSS_ACTIVE(prWonBssInfo)", result)
            self.assertIn("wonFuncAcquireCh(prAdapter, ucBssIndex, prWonChnlReqInfo)", result)
            self.assertIn("role->ucBssIndex == prMsgChGrant->ucBssIndex", result)
            self.assertIn("role->rChnlReqInfo.ucSeqNumOfChReq == prMsgChGrant->ucTokenID", result)
            self.assertIn("prMsgChGrant->u4GrantInterval / 2", result)
            self.assertIn("delay > PLC110_WON_RENEW_MS", result)
            self.assertLess(result.index("wonFuncReleaseCh("), result.index("wonFuncAcquireCh("))

    def test_rejects_duplicate_and_changed_vendor_layout_without_writing(self):
        """Unexpected source is never partially rewritten."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            path.write_text(SOURCE)
            PORT.renew_wonder_channel_grant(path)
            patched = path.read_text()
            with self.assertRaises(SystemExit):
                PORT.renew_wonder_channel_grant(path)
            self.assertEqual(path.read_text(), patched)
            for old in ("500; /* ms */", "wonFuncReleaseCh(", "nicUpdateBssEx("):
                changed = SOURCE.replace(old, "unexpected(")
                path.write_text(changed)
                with self.assertRaises(SystemExit):
                    PORT.renew_wonder_channel_grant(path)
                self.assertEqual(path.read_text(), changed)


if __name__ == "__main__":
    unittest.main()
