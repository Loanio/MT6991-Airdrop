"""Exercise the project cellular checks without changing device settings."""

import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
RADIO = ROOT / "app/src/main/radio"
HEALTH = RADIO / "plc110-cellular-health.sh"
SESSION = RADIO / "plc110-session.sh"


class CellularHealthTest(unittest.TestCase):
    """Check transport failures and the session preflight using simulated properties."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        commands = {
            "getprop": """#!/bin/sh
case "$1" in
    init.svc.vendor.ril-daemon-mtk) echo "$RIL" ;;
    vendor.ril.md_status_from_ccci) echo "$MD_STATE" ;;
    init.svc.ccci_mdinit) echo "$CCCI" ;;
    init.svc.mtk-modem-daemon-0) echo "$MODEM" ;;
    gsm.version.baseband) echo "$BASEBAND" ;;
    gsm.sim.state) echo "$SIM" ;;
esac
""",
            "pidof": '#!/bin/sh\n[ "$1" = mtkfusionrild ] && [ "$FUSION" = 1 ]\n',
            "settings": '#!/bin/sh\necho "$AIRPLANE"\n',
            "timeout": '#!/bin/sh\n[ "$TIMEOUT_FAIL" != 1 ] || exit 124\nshift\nexec "$@"\n',
        }
        for name, content in commands.items():
            path = self.bin / name
            path.write_text(content)
            path.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        RIL="running", CCCI="running", MODEM="running", MD_STATE="", FUSION="0",
                        BASEBAND="M_V3_P10,M_V3_P10", SIM="LOADED,ABSENT",
                        AIRPLANE="0", TIMEOUT_FAIL="0")

    def health(self, script=HEALTH, **properties):
        """Run the same shell script with the given property values."""
        return subprocess.run(["sh", str(script)], env=dict(self.env, **properties),
                              capture_output=True, text=True, check=False)

    def test_transport_states(self):
        """Reject missing or failed transport while accepting normal SIM states."""
        for properties, expected in (
            ({}, True), ({"SIM": "ABSENT,ABSENT"}, True),
            ({"SIM": "PIN_REQUIRED,ABSENT"}, True), ({"CCCI": "", "MODEM": ""}, True),
            ({"RIL": ""}, False), ({"RIL": "stopped"}, False),
            ({"CCCI": "restarting"}, False), ({"MODEM": "stopped"}, False),
            ({"BASEBAND": ""}, False), ({"BASEBAND": "unknown"}, False),
            ({"SIM": "READY,UNKNOWN"}, True), ({"SIM": "UNKNOWN,ABSENT"}, False),
            ({"SIM": "NOT_READY,ABSENT"}, False), ({"SIM": "UNKNOWN"}, False),
            ({"SIM": "LOADED,CARD_IO_ERROR"}, False),
            ({"SIM": "CARD_RESTRICTED,ABSENT"}, False),
            ({"AIRPLANE": "1", "RIL": "stopped", "BASEBAND": "", "SIM": ""}, True),
        ):
            with self.subTest(properties=properties):
                self.assertEqual(self.health(**properties).returncode == 0, expected)

    def test_plc110_fusion_ril(self):
        """Accept the observed PLC110 service layout only while CCCI and RIL are ready."""
        valid = dict(RIL="", MD_STATE="ready", FUSION="1")
        for override, expected in (
            ({}, True), ({"FUSION": "0"}, False), ({"MD_STATE": ""}, False),
            ({"MD_STATE": "not_ready"}, False), ({"CCCI": ""}, False),
            ({"MODEM": "stopped"}, False), ({"BASEBAND": ""}, False),
            ({"SIM": "LOADED,CARD_IO_ERROR"}, False),
        ):
            with self.subTest(override=override):
                self.assertEqual(self.health(**(valid | override)).returncode == 0, expected)
        self.assertNotEqual(self.health(MD_STATE="not_ready").returncode, 0)

    def test_packaged_health_script(self):
        """Comment removal preserves the behavior of the packaged script."""
        package = runpy.run_path(str(RADIO / "package-mt6991.py"))
        script = self.root / "health.sh"
        script.write_bytes(package["strip_hash_comments"](HEALTH.read_bytes()))
        for properties in ({}, {"RIL": "stopped"}, {"SIM": "LOADED,CARD_IO_ERROR"},
                           {"AIRPLANE": "1", "BASEBAND": ""}):
            with self.subTest(properties=properties):
                self.assertEqual(self.health(script, **properties).returncode,
                                 self.health(HEALTH, **properties).returncode)

    def test_session_preflight_stops_before_radio_setup(self):
        """A failed or timed-out health check never calls the radio setup helper."""
        install = self.root / "install"
        scripts = install / "bin"
        scripts.mkdir(parents=True)
        (scripts / "plc110-cellular-health.sh").write_bytes(HEALTH.read_bytes())
        (scripts / "plc110-radio-ready.sh").write_text('echo "RADIO_SETUP_REACHED"\nexit 78\n')
        session = self.root / "session.sh"
        session.write_text(SESSION.read_text().replace("/data/adb/o13", str(install))
                           .replace("/data/adb/owly/plc110-network", str(self.root / "state")))
        for properties, reached in (({"RIL": "stopped"}, False),
                                    ({"TIMEOUT_FAIL": "1"}, False), ({}, True)):
            with self.subTest(properties=properties):
                result = subprocess.run(["sh", str(session), "prepare"],
                                        env=dict(self.env, PLC110_RADIO_CHANNEL="6", **properties),
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 78)
                self.assertEqual("RADIO_SETUP_REACHED" in result.stdout, reached)


if __name__ == "__main__":
    unittest.main()
