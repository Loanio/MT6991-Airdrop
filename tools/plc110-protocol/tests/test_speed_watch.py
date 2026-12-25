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

    def test_receive_window_logs_rate_and_upward_probe(self):
        """Expose a measured receive window and the next ACK-rate probe."""
        command = f"""
{production_function('judge_receive')}
note() {{ echo "$*"; }}
TRICKLE=20000
RECV_TOP=2
rtrial=''
rdone=''
ridx=0
judge_receive 80000
"""
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("receive ACK-rate window 80 kB/s at step 0", result.stdout)
        self.assertIn("done=0 trial=none", result.stdout)
        self.assertIn("trying acknowledgement up to step 1", result.stdout)

    def test_receive_start_logs_remembered_step_and_rate(self):
        """Report whether the receive controller starts from remembered evidence."""
        command = f"""
{production_function('rate_of')}
{production_function('recv_rate_of')}
{production_function('start_receive')}
note() {{ echo "$*"; }}
REMEMBER=180
RECV_TOP=2
rsaved_at=90
rsaved_idx=2
t=100
start_receive
"""
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "receive started at ACK step 2 rate=2 0 7 2 remembered=1 verdict_age=10s",
            result.stdout,
        )

    def test_remembered_step_below_top_still_allows_one_probe(self):
        """Continue probing above a remembered non-maximum rate."""
        command = f"""
{production_function('recv_rate_of')}
{production_function('start_receive')}
note() {{ echo "$*"; }}
REMEMBER=180
RECV_TOP=2
rsaved_at=90
rsaved_idx=1
t=100
start_receive
test -z "$rdone"
"""
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("receive started at ACK step 1", result.stdout)

    def test_failed_ack_rate_probe_is_logged(self):
        """Explain a receive-rate probe that fails its throughput comparison."""
        command = f"""
{production_function('judge_receive')}
note() {{ echo "$*"; }}
TRICKLE=20000
RECV_TOP=2
rtrial=up
ridx=1
rref=80000
rwin_n=0
rwin_sum=0
rsettle=1
judge_receive 70000
"""
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("acknowledgement step 1 did not help", result.stdout)


if __name__ == "__main__":
    unittest.main()
