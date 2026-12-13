#!/system/bin/sh
MODDIR=${0%/*}
RADIO=/data/adb/o13
STATE=/data/adb/owly/stack
LOG=/data/local/tmp/airdrop-wondertap-modules.log
exec >>"$LOG" 2>&1
set -x

EXPECTED=$(cat "$MODDIR/kernel.release" 2>/dev/null)
ACTUAL=$(uname -r)
if [ -z "$EXPECTED" ] || [ "$ACTUAL" != "$EXPECTED" ]; then
    echo "kernel mismatch: expected=$EXPECTED actual=$ACTUAL; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi

loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }

# Android's vendor modprobe pass can finish without loading the bound WLAN set.
# Retry only when all three modules are absent, after the vendor module pass has
# completed, so this never mixes the patched provider with stock cfg80211/mac80211.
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

i=0
PROVIDER_READY=0
while [ "$i" -lt 45 ]; do
    FIX_READY=$(cat /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready 2>/dev/null)
    if [ "$FIX_READY" = Y ] &&
        loaded cfg80211 &&
        loaded mac80211 &&
        loaded wlan_drv_gen4m_6991_6653 &&
        grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
        PROVIDER_READY=1
        break
    fi
    sleep 2
    i=$((i + 1))
done
if [ "$PROVIDER_READY" != 1 ]; then
    echo "CCCI/WLAN preinit provider did not become ready; disabling module for next boot"
    touch "$MODDIR/disable"
    exit 1
fi

i=0
RADIO_READY=0
while [ "$i" -lt 45 ]; do
    if [ -f "$RADIO/service.sh" ] && [ -f "$RADIO/kernel/wonder.ko" ]; then
        RADIO_READY=1
        break
    fi
    sleep 2
    i=$((i + 1))
done
if [ "$RADIO_READY" != 1 ]; then
    echo "AirDrop radio package is not installed yet"
    exit 0
fi

mounted() { awk -v p="$1" '$2 == p { found=1 } END { exit !found }' /proc/mounts; }
bind_file() {
    [ -s "$1" ] && [ -f "$2" ] || return 1
    mounted "$2" && return 0
    /system/bin/mount -o bind "$1" "$2" || return 1
    BOUND=1
}
bind_radio_candidates() {
    bind_file "$MODDIR/kernel/mtk_wonder_dev.ko" "$RADIO/kernel/mtk_wonder_dev.ko" || return 1
    bind_file "$MODDIR/kernel/wonder.ko" "$RADIO/kernel/wonder.ko" || return 1
    bind_file "$MODDIR/radio/owly_coex.ko" "$RADIO/owly_coex.ko" || return 1
    bind_file "$MODDIR/radio/profiles/6/owly_coex.ko" "$RADIO/profiles/6/owly_coex.ko"
}

BOUND=0
bind_radio_candidates || {
    echo "AirDrop radio overlay failed; disabling WonderTap module"
    touch "$MODDIR/disable"
    exit 1
}
if [ "$BOUND" = 1 ]; then
    echo "AirDrop radio modules are overlaid"
fi

if [ "$(settings get system oshare_state 2>/dev/null)" != 1 ]; then
    echo "AirDrop is disabled; radio stack will start when enabled in the app"
    exit 0
fi

mkdir -p "$STATE"
watchdog_pid=$(cat "$STATE/watch.pid" 2>/dev/null)
if [ -n "$watchdog_pid" ] && [ -r "/proc/$watchdog_pid/cmdline" ] &&
    tr '\000' ' ' < "/proc/$watchdog_pid/cmdline" 2>/dev/null | grep -Fq "$RADIO/bin/owly-watch.sh"; then
    touch "$STATE/restart-request"
fi
if [ -f "$RADIO/service.sh" ]; then
    setsid sh "$RADIO/service.sh" </dev/null >> "$STATE/ksu-service.log" 2>&1 &
    echo "AirDrop application service launched"
else
    echo "AirDrop application service is not installed"
fi

