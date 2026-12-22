"""Tests for the pinned Wonder identity source transformation."""

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plc110_awdl_identity import patch_mac80211, patch_wondertap, replace_once


class IdentityPatchTests(unittest.TestCase):
    """Check identity insertion and rejection of unexpected source layouts."""

    def test_mac80211_adds_parameter_and_validates_before_init(self):
        """The parameter is read-only and reaches the initialization call."""
        source = '#include <linux/etherdevice.h>\nstatic char *virtual_name = VDEV_NAME;\n\tret = wondertap_init(&wonder->wondertap_data, &wondertap_init_params);'
        result = patch_mac80211(source)
        self.assertIn('#include <linux/hex.h>', result)
        self.assertIn('module_param(plc110_awdl_mac, charp, 0444)', result)
        self.assertIn('mac_pton(plc110_awdl_mac, wondertap_init_params.mac_addr)', result)
        self.assertIn('is_valid_ether_addr(wondertap_init_params.mac_addr)', result)
        self.assertLess(result.index('mac_pton('), result.index('ret = wondertap_init('))

    def test_wondertap_uses_supplied_address_or_random_fallback(self):
        """The fallback remains available to callers without an address."""
        result = patch_wondertap('\t\teth_random_addr(wondertap->mac_addr);')
        self.assertIn('memcpy(wondertap->mac_addr, _params->mac_addr, ETH_ALEN)', result)
        self.assertIn('else\n\t\t\teth_random_addr(wondertap->mac_addr)', result)

    def test_unexpected_or_duplicate_fragments_fail(self):
        """Pinned-source changes cannot silently produce a partial patch."""
        for source in ('', 'aa'):
            with self.assertRaises(ValueError):
                replace_once(source, 'a', 'b')
        with self.assertRaises(ValueError):
            patch_mac80211('missing')
        with self.assertRaises(ValueError):
            patch_wondertap('missing')


if __name__ == '__main__':
    unittest.main()
