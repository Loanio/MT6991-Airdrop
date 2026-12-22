package com.airdrop.android.ble

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Tests callback ordering for the advertising set. */
class BleWakeAdvertisingStateTest {
    /** Data changes and profile changes are serialized. */
    @Test fun serializesUpdates() {
        val state = BleWakeAdvertisingState()
        assertTrue(state.busy)
        assertFalse(state.updateData())
        assertTrue(state.started())
        assertFalse(state.busy)
        assertTrue(state.updateData())
        assertFalse(state.updateProfile())
        assertFalse(state.enabled())
        assertTrue(state.dataUpdated())
        assertTrue(state.updateProfile())
        assertFalse(state.dataUpdated())
        assertTrue(state.disabled())
        assertTrue(state.parametersUpdated())
        assertTrue(state.enabled())
        assertFalse(state.busy)
    }

    /** Closed sessions reject delayed callbacks and new operations. */
    @Test fun ignoresCallbacksAfterClose() {
        val state = BleWakeAdvertisingState()
        state.close()
        assertEquals(BleWakeAdvertisingState.Operation.CLOSED, state.operation)
        assertFalse(state.started())
        assertFalse(state.updateData())
        assertFalse(state.dataUpdated())
        assertFalse(state.updateProfile())
        assertFalse(state.disabled())
        assertFalse(state.parametersUpdated())
        assertFalse(state.enabled())
    }
}
