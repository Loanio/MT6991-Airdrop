package com.airdrop.android.ble

/** Advertising power for the current AirDrop session. */
internal enum class BleWakeProfile {
    IDLE,
    DISCOVERY,
}

/**
 * Selects a stable advertising profile for the lifetime of active holds.
 *
 * @param holds Active advertising reasons.
 * @return The profile to apply when starting advertising.
 */
internal fun bleWakeProfile(holds: Set<String>): BleWakeProfile =
    if (holds.isEmpty()) BleWakeProfile.IDLE else BleWakeProfile.DISCOVERY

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
