#!/system/bin/sh
D=/data/adb/o13
BOOT=/data/adb/service.d/airdrop-radio.sh
STATE=/data/adb/owly/stack
LOG=/data/local/tmp/airdrop-start.log
ZIP=$1
BOOT_SOURCE=$2
COUNTRY=$3
ORIGINAL=$4
LEGACY_OWNED=$5
STAMP=$(date +%s).$$
STAGE=$D.stage.$STAMP
BACKUP=$D.old.$STAMP
BOOT_BACKUP=$D.boot-old.$STAMP
BOOT_NEW=$D.boot-new.$STAMP
CONFIG_BACKUP=$D.config-old.$STAMP
HAD_INSTALL=0
HAD_BOOT=0
SWAPPED=0
BOOT_CHANGED=0
CONFIG_CHANGED=0
COMMITTED=0
STOPPED=0
PLC110=0
[ "$(getprop ro.product.model)" != PLC110 ] || PLC110=1

[ ! -d /data/adb/modules/owly ] && [ ! -d /data/adb/owly/radio ] &&
    [ ! -f /data/adb/service.d/owly-daemon.sh ] || {
    echo 'Conflicting radio installation or boot service; leaving it untouched'; exit 1;
}
if [ -e "$D" ]; then
    [ "$(cat "$D/.airdrop-owned" 2>/dev/null)" = com.owly.android ] ||
        [ "$LEGACY_OWNED" = 1 ] || { echo 'Existing radio is not app-owned'; exit 1; }
fi
case "$COUNTRY" in [A-Z][A-Z]|00) ;; *) exit 1 ;; esac
case "$ORIGINAL" in ''|*[!0-9]*) exit 1 ;; esac

# @brief Check that the bundled Wonder module supports the PLC110 identity.
# @param $1 Path to the bundled module.
# @return Success when the module contains the required parameter.
plc110_wonder_is_compatible() {
    [ -s "$1" ] && grep -a -q 'plc110_awdl_mac' "$1"
}

