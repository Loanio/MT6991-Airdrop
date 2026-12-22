"""Exercise the PLC110 boot health check with simulated Android services."""

import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
HEALTH = ROOT / ".github/ksu-module/plc110-boot-health.sh"


class Plc110BootHealthTest(unittest.TestCase):
    """Check boot confirmation with different SIM and radio states."""

    def check(self, sim="LOADED,ABSENT", ril="running", airplane="0", registry=None, timeout_ok="1"):
        """Run the real health check with controlled system command results."""
        if registry is None:
            registry = "    mServiceState={mVoiceRegState=0(IN_SERVICE), mDataRegState=3(POWER_OFF)}"
        env = dict(os.environ, SIM=sim, RIL=ril, AIRPLANE=airplane, REGISTRY=registry, TIMEOUT_OK=timeout_ok)
        script = r'''
getprop() {
    case "$1" in
        init.svc.vendor.ril-daemon-mtk) printf '%s\n' "$RIL" ;;
        gsm.sim.state) printf '%s\n' "$SIM" ;;
        *) return 1 ;;
    esac
}
settings() { printf '%s\n' "$AIRPLANE"; }
timeout() {
    [ "$1" = 5 ] && [ "$TIMEOUT_OK" = 1 ] || return 1
    shift
    "$@"
}
dumpsys() { printf '%s\n' "$REGISTRY"; }
. "$1"
plc110_cellular_ready
'''
        return subprocess.run(["sh", "-c", script, "sh", str(HEALTH)], env=env,
                              capture_output=True, text=True, check=False).returncode == 0

    def test_registered_sim(self):
        """Accept a current voice or data registration for an unlocked SIM."""
        self.assertTrue(self.check())
        self.assertTrue(self.check(sim="ABSENT,READY", registry="mServiceState={mDataRegState=0(IN_SERVICE)}"))

    def test_unregistered_sim(self):
        """Keep the fallback when a ready SIM has no current service."""
        self.assertFalse(self.check(registry="mServiceState={mVoiceRegState=3(POWER_OFF)}"))
        self.assertFalse(self.check(registry="last mVoiceRegState=0(IN_SERVICE)"))
        self.assertFalse(self.check(timeout_ok="0"))

    def test_radio_and_sim_initialization(self):
        """Wait for the RIL and for SIM initialization."""
        for sim in ("", "UNKNOWN,ABSENT", "NOT_READY,ABSENT", "CARD_IO_ERROR,ABSENT",
                    "CARD_RESTRICTED,ABSENT", "LOADED,CARD_IO_ERROR", "UNRECOGNIZED"):
            with self.subTest(sim=sim):
                self.assertFalse(self.check(sim=sim))
        self.assertFalse(self.check(ril="stopped"))

    def test_unavailable_sim_or_airplane_mode(self):
        """Allow boot when registration cannot be checked by design."""
        for sim in ("ABSENT,ABSENT", "PIN_REQUIRED,ABSENT", "PUK_REQUIRED,ABSENT",
                    "NETWORK_LOCKED,ABSENT"):
            with self.subTest(sim=sim):
                self.assertTrue(self.check(sim=sim, registry=""))
        self.assertTrue(self.check(airplane="1", registry=""))
        self.assertFalse(self.check(airplane=""))


if __name__ == "__main__":
    unittest.main()
