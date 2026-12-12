#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
for payload in cfg80211.ko.gz mac80211.ko.gz wlan_drv_gen4m_6991_6653.ko.gz; do
    rm -f "$STAGE/$payload" || abort "Could not clear a previous staged WLAN provider payload"
done
rmdir "$STAGE" 2>/dev/null || true

