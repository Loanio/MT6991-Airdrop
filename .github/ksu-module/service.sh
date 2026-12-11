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

KSU_BIN=/data/adb/ksu/bin/ksud
FIX_STATUS=$("$KSU_BIN" module preinit status 2>&1)
if ! printf '%s\n' "$FIX_STATUS" | grep -q '^mt6991_ccci_callback_fix ok *$'; then
    echo "CCCI callback fix preinit status is not ok; disabling WonderTap module"
    touch "$MODDIR/disable"
    exit 1
fi

loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }
i=0
while ! loaded wlan_drv_gen4m_6991_6653 && [ "$i" -lt 30 ]; do
    echo "Waiting for vendor WLAN module ($i/30)"
    sleep 2
    i=$((i + 1))
done
for name in cfg80211 mac80211 wmt_chrdev_wifi_connac3 conninfra connadp oplus_bsp_boot_projectinfo pcie_mediatek_gen3 connfem; do
    if ! loaded "$name"; then
        echo "WLAN dependency is missing: $name; disabling WonderTap module"
        touch "$MODDIR/disable"
        exit 1
    fi
done
if ! loaded wlan_drv_gen4m_6991_6653; then
    WLAN_KO="$MODDIR/system/vendor_dlkm/lib/modules/wlan_drv_gen4m_6991_6653.ko"
    echo "Vendor loader did not insert WLAN; trying the verified KSU module"
    if ! /system/bin/insmod "$WLAN_KO"; then
        echo "WonderTap WLAN module insertion failed; kernel log follows"
        dmesg | tail -n 160
        touch "$MODDIR/disable"
        exit 1
    fi
fi
if ! loaded wlan_drv_gen4m_6991_6653; then
    echo "WonderTap WLAN module is still absent after insertion; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi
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

i=0
STATUS=""
WIFI_READY=0
while [ "$i" -lt 90 ]; do
    STATUS=$(/system/bin/cmd wifi status 2>&1)
    case "$STATUS" in
        *"Wifi is connected to "*)
            WIFI_READY=1
            break
            ;;
    esac
    if [ "$((i % 5))" -eq 0 ]; then
        echo "Waiting for Wi-Fi connection before WonderTap start ($i/90)"
    fi
    sleep 2
    i=$((i + 1))
done
if [ "$WIFI_READY" != 1 ]; then
    echo "Wi-Fi connection wait expired; keeping the loaded WLAN stack active"
    exit 0
fi
echo "$STATUS"

bid=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
mkdir -p "$STATE"
echo "$bid" > "$STATE/stack-boot"
if sh "$RADIO/bin/stack.sh" up; then
    echo "WonderTap stack started"
else
    echo "WonderTap radio startup failed; stack diagnostics follow"
    cp -f "$STATE/radio.log" /data/local/tmp/airdrop-radio.log 2>/dev/null
    tail -n 100 "$STATE/radio.log" 2>/dev/null
    touch "$MODDIR/disable"
    exit 1
fi
