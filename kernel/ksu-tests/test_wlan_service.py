"""Tests for the PLC110 WLAN module service startup gate."""

from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class WlanServiceTest(unittest.TestCase):
    """Exercise the project enable marker before radio startup."""

    def test_enable_marker(self):
        """An absent marker stops startup and a present marker allows it."""
        source = (ROOT / ".github/ksu-module/service.sh").read_text()
        start = source.index("# @brief Start the protocol stack only when")
        end = source.index("i=0\nRADIO_READY=0", start)
        gate = source[start:end]
        self.assertLess(end, source.index("bind_radio_candidates()"))
        self.assertLess(end, source.index('setsid sh "$RADIO/service.sh"'))
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "enabled"
            gate = gate.replace("/data/adb/owly/plc110-enabled", str(marker))
            script = gate + "\necho started\n"
            stopped = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
            self.assertNotIn("started", stopped.stdout)
            marker.touch()
            started = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)
            self.assertIn("started", started.stdout)


if __name__ == "__main__":
    unittest.main()
