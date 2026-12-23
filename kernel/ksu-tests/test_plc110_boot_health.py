"""Exercise the PLC110 boot health check with simulated Android services."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HEALTH = ROOT / ".github/ksu-module/plc110-boot-health.sh"


class Plc110BootHealthTest(unittest.TestCase):
    """Check boot confirmation with different SIM and radio states."""

    def check(self, sim="LOADED,ABSENT", ril="running", airplane="0", registry=None, timeout_ok="1",
              md_state="", fusion="0", ccci="running", modem="running"):
        """Run the real health check with controlled system command results."""
        if registry is None:
            registry = "    mServiceState={mVoiceRegState=0(IN_SERVICE), mDataRegState=3(POWER_OFF)}"
        env = dict(os.environ, SIM=sim, RIL=ril, AIRPLANE=airplane, REGISTRY=registry, TIMEOUT_OK=timeout_ok,
                   MD_STATE=md_state, FUSION=fusion, CCCI=ccci, MODEM=modem)
        script = r'''
getprop() {
    case "$1" in
        init.svc.vendor.ril-daemon-mtk) printf '%s\n' "$RIL" ;;
        vendor.ril.md_status_from_ccci) printf '%s\n' "$MD_STATE" ;;
        init.svc.ccci_mdinit) printf '%s\n' "$CCCI" ;;
        init.svc.mtk-modem-daemon-0) printf '%s\n' "$MODEM" ;;
        gsm.sim.state) printf '%s\n' "$SIM" ;;
        *) return 1 ;;
    esac
}
pidof() { [ "$1" = mtkfusionrild ] && [ "$FUSION" = 1 ]; }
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

    def test_wlan_ready(self):
        """Require an up interface when Wi-Fi is enabled."""
        script = r'''
settings() { printf '%s\n' "$WIFI_ON"; }
. "$1"
plc110_wlan_ready "$2"
'''
        with tempfile.TemporaryDirectory() as directory:
            flags = Path(directory) / "flags"
            for value, wifi, ready in (
                ("0x1203", "1", True), ("0x1002", "1", False),
                ("0x1002", "2", False), ("0x1002", "0", True),
                ("0x1002", "3", True), ("invalid", "1", False),
                ("0x1003", "", False), ("", "0", False),
            ):
                with self.subTest(flags=value, wifi=wifi):
                    flags.write_text(value)
                    result = subprocess.run(
                        ["sh", "-c", script, "sh", str(HEALTH), directory],
                        env=dict(os.environ, WIFI_ON=wifi), capture_output=True, check=False,
                    )
                    self.assertEqual(result.returncode == 0, ready)
            flags.unlink()
            result = subprocess.run(["sh", "-c", script, "sh", str(HEALTH), directory],
                                    env=dict(os.environ, WIFI_ON="0"), capture_output=True, check=False)
            self.assertNotEqual(result.returncode, 0)

    def test_stable_boot_window(self):
        """Require consecutive readiness checks and stop after a bounded wait."""
        script = r'''
. "$1"
sleep() { [ "$1" = 5 ]; }
checks=0
ready() {
    checks=$((checks + 1))
    case "$MODE" in
        stable) return 0 ;;
        recovery) [ "$checks" -ne 4 ] ;;
        intermittent) [ $((checks % 2)) -eq 1 ] ;;
        failed) return 1 ;;
    esac
}
plc110_wait_for_stable_boot ready
status=$?
echo "$checks"
exit "$status"
'''
        for mode, expected_status, expected_checks in (
            ("stable", 0, 6), ("recovery", 0, 10),
            ("intermittent", 1, 24), ("failed", 1, 24),
        ):
            with self.subTest(mode=mode):
                result = subprocess.run(["sh", "-c", script, "sh", str(HEALTH)],
                                        env=dict(os.environ, MODE=mode), capture_output=True,
                                        text=True, check=False)
                self.assertEqual(result.returncode, expected_status)
                self.assertEqual(int(result.stdout.strip()), expected_checks)

    def test_stable_boot_requires_a_predicate(self):
        """Reject an empty readiness check."""
        result = subprocess.run(["sh", "-c", '. "$1"; plc110_wait_for_stable_boot',
                                 "sh", str(HEALTH)], capture_output=True, check=False)
        self.assertNotEqual(result.returncode, 0)

    def test_registered_sim(self):
        """Accept a current voice or data registration for an unlocked SIM."""
        self.assertTrue(self.check())
        self.assertTrue(self.check(sim="ABSENT,READY", registry="mServiceState={mDataRegState=0(IN_SERVICE)}"))

    def test_plc110_fusion_ril(self):
        """Confirm the PLC110 RIL layout and reject incomplete initialization."""
        valid = dict(ril="", md_state="ready", fusion="1")
        self.assertTrue(self.check(**valid))
        for override in ({"fusion": "0"}, {"md_state": ""}, {"md_state": "not_ready"},
                         {"ccci": ""}, {"modem": "stopped"}):
            with self.subTest(override=override):
                self.assertFalse(self.check(**(valid | override)))
        self.assertFalse(self.check(md_state="not_ready"))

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
