#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
mkdir -p "$STAGE" || abort "Could not prepare WonderTap preinit payload"
chmod 0775 "$STAGE" || abort "Could not set WonderTap preinit permissions"
cp "$MODPATH/payload/wlan_drv_gen4m_6991_6653.ko.gz" "$STAGE/wlan_drv_gen4m_6991_6653.ko.gz" || abort "Could not stage WonderTap WLAN payload"
chmod 0644 "$STAGE/wlan_drv_gen4m_6991_6653.ko.gz" || abort "Could not set WLAN payload permissions"
