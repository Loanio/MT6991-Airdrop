"""Verify PLC110 AWDL identity patching and its build integration."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "kernel/patches/plc110_awdl_identity.py"
SPEC = importlib.util.spec_from_file_location("plc110_awdl_identity", SCRIPT)
assert SPEC and SPEC.loader
IDENTITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IDENTITY)


class Plc110AwDlIdentityTest(unittest.TestCase):
    """Check the identity parameter and the pinned source transformations."""

    def test_supplied_address_reaches_wondertap(self):
        """Pass a validated address through to the vendor initialization."""
        mac = ('#include <linux/etherdevice.h>\nstatic char *virtual_name = VDEV_NAME;\n'
               '\tret = wondertap_init(&wonder->wondertap_data, &wondertap_init_params);')
        tap = '\t\teth_random_addr(wondertap->mac_addr);'
        patched_mac = IDENTITY.patch_mac80211(mac)
        patched_tap = IDENTITY.patch_wondertap(tap)
        self.assertIn("module_param(plc110_awdl_mac, charp, 0444)", patched_mac)
        self.assertIn("mac_pton(plc110_awdl_mac", patched_mac)
        self.assertIn("is_valid_ether_addr(wondertap_init_params.mac_addr)", patched_mac)
        self.assertIn("memcpy(wondertap->mac_addr, _params->mac_addr, ETH_ALEN)", patched_tap)
        self.assertIn("eth_random_addr(wondertap->mac_addr)", patched_tap)

    def test_rejects_missing_anchors(self):
        """Reject changed source layouts before creating an incomplete patch."""
        with self.assertRaises(ValueError):
            IDENTITY.patch_mac80211("unexpected")
        with self.assertRaises(ValueError):
            IDENTITY.patch_wondertap("unexpected")

    def test_identity_is_applied_before_build(self):
        """Run the patch in the kernel workflow before any Wonder compilation."""
        workflow = (ROOT / ".github/workflows/build-plc110-kmods-a15.yml").read_text()
        self.assertLess(workflow.index("kernel/patches/plc110_awdl_identity.py"),
                        workflow.index("      - name: Build modules and verify imported symbol CRCs"))


if __name__ == "__main__":
    unittest.main()
