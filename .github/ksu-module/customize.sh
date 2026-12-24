#!/system/bin/sh

STAGE=/metadata/airdrop/ksu-wondertap-v174
PREVIOUS=/metadata/airdrop/ksu-wondertap-v173
UPDATE_ROOT=/data/adb/modules_update

# @brief Reject an unexpected staging path before cleaning project-owned files.
[ "$MODPATH" = "$UPDATE_ROOT/mt6991_z_airdrop_wondertap" ] || abort "Unexpected KSU staging path"

# @brief Remove only this failed installation and its empty update directory.
# @param message Reason for aborting the installation.
plc110_abort() {
    rm -rf "$MODPATH"
    rmdir "$UPDATE_ROOT" 2>/dev/null || :
    abort "$1"
}

# @brief Use the KSU Next hot-install API to avoid triggering the rescue reboot.
# @return Abort when KSU cannot hot-install or another module has a pending update.
[ "${KSU_HAS_HOT_INSTALL:-}" = true ] || plc110_abort "KSU Next hot install is required for this device"
for entry in "$UPDATE_ROOT"/* "$UPDATE_ROOT"/.[!.]* "$UPDATE_ROOT"/..?*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    [ "$entry" = "$MODPATH" ] || plc110_abort "Another KSU module has a pending update"
done
set_perm "$MODPATH/plc110-ksu-hot-cleanup.sh" 0 0 0755 || plc110_abort "Could not set hot-install cleanup permissions"

# Remove only the superseded project-owned provider stage. KernelSU runs this
# installer in the namespace permitted to modify metadata_file entries.
OBSOLETE_STAGES="/metadata/airdrop/ksu-wondertap-v165 /metadata/airdrop/ksu-wondertap-v170 /metadata/airdrop/ksu-wondertap-v171 /metadata/airdrop/ksu-wondertap-v172"
for OBSOLETE_STAGE in $OBSOLETE_STAGES; do
    if [ -e "$OBSOLETE_STAGE" ]; then
        [ -d "$OBSOLETE_STAGE" ] || plc110_abort "Unexpected obsolete provider stage"
        for payload in cfg80211.ko.gz mac80211.ko.gz wlan_drv_gen4m_6991_6653.ko.gz; do
            [ -f "$OBSOLETE_STAGE/$payload" ] ||
                plc110_abort "Missing obsolete provider payload: $payload"
            rm -f "$OBSOLETE_STAGE/$payload" ||
                plc110_abort "Could not remove obsolete provider payload: $payload"
        done
        rmdir "$OBSOLETE_STAGE" ||
            plc110_abort "Could not remove obsolete provider stage"
    fi
done
set_perm "$MODPATH/preinit/bin/bind-gzip" 0 0 0755 || plc110_abort "Could not make the preinit helper executable"
set_perm "$MODPATH/preinit/bin/bind-group" 0 0 0755 || plc110_abort "Could not make the group helper executable"
for script in post-fs-data.sh service.sh; do
    [ -f "$MODPATH/$script" ] || continue
    set_perm "$MODPATH/$script" 0 0 0755 || plc110_abort "Could not make $script executable"
done

PAYLOADS="cfg80211.ko.gz mac80211.ko.gz wlan_drv_gen4m_6991_6653.ko.gz"
for payload in $PAYLOADS; do
    [ -s "$MODPATH/payload/$payload" ] || plc110_abort "Missing compressed WLAN provider: $payload"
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

stage_provider || plc110_abort "Could not safely stage the WLAN provider"

# @brief Re-arm an identical provider only during an explicit, healthy reinstall.
# @return Abort the installation when the previous boot cannot be safely re-armed.
PENDING_STAGE=$STAGE
if [ -f "$PREVIOUS/boot-pending" ]; then
    PENDING_STAGE=$PREVIOUS
fi
if [ -f "$PENDING_STAGE/boot-pending" ]; then
    rearm_ready() {
        [ -r "$MODPATH/plc110-boot-health.sh" ] || return 1
        . "$MODPATH/plc110-boot-health.sh"
        [ "$(getprop sys.boot_completed 2>/dev/null)" = 1 ] &&
            [ -n "$(getprop gsm.version.baseband 2>/dev/null)" ] &&
            plc110_wlan_ready /sys/class/net/wlan0 &&
            [ -r /proc/kallsyms ] &&
            [ -r "$MODPATH/plc110-boot-health.sh" ] || return 1
        # @brief Keep the pending marker while the project provider is active.
        if grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
            return 1
        else
            [ "$?" = 1 ] || return 1
        fi
        plc110_cellular_ready
    }
    rearm_ready || plc110_abort "Previous WLAN boot is unconfirmed; complete a healthy stock boot before reinstalling"
    rm -f "$PENDING_STAGE/boot-pending" || plc110_abort "Could not re-arm the verified WLAN provider"
    echo "Verified stock fallback re-armed for the next boot"
fi

# @brief Ask KSU Next to swap this module into place and clean its empty update directory.
MODULE_HOT_INSTALL_REQUEST=true
MODULE_HOT_RUN_SCRIPT=plc110-ksu-hot-cleanup.sh
