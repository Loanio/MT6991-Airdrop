from __future__ import annotations

import hashlib
import os
import re
from copy import copy
from pathlib import Path
from struct import pack_into, unpack_from
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

WLAN_NOTE_HEADER = bytes.fromhex("040000001400000003000000474e5500").hex().encode("ascii")
WLAN_NOTE_PATTERN = re.compile(re.escape(WLAN_NOTE_HEADER) + rb"[0-9a-f]{40}")
SUPPORTED_WLAN_BUILD_ID = "47435b112e682e6442f3516bbf463ee84e9a560f"
PLC110_STOCK_WLAN_BUILD_ID = "31f7a3ec21882a33d4d4219e333ee443ecd0f7fb"


def wlan_build_note(build_id: str) -> bytes:
    value = build_id.lower()
    if re.fullmatch(r"[0-9a-f]{40}", value) is None:
        raise ValueError(f"Invalid WLAN module build ID: {build_id!r}")
    return (WLAN_NOTE_HEADER + value.encode("ascii"))


def replace_wlan_build_note(daemon: bytes, build_id: str) -> bytes:
    matches = list(WLAN_NOTE_PATTERN.finditer(daemon))
    if len(matches) != 1:
        raise ValueError(f"Expected one WLAN compatibility note, found {len(matches)}")
    match = matches[0]
    return daemon[: match.start()] + wlan_build_note(build_id) + daemon[match.end() :]


def restore_wifi_policy(daemon: bytes) -> bytes:
    old_digest = "51975d0a4eda2e4de878e98d417b6b64526b0d2edef17f05778c99787e504891"
    offsets = (0x64F90, 0xCF230, 0x11DF60)
    unconditional = bytes.fromhex("f6 00 00 14")
    conditional = bytes.fromhex("c0 1e 00 37")
    sites = [daemon[offset : offset + 4] for offset in offsets]
    if len(set(sites)) != 1 or sites[0] not in (unconditional, conditional):
        raise ValueError("Unexpected AirDrop coexistence policy state")

    original = bytearray(daemon)
    for offset in offsets:
        original[offset : offset + 4] = unconditional
    matches = list(WLAN_NOTE_PATTERN.finditer(original))
    if len(matches) != 1:
        raise ValueError(f"Expected one Owly WLAN compatibility note, found {len(matches)}")
    match = matches[0]
    original = bytearray(
        original[: match.start()] + wlan_build_note(SUPPORTED_WLAN_BUILD_ID) + original[match.end() :]
    )
    if hashlib.sha256(original).hexdigest() != old_digest:
        raise ValueError("Unexpected Pad 2 daemon build")
    restored = bytearray(daemon)
    for offset in offsets:
        restored[offset : offset + 4] = conditional
    return bytes(restored)

def allow_plc110_wlan_build(daemon: bytes, build_id: str | None = None) -> bytes:
    matches = list(WLAN_NOTE_PATTERN.finditer(daemon))
    if len(matches) != 1:
        raise ValueError(f"Expected one Owly WLAN compatibility note, found {len(matches)}")
    current = matches[0].group(0)
    requested = build_id or os.environ.get("PLC110_WLAN_BUILD_ID")
    if requested is None:
        if current == wlan_build_note(SUPPORTED_WLAN_BUILD_ID):
            requested = PLC110_STOCK_WLAN_BUILD_ID
        else:
            return daemon
    target = wlan_build_note(requested)
    if current == target:
        return daemon
    return daemon.replace(current, target, 1)

def channel_six_daemon(daemon: bytes) -> bytes:

    sites = (
        (0x66068, 0), (0x66238, 4),
        (0xD0308, 0), (0xD04D8, 4),
        (0x11F038, 0), (0x11F208, 4),
    )
    profile = bytearray(daemon)
    for offset, register in sites:
        mov = 0x52800000 | register
        if unpack_from("<I", daemon, offset)[0] != mov | (149 << 5):
            raise ValueError(f"Unexpected channel instruction at {offset:#x}")
        pack_into("<I", profile, offset, mov | (6 << 5))
    return bytes(profile)

MODULE_PROP = "\n".join(
    [
        "id=owly",
        "name=AirDrop (MT6991)",
        "version=1.0.58-mt6991",
        "versionCode=158",
        "author=happybear; kernel stack ported from OPAirDrop (TimelessU/Weverses)",
        "description=AirDrop for MediaTek MT6991 devices: OnePlus Pad 2, OPPO Find X8s and X8s+.",
        "",
    ]
).encode()

MT6991_DRIVERS = b'''[drivers."*"]
status = "untested"
mode = "shared"
channels = [149]
reconnect_after_monitor = true
notes = "PLC110 MT6991 WonderTap radio profile"
'''

MT6991_RADIO = b'''station = "wlan0"
allow_untested = true
country = "CN"
channels = [149]
reconnect_after = true
hostapd = "/vendor/bin/hw/hostapd"
'''

