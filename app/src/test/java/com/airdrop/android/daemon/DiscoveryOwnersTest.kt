package com.airdrop.android.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Checks discovery ownership during the share sheet and send lifecycle. */
class DiscoveryOwnersTest {
    @Test
    fun sendingKeepsDiscoveryAliveAfterShareSheetCloses() {
        val owners = DiscoveryOwners()
        assertFalse(owners.active)
        owners.acquire("share-sheet")
        assertTrue(owners.scansChannels)
        owners.acquire("send:peer")
        owners.acquire("send:peer")
        assertTrue(owners.release("share-sheet"))
        assertTrue(owners.active)
        assertFalse(owners.scansChannels)
        assertTrue(owners.release("send:peer"))
        assertFalse(owners.active)
        assertFalse(owners.release("send:peer"))
    }

    @Test
    fun clearingReleasesAllOwners() {
        val owners = DiscoveryOwners()
        owners.acquire("share-sheet")
        owners.acquire("send:peer")
        val released = mutableSetOf<String>()
        owners.clear { released.add(it) }
        assertEquals(setOf("share-sheet", "send:peer"), released)
        assertFalse(owners.active)
        assertFalse(owners.scansChannels)
    }
}
