package com.airdrop.android.ble

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.BluetoothLeAdvertiser
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import java.util.concurrent.TimeUnit
import kotlin.random.Random

object BleWakeAdvertiser {
    private const val TAG = "AirDrop"

    private const val MARK = "ble-wake"

    private const val APPLE_COMPANY_ID = 0x004C

    private const val AIRDROP_TLV = 0x05
    private const val AIRDROP_TLV_LEN = 0x12
    private const val AIRDROP_TLV_FLAGS = 0x40
    private const val AIRDROP_VERSION_3 = 0x03
    private const val AIRDROP_VERSION_LEGACY = 0x01

    private const val MAX_HOLD_MS = 10 * 60_000L

    private const val SWEEP_MS = 5_000L

    private const val SWITCH_RETRY_MS = 200L

    private const val MAX_SWITCH_RETRIES = 5

    private const val MAX_RETRIES = 3
    private const val RETRY_MS = 2_000L

    private const val START_ANSWER_MS = 6_000L

    private const val SLOW_RETRY_MS = 8_000L

    private var app: Context? = null
    private var adapterReceiver: BroadcastReceiver? = null
    private var thread: HandlerThread? = null
    private var handler: Handler? = null
    private var advertiser: BluetoothLeAdvertiser? = null
    private var callback: AdvertiseCallback? = null
    private var advertisingSetSession: BleWakeAdvertisingSet? = null
    private var advertisingSetUnavailable = false
    @Volatile private var running = false
    private var startedAt = 0L
    private var retries = 0
    private var grantTried = false
    private var liveV3Data: AdvertiseData? = null
    private var liveV1Data: AdvertiseData? = null
    private var liveSettings: AdvertiseSettings? = null
    private var profile: BleWakeProfile? = null
    @Volatile private var peerAvailable = false
    private var liveV3Bytes: ByteArray? = null
    private var liveV1Bytes: ByteArray? = null
    private var showingLegacyV1 = false

    private val holdsIn = HashMap<String, Long>()

    private val holds = LinkedHashSet<String>()