def strip_hash_comments(data: bytes) -> bytes:
    out = []
    sq = dq = False
    for number, line in enumerate(data.decode().split("\n")):
        if number == 0 and line.startswith("#!"):
            out.append(line)
            continue
        kept = []
        cut = False
        i = 0
        while i < len(line):
            c = line[i]
            if sq:
                sq = c != "'"
            elif dq:
                if c == "\\" and i + 1 < len(line):
                    kept.append(line[i : i + 2])
                    i += 2
                    continue
                dq = c != '"'
            elif c == "\\" and i + 1 < len(line):
                kept.append(line[i : i + 2])
                i += 2
                continue
            elif c == "'":
                sq = True
            elif c == '"':
                dq = True
            elif c == "#" and (i == 0 or line[i - 1] in " \t;&|("):
                cut = True
                break
            kept.append(c)
            i += 1
        text = "".join(kept)
        if cut:
            text = text.rstrip()
            if not text.strip():
                continue
        out.append(text)
    return ("\n".join(out).rstrip("\n") + "\n").encode()


def validate_wonder_module(data: bytes) -> bytes:
    """Validate the AArch64 Wonder module and its PLC110 identity parameter."""
    if len(data) < 20 or data[:6] != b"\x7fELF\x02\x01" or unpack_from("<H", data, 18)[0] != 183:
        raise ValueError("Expected an AArch64 ELF Wonder module")
    if b"plc110_awdl_mac" not in data:
        raise ValueError("Wonder module lacks the PLC110 AWDL identity parameter")
    return data


def main() -> None:
    source = Path(__file__).resolve().parent
    # radio-install.sh / radio-remove.sh are generated into the APK by Gradle (syncRadioScripts).
    asset = source.parent / "assets" / "radio-mt6991.zip"
    staged = asset.with_suffix(".zip.new")
    wonder = validate_wonder_module(Path(os.environ["PLC110_WONDER_KO"]).read_bytes())
    try:
        with ZipFile(asset) as old, ZipFile(staged, "w") as new:
            if "kernel/wonder.ko" not in old.namelist():
                raise ValueError("Radio package lacks the Wonder module")
            daemon = allow_plc110_wlan_build(restore_wifi_policy(old.read("owly")))
            for entry in old.infolist():
                if entry.filename in {
                    "bin/plc110-owly", "bin/plc110-speed-vcmd",
                    "bin/plc110-service.sh", "bin/plc110-session.sh", "bin/plc110-radio-ready.sh",
                    "bin/plc110-cellular-health.sh",
                    "licenses/owly-mit.txt",
                }:
                    continue
                if entry.filename.startswith("profiles/6/"):
                    continue
                if entry.filename == "bin/remove.sh":
                    continue
                data = old.read(entry)
                if entry.filename == "owly":
                    data = daemon
                elif entry.filename == "kernel/wonder.ko":
                    data = wonder
                elif entry.filename == "bin/speed-vcmd":
                    data = (source / "speed-vcmd.bin").read_bytes()
                elif entry.filename == "service.sh":
                    data = (source / "service.sh").read_bytes()
                elif entry.filename in {"bin/owly-watch.sh", "bin/stack.sh", "bin/speed-watch.sh"}:
                    data = (source / Path(entry.filename).name).read_bytes()
                elif entry.filename == "module.prop":
                    data = MODULE_PROP
                elif entry.filename == "etc/drivers.toml":
                    data = MT6991_DRIVERS
                elif entry.filename == "etc/radio.toml":
                    data = MT6991_RADIO
                elif entry.filename.endswith((".sh", ".toml")):
                    data = strip_hash_comments(data)
                new.writestr(copy(entry), data)
            remove = ZipInfo("bin/remove.sh")
            remove.external_attr = 0o755 << 16
            new.writestr(remove, (source / "remove.sh").read_bytes(), compress_type=ZIP_DEFLATED)
            new.writestr(ZipInfo("profiles/6/owly"),channel_six_daemon(daemon), compress_type=ZIP_DEFLATED)
            new.writestr(ZipInfo("profiles/6/owly_coex.ko"), old.read("owly_coex.ko"), compress_type=ZIP_DEFLATED)
            for name, variable in (
                ("plc110-owly", "PLC110_OWLY_BINARY"),
                ("plc110-speed-vcmd", "PLC110_SPEED_VCMD_BINARY"),
            ):
                binary = os.environ.get(variable)
                data = Path(binary).read_bytes() if binary else old.read("bin/" + name)
                if not data.startswith(b"\x7fELF"):
                    raise ValueError(f"Invalid PLC110 executable: {name}")
                info = ZipInfo("bin/" + name)
                info.external_attr = 0o755 << 16
                new.writestr(info, data, compress_type=ZIP_DEFLATED)
            for name in ("plc110-service.sh", "plc110-session.sh", "plc110-radio-ready.sh", "plc110-cellular-health.sh"):
                info = ZipInfo("bin/" + name)
                info.external_attr = 0o755 << 16
                new.writestr(info, strip_hash_comments((source / name).read_bytes()), compress_type=ZIP_DEFLATED)
            license_file = source.parents[3] / "tools/plc110-protocol/OWLY-LICENSE"
            new.writestr(ZipInfo("licenses/owly-mit.txt"), license_file.read_bytes(), compress_type=ZIP_DEFLATED)
        with ZipFile(staged) as check:
            damaged = check.testzip()
            if damaged:
                raise ValueError(f"Damaged ZIP member {damaged}")
        staged.replace(asset)
    finally:
        staged.unlink(missing_ok=True)

if __name__ == "__main__":
    main()

