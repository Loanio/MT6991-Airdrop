"""Exercise the KSU provider staging script without installing a kernel module."""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE = ROOT / ".github/ksu-module"
PAYLOADS = ("cfg80211.ko.gz", "mac80211.ko.gz", "wlan_drv_gen4m_6991_6653.ko.gz")


class ProviderStagingTests(unittest.TestCase):
    """Verify that failed or repeated staging preserves earlier providers."""

    def setUp(self):
        """Create an isolated module and a previous provider stage."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.module = self.root / "updates/mt6991_z_airdrop_wondertap"
        (self.module / "preinit/bin").mkdir(parents=True)
        (self.module / "preinit/bin/bind-gzip").touch()
        (self.module / "payload").mkdir()
        for name in PAYLOADS:
            (self.module / "payload" / name).write_bytes(("new " + name).encode())
        self.stage = self.root / "metadata/ksu-wondertap-v147"
        self.symbols = self.root / "kallsyms"
        self.symbols.write_text("0 T stock_provider\n")
        self.wlan = self.root / "wlan0"
        self.wlan.mkdir()
        (self.wlan / "flags").write_text("0x1003")
        self.properties = {}
        (self.module / "plc110-ksu-hot-cleanup.sh").write_text(
            (MODULE / "plc110-ksu-hot-cleanup.sh").read_text().replace("/data/adb/modules_update", str(self.module.parent))
        )
        (self.module / "plc110-boot-health.sh").write_text((MODULE / "plc110-boot-health.sh").read_text())
        self.previous = self.stage.parent / "ksu-wondertap"
        self.previous.mkdir(parents=True)
        (self.previous / "cfg80211.ko.gz").write_bytes(b"previous provider")

    def run_stage(self, extra_path=None):
        """Run the real installer script against the temporary stage."""
        source = (MODULE / "customize.sh").read_text()
        source, count = re.subn(
            r"^STAGE=.*$", "STAGE=" + str(self.stage), source, count=1, flags=re.M
        )
        source = re.sub(r"^PREVIOUS=.*$", "PREVIOUS=" + str(self.stage.parent / "ksu-wondertap-v154"),
                        source, count=1, flags=re.M)
        self.assertEqual(count, 1)
        source = source.replace("/data/adb/modules_update", str(self.module.parent))
        source = source.replace("/sys/class/net/wlan0", str(self.wlan))
        source = source.replace("/proc/kallsyms", str(self.symbols))
        script = self.root / "customize.sh"
        script.write_text(source)
        environment = os.environ.copy()
        environment["MODPATH"] = str(self.module)
        environment["KSU_HAS_HOT_INSTALL"] = "true"
        environment.update(self.properties)
        if extra_path is not None:
            environment["PATH"] = str(extra_path) + os.pathsep + environment["PATH"]
        bootstrap = 'set_perm() { return 0; }; abort() { echo "$*" >&2; exit 1; }; . "$1"'
        # @brief Simulate KSU extracting a fresh staged module after a failed install.
        with tempfile.TemporaryDirectory() as backup:
            saved = pathlib.Path(backup) / "module"
            shutil.copytree(self.module, saved)
            result = subprocess.run(
                ["sh", "-c", bootstrap, "sh", str(script)],
                env=environment, capture_output=True, text=True, check=False,
            )
            if not self.module.exists():
                shutil.copytree(saved, self.module)
            return result

    def assert_previous_unchanged(self):
        """Confirm the old boot provider and temporary directories are intact."""
        self.assertEqual((self.previous / "cfg80211.ko.gz").read_bytes(), b"previous provider")
        self.assertEqual(list(self.stage.parent.glob(self.stage.name + ".tmp.*")), [])

    def test_publish_and_reinstall(self):
        """Publish a complete stage and accept an identical reinstall."""
        self.assertEqual(self.run_stage().returncode, 0)
        for name in PAYLOADS:
            self.assertEqual((self.stage / name).read_bytes(), (self.module / "payload" / name).read_bytes())
        self.assertEqual(self.run_stage().returncode, 0)
        self.assert_previous_unchanged()

    def test_reuse_identical_previous_payloads(self):
        """Link identical previous payloads without changing their contents."""
        previous = self.stage.parent / "ksu-wondertap-v154"
        previous.mkdir()
        for name in PAYLOADS:
            (previous / name).write_bytes((self.module / "payload" / name).read_bytes())
        self.assertEqual(self.run_stage().returncode, 0)
        for name in PAYLOADS:
            self.assertTrue(os.path.samefile(previous / name, self.stage / name))
        self.assert_previous_unchanged()

    def test_changed_previous_payload_is_copied(self):
        """Keep a changed payload independent of the earlier stage."""
        previous = self.stage.parent / "ksu-wondertap-v154"
        previous.mkdir()
        for name in PAYLOADS:
            (previous / name).write_bytes(b"old payload")
        self.assertEqual(self.run_stage().returncode, 0)
        for name in PAYLOADS:
            self.assertFalse(os.path.samefile(previous / name, self.stage / name))
            self.assertEqual((previous / name).read_bytes(), b"old payload")

    def test_incomplete_copy_is_rejected(self):
        """Reject a copy command that reports success after writing partial data."""
        commands = self.root / "bin"
        commands.mkdir()
        copy = commands / "cp"
        copy.write_text('#!/bin/sh\nprintf partial > "$2"\nexit 0\n')
        copy.chmod(0o755)
        result = self.run_stage(commands)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Incomplete WLAN provider copy", result.stderr)
        self.assertFalse(self.stage.exists())
        self.assert_previous_unchanged()

    def test_reject_changed_reinstall(self):
        """Reject different bytes under the same version without replacing them."""
        self.assertEqual(self.run_stage().returncode, 0)
        original = (self.stage / PAYLOADS[0]).read_bytes()
        (self.module / "payload" / PAYLOADS[0]).write_bytes(b"different build")
        result = self.run_stage()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("use a new module version", result.stderr)
        self.assertEqual((self.stage / PAYLOADS[0]).read_bytes(), original)
        self.assert_previous_unchanged()

    def test_copy_failure_leaves_no_published_stage(self):
        """A failed copy must clean its temporary directory and preserve the old stage."""
        commands = self.root / "bin"
        commands.mkdir()
        copy = commands / "cp"
        copy.write_text('#!/bin/sh\ncase "$1" in *mac80211*) exit 1;; esac\nexec /bin/cp "$@"\n')
        copy.chmod(0o755)
        self.assertNotEqual(self.run_stage(commands).returncode, 0)
        self.assertFalse(self.stage.exists())
        self.assert_previous_unchanged()

    def test_missing_payload_is_rejected(self):
        """Reject an incomplete module before publishing any provider."""
        (self.module / "payload" / PAYLOADS[1]).unlink()
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertFalse(self.stage.exists())
        self.assert_previous_unchanged()

    def test_rearm_only_after_healthy_stock_boot(self):
        """Preserve an unconfirmed stage until an explicit healthy reinstall."""
        commands = self.root / "bin"
        commands.mkdir()
        getprop = commands / "getprop"
        getprop.write_text(
            '#!/bin/sh\n'
            'case "$1" in\n'
            'sys.boot_completed) echo "${BOOT_COMPLETED-1}";;\n'
            'gsm.version.baseband) echo "${BASEBAND-modem}";;\n'
            'vendor.ril.md_status_from_ccci) echo "${CCCI-ready}";;\n'
            'init.svc.vendor.ril-daemon-mtk) echo running;;\n'
            'gsm.sim.state) echo ABSENT,ABSENT;;\n'
            'esac\n'
        )
        getprop.chmod(0o755)
        settings = commands / "settings"
        settings.write_text('#!/bin/sh\necho "${WIFI_ON-1}"\n')
        settings.chmod(0o755)
        self.assertEqual(self.run_stage(commands).returncode, 0)
        pending = self.stage / "boot-pending"
        pending.write_bytes(b"")
        for properties in ({"BOOT_COMPLETED": "0"}, {"BASEBAND": ""}, {"CCCI": "not-ready"}, {"WIFI_ON": ""}):
            with self.subTest(properties=properties):
                self.properties = properties
                self.assertNotEqual(self.run_stage(commands).returncode, 0)
                self.assertTrue(pending.exists())
        self.properties = {}
        (self.wlan / "flags").write_text("0x1002")
        self.assertNotEqual(self.run_stage(commands).returncode, 0)
        self.assertTrue(pending.exists())
        (self.wlan / "flags").write_text("0x1003")
        self.symbols.write_text("0 R dhd_wonder_priv\n")
        self.assertNotEqual(self.run_stage(commands).returncode, 0)
        self.assertTrue(pending.exists())
        self.symbols.write_text("0 T stock_provider\n")
        (self.wlan / "flags").unlink()
        self.wlan.rmdir()
        self.assertNotEqual(self.run_stage(commands).returncode, 0)
        self.assertTrue(pending.exists())
        self.wlan.mkdir()
        (self.wlan / "flags").write_text("0x1003")
        self.assertEqual(self.run_stage(commands).returncode, 0)
        self.assertFalse(pending.exists())
        self.assert_previous_unchanged()

    def test_changed_payload_cannot_rearm(self):
        """Reject a changed provider before touching its pending marker."""
        self.assertEqual(self.run_stage().returncode, 0)
        pending = self.stage / "boot-pending"
        pending.touch()
        (self.module / "payload" / PAYLOADS[0]).write_bytes(b"changed")
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertTrue(pending.exists())

    def test_hot_install_requires_supported_ksu_and_exclusive_update(self):
        """Reject unsupported KSU and unrelated pending module updates."""
        self.properties = {"KSU_HAS_HOT_INSTALL": "false"}
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertFalse(self.stage.exists())
        self.properties = {}
        other = self.module.parent / "another_module"
        other.mkdir()
        self.assertNotEqual(self.run_stage().returncode, 0)
        self.assertTrue(other.exists())
        self.assertFalse(self.stage.exists())
        other.rmdir()
        self.assertEqual(self.run_stage().returncode, 0)

    def test_hot_cleanup_only_removes_empty_update_root(self):
        """Preserve other updates and only mark a successful cleanup."""
        script = self.module / "plc110-ksu-hot-cleanup.sh"
        live = self.root / "live"
        live.mkdir()
        cleanup = live / script.name
        cleanup.write_text(script.read_text())
        other = self.module.parent / "another_module"
        other.mkdir()
        result = subprocess.run(["sh", str(cleanup)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(other.exists())
        self.assertFalse((live / "plc110-hot-install-ready").exists())
        other.rmdir()
        shutil.rmtree(self.module)
        result = subprocess.run(["sh", str(cleanup)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.module.parent.exists())
        self.assertTrue((live / "plc110-hot-install-ready").exists())

    def test_preinit_uses_versioned_stage(self):
        """Keep the preinit bindings and installer stage consistent."""
        version = re.search(r"^version=([0-9.]+)$", (MODULE / "module.prop").read_text(), re.M)
        self.assertIsNotNone(version)
        stage = "/metadata/airdrop/ksu-wondertap-v" + version.group(1).replace(".", "")
        self.assertIn("STAGE=" + stage + "\n", (MODULE / "customize.sh").read_text())
        self.assertIn("PENDING=" + stage + "/boot-pending\n", (MODULE / "service.sh").read_text())
        guard = (MODULE / "preinit-src/boot-guard.h").read_text()
        self.assertIn('marker[] = "boot-pending"', guard)
        lines = [line for line in (MODULE / "preinit/preinit.conf").read_text().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        fields = lines[0].split()
        self.assertEqual(fields[:5], ["exec", "-t", "30000", "bin/bind-group", "bin/bind-gzip"])
        self.assertEqual(len(fields), 6 + 2 * len(PAYLOADS))
        self.assertEqual(fields[5], stage)
        for index, name in enumerate(PAYLOADS):
            self.assertEqual(fields[6 + 2 * index], stage + "/" + name)
            self.assertEqual(fields[7 + 2 * index], "/vendor_dlkm/lib/modules/" + name[:-3])


if __name__ == "__main__":
    unittest.main()