    @Synchronized fun attach(ctx: Context) {
        val context = ctx.applicationContext
        app = context
        if (adapterReceiver != null) return

        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                if (intent.action != BluetoothAdapter.ACTION_STATE_CHANGED) return
                val state = intent.getIntExtra(
                    BluetoothAdapter.EXTRA_STATE,
                    BluetoothAdapter.ERROR,
                )
                onThread { handleAdapterState(context.applicationContext, state) }
            }
        }
        adapterReceiver = receiver
        try {
            ContextCompat.registerReceiver(
                context,
                receiver,
                IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED),
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
        } catch (t: Throwable) {
            adapterReceiver = null
            Log.w(TAG, "$MARK could not register Bluetooth state receiver: $t")
        }
    }

    private fun handleAdapterState(ctx: Context, state: Int) {
        when (state) {
            BluetoothAdapter.STATE_TURNING_OFF,
            BluetoothAdapter.STATE_OFF -> {
                if (running || callback != null || advertiser != null || advertisingSetSession != null) {
                    Log.i(TAG, "$MARK Bluetooth adapter stopped; preserving ${holds.size} hold(s) for resume")
                }
                running = false
                starting = false
                startedAt = 0L
                retries = 0
                callback = null
                advertiser = null
                val session = advertisingSetSession
                advertisingSetSession = null
                session?.close()
                advertisingSetUnavailable = false
                showingLegacyV1 = false
                handler?.removeCallbacks(sweep)
                cancelRefresh()
                liveV3Data = null
                liveV1Data = null
                liveSettings = null
                liveV3Bytes = null
                liveV1Bytes = null
            }
            BluetoothAdapter.STATE_ON -> {
                if (holds.isNotEmpty() && !running) {
                    begin(ctx, holds.first(), "Bluetooth adapter restored")
                }
            }
        }
    }

    fun payload(): ByteArray {
        val p = ByteArray(20)
        p[0] = AIRDROP_TLV.toByte()
        p[1] = AIRDROP_TLV_LEN.toByte()
        p[2] = AIRDROP_TLV_FLAGS.toByte()
        Random.nextBytes(p, 3, 6)
        p[10] = AIRDROP_VERSION_3.toByte()
        return p
    }

    private fun legacyPayload(): ByteArray {
        val p = ByteArray(20)
        p[0] = AIRDROP_TLV.toByte()
        p[1] = AIRDROP_TLV_LEN.toByte()
        p[10] = AIRDROP_VERSION_LEGACY.toByte()
        return p
    }

    fun hex(b: ByteArray): String = b.joinToString(" ") { "%02x".format(it) }

    fun start(reason: String, holdMs: Long = 0) {
        val ctx = app
        if (ctx == null) {
            Log.w(TAG, "$MARK start($reason) ignored: no context (attach() not called)")
            return
        }
        onThread {
            holds.add(reason)
            if (holdMs > 0) holdsIn[reason] = SystemClock.elapsedRealtime() + holdMs
            if (running) {
                Log.i(TAG, "$MARK hold+ $reason (holds=${holds.size}) already advertising for ${(SystemClock.elapsedRealtime() - startedAt) / 1000}s")
                reconcileProfile()
                armSweep()
                return@onThread
            }
            begin(ctx, reason, "first hold")
        }
    }

    fun stop(reason: String) {
        onThread {
            if (!holds.remove(reason)) return@onThread
            holdsIn.remove(reason)
            Log.i(TAG, "$MARK hold- $reason (holds=${holds.size})")
            if (holds.isEmpty()) end("last hold released") else reconcileProfile()
        }
    }

    fun stopAll(reason: String) {
        onThread {
            if (holds.isEmpty() && !running) return@onThread
            Log.i(TAG, "$MARK stop-all $reason (holds=${holds.toList()})")
            holds.clear(); holdsIn.clear()
            end(reason)
        }
    }

    val isAdvertising: Boolean get() = running

    private var starting = false

    private var startIssuedAt = 0L

    private fun begin(ctx: Context, reason: String, why: String) {
        if (callback != null && !running && SystemClock.elapsedRealtime() - startIssuedAt > START_ANSWER_MS) {
            Log.w(TAG, "$MARK previous start was never answered; abandoning it")
            val adv = advertiser; val cb = callback
            callback = null; advertiser = null
            stopAdvertisement(adv, cb)
        }
        if (starting || callback != null || advertisingSetSession != null) {
            Log.i(TAG, "$MARK begin($reason) skipped: a start is already in flight")
            return
        }
        starting = true
        try {
            beginInner(ctx, reason, why)
        } finally {
            starting = false
        }
    }

    private fun beginInner(ctx: Context, reason: String, why: String) {
        if (!permissions(ctx)) {
            Log.w(TAG, "$MARK cannot advertise ($why for $reason): BLUETOOTH_ADVERTISE/BLUETOOTH_CONNECT not granted")
            holds.clear(); holdsIn.clear()
            scheduleIdle()
            return
        }

        val manager = ctx.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        val adapter: BluetoothAdapter? = manager?.adapter
        if (adapter == null) {
            Log.w(TAG, "$MARK cannot advertise ($why for $reason): no BluetoothAdapter on SDK ${Build.VERSION.SDK_INT}")
            fail(adapterOff = true)
            return
        }
        if (!adapter.isEnabled) {
            Log.w(TAG, "$MARK cannot advertise ($why for $reason): adapter ${adapter.state} is not on")
            fail(adapterOff = true)
            return
        }
        val adv = adapter.bluetoothLeAdvertiser
        if (adv == null) {
            Log.w(TAG, "$MARK cannot advertise ($why for $reason): BluetoothAdapter.bluetoothLeAdvertiser is null (adapter ${adapter.state})")
            fail(adapterOff = false)
            return
        }

        val bytesV3 = payload()
        val bytesV1 = legacyPayload()
        val dataV3 = advertiseData(bytesV3)
        val dataV1 = advertiseData(bytesV1)
        val selected = bleWakeProfile(holds)
        profile = selected
        val settings = settingsFor(selected)

        liveV3Bytes = bytesV3
        liveV1Bytes = bytesV1
        liveV3Data = dataV3
        liveV1Data = dataV1
        liveSettings = settings
        showingLegacyV1 = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !advertisingSetUnavailable) {
            startAdvertisingSet(adv, selected, dataV3)
        } else {
            startWithData(adv, settings, dataV3, bytesV3, reason, why, refresh = false, switchRetries = 0)
        }
    }

    /**
     * Starts an advertising set and falls back to the legacy API if the controller rejects it.
     *
     * @param adv The current Bluetooth advertiser.
     * @param selected The initial advertising profile.
     * @param data The initial AirDrop payload.
     */
    private fun startAdvertisingSet(adv: BluetoothLeAdvertiser, selected: BleWakeProfile, data: AdvertiseData) {
        val h = handler ?: return
        lateinit var session: BleWakeAdvertisingSet
        session = BleWakeAdvertisingSet(
            advertiser = adv,
            handler = h,
            onStarted = {
                if (advertisingSetSession === session) {
                    running = true
                    startedAt = SystemClock.elapsedRealtime()
                    retries = 0
                    Log.i(TAG, "$MARK advertising AirDrop wake with in-place payload updates (profile=$selected)")
                    armSweep()
                    reconcileProfile()
                    scheduleRefresh()
                }
            },
            onDataUpdated = { legacy ->
                if (advertisingSetSession === session) {
                    showingLegacyV1 = legacy
                    Log.i(TAG, "$MARK updated AirDrop wake payload in place (version=${if (legacy) 1 else 3})")
                    reconcileProfile()
                    scheduleRefresh()
                }
            },
            onProfileUpdated = { updated ->
                if (advertisingSetSession === session) {
                    profile = updated
                    liveSettings = settingsFor(updated)
                    Log.i(TAG, "$MARK updated advertising profile to $updated")
                    reconcileProfile()
                    scheduleRefresh()
                }
            },
            onFailure = { reason ->
                if (advertisingSetSession === session) {
                    advertisingSetUnavailable = true
                    running = false
                    Log.w(TAG, "$MARK advertising set unavailable ($reason); using legacy advertising")
                    // Allow the controller to release the previous advertising instance.
                    h.postDelayed({
                        if (advertisingSetSession !== session) return@postDelayed
                        advertisingSetSession = null
                        if (holds.isEmpty()) {
                            end("advertising set failed after last hold")
                            return@postDelayed
                        }
                        val settings = liveSettings ?: return@postDelayed
                        val bytes = liveV3Bytes ?: return@postDelayed
                        val initial = liveV3Data ?: return@postDelayed
                        showingLegacyV1 = false
                        startWithData(adv, settings, initial, bytes, holds.first(), "advertising set fallback", refresh = false, switchRetries = 0)
                    }, 400L)
                }
            },
        )
        advertiser = adv
        advertisingSetSession = session
        session.start(selected, data)
    }

    /** Selects the advertising rate and power for the current protocol phase. */
    private fun settingsFor(profile: BleWakeProfile): AdvertiseSettings {
        val (mode, power) = when (profile) {
            BleWakeProfile.DISCOVERY -> AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY to AdvertiseSettings.ADVERTISE_TX_POWER_HIGH
            BleWakeProfile.TRANSFER -> AdvertiseSettings.ADVERTISE_MODE_LOW_POWER to AdvertiseSettings.ADVERTISE_TX_POWER_ULTRA_LOW
            BleWakeProfile.IDLE -> AdvertiseSettings.ADVERTISE_MODE_BALANCED to AdvertiseSettings.ADVERTISE_TX_POWER_MEDIUM
        }
        return AdvertiseSettings.Builder()
            .setAdvertiseMode(mode)
            .setTxPowerLevel(power)
            .setConnectable(true)
            .setTimeout(0)
            .build()
    }

    /** Changes the active advertisement only when the protocol phase changes. */
    private fun reconcileProfile() {
        if (!running || holds.isEmpty()) return
        val wanted = bleWakeProfile(holds)
        if (profile == wanted) return
        val session = advertisingSetSession
        if (session != null) {
            if (!session.busy) {
                cancelRefresh()
                session.updateProfile(wanted)
            }
            return
        }
        val adv = advertiser ?: return
        val data = liveV3Data ?: return
        val bytes = liveV3Bytes ?: return
        val old = callback
        cancelRefresh()
        callback = null
        running = false
        stopAdvertisement(adv, old)
        profile = wanted
        val settings = settingsFor(wanted)
        liveSettings = settings
        showingLegacyV1 = false
        Log.i(TAG, "$MARK switching profile to $wanted")
        startWithData(adv, settings, data, bytes, holds.first(), "profile change", refresh = true, switchRetries = 0)
    }

    private fun advertiseData(bytes: ByteArray): AdvertiseData =
        AdvertiseData.Builder()
            .setIncludeDeviceName(false)
            .setIncludeTxPowerLevel(false)
            .addManufacturerData(APPLE_COMPANY_ID, bytes)
            .build()

    private fun startWithData(
        adv: BluetoothLeAdvertiser,
        settings: AdvertiseSettings,
        data: AdvertiseData,
        bytes: ByteArray,
        reason: String,
        why: String,
        refresh: Boolean,
        switchRetries: Int,
    ) {
        val version = if (bytes.getOrNull(10) == AIRDROP_VERSION_LEGACY.toByte()) 1 else 3
        val cb = object : AdvertiseCallback() {
            override fun onStartSuccess(settingsInEffect: AdvertiseSettings) {
                val self = this
                onThread {
                    if (callback !== self) {
                        Log.i(TAG, "$MARK ignoring stale start success for $reason")
                        stopAdvertisement(adv, self)
                        return@onThread
                    }
                    if (!refresh) startedAt = SystemClock.elapsedRealtime()
                    running = true; retries = 0
                    Log.i(
                        TAG,
                        "$MARK ${if (refresh) "refreshed" else "advertising"} AirDrop wake " +
                            "($why for $reason, version=$version): mode=${settingsInEffect.mode} " +
                            "tx=${settingsInEffect.txPowerLevel} connectable=${settingsInEffect.isConnectable} " +
                            "company=${"0x%04x".format(APPLE_COMPANY_ID)} payload=${hex(bytes)}",
                    )
                    armSweep()
                    reconcileProfile()
                    scheduleRefresh()
                }
            }

            override fun onStartFailure(errorCode: Int) {
                val self = this
                onThread {
                    if (callback !== self) {
                        Log.i(TAG, "$MARK ignoring stale start failure for $reason")
                        return@onThread
                    }
                    when (errorCode) {
                        AdvertiseCallback.ADVERTISE_FAILED_ALREADY_STARTED -> {
                            if (refresh && switchRetries < MAX_SWITCH_RETRIES) {
                                Log.w(
                                    TAG,
                                    "$MARK refresh version=$version answered ALREADY_STARTED; retry " +
                                        "${switchRetries + 1}/$MAX_SWITCH_RETRIES in ${SWITCH_RETRY_MS}ms",
                                )
                                handler?.postDelayed({
                                    if (callback !== self || holds.isEmpty()) return@postDelayed
                                    startWithData(adv, settings, data, bytes, reason, why, refresh = true, switchRetries = switchRetries + 1)
                                }, SWITCH_RETRY_MS)
                            } else if (refresh) {
                                running = false
                                callback = null; advertiser = null
                                Log.w(TAG, "$MARK refresh version=$version failed after ${switchRetries + 1} ALREADY_STARTED answers")
                                fail(adapterOff = false)
                            } else {
                                running = true; startedAt = SystemClock.elapsedRealtime(); retries = 0
                                Log.w(TAG, "$MARK start answered ALREADY_STARTED; advertisement is up, keeping ${holds.size} hold(s)")
                                armSweep()
                                reconcileProfile()
                                scheduleRefresh()
                            }
                        }
                        else -> {
                            running = false
                            if (callback === self) { callback = null; advertiser = null }
                            Log.w(TAG, "$MARK ${if (refresh) "refresh" else "start"} failed: ${failureName(errorCode)} (for $reason)")
                            fail(adapterOff = false)
                        }
                    }
                }
            }
        }
        callback = cb
        advertiser = adv
        startIssuedAt = SystemClock.elapsedRealtime()
        try {
            adv.startAdvertising(settings, data, cb)
        } catch (t: Throwable) {
            if (callback === cb) { callback = null; advertiser = null }
            Log.w(TAG, "$MARK startAdvertising threw for $reason (version=$version): $t")
            if (refresh) running = false
            fail(adapterOff = false)
        }
    }

    /** Keeps the current advertisement stable while a receiver is visible. */
    fun setPeerAvailable(available: Boolean) {
        if (peerAvailable == available) return
        onThread {
            if (peerAvailable == available) return@onThread
            peerAvailable = available
            cancelRefresh()
            if (!available) scheduleRefresh()
        }
    }

    private fun scheduleRefresh() {
        val h = handler ?: return
        h.removeCallbacks(refresh)
        if (running && holds.isNotEmpty() && shouldRotateBleWake(profile, peerAvailable)) {
            h.postDelayed(refresh, bleWakeRefreshDelay(showingLegacyV1, advertisingSetSession != null))
        }
    }

    private fun cancelRefresh() {
        handler?.removeCallbacks(refresh)
    }

    private val refresh = Runnable {
        if (!running || holds.isEmpty() || !shouldRotateBleWake(profile, peerAvailable)) {
            if (holds.isEmpty()) end("no holds left")
            return@Runnable
        }
        val session = advertisingSetSession
        if (session != null) {
            val legacy = !showingLegacyV1
            val data = if (legacy) liveV1Data else liveV3Data
            if (data != null && !session.busy) session.updateData(legacy, data)
            return@Runnable
        }
        val adv = advertiser
        val settings = liveSettings
        val v3Data = liveV3Data
        val v1Data = liveV1Data
        val v3Bytes = liveV3Bytes
        val v1Bytes = liveV1Bytes
        val oldCb = callback
        if (adv == null || settings == null || v3Data == null || v1Data == null || v3Bytes == null || v1Bytes == null) {
            Log.w(TAG, "$MARK refresh state missing; restarting advertisement")
            callback = null; advertiser = null; running = false
            stopAdvertisement(adv, oldCb)
            fail(adapterOff = false)
            return@Runnable
        }
        callback = null
        running = false
        stopAdvertisement(adv, oldCb)
        showingLegacyV1 = !showingLegacyV1
        val nextData = if (showingLegacyV1) v1Data else v3Data
        val nextBytes = if (showingLegacyV1) v1Bytes else v3Bytes
        val version = if (showingLegacyV1) 1 else 3
        Log.i(TAG, "$MARK refresh tick: switching to version=$version (holds=${holds.size})")
        startWithData(adv, settings, nextData, nextBytes, holds.first(), "scheduled refresh", refresh = true, switchRetries = 0)
    }

    private fun fail(adapterOff: Boolean) {
        cancelRefresh()
        liveV3Data = null
        liveV1Data = null
        liveSettings = null
        liveV3Bytes = null
        liveV1Bytes = null
        showingLegacyV1 = false
        if (holds.isEmpty()) { scheduleIdle(); return }
        if (callback != null && !running) {
            val adv = advertiser; val cb = callback
            callback = null; advertiser = null
            stopAdvertisement(adv, cb)
        }
        val wait = if (retries >= MAX_RETRIES) SLOW_RETRY_MS else RETRY_MS * (retries + 1)
        if (retries < MAX_RETRIES) retries++
        Log.i(TAG, "$MARK retrying in ${wait}ms (attempt $retries/$MAX_RETRIES, adapterOff=$adapterOff)")
        handler?.postDelayed({
            if (holds.isEmpty() || running) return@postDelayed
            val ctx = app ?: return@postDelayed
            begin(ctx, holds.first(), "retry $retries")
        }, wait)
    }

    private fun end(why: String) {
        cancelRefresh()
        val held = holds.isEmpty()
        val adv = advertiser
        val cb = callback
        advertiser = null; callback = null
        val session = advertisingSetSession
        advertisingSetSession = null
        session?.close()
        if (running || adv != null) {
            val secs = if (startedAt > 0) (SystemClock.elapsedRealtime() - startedAt) / 1000 else 0
            Log.i(TAG, "$MARK advertising stopped after ${secs}s ($why, holdsEmpty=$held)")
        }
        running = false; startedAt = 0L; retries = 0
        profile = null
        peerAvailable = false
        liveV3Data = null
        liveV1Data = null
        liveSettings = null
        liveV3Bytes = null
        liveV1Bytes = null
        showingLegacyV1 = false
        stopAdvertisement(adv, cb)
        scheduleIdle()
    }

    private fun stopAdvertisement(adv: BluetoothLeAdvertiser?, cb: AdvertiseCallback?) {
        if (adv != null && cb != null && app?.let { granted(it, Manifest.permission.BLUETOOTH_ADVERTISE) } == true) {
            try {
                adv.stopAdvertising(cb)
            } catch (e: SecurityException) {
                Log.w(TAG, "$MARK Bluetooth permission was revoked while stopping: $e")
            } catch (t: Throwable) {
                Log.w(TAG, "$MARK stopAdvertising threw: $t")
            }
        }
    }

    private fun failureName(code: Int): String = when (code) {
        AdvertiseCallback.ADVERTISE_FAILED_DATA_TOO_LARGE -> "ADVERTISE_FAILED_DATA_TOO_LARGE"
        AdvertiseCallback.ADVERTISE_FAILED_TOO_MANY_ADVERTISERS -> "ADVERTISE_FAILED_TOO_MANY_ADVERTISERS"
        AdvertiseCallback.ADVERTISE_FAILED_ALREADY_STARTED -> "ADVERTISE_FAILED_ALREADY_STARTED"
        AdvertiseCallback.ADVERTISE_FAILED_INTERNAL_ERROR -> "ADVERTISE_FAILED_INTERNAL_ERROR"
        AdvertiseCallback.ADVERTISE_FAILED_FEATURE_UNSUPPORTED -> "ADVERTISE_FAILED_FEATURE_UNSUPPORTED"
        else -> "unknown error code $code"
    }

    /** Grant our own BLE permissions up front (root, falling back to the runtime dialog in MainActivity). */
    fun ensurePermissions(ctx: Context): Boolean = permissions(ctx)

    /** Grants the app's BLE scan permission for PLC110 wake detection. */
    fun ensureScanPermission(ctx: Context): Boolean {
        if (granted(ctx, Manifest.permission.BLUETOOTH_SCAN)) return true
        val out = su("pm grant ${ctx.packageName} ${Manifest.permission.BLUETOOTH_SCAN}", 25)
        val ok = granted(ctx, Manifest.permission.BLUETOOTH_SCAN)
        Log.i(TAG, "$MARK scan permission granted=$ok: $out")
        return ok
    }

    private fun permissions(ctx: Context): Boolean {
        if (granted(ctx, Manifest.permission.BLUETOOTH_ADVERTISE) && granted(ctx, Manifest.permission.BLUETOOTH_CONNECT)) return true
        if (!grantTried) {
            grantTried = true
            val pkg = ctx.packageName
            val out = su("pm grant $pkg ${Manifest.permission.BLUETOOTH_ADVERTISE}; pm grant $pkg ${Manifest.permission.BLUETOOTH_CONNECT}; echo done", 25)
            Log.i(TAG, "$MARK granted own BLE permissions via su ($pkg): ${out.replace('\n', ' ')}")
        }
        val ok = granted(ctx, Manifest.permission.BLUETOOTH_ADVERTISE) && granted(ctx, Manifest.permission.BLUETOOTH_CONNECT)
        if (!ok) Log.w(TAG, "$MARK permissions still not granted: advertise=${granted(ctx, Manifest.permission.BLUETOOTH_ADVERTISE)} connect=${granted(ctx, Manifest.permission.BLUETOOTH_CONNECT)}")
        return ok
    }

    private fun su(cmd: String, timeoutSec: Long): String = try {
        val p = ProcessBuilder("/system/bin/su", "-c", cmd).redirectErrorStream(true).start()
        p.outputStream.close()
        val sb = StringBuffer() // appended on the reader thread, read here
        val reader = Thread { runCatching { p.inputStream.bufferedReader().forEachLine { sb.append(it).append('\n') } } }
            .apply { isDaemon = true; start() }
        if (!p.waitFor(timeoutSec, TimeUnit.SECONDS)) p.destroyForcibly() else reader.join(500)
        sb.toString().trim()
    } catch (t: Throwable) {
        "[su failed: $t]"
    }

    private fun granted(ctx: Context, permission: String): Boolean =
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) true
        else ctx.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun onThread(block: () -> Unit) {
        handler().post(Runnable { runCatching(block).onFailure { Log.w(TAG, "$MARK advertising task failed: $it") } })
    }

    private fun handler(): Handler {
        handler?.let { return it }
        val t = HandlerThread("airdrop-ble-wake").apply { isDaemon = true; start() }
        thread = t
        return Handler(t.looper).also { handler = it }
    }

    private fun armSweep() {
        val h = handler ?: return
        h.removeCallbacks(sweep)
        if (running || holds.isNotEmpty()) h.postDelayed(sweep, SWEEP_MS)
    }

    private val sweep = Runnable {
        val now = SystemClock.elapsedRealtime()
        holds.filter { holdsIn[it]?.let { d -> d > 0 && d <= now } == true }.forEach {
            Log.i(TAG, "$MARK hold $it expired")
            holds.remove(it); holdsIn.remove(it)
        }
        val ctx = app
        if (holds.isEmpty()) {
            end("no holds left")
        } else if (ctx == null) {
            scheduleIdle()
        } else if (running) {
            reconcileProfile()
            armSweep()
        } else {
            if (callback != null && now - startIssuedAt > START_ANSWER_MS) {
                Log.w(TAG, "$MARK previous start was never answered; abandoning it")
                val adv = advertiser; val cb = callback
                callback = null; advertiser = null
                stopAdvertisement(adv, cb)
            }
            if (callback == null && advertisingSetSession == null) begin(ctx, holds.first(), "sweep") else armSweep()
        }
    }

    private fun scheduleIdle() {
        cancelRefresh()
        if (holds.isNotEmpty() || running) { armSweep(); return }
        val h = handler ?: return
        h.removeCallbacks(sweep)
        val t = thread
        handler = null; thread = null
        h.postAtFrontOfQueue { runCatching { t?.quitSafely() } }
    }
}
