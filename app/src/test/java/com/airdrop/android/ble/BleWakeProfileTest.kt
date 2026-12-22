package com.airdrop.android.ble

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Tests AirDrop wake payloads and advertising phases. */
class BleWakeProfileTest {
    /** Discovery alternates versions while transfer and idle keep a single payload. */
    @Test fun selectsProfilesAndRotation() {
        assertEquals(BleWakeProfile.IDLE, bleWakeProfile(emptySet()))
        assertEquals(BleWakeProfile.IDLE, bleWakeProfile(setOf("receiver-active")))
        assertEquals(BleWakeProfile.DISCOVERY, bleWakeProfile(setOf("receiver-active", "share-sheet")))
        assertEquals(BleWakeProfile.DISCOVERY, bleWakeProfile(setOf("wake")))
        assertEquals(BleWakeProfile.TRANSFER, bleWakeProfile(setOf("share-sheet", "send:peer")))
        assertEquals(BleWakeProfile.TRANSFER, bleWakeProfile(setOf("receiver-active", "transfer:42")))
        assertTrue(shouldRotateBleWake(BleWakeProfile.DISCOVERY))
        assertFalse(shouldRotateBleWake(BleWakeProfile.TRANSFER))
        assertFalse(shouldRotateBleWake(BleWakeProfile.IDLE))
        assertFalse(shouldRotateBleWake(null))
        assertEquals(1_500L, BLE_WAKE_ROTATION_MS)
    }

    /** Version 3 carries the session tag and version 1 leaves reserved bytes clear. */
    @Test fun encodesBothVersions() {
        val v3 = byteArrayOf(5, 18, 64, 1, 2, 3, 0, 0, 0, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        val v1 = byteArrayOf(5, 18, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        assertArrayEquals(v3, bleWakePayload(byteArrayOf(1, 2, 3)))
        assertArrayEquals(v1, bleWakePayload(null))
        assertTrue(runCatching { bleWakePayload(byteArrayOf(1, 2)) }.isFailure)
    }
}
