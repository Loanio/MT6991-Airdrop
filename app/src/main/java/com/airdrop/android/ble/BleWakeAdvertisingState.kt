package com.airdrop.android.ble

/** Serializes asynchronous Bluetooth advertising operations. */
internal class BleWakeAdvertisingState {
    /** The operation awaiting a Bluetooth callback. */
    internal enum class Operation {
        STARTING,
        IDLE,
        DATA,
        DISABLING,
        PARAMETERS,
        ENABLING,
        CLOSED,
    }

    /** The current operation. */
    var operation = Operation.STARTING
        private set

    /** Whether another operation must wait for a callback. */
    val busy: Boolean get() = operation != Operation.IDLE

    /** Completes the initial start. */
    fun started(): Boolean = advance(Operation.STARTING, Operation.IDLE)

    /** Begins a data update. */
    fun updateData(): Boolean = advance(Operation.IDLE, Operation.DATA)

    /** Completes a data update. */
    fun dataUpdated(): Boolean = advance(Operation.DATA, Operation.IDLE)

    /** Begins a profile change by disabling advertising. */
    fun updateProfile(): Boolean = advance(Operation.IDLE, Operation.DISABLING)

    /** Advances a profile change after advertising has been disabled. */
    fun disabled(): Boolean = advance(Operation.DISABLING, Operation.PARAMETERS)

    /** Advances a profile change after the parameters have been applied. */
    fun parametersUpdated(): Boolean = advance(Operation.PARAMETERS, Operation.ENABLING)

    /** Completes a profile change after advertising has resumed. */
    fun enabled(): Boolean = advance(Operation.ENABLING, Operation.IDLE)

    /** Prevents further operations after the session closes. */
    fun close() {
        operation = Operation.CLOSED
    }

    /** Advances only when the callback matches the outstanding operation. */
    private fun advance(expected: Operation, next: Operation): Boolean {
        if (operation != expected) return false
        operation = next
        return true
    }
}
