package com.airdrop.android.ble

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BleWakeScannerTest {
    @Test fun recognizesSupportedAirDropAdvertisements() {
        fun payload(version: Byte) = ByteArray(20).apply {
            this[0] = 0x05
            this[1] = 0x12
            this[10] = version
        }
        assertTrue(isAirDropWake(payload(0x01)))
        assertTrue(isAirDropWake(payload(0x03)))
        assertFalse(isAirDropWake(null))
        assertFalse(isAirDropWake(payload(0x03).copyOf(19)))
        assertFalse(isAirDropWake(payload(0x02)))
        assertFalse(isAirDropWake(payload(0x03).apply { this[0] = 0 }))
        assertFalse(isAirDropWake(payload(0x03).apply { this[1] = 0 }))
    }
}
