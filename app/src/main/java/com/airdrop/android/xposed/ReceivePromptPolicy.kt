package com.airdrop.android.xposed

/** Selects who owns the incoming AirDrop consent UI on each platform. */
internal object ReceivePromptPolicy {
    enum class Surface { Owly, OShare }

    /**
     * PLC110 uses Owly's own incoming card and notification; other phones keep the OShare card.
     *
     * @param plc110 Whether the host is the PLC110 target device.
     * @return The consent surface that can answer the protocol request.
     */
    fun choose(plc110: Boolean): Surface = if (plc110) Surface.Owly else Surface.OShare
}
