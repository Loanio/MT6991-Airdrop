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

    private const val MAX_HOLD_MS = 10 * 60_000L

    private const val SWEEP_MS = 5_000L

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
    @Volatile private var running = false
    private var startedAt = 0L
    private var retries = 0
    private var grantTried = false
    private var legacyCallback: AdvertiseCallback? = null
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
                if (running || callback != null || advertiser != null) {
                    Log.i(TAG, "$MARK Bluetooth adapter stopped; preserving ${holds.size} hold(s) for resume")
                }
                running = false
                starting = false
                startedAt = 0L
                retries = 0
                callback = null
                advertiser = null
                legacyCallback = null
                handler?.removeCallbacks(sweep)
            }
            BluetoothAdapter.STATE_ON -> {
                if (holds.isNotEmpty() && !running) {
                    begin(ctx, holds.first(), "Bluetooth adapter restored")
                }
            }
        }
    }

    /** Creates the version 3 AirDrop advertisement with a fresh session tag. */
    fun payload(): ByteArray = bleWakePayload(Random.nextBytes(3))

    /** Creates the version 1 AirDrop advertisement for older receivers. */
    private fun legacyPayload(): ByteArray = bleWakePayload(null)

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
            if (holds.isEmpty()) end("last hold released")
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
        if (starting || callback != null) {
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

        val bytes = payload()
        val settings = settingsFor(bleWakeProfile(holds))
        startWithData(adv, settings, advertiseData(bytes), bytes, reason, why)
    }

    /** Selects the advertising rate and power for the current protocol phase. */
    private fun settingsFor(profile: BleWakeProfile): AdvertiseSettings {
        val (mode, power) = when (profile) {
            BleWakeProfile.DISCOVERY -> AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY to AdvertiseSettings.ADVERTISE_TX_POWER_HIGH
            BleWakeProfile.IDLE -> AdvertiseSettings.ADVERTISE_MODE_BALANCED to AdvertiseSettings.ADVERTISE_TX_POWER_MEDIUM
        }
        return AdvertiseSettings.Builder()
            .setAdvertiseMode(mode)
            .setTxPowerLevel(power)
            .setConnectable(true)
            .setTimeout(0)
            .build()
    }

    private fun advertiseData(bytes: ByteArray): AdvertiseData =
        AdvertiseData.Builder()
            .setIncludeDeviceName(false)
            .setIncludeTxPowerLevel(false)
            .addManufacturerData(APPLE_COMPANY_ID, bytes)
            .build()

    /**
     * Starts the primary advertisement and retains its identity for the active hold.
     *
     * @param adv Android BLE advertiser.
     * @param settings Primary advertising settings.
     * @param data Primary manufacturer data.
     * @param bytes Payload used for logging.
     * @param reason First active hold.
     * @param why Reason for starting.
     */
    private fun startWithData(
        adv: BluetoothLeAdvertiser,
        settings: AdvertiseSettings,
        data: AdvertiseData,
        bytes: ByteArray,
        reason: String,
        why: String,
    ) {
        val cb = object : AdvertiseCallback() {
            override fun onStartSuccess(settingsInEffect: AdvertiseSettings) {
                val self = this
                onThread {
                    if (callback !== self) {
                        stopAdvertisement(adv, self)
                        return@onThread
                    }
                    startedAt = SystemClock.elapsedRealtime()
                    running = true
                    retries = 0
                    Log.i(
                        TAG,
                        "$MARK advertising AirDrop wake ($why for $reason, version=3): " +
                            "mode=${settingsInEffect.mode} tx=${settingsInEffect.txPowerLevel} " +
                            "connectable=${settingsInEffect.isConnectable} payload=${hex(bytes)}",
                    )
                    startLegacy(adv)
                    armSweep()
                }
            }

            override fun onStartFailure(errorCode: Int) {
                val self = this
                onThread {
                    if (callback !== self) return@onThread
                    if (errorCode == AdvertiseCallback.ADVERTISE_FAILED_ALREADY_STARTED) {
                        running = true
                        startedAt = SystemClock.elapsedRealtime()
                        retries = 0
                        Log.w(TAG, "$MARK primary advertisement already started")
                        startLegacy(adv)
                        armSweep()
                    } else {
                        running = false
                        callback = null
                        advertiser = null
                        Log.w(TAG, "$MARK start failed: ${failureName(errorCode)} (for $reason)")
                        fail(adapterOff = false)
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
            Log.w(TAG, "$MARK startAdvertising threw for $reason: $t")
            fail(adapterOff = false)
        }
    }

    /**
     * Starts a legacy advertisement without restarting the primary advertisement.
     *
     * @param adv Android BLE advertiser.
     */
    private fun startLegacy(adv: BluetoothLeAdvertiser) {
        if (legacyCallback != null || holds.isEmpty()) return
        val settings = AdvertiseSettings.Builder()
            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
            .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_HIGH)
            .setConnectable(false)
            .setTimeout(0)
            .build()
        val cb = object : AdvertiseCallback() {
            override fun onStartSuccess(settingsInEffect: AdvertiseSettings) {
                val self = this
                onThread {
                    if (legacyCallback !== self) {
                        stopAdvertisement(adv, self)
                        return@onThread
                    }
                    Log.i(TAG, "$MARK legacy version 1 advertising started")
                }
            }

            override fun onStartFailure(errorCode: Int) {
                val self = this
                onThread {
                    if (legacyCallback !== self) return@onThread
                    legacyCallback = null
                    Log.w(TAG, "$MARK legacy advertisement failed: ${failureName(errorCode)}; primary retained")
                }
            }
        }
        legacyCallback = cb
        try {
            adv.startAdvertising(settings, advertiseData(legacyPayload()), cb)
        } catch (t: Throwable) {
            legacyCallback = null
            Log.w(TAG, "$MARK legacy startAdvertising threw: $t; primary retained")
        }
    }

    private fun fail(adapterOff: Boolean) {
        stopAdvertisement(advertiser, legacyCallback)
        legacyCallback = null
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
        val held = holds.isEmpty()
        val adv = advertiser
        val cb = callback
        advertiser = null; callback = null
        if (running || adv != null) {
            val secs = if (startedAt > 0) (SystemClock.elapsedRealtime() - startedAt) / 1000 else 0
            Log.i(TAG, "$MARK advertising stopped after ${secs}s ($why, holdsEmpty=$held)")
        }
        running = false; startedAt = 0L; retries = 0
        stopAdvertisement(adv, legacyCallback)
        legacyCallback = null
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
            armSweep()
        } else {
            if (callback != null && now - startIssuedAt > START_ANSWER_MS) {
                Log.w(TAG, "$MARK previous start was never answered; abandoning it")
                val adv = advertiser; val cb = callback
                callback = null; advertiser = null
                stopAdvertisement(adv, cb)
            }
            if (callback == null) begin(ctx, holds.first(), "sweep") else armSweep()
        }
    }

    private fun scheduleIdle() {
        if (holds.isNotEmpty() || running) { armSweep(); return }
        val h = handler ?: return
        h.removeCallbacks(sweep)
        val t = thread
        handler = null; thread = null
        h.postAtFrontOfQueue { runCatching { t?.quitSafely() } }
    }
}
