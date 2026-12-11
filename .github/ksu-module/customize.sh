#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
mkdir -p "$STAGE" || abort "Could not prepare WonderTap preinit payload"
cp "$MODPATH/payload/wlan_drv_gen4m_6991_6653.ko.gz" "$STAGE/wlan_drv_gen4m_6991_6653.ko.gz" || abort "Could not stage WonderTap WLAN payload"
chmod 0644 "$STAGE/wlan_drv_gen4m_6991_6653.ko.gz" || abort "Could not set WLAN payload permissions"
