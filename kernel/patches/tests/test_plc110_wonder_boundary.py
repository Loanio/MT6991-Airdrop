"""Tests for PLC110 channel width and raw RX diagnostics."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)


class WonderBoundaryTest(unittest.TestCase):
    def test_preserves_requested_twenty_mhz(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gl_wondertap.c"
            path.write_text(
                "\t} else if (ucMaxBandwidth >= MAX_BW_40MHZ) {\n"
                "\tif (prWonBssInfo->ucPrimaryChannel == 149 &&\n"
            )
            PORT.honor_wonder_20mhz(path)
            result = path.read_text()
            self.assertEqual(result.count("prWonInfo->channel.bandwidth != 0"), 2)
            self.assertIn("ucMaxBandwidth >= MAX_BW_40MHZ", result)
            self.assertIn("prWonBssInfo->ucPrimaryChannel == 149", result)

    def test_rejects_unknown_bandwidth_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gl_wondertap.c"
            path.write_text("unknown")
            with self.assertRaises(SystemExit):
                PORT.honor_wonder_20mhz(path)
            self.assertEqual(path.read_text(), "unknown")

    def test_counts_after_fill_in_both_rx_paths(self):
        source = (
            '#include "precomp.h"\n'
            '#if CFG_SUPPORT_WONDERTAP\n'
            'static uint8_t nicRxGetWonBssIdx(\n'
            '#endif\n'
            'u_int8_t nicRxHandleWonPkt(struct ADAPTER *prAdapter, struct SW_RFB *prSwRfb) {\n'
            '\tGLUE_SET_PKT_BSS_IDX(prSwRfb->pvPacket, ucBssIndex);\n}\n'
            'void nicRxProcessDataPacket() {\n\tnicRxFillRFB(prAdapter, prSwRfb);\n}\n'
            'void nicRxProcessMgmtPacket() {\n\tnicRxFillRFB(prAdapter, prSwRfb);\n}\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nic_rx.c"
            path.write_text(source)
            PORT.add_wonder_rx_counters(path)
            result = path.read_text()
            self.assertIn("module_param_cb(plc110_won_rx_mgmt", result)
            self.assertIn("module_param_cb(plc110_won_rx_data", result)
            self.assertIn("module_param_cb(plc110_won_rx_routed", result)
            self.assertIn(
                "atomic64_inc(&plc110_won_rx_routed);\n"
                "\tGLUE_SET_PKT_BSS_IDX(prSwRfb->pvPacket, ucBssIndex);", result
            )
            self.assertIn("rfb->fgHdrTran", result)
            self.assertIn("EQUAL_MAC_ADDR(header->aucAddr3, bssid)", result)
            for flag in ("true", "false"):
                self.assertIn(
                    "nicRxFillRFB(prAdapter, prSwRfb);\n#if CFG_SUPPORT_WONDERTAP\n"
                    "\tplc110_won_count_rx(prAdapter, prSwRfb, " + flag + ");", result
                )

    def test_rejects_missing_routing_anchor_without_writing(self):
        source = (
            '#include "precomp.h"\n'
            'static uint8_t nicRxGetWonBssIdx(\n'
            'void nicRxProcessDataPacket() {\n\tnicRxFillRFB(prAdapter, prSwRfb);\n}\n'
            'void nicRxProcessMgmtPacket() {\n\tnicRxFillRFB(prAdapter, prSwRfb);\n}\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nic_rx.c"
            path.write_text(source)
            with self.assertRaises(SystemExit):
                PORT.add_wonder_rx_counters(path)
            self.assertEqual(path.read_text(), source)

    def test_rejects_missing_rx_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nic_rx.c"
            path.write_text('#include "precomp.h"\n')
            with self.assertRaises(SystemExit):
                PORT.add_wonder_rx_counters(path)
            self.assertEqual(path.read_text(), '#include "precomp.h"\n')


if __name__ == "__main__":
    unittest.main()
