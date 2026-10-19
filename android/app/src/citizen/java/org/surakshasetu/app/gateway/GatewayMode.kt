package org.surakshasetu.app.gateway

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.telephony.SmsManager
import android.util.Log
import androidx.core.content.ContextCompat
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.App
import org.surakshasetu.app.data.Api
import org.surakshasetu.app.wire.Wire
import java.io.File
import java.net.URLEncoder
import java.util.concurrent.atomic.AtomicInteger
import kotlin.coroutines.resume

/**
 * SMS GATEWAY MODE: the second phone at the command center (same APK, role "gateway").
 *
 *  Inbound:  every SMS this phone receives (feature-phone SAFE / HELP / SHELTER / STATUS and the
 *            app's "S2 <base64url>" Wire packets) is saved to a small file queue at once, then
 *            POSTed to /api/sms/inbound; the reply text in the answer goes straight back to the
 *            sender. Nothing is lost while the server is unreachable: the queue is retried.
 *  Outbound: GET /api/sms/outbox every few seconds (route changes, "S2R" / "S2E" texts for phones
 *            with no data), each sent with a delivery-to-network check, then reported sent / failed.
 *            The server only hands out texts younger than 30 min to numbers it may text.
 *
 * GatewayService keeps this running with the screen off; GatewayScreen shows [status].
 */
object GatewayMode {
    private const val TAG = "SurakshaGateway"
    private const val SEND_TRIES = 2

    data class Event(val atMs: Long, val dir: String, val who: String, val text: String)   // dir: in | out | reply | err
    data class Status(
        val running: Boolean = false, val serverOk: Boolean? = null, val lastPollMs: Long = 0,
        val inCount: Int = 0, val outCount: Int = 0, val failCount: Int = 0, val pendingIn: Int = 0,
        val lastError: String? = null, val log: List<Event> = emptyList(),
    )

    private val _status = MutableStateFlow(Status())
    val status: StateFlow<Status> = _status.asStateFlow()
    /** Wakes the service loop at once (an SMS just arrived). */
    val wake = MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    private val requestCodes = AtomicInteger(1000)
    private val api by lazy { Api({ App.repo.prefs.serverUrl.trimEnd('/') }, { null }) }

    private fun update(f: (Status) -> Status) { _status.value = f(_status.value) }
    private fun log(dir: String, who: String, text: String) = update {
        it.copy(log = (listOf(Event(System.currentTimeMillis(), dir, mask(who), text.take(80))) + it.log).take(30))
    }
    fun setRunning(on: Boolean) = update { it.copy(running = on) }

    /** "9876543210" -> "98xxxx3210": the screen may be seen by visitors at the command center. */
    fun mask(phone: String): String {
        val d = phone.filter { it.isDigit() }.takeLast(10)
        return if (d.length == 10) d.take(2) + "xxxx" + d.takeLast(4) else phone
    }

    // ---------- inbound ----------

    private fun inbox(ctx: Context) = File(ctx.filesDir, "gateway_inbox.json")

    @Synchronized private fun readInbox(ctx: Context): JSONArray =
        runCatching { JSONArray(inbox(ctx).readText()) }.getOrDefault(JSONArray())

    @Synchronized private fun writeInbox(ctx: Context, a: JSONArray) { inbox(ctx).writeText(a.toString()) }

    /** From SmsReceiver. Two Wire texts that arrived together are split again ("S2 " never occurs inside one). */
    fun onSms(ctx: Context, from: String, body: String) {
        val t = body.trim()
        val parts = if (t.startsWith(Wire.SMS_UP_PREFIX)) t.split(Wire.SMS_UP_PREFIX).filter { it.isNotBlank() }.map { Wire.SMS_UP_PREFIX + it.trim() }
                    else listOf(t)
        synchronized(this) {
            val a = readInbox(ctx)
            for (p in parts) a.put(JSONObject().put("from", from).put("body", p).put("at", System.currentTimeMillis()))
            writeInbox(ctx, a)
            update { it.copy(inCount = it.inCount + parts.size, pendingIn = a.length()) }
        }
        parts.forEach { log("in", from, it) }
        Log.i(TAG, "SMS in from ${mask(from)}: ${parts.size} part(s)")
        if (!wake.tryEmit(Unit) || !_status.value.running) GatewayService.start(ctx)
    }

