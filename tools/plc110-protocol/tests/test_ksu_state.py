"""Exercise KSU state checks and project supervision in isolated directories."""

import os
import runpy
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
RADIO = ROOT / "app/src/main/radio"
READY = RADIO / "plc110-radio-ready.sh"
SERVICE = RADIO / "plc110-service.sh"


class KsuStateTest(unittest.TestCase):
    """Check module selection, provider validation and supervisor shutdown."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.modules = self.root / "modules"
        self.install = self.root / "o13"
        self.state = self.root / "owly"
        self.bin = self.install / "bin"
        self.bin.mkdir(parents=True)
        self.state.mkdir()
        self.modules.mkdir()
        self.primary = self.modules / "mt6991_z_airdrop_wondertap"
        self.legacy = self.modules / "mt6991_airdrop_wondertap"
        self.proc_modules = self.root / "proc-modules"
        self.kallsyms = self.root / "kallsyms"
        self.ccci_marker = self.root / "ccci-marker"
        self.proc_modules.write_text("wlan_drv_gen4m_6991_6653 0\nccci_md_all 0\n")
        self.kallsyms.write_text("0 T dhd_wonder_priv [wlan_drv_gen4m_6991_6653]\n")
        self.ready = self.bin / READY.name
        source = READY.read_text().replace("/data/adb/modules", str(self.modules))
        source = source.replace("/proc/modules", str(self.proc_modules))
        source = source.replace("/proc/kallsyms", str(self.kallsyms))
        source = source.replace("/sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready",
                                str(self.ccci_marker))
        self.ready.write_text(source)
        self.shim = self.root / "shim"
        self.wonder = self.root / "wonder"
        self.shim.write_text("shim")
        self.wonder.write_text("wonder")

    def module(self, path):
        """Create a complete simulated KSU module."""
        (path / "kernel").mkdir(parents=True)
        (path / "kernel/mtk_wonder_dev.ko").write_text("shim")
        (path / "kernel/wonder.ko").write_text("wonder")
        (path / "kernel.release").write_text("6.6.89")

    def run_ready(self, *args):
        """Run the actual readiness script against simulated paths."""
        return subprocess.run(["sh", str(self.ready), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def test_selection_respects_disable_and_removal(self):
        """Skip disabled or removing modules and select an enabled fallback."""
        self.assertNotEqual(self.run_ready("--module").returncode, 0)
        self.module(self.primary)
        self.module(self.legacy)
        self.assertEqual(self.run_ready("--module").stdout.strip(), str(self.primary))
        (self.primary / "disable").touch()
        self.assertEqual(self.run_ready("--module").stdout.strip(), str(self.legacy))
        (self.legacy / "remove").touch()
        self.assertNotEqual(self.run_ready("--module").returncode, 0)
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 78)

    def test_provider_checks(self):
        """Require the WLAN export and reject the project CCCI provider."""
        self.module(self.primary)
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 0)
        self.ccci_marker.touch()
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 78)
        self.ccci_marker.unlink()
        self.kallsyms.write_text("0 T unrelated [wlan_drv_gen4m_6991_6653]\n")
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 78)
        self.proc_modules.write_text("ccci_md_all 0\n")
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 78)

    def test_packaged_readiness_and_install_order(self):
        """Preserve readiness after packaging and check before installation changes."""
        package = runpy.run_path(str(RADIO / "package-mt6991.py"))
        self.ready.write_bytes(package["strip_hash_comments"](self.ready.read_bytes()))
        self.module(self.primary)
        self.assertEqual(self.run_ready(self.shim, self.wonder).returncode, 0)
        (self.primary / "disable").touch()
        self.assertNotEqual(self.run_ready("--module").returncode, 0)
        install = (RADIO / "install.sh").read_text()
        self.assertLess(install.index('KSU_MODULE=$(sh "$STAGE/bin/plc110-radio-ready.sh" --module)'),
                        install.index('stop_radio || exit 1'))

    def service(self, mode):
        """Run the supervisor with shell stubs that cannot signal real processes."""
        source = SERVICE.read_text().replace("D=/data/adb/o13", f"D={self.install}")
        source = source.replace("S=/data/adb/owly", f"S={self.state}")
        stub = r"""
getprop() { echo 1; }
cmd() { echo 'package:com.owly.android uid:12345'; }
pidof() { [ -f "$STATE/alive" ] && echo 424242; }
readlink() { echo "$D/owly"; }
kill() {
    echo "$*" >> "$STATE/signals"
    rm -f "$STATE/alive"
}
setsid() {
    echo "$*" >> "$STATE/speed-starts"
}
sleep() {
    if [ "$MODE" = disable_after ]; then
        touch "$MODULE/disable"
    elif [ "$MODE" = restart ]; then
        if [ -f "$STATE/signals" ]; then
            touch "$MODULE/disable"
        else
            touch "$STATE/restart-request"
        fi
    fi
}
"""
        env = dict(os.environ, STATE=str(self.state), MODULE=str(self.primary), MODE=mode)
        return subprocess.run(["bash", "-c", stub + "\n" + source], env=env,
                              capture_output=True, text=True, timeout=5, check=False)

    def test_supervisor_stops_when_disabled(self):
        """Stop the project daemon before refreshing UIDs when KSU is disabled."""
        self.module(self.primary)
        (self.primary / "disable").touch()
        (self.state / "alive").touch()
        result = self.service("disabled")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / "signals").read_text().strip(), "-TERM 424242")
        self.assertFalse((self.state / "plc110-app-uid").exists())

    def test_supervisor_observes_disable_and_restart(self):
        """Observe KSU changes and restart requests while the daemon is running."""
        for mode in ("disable_after", "restart"):
            with self.subTest(mode=mode):
                if not self.primary.exists():
                    self.module(self.primary)
                (self.primary / "disable").unlink(missing_ok=True)
                (self.state / "signals").unlink(missing_ok=True)
                (self.state / "alive").touch()
                result = self.service(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.state / "signals").read_text().strip(), "-TERM 424242")
                self.assertTrue((self.primary / "disable").exists())
                self.assertFalse((self.state / "restart-request").exists())

    def test_supervisor_starts_plc110_speed_controller(self):
        """Start the AWDL rate controller on the PLC110-specific KSU path."""
        self.module(self.primary)
        (self.state / "alive").touch()
        (self.bin / "speed-watch.sh").write_text("#!/system/bin/sh\n")
        (self.bin / "speed-vcmd").write_text("shim")
        (self.bin / "speed-vcmd").chmod(0o755)
        result = self.service("disable_after")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.state / "speed-starts").read_text().strip(),
            f"sh {self.install}/bin/speed-watch.sh {self.install}",
        )
        self.assertFalse((self.state / "stack/speed-watch-supervisor.pid").exists())


if __name__ == "__main__":
    unittest.main()
