"""Exercise the PLC110 fallback without loading kernel modules."""

import os
import pathlib
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github/ksu-module/airdrop-wlan.sh"
PROVIDERS = ("cfg80211", "mac80211", "wlan_drv_gen4m_6991_6653")
PREREQUISITES = ("ccci_md_all", "rfkill", "libarc4", "conninfra", "wmt_chrdev_wifi_connac3")


class WlanFallbackTests(unittest.TestCase):
    """Verify the fallback only loads the bound project providers once."""

    def setUp(self):
        """Create an isolated view of the loader's inputs."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.modules = self.root / "modules"
        self.mounts = self.root / "mounts"
        self.symbols = self.root / "kallsyms"
        self.calls = self.root / "calls"
        self.log = self.root / "log"
        self.modules.write_text("".join(name + " 0\n" for name in PREREQUISITES))
        self.mounts.write_text("".join(
            "none /vendor_dlkm/lib/modules/" + name + ".ko tmpfs ro 0 0\n"
            for name in PROVIDERS
        ))
        self.symbols.write_text("")
        self.calls.write_text("")
        self.command("getprop", '#!/bin/sh\nprintf "%s\\n" "${LOADER_STATE:-stopped}"\n')
        self.command("sleep", "#!/bin/sh\nexit 0\n")
        self.command("modprobe", '''#!/bin/sh
name=$4
echo "$name" >> "$ROOT/calls"
[ "$name" != "$FAIL_NAME" ] || exit 7
echo "$name 0" >> "$ROOT/modules"
if [ "$name" = wlan_drv_gen4m_6991_6653 ] && [ "$NO_SYMBOL" != 1 ]; then
    echo "0 T dhd_wonder_priv" >> "$ROOT/kallsyms"
fi
''')
        source = SCRIPT.read_text()
        for original, replacement in (
            ("/data/local/tmp/airdrop-wondertap-initrc.log", self.log),
            ("/proc/modules", self.modules),
            ("/proc/mounts", self.mounts),
            ("/proc/kallsyms", self.symbols),
            ("/vendor/bin/modprobe", self.bin / "modprobe"),
        ):
            source = source.replace(original, str(replacement))
        self.script = self.root / "script.sh"
        self.script.write_text(source)

    def command(self, name, content):
        """Create a command used by the isolated shell."""
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def run_script(self, **values):
        """Run the fallback against the simulated device state."""
        env = dict(os.environ, ROOT=str(self.root), PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        env.update(values)
        return subprocess.run(["sh", str(self.script)], env=env, check=False).returncode

    def test_loads_in_order(self):
        """Load each bound provider once after stock prerequisites are ready."""
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(self.calls.read_text().splitlines(), list(PROVIDERS))
        self.assertIn("Project WLAN provider is ready", self.log.read_text())

    def test_partial_set(self):
        """Preserve an already loaded provider and load the remaining ones."""
        with self.modules.open("a") as stream:
            stream.write("cfg80211 0\n")
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(self.calls.read_text().splitlines(), list(PROVIDERS[1:]))

    def test_already_loaded(self):
        """Leave the loaded WLAN provider untouched."""
        with self.modules.open("a") as stream:
            stream.write(PROVIDERS[-1] + " 0\n")
        self.symbols.write_text("0 T dhd_wonder_priv\n")
        self.assertEqual(self.run_script(), 0)
        self.assertEqual(self.calls.read_text(), "")
        self.symbols.write_text("")
        self.assertNotEqual(self.run_script(), 0)
        self.assertEqual(self.calls.read_text(), "")

    def test_missing_bind_or_prerequisite(self):
        """Never load an unbound provider or start before dependencies are ready."""
        self.mounts.write_text("")
        self.assertNotEqual(self.run_script(), 0)
        self.mounts.write_text("none /vendor_dlkm/lib/modules/cfg80211.ko tmpfs ro 0 0\n")
        self.assertNotEqual(self.run_script(), 0)
        self.modules.write_text("")
        self.assertNotEqual(self.run_script(), 0)
        self.assertEqual(self.calls.read_text(), "")

    def test_vendor_loader_still_running(self):
        """Wait for the actual vendor loader and stop if it never finishes."""
        self.assertNotEqual(self.run_script(LOADER_STATE="running"), 0)
        self.assertEqual(self.calls.read_text(), "")
        self.assertIn("Vendor loader or WLAN prerequisites unavailable", self.log.read_text())

    def test_loader_failure_is_not_retried(self):
        """Stop at the first failed module and preserve its status."""
        self.assertNotEqual(self.run_script(FAIL_NAME="mac80211"), 0)
        self.assertEqual(self.calls.read_text().splitlines(), list(PROVIDERS[:2]))
        self.assertIn("mac80211 status=7", self.log.read_text())

    def test_missing_project_symbol(self):
        """Report a loaded provider without the project export."""
        self.assertNotEqual(self.run_script(NO_SYMBOL="1"), 0)
        self.assertEqual(self.calls.read_text().splitlines(), list(PROVIDERS))
        self.assertIn("did not become ready", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
