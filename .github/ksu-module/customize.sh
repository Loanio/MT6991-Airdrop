#!/system/bin/sh
MODPATH=${MODPATH:-${0%/*}}
if [ -s /metadata/airdrop/ksu-wondertap/preinit-trace.log ]; then cp -f /metadata/airdrop/ksu-wondertap/preinit-trace.log /data/local/tmp/airdrop-preinit-trace-lastboot.log; fi
if [ -s /data/adb/owly/stack/radio.log ]; then cp -f /data/adb/owly/stack/radio.log /data/local/tmp/airdrop-radio-before-update.log; fi
find /vendor_dlkm/lib/modules -maxdepth 4 \( -type f -o -type l \) -print 2>&1 | sort > /data/local/tmp/vendor-dlkm-files.txt
find /vendor/lib/modules -maxdepth 4 \( -type f -o -type l \) -print 2>&1 | sort > /data/local/tmp/vendor-lib-modules-files.txt
STAGE=/metadata/airdrop/ksu-wondertap-v136
if ! awk '$2 == "/vendor_dlkm/lib/modules" { found=1 } END { exit !found }' /proc/mounts; then
    rm -rf "$STAGE" || abort "Could not clear stale WLAN overlay"
fi
AVAIL=$(df -Pk /metadata | awk 'NR == 2 {print $4}')
NEED=$(du -sk "$MODPATH/system/vendor_dlkm/lib/modules" | awk '{print $1}')
[ "$AVAIL" -ge "$((NEED + 1024))" ] || abort "Insufficient metadata space for the versioned early WLAN module set: available=$AVAIL KiB required=$NEED KiB plus 1024 KiB reserve"
set_perm "$MODPATH/preinit/bin/bind-modules" 0 0 0755 || abort "Could not set the preinit helper executable mode"
mkdir -p "$STAGE/lower" "$STAGE/upper" "$STAGE/work" || abort "Could not prepare the WLAN overlay"
for name in cfg80211.ko mac80211.ko wlan_drv_gen4m_6991_6653.ko; do
    cp -f "$MODPATH/system/vendor_dlkm/lib/modules/$name" "$STAGE/upper/$name" || abort "Could not stage $name"
    chown 0:0 "$STAGE/upper/$name" || abort "Could not set owner for $name"
    chmod 0644 "$STAGE/upper/$name" || abort "Could not set mode for $name"
    chcon u:object_r:vendor_file:s0 "$STAGE/upper/$name" || abort "Could not label $name as vendor_file"
done
sync
