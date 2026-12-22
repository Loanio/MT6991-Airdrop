#!/system/bin/sh
# @brief Check the PLC110 provider prerequisites without loading kernel modules.
# @param $1 Path to the bundled provider shim.
# @param $2 Path to the bundled Wonder module.
# @return 0 when the running provider is ready, 78 for an unsupported configuration.

[ -s "${1:-}" ] && [ -s "${2:-}" ] || {
    echo "PLC110 radio modules are missing" >&2
    exit 78
}
grep -q '^wlan_drv_gen4m_6991_6653 ' /proc/modules 2>/dev/null || {
    echo "PLC110 WLAN provider is not loaded" >&2
    exit 78
}
[ "$(cat /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready 2>/dev/null)" = Y ] || {
    echo "PLC110 CCCI callback guard is unavailable" >&2
    exit 78
}
awk '$3 == "dhd_wonder_priv" && $4 == "[wlan_drv_gen4m_6991_6653]" { found = 1; exit } END { if (!found) exit 1 }' /proc/kallsyms 2>/dev/null || {
    echo "PLC110 WLAN provider lacks dhd_wonder_priv" >&2
    exit 78
}
exit 0
