`n#!/system/bin/sh

LOG=/data/local/tmp/airdrop-wondertap-initrc.log
exec >>"$LOG" 2>&1
set -x

echo "KSU init WLAN provider trigger"
loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }

if loaded cfg80211 || loaded mac80211 || loaded wlan_drv_gen4m_6991_6653; then
    echo "WLAN module already present; preserving the loaded set"
    exit 0
fi

FIX_READY=$(cat /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready 2>/dev/null)
if [ "$FIX_READY" != Y ]; then
    echo "CCCI callback fix is not ready; skipping WLAN provider load"
    exit 0
fi

/vendor/bin/modprobe -v -a -d /vendor_dlkm/lib/modules \
    cfg80211 mac80211 wlan_drv_gen4m_6991_6653
MODPROBE_STATUS=$?
echo "Matched WLAN provider modprobe status=$MODPROBE_STATUS"
for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    grep "^$name " /proc/modules 2>/dev/null
done
if grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
    echo "WonderTap provider symbol is ready"
else
    echo "WonderTap provider symbol is unavailable"
fi

exit 0
