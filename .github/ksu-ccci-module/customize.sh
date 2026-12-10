DEP_SRC=/vendor_dlkm/lib/modules
DEP_DST="$MODPATH/preinit/kmod"

mkdir -p "$DEP_DST" || abort "Could not prepare CCCI preinit modules"
for name in \
    ccci_auxadc \
    ccci_util_lib \
    ccmni \
    rps_perf \
    mtk_pbm \
    mtk_mdpm \
    mtk_dynamic_loading_throttling; do
    if [ ! -s "$DEP_SRC/$name.ko" ]; then
        abort "Missing vendor CCCI dependency: $name.ko"
    fi
    cp "$DEP_SRC/$name.ko" "$DEP_DST/$name.ko" || abort "Could not stage $name.ko"
done

set_perm_recursive "$MODPATH/preinit" 0 0 0755 0644

