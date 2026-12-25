"""Validate platform-specific session readiness for the AWDL rate controller."""

from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
WATCHER = ROOT / "app/src/main/radio/speed-watch.sh"


def production_function(name):
    """Return one production helper for isolated shell tests."""
    source = WATCHER.read_text()
    match = re.search(rf"(?ms)^{re.escape(name)}\(\) \{{.*?^\}}", source)
    if not match:
        raise AssertionError(f"{name} function was not found")
    return match.group(0)


class SpeedWatchSessionTest(unittest.TestCase):
    """Keep PLC110 and generic radio session markers distinct."""

    def ready(self, model, event):
        """Run the production readiness predicate in a clean shell."""
        command = f"{production_function('session_is_ready')}\nsession_is_ready {model!r} {event!r}"
        return subprocess.run(["bash", "-c", command], check=False).returncode == 0

    def test_plc110_accepts_its_ready_event(self):
        """Accept the daemon's actual PLC110 session log line."""
        self.assertTrue(self.ready("PLC110", "PLC110 session ready"))

    def test_plc110_rejects_generic_or_stopping_events(self):
        """Do not apply PHY rates while the PLC110 session is stopping."""
        self.assertFalse(self.ready("PLC110", "session up as fe80::1"))
        self.assertFalse(self.ready("PLC110", "PLC110 session stopping"))

    def test_generic_devices_keep_their_existing_marker(self):
        """Preserve the generic daemon's established session marker."""
        self.assertTrue(self.ready("other", "session up as fe80::1"))
        self.assertFalse(self.ready("other", "PLC110 session ready"))

    def test_rate_decisions_are_visible_in_plc110_logcat(self):
        """Mirror sparse PLC110 rate decisions to the AirDrop Android log tag."""
        command = f"""
{production_function('note')}
MODEL=PLC110
OUT=/tmp/plc110-speed-watch-test.log
TRACE=/tmp/plc110-speed-watch-trace.log
date() {{ echo '12-25 12:00:00'; }}
log() {{ echo "$*" >> "$TRACE"; }}
note 'applied receive rate (preamble=2 gi=0 mcs=4 nss=1)'
grep -q 'AirDrop 12-25.*applied receive rate' "$TRACE"
grep -q 'applied receive rate' "$OUT"
rm -f "$OUT" "$TRACE"
"""
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
