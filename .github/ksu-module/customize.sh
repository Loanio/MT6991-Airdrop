#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
rm -f "$STAGE/wlan_drv_gen4m_6991_6653.ko.gz" || abort "Could not clear the previous staged WLAN payload"
rmdir "$STAGE" 2>/dev/null || true