    /** Forward the queue, oldest first; stops at the first network error (retried next loop). */
    suspend fun forwardInbox(ctx: Context): Int {
        var done = 0
        while (true) {
            val first = synchronized(this) { readInbox(ctx).optJSONObject(0) } ?: break
            val from = first.getString("from")
            val replies: List<String> = try {
                val r = api.postJson("/api/sms/inbound", JSONObject().put("from_number", from).put("body", first.getString("body"))
                    .put("secret", App.repo.prefs.gatewaySecret).toString())
                update { it.copy(serverOk = true, lastError = null) }
                val o = JSONObject(r.body)
                o.optJSONArray("replies")?.let { a -> (0 until a.length()).map { a.getString(it) } }
                    ?: listOfNotNull(o.optString("reply").takeIf { it.isNotBlank() && it != "null" })
            } catch (e: Api.HttpError) {
                // 4xx: this message will never be accepted (bad secret = fix in Settings, keep it).
                if (e.code == 403) { update { it.copy(serverOk = true, lastError = "Server refused the gateway secret") }; return done }
                log("err", from, "server said ${e.code}, message dropped"); emptyList()
            } catch (e: Exception) {
                update { it.copy(serverOk = false, lastError = "Server not reachable: ${e.message?.take(60)}") }
                return done
            }
            synchronized(this) {
                val a = readInbox(ctx)
                val rest = JSONArray().apply { for (i in 1 until a.length()) put(a.get(i)) }
                writeInbox(ctx, rest)
                update { it.copy(pendingIn = rest.length()) }
            }
            done++
            for (reply in replies) {             // receipt first (short), then a route update if any
                val err = sendSms(ctx, from, reply)
                if (err == "") { log("reply", from, reply); update { it.copy(outCount = it.outCount + 1) } }
                else { log("err", from, "reply not sent: $err"); update { it.copy(failCount = it.failCount + 1) } }
            }
        }
        return done
    }

    // ---------- outbound ----------

    /** Stable id of this gateway phone: with two gateways, each outbox text is claimed by one of them. */
    private fun gatewayId(): String {
        val p = App.repo.prefs
        return p.gatewayId.ifBlank { java.util.UUID.randomUUID().toString().take(8).also { p.gatewayId = it } }
    }

    /** The phone's own health for the dashboard: battery, charging, signal level 0-4, operator. */
    private fun health(ctx: Context): String = runCatching {
        val bm = ctx.getSystemService(android.os.BatteryManager::class.java)
        val tm = ctx.getSystemService(android.telephony.TelephonyManager::class.java)
        val bat = bm.getIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val sig = if (android.os.Build.VERSION.SDK_INT >= 28) tm.signalStrength?.level else null
        val op = tm.networkOperatorName ?: ""
        "&bat=$bat&chg=${bm.isCharging}" + (sig?.let { "&sig=$it" } ?: "") + "&op=" + URLEncoder.encode(op, "UTF-8")
    }.getOrDefault("")

    /** One outbox round. Returns how many texts were handled. */
    suspend fun pollOutbox(ctx: Context): Int {
        val secret = App.repo.prefs.gatewaySecret
        val rows = try {
            JSONArray(api.get("/api/sms/outbox?secret=" + URLEncoder.encode(secret, "UTF-8") + "&limit=10&gw=" + gatewayId() + health(ctx)).body)
        } catch (e: Api.HttpError) {
            update { it.copy(serverOk = true, lastError = if (e.code == 403) "Server refused the gateway secret" else "Outbox: HTTP ${e.code}") }
            return 0
        } catch (e: Exception) {
            update { it.copy(serverOk = false, lastError = "Server not reachable: ${e.message?.take(60)}") }
            return 0
        }
        update { it.copy(serverOk = true, lastPollMs = System.currentTimeMillis(), lastError = if (it.lastError?.startsWith("Server") == true) null else it.lastError) }
        for (i in 0 until rows.length()) {
            val o = rows.getJSONObject(i)
            val id = o.getLong("id"); val to = o.getString("phone"); val body = o.getString("body")
            var err: String? = null
            for (t in 1..SEND_TRIES) { err = sendSms(ctx, to, body); if (err == "") break }
            val ok = err == ""
            runCatching {
                api.postJson("/api/sms/outbox/$id/" + if (ok) "sent" else "failed",
                    JSONObject().put("secret", secret).apply { if (!ok) put("error", (err ?: "timeout").take(80)) }.toString())
            }
            if (ok) { log("out", to, body); update { it.copy(outCount = it.outCount + 1) } }
            else { log("err", to, "not sent: ${err ?: "timeout"}"); update { it.copy(failCount = it.failCount + 1) } }
        }
        return rows.length()
    }

    /** "" = sent, else the error; null = no answer within a minute (shared with the citizen app). */
    suspend fun sendSms(ctx: Context, to: String, text: String): String? = org.surakshasetu.app.sms.SmsSender.send(ctx, to, text)

}
