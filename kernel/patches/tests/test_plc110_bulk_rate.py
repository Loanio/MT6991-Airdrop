"""Exercise the PLC110 Wonder bulk-rate descriptor policy."""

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

FIXTURE = r"""
#include "precomp.h"
void nic_txd_v3_set_pkt_fixed_rate_option(
    struct ADAPTER *prAdapter, struct MSDU_INFO *prMsduInfo,
    uint16_t u2RateCode, uint8_t ucBandwidth, u_int8_t fgShortGI,
    u_int8_t fgDynamicBwRts)
{
    uint8_t ucRateIdx;
    uint8_t ucSpeIdx = 0;
	ucSpeIdx = getSpeIdx(prAdapter, prMsduInfo);
    switch (u2RateCode) {
    case RATE_CCK_1M_LONG: ucRateIdx = 1; break;
    case RATE_OFDM_6M: ucRateIdx = 6; break;
    case RATE_OFDM_12M: ucRateIdx = 12; break;
    case RATE_OFDM_18M: ucRateIdx = 18; break;
    case RATE_OFDM_24M: ucRateIdx = 24; break;
    default: ucRateIdx = 99; break;
    }
    prMsduInfo->u4FixedRateOption = ucRateIdx;
    prMsduInfo->ucRateMode = MSDU_RATE_MODE_MANUAL_DESC;
}
"""

HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef uint8_t u_int8_t;
typedef long long atomic64_t;
#define ATOMIC64_INIT(x) (x)
#define atomic64_inc(p) (++*(p))
#define atomic64_read(p) (*(long long *)(p))
#define scnprintf snprintf
#define module_param_cb(a, b, c, d)
struct kernel_param { void *arg; };
struct kernel_param_ops { int (*get)(char *, const struct kernel_param *); };
#define RATE_CCK_1M_LONG 1
#define RATE_OFDM_6M 6
#define RATE_OFDM_12M 12
#define RATE_OFDM_18M 18
#define RATE_OFDM_24M 24
#define MSDU_RATE_MODE_MANUAL_DESC 1
#define STA_REC_INDEX_BMCAST 254
#define TX_PACKET_OS 0
#define TX_PACKET_MGMT 3
#define TX_PACKET_TYPE_DATA 0
#define TX_PACKET_TYPE_MGMT 1
#define BAND_2G4 1
#define IS_BSS_INDEX_WON(a, i) ((i) == 2)
#define IS_BMCAST_MAC_ADDR(a) ((a)[0] & 1)
#define GET_BSS_INFO_BY_INDEX(a, i) ((a)->bss)
struct BSS_INFO { int eBand; unsigned int u4CoexPhyRateLimit; };
struct ADAPTER { struct BSS_INFO *bss; int spe; };
struct MSDU_INFO {
    int ucRateMode, eSrc, ucPacketType, ucStaRecIndex, fgIs802_11;
    int ucMacHeaderLength, u2FrameLength, ucBssIndex, u4FixedRateOption;
    uint8_t aucEthDestAddr[6];
};
static int getSpeIdx(struct ADAPTER *a, struct MSDU_INFO *m) {
    (void)m; return a->spe;
}
"""

MAIN = r"""
static void check_rate(struct ADAPTER *adapter, struct MSDU_INFO *frame,
                       int rate, int expected)
{
    frame->ucRateMode = MSDU_RATE_MODE_MANUAL_DESC;
    nic_txd_v3_set_pkt_fixed_rate_option(adapter, frame, rate, 0, 0, 0);
    assert(frame->u4FixedRateOption == expected);
}

