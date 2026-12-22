#!/system/bin/sh

# @brief Remove the empty KSU staging directory after the official hot install.
# @return One if another update or a filesystem error prevents safe cleanup.
UPDATE_ROOT=/data/adb/modules_update
MODDIR=${0%/*}
if [ -d "$UPDATE_ROOT" ]; then
    rmdir "$UPDATE_ROOT" || {
        echo "KSU update directory is not empty or cannot be removed" >&2
        exit 1
    }
fi
[ ! -e "$UPDATE_ROOT" ] || exit 1
: > "$MODDIR/plc110-hot-install-ready" || exit 1
echo "PLC110 KSU hot install ready"
