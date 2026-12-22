#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-ccci-v103
PAYLOAD=ccci_md_all.ko.gz
DEP_SRC=/vendor_dlkm/lib/modules
DEP_DST="$MODPATH/preinit/kmod"

set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || abort "Could not set CCCI helper permissions"
[ -s "$MODPATH/payload/$PAYLOAD" ] || abort "Missing CCCI payload"

# Load vendor dependencies before the CCCI provider during early boot.
mkdir -p "$DEP_DST" || abort "Could not prepare CCCI preinit dependencies"
set_perm "$DEP_DST" 0 0 0755 || abort "Could not set CCCI dependency directory permissions"
for name in ccci_util_lib rps_perf ccmni mtk_dynamic_loading_throttling mtk_mdpm mtk_pbm ccci_auxadc; do
    [ -s "$DEP_SRC/$name.ko" ] || abort "Missing vendor CCCI dependency: $name.ko"
    cp "$DEP_SRC/$name.ko" "$DEP_DST/$name.ko" || abort "Could not stage $name.ko"
    set_perm "$DEP_DST/$name.ko" 0 0 0644 || abort "Could not set permissions for $name.ko"
done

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
