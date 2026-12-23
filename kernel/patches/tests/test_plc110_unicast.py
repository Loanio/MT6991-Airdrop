"""Exercise the PLC110 Wonder unicast selection and asynchronous peer boundary."""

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
    """Verify isolation, readiness checks and fallback for raw Wonder TX."""

    def test_queue_selection(self):
        """Compile the transformed selection for both feature configurations."""
        source = """#include "precomp.h"
void qmSetTxPacketDescTemplate(struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo)
{
	/* Check the Tx descriptor template is valid */
    prMsduInfo->fgIsTXDTemplateValid = 1;
}
void qmDetermineStaRecIndex(struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo)
{
    struct BSS_INFO *prBssInfo = &prAdapter->bss;
    struct STA_RECORD *prTempStaRec = 0;
\tswitch (prBssInfo->eCurrentOPMode) {
    default: prMsduInfo->ucStaRecIndex = 99; return;
    }
}
"""
        transformed = PORT.update_wonder_peer_queue(source)
        transformed = transformed.replace('#include "precomp.h"', "")
        transformed = transformed.replace("#include <linux/atomic.h>", "")
        transformed = transformed.replace("#include <linux/module.h>", "")
        harness = r"""
#include <assert.h>
#include <stdio.h>
typedef long long atomic64_t;
struct kernel_param { void *arg; };
struct kernel_param_ops { int (*get)(char *, const struct kernel_param *); };
#define FALSE 0
#define ATOMIC64_INIT(x) (x)
#define atomic64_inc(p) (++*(p))
#define atomic64_read(p) (*(long long *)(p))
#define module_param_cb(a,b,c,d)
#define scnprintf snprintf
#define STA_REC_INDEX_BMCAST 254
#define STA_TYPE_WON 5
#define STA_STATE_3 3
#define IS_BSS_INDEX_WON(a,b) ((b) == 1)
#define IS_BMCAST_MAC_ADDR(a) ((a)[0] & 1)
struct STA_RECORD { int eStaType, fgIsValid, fgIsTxAllowed, ucStaState, ucIndex; };
struct BSS_INFO { int eCurrentOPMode; };
struct ADAPTER { struct BSS_INFO bss; struct STA_RECORD *peer; };
struct MSDU_INFO { int ucBssIndex, fgIs802_11, ucStaRecIndex; unsigned char aucEthDestAddr[6]; int fgIsTXDTemplateValid, u4Option, prPacket; };
#define MSDU_OPT_NO_AGGREGATE 4
static int kalQueryPacketLength(int length) { return length; }
static struct STA_RECORD *cnmGetStaRecByAddress(struct ADAPTER *a, int b, unsigned char *c)
{
    (void)b; (void)c;
    return a->peer;
}
"""
        harness += transformed + r"""
int main(void)
{
    struct STA_RECORD peer = {STA_TYPE_WON, 1, 1, STA_STATE_3, 7};
    struct ADAPTER adapter = {{0}, &peer};
    struct MSDU_INFO frame = {1, 1, 7, {2}, 0, 0, 1200};
    qmSetTxPacketDescTemplate(&adapter, &frame);
#if CFG_SUPPORT_WONDERTAP
    assert(!frame.fgIsTXDTemplateValid && frame.u4Option == MSDU_OPT_NO_AGGREGATE);
    frame.ucStaRecIndex = STA_REC_INDEX_BMCAST; frame.u4Option = 0;
    qmSetTxPacketDescTemplate(&adapter, &frame);
    assert(frame.fgIsTXDTemplateValid && !frame.u4Option);
#else
    assert(frame.fgIsTXDTemplateValid);
#endif
    qmDetermineStaRecIndex(&adapter, &frame);
#if CFG_SUPPORT_WONDERTAP
    assert(frame.ucStaRecIndex == 7);
    frame.prPacket = 100; qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.prPacket = 1200;
    peer.fgIsValid = 0;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    peer.fgIsValid = 1; peer.fgIsTxAllowed = 0;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    peer.fgIsTxAllowed = 1; peer.ucStaState = 2;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    peer.ucStaState = 3; peer.eStaType = 4;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    peer.eStaType = STA_TYPE_WON; frame.aucEthDestAddr[0] = 1;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 254);
    frame.fgIs802_11 = 0;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
    frame.fgIs802_11 = 1; frame.ucBssIndex = 2;
    qmDetermineStaRecIndex(&adapter, &frame); assert(frame.ucStaRecIndex == 99);
#else
    assert(frame.ucStaRecIndex == 99);
#endif
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test.c").write_text(harness)
            for enabled in (0, 1):
                subprocess.run(["cc", "-std=c11", f"-DCFG_SUPPORT_WONDERTAP={enabled}",
                                str(root / "test.c"), "-o", str(root / "test")], check=True)
                subprocess.run([str(root / "test")], check=True)

    def test_glue_serializes_peer_creation(self):
        """Keep frames moving while a single peer request is pending."""
        source = """#include "precomp.h"
uint32_t wonPeerAddImpl(void) {
\t\tcnmStaRecChangeState(prAdapter, prStaRec,
\t\t\tSTA_STATE_3);
}
void wonTxDataMgmt(void) {
\t\twonPeerAdd(prAdapter, ucBssIndex, prMsgWonTx->addr1, FALSE);
}
static netdev_tx_t __wonHardStartXmit(void) {
#if CFG_WONDERTAP_AUTO_ADD_STA
    WON_MSG_TX_DATA
#endif
    transmit();
}
netdev_tx_t wonHardStartXmit(void) {}
"""
        result = PORT.update_wonder_peer_glue(source)
        self.assertIn("qmSetStaRecTxAllowed(prAdapter, prStaRec, TRUE)", result)
        self.assertIn("atomic_cmpxchg(&plc110_won_peer_pending, 0, 1)", result)
        self.assertIn("prSkb->len >= 1000", result)
        self.assertIn("prMsgWonTx->prMsduInfo = NULL", result)
        self.assertEqual(result.count("atomic_set(&plc110_won_peer_pending, 0)"), 2)
        self.assertIn("transmit();", result)
        self.assertLess(result.index("wonPeerAdd(prAdapter"), result.index("atomic_set("))

    def test_unexpected_layout_is_rejected(self):
        """Avoid applying a partial patch to an unknown vendor layout."""
        with self.assertRaises(ValueError):
            PORT.update_wonder_peer_queue("unexpected")
        with self.assertRaises(ValueError):
            PORT.update_wonder_peer_glue("unexpected")
        with self.assertRaises(ValueError):
            PORT.replace_in_function("void f(void) {\n}\n", "void f(", "missing", "")


if __name__ == "__main__":
    unittest.main()
