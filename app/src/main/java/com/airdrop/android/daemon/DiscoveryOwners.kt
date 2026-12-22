package com.airdrop.android.daemon

/**
 * Tracks the callers that need discovery to remain active.
 *
 * Hub serializes access while changing discovery state.
 */
internal class DiscoveryOwners {
    private val owners = mutableSetOf<String>()

    /** Whether any caller still needs discovery. */
    val active: Boolean get() = owners.isNotEmpty()

    /** Whether the share sheet needs channel scanning. */
    val scansChannels: Boolean get() = "share-sheet" in owners

    /** Retains discovery for [owner]. */
    fun acquire(owner: String) {
        owners.add(owner)
    }

    /** Releases [owner] and returns whether it was retained. */
    fun release(owner: String): Boolean = owners.remove(owner)

    /** Releases every owner and invokes [onRelease] for each one. */
    fun clear(onRelease: (String) -> Unit) {
        owners.forEach(onRelease)
        owners.clear()
    }
}
