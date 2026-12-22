#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-ccci-v104
PAYLOAD=ccci_md_all.ko.gz

set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not set CCCI helper permissions"
[ -s "$MODPATH/payload/$PAYLOAD" ] || abort "Missing CCCI payload"

# Publish the compressed module outside the limited KSU preinit directory.
stage_ccci() (
    mkdir -p "${STAGE%/*}" || exit 1
    WORK="$STAGE.tmp.$$"
    [ ! -e "$WORK" ] || exit 1
    mkdir "$WORK" || exit 1
    trap '[ -z "$WORK" ] || rm -rf "$WORK"' EXIT
    set_perm "$WORK" 0 0 0755 || exit 1
    cp "$MODPATH/payload/$PAYLOAD" "$WORK/$PAYLOAD" || exit 1
    set_perm "$WORK/$PAYLOAD" 0 0 0644 || exit 1
    if [ -e "$STAGE" ]; then
        [ -d "$STAGE" ] || exit 1
        cmp -s "$WORK/$PAYLOAD" "$STAGE/$PAYLOAD" || {
            echo "CCCI stage differs; use a new module version" >&2
            exit 1
        }
    else
        mv "$WORK" "$STAGE" || exit 1
        WORK=
    fi
)

stage_ccci || abort "Could not safely stage the CCCI provider"
