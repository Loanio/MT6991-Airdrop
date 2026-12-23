"""Tests for PLC110 unicast station activation and transmit selection."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)

QM = """
void qmDetermineStaRecIndex(struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo)
{
    struct BSS_INFO bss = {0};
    struct BSS_INFO *prBssInfo = &bss;
	switch (prBssInfo->eCurrentOPMode) {
    default: prMsduInfo->ucStaRecIndex = 99; return;
    }
}
"""

GL = """
#include "precomp.h"
void wonTxDataMgmt(void) {
		wonPeerAdd(prAdapter, ucBssIndex, prMsgWonTx->addr1, FALSE);
}
uint32_t wonSetupStaRec(void) {
	ucPeerBW = 80;
}
uint32_t wonPeerAddImpl(void) {
	prStaRec = cnmStaRecAlloc(prAdapter);
}
uint32_t wonPeerAddOid(void) {}
static netdev_tx_t __wonHardStartXmit(void) {
		GLUE_SET_PKT_FLAG(prSkb, ENUM_PKT_802_11);
}
netdev_tx_t wonHardStartXmit(void) {}
"""


class UnicastTest(unittest.TestCase):
    """Exercise the generated station selection and activation guards."""

    def test_transmit_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            qm = root / "qm.c"
            qm.write_text(QM)
            PORT.use_wonder_unicast_tx(qm)
            harness = r"""
#include <assert.h>
#include <stddef.h>
#define CFG_SUPPORT_WONDERTAP 1
#define IS_BSS_INDEX_WON(a, b) ((b) == 1)
#define IS_BMCAST_MAC_ADDR(a) ((a)[0] & 1)
#define STA_TYPE_WON 7
#define STA_STATE_3 3
#define WTBL_RESERVED_ENTRY 255
#define STA_REC_INDEX_BMCAST 254
struct BSS_INFO { int eCurrentOPMode; };
struct STA_RECORD { int eStaType, fgIsValid, fgIsTxAllowed, ucStaState, ucWlanIndex, ucIndex; };
struct ADAPTER { struct STA_RECORD *sta; };
struct MSDU_INFO { int ucBssIndex, fgIs802_11, ucStaRecIndex; unsigned char aucEthDestAddr[6]; };
static struct STA_RECORD *cnmGetStaRecByAddress(struct ADAPTER *a, int b, unsigned char *mac) {
    (void)b; (void)mac; return a->sta;
}
""" + qm.read_text() + r"""
int main(void) {
    struct STA_RECORD sta = {7, 1, 1, 3, 4, 8};
    struct ADAPTER adapter = {&sta};
    struct MSDU_INFO frame = {1, 1, 0, {2}};
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 8);
    sta.fgIsValid = 0; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    sta.fgIsValid = 1; sta.fgIsTxAllowed = 0; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    sta.fgIsTxAllowed = 1; sta.ucStaState = 2; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    sta.ucStaState = 3; sta.ucWlanIndex = 255; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    sta.ucWlanIndex = 4; sta.eStaType = 2; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    sta.eStaType = 7; frame.aucEthDestAddr[0] = 1; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.aucEthDestAddr[0] = 2; adapter.sta = NULL; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.fgIs802_11 = 0; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
    frame.fgIs802_11 = 1; frame.ucBssIndex = 2; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
    return 0;
}
"""
            (root / "test.c").write_text(harness)
            subprocess.run(["cc", "-std=c11", str(root / "test.c"), "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)

    def test_peer_setup_and_bandwidth(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gl.c"
            path.write_text(GL)
            PORT.enable_wonder_peer_tx(path)
            result = path.read_text()
            self.assertIn("cnmGetStaRecByAddress(adapter, bss, address)", result)
            self.assertIn("msg->prMsduInfo = NULL", result)
            self.assertIn("atomic_cmpxchg(&plc110_won_peer_pending, 0, 1)", result)
            self.assertIn("atomic_set(&plc110_won_peer_pending, 0)", result)
            self.assertIn("return count < 4;", result)
            self.assertIn("plc110_won_queue_peer(prAdapter, ucBssIndex, hdr->addr1)", result)
            self.assertIn("ucPeerBW = 20;", result)

    def test_unexpected_layout_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gl.c"
            original = GL.replace("ucPeerBW = 80;", "ucPeerBW = 40;")
            path.write_text(original)
            with self.assertRaises(SystemExit):
                PORT.enable_wonder_peer_tx(path)
            self.assertEqual(path.read_text(), original)


if __name__ == "__main__":
    unittest.main()
