"""Regression tests for the PLC110 firmware-safe Wonder transmit boundary."""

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
    """Verify raw Wonder frames do not allocate firmware stations."""

    def test_bmc_descriptor_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            qm = root / "qm.c"
            qm.write_text("""
void qmDetermineStaRecIndex(struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo)
{
    struct BSS_INFO *prBssInfo = &prAdapter->bss;
	switch (prBssInfo->eCurrentOPMode) {
    default: prMsduInfo->ucStaRecIndex = 99; return;
    }
}
""")
            PORT.use_wonder_bmc_tx(qm)
            harness = """
#include <assert.h>
#define CFG_SUPPORT_WONDERTAP 1
#define IS_BSS_INDEX_WON(a, b) ((b) == 1)
#define STA_REC_INDEX_BMCAST 254
struct BSS_INFO { int eCurrentOPMode; };
struct ADAPTER { struct BSS_INFO bss; };
struct MSDU_INFO { int ucBssIndex, fgIs802_11, ucStaRecIndex; };
""" + qm.read_text() + """
int main(void) {
    struct ADAPTER adapter = {{0}};
    struct MSDU_INFO frame = {1, 1, 0};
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

    def test_automatic_peer_creation_is_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gl.c"
            path.write_text("""static netdev_tx_t __wonHardStartXmit(void) {
#if CFG_WONDERTAP_AUTO_ADD_STA
    wonPeerAdd();
#endif
    transmit();
}
netdev_tx_t wonHardStartXmit(void) {}
""")
            PORT.disable_wonder_peer_add(path)
            self.assertNotIn("wonPeerAdd()", path.read_text())
            self.assertIn("transmit()", path.read_text())


if __name__ == "__main__":
    unittest.main()