int main(void)
{
    struct BSS_INFO bss = {BAND_2G4, 0};
    struct ADAPTER adapter = {&bss, 0};
    struct MSDU_INFO frame = {
        .eSrc = TX_PACKET_OS, .ucPacketType = TX_PACKET_TYPE_DATA,
        .ucStaRecIndex = STA_REC_INDEX_BMCAST, .fgIs802_11 = 1,
        .ucMacHeaderLength = 26, .u2FrameLength = 512,
        .ucBssIndex = 2, .aucEthDestAddr = {2}
    };
    check_rate(&adapter, &frame, 6, CFG_SUPPORT_WONDERTAP ? 24 : 6);
    frame.u2FrameLength = 511;
    check_rate(&adapter, &frame, 6, 6);
    frame.u2FrameLength = 600;
    frame.eSrc = TX_PACKET_MGMT;
    check_rate(&adapter, &frame, 6, 6);
    frame.eSrc = TX_PACKET_OS; frame.ucPacketType = TX_PACKET_TYPE_MGMT;
    check_rate(&adapter, &frame, 6, 6);
    frame.ucPacketType = TX_PACKET_TYPE_DATA; frame.ucMacHeaderLength = 24;
    check_rate(&adapter, &frame, 6, 6);
    frame.ucMacHeaderLength = 26; frame.fgIs802_11 = 0;
    check_rate(&adapter, &frame, 6, 6);
    frame.fgIs802_11 = 1; frame.ucStaRecIndex = 1;
    check_rate(&adapter, &frame, 6, 6);
    frame.ucStaRecIndex = STA_REC_INDEX_BMCAST; frame.aucEthDestAddr[0] = 1;
    check_rate(&adapter, &frame, 6, 6);
    frame.aucEthDestAddr[0] = 2; frame.ucBssIndex = 1;
    check_rate(&adapter, &frame, 6, 6);
    frame.ucBssIndex = 2; adapter.bss = NULL;
    check_rate(&adapter, &frame, 6, 6);
    adapter.bss = &bss; bss.eBand = 2;
    check_rate(&adapter, &frame, 6, 6);
    bss.eBand = BAND_2G4; bss.u4CoexPhyRateLimit = 1;
    check_rate(&adapter, &frame, 6, 6);
    bss.u4CoexPhyRateLimit = 0; adapter.spe = 0x18;
    check_rate(&adapter, &frame, 6, 6);
    adapter.spe = 0;
    check_rate(&adapter, &frame, 24, 24);
#if CFG_SUPPORT_WONDERTAP
    assert(plc110_won_bulk_rate == 1);
#endif
    return 0;
}
"""


class BulkRateTest(unittest.TestCase):
    """Check rate selection and preservation of unrelated traffic."""

    def test_descriptor_policy(self):
        """Compile the transformed C with Wonder enabled and disabled."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "tx.c"
            source.write_text(FIXTURE)
            PORT.patch_wonder_bulk_rate(source)
            transformed = source.read_text().replace('#include "precomp.h"', "")
            transformed = transformed.replace("#include <linux/atomic.h>", "")
            transformed = transformed.replace("#include <linux/module.h>", "")
            # The descriptor also handles raw management buffers.
            self.assertNotIn("kalGetPacketBuf", transformed)
            self.assertNotIn("kalQueryPacketLength", transformed)
            self.assertNotIn("prPacket", transformed.split("void nic_txd_v3")[1].split("switch (")[1])
            (root / "test.c").write_text(HARNESS + transformed + MAIN)
            for enabled in (0, 1):
                subprocess.run(["cc", "-std=c11", f"-DCFG_SUPPORT_WONDERTAP={enabled}",
                                str(root / "test.c"), "-o", str(root / "test")], check=True)
                subprocess.run([str(root / "test")], check=True)

    def test_unknown_layout_is_rejected(self):
        """Avoid modifying an unrecognized vendor file."""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "tx.c"
            source.write_text('#include "precomp.h"\n')
            with self.assertRaises(ValueError):
                PORT.patch_wonder_bulk_rate(source)
            self.assertEqual(source.read_text(), '#include "precomp.h"\n')


if __name__ == "__main__":
    unittest.main()
