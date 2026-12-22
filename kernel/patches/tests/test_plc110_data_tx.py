"""Regression tests for raw PLC110 AWDL transmit classification."""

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

WLAN = """u_int8_t wlanProcessTxFrame(struct ADAPTER *prAdapter, void *prPacket)
{
	if (kalQoSFrameClassifierAndPacketInfo(prAdapter, prPacket, &info))
		return TRUE;
}
"""
TX = """u_int8_t nicTxFillMsduInfo(struct ADAPTER *prAdapter,
			   struct MSDU_INFO *prMsduInfo, void *prPacket)
{
	kalGetEthDestAddr(prAdapter->prGlueInfo, prPacket,
			  prMsduInfo->aucEthDestAddr);
	/* Add dummy Tx done */
	return TRUE;
}
"""


class WonderDataTxTest(unittest.TestCase):
    """Check the generated driver changes and execute the classifier on a host."""

    def test_patches_both_functions(self):
        with tempfile.TemporaryDirectory() as directory:
            wlan = Path(directory) / "wlan_lib.c"
            tx = Path(directory) / "nic_tx.c"
            wlan.write_text(WLAN)
            tx.write_text(TX)
            PORT.patch_wonder_data_tx(wlan, tx)
            self.assertIn(PORT.WONDER_DATA_TX_CLASSIFIER, wlan.read_text())
            result = tx.read_text()
            self.assertIn("COPY_MAC_ADDR(prMsduInfo->aucEthDestAddr, pucFrame + 4)", result)
            self.assertIn("prMsduInfo->fgIs802_11 = TRUE", result)
            self.assertIn("prMsduInfo->fgIs802_3 = FALSE", result)
            self.assertIn("kalGetEthDestAddr", result)

    def test_preserves_vendor_wonder_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            wlan = Path(directory) / "wlan_lib.c"
            tx = Path(directory) / "nic_tx.c"
            wlan.write_text(WLAN)
            vendor = TX.replace(
                "\tkalGetEthDestAddr(prAdapter->prGlueInfo, prPacket,\n"
                "\t\t\t  prMsduInfo->aucEthDestAddr);",
                "\tif (IS_BSS_INDEX_WON(prAdapter, index))\n"
                "\t\tCOPY_MAC_ADDR(prMsduInfo->aucEthDestAddr,\n"
                "\t\t\tprWlanHeader->aucAddr1);",
            )
            tx.write_text(vendor)
            PORT.patch_wonder_data_tx(wlan, tx)
            self.assertIn("prWlanHeader->aucAddr1", tx.read_text())
            self.assertIn("prMsduInfo->fgIs802_11 = TRUE", tx.read_text())

    def test_rejects_unexpected_layout_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            wlan = Path(directory) / "wlan_lib.c"
            tx = Path(directory) / "nic_tx.c"
            wlan.write_text(WLAN)
            tx.write_text(TX.replace("/* Add dummy Tx done */", "/* changed */"))
            original = tx.read_text()
            with self.assertRaises(SystemExit):
                PORT.patch_wonder_data_tx(wlan, tx)
            self.assertEqual(wlan.read_text(), WLAN)
            self.assertEqual(tx.read_text(), original)

    def test_classifier_on_qos_frames(self):
        harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#define CFG_SUPPORT_WONDERTAP 1
#define TRUE 1
#define FALSE 0
#define ENUM_PKT_802_11 0
#define BIT(n) (1u << (n))
struct ADAPTER { int won; };
struct packet { unsigned flags, bss, tid, header, length, time; uint8_t *data; };
#define GLUE_TEST_PKT_FLAG(p, flag) ((p)->flags & BIT(flag))
#define GLUE_GET_PKT_BSS_IDX(p) ((p)->bss)
#define IS_BSS_INDEX_WON(a, idx) ((a)->won && (idx) == 1)
#define GLUE_GET_PKT_PRIVATE_COMMON_DATA(p) (p)
#define u2Flag flags
#define GLUE_SET_PKT_TID(p, x) ((p)->tid = (x))
#define GLUE_SET_PKT_HEADER_LEN(p, x) ((p)->header = (x))
#define GLUE_SET_PKT_FRAME_LEN(p, x) ((p)->length = (x))
#define GLUE_SET_PKT_ARRIVAL_TIME(p, x) ((p)->time = (x))
static unsigned kalQueryPacketLength(struct packet *p) { return p->length; }
static void kalGetPacketBuf(struct packet *p, uint8_t **data) { *data = p->data; }
static unsigned kalGetTimeTick(void) { return 42; }
static int classify(struct ADAPTER *prAdapter, struct packet *prPacket)
{
"""
        harness += PORT.WONDER_DATA_TX_CLASSIFIER
        harness += r"""
    return 2;
}
int main(void)
{
    uint8_t data[26] = { 0x88, 0x08 };
    struct ADAPTER adapter = { 1 };
    struct packet packet = { .flags = 3, .bss = 1, .length = 26, .data = data };
    data[24] = 5;
    assert(classify(&adapter, &packet) == TRUE);
    assert(packet.flags == 1 && packet.tid == 5 && packet.header == 26 && packet.time == 42);
    packet.length = 25;
    assert(classify(&adapter, &packet) == FALSE);
    packet.length = 65536;
    assert(classify(&adapter, &packet) == FALSE);
    packet.length = 26;
    packet.data = NULL;
    assert(classify(&adapter, &packet) == FALSE);
    packet.data = data;
    data[0] = 0x08;
    assert(classify(&adapter, &packet) == FALSE);
    data[0] = 0x88;
    data[1] = 0x03;
    assert(classify(&adapter, &packet) == FALSE);
    data[1] = 0x80;
    assert(classify(&adapter, &packet) == FALSE);
    data[1] = 0;
    data[24] = 8;
    assert(classify(&adapter, &packet) == FALSE);
    data[24] = 0;
    adapter.won = 0;
    assert(classify(&adapter, &packet) == 2);
    adapter.won = 1;
    packet.bss = 0;
    assert(classify(&adapter, &packet) == 2);
    packet.bss = 1;
    packet.flags = 0;
    assert(classify(&adapter, &packet) == 2);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            source.write_text(harness)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
