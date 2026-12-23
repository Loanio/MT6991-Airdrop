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
#include <stddef.h>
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
#define BAND_2G4 1
#define IS_BSS_INDEX_WON(a, i) ((i) == 2)
#define IS_BMCAST_MAC_ADDR(a) ((a)[0] & 1)
#define GET_BSS_INFO_BY_INDEX(a, i) ((a)->bss)
struct BSS_INFO { int eBand; unsigned int u4CoexPhyRateLimit; };
struct ADAPTER { struct BSS_INFO *bss; int spe; };
struct packet { int length; uint8_t *data; };
struct MSDU_INFO {
    int ucRateMode, ucStaRecIndex, fgIs802_11, ucBssIndex, u4FixedRateOption;
    uint8_t aucEthDestAddr[6];
    struct packet *prPacket;
};
static int getSpeIdx(struct ADAPTER *a, struct MSDU_INFO *m) {
    (void)m; return a->spe;
}
static int kalQueryPacketLength(struct packet *p) { return p->length; }
static void kalGetPacketBuf(struct packet *p, uint8_t **out) { *out = p->data; }
"""

MAIN = r"""
int main(void)
{
    uint8_t data[] = {0x08};
    struct packet packet = {600, data};
    struct BSS_INFO bss = {BAND_2G4, 0};
    struct ADAPTER adapter = {&bss, 0};
    struct MSDU_INFO frame = {MSDU_RATE_MODE_MANUAL_DESC, STA_REC_INDEX_BMCAST,
        1, 2, 0, {2}, &packet};
    int expected = CFG_SUPPORT_WONDERTAP ? 24 : 6;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == expected);
    frame.ucRateMode = MSDU_RATE_MODE_MANUAL_DESC;
    packet.length = 511;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    packet.length = 512;
    frame.aucEthDestAddr[0] = 1;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    frame.aucEthDestAddr[0] = 2;
    frame.ucBssIndex = 1;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    frame.ucBssIndex = 2;
    bss.eBand = 2;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    bss.eBand = BAND_2G4; bss.u4CoexPhyRateLimit = 1;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    bss.u4CoexPhyRateLimit = 0; adapter.spe = 0x18;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    adapter.spe = 0; data[0] = 0;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 6, 0, 0, 0);
    assert(frame.u4FixedRateOption == 6);
    data[0] = 0x08;
    nic_txd_v3_set_pkt_fixed_rate_option(&adapter, &frame, 24, 0, 0, 0);
    assert(frame.u4FixedRateOption == 24);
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
