package com.airdrop.android.ble

import android.Manifest
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log

/** Recognizes Apple AirDrop manufacturer data in a BLE advertisement. */
internal fun isAirDropWake(data: ByteArray?): Boolean =
    data != null && data.size >= 20 && data[0] == 0x05.toByte() &&
        data[1] == 0x12.toByte() && (data[10] == 0x01.toByte() || data[10] == 0x03.toByte())

/** Watches for AirDrop wake advertisements while PLC110 receiving is enabled. */
object BleWakeScanner {
    private const val TAG = "AirDrop"
    private const val APPLE_ID = 0x004c
    private const val RETRY_MS = 15_000L
    private const val SIGNAL_GAP_MS = 5_000L
    private val handler = Handler(Looper.getMainLooper())
    private var requested = false
    private var scanner: BluetoothLeScanner? = null
    private var callback: ScanCallback? = null
    private var retry: Runnable? = null
    private var lastSignal = 0L

    /** Starts a filtered scan and calls [onWake] when an AirDrop advertisement is received. */
    @Synchronized fun start(context: Context, onWake: () -> Unit) {
        val ctx = context.applicationContext
        requested = true
        if (callback != null) return
        if (ctx.checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED ||
            ctx.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
            Log.w(TAG, "BLE wake scan permission unavailable")
            return
        }
        val current = runCatching { ctx.getSystemService(BluetoothManager::class.java)?.adapter?.bluetoothLeScanner }.getOrNull()
        if (current == null) {
            scheduleRetry(ctx, onWake)
            return
        }
        val listener = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                if (!isAirDropWake(result.scanRecord?.getManufacturerSpecificData(APPLE_ID))) return
                val signal = synchronized(BleWakeScanner) {
                    val now = SystemClock.elapsedRealtime()
                    if (!requested || callback !== this || now - lastSignal < SIGNAL_GAP_MS) false
                    else { lastSignal = now; true }
                }
                if (signal) onWake()
            }

            override fun onScanFailed(errorCode: Int) {
                synchronized(BleWakeScanner) {
                    if (callback !== this) return
                    Log.w(TAG, "BLE wake scan failed: $errorCode")
                    callback = null
                    scanner = null
                    if (requested) scheduleRetry(ctx, onWake)
                }
            }
        }
        val filter = ScanFilter.Builder()
            .setManufacturerData(APPLE_ID, byteArrayOf(0x05, 0x12), byteArrayOf(-1, -1))
            .build()
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_BALANCED).build()
        scanner = current
        callback = listener
        runCatching {
            current.startScan(listOf(filter), settings, listener)
            Log.i(TAG, "BLE wake scan started")
        }.onFailure {
            Log.w(TAG, "BLE wake scan could not start: $it")
            callback = null
            scanner = null
            scheduleRetry(ctx, onWake)
        }
    }

    /** Stops scanning and cancels any scheduled restart. */
    @Synchronized fun stop() {
        requested = false
        retry?.let(handler::removeCallbacks)
        retry = null
        val current = callback
        callback = null
        if (current != null) runCatching { scanner?.stopScan(current) }
        scanner = null
        lastSignal = 0L
    }

    private fun scheduleRetry(ctx: Context, onWake: () -> Unit) {
        retry?.let(handler::removeCallbacks)
        val task = Runnable {
            synchronized(BleWakeScanner) {
                retry = null
                if (requested) start(ctx, onWake)
            }
        }
        retry = task
        handler.postDelayed(task, RETRY_MS)
    }
}
