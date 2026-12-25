#!/system/bin/sh
set -u

MODDIR=$(CDPATH= cd -- "${0%/*}/.." && pwd)
KO="$MODDIR/kernel"
STATE=/data/adb/owly/stack
LOG=$STATE/radio.log
CHAN=${WONDER_CHANNEL:-6}
VENDOR=wlan_drv_gen4m_6991_6653
PRIV_OFFSET=0x9b40

mkdir -p "$STATE"
log() { echo "$(date '+%H:%M:%S') $*" >> "$LOG"; }
loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }

etc_is_intact() {
    [ "$(ls /system/etc 2>/dev/null | wc -l)" -ge 60 ] &&
        [ -e /system/etc/llndk.libraries.txt ]
}

preflight() {
    [ "$(id -u)" = 0 ] || { echo 'need root'; return 2; }
    if [ "${PLC110_SESSION:-0}" != 1 ]; then
        pidof owly >/dev/null 2>&1 && { echo 'owly is running; radio setup left untouched'; return 4; }
    fi
    etc_is_intact || { echo '/system/etc is not intact; refusing to load'; return 1; }
    case "$(getprop ro.product.model)" in
        OPD2508|PKT110|PLB110|PLC110) ;;
        *) echo "unsupported model $(getprop ro.product.model)"; return 2 ;;
    esac
    if [ "$(getprop ro.product.model)" = PLC110 ]; then
        [ "$(settings get global wifi_on 2>/dev/null)" = 1 ] || {
            log "Android Wi-Fi is not enabled; deferring WonderTap bring-up"
            echo 'Android Wi-Fi is not enabled; retry when wlan0 is ready'
            return 3
        }
        wlan_status=$(ip link show dev wlan0 2>/dev/null) || wlan_status=
        case "$wlan_status" in
            *",UP,"*) ;;
            *) log "wlan0 is absent or IFF_UP is clear; deferring WonderTap bring-up"
               echo 'wlan0 is not up; retry when wlan0 is ready'
               return 3 ;;
        esac
    fi
    loaded "$VENDOR" || { echo "$VENDOR is not loaded; start Wi-Fi once first"; return 3; }
}

remove_awdl() {
    [ -e /sys/class/net/awdl0 ] || return 0
    ip link set awdl0 down 2>/dev/null
    if iw dev awdl0 info >/dev/null 2>&1; then
        iw dev awdl0 del 2>>"$LOG" || return 1
    else
        ip tuntap del dev awdl0 mode tap 2>>"$LOG" || {
            log "awdl0 exists but could not be detached as a TAP"
            return 1
        }
    fi
}

