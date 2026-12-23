package com.airdrop.android

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareSelectionTest {
    @Test
    fun selectsOnceUntilNewIntent() {
        val selection = ShareSelection()
        var sends = 0
        assertTrue(selection.select { sends++ })
        assertFalse(selection.select { sends++ })
        assertEquals(1, sends)
        selection.reset()
        assertTrue(selection.select { sends++ })
        assertEquals(2, sends)
    }

    @Test
    fun failedSendAllowsAnotherSelection() {
        val selection = ShareSelection()
        try {
            selection.select { throw IllegalStateException("send failed") }
            throw AssertionError("Expected send failure")
        } catch (_: IllegalStateException) {
            assertTrue(selection.select {})
        }
    }
}
