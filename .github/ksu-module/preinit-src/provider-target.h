#ifndef PLC110_PROVIDER_TARGET_H
#define PLC110_PROVIDER_TARGET_H

/**
 * @brief Compare two null-terminated provider paths.
 * @param a First path.
 * @param b Second path.
 * @return One when both paths are equal.
 */
static int plc110_target_equal(const char *a, const char *b)
{
    while (*a && *b && *a == *b) {
        ++a;
        ++b;
    }
    return *a == 0 && *b == 0;
}

/**
 * @brief Select the temporary file for an allowed WLAN provider.
 * @param target Vendor module path.
 * @return Temporary file path, or null for an unsupported target.
 */
static const char *plc110_wlan_temp_path(const char *target)
{
    if (plc110_target_equal(target, "/vendor_dlkm/lib/modules/cfg80211.ko"))
        return "/dev/airdrop-wondertap-cfg80211.ko";
    if (plc110_target_equal(target, "/vendor_dlkm/lib/modules/mac80211.ko"))
        return "/dev/airdrop-wondertap-mac80211.ko";
    if (plc110_target_equal(target, "/vendor_dlkm/lib/modules/wlan_drv_gen4m_6991_6653.ko"))
        return "/dev/airdrop-wondertap-wlan.ko";
    return 0;
}

#endif
