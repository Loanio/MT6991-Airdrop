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

FIX_READY=$(cat /sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready 2>/dev/null)
if [ "$FIX_READY" != Y ]; then
    echo "CCCI callback fix is not active; disabling WonderTap module"
    touch "$MODDIR/disable"
    exit 1
fi

loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }
for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if ! loaded "$name"; then
        echo "Preinit WLAN module is missing: $name; disabling WonderTap module"
        touch "$MODDIR/disable"
        exit 1
    fi
done
if ! grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
    echo "WonderTap provider symbol is absent; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi

i=0
while [ "$(getprop sys.boot_completed)" != 1 ] && [ "$i" -lt 90 ]; do
    sleep 2
    i=$((i + 1))
done

i=0
RADIO_READY=0
while [ "$i" -lt 180 ]; do
    if [ -f "$RADIO/bin/stack.sh" ] && [ -f "$RADIO/kernel/wonder.ko" ]; then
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

STATUS=$(/system/bin/cmd wifi status 2>&1)
echo "$STATUS"
case "$STATUS" in
    *"Wifi is connected to "*) ;;
    *)
        echo "Wi-Fi is not connected; leaving the loaded WLAN stack in place"
        exit 0
        ;;
esac

mkdir -p "$STATE"
watchdog_pid=$(cat "$STATE/watch.pid" 2>/dev/null)
if [ -n "$watchdog_pid" ] && [ -r "/proc/$watchdog_pid/cmdline" ] &&
    tr '\000' ' ' < "/proc/$watchdog_pid/cmdline" 2>/dev/null | grep -Fq "$RADIO/bin/owly-watch.sh"; then
    touch "$STATE/restart-request"
fi
if sh "$RADIO/bin/service.sh"; then
    echo "AirDrop radio startup delegated to the application service"
else
    echo "AirDrop application service returned an error"
fi

