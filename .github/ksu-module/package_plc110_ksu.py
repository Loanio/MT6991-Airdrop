#!/usr/bin/env python3
"""Package the matching PLC110 WLAN modules for KernelSU preinit."""

import argparse
import gzip
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

WLAN = "wlan_drv_gen4m_6991_6653"
KERNEL_RELEASE = "6.6.89-android15-OP-WILD"
STAGE = "/metadata/airdrop/ksu-wondertap-v148"


def require_module(path: Path, name: str, marker: bytes = b"") -> bytes:
    """Read and validate an AArch64 module and its expected metadata."""
    data = path.read_bytes()
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4:6] != b"\x02\x01":
        raise ValueError(f"Invalid ELF module: {path}")
    if int.from_bytes(data[18:20], "little") != 183:
        raise ValueError(f"Module is not AArch64: {path}")
    for expected in (f"name={name}\0".encode(), f"vermagic={KERNEL_RELEASE} ".encode(), marker):
        if expected and expected not in data:
            raise ValueError(f"Missing {expected!r} in {path}")
    return data


def write_entry(archive: ZipFile, name: str, data: bytes, mode: int = 0o644) -> None:
    """Write a regular file with the permissions required by KernelSU."""
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (0o100000 | mode) << 16
    entry.compress_type = ZIP_DEFLATED
    archive.writestr(entry, data)


def package(template: Path, modules: Path, helper: Path, radio: Path, output: Path) -> None:
    """Create a complete, versioned preinit package from one cloud build."""
    expected = {
        "cfg80211": modules / "cfg80211.ko",
        "mac80211": modules / "mac80211.ko",
        WLAN: modules / f"{WLAN}-wondertap.ko",
        "wonder": modules / "wonder.ko",
        "mtk_wonder_dev": modules / "mtk_wonder_dev.ko",
    }
    data = {
        name: require_module(path, name, {
            WLAN: b"dhd_wonder_priv",
            "wonder": b"parm=plc110_awdl_mac:",
            "mtk_wonder_dev": f"depends={WLAN}".encode(),
        }.get(name, b""))
        for name, path in expected.items()
    }
    helper_data = helper.read_bytes()
    if helper_data[:4] != b"\x7fELF" or int.from_bytes(helper_data[18:20], "little") != 183:
        raise ValueError("Invalid AArch64 preinit helper")
    for name in ("customize.sh", "preinit/preinit.conf"):
        if STAGE not in (template / name).read_text():
            raise ValueError(f"Incorrect preinit stage in {name}")
    with ZipFile(radio) as source:
        coex = source.read("owly_coex.ko")
    with ZipFile(output, "w") as archive:
        for name in ("module.prop", "customize.sh", "post-fs-data.sh", "service.sh",
                     "airdrop-wlan.sh", "sepolicy.rule", "skip_mount",
                     "initrc/airdrop-wlan.rc", "preinit/preinit.conf"):
            mode = 0o755 if name.endswith(".sh") else 0o644
            write_entry(archive, name, (template / name).read_bytes(), mode)
        write_entry(archive, "kernel.release", (KERNEL_RELEASE + "\n").encode())
        write_entry(archive, "preinit/bin/bind-gzip", helper_data, 0o755)
        for name in ("cfg80211", "mac80211", WLAN):
            write_entry(archive, f"system/vendor_dlkm/lib/modules/{name}.ko", data[name])
            write_entry(archive, f"payload/{name}.ko.gz", gzip.compress(data[name], mtime=0))
        for name in ("wonder", "mtk_wonder_dev"):
            write_entry(archive, f"kernel/{name}.ko", data[name])
        for name in ("radio/owly_coex.ko", "radio/profiles/6/owly_coex.ko"):
            write_entry(archive, name, coex)


def main() -> None:
    """Parse paths for the cloud build and produce the KernelSU ZIP."""
    parser = argparse.ArgumentParser()
    for name in ("template", "modules", "helper", "radio", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    package(args.template, args.modules, args.helper, args.radio, args.output)


if __name__ == "__main__":
    main()
