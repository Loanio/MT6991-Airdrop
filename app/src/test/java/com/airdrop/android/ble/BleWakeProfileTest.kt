package com.airdrop.android.ble

import org.junit.Assert.assertEquals
import org.junit.Test

class BleWakeProfileTest {
    @Test fun keepsModernAdvertisingActiveBetweenLegacyWindows() {
        assertEquals(75_000L, bleWakeRefreshDelay(false))
        assertEquals(3_000L, bleWakeRefreshDelay(true))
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
