#!/system/bin/sh

# @brief Load the project WLAN set once after the vendor loader has finished.
LOG=/data/local/tmp/airdrop-wondertap-initrc.log
exec >>"$LOG" 2>&1
set -x

# @brief Check whether a kernel module is already loaded.
# @param name Kernel module name.
# @return Zero when the module is loaded.
loaded() { grep -q "^$1 " /proc/modules 2>/dev/null; }

# @brief Check whether the preinit provider is visible in this mount namespace.
# @param target Vendor module path.
# @return Zero when a bind mount exists at the target.
mounted() { awk -v path="$1" '$2 == path { found=1 } END { exit !found }' /proc/mounts; }

# vendor.all.modules.ready is also set during early-init on this device.
# Wait for the actual vendor loader and its radio prerequisites.
i=0
while [ "$i" -lt 60 ]; do
    if [ "$(getprop init.svc.insmod_sh 2>/dev/null)" = stopped ] &&
        loaded ccci_md_all && loaded rfkill && loaded libarc4 &&
        loaded conninfra && loaded wmt_chrdev_wifi_connac3; then
        break
    fi
    sleep 1
    i=$((i + 1))
done
if [ "$i" -ge 60 ]; then
    echo "Vendor loader or WLAN prerequisites unavailable; leaving modules untouched"
    exit 1
fi

if loaded wlan_drv_gen4m_6991_6653; then
    if grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
        echo "Project WLAN provider already loaded"
        exit 0
    fi
    echo "A different WLAN provider is loaded; leaving it untouched"
    exit 1
fi

for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if ! mounted "/vendor_dlkm/lib/modules/$name.ko"; then
        echo "Project bind is unavailable for $name; leaving modules untouched"
        exit 1
    fi
done

# The stock CCCI provider is sufficient. Never replace or unload it here.
# The vendor modprobe accepts a single module per invocation.
for name in cfg80211 mac80211 wlan_drv_gen4m_6991_6653; do
    if loaded "$name"; then
        continue
    fi
    /vendor/bin/modprobe -v -d /vendor_dlkm/lib/modules "$name"
    status=$?
    echo "Project WLAN modprobe $name status=$status"
    if [ "$status" -ne 0 ] || ! loaded "$name"; then
        echo "WLAN provider failed: $name"
        exit 1
    fi
done
if ! grep -qw dhd_wonder_priv /proc/kallsyms 2>/dev/null; then
    echo "Project WLAN provider did not become ready"
    exit 1
fi
echo "Project WLAN provider is ready"
