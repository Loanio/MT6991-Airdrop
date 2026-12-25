"""Validate platform-specific session readiness for the AWDL rate controller."""

from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
WATCHER = ROOT / "app/src/main/radio/speed-watch.sh"


def session_function():
    """Return the production session readiness function for isolated tests."""
    source = WATCHER.read_text()
    match = re.search(r"(?ms)^session_is_ready\(\) \{.*?^\}", source)
    if not match:
        raise AssertionError("session_is_ready function was not found")
    return match.group(0)


class SpeedWatchSessionTest(unittest.TestCase):
    """Keep PLC110 and generic radio session markers distinct."""

    def ready(self, model, event):
        """Run the production readiness predicate in a clean shell."""
        command = f"{session_function()}\nsession_is_ready {model!r} {event!r}"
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


if __name__ == "__main__":
    unittest.main()
