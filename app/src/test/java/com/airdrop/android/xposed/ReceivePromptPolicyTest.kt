package com.airdrop.android.xposed

import org.junit.Assert.assertEquals
import org.junit.Test

class ReceivePromptPolicyTest {
    @Test fun plc110UsesOwlyConsentSurface() {
        assertEquals(ReceivePromptPolicy.Surface.Owly, ReceivePromptPolicy.choose(plc110 = true))
    }

    @Test fun otherPhonesKeepOshareConsentSurface() {
        assertEquals(ReceivePromptPolicy.Surface.OShare, ReceivePromptPolicy.choose(plc110 = false))
    }
}
