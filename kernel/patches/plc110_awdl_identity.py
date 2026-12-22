"""Configure the pinned Wonder driver with the PLC110 AWDL identity."""

from pathlib import Path
import sys


def replace_once(source: str, old: str, new: str) -> str:
    """Replace a pinned source fragment and reject unexpected source revisions."""
    if source.count(old) != 1:
        raise ValueError(f"Expected one Wonder source fragment, found {source.count(old)}: {old[:80]}")
    return source.replace(old, new, 1)


def patch_mac80211(source: str) -> str:
    """Add the read-only module parameter and pass it into WonderTap initialization."""
    source = replace_once(source, '#include <linux/etherdevice.h>', '#include <linux/etherdevice.h>\n#include <linux/hex.h>')
    source = replace_once(
        source,
        'static char *virtual_name = VDEV_NAME;',
        '''/** @brief Optional PLC110 AWDL address supplied when the module is loaded. */
static char *plc110_awdl_mac;
module_param(plc110_awdl_mac, charp, 0444);
MODULE_PARM_DESC(plc110_awdl_mac, "PLC110 AWDL interface address");

static char *virtual_name = VDEV_NAME;''',
    )
    return replace_once(
        source,
        '\tret = wondertap_init(&wonder->wondertap_data, &wondertap_init_params);',
        '''\tif (plc110_awdl_mac &&
\t    (!mac_pton(plc110_awdl_mac, wondertap_init_params.mac_addr) ||
\t     !is_valid_ether_addr(wondertap_init_params.mac_addr))) {
\t\twonder_error("Invalid PLC110 AWDL address.\\n");
\t\treturn -EINVAL;
\t}
\tret = wondertap_init(&wonder->wondertap_data, &wondertap_init_params);''',
    )


def patch_wondertap(source: str) -> str:
    """Honor a supplied address and retain random addressing for other callers."""
    return replace_once(
        source,
        '\t\teth_random_addr(wondertap->mac_addr);',
        '''\t\tif (_params && is_valid_ether_addr(_params->mac_addr))
\t\t\tmemcpy(wondertap->mac_addr, _params->mac_addr, ETH_ALEN);
\t\telse
\t\t\teth_random_addr(wondertap->mac_addr);''',
    )


def main() -> None:
    """Patch the two files in the pinned Wonder source tree."""
    root = Path(sys.argv[1])
    mac_path = root / "mac80211.c"
    tap_path = root / "wondertap.c"
    mac = patch_mac80211(mac_path.read_text())
    tap = patch_wondertap(tap_path.read_text())
    mac_path.write_text(mac)
    tap_path.write_text(tap)


if __name__ == "__main__":
    main()
