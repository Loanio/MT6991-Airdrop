package com.airdrop.android.daemon

/** Tracks terminal receive IDs only within one radio-daemon connection. */
internal class EndedReceiveIds(private val capacity: Int = 64) {
    private val ids = object : LinkedHashMap<Long, Boolean>() {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Long, Boolean>?) = size > capacity
    }

    /** Records a receive that has ended so its duplicate terminal events cannot revive it. */
    @Synchronized
    fun add(id: Long) {
        ids[id] = true
    }

    /** Returns whether this receive ID has ended in the current daemon session. */
    @Synchronized
    fun contains(id: Long): Boolean = ids.containsKey(id)

    /** Clears old IDs after reconnect because the radio daemon can restart its request counter. */
    @Synchronized
    fun resetSession() {
        ids.clear()
    }
}
