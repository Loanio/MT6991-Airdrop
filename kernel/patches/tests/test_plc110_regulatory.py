"""Tests for preserving the platform WLAN regulatory domain during Wonder sessions."""

import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "port_wondertap_wlan.py"
SPEC = importlib.util.spec_from_file_location("wonder_port", SCRIPT)
assert SPEC and SPEC.loader
PORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORT)

COUNTRY = ("\t/* Country Code */\n"
           "\twondertapSetCountryCode(\n"
           "\t\tprAdapter,\n"
           "\t\tparams->country_code);")
SOURCE = ("static int wondertap_init(\nvoid)\n{\n" + COUNTRY + "\n}\n"
          "static void wondertap_deinit(\nvoid)\n{\n" + COUNTRY + "\n}\n"
          "void explicit_country_command(void)\n{\n"
          "\twondertapSetCountryCode(prAdapter, country);\n}\n")


class WonderRegulatoryTest(unittest.TestCase):
    """Check that session lifecycle never writes a global country setting."""

    def test_preserves_explicit_country_command(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            path.write_text(SOURCE)
            PORT.preserve_wonder_regulatory_domain(path)
            result = path.read_text()
            self.assertNotIn("params->country_code", result)
            self.assertEqual(result.count("Retain the platform regulatory domain"), 2)
            self.assertIn("wondertapSetCountryCode(prAdapter, country);", result)

    def test_rejects_unexpected_vendor_layout_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gl_wondertap.c"
            source = SOURCE.replace("params->country_code", "other", 1)
            path.write_text(source)
            with self.assertRaises(SystemExit):
                PORT.preserve_wonder_regulatory_domain(path)
            self.assertEqual(path.read_text(), source)


if __name__ == "__main__":
    unittest.main()
