#!/system/bin/sh
cd "${0%/*}" || exit 1
MODDIR=$PWD
if [ "$(getprop ro.product.model)" = PLC110 ] && [ -x "$MODDIR/bin/plc110-service.sh" ]; then
    setsid sh "$MODDIR/bin/plc110-service.sh" </dev/null >> /data/local/tmp/airdrop-start.log 2>&1 &
    exit 0
fi
# Leave the cgroups of whatever started us (the app's root shell, when it is the
# app that starts the radio) so the stack is not frozen or killed with the app.
for f in /sys/fs/cgroup/cgroup.procs /acct/cgroup.procs /dev/cg2_bpf/cgroup.procs     /dev/cpuset/cgroup.procs /dev/cpuctl/cgroup.procs /dev/stune/cgroup.procs /dev/blkio/cgroup.procs; do
    [ -w "$f" ] && echo $$ > "$f" 2>/dev/null
done
S=/data/adb/owly
STACK=$S/stack
mkdir -p "$S" "$STACK" /data/etc

SERVICE_LOCK=$STACK/service.lock
lock_tries=0
while ! mkdir "$SERVICE_LOCK" 2>/dev/null; do
    owner=$(cat "$SERVICE_LOCK/pid" 2>/dev/null)
    case "$owner" in ''|*[!0-9]*) owner="" ;; esac
    if [ -n "$owner" ] && kill -0 "$owner" 2>/dev/null; then
        [ "$lock_tries" -lt 30 ] || exit 0
        lock_tries=$((lock_tries + 1))
        sleep 1
    else
        rm -f "$SERVICE_LOCK/pid"
        rmdir "$SERVICE_LOCK" 2>/dev/null
    fi
done
echo $$ > "$SERVICE_LOCK/pid"
release_service_lock() {
    rm -f "$SERVICE_LOCK/pid"
    rmdir "$SERVICE_LOCK" 2>/dev/null
}
trap release_service_lock EXIT

[ -f /data/etc/radio.toml ]   || cp -f "$MODDIR/etc/radio.toml"   /data/etc/radio.toml
[ -f /data/etc/drivers.toml ] || cp -f "$MODDIR/etc/drivers.toml" /data/etc/drivers.toml

chmod 700 "$MODDIR/owly" 2>/dev/null
chmod 700 "$MODDIR/profiles/6/owly" 2>/dev/null
chmod 700 "$MODDIR/bin/"*.sh 2>/dev/null
chmod 700 "$MODDIR/bin/speed-vcmd" 2>/dev/null
setsid sh "$MODDIR/bin/speed-watch.sh" "$MODDIR" </dev/null >/dev/null 2>&1 &

watchdog_pid=$(cat "$STACK/watch.pid" 2>/dev/null)
watchdog_live=0
if [ -n "$watchdog_pid" ] && [ -r "/proc/$watchdog_pid/cmdline" ] &&
    cat "/proc/$watchdog_pid/cmdline" 2>/dev/null | tr '\000' ' ' | grep -Fq "$MODDIR/bin/owly-watch.sh"; then
    watchdog_live=1
fi
if [ "$watchdog_live" = 1 ]; then
    echo "owly service: a watchdog is already running; startup left to the watchdog"
    exit 0
fi

i=0
while [ "$(getprop sys.boot_completed)" != 1 ] && [ "$i" -lt 90 ]; do
    sleep 2; i=$((i + 1))
done

bid=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)
if [ "$(cat "$STACK/stack-boot" 2>/dev/null)" != "$bid" ]; then
    echo "$bid" > "$STACK/stack-boot"
    initial_channel=149
    if [ -f "$S/coex-on" ] && [ -x "$MODDIR/profiles/6/owly" ] && [ ! -f "$S/policy-5ghz" ]; then
        frequency=$(iw dev wlan0 link 2>/dev/null | awk '/^[[:space:]]*freq:/ { print int($2); exit }')
        case "$frequency" in
            5[0-8][0-9][0-9]) initial_channel=6 ;;
        esac
    fi
    {
        echo "=== $(date) stack up (channel $initial_channel)"
        WONDER_CHANNEL="$initial_channel" sh "$MODDIR/bin/stack.sh" up
        echo "rc=$?"
    } >> "$STACK/stack.log" 2>&1
fi

pkill -x owly 2>/dev/null
sleep 2
setsid sh "$MODDIR/bin/owly-watch.sh" </dev/null >> "$STACK/watch.log" 2>&1 &
echo "owly service: stack loaded, watchdog started"
