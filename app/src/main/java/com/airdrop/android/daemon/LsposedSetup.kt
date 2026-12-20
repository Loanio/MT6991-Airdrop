package com.airdrop.android.daemon

import android.database.sqlite.SQLiteDatabase
import java.io.File

/**
 * Runs as root through app_process: `query <module> <scope>` reports the module's LSPosed state, and
 * `grant <module> <scope> <apk>` enables the module and scopes it to the share app.
 */
object LsposedSetup {
    const val DB = "/data/adb/lspd/config/modules_config.db"

    @JvmStatic
    fun main(args: Array<String>) {
        val cmd = args.getOrNull(0) ?: return
        val module = args.getOrNull(1) ?: return
        val scope = args.getOrNull(2) ?: return
        if (!File(DB).exists()) {
            println("nodb")
            return
        }
        when (cmd) {
            "grant" -> grant(module, scope, args.getOrNull(3) ?: return)
            else -> query(module, scope)
        }
    }

    private fun query(module: String, scope: String) {
        val db = SQLiteDatabase.openDatabase(DB, null, SQLiteDatabase.OPEN_READONLY)
        try {
            val moduleColumns = columns(db, "modules")
            val scopeColumns = columns(db, "scope")
            val stateTableExists = tableExists(db, "modules_state")
            val row = db.rawQuery(
                "SELECT ${if ("mid" in moduleColumns) "mid" else "rowid"}, " +
                    "${if ("enabled" in moduleColumns) "enabled" else "0"} " +
                    "FROM modules WHERE module_pkg_name = ?",
                arrayOf(module),
            ).use { cursor -> if (cursor.moveToFirst()) cursor.getLong(0) to (cursor.getInt(1) == 1) else null }
            val known = row != null
            val enabled = row?.second == true || (known && stateTableExists && db.rawQuery(
                "SELECT enabled FROM modules_state WHERE module_pkg_name = ? AND user_id = 0",
                arrayOf(module),
            ).use { it.moveToFirst() && it.getInt(0) == 1 })
            val scoped = row != null && if ("mid" in scopeColumns) {
                db.rawQuery(
                    "SELECT COUNT(*) FROM scope WHERE mid = ? AND app_pkg_name = ? AND user_id = 0",
                    arrayOf(row.first.toString(), scope),
                ).use { it.moveToFirst() && it.getInt(0) > 0 }
            } else {
                db.rawQuery(
                    "SELECT COUNT(*) FROM scope WHERE module_pkg_name = ? AND app_pkg_name = ? AND user_id = 0",
                    arrayOf(module, scope),
                ).use { it.moveToFirst() && it.getInt(0) > 0 }
            }
            println("known=$known enabled=$enabled scoped=$scoped")
        } finally {
            db.close()
        }
    }

    private fun grant(module: String, scope: String, apk: String) {
        val db = SQLiteDatabase.openDatabase(DB, null, SQLiteDatabase.OPEN_READWRITE)
        try {
            db.beginTransaction()
            try {
                val moduleColumns = columns(db, "modules")
                val scopeColumns = columns(db, "scope")
                val stateTableExists = tableExists(db, "modules_state")
                if ("enabled" in moduleColumns) {
                    db.execSQL(
                        "INSERT OR IGNORE INTO modules (module_pkg_name, apk_path, enabled) VALUES (?, ?, 1)",
                        arrayOf(module, apk),
                    )
                    db.execSQL("UPDATE modules SET apk_path = ?, enabled = 1 WHERE module_pkg_name = ?", arrayOf(apk, module))
                } else {
                    db.execSQL("INSERT OR IGNORE INTO modules (module_pkg_name, apk_path) VALUES (?, ?)", arrayOf(module, apk))
                    db.execSQL("UPDATE modules SET apk_path = ? WHERE module_pkg_name = ?", arrayOf(apk, module))
                    if (stateTableExists) {
                        db.execSQL("INSERT OR IGNORE INTO modules_state (module_pkg_name, user_id, enabled) VALUES (?, 0, 1)", arrayOf(module))
                        db.execSQL("UPDATE modules_state SET enabled = 1 WHERE module_pkg_name = ? AND user_id = 0", arrayOf(module))
                    }
                }
                if ("mid" in scopeColumns) {
                    db.rawQuery("SELECT mid FROM modules WHERE module_pkg_name = ?", arrayOf(module)).use { cursor ->
                        if (cursor.moveToFirst()) {
                            db.execSQL(
                                "INSERT OR IGNORE INTO scope (mid, app_pkg_name, user_id) VALUES (?, ?, 0)",
                                arrayOf<Any?>(cursor.getLong(0), scope),
                            )
                        }
                    }
                } else {
                    db.execSQL("INSERT OR IGNORE INTO scope (module_pkg_name, app_pkg_name, user_id) VALUES (?, ?, 0)", arrayOf(module, scope))
                }
                db.setTransactionSuccessful()
            } finally {
                db.endTransaction()
            }
            println("granted")
        } finally {
            db.close()
        }
    }

    private fun columns(db: SQLiteDatabase, table: String): Set<String> =
        db.rawQuery("PRAGMA table_info($table)", null).use { cursor ->
            buildSet {
                while (cursor.moveToNext()) add(cursor.getString(1))
            }
        }

    private fun tableExists(db: SQLiteDatabase, table: String): Boolean = db.rawQuery(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        arrayOf(table),
    ).use { it.moveToFirst() }
}
