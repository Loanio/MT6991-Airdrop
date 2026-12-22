#!/usr/bin/env python3
"""Validate the packaged PLC110 KSU provider and installer on a host filesystem."""

import gzip
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile


PAYLOADS = ("cfg80211.ko.gz", "mac80211.ko.gz", "wlan_drv_gen4m_6991_6653.ko.gz")


def require(condition, message):
    """Raise a descriptive error when a package invariant is broken."""
    if not condition:
        raise ValueError(message)


def run_installer(script, module):
    """Run the packaged installer with host permissions in an isolated directory."""
    bootstrap = 'set_perm() { chmod "$4" "$1"; }; abort() { echo "$*" >&2; exit 1; }; . "$1"'
    environment = os.environ.copy()
    environment["MODPATH"] = str(module)
    environment["KSU_HAS_HOT_INSTALL"] = "true"
    return subprocess.run(
        ["sh", "-c", bootstrap, "sh", str(script)],
        env=environment, capture_output=True, text=True, check=False,
    )


def check_package(path):
    """Check packaged payloads, bindings, and safe repeated staging."""
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as directory:
        root = pathlib.Path(directory)
        module = root / "updates/mt6991_z_airdrop_wondertap"
        (module / "preinit/bin").mkdir(parents=True)
        (module / "payload").mkdir()
        for helper in ("bind-gzip", "bind-group"):
            (module / "preinit/bin" / helper).write_bytes(archive.read("preinit/bin/" + helper))

        require(bool(archive.read("plc110-boot-health.sh").strip()), "Missing cellular boot check")
        (module / "plc110-ksu-hot-cleanup.sh").write_bytes(archive.read("plc110-ksu-hot-cleanup.sh"))
        (module / "plc110-boot-health.sh").write_bytes(archive.read("plc110-boot-health.sh"))

        properties = archive.read("module.prop").decode().replace("\r\n", "\n")
        version = re.search(r"^version=([0-9.]+)$", properties, re.M)
        require(version is not None, "Missing module version")
        stage_name = "ksu-wondertap-v" + version.group(1).replace(".", "")
        service = archive.read("service.sh").decode().replace("\r\n", "\n")
        require("PENDING=/metadata/airdrop/" + stage_name + "/boot-pending\n" in service,
                "Boot health checks a different stage from preinit")
        stage = root / "metadata" / stage_name
        previous = stage.parent / "ksu-wondertap"
        previous.mkdir(parents=True)
        marker = previous / "previous-provider"
        marker.write_bytes(b"previous")

        bindings = archive.read("preinit/preinit.conf").decode().splitlines()
        bindings = [line for line in bindings if line.strip()]
        require(len(bindings) == 1, "Unexpected preinit binding count")
        fields = shlex.split(bindings[0])
        require(len(fields) == 6 + 2 * len(PAYLOADS) and
                fields[:5] == ["exec", "-t", "30000", "bin/bind-group", "bin/bind-gzip"] and
                fields[5] == "/metadata/airdrop/" + stage_name,
                "Unexpected preinit group")
        compressed = {}
        for index, name in enumerate(PAYLOADS):
            require(fields[6 + 2 * index] == "/metadata/airdrop/" + stage_name + "/" + name,
                    "Preinit stage mismatch: " + name)
            module_name = name.removesuffix(".gz")
            require(fields[7 + 2 * index] == "/vendor_dlkm/lib/modules/" + module_name,
                    "Preinit target mismatch: " + name)
            compressed[name] = archive.read("payload/" + name)
            require(gzip.decompress(compressed[name]) ==
                    archive.read("system/vendor_dlkm/lib/modules/" + module_name),
                    "Compressed provider differs from packaged module: " + name)
            (module / "payload" / name).write_bytes(compressed[name])

        source = archive.read("customize.sh").decode()
        source, count = re.subn(
            r"^STAGE=.*$", "STAGE=" + shlex.quote(str(stage)), source, count=1, flags=re.M
        )
        require(count == 1, "Missing installer stage")
        source = re.sub(r"^PREVIOUS=.*$", "PREVIOUS=" + shlex.quote(str(root / "previous-stage")),
                        source, count=1, flags=re.M)
        source = re.sub(r"^UPDATE_ROOT=.*$", "UPDATE_ROOT=" + shlex.quote(str(module.parent)),
                        source, count=1, flags=re.M)
        require("MODULE_HOT_INSTALL_REQUEST=true" in source and
                "MODULE_HOT_RUN_SCRIPT=plc110-ksu-hot-cleanup.sh" in source,
                "Missing KSU hot install request")
        script = module / "customize.sh"
        script.write_text(source)
        for attempt in range(2):
            result = run_installer(script, module)
            require(result.returncode == 0, f"Staging attempt {attempt + 1} failed: {result.stderr}")
            require(all((stage / name).read_bytes() == compressed[name] for name in PAYLOADS),
                    "Published provider differs from package")
            require(marker.read_bytes() == b"previous", "Previous stage changed")

        (module / "payload" / PAYLOADS[0]).write_bytes(b"different build")
        result = run_installer(script, module)
        require(result.returncode != 0, "Conflicting reinstall unexpectedly succeeded")
        require(all((stage / name).read_bytes() == compressed[name] for name in PAYLOADS),
                "Conflicting reinstall changed the published stage")
        require(marker.read_bytes() == b"previous", "Previous stage changed")
        require(not list(stage.parent.glob(stage.name + ".tmp.*")), "Temporary stage was left behind")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: check_package.py airdrop-wondertap-ksu.zip")
    check_package(sys.argv[1])
    print("Packaged WLAN providers and staging passed")

