#!/system/bin/sh
MODDIR=${0%/*}
LOG=/data/local/tmp/airdrop-wondertap-postfs.log
exec >>"$LOG" 2>&1
set -x
SRC="$MODDIR/system/vendor_dlkm/lib/modules"
DST=/vendor_dlkm/lib/modules
RADIO=/data/adb/o13

EXPECTED=$(cat "$MODDIR/kernel.release" 2>/dev/null)
ACTUAL=$(uname -r)
if [ -z "$EXPECTED" ] || [ "$ACTUAL" != "$EXPECTED" ]; then
    echo "kernel mismatch: expected=$EXPECTED actual=$ACTUAL; disabling module"
    touch "$MODDIR/disable"
    exit 1
fi

loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }
mounted() { awk -v p="$1" '$2 == p { found=1 } END { exit !found }' /proc/mounts; }

bind_file() {
    [ -s "$1" ] || return 1
    [ -f "$2" ] || return 0
    mounted "$2" && return 0
    /system/bin/mount -o bind "$1" "$2"
}

unload_module() {
    name=$1
    i=0
    while loaded "$name" && [ "$i" -lt 10 ]; do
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

bind_radio_candidates() {
    bind_file "$MODDIR/kernel/mtk_wonder_dev.ko" "$RADIO/kernel/mtk_wonder_dev.ko" || return 1
    bind_file "$MODDIR/kernel/wonder.ko" "$RADIO/kernel/wonder.ko" || return 1
    bind_file "$MODDIR/radio/owly_coex.ko" "$RADIO/owly_coex.ko" || return 1
    bind_file "$MODDIR/radio/profiles/6/owly_coex.ko" "$RADIO/profiles/6/owly_coex.ko"
}

restore_stock() {
    /system/bin/rmmod wonder 2>/dev/null || true
    /system/bin/rmmod mtk_wonder_dev 2>/dev/null || true
    /system/bin/rmmod wlan_drv_gen4m_6991_6653 2>/dev/null || true
    /system/bin/rmmod mac80211 2>/dev/null || true
    /system/bin/rmmod cfg80211 2>/dev/null || true
    unbind_radio_candidates
    unbind_candidates
    if ! loaded cfg80211; then /system/bin/insmod "$DST/cfg80211.ko"; echo "stock cfg80211 rc=$?"; fi
    if ! loaded mac80211; then /system/bin/insmod "$DST/mac80211.ko"; echo "stock mac80211 rc=$?"; fi
    if ! loaded wlan_drv_gen4m_6991_6653; then /system/bin/insmod "$DST/wlan_drv_gen4m_6991_6653.ko"; echo "stock WLAN rc=$?"; fi
    touch "$MODDIR/disable"
}

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if [ -f "$SRC/$name.ko" ] && [ -f "$DST/$name.ko" ]; then
        /system/bin/mount -o bind "$SRC/$name.ko" "$DST/$name.ko" || {
            echo "bind $name failed; restoring stock modules"
            restore_stock
            exit 1
        }
        echo "bind $name rc=0"
    else
        echo "$name source or target is absent; restoring stock modules"
        restore_stock
        exit 1
    fi
done

bind_radio_candidates || {
    echo "AirDrop module overlay failed; restoring stock modules"
    restore_stock
    exit 1
}

# Replace the first-stage stack before Android starts the Wi-Fi HAL.
for name in wlan_drv_gen4m_6991_6653 mac80211 cfg80211; do
    if loaded "$name"; then
        unload_module "$name" || {
            echo "rmmod $name failed after retries; restoring stock modules"
            restore_stock
            exit 1
        }
    fi
done

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    /system/bin/insmod "$SRC/$name.ko" || {
        echo "candidate $name load failed; restoring stock modules"
        restore_stock
        exit 1
    }
done

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if ! loaded "$name"; then
        echo "candidate $name is absent after load; restoring stock modules"
        restore_stock
        exit 1
    fi
done

echo "candidate WLAN stack loaded before Wi-Fi HAL startup"
