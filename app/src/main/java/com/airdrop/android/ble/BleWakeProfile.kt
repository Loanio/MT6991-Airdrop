package com.airdrop.android.ble

/** Advertising power and rotation policy for the current AirDrop phase. */
internal enum class BleWakeProfile {
    IDLE,
    DISCOVERY,
    TRANSFER,
}

/** Selects a profile from the active reasons for advertising.
 *
 * @param holds Active advertising reasons.
 * @return The profile to apply while these reasons remain active.
 */
internal fun bleWakeProfile(holds: Set<String>): BleWakeProfile = when {
    holds.any { it.startsWith("send:") || it.startsWith("transfer:") } -> BleWakeProfile.TRANSFER
    holds.any { it != "receiver-active" } -> BleWakeProfile.DISCOVERY
    else -> BleWakeProfile.IDLE
}

/** Rotates to the legacy advertisement only during discovery with no visible receiver.
 *
 * @param profile The current advertising profile.
 * @param peerAvailable Whether a receiver has been discovered.
 * @return Whether a delayed legacy fallback can be scheduled.
 */
internal fun shouldRotateBleWake(profile: BleWakeProfile?, peerAvailable: Boolean): Boolean =
    profile == BleWakeProfile.DISCOVERY && !peerAvailable
