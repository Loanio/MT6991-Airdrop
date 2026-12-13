#!/system/bin/sh
MODDIR=${0%/*}
LOG=/data/local/tmp/airdrop-wondertap-postfs.log
exec >>"$LOG" 2>&1
set -x

EXPECTED=$(cat "$MODDIR/kernel.release" 2>/dev/null)
ACTUAL=$(uname -r)
if [ -z "$EXPECTED" ] || [ "$ACTUAL" != "$EXPECTED" ]; then
    echo "kernel mismatch: expected=$EXPECTED actual=$ACTUAL; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi

echo "Kernel release verified: $ACTUAL; WonderTap modules were prepared during preinit"

loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }
i=0
MODULES_READY=0
while [ "$(getprop vendor.all.modules.ready 2>/dev/null)" != 1 ] && [ "$i" -lt 45 ]; do
    sleep 1
    i=$((i + 1))
done
if [ "$(getprop vendor.all.modules.ready 2>/dev/null)" = 1 ]; then
    MODULES_READY=1
fi

if [ "$MODULES_READY" = 1 ]; then
    FIX_READY=$(cat /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready 2>/dev/null)
    WLAN_COUNT=0
    loaded cfg80211 && WLAN_COUNT=$((WLAN_COUNT + 1))
    loaded mac80211 && WLAN_COUNT=$((WLAN_COUNT + 1))
    loaded wlan_drv_gen4m_6991_6653 && WLAN_COUNT=$((WLAN_COUNT + 1))
    if [ "$WLAN_COUNT" = 0 ] && [ "$FIX_READY" = Y ]; then
        echo "Vendor module pass completed without WLAN; loading the matched A15 provider set"
        /vendor/bin/modprobe -v -a -d /vendor_dlkm/lib/modules \
            cfg80211 mac80211 wlan_drv_gen4m_6991_6653
        MODPROBE_STATUS=$?
        echo "Matched WLAN provider modprobe status=$MODPROBE_STATUS"
    elif [ "$WLAN_COUNT" = 0 ]; then
        echo "CCCI callback fix is not ready; skipping WLAN fallback"
    elif [ "$WLAN_COUNT" != 3 ]; then
        echo "Partial WLAN module set detected ($WLAN_COUNT of 3); keeping the live set intact"
    fi
else
    echo "Vendor module pass readiness timed out; skipping WLAN fallback"
fi


