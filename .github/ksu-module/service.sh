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

i=0
PROVIDER_READY=0
while [ "$i" -lt 45 ]; do
    if loaded ccci_md_all &&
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

# @brief Confirm a completed boot before allowing this provider on the next boot.
PENDING=/metadata/airdrop/ksu-wondertap-v155/boot-pending
if [ -f "$PENDING" ]; then
    i=0
    # @brief Confirm cellular registration when an unlocked SIM is available.
    if [ ! -r "$MODDIR/plc110-boot-health.sh" ]; then
        echo "Cellular boot check unavailable; disabling module for next boot"
        touch "$MODDIR/disable"
        exit 1
    fi
    . "$MODDIR/plc110-boot-health.sh"
    boot_confirmed() {
        [ "$(getprop sys.boot_completed)" = 1 ] &&
            [ -n "$(getprop gsm.version.baseband)" ] && [ -d /sys/class/net/wlan0 ] &&
            plc110_cellular_ready
    }
    while [ "$i" -lt 120 ]; do
        if boot_confirmed; then
            break
        fi
        sleep 1
        i=$((i + 1))
    done
    if ! boot_confirmed || ! rm -f "$PENDING"; then
        echo "WLAN boot was not confirmed; keeping the stock fallback for the next boot"
        touch "$MODDIR/disable"
        exit 1
    fi
fi

# @brief Start the protocol stack only when the project is enabled.
if [ ! -f /data/adb/owly/plc110-enabled ]; then
    echo "PLC110 AirDrop is disabled; leaving the protocol stack stopped"
    exit 0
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

# @brief The PLC110 project marker controls startup independently of vendor sharing settings.
mkdir -p "$STATE"
if [ -f "$RADIO/service.sh" ]; then
    setsid sh "$RADIO/service.sh" </dev/null >> "$STATE/ksu-service.log" 2>&1 &
    echo "AirDrop application service launched"
else
    echo "AirDrop application service is not installed"
fi
