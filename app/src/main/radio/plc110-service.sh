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
       cat "/proc/$owner/cmdline" 2>/dev/null | tr '\000' ' ' | grep -Fq "$D/bin/plc110-service.sh"; then exit 0; fi
    rm -f "$LOCK/pid"
    rmdir "$LOCK" 2>/dev/null || exit 1
    mkdir "$LOCK" || exit 1
fi
echo $$ > "$LOCK/pid"
trap 'rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null' EXIT

# @brief Check the KSU module state before starting or continuing the project daemon.
project_module_enabled() {
    sh "$D/bin/plc110-radio-ready.sh" --module >/dev/null 2>&1
}

# @brief List only daemons owned by this project installation.
project_daemons() {
    for p in $(pidof owly 2>/dev/null); do
        [ "$(readlink "/proc/$p/exe")" = "$D/owly" ] && echo "$p"
    done
}

# @brief Stop only daemons owned by this project installation.
stop_project_daemons() {
    for p in $(project_daemons); do
        kill -TERM "$p" 2>/dev/null
    done
}

# @brief Check whether the PLC110 transmit-rate controller is already running.
speed_controller_running() {
    p=$(cat "$S/stack/speed-watch-supervisor.pid" 2>/dev/null)
    case "$p" in ''|*[!0-9]*) return 1 ;; esac
    [ -r "/proc/$p/cmdline" ] || return 1
    cat "/proc/$p/cmdline" 2>/dev/null | tr '\000' ' ' | grep -Fq "$D/bin/speed-watch.sh"
}

# @brief Start one PLC110 rate controller and remember its process for shutdown.
start_speed_controller() {
    [ -f "$D/bin/speed-watch.sh" ] && [ -x "$D/bin/speed-vcmd" ] || return 0
    speed_controller_running && return 0
    mkdir -p "$S/stack" || return 1
    rm -f "$S/stack/speed-watch-supervisor.pid"
    setsid sh "$D/bin/speed-watch.sh" "$D" </dev/null >/dev/null 2>&1 &
    p=$!
    case "$p" in ''|*[!0-9]*) return 1 ;; esac
    printf '%s\n' "$p" > "$S/stack/speed-watch-supervisor.pid"
}

# @brief Stop only the PLC110 rate controller started by this supervisor.
stop_speed_controller() {
    p=$(cat "$S/stack/speed-watch-supervisor.pid" 2>/dev/null)
    case "$p" in ''|*[!0-9]*) rm -f "$S/stack/speed-watch-supervisor.pid"; return 0 ;; esac
    if [ -r "/proc/$p/cmdline" ] &&
       cat "/proc/$p/cmdline" 2>/dev/null | tr '\000' ' ' | grep -Fq "$D/bin/speed-watch.sh"; then
        kill -TERM "$p" 2>/dev/null || true
    fi
    rm -f "$S/stack/speed-watch-supervisor.pid"
}

trap 'stop_project_daemons; stop_speed_controller; exit 0' HUP INT TERM
if ! project_module_enabled; then
    stop_project_daemons
    stop_speed_controller
    echo 'PLC110 WonderTap KSU module is disabled or unavailable'
    exit 0
fi
while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done
package_uid() {
    cmd package list packages -U "$1" 2>/dev/null |
        sed -n 's/^package:'"$1"' uid:\([0-9]*\)$/\1/p' | head -1
}
refresh_uids() {
    uid=$(package_uid com.owly.android)
    case "$uid" in ''|*[!0-9]*) echo 'PLC110 application UID unavailable'; return 1 ;; esac
    share_uid=$(package_uid com.coloros.oshare)
    tmp="$S/plc110-app-uid.tmp"
    {
        printf '%s\n' "$uid"
        case "$share_uid" in ''|*[!0-9]*) ;; *) printf '%s\n' "$share_uid" ;; esac
    } > "$tmp" || return 1
    chmod 600 "$tmp" || return 1
    mv -f "$tmp" "$S/plc110-app-uid" || return 1
}
refresh_uids || exit 1
export PLC110_TX_COPIES=1
while true; do
    # @brief KSU may be disabled while the daemon is running.
    if ! project_module_enabled; then
        stop_project_daemons
        stop_speed_controller
        echo 'PLC110 WonderTap KSU module was disabled; stopping the project daemon'
        exit 0
    fi
    start_speed_controller
    if [ -f "$S/restart-request" ]; then
        rm -f "$S/restart-request"
        refresh_uids || true
        stop_project_daemons
        sleep 2
    fi
    if [ -z "$(project_daemons)" ]; then
        refresh_uids || true
        "$D/owly" android-daemon >> "$S/daemon.log" 2>&1 &
        sleep 3
    else
        sleep 2
    fi
done
