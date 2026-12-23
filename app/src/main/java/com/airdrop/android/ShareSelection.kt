package com.airdrop.android

/** Ensures one peer is selected for each share intent on the main thread. */
internal class ShareSelection {
    private var selected = false

    /** Runs the send action once and reports whether a selection was made. */
    fun select(send: () -> Unit): Boolean {
        if (selected) return false
        send()
        selected = true
        return true
    }

    /** Allows a new share intent to select a peer. */
    fun reset() {
        selected = false
    }
}
