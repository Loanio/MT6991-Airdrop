"""Exercise CCCI provider staging and the preinit binding contract."""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / ".github/ksu-ccci-module"
DEPENDENCIES = ("ccci_util_lib", "rps_perf", "ccmni", "mtk_dynamic_loading_throttling",
                "mtk_mdpm", "mtk_pbm", "ccci_auxadc")


class CcciStagingTests(unittest.TestCase):
    """Verify CCCI staging preserves prior boot providers."""

    def setUp(self):
        """Create an isolated module and an existing stage."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.module = self.root / "module"
        (self.module / "payload").mkdir(parents=True)
        (self.module / "preinit/bin").mkdir(parents=True)
        (self.module / "preinit/bin/bind-gzip").touch()
        (self.module / "payload/ccci_md_all.ko.gz").write_bytes(b"new provider")
        self.stage = self.root / "metadata/ksu-ccci-v102"
        self.vendor = self.root / "vendor"
        self.vendor.mkdir()
        for name in DEPENDENCIES:
            (self.vendor / (name + ".ko")).write_bytes(name.encode())

    def run_stage(self):
        """Run the actual installer against temporary paths."""
        source = (MODULE / "customize.sh").read_text()
        source, count = re.subn(r"^STAGE=.*$", "STAGE=" + str(self.stage), source, count=1, flags=re.M)
        self.assertEqual(count, 1)
        source, count = re.subn(r"^DEP_SRC=.*$", "DEP_SRC=" + str(self.vendor), source, count=1, flags=re.M)
        self.assertEqual(count, 1)
        script = self.root / "customize.sh"
        script.write_text(source)
        env = os.environ.copy()
        env["MODPATH"] = str(self.module)
        bootstrap = 'set_perm() { return 0; }; abort() { echo "$*" >&2; exit 1; }; . "$1"'
        return subprocess.run(["sh", "-c", bootstrap, "sh", str(script)], env=env,
                              capture_output=True, text=True, check=False)

    def test_publish_and_repeat(self):
        """Publish once and allow an identical reinstall."""
        self.assertEqual(self.run_stage().returncode, 0)
        self.assertEqual((self.stage / "ccci_md_all.ko.gz").read_bytes(), b"new provider")
        self.assertEqual(self.run_stage().returncode, 0)
        self.assertEqual(list(self.stage.parent.glob(self.stage.name + ".tmp.*")), [])

    def test_reject_changed_or_missing_payload(self):
        """Reject changed and missing payloads without replacing the stage."""
        self.assertEqual(self.run_stage().returncode, 0)
        payload = self.module / "payload/ccci_md_all.ko.gz"
        payload.write_bytes(b"changed")
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertEqual((self.stage / payload.name).read_bytes(), b"new provider")
        payload.unlink()
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertEqual(list(self.stage.parent.glob(self.stage.name + ".tmp.*")), [])

    def test_preinit_uses_versioned_compressed_provider(self):
        """Keep the small preinit command aligned with the published stage."""
        version = re.search(r"^version=([0-9.]+)$", (MODULE / "module.prop").read_text(), re.M)
        self.assertIsNotNone(version)
        stage = "/metadata/airdrop/ksu-ccci-v" + version.group(1).replace(".", "")
        self.assertIn("STAGE=" + stage, (MODULE / "customize.sh").read_text())
        lines = (MODULE / "preinit/preinit.conf").read_text().splitlines()
        self.assertEqual(lines[:-1], ["insmod? kmod/" + name + ".ko" for name in DEPENDENCIES])
        self.assertEqual(lines[-1], "exec -t 20000 bin/bind-gzip " + stage +
                         "/ccci_md_all.ko.gz /vendor_dlkm/lib/modules/ccci_md_all.ko")

    def test_stage_dependencies(self):
        """Copy each vendor dependency into the preinit directory."""
        self.assertEqual(self.run_stage().returncode, 0)
        for name in DEPENDENCIES:
            self.assertEqual((self.module / "preinit/kmod" / (name + ".ko")).read_bytes(), name.encode())

    def test_missing_dependency_stops_install(self):
        """Avoid publishing a provider that cannot load during boot."""
        (self.vendor / "ccci_auxadc.ko").unlink()
        result = self.run_stage()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing vendor CCCI dependency", result.stderr)
        self.assertFalse(self.stage.exists())

    def test_helper_loads_ccci_before_wlan(self):
        """Require the helper to load CCCI and check readiness for WLAN."""
        helper = (ROOT / ".github/ksu-module/preinit-src/bind-gzip.c").read_text()
        self.assertIn("sc3(273, module_fd, (slong)", helper)
        self.assertIn("if (!is_ccci && !ccci_ready())", helper)
        self.assertIn("stock CCCI is already loaded; leaving it untouched", helper)
        self.assertIn("rollback_ccci_bind(argv[2], temp_path)", helper)
        self.assertNotIn("/dev/airdrop-ccci-bound", helper)


if __name__ == "__main__":
    unittest.main()
