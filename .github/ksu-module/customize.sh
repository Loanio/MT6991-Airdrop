#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
mkdir -p "$STAGE" || abort "Could not prepare WonderTap preinit payload"
chmod 0775 "$STAGE" || abort "Could not set WonderTap preinit permissions"
for module in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    cp "$MODPATH/payload/$module.ko.gz" "$STAGE/$module.ko.gz" || abort "Could not stage $module payload"
    chmod 0644 "$STAGE/$module.ko.gz" || abort "Could not set $module payload permissions"
done
