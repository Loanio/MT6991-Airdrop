"""Test the preinit provider label helper without mounting or loading modules."""

import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = ROOT / "kernel/ksu-tests/provider_label_test.c"
PREINIT = ROOT / ".github/ksu-module/preinit-src"


class ProviderLabelTests(unittest.TestCase):
    """Verify label handling and the ordering of the boot provider preparation."""

    def test_syscall_results(self):
        """Exercise successful labeling and every failure path on the host."""
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required")
        with tempfile.TemporaryDirectory() as directory:
            binary = pathlib.Path(directory) / "provider-label-test"
            subprocess.run(
                [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-I", str(PREINIT), str(SOURCE), "-o", str(binary)], check=True
            )
            subprocess.run([str(binary)], check=True)

    def test_group_rollback(self):
        """Exercise each group failure and reverse-order rollback."""
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required")
        with tempfile.TemporaryDirectory() as directory:
            binary = pathlib.Path(directory) / "bind-group-test"
            subprocess.run(
                [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-I", str(PREINIT), str(SOURCE.with_name("bind_group_test.c")), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_boot_guard(self):
        """Exercise the durable marker and its failure paths."""
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required")
        with tempfile.TemporaryDirectory() as directory:
            binary = pathlib.Path(directory) / "boot-guard-test"
            subprocess.run(
                [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-I", str(PREINIT), str(SOURCE.with_name("boot_guard_test.c")), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_guard_precedes_binding(self):
        """Require a durable marker before binding and confirm boot before clearing it."""
        group = (PREINIT / "bind-group.c").read_text()
        self.assertLess(group.index("plc110_begin_boot_attempt(argv[2])"),
                        group.index("plc110_bind_group(pairs"))
        service = (PREINIT.parents[0] / "service.sh").read_text()
        self.assertLess(service.index("if ! plc110_wait_for_stable_boot boot_confirmed"),
                        service.index("if [ ! -f /data/adb/owly/plc110-enabled"))
        self.assertIn('getprop sys.boot_completed', service)
        self.assertIn('getprop gsm.version.baseband', service)
        self.assertIn('/sys/class/net/wlan0', service)

    def test_binding_requires_label(self):
        """Require label preparation to finish before any vendor file is bound."""
        source = (PREINIT / "bind-gzip.c").read_text()
        read = source.index("plc110_read_provider_label(target")
        write = source.index("plc110_apply_provider_label(out_fd")
        mount = source.index("slong mounted =")
        self.assertLess(read, write)
        self.assertLess(write, mount)
        self.assertIn("O_CREAT | O_EXCL | O_NOFOLLOW", source)
        targets = (PREINIT / "provider-target.h").read_text()
        for name in ("cfg80211.ko", "mac80211.ko", "wlan_drv_gen4m_6991_6653.ko"):
            self.assertIn('plc110_target_equal(target, "/vendor_dlkm/lib/modules/' + name + '")', targets)


if __name__ == "__main__":
    unittest.main()
