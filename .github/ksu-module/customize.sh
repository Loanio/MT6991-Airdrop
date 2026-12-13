#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
for script in post-fs-data.sh service.sh; do
    [ -f "$MODPATH/$script" ] || continue
    set_perm "$MODPATH/$script" 0 0 0755 || abort "Could not make $script executable"
done

PAYLOADS="cfg80211.ko.gz mac80211.ko.gz wlan_drv_gen4m_6991_6653.ko.gz"
for payload in $PAYLOADS; do
    [ -s "$MODPATH/payload/$payload" ] || abort "Missing compressed WLAN provider: $payload"
done

mkdir -p "$STAGE" || abort "Could not prepare the preinit WLAN provider directory"
set_perm "$STAGE" 0 0 0755 || abort "Could not set preinit WLAN provider directory permissions"
for payload in $PAYLOADS; do
    cp "$MODPATH/payload/$payload" "$STAGE/$payload" || abort "Could not stage WLAN provider: $payload"
    set_perm "$STAGE/$payload" 0 0 0644 || abort "Could not set WLAN provider permissions: $payload"
done
