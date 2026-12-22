#!/system/bin/sh

# @brief Find an installed PLC110 WonderTap module enabled in KSU.
# @return Zero and the module path when an enabled, non-removing module exists.
plc110_ksu_module() {
    for candidate in \
        /data/adb/modules/mt6991_z_airdrop_wondertap \
        /data/adb/modules/mt6991_airdrop_wondertap; do
        [ -s "$candidate/kernel/mtk_wonder_dev.ko" ] &&
            [ -s "$candidate/kernel/wonder.ko" ] &&
            [ -s "$candidate/kernel.release" ] || continue
        [ ! -e "$candidate/disable" ] && [ ! -e "$candidate/remove" ] || continue
        printf '%s\n' "$candidate"
        return 0
    done
    return 1
}

# @brief Report the enabled module path for installation and supervision.
if [ "${1:-}" = --module ]; then
    plc110_ksu_module
    exit $?
fi

# @brief Check prerequisites without loading kernel modules.
# @param $1 Path to the bundled provider shim.
# @param $2 Path to the bundled Wonder module.
# @return 0 when the running provider is ready, 78 for an unsupported configuration.
plc110_ksu_module >/dev/null || {
    echo "PLC110 WonderTap KSU module is disabled or unavailable" >&2
    exit 78
}
[ -s "${1:-}" ] && [ -s "${2:-}" ] || {
    echo "PLC110 radio modules are missing" >&2
    exit 78
}
grep -q '^wlan_drv_gen4m_6991_6653 ' /proc/modules 2>/dev/null || {
    echo "PLC110 WLAN provider is not loaded" >&2
    exit 78
}
grep -q '^ccci_md_all ' /proc/modules 2>/dev/null || {
    echo "PLC110 CCCI provider is not loaded" >&2
    exit 78
}
[ ! -e /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready ] || {
    echo "PLC110 project CCCI provider is active; leaving the radio stopped" >&2
    exit 78
}
awk '$3 == "dhd_wonder_priv" && $4 == "[wlan_drv_gen4m_6991_6653]" { found = 1; exit } END { if (!found) exit 1 }' /proc/kallsyms 2>/dev/null || {
    echo "PLC110 WLAN provider lacks dhd_wonder_priv" >&2
    exit 78
}
exit 0
