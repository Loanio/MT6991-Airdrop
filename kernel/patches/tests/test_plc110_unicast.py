"""Regression tests for MT6991 Wonder peer-STA transmit selection."""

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


class WonderTransmitTest(unittest.TestCase):
    """Verify Wonder unicast uses MTK peer records and falls back safely."""

    def test_peer_sta_ack_path_and_bmc_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            qm = root / "qm.c"
            qm.write_text("""
void qmDetermineStaRecIndex(struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo)
{
    struct BSS_INFO *prBssInfo = &prAdapter->bss;
\tswitch (prBssInfo->eCurrentOPMode) {
    default: prMsduInfo->ucStaRecIndex = 99; return;
    }
}
""")
            PORT.use_wonder_peer_tx(qm)
            harness = """
#include <assert.h>
#include <stdint.h>
#define CFG_SUPPORT_WONDERTAP 1
#define IS_BSS_INDEX_WON(a, b) ((b) == 1)
#define STA_REC_INDEX_BMCAST 254
#define IS_BMCAST_MAC_ADDR(a) ((a)[0] & 1)
struct STA_RECORD { uint8_t ucIndex; int fgIsInUse; };
struct BSS_INFO { int eCurrentOPMode; };
struct ADAPTER { struct BSS_INFO bss; struct STA_RECORD *peer; };
struct MSDU_INFO {
    int ucBssIndex, fgIs802_11, ucStaRecIndex;
    uint8_t aucEthDestAddr[6];
};
struct STA_RECORD *cnmGetStaRecByAddress(
    struct ADAPTER *adapter, uint8_t bss, uint8_t *address)
{
    (void)bss; (void)address;
    return adapter->peer;
}
""" + qm.read_text() + """
int main(void) {
    struct STA_RECORD peer = {7, 1};
    struct ADAPTER adapter = {{0}, &peer};
    struct MSDU_INFO frame = {1, 1, 0, {2, 0, 0, 0, 0, 2}};
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 7);
    adapter.peer = 0;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.aucEthDestAddr[0] = 1;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.fgIs802_11 = 0;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
    frame.fgIs802_11 = 1; frame.ucBssIndex = 2;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
    return 0;
}
"""
            (root / "test.c").write_text(harness)
            subprocess.run(["cc", "-std=c11", str(root / "test.c"), "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)

    def test_driver_port_preserves_automatic_peer_creation(self):
        source = SCRIPT.read_text()
        self.assertIn("use_wonder_peer_tx(base_root / \"nic/que_mgt.c\")", source)
        self.assertNotIn("disable_wonder_peer_add(base_root", source)


if __name__ == "__main__":
    unittest.main()