load_shim() {
    # New provider modules import the WLAN descriptor directly.
    if grep -a -q "depends=$VENDOR" "$KO/mtk_wonder_dev.ko" 2>/dev/null; then
        insmod "$KO/mtk_wonder_dev.ko" 2>>"$LOG" || {
            log "direct Wonder provider load failed"; return 4;
        }
        log "direct Wonder provider loaded"
        return 0
    fi
    # @brief PLC110 requires the direct provider and never changes kernel pointer policy.
    if [ "${PLC110_SESSION:-0}" = 1 ]; then
        log "PLC110 requires a direct Wonder provider"
        return 4
    fi
    [ "$(cat /proc/sys/kernel/kptr_restrict 2>/dev/null)" != 0 ] &&
        echo 0 > /proc/sys/kernel/kptr_restrict 2>/dev/null
    sym=$(awk -v m="[$VENDOR]" '$3=="dhd_wonder_priv" && $4==m {print $1; exit}' /proc/kallsyms 2>/dev/null)
    case "$sym" in
        ''|0000000000000000) sym="" ;;
        *) priv="0x$sym"
           insmod "$KO/mtk_wonder_dev.ko" priv_addr="$priv" 2>>"$LOG" || {
               log "shim load failed"; echo "shim failed"; return 4; }
           log "shim up, priv=$priv (dhd_wonder_priv from kallsyms)"
           return 0 ;;
    esac
    if [ "$(getprop ro.product.model)" != OPD2508 ]; then
        log "dhd_wonder_priv not visible in kallsyms; refusing to guess its address on $(getprop ro.product.model)"
        echo "gen4m priv symbol not found"
        return 3
    fi
    rodata=$(cat "/sys/module/$VENDOR/sections/.rodata" 2>/dev/null)
    case "$rodata" in
        0x0000000000000000|"")
            log "gen4m rodata unreadable; is $VENDOR loaded?"
            echo "gen4m not ready"
            return 3
            ;;
    esac
    hex=${rodata#0x}
    hi=${hex%????????}
    lo=${hex#????????}
    lo_hi=$(( 0x${lo%????} ))
    lo_lo=$(( 0x${lo#????} + PRIV_OFFSET ))
    if [ "$lo_lo" -gt 65535 ]; then
        lo_hi=$(( lo_hi + 1 ))
        lo_lo=$(( lo_lo - 65536 ))
    fi
    if [ "$lo_hi" -gt 65535 ]; then
        hi=$(printf '%x' $(( 0x$hi + 1 )))
        lo_hi=$(( lo_hi - 65536 ))
    fi
    priv="0x${hi}$(printf '%04x%04x' "$lo_hi" "$lo_lo")"

    insmod "$KO/mtk_wonder_dev.ko" priv_addr="$priv" 2>>"$LOG" || {
        log "shim load failed"
        echo "shim failed"
        return 4
    }
    log "shim up, priv=$priv"
    return 0
}

rxhandler_stamp() {
    dmesg 2>/dev/null \
        | grep 'Registered mac80211 RX handler with Vendor' \
        | tail -1 \
        | sed -n 's/^\[ *\([0-9][0-9]*\)\..*/\1/p'
}

# Wait for the vendor's asynchronous WonderTap initialization to finish.
wait_for_wondertap() {
    tries=0
    while [ "$tries" -lt 20 ]; do
        [ "$(cat /sys/class/net/wondertap0/operstate 2>/dev/null)" = up ] && return 0
        sleep 0.25
        tries=$((tries + 1))
    done
    return 1
}

prepare_memory() {
    sync
    echo 3 > /proc/sys/vm/drop_caches 2>/dev/null
    echo 1 > /proc/sys/vm/compact_memory 2>/dev/null
    sleep 2
}

try_up() {
    for i in wonder0; do
        [ -e /sys/class/net/$i ] && ip link set "$i" down 2>/dev/null
        [ -e /sys/class/net/$i ] && iw dev "$i" del 2>/dev/null
    done
    remove_awdl || { log "could not clear a stale awdl0 interface"; return 10; }

    if loaded wonder; then
        log "retaining the existing Wonder master and cfg80211 registration"
    fi
    # Keep the WLAN provider component registered while retries cycle the
    # Wonder master. Recreating the shim can leave the master without ops.
    loaded mtk_wonder_dev || load_shim || return $?

    # The project Wonder module accepts the identity at load time.
    plc110_mac=
    if [ "${PLC110_SESSION:-0}" = 1 ] && [ "$(getprop ro.product.model)" = PLC110 ]; then
        case "${PLC110_AWDL_ADDRESS:-}" in
            [0-9a-f][26ae]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;;
            *) log "invalid PLC110 AWDL address"; return 11 ;;
        esac
        plc110_mac=$PLC110_AWDL_ADDRESS
        if loaded wonder && [ "$(cat /sys/module/wonder/parameters/plc110_awdl_mac 2>/dev/null)" != "$plc110_mac" ]; then
            # Only the project module is removed, after its interfaces were closed.
            rmmod wonder 2>>"$LOG" || { log "could not unload project Wonder module"; return 11; }
        fi
    fi

    if ! loaded wonder; then
        # @brief Leave global cache and memory policy unchanged for PLC110.
        [ "${PLC110_SESSION:-0}" = 1 ] || prepare_memory
        if [ -n "$plc110_mac" ]; then
            insmod "$KO/wonder.ko" "plc110_awdl_mac=$plc110_mac" 2>>"$LOG"
        else
            insmod "$KO/wonder.ko" 2>>"$LOG"
        fi
        [ "$?" = 0 ] || {
            log "wonder load failed"
            echo "wonder failed"
            return 5
        }
        log "wonder up"
        # Let the component master attach to the persistent WLAN provider.
        sleep 2
    fi

    if [ ! -e /sys/class/ieee80211/wonder ]; then
        log "wonder module loaded without its PHY"
        return 12
    fi

    if [ ! -e /sys/class/net/wonder0 ]; then
        iw phy wonder interface add wonder0 type monitor 2>>"$LOG" || {
            log "wonder0 add failed"
            echo "wonder0 add failed"
            return 6
        }
    fi

    # wondertap_init() requires the cache to contain all mandatory values
    # before mac80211 opens wonder0. Set them while the interface is down.
    case "$CHAN" in
        ""|*[!0-9]*) log "invalid Wonder channel $CHAN"; echo "invalid channel"; return 6 ;;
    esac
    if [ "$CHAN" -ge 1 ] && [ "$CHAN" -le 14 ]; then
        freq=$((2407 + CHAN * 5)); bw=0
    elif [ "$CHAN" -ge 32 ] && [ "$CHAN" -le 177 ]; then
        freq=$((5000 + CHAN * 5)); bw=0
    else
        log "unsupported Wonder channel $CHAN"; echo "unsupported channel $CHAN"; return 6
    fi
    "$MODDIR/bin/speed-vcmd" wonder0 1 "$freq" "$bw" 2>>"$LOG" || {
        log "WonderTap frequency cache failed"; echo "frequency setup failed"; return 6;
    }
    "$MODDIR/bin/speed-vcmd" wonder0 3 1 0 7 1 2>>"$LOG" || {
        log "WonderTap rate cache failed"; echo "rate setup failed"; return 6;
    }
    bssid_helper="$MODDIR/bin/speed-vcmd"
    [ "$(getprop ro.product.model)" != PLC110 ] || bssid_helper="$MODDIR/bin/plc110-speed-vcmd"
    "$bssid_helper" wonder0 2 2>>"$LOG" || {
        log "WonderTap BSSID cache failed"; echo "BSSID setup failed"; return 6;
    }
    "$MODDIR/bin/speed-vcmd" wonder0 4 2>>"$LOG" || {
        log "WonderTap regulatory cache failed"; echo "regulatory setup failed"; return 6;
    }
    ip link set wonder0 up 2>>"$LOG" || {
        log "wonder0 up failed"
        echo "wonder0 up failed"
        return 7
    }
    iw dev wonder0 set channel "$CHAN" 2>>"$LOG"

    # Owly Native creates awdl0 as a TAP carrying the AWDL IP network.
    # The Wonder monitor is the packet-socket radio interface; keep awdl0 free
    # for the daemon's /dev/net/tun attachment.

    if ! etc_is_intact; then
        log "/system/etc changed during load; leaving kernel modules resident"
        echo "/system/etc changed; radio interfaces left down"
        return 1
    fi

    log "radio up on channel $CHAN"

    after=$(rxhandler_stamp)
    if ! dmesg >/dev/null 2>&1; then
        log "dmesg unreadable; cannot verify the RX handler, accepting the bring-up"
    elif [ -z "$after" ] || [ "$after" -le "${rxhandler_before:-0}" ]; then
        log "RX handler not registered by this load (stamp ${rxhandler_before:-none} -> ${after:-none}); the radio would be deaf"
        echo "RX handler not registered"
        return 8
    fi

    if ! wait_for_wondertap; then
        log "wondertap0 is $(cat /sys/class/net/wondertap0/operstate 2>/dev/null) after bring-up; the radio would be deaf"
        echo "wondertap0 is not up"
        return 9
    fi

    actual_address=$(cat /sys/class/net/wondertap0/address 2>/dev/null)
    if [ "${PLC110_SESSION:-0}" = 1 ] && [ "$(getprop ro.product.model)" = PLC110 ] &&
       [ "$actual_address" != "${PLC110_AWDL_ADDRESS:-}" ]; then
        log "WonderTap did not adopt the PLC110 AWDL address"
        echo "AWDL address mismatch"
        return 11
    fi
    log "WonderTap address $actual_address"
    n=0
    for i in wonder0 awdl0; do
        [ -e /sys/class/net/$i ] && n=$((n + 1))
    done
    echo "radio up: $n interfaces on channel $CHAN"
    return 0
}

do_up() {
    preflight || return $?

    attempt=1
    while [ "$attempt" -le 3 ]; do
        rxhandler_before=$(rxhandler_stamp)
        log "bring-up attempt $attempt (rx handler stamp ${rxhandler_before:-none})"

        if try_up; then
            [ "$attempt" -gt 1 ] && log "bring-up succeeded on attempt $attempt"
            return 0
        else
            rc=$?
        fi
        log "attempt $attempt failed (rc=$rc)"
        if [ "${PLC110_SESSION:-0}" = 1 ]; then
            return "$rc"
        fi
        [ "$rc" != 4 ] || return 78
        [ "$rc" != 11 ] || return "$rc"
        attempt=$((attempt + 1))
        [ "$attempt" -le 3 ] && { sleep 3; do_down >/dev/null 2>&1; sleep 2; }
    done

    echo "bring-up failed after 3 attempts"
    return 1
}

do_down() {
    [ "${PLC110_SESSION:-0}" = 1 ] || pkill -x owly 2>/dev/null
    sleep 1
    for i in wonder0; do
        [ -e /sys/class/net/$i ] && ip link set "$i" down 2>/dev/null
        [ -e /sys/class/net/$i ] && iw dev "$i" del 2>/dev/null
    done
    remove_awdl || { log "could not clear awdl0 during stack stop"; return 10; }
    log "interfaces down; Wonder master and WLAN provider retained"
    echo "STACK_DOWN"
    return 0
}

case "${1:-status}" in
    up)   do_up; exit $? ;;
    down) do_down; exit $? ;;
    status)
        echo "model=$(getprop ro.product.model) kernel=$(uname -r) channel=$CHAN"
        for m in "$VENDOR" mac80211 cfg80211 wonder mtk_wonder_dev; do
            loaded "$m" && echo "$m=loaded" || echo "$m=absent"
        done
        for i in wonder0 awdl0 wondertap0; do
            [ -e /sys/class/net/$i ] && echo "net/$i=present" || echo "net/$i=absent"
        done
        echo "channel=$(iw dev wonder0 info 2>/dev/null | grep -o 'channel [0-9]*' | head -1)"
        ;;
    *) echo 'Usage: stack.sh up|down|status'; exit 2 ;;
esac

