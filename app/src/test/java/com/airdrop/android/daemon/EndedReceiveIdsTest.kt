package com.airdrop.android.daemon

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EndedReceiveIdsTest {
    @Test
    fun terminalIdsSuppressDuplicatesUntilTheRadioSessionReconnects() {
        val ids = EndedReceiveIds()

        assertFalse(ids.contains(1L))
        ids.add(1L)
        assertTrue(ids.contains(1L))

        ids.resetSession()
        assertFalse(ids.contains(1L))
    }

    @Test
    fun terminalIdHistoryRemainsBounded() {
        val ids = EndedReceiveIds(capacity = 2)
        ids.add(1L)
        ids.add(2L)
        ids.add(3L)

        assertFalse(ids.contains(1L))
        assertTrue(ids.contains(2L))
        assertTrue(ids.contains(3L))
    }
}
