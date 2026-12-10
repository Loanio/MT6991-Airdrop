#!/system/bin/sh
MODDIR=${0%/*}
SRC="$MODDIR/system/vendor_dlkm/lib/modules"
DST=/vendor_dlkm/lib/modules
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
mounted() { awk -v p="$1" '$2 == p { found=1 } END { exit !found }' /proc/mounts; }
wifi_status() { /system/bin/cmd wifi status 2>&1; }

unload_module() {
    name=$1
    i=0
    while loaded "$name" && [ "$i" -lt 30 ]; do
        /system/bin/rmmod "$name" && break
        i=$((i + 1))
        sleep 1
    done
    ! loaded "$name"
}

unbind_candidates() {
    for name in wlan_drv_gen4m_6991_6653 mac80211 cfg80211; do
        /system/bin/umount -l "$DST/$name.ko" 2>/dev/null || true
    done
}

unbind_radio_candidates() {
    for path in \
        "$RADIO/kernel/mtk_wonder_dev.ko" \
        "$RADIO/kernel/wonder.ko" \
        "$RADIO/owly_coex.ko" \
        "$RADIO/profiles/6/owly_coex.ko"; do
        /system/bin/umount -l "$path" 2>/dev/null || true
    done
}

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

WIFI_WAS_ENABLED=-1
restore_stock() {
    echo "Restoring the vendor WLAN stack"
    /system/bin/rmmod wonder 2>/dev/null || true
    /system/bin/rmmod mtk_wonder_dev 2>/dev/null || true
    /system/bin/rmmod wlan_drv_gen4m_6991_6653 2>/dev/null || true
    /system/bin/rmmod mac80211 2>/dev/null || true
    /system/bin/rmmod cfg80211 2>/dev/null || true
    unbind_radio_candidates
    unbind_candidates
    if ! loaded cfg80211; then /system/bin/insmod "$DST/cfg80211.ko"; echo "vendor cfg80211 rc=$?"; fi
    if ! loaded mac80211; then /system/bin/insmod "$DST/mac80211.ko"; echo "vendor mac80211 rc=$?"; fi
    if ! loaded wlan_drv_gen4m_6991_6653; then /system/bin/insmod "$DST/wlan_drv_gen4m_6991_6653.ko"; echo "vendor WLAN rc=$?"; fi
    if [ "$WIFI_WAS_ENABLED" = 1 ]; then /system/bin/svc wifi enable; fi
    touch "$MODDIR/disable"
}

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

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if [ ! -s "$SRC/$name.ko" ] || [ ! -s "$DST/$name.ko" ]; then
        echo "Required WLAN module file is absent: $name"
        exit 1
    fi
done

i=0
WIFI_STATE_READY=0
while [ "$i" -lt 60 ]; do
    STATUS=$(wifi_status)
    case "$STATUS" in
        *"Wifi is enabled"*) WIFI_WAS_ENABLED=1; WIFI_STATE_READY=1; break ;;
        *"Wifi is disabled"*) WIFI_WAS_ENABLED=0; WIFI_STATE_READY=1; break ;;
    esac
    sleep 2
    i=$((i + 1))
done
if [ "$WIFI_STATE_READY" != 1 ]; then
    echo "Android Wi-Fi service is not ready; the next boot will retry"
    exit 0
fi

if [ -f "$STATE/watch.pid" ]; then
    WATCH_PID=$(cat "$STATE/watch.pid" 2>/dev/null)
    case "$WATCH_PID" in
        ''|*[!0-9]*) ;;
        *) kill "$WATCH_PID" 2>/dev/null || true ;;
    esac
fi
pkill -x owly 2>/dev/null || true
mkdir -p "$STATE"
if [ -f "$STATE/watch.pid" ]; then
    WATCH_PID=$(cat "$STATE/watch.pid" 2>/dev/null)
    case "$WATCH_PID" in
        ''|*[!0-9]*) ;;
        *) kill "$WATCH_PID" 2>/dev/null || true ;;
    esac
fi
pkill -x owly 2>/dev/null || true
sleep 2
if [ -f "$RADIO/bin/stack.sh" ]; then sh "$RADIO/bin/stack.sh" down || true; fi
rm -f "$STATE/stack-boot" "$STATE/watch.pid"
if [ "$WIFI_WAS_ENABLED" = 1 ]; then
    /system/bin/svc wifi disable
    i=0
    while [ "$i" -lt 45 ]; do
        STATUS=$(wifi_status)
        case "$STATUS" in *"Wifi is disabled"*) break ;; esac
        sleep 1
        i=$((i + 1))
    done
fi

for name in wlan_drv_gen4m_6991_6653 mac80211 cfg80211; do
    if loaded "$name"; then
        unload_module "$name" || {
            echo "Could not unload the active $name module"
            restore_stock
            exit 1
        }
        echo "Unloaded vendor $name"
    fi
done

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    /system/bin/insmod "$SRC/$name.ko" || {
        echo "WonderTap $name load failed; restoring vendor modules"
        restore_stock
        exit 1
    }
    echo "WonderTap $name loaded"
done

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if ! loaded "$name"; then
        echo "WonderTap $name is absent after load; restoring vendor modules"
        restore_stock
        exit 1
    fi
done

echo "WonderTap WLAN stack loaded for $ACTUAL"
if [ "$WIFI_WAS_ENABLED" = 1 ]; then
    /system/bin/svc wifi enable
    i=0
    WIFI_CONNECTED=0
    while [ "$i" -lt 180 ]; do
        STATUS=$(wifi_status)
        case "$STATUS" in *"Wifi is connected to "*) WIFI_CONNECTED=1; break ;; esac
        sleep 1
        i=$((i + 1))
    done
    if [ "$WIFI_CONNECTED" != 1 ]; then
        echo "Wi-Fi reconnection timed out; restoring the vendor WLAN stack"
        restore_stock
        exit 1
    fi
fi

BOUND=0
bind_radio_candidates || {
    echo "AirDrop module overlay failed"
    touch "$MODDIR/disable"
    exit 1
}
if [ "$BOUND" = 1 ]; then
    echo "AirDrop kernel modules are overlaid"
fi

STATUS=$(wifi_status)
echo "$STATUS"
case "$STATUS" in
    *"Wifi is connected to "*) ;;
    *)
        echo "Wi-Fi connection is pending; starting the AirDrop watchdog"
        setsid sh "$RADIO/bin/owly-watch.sh" </dev/null >>"$STATE/watch.log" 2>&1 &
        exit 0
        ;;
esac

bid=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
echo "$bid" > "$STATE/stack-boot"
if sh "$RADIO/bin/stack.sh" up; then
    echo "WonderTap stack started"
else
    echo "WonderTap radio startup failed; restoring the vendor WLAN stack"
    restore_stock
    exit 1
fi

if [ -f "$STATE/watch.pid" ] && kill -0 "$(cat "$STATE/watch.pid" 2>/dev/null)" 2>/dev/null; then
    echo "WonderTap watchdog is already running"
    exit 0
fi
pkill -x owly 2>/dev/null || true
sleep 2
setsid sh "$RADIO/bin/owly-watch.sh" </dev/null >>"$STATE/watch.log" 2>&1 &
echo "WonderTap watchdog started"

