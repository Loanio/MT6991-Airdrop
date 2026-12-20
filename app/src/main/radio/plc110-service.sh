#!/system/bin/sh
set -u
D=/data/adb/o13
S=/data/adb/owly
mkdir -p "$S"
LOCK=$S/plc110-supervisor
if ! mkdir "$LOCK" 2>/dev/null; then
    owner=$(cat "$LOCK/pid" 2>/dev/null)
    case "$owner" in ''|*[!0-9]*) exit 1 ;; esac
    if [ -r "/proc/$owner/cmdline" ] &&
       tr '\000' ' ' < "/proc/$owner/cmdline" | grep -Fq "$D/bin/plc110-service.sh"; then exit 0; fi
    rm -f "$LOCK/pid"
    rmdir "$LOCK" 2>/dev/null || exit 1
    mkdir "$LOCK" || exit 1
fi
echo $$ > "$LOCK/pid"
trap 'rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null' EXIT
trap 'exit 0' HUP INT TERM
while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done
uid=$(cmd package list packages -U com.owly.android 2>/dev/null |
    sed -n 's/^package:com\.owly\.android uid:\([0-9]*\)$/\1/p' | head -1)
case "$uid" in ''|*[!0-9]*) echo 'PLC110 application UID unavailable'; exit 1 ;; esac
printf '%s\n' "$uid" > "$S/plc110-app-uid"
chmod 600 "$S/plc110-app-uid"
export PLC110_TX_COPIES=3
while true; do
    if [ -f "$S/restart-request" ]; then
        rm -f "$S/restart-request"
        for p in $(pidof owly 2>/dev/null); do
            [ "$(readlink "/proc/$p/exe")" = "$D/owly" ] && kill -TERM "$p" 2>/dev/null
        done
        sleep 2
    fi
    if ! pidof owly >/dev/null 2>&1; then
        "$D/owly" android-daemon >> "$S/daemon.log" 2>&1
        sleep 3
    else
        sleep 2
    fi
done
