package com.airdrop.android.ble

/** Advertising power and rotation policy for the current AirDrop phase. */
internal enum class BleWakeProfile {
    IDLE,
    DISCOVERY,
    TRANSFER,
}

/** Time between version changes while discovering receivers. */
internal const val BLE_WAKE_ROTATION_MS = 1_500L

/**
 * Selects the advertising profile for active reasons.
 *
 * @param holds Active advertising reasons.
 * @return The profile to apply while these reasons remain active.
 */
internal fun bleWakeProfile(holds: Set<String>): BleWakeProfile = when {
    holds.any { it.startsWith("send:") || it.startsWith("transfer:") } -> BleWakeProfile.TRANSFER
    holds.any { it != "receiver-active" } -> BleWakeProfile.DISCOVERY
    else -> BleWakeProfile.IDLE
}

/**
 * Keeps version alternation active during discovery and quiet during transfers.
 *
 * @param profile The current advertising profile.
 * @return Whether the version should be alternated.
 */
internal fun shouldRotateBleWake(profile: BleWakeProfile?): Boolean =
    profile == BleWakeProfile.DISCOVERY

/**
 * Creates the Apple manufacturer data for an AirDrop wake advertisement.
 *
 * @param tag Three session bytes for version 3, or null for version 1.
 * @return The 20-byte manufacturer payload.
 */
internal fun bleWakePayload(tag: ByteArray?): ByteArray {
    require(tag == null || tag.size == 3)
    val data = ByteArray(20)
    data[0] = 0x05
    data[1] = 0x12
    if (tag == null) {
        data[10] = 0x01
    } else {
        data[2] = 0x40
        tag.copyInto(data, destinationOffset = 3)
        data[10] = 0x03
    }
    return data
}