stop_radio() {
    pids=""
    for proc in /proc/[0-9]*/cmdline; do
        args=$(cat "$proc" 2>/dev/null | tr '\000' ' ')
        case "$args" in
            *"$D/"*) pid=${proc#/proc/}; pid=${pid%/cmdline}; [ "$pid" = "$$" ] || { pids="$pids $pid"; kill "$pid" 2>/dev/null; } ;;
        esac
    done
    for pid in $pids; do
        tries=0
        while kill -0 "$pid" 2>/dev/null; do
            # A watchdog script in the middle of a sleep only acts on TERM when the sleep ends.
            [ "$tries" = 5 ] && kill -9 "$pid" 2>/dev/null
            [ "$tries" -lt 10 ] || { echo "Radio process $pid did not stop"; return 1; }
            sleep 1; tries=$((tries + 1))
        done
    done
    [ ! -f "$D/bin/stack.sh" ] || sh "$D/bin/stack.sh" down || true
}
start_radio() {
    # service.sh otherwise skips stack bring-up after a same-boot reinstall.
    rm -f "$STATE/stack-boot"
    sh "$D/service.sh" >"$LOG" 2>&1 &
}
finish() {
    rc=$?
    trap - EXIT HUP INT TERM
    if [ "$COMMITTED" != 1 ]; then
        if [ "$SWAPPED" = 1 ]; then
            stop_radio || { echo "Cannot stop failed radio; previous installation retained at $BACKUP"; exit 1; }
            mv "$D" "$D.failed.$STAMP" || { echo "Rollback blocked; previous installation remains at $BACKUP"; exit 1; }
        fi
        if [ "$HAD_INSTALL" = 1 ] && [ -d "$BACKUP" ]; then
            mv "$BACKUP" "$D" || { echo "Restore failed; backup retained at $BACKUP"; exit 1; }
        fi
        if [ "$BOOT_CHANGED" = 1 ]; then
            if [ "$HAD_BOOT" = 1 ]; then cp -p "$BOOT_BACKUP" "$BOOT" || exit 1; else rm -f "$BOOT" || exit 1; fi
        fi
        if [ "$CONFIG_CHANGED" = 1 ]; then
            for name in radio.toml drivers.toml; do
                if [ -f "$CONFIG_BACKUP/$name.present" ]; then
                    cp -f "$CONFIG_BACKUP/$name" "/data/etc/$name" || exit 1
                else
                    rm -f "/data/etc/$name" || exit 1
                fi
            done
        fi
        if [ "$STOPPED" = 1 ] && [ -f "$D/service.sh" ]; then start_radio; fi
        echo 'Installation failed; previous installation and boot entry restored where available'
    fi
    rm -rf "$STAGE"
    rm -rf "$CONFIG_BACKUP"
    rm -f "$BOOT_NEW"
    exit "$rc"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM
mkdir "$STAGE" || exit 1
unzip -oq "$ZIP" -d "$STAGE" || exit 1
[ -f "$STAGE/module.prop" ] && [ -f "$STAGE/service.sh" ] && [ -f "$STAGE/bin/stack.sh" ] && [ -f "$STAGE/owly" ] || exit 1
chmod 755 "$STAGE/owly" "$STAGE/service.sh" "$STAGE/bin/"* || exit 1
if [ "$PLC110" = 1 ]; then
    [ -s "$STAGE/bin/plc110-owly" ] && [ -s "$STAGE/bin/plc110-speed-vcmd" ] &&
        [ -f "$STAGE/bin/plc110-service.sh" ] && [ -f "$STAGE/bin/plc110-session.sh" ] &&
        [ -f "$STAGE/bin/plc110-radio-ready.sh" ] || exit 1
    cp -f "$STAGE/bin/plc110-owly" "$STAGE/owly" || exit 1
    chmod 755 "$STAGE/owly" "$STAGE/bin/plc110-owly" "$STAGE/bin/plc110-speed-vcmd" || exit 1
    KSU_MODULE=""
    for candidate in \
        /data/adb/modules/mt6991_z_airdrop_wondertap \
        /data/adb/modules/mt6991_airdrop_wondertap; do
        if [ -s "$candidate/kernel/wonder.ko" ] &&
            [ -s "$candidate/kernel/mtk_wonder_dev.ko" ] &&
            [ -s "$candidate/kernel.release" ]; then
            KSU_MODULE=$candidate
            break
        fi
    done
    [ -n "$KSU_MODULE" ] || { echo "PLC110 WonderTap KSU modules are required"; exit 1; }
    [ "$(cat "$KSU_MODULE/kernel.release")" = "$(uname -r)" ] ||
        { echo "PLC110 WonderTap module kernel release does not match"; exit 1; }
    mkdir -p "$STAGE/kernel" || exit 1
    # Keep the project-built Wonder module from the APK. The KSU module
    # supplies the provider shim and the matching kernel release.
    plc110_wonder_is_compatible "$STAGE/kernel/wonder.ko" ||
        { echo "PLC110 bundled Wonder module lacks the AWDL identity parameter"; exit 1; }
    cp -f "$KSU_MODULE/kernel/mtk_wonder_dev.ko" "$STAGE/kernel/mtk_wonder_dev.ko" || exit 1
    # Check the running provider before stopping or replacing the installation.
    sh "$STAGE/bin/plc110-radio-ready.sh" "$STAGE/kernel/mtk_wonder_dev.ko" "$STAGE/kernel/wonder.ko" || exit 1
    if [ -s "$KSU_MODULE/radio/owly_coex.ko" ]; then
        cp -f "$KSU_MODULE/radio/owly_coex.ko" "$STAGE/owly_coex.ko" || exit 1
        [ ! -d "$STAGE/profiles/6" ] || cp -f "$KSU_MODULE/radio/owly_coex.ko" "$STAGE/profiles/6/owly_coex.ko" || exit 1
    fi
fi
sed -i "s/^country = .*/country = \"$COUNTRY\"/" "$STAGE/etc/radio.toml" || exit 1
printf '%s\n' "$ORIGINAL" > "$STAGE/share-original" || exit 1
printf '%s\n' com.owly.android > "$STAGE/.airdrop-owned" || exit 1
mkdir -p "${LOG%/*}" || exit 1
# @brief PLC110 uses the project KSU startup entry and keeps global configuration intact.
if [ "$PLC110" != 1 ]; then
    mkdir -p "${BOOT%/*}" /data/etc "$CONFIG_BACKUP" || exit 1
    for name in radio.toml drivers.toml; do
        if [ -f "/data/etc/$name" ]; then
            cp -p "/data/etc/$name" "$CONFIG_BACKUP/$name" || exit 1
            : > "$CONFIG_BACKUP/$name.present"
        fi
    done
    if [ -e "$BOOT" ]; then cp -p "$BOOT" "$BOOT_BACKUP" || exit 1; HAD_BOOT=1; fi
    cp "$BOOT_SOURCE" "$BOOT_NEW" && chmod 755 "$BOOT_NEW" || exit 1
fi
STOPPED=1
stop_radio || exit 1
if [ -d "$D" ]; then mv "$D" "$BACKUP" || exit 1; HAD_INSTALL=1; fi
mv "$STAGE" "$D" || exit 1
SWAPPED=1
if [ "$PLC110" != 1 ]; then
    CONFIG_CHANGED=1
    cp -f "$D/etc/radio.toml" /data/etc/radio.toml || exit 1
    cp -f "$D/etc/drivers.toml" /data/etc/drivers.toml || exit 1
    BOOT_CHANGED=1
    mv -f "$BOOT_NEW" "$BOOT" || exit 1
fi
start_radio
# Verify a live daemon and its IPC endpoint, not merely successful extraction. The radio
# interface is not part of the check: with AirDrop off the watchdog leaves it down on purpose,
# and waiting for it then ran into the timeout and rolled a good install back.
i=0
while [ "$i" -lt 45 ]; do
    if pidof owly >/dev/null 2>&1 && grep -q 'owly-android' /proc/net/unix; then
        COMMITTED=1
        echo SKY_OK
        exit 0
    fi
    sleep 1
    i=$((i + 1))
done
echo 'Radio did not become ready; rolling back'
exit 1

