package com.airdrop.android.ble

import org.junit.Assert.assertEquals
import org.junit.Test

class BleWakeProfileTest {
    /** In-place updates alternate versions without restarting the advertising set. */
    @Test fun selectsRefreshDelaysForEachAdvertisingApi() {
        assertEquals(1_500L, bleWakeRefreshDelay(false, true))
        assertEquals(1_500L, bleWakeRefreshDelay(true, true))
        assertEquals(75_000L, bleWakeRefreshDelay(false, false))
        assertEquals(3_000L, bleWakeRefreshDelay(true, false))
    }

    @Test fun rotatesOnlyWhileSearchingWithoutAReceiver() {
        assertEquals(true, shouldRotateBleWake(BleWakeProfile.DISCOVERY, false))
        assertEquals(false, shouldRotateBleWake(BleWakeProfile.DISCOVERY, true))
        assertEquals(false, shouldRotateBleWake(BleWakeProfile.TRANSFER, false))
        assertEquals(false, shouldRotateBleWake(BleWakeProfile.IDLE, false))
        assertEquals(false, shouldRotateBleWake(null, false))
    }

    @Test fun selectsProfilesForActivePhases() {
        assertEquals(BleWakeProfile.IDLE, bleWakeProfile(emptySet()))
        assertEquals(BleWakeProfile.IDLE, bleWakeProfile(setOf("receiver-active")))
        assertEquals(BleWakeProfile.DISCOVERY, bleWakeProfile(setOf("receiver-active", "share-sheet")))
        assertEquals(BleWakeProfile.DISCOVERY, bleWakeProfile(setOf("wake")))
        assertEquals(BleWakeProfile.TRANSFER, bleWakeProfile(setOf("share-sheet", "send:peer")))
        assertEquals(BleWakeProfile.TRANSFER, bleWakeProfile(setOf("receiver-active", "transfer:42")))
    }
}
