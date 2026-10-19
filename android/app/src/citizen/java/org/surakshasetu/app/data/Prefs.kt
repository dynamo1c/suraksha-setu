package org.surakshasetu.app.data

import android.content.Context
import androidx.core.content.edit

/** Small key-value settings, kept in SharedPreferences (survives app restarts). */
class Prefs(context: Context) {
    private val p = context.getSharedPreferences("suraksha", Context.MODE_PRIVATE)

    // --- setup (Settings screen) ---
    /** Command center API, e.g. http://192.168.1.20:8000 (the laptop's LAN IP). 10.0.2.2 = the emulator's host. */
    var serverUrl: String
        get() = p.getString("server_url", DEFAULT_SERVER)!!
        set(v) = p.edit { putString("server_url", v.trim().trimEnd('/')) }

    /** Phone number of the SMS gateway phone (fills itself from the offline pack if the server knows it). */
    var gatewayNumber: String
        get() = p.getString("gateway_number", "")!!
        set(v) = p.edit { putString("gateway_number", v.trim()) }

    /** MapLibre style. OpenFreeMap: free vector tiles, no key, allowed to be cached offline. */
    var styleUrl: String
        get() = p.getString("style_url", DEFAULT_STYLE)!!
        set(v) = p.edit { putString("style_url", v.trim()) }

    /** Gateway mode: the server's SMS_GATEWAY_SECRET (proves this phone is the command center's gateway). */
    var gatewaySecret: String
        get() = p.getString("gateway_secret", "change-me")!!
        set(v) = p.edit { putString("gateway_secret", v.trim()) }

    /** Gateway mode: this phone's id for the outbox claim (made once). */
    var gatewayId: String
        get() = p.getString("gateway_id", "")!!
        set(v) = p.edit { putString("gateway_id", v) }

    /** Gateway numbers, in order ("9876543210, 9123456780": two phones on different operators). */
    val gatewayNumbers: List<String>
        get() = gatewayNumber.split(',', ';', ' ', '/').map { it.trim() }.filter { it.count(Char::isDigit) >= 10 }

    /** Which of [gatewayNumbers] SMS goes to now (moves on when a gateway does not send a receipt). */
    var gatewayIndex: Int
        get() = p.getInt("gateway_index", 0)
        set(v) = p.edit { putInt("gateway_index", v) }

    /** When the last S2A receipt arrived (0 = never). */
    var lastReceiptAt: Long
        get() = p.getLong("last_receipt_at", 0)
        set(v) = p.edit { putLong("last_receipt_at", v) }

    /** "citizen" or "gateway" (the command center's SMS relay phone, gateway/GatewayMode.kt). */
    var role: String
        get() = p.getString("role", "citizen")!!
        set(v) = p.edit { putString("role", v) }

    // --- registration ---
    var token: String?
        get() = p.getString("token", null)
        set(v) = p.edit { putString("token", v) }
    var citizenId: Long
        get() = p.getLong("citizen_id", 0)
        set(v) = p.edit { putLong("citizen_id", v) }
    var name: String
        get() = p.getString("name", "")!!
        set(v) = p.edit { putString("name", v) }
    var phone: String
        get() = p.getString("phone", "")!!
        set(v) = p.edit { putString("phone", v) }
    var groupCode: String?
        get() = p.getString("group_code", null)
        set(v) = p.edit { putString("group_code", v) }

    // --- downlink state (GET /api/citizens/sync) ---
    var stateJson: String?
        get() = p.getString("state_json", null)
        set(v) = p.edit { putString("state_json", v) }
    var etag: String?
        get() = p.getString("etag", null)
        set(v) = p.edit { putString("etag", v) }
    var lastSyncAt: Long
        get() = p.getLong("last_sync_at", 0)
        set(v) = p.edit { putLong("last_sync_at", v) }

    /** Last route update received by SMS ("S2R ..."), as JSON; wins over the synced route while newer. */
    /** Shelter name from the gateway's last plain-text route notice (for a shelter not in the offline list). */
    var smsShelterName: String?
        get() = p.getString("sms_shelter_name", null)
        set(v) = p.edit { putString("sms_shelter_name", v) }

    var smsRouteJson: String?
        get() = p.getString("sms_route", null)
        set(v) = p.edit { putString("sms_route", v) }

    // --- uplink bookkeeping ---
    /** Last seq number used (the server drops anything <= the last seq it stored). */
    var lastSeq: Long
        get() = p.getLong("last_seq", 0)
        set(v) = p.edit { putLong("last_seq", v) }
    /** Seconds until the next fix, as the server last said (`n`). 0 = no emergency, do not track. */
    var nextPingS: Int
        get() = p.getInt("next_ping_s", 900)
        set(v) = p.edit { putInt("next_ping_s", v) }
    var lastUpAt: Long
        get() = p.getLong("last_up_at", 0)
        set(v) = p.edit { putLong("last_up_at", v) }
    /** "data", "sms" or "" (how the last report left the phone). */
    var lastUpVia: String
        get() = p.getString("last_up_via", "")!!
        set(v) = p.edit { putString("last_up_via", v) }
    var lastSmsAt: Long
        get() = p.getLong("last_sms_at", 0)
        set(v) = p.edit { putLong("last_sms_at", v) }

