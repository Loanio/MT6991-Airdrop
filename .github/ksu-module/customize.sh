#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap-v160
PREVIOUS=/metadata/airdrop/ksu-wondertap-v159
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not make the preinit helper executable"
set_perm "$MODPATH/preinit/bin/bind-group" 0 0 0755 || abort "Could not make the group helper executable"
for script in post-fs-data.sh service.sh; do
    [ -f "$MODPATH/$script" ] || continue
    set_perm "$MODPATH/$script" 0 0 0755 || abort "Could not make $script executable"
done

PAYLOADS="cfg80211.ko.gz mac80211.ko.gz wlan_drv_gen4m_6991_6653.ko.gz"
for payload in $PAYLOADS; do
    [ -s "$MODPATH/payload/$payload" ] || abort "Missing compressed WLAN provider: $payload"
done

# Publish complete stages atomically without changing earlier versions.
stage_provider() (
    mkdir -p "${STAGE%/*}" || exit 1
    WORK="$STAGE.tmp.$$"
    [ ! -e "$WORK" ] || exit 1
    mkdir "$WORK" || exit 1
    trap '[ -z "$WORK" ] || rm -rf "$WORK"' EXIT

    set_perm "$WORK" 0 0 0755 || exit 1
    for payload in $PAYLOADS; do
        # Reuse identical immutable payloads on the small metadata partition.
        linked=0
        if [ -f "$PREVIOUS/$payload" ] && cmp -s "$MODPATH/payload/$payload" "$PREVIOUS/$payload"; then
            if ln "$PREVIOUS/$payload" "$WORK/$payload"; then
                linked=1
            fi
        fi
        if [ "$linked" = 0 ]; then
            cp "$MODPATH/payload/$payload" "$WORK/$payload" || exit 1
            set_perm "$WORK/$payload" 0 0 0644 || exit 1
        fi
        cmp -s "$MODPATH/payload/$payload" "$WORK/$payload" || {
            echo "Incomplete WLAN provider copy: $payload" >&2
            exit 1
        }
    done

    # Reinstallation must never overwrite an existing provider stage.
    if [ -e "$STAGE" ]; then
        [ -d "$STAGE" ] || exit 1
        for payload in $PAYLOADS; do
            cmp -s "$WORK/$payload" "$STAGE/$payload" || {
                echo "WLAN provider stage differs; use a new module version" >&2
                exit 1
            }
        done
    else
        mv "$WORK" "$STAGE" || exit 1
        WORK=
    fi
)

stage_provider || abort "Could not safely stage the WLAN provider"
