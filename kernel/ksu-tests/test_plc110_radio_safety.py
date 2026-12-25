"""Exercise PLC110 radio startup without modifying device-wide settings."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RADIO = ROOT / "app/src/main/radio"


class Plc110RadioSafetyTest(unittest.TestCase):
    """Check the PLC110 session and its guarded startup paths."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.install = self.root / "o13"
        (self.install / "bin").mkdir(parents=True)
        (self.root / "commands").mkdir()
        self.trace = self.root / "trace"
        self.session = self.root / "session.sh"
        source = (RADIO / "plc110-session.sh").read_text()
        source = source.replace("D=/data/adb/o13", f"D={self.install}")
        source = source.replace("S=/data/adb/owly/plc110-network", f"S={self.root}/network")
        self.session.write_text(source)
        (self.install / "bin/plc110-cellular-health.sh").write_text('exit "${HEALTH_RC:-0}"\n')
        (self.install / "bin/plc110-radio-ready.sh").write_text('exit "${READY_RC:-0}"\n')
        (self.install / "bin/stack.sh").write_text(
            'printf "stack %s %s %s\\n" "$PLC110_SESSION" "$WONDER_CHANNEL" "$1" >> "$TRACE"\n'
            'exit "${STACK_RC:-0}"\n'
        )
        timeout = self.root / "commands/timeout"
        timeout.write_text('#!/bin/sh\nshift\nexec "$@"\n')
        timeout.chmod(0o755)
        iw = self.root / "commands/iw"
        iw.write_text('#!/bin/sh\nprintf "iw %s\\n" "$*" >> "$TRACE"\n')
        iw.chmod(0o755)

    def run_session(self, channel, **extra):
        """Run the session against isolated radio and command stubs."""
        env = dict(os.environ, PATH=str(self.root / "commands") + os.pathsep + os.environ["PATH"],
                   TRACE=str(self.trace), PLC110_RADIO_CHANNEL=channel, **extra)
        return subprocess.run(["/bin/sh", str(self.session), "prepare"], env=env,
                              text=True, capture_output=True, check=False)

    def test_supported_channels(self):
        """Map each supported channel to its expected frequency."""
        for channel, frequency in (("6", "2437"), ("44", "5220"), ("149", "5745")):
            with self.subTest(channel=channel):
                self.trace.unlink(missing_ok=True)
                self.assertEqual(self.run_session(channel).returncode, 0)
                self.assertEqual(self.trace.read_text().splitlines(), [
                    f"stack 1 {channel} up", f"iw dev wonder0 set freq {frequency} HT20"
                ])

    def test_invalid_channel_stops_before_radio(self):
        """Reject unsupported channels before starting the radio."""
        self.assertEqual(self.run_session("11").returncode, 2)
        self.assertFalse(self.trace.exists())

    def test_failed_cellular_health_stops_before_radio(self):
        """Stop before radio setup when the cellular health check fails."""
        self.assertEqual(self.run_session("6", HEALTH_RC="1").returncode, 78)
        self.assertFalse(self.trace.exists())

    def test_missing_provider_stops_before_radio(self):
        """Propagate a provider readiness failure without starting the radio."""
        self.assertEqual(self.run_session("6", READY_RC="78").returncode, 78)
        self.assertFalse(self.trace.exists())

    def test_stack_failure_does_not_set_frequency(self):
        """Preserve the stack error and avoid further radio operations."""
        self.assertEqual(self.run_session("6", STACK_RC="5").returncode, 5)
        self.assertEqual(self.trace.read_text().splitlines(), ["stack 1 6 up"])

    def test_session_does_not_write_global_pointer_policy(self):
        """Keep the system pointer policy untouched during PLC110 sessions."""
        self.assertNotIn("/proc/sys/kernel/kptr_restrict", self.session.read_text())

    def test_direct_provider_required_before_legacy_fallback(self):
        """Prevent the PLC110 path from using the legacy pointer-policy fallback."""
        source = (RADIO / "stack.sh").read_text()
        direct = source.index('depends=$VENDOR')
        guard = source.index('PLC110 requires a direct Wonder provider')
        legacy = source.index('echo 0 > /proc/sys/kernel/kptr_restrict')
        self.assertLess(direct, guard)
        self.assertLess(guard, legacy)
        self.assertIn('if [ "${PLC110_SESSION:-0}" = 1 ]; then', source[direct:guard])

    def test_plc110_waits_for_android_wifi_and_wlan0_before_bringup(self):
        """Defer WonderTap setup until Android Wi-Fi is on and wlan0 has IFF_UP."""
        source = (RADIO / "stack.sh").read_text()
        start = source.index("preflight() {")
        end = source.index("\n}\n", start) + 2
        function = source[start:end]
        harness = self.root / "preflight.sh"
        harness.write_text(
            'getprop() { echo PLC110; }\n'
            'settings() { echo "$WIFI_ON"; }\n'
            'id() { echo 0; }\n'
            'loaded() { return 0; }\n'
            'etc_is_intact() { return 0; }\n'
            'ip() { [ "$WLAN_STATE" != absent ] || return 1; '
            'echo "2: wlan0: <BROADCAST,MULTICAST,$WLAN_STATE,LOWER_UP>"; }\n'
            'log() { :; }\n' + function + '\npreflight\n')

        def check(wifi_on, state):
            return subprocess.run(
                ["/bin/sh", str(harness)],
                env=dict(os.environ, WIFI_ON=wifi_on, WLAN_STATE=state, PLC110_SESSION="1"),
                text=True, capture_output=True, check=False)

        self.assertEqual(check("0", "UP").returncode, 3)
        self.assertEqual(check("1", "DOWN").returncode, 3)
        self.assertEqual(check("1", "absent").returncode, 3)
        self.assertEqual(check("1", "UP").returncode, 0)

    def test_ksu_service_wlan_readiness_predicate(self):
        """Accept only an enabled Android Wi-Fi interface with IFF_UP set."""
        source = (ROOT / ".github/ksu-module/service.sh").read_text()
        start = source.index("android_wlan_ready() {")
        end = source.index("\n}\n", start) + 2
        harness = self.root / "wlan-ready.sh"
        harness.write_text(
            'settings() { echo "$WIFI_ON"; }\n'
            'ip() { [ "$WLAN_STATE" != absent ] || return 1; '
            'echo "2: wlan0: <BROADCAST,MULTICAST,$WLAN_STATE,LOWER_UP>"; }\n'
            + source[start:end] + "\nandroid_wlan_ready\n")

        def check(wifi_on, state):
            return subprocess.run(
                ["/bin/sh", str(harness)],
                env=dict(os.environ, WIFI_ON=wifi_on, WLAN_STATE=state),
                text=True, capture_output=True, check=False)

        self.assertNotEqual(check("0", "UP").returncode, 0)
        self.assertNotEqual(check("1", "DOWN").returncode, 0)
        self.assertNotEqual(check("1", "absent").returncode, 0)
        self.assertEqual(check("1", "UP").returncode, 0)

    def test_global_memory_preparation_is_skipped(self):
        """Keep cache and compaction operations outside PLC110 startup."""
        source = (RADIO / "stack.sh").read_text()
        self.assertIn('[ "${PLC110_SESSION:-0}" = 1 ] || prepare_memory', source)

    def test_plc110_bringup_does_not_repeat(self):
        """Stop after the first failed PLC110 radio preparation."""
        source = (RADIO / "stack.sh").read_text()
        failure = source[source.index('log "attempt $attempt failed'):source.index('do_down()')]
        self.assertLess(failure.index('return "$rc"'), failure.index('attempt=$((attempt + 1))'))

    def test_boot_uses_project_enable_marker(self):
        """Start the PLC110 service without depending on vendor sharing settings."""
        source = (ROOT / ".github/ksu-module/service.sh").read_text()
        self.assertNotIn("oshare_state", source)
        self.assertLess(source.index("plc110-enabled"), source.index('setsid sh "$RADIO/service.sh"'))

    def test_installer_keeps_global_configuration_for_plc110(self):
        """Guard both global configuration writes and boot entry replacement."""
        source = (RADIO / "install.sh").read_text()
        guard = source.index('if [ "$PLC110" != 1 ]; then', source.index('printf \'%s\\n\' com.owly.android'))
        stop = source.index('STOPPED=1', guard)
        self.assertIn('cp "$BOOT_SOURCE"', source[guard:stop])
        second = source.index('if [ "$PLC110" != 1 ]; then', stop)
        start = source.index('start_radio\n', second)
        self.assertIn('cp -f "$D/etc/radio.toml" /data/etc/radio.toml', source[second:start])
        self.assertIn('mv -f "$BOOT_NEW" "$BOOT"', source[second:start])


if __name__ == "__main__":
    unittest.main()
