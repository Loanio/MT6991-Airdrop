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

i=0
while [ "$(getprop sys.boot_completed)" != 1 ] && [ "$i" -lt 90 ]; do
    sleep 2
    i=$((i + 1))
done

i=0
while { [ ! -f "$RADIO/bin/stack.sh" ] || [ ! -f "$RADIO/kernel/wonder.ko" ]; } && [ "$i" -lt 180 ]; do
    sleep 2
    i=$((i + 1))
done
[ -f "$RADIO/bin/stack.sh" ] && [ -f "$RADIO/kernel/wonder.ko" ] || { echo "AirDrop radio service is not installed"; exit 0; }

mounted() { awk -v p="$1" '$2 == p { found=1 } END { exit !found }' /proc/mounts; }
bind_file() {
    [ -s "$1" ] && [ -f "$2" ] || return 1
    mounted "$2" && return 0
    /system/bin/mount -o bind "$1" "$2" || return 1
    BOUND=1
}
BOUND=0
bind_file "$MODDIR/kernel/mtk_wonder_dev.ko" "$RADIO/kernel/mtk_wonder_dev.ko" || { echo "shim overlay failed"; touch "$MODDIR/disable"; exit 1; }
bind_file "$MODDIR/kernel/wonder.ko" "$RADIO/kernel/wonder.ko" || { echo "WonderTap overlay failed"; touch "$MODDIR/disable"; exit 1; }
bind_file "$MODDIR/radio/owly_coex.ko" "$RADIO/owly_coex.ko" || { echo "coexistence overlay failed"; touch "$MODDIR/disable"; exit 1; }
bind_file "$MODDIR/radio/profiles/6/owly_coex.ko" "$RADIO/profiles/6/owly_coex.ko" || { echo "profile coexistence overlay failed"; touch "$MODDIR/disable"; exit 1; }

if [ "$BOUND" = 1 ]; then
    sh "$RADIO/bin/stack.sh" down || true
    rm -f "$STATE/stack-boot"
fi

mkdir -p "$STATE"
bid=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
i=0
while [ "$i" -lt 120 ]; do
    if [ "$(cat "$STATE/stack-boot" 2>/dev/null)" = "$bid" ]; then
        pid=$(cat "$STATE/watch.pid" 2>/dev/null)
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            if [ -e /sys/class/net/wonder0 ] && [ -e /sys/class/net/awdl0 ]; then
                echo "AirDrop service already started the WonderTap stack"
                exit 0
            fi
            kill "$pid"
            sleep 2
            rm -f "$STATE/watch.pid"
        fi
        break
    fi
    sleep 1
    i=$((i + 1))
done

status=$(/system/bin/cmd wifi status 2>&1)
echo "$status"
case "$status" in
    *"Wifi is connected to "*) ;;
    *) echo "Wi-Fi is not connected; leaving the early WLAN stack in place"; exit 0 ;;
esac

if [ -e /sys/class/net/wonder0 ] && [ -e /sys/class/net/awdl0 ]; then
    echo "WonderTap interfaces are already present"
    exit 0
fi

if sh "$RADIO/bin/stack.sh" up; then
    setsid sh "$RADIO/bin/owly-watch.sh" </dev/null >>"$STATE/watch.log" 2>&1 &
    echo "WonderTap stack started with the early WLAN replacement"
else
    echo "WonderTap stack start failed; leaving Wi-Fi driver active for diagnosis"
fi
