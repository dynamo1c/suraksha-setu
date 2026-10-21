package org.surakshasetu.app.rescue.data

import android.content.Context
import androidx.core.content.edit
import org.surakshasetu.app.data.normalizeServer

/** The team app's small settings (SharedPreferences "rescue"; the queue and the state live in their own files). */
class TeamPrefs(context: Context) {
    private val p = context.getSharedPreferences("rescue", Context.MODE_PRIVATE)

    /** Command center API. Default 127.0.0.1:8000 works over USB with `adb reverse tcp:8000 tcp:8000`. */
    var serverUrl: String
        get() = p.getString("server_url", DEFAULT_SERVER)!!
        set(v) = p.edit { putString("server_url", normalizeServer(v)) }

    var token: String?
        get() = p.getString("token", null)
        set(v) = p.edit(commit = true) { putString("token", v) }
    var memberId: Long
        get() = p.getLong("member_id", 0)
        set(v) = p.edit { putLong("member_id", v) }
    var memberName: String
        get() = p.getString("member_name", "")!!
        set(v) = p.edit { putString("member_name", v.trim()) }
    var memberPhone: String
        get() = p.getString("member_phone", "")!!
        set(v) = p.edit { putString("member_phone", v.trim()) }
    var teamCode: String
        get() = p.getString("team_code", "")!!
        set(v) = p.edit { putString("team_code", v.trim().uppercase()) }

    /** Gateway phone numbers, "num1, num2" (two phones on different operators). */
    var gatewayNumber: String
        get() = p.getString("gateway_number", "")!!
        set(v) = p.edit { putString("gateway_number", v.trim()) }
    val gatewayNumbers: List<String>
        get() = gatewayNumber.split(',', ';', ' ', '/').map { it.trim() }.filter { it.count(Char::isDigit) >= 10 }
    var gatewayIndex: Int
        get() = p.getInt("gateway_index", 0)
        set(v) = p.edit { putInt("gateway_index", v) }

    var etag: String?
        get() = p.getString("etag", null)
        set(v) = p.edit { putString("etag", v) }
    var lastSyncAt: Long
        get() = p.getLong("last_sync_at", 0)
        set(v) = p.edit { putLong("last_sync_at", v) }

    /** Seconds to the next fix, as the server last said (`n`): 30 with an active task, 300 otherwise. */
    var nextPingS: Int
        get() = p.getInt("next_ping_s", 300)
        set(v) = p.edit { putInt("next_ping_s", v) }
    var lastUpAt: Long
        get() = p.getLong("last_up_at", 0)
        set(v) = p.edit { putLong("last_up_at", v) }
    var lastUpVia: String
        get() = p.getString("last_up_via", "")!!
        set(v) = p.edit { putString("last_up_via", v) }
    var lastSmsAt: Long
        get() = p.getLong("last_sms_at", 0)
        set(v) = p.edit { putLong("last_sms_at", v) }
    var lastReceiptAt: Long
        get() = p.getLong("last_receipt_at", 0)
        set(v) = p.edit { putLong("last_receipt_at", v) }
    var lastFixJson: String?
        get() = p.getString("last_fix", null)
        set(v) = p.edit { putString("last_fix", v) }

    /** Route profile on the task screen for a vehicle / foot team: "car" or "foot". */
    var routeProfile: String
        get() = p.getString("route_profile", "")!!
        set(v) = p.edit { putString("route_profile", v) }

    /** What was already announced (notifications are shown once). */
    var notified: Set<String>
        get() = p.getStringSet("notified", emptySet())!!
        set(v) = p.edit { putStringSet("notified", v) }

    fun forgetLogin() = p.edit(commit = true) {
        remove("token"); remove("member_id"); remove("etag"); remove("notified"); remove("last_sync_at")
    }

    companion object {
        const val DEFAULT_SERVER = "http://127.0.0.1:8000"
    }
}
