"""Tests for the PLC110 KernelSU package and provider loader."""

import importlib.util
import gzip
from pathlib import Path
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / ".github/ksu-module"
SPEC = importlib.util.spec_from_file_location("ksu_package", TEMPLATE / "package_plc110_ksu.py")
assert SPEC and SPEC.loader
PACKAGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PACKAGE)


def elf(metadata: bytes) -> bytes:
    """Build a minimal AArch64 ELF header for package validation tests."""
    header = bytearray(64)
    header[:6] = b"\x7fELF\x02\x01"
    header[18:20] = (183).to_bytes(2, "little")
    return bytes(header) + metadata


class PackageTest(unittest.TestCase):
    def test_rejects_wrong_architecture_and_missing_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "module.ko"
            path.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                PACKAGE.require_module(path, "wonder")
            path.write_bytes(elf(b"name=wonder\0"))
            with self.assertRaises(ValueError):
                PACKAGE.require_module(path, "wonder")

    def test_packages_matching_modules_and_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modules = root / "modules"
            modules.mkdir()
            for name, filename, marker in (
                ("cfg80211", "cfg80211.ko", b""),
                ("mac80211", "mac80211.ko", b""),
                (PACKAGE.WLAN, PACKAGE.WLAN + "-wondertap.ko", b"dhd_wonder_priv"),
                ("wonder", "wonder.ko", b"parm=plc110_awdl_mac:"),
                ("mtk_wonder_dev", "mtk_wonder_dev.ko", ("depends=" + PACKAGE.WLAN).encode()),
            ):
                (modules / filename).write_bytes(elf(
                    f"name={name}\0vermagic={PACKAGE.KERNEL_RELEASE} ".encode() + marker))
            helper = root / "helper"
            helper.write_bytes(elf(b"helper"))
            radio = root / "radio.zip"
            with ZipFile(radio, "w") as archive:
                archive.writestr("owly_coex.ko", b"coex")
            output = root / "output.zip"
            PACKAGE.package(TEMPLATE, modules, helper, radio, output)
            with ZipFile(output) as archive:
                self.assertEqual(gzip.decompress(archive.read(f"payload/{PACKAGE.WLAN}.ko.gz")),
                                 (modules / (PACKAGE.WLAN + "-wondertap.ko")).read_bytes())
                self.assertIn(PACKAGE.STAGE.encode(), archive.read("preinit/preinit.conf"))
                self.assertEqual(archive.read("radio/owly_coex.ko"), b"coex")
                self.assertEqual((archive.getinfo("preinit/bin/bind-gzip").external_attr >> 16) & 0o777, 0o755)

    def test_direct_provider_load_does_not_use_legacy_address(self):
        source = (ROOT / "app/src/main/radio/stack.sh").read_text()
        start = source.index("load_shim() {")
        end = source.index("\n}\n", start) + 3
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "mtk_wonder_dev.ko").write_bytes(
                ("depends=" + PACKAGE.WLAN).encode())
            shell = """
KO=$1
VENDOR=wlan_drv_gen4m_6991_6653
LOG=/dev/null
log() { :; }
insmod() { printf 'loaded %s\\n' "$*"; }
""" + source[start:end] + "\nload_shim\n"
            result = subprocess.run(["sh", "-c", shell, "test", directory],
                                    text=True, capture_output=True, check=True)
            self.assertIn("loaded " + directory + "/mtk_wonder_dev.ko", result.stdout)
            self.assertNotIn("priv_addr", result.stdout)


if __name__ == "__main__":
    unittest.main()