    // --- emergency mode bookkeeping ---
    /** Emergency id whose offline map region was downloaded. */
    var offlineRegionFor: Long
        get() = p.getLong("offline_for", 0)
        set(v) = p.edit { putLong("offline_for", v) }
    /** Shelter id the person already confirmed reaching (no more "Have you reached?" for it). */
    var reachedShelter: Long
        get() = p.getLong("reached_shelter", 0)
        set(v) = p.edit { putLong("reached_shelter", v) }
    /** Last notice text shown as a notification (so it is shown once). */
    var notifiedNotice: String
        get() = p.getString("notified_notice", "")!!
        set(v) = p.edit { putString("notified_notice", v) }
    var notifiedEmergency: Long
        get() = p.getLong("notified_emergency", 0)
        set(v) = p.edit { putLong("notified_emergency", v) }
    var lastFixJson: String?
        get() = p.getString("last_fix", null)
        set(v) = p.edit { putString("last_fix", v) }

    // --- onboarding + profile ---
    var onboarded: Boolean
        get() = p.getBoolean("onboarded", false)
        set(v) = p.edit { putBoolean("onboarded", v) }
    /** Home pin set by the person ("used only to warn you"); NaN = not set. */
    var homeLat: Double
        get() = java.lang.Double.longBitsToDouble(p.getLong("home_lat", java.lang.Double.doubleToLongBits(Double.NaN)))
        set(v) = p.edit { putLong("home_lat", java.lang.Double.doubleToLongBits(v)) }
    var homeLon: Double
        get() = java.lang.Double.longBitsToDouble(p.getLong("home_lon", java.lang.Double.doubleToLongBits(Double.NaN)))
        set(v) = p.edit { putLong("home_lon", java.lang.Double.doubleToLongBits(v)) }
    val hasHome get() = !homeLat.isNaN() && !homeLon.isNaN()

    /** A help request (SOS) was sent and not yet followed by "I'm safe" (status chip in emergency mode). */
    var helpActive: Boolean
        get() = p.getBoolean("help_active", false)
        set(v) = p.edit { putBoolean("help_active", v) }

    /** When the help request was sent (server time ms): "Cancel help" is offered for 2 min. */
    var helpSentAt: Long
        get() = p.getLong("help_sent_at", 0)
        set(v) = p.edit { putLong("help_sent_at", v) }

    /** The rescue that a new NEED HELP replaced (finished or waiting for my yes): the card shows the new request instead. */
    var helpSupersedes: Long
        get() = p.getLong("help_supersedes", 0)
        set(v) = p.edit { putLong("help_supersedes", v) }

    /** Rescue status / messages that came by SMS, and my messages still on their way (data/Rescue.kt). */
    var rescueOverlayJson: String?
        get() = p.getString("rescue_overlay", null)
        set(v) = p.edit { putString("rescue_overlay", v) }

    /** "task:question" answered on this phone, so the prompt stays hidden while the answer travels. */
    var rescueAnswered: String?
        get() = p.getString("rescue_answered", null)
        set(v) = p.edit { putString("rescue_answered", v) }

    /** What the last rescue notification was about ("task:status:team", question, message id). */
    var rescueNotified: String
        get() = p.getString("rescue_notified", "")!!
        set(v) = p.edit { putString("rescue_notified", v) }
    var rescueMsgNotified: Long
        get() = p.getLong("rescue_msg_notified", 0)
        set(v) = p.edit { putLong("rescue_msg_notified", v) }

    /** Evacuation order / broadcasts already notified or closed on this phone. */
    var evacNotified: String
        get() = p.getString("evac_notified", "")!!
        set(v) = p.edit { putString("evac_notified", v) }
    var broadcastNotified: Long
        get() = p.getLong("broadcast_notified", 0)
        set(v) = p.edit { putLong("broadcast_notified", v) }
    var broadcastDismissed: Long
        get() = p.getLong("broadcast_dismissed", 0)
        set(v) = p.edit { putLong("broadcast_dismissed", v) }
    var roleNotified: Long
        get() = p.getLong("role_notified", 0)
        set(v) = p.edit { putLong("role_notified", v) }

    /** Map legend expanded (normal-mode map); collapsed by default. */
    var legendOpen: Boolean
        get() = p.getBoolean("legend_open", false)
        set(v) = p.edit { putBoolean("legend_open", v) }

    // --- Prepare screen (saved on the phone only) ---
    var goBag: Set<String>
        get() = p.getStringSet("go_bag", emptySet())!!
        set(v) = p.edit { putStringSet("go_bag", v) }
    var meetingPoint: String
        get() = p.getString("meeting_point", "")!!
        set(v) = p.edit { putString("meeting_point", v) }
    var outOfAreaContact: String
        get() = p.getString("out_of_area_contact", "")!!
        set(v) = p.edit { putString("out_of_area_contact", v) }

    fun forgetRegistration() = p.edit {
        remove("token"); remove("citizen_id"); remove("group_code"); remove("state_json"); remove("etag")
        remove("last_seq"); remove("sms_route"); remove("reached_shelter"); remove("onboarded")
        remove("rescue_overlay"); remove("rescue_answered"); remove("rescue_notified"); remove("rescue_msg_notified")
    }

    companion object {
        const val DEFAULT_SERVER = "http://10.0.2.2:8000"
        const val DEFAULT_STYLE = "https://tiles.openfreemap.org/styles/liberty"
    }
}
