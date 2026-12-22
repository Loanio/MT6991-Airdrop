"""Tests for the PLC110 Wonder module package validation."""

import importlib.util
from pathlib import Path
import unittest

PACKAGE = Path(__file__).resolve().parents[3] / 'app/src/main/radio/package-mt6991.py'
SPEC = importlib.util.spec_from_file_location('plc110_package', PACKAGE)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class WonderPackageTests(unittest.TestCase):
    """Reject incompatible modules before building the APK."""

    def test_validates_aarch64_identity_module(self):
        """Accept an AArch64 ELF containing the PLC110 parameter."""
        data = bytearray(20)
        data[:6] = b'\x7fELF\x02\x01'
        data[18:20] = (183).to_bytes(2, 'little')
        data.extend(b'plc110_awdl_mac')
        self.assertEqual(module.validate_wonder_module(bytes(data)), bytes(data))

    def test_rejects_wrong_architecture_and_missing_parameter(self):
        """An old module and a non-AArch64 binary both fail packaging."""
        for data in (b'', b'\x7fELF\x02\x01' + bytes(14), b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\x00'):
            with self.assertRaises(ValueError):
                module.validate_wonder_module(data)


if __name__ == '__main__':
    unittest.main()
