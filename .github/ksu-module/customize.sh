#!/system/bin/sh
MODPATH=${MODPATH:-${0%/*}}
STAGE=/metadata/airdrop/ksu-wondertap
AVAIL=$(df -Pk /metadata | awk 'NR == 2 {print $4}')
NEED=$(du -sk "$MODPATH/payload" | awk '{print $1}')
[ "$AVAIL" -ge "$((NEED + 8192))" ] || abort "Insufficient metadata space for the early WLAN module set"
set_perm "$MODPATH/preinit/bin/bindmods" 0 0 0755 || abort "Could not set the preinit binder executable mode"
mkdir -p "$STAGE" || abort "Could not prepare the WLAN preinit payload"
for name in cfg80211.ko mac80211.ko wlan_drv_gen4m_6991_6653.ko; do
    cp -f "$MODPATH/payload/$name" "$STAGE/$name" || abort "Could not stage $name"
    chown 0:0 "$STAGE/$name" || abort "Could not set owner for $name"
    chmod 0644 "$STAGE/$name" || abort "Could not set mode for $name"
done
sync
