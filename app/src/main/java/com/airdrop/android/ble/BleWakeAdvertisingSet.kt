package com.airdrop.android.ble

import android.annotation.SuppressLint
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertisingSet
import android.bluetooth.le.AdvertisingSetCallback
import android.bluetooth.le.AdvertisingSetParameters
import android.bluetooth.le.BluetoothLeAdvertiser
import android.os.Handler

/**
 * Manages a connectable legacy-PDU advertising set and updates its payload in place.
 * Bluetooth permissions are checked by the caller before starting the session.
 *
 * @param advertiser The active Bluetooth advertiser.
 * @param handler The thread on which operations and callbacks are serialized.
 * @param onStarted Called when the set is advertising.
 * @param onDataUpdated Called after the requested payload is active.
 * @param onProfileUpdated Called after advertising resumes with the new profile.
 * @param onFailure Called when the caller should use the legacy advertiser.
 */
@SuppressLint("MissingPermission")
internal class BleWakeAdvertisingSet(
    private val advertiser: BluetoothLeAdvertiser,
    private val handler: Handler,
    private val onStarted: () -> Unit,
    private val onDataUpdated: (Boolean) -> Unit,
    private val onProfileUpdated: (BleWakeProfile) -> Unit,
    private val onFailure: (String) -> Unit,
) {
    private val state = BleWakeAdvertisingState()
    private var active: AdvertisingSet? = null
    private var pendingLegacy = false
    private var pendingProfile = BleWakeProfile.IDLE

    /** Whether a callback is still outstanding. */
    val busy: Boolean get() = state.busy

    private val watchdog = Runnable { fail("Bluetooth advertising operation timed out") }

    private val callback = object : AdvertisingSetCallback() {
        /** Handles the result of starting the advertising set. */
        override fun onAdvertisingSetStarted(advertisingSet: AdvertisingSet?, txPower: Int, status: Int) {
            if (state.operation == BleWakeAdvertisingState.Operation.CLOSED) {
                if (advertisingSet != null) runCatching { advertiser.stopAdvertisingSet(this) }
                return
            }
            if (status != ADVERTISE_SUCCESS || advertisingSet == null) {
                fail("start status=$status")
                return
            }
            if (!state.started()) return
            active = advertisingSet
            handler.removeCallbacks(watchdog)
            onStarted()
        }

        /** Handles an in-place payload update. */
        override fun onAdvertisingDataSet(advertisingSet: AdvertisingSet?, status: Int) {
            if (state.operation != BleWakeAdvertisingState.Operation.DATA) return
            if (status != ADVERTISE_SUCCESS || advertisingSet == null) {
                fail("data update status=$status")
                return
            }
            if (!state.dataUpdated()) return
            handler.removeCallbacks(watchdog)
            onDataUpdated(pendingLegacy)
        }

        /** Handles the disable and enable steps of a profile change. */
        override fun onAdvertisingEnabled(advertisingSet: AdvertisingSet?, enable: Boolean, status: Int) {
            if (state.operation == BleWakeAdvertisingState.Operation.CLOSED) return
            if (status != ADVERTISE_SUCCESS || advertisingSet == null) {
                fail("enable=$enable status=$status")
                return
            }
            if (!enable && state.disabled()) {
                issue { advertisingSet.setAdvertisingParameters(parametersFor(pendingProfile)) }
            } else if (enable && state.enabled()) {
                handler.removeCallbacks(watchdog)
                onProfileUpdated(pendingProfile)
            } else if (!enable && state.operation == BleWakeAdvertisingState.Operation.IDLE) {
                fail("advertising stopped unexpectedly")
            }
        }

        /** Re-enables advertising after the parameters change. */
        override fun onAdvertisingParametersUpdated(advertisingSet: AdvertisingSet?, txPower: Int, status: Int) {
            if (state.operation != BleWakeAdvertisingState.Operation.PARAMETERS) return
            if (status != ADVERTISE_SUCCESS || advertisingSet == null) {
                fail("parameter update status=$status")
                return
            }
            if (state.parametersUpdated()) issue { advertisingSet.enableAdvertising(true, 0, 0) }
        }

        /** Handles an unexpected controller stop. */
        override fun onAdvertisingSetStopped(advertisingSet: AdvertisingSet?) {
            if (state.operation != BleWakeAdvertisingState.Operation.CLOSED) fail("advertising set stopped")
        }
    }

    /**
     * Starts advertising with a legacy-compatible packet format.
     *
     * @param profile The requested advertising power and interval.
     * @param data The initial payload.
     */
    fun start(profile: BleWakeProfile, data: AdvertiseData) {
        if (state.operation != BleWakeAdvertisingState.Operation.STARTING) return
        issue { advertiser.startAdvertisingSet(parametersFor(profile), data, null, null, null, 0, 0, callback, handler) }
    }

    /**
     * Changes the advertised payload while retaining the advertising set.
     *
     * @param legacy Whether the new payload uses the legacy AirDrop version.
     * @param data The new payload.
     */
    fun updateData(legacy: Boolean, data: AdvertiseData) {
        val set = active ?: return
        if (!state.updateData()) return
        pendingLegacy = legacy
        issue { set.setAdvertisingData(data) }
    }

    /**
     * Changes the advertising profile while respecting the controller's disabled-state requirement.
     *
     * @param profile The requested profile.
     */
    fun updateProfile(profile: BleWakeProfile) {
        val set = active ?: return
        if (!state.updateProfile()) return
        pendingProfile = profile
        issue { set.enableAdvertising(false, 0, 0) }
    }

    /** Stops the session and ignores any remaining callbacks. */
    fun close() {
        if (state.operation == BleWakeAdvertisingState.Operation.CLOSED) return
        state.close()
        active = null
        handler.removeCallbacks(watchdog)
        runCatching { advertiser.stopAdvertisingSet(callback) }
    }

    /** Issues an operation with a bounded wait for its callback. */
    private fun issue(operation: () -> Unit) {
        handler.removeCallbacks(watchdog)
        handler.postDelayed(watchdog, 6_000L)
        try {
            operation()
        } catch (error: Exception) {
            fail(error.toString())
        }
    }

    /** Closes the session before notifying its owner. */
    private fun fail(reason: String) {
        if (state.operation == BleWakeAdvertisingState.Operation.CLOSED) return
        close()
        onFailure(reason)
    }

    /** Builds legacy-PDU parameters for the requested profile. */
    private fun parametersFor(profile: BleWakeProfile): AdvertisingSetParameters {
        val (interval, power) = when (profile) {
            BleWakeProfile.DISCOVERY -> AdvertisingSetParameters.INTERVAL_LOW to AdvertisingSetParameters.TX_POWER_HIGH
            BleWakeProfile.TRANSFER -> AdvertisingSetParameters.INTERVAL_HIGH to AdvertisingSetParameters.TX_POWER_ULTRA_LOW
            BleWakeProfile.IDLE -> AdvertisingSetParameters.INTERVAL_MEDIUM to AdvertisingSetParameters.TX_POWER_MEDIUM
        }
        return AdvertisingSetParameters.Builder()
            .setLegacyMode(true)
            .setConnectable(true)
            .setScannable(true)
            .setInterval(interval)
            .setTxPowerLevel(power)
            .build()
    }
}
