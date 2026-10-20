package org.surakshasetu.app.rescue.data

import android.content.Context
import android.os.BatteryManager
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.data.Api
import org.surakshasetu.app.data.str
import org.surakshasetu.app.rescue.Notify
import org.surakshasetu.app.sms.SmsSender
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Wire
import java.io.File
import java.io.IOException

/**
 * Everything the team app knows and every call it makes (docs/RESCUE_CONTRACT.md). Screens read the
 * StateFlows and call the functions; the location service and the SMS receiver use the same object.
 *
 * Up:   every action / message / fix goes into [outbox] (one file) first, then out by data
 *       (POST /api/team/up, raw Wire bytes), else as "S2 ..." SMS to the gateway phone, else it waits.
 * Down: GET /api/team/sync (long-poll while the app is open, plain sync from the location service),
 *       saved to a file so the app works with no network; "S2K" / "S2M" / "S2A" texts fill the gaps.
 */
class TeamRepo(private val ctx: Context) {
    val prefs = TeamPrefs(ctx)
    private val api = Api({ prefs.serverUrl }, { prefs.token }, tokenHeader = "X-Team-Token", onClock = { ms, speed -> setClock(ms, speed) })
    val outbox = TeamOutbox(File(ctx.filesDir, "team_outbox.json"))
    private val sendLock = Mutex()

    private fun file(name: String) = File(ctx.filesDir, name)
    private fun readFile(name: String): String? = runCatching { file(name).readText() }.getOrNull()
    private fun writeFile(name: String, text: String) = runCatching {
        val tmp = File(ctx.filesDir, "$name.tmp"); tmp.writeText(text); tmp.renameTo(file(name))
    }

    /** The last synced state (file "team_state.json") and when it was fetched (phone clock). */
    private var synced: TeamState = readFile(STATE_FILE)?.let { runCatching { TeamState.parse(it) }.getOrNull() } ?: TeamState.EMPTY
    private var syncedAt: Long = prefs.lastSyncAt
    private var inbox: SmsInbox = readFile(INBOX_FILE)?.let { runCatching { SmsInbox.parse(it) }.getOrNull() } ?: SmsInbox()

    private val _state = MutableStateFlow(TeamLogic.merge(synced, syncedAt, inbox))
    /** Synced state + SMS stubs / messages: what the screens show. */
    val state: StateFlow<TeamState> = _state.asStateFlow()

    private val _signedIn = MutableStateFlow(prefs.token != null)
    val signedIn: StateFlow<Boolean> = _signedIn.asStateFlow()

    private val _items = MutableStateFlow(outbox.items())
    /** Our actions / messages with their delivery state. */
    val items: StateFlow<List<TeamOutbox.Item>> = _items.asStateFlow()

    private val _link = MutableStateFlow(LinkStatus())
    val link: StateFlow<LinkStatus> = _link.asStateFlow()

    private val _here = MutableStateFlow(lastFix())
    val here: StateFlow<Fix?> = _here.asStateFlow()

    private val _dropOffs = MutableStateFlow(readFile(DROPOFF_FILE)?.let { runCatching { DropOff.parseList(it) }.getOrNull() } ?: emptyList())
    val dropOffs: StateFlow<List<DropOff>> = _dropOffs.asStateFlow()

    /** Signed out by the server (code revoked, DB reset): the sign-in screen says so. */
    private val _signOutReason = MutableStateFlow<String?>(null)
    val signOutReason: StateFlow<String?> = _signOutReason.asStateFlow()

    private val _notices = MutableSharedFlow<String>(extraBufferCapacity = 8)
    /** "Not done: wait for a reply: 6 min left": the server took an action but its rules refused it. */
    val notices: SharedFlow<String> = _notices.asSharedFlow()

    /** Called after every state change (the app starts / stops the location service). */
    var onStateChanged: ((TeamState) -> Unit)? = null

    init { refreshLink() }

    // ---------- sign in / out ----------

    /** POST /api/team/login. Null = signed in, else the reason to show. */
    suspend fun login(server: String, code: String, name: String, phone: String): String? = withContext(Dispatchers.IO) {
        prefs.serverUrl = server
        val body = JSONObject().put("code", code.trim().uppercase()).put("member_name", name.trim()).put("phone", phone.trim())
        try {
            val r = JSONObject(Api({ prefs.serverUrl }, { null }).postJson("/api/team/login", body.toString()).body)
            val newTeam = r.optJSONObject("team")?.optLong("id")
            if (newTeam != null && newTeam != synced.team?.id) {
                // Another team: its tasks and queue are not ours. (The seq counter stays: it only grows.)
                outbox.clear(); synced = TeamState.EMPTY; inbox = SmsInbox(); file(STATE_FILE).delete(); file(INBOX_FILE).delete()
            }
            prefs.token = r.getString("token")
            prefs.memberId = r.optLong("member_id")
            prefs.memberName = name; prefs.memberPhone = phone; prefs.teamCode = code
            prefs.etag = null; prefs.notified = emptySet()
            r.str("sms_gateway")?.let { gw -> if (prefs.gatewayNumber.isBlank()) prefs.gatewayNumber = gw }
            // The server's stored seq for this member, if it tells us: never send at or below it.
            outbox.bumpSeq(maxOf(r.optLong("uplink_seq"), r.optLong("seq")))
            r.str("server_time")?.let { setClock(timeMs(it), r.optDouble("speed", Double.NaN)) }
            firstState = true                      // the first state after sign-in is remembered, not announced
            r.optJSONObject("team")?.let { t -> synced = synced.copy(team = Team.parse(t)); publish(quiet = true) }
            _signOutReason.value = null
            _signedIn.value = true
            sync()
            null
        } catch (e: Api.HttpError) {
            when {
                // FastAPI's own 404 for a route that does not exist: an older server
                e.code == 404 && e.message?.contains("\"Not Found\"") == true -> "This server has no rescue team sign-in yet (${prefs.serverUrl})."
                e.code in setOf(401, 403, 404) -> "Wrong or revoked team code. Ask the command center for the current code."
                e.code == 422 -> "Check the phone number (10 digits) and the name."
                else -> "Server error ${e.code}. Try again."
            }
        } catch (e: IOException) {
            "Cannot reach the command center at ${prefs.serverUrl}. Check the address and the network (USB: adb reverse tcp:8000 tcp:8000)."
        } catch (e: Exception) {
            "Unexpected answer from the server: ${e.message?.take(80)}"
        }
    }

    /** Sign out on this phone. Unsent actions are kept unless [dropQueue] (the screen asks first). */
    fun signOut(dropQueue: Boolean) {
        prefs.forgetLogin()
        if (dropQueue) outbox.clear()
        synced = TeamState.EMPTY; inbox = SmsInbox(); syncedAt = 0
        file(STATE_FILE).delete(); file(INBOX_FILE).delete()
        _signedIn.value = false
        publish(); refreshLink()
    }

    /** 401 from the server: the code was revoked or the member is unknown. Keep the queue for the next sign-in. */
    private fun lostLogin() {
        prefs.token = null
        _signOutReason.value = "Signed out by the command center (team code changed or revoked). Sign in with the new code; " +
            "unsent actions are kept and go out after sign-in."
        _signedIn.value = false
        publish()
    }

    // ---------- down: team state ----------

    @Volatile private var firstState = false

    /** GET /api/team/sync (no wait), with If-None-Match. False on network trouble. */
    suspend fun sync(): Boolean = syncCall(0)

    /** Long-poll: held by the server until the team state differs from ours or [waitS] pass. */
    suspend fun longPoll(waitS: Int = 25): Boolean = syncCall(waitS)

    private suspend fun syncCall(waitS: Int): Boolean = withContext(Dispatchers.IO) {
        if (prefs.token == null) return@withContext false
        try {
            if (clockAnchor == null || SystemClock.elapsedRealtime() - clockAnchor!!.second > 10 * 60_000L) fetchClock()
            val path = if (waitS > 0) "/api/team/sync?wait=$waitS&v=${synced.v}" else "/api/team/sync"
            val r = api.get(path, prefs.etag, (waitS + 15) * 1000)
            if (r.code == 200) { applyState(r.body); prefs.etag = r.etag }
            syncedAt = System.currentTimeMillis(); prefs.lastSyncAt = syncedAt
            refreshLink(online = true); true
        } catch (e: Api.HttpError) {
            if (e.code == 401) lostLogin()
            refreshLink(online = false); false
        } catch (e: IOException) {
            refreshLink(online = false); false
        }
    }

    private fun applyState(json: String) {
        val new = runCatching { TeamState.parse(json) }.getOrElse { Log.w(TAG, "bad team state", it); return }
        synced = new
        syncedAt = System.currentTimeMillis()
        writeFile(STATE_FILE, json)
        // SMS stubs / messages the synced state now covers are no longer needed.
        val ids = new.tasks.map { it.id }.toSet()
        val msgIds = (new.tasks.flatMap { t -> t.messages.map { t.id to it.id } } + new.channel.map { 0L to it.id }).toSet()
        inbox = SmsInbox(inbox.stubs.filter { it.first.id !in ids && it.second > syncedAt - 60 * 60_000L },
            inbox.msgs.filter { (t, m) -> (t to m.id) !in msgIds })
        writeFile(INBOX_FILE, inbox.toJson())
        publish(quiet = firstState)
        firstState = false
    }

    private fun publish(quiet: Boolean = false) {
        val merged = TeamLogic.merge(synced, syncedAt, inbox)
        _state.value = merged
        announce(merged, quiet)
        onStateChanged?.invoke(merged)
    }

    /** Notifications for what is new. [quiet] = only remember (the first state after sign-in: no flood of old news). */
    private fun announce(s: TeamState, quiet: Boolean) {
        if (prefs.token == null) return
        val seen = prefs.notified
        val evs = TeamLogic.events(s).filter { it.key !in seen }
        if (evs.isEmpty()) return
        if (!quiet) evs.forEach { Notify.event(ctx, it) }
        prefs.notified = (seen + evs.map { it.key }).let { if (it.size > 400) it.toList().takeLast(300).toSet() else it }
    }

    // ---------- routes, drop-off places ----------

    /** GET /api/team/route. [profile] car | foot | boat (boat = straight line, by the server). */
    suspend fun route(taskId: Long, profile: String): TeamRoute? = withContext(Dispatchers.IO) {
        if (prefs.token == null) return@withContext null
        try {
            val r = api.get("/api/team/route?task_id=$taskId&profile=$profile", null, 30_000)
            TeamRoute.parse(r.body, profile).also { writeFile("route_${taskId}_$profile.json", r.body) }
        } catch (e: IOException) {
            // Offline: the last route fetched for this task, if any.
            readFile("route_${taskId}_$profile.json")?.let { runCatching { TeamRoute.parse(it, profile) }.getOrNull() }
        }
    }

    /** Open shelters for the "rescued, taken to" picker (GET /api/shelters, public), saved for offline use. */
    suspend fun fetchDropOffs(): Boolean = withContext(Dispatchers.IO) {
        try {
            val body = api.get("/api/shelters", null, 20_000).body
            _dropOffs.value = DropOff.parseList(body)
            writeFile(DROPOFF_FILE, body); true
        } catch (e: Exception) { false }
    }

    // ---------- up: actions, messages, fixes ----------

    /** Queues a team action and sends it at once (data, else SMS). Returns how it left: data | sms | queued. */
    suspend fun act(action: Int, task: Long = 0, count: Int = 0, place: Long = 0, reason: Int = 0, note: String = ""): String {
        outbox.action(action, task, count, place, reason, note)
        refreshItems()
        return flush(urgent = true)
    }

    /** A message for a task thread ([task] > 0) or the team channel (0), at most 120 bytes. */
    suspend fun message(task: Long, text: String): String {
        val t = String(Wire.cutUtf8(text.trim().toByteArray(Charsets.UTF_8), Wire.MAX_MSG), Charsets.UTF_8)
        if (t.isBlank()) return "nothing"
        outbox.message(task, t)
        refreshItems()
        return flush(urgent = true)
    }

    /** "Send again" for an item that never got a receipt or was refused. */
    suspend fun resend(itemId: Long): String {
        outbox.resend(itemId) ?: return "nothing"
        refreshItems()
        return flush(urgent = true)
    }

    /** A location fix (from the location service), stamped in server time. */
    fun addFix(f: Fix) {
        prefs.lastFixJson = JSONArray().put(f.atMs).put(f.lat).put(f.lon).toString()
        _here.value = f
        if (prefs.token != null) outbox.addFix(f)
        refreshLink()
    }

    fun lastFix(): Fix? = prefs.lastFixJson?.let {
        runCatching { val a = JSONArray(it); Fix(a.getLong(0), a.getDouble(1), a.getDouble(2)) }.getOrNull()
    }

    /**
     * Sends what is queued, oldest first, one packet at a time (see TeamOutbox: a newer packet never
     * overtakes an older one). Data first; on a network error or 5xx the same packet goes as one SMS.
     * Returns "data", "sms", "queued" (waiting: no network / receipt pending) or "nothing".
     */
    suspend fun flush(urgent: Boolean = false): String = withContext(Dispatchers.IO) {
        sendLock.withLock {
            if (prefs.token == null) { refreshAll(); return@withLock "queued" }
            if (outbox.releaseUnreceipted()) Log.w(TAG, "packet released without an SMS receipt")
            var via = "nothing"
            var dataDown = false
            // After a packet left by SMS: go on with the next one, unless this one waits for its receipt.
            fun smsStop(p: TeamOutbox.Packet, s: String): Boolean = s != "sms" || outbox.inflight()?.seq == p.seq
            repeat(MAX_PACKETS_PER_FLUSH) {
                val p = outbox.next() ?: run { refreshAll(); return@withLock via }
                if (dataDown) {                                       // data failed a moment ago: straight to SMS
                    val s = trySms(urgent)
                    if (smsStop(p, s)) { refreshAll(); return@withLock if (s == "sms" || via == "nothing") s else via }
                    via = "sms"; return@repeat
                }
                val u = outbox.uplink(p, synced.v, battery())
                val before = outbox.markAttempt()
                try {
                    val r = JSONObject(api.postBytes("/api/team/up", Wire.encodeUplink(u)).body)
                    if (r.optBoolean("dup") && before == 0 && !outbox.inflightWentBySms()) {
                        // Our first try ever and the server calls it a copy: its seq for us is higher. Renumber, resend.
                        Log.w(TAG, "seq ${p.seq} already used on the server: renumbering")
                        outbox.reseq(maxOf(p.seq, r.optLong("a")) + SEQ_JUMP)
                        return@repeat
                    }
                    outbox.delivered(p.seq, "data")
                    // Arrived, but the rules said no ("wait for a reply: 6 min left"): show why, do not resend.
                    val refusals = r.optJSONArray("e")?.let { a -> (0 until a.length()).map { a.optString(it) } }?.filter { it.isNotBlank() }
                    if (!refusals.isNullOrEmpty() && p.itemId != null) refuse(p.itemId, refusals.joinToString("; "))
                    prefs.lastUpAt = System.currentTimeMillis(); prefs.lastUpVia = "data"
                    via = "data"
                    handleReply(r)
                    refreshLink(online = true)
                } catch (e: Api.HttpError) {
                    when {
                        e.code == 401 -> { lostLogin(); refreshAll(); return@withLock "queued" }
                        e.code in 400..499 -> outbox.rejected(p.seq, "refused by the server (${e.code})")
                        else -> {                                     // 5xx: server trouble, SMS takes it
                            dataDown = true
                            val s = trySms(urgent)
                            if (smsStop(p, s)) { refreshAll(); return@withLock s }
                            via = "sms"
                        }
                    }
                } catch (e: IOException) {
                    dataDown = true
                    val s = trySms(urgent)
                    if (smsStop(p, s)) { refreshAll(); return@withLock s }
                    via = "sms"
                } catch (e: org.json.JSONException) {
                    outbox.delivered(p.seq, "data")          // 200 with an odd body: it arrived
                }
                refreshItems()
            }
            refreshAll()
            via
        }
    }

    /** The packet in flight by SMS, if allowed now. */
    private suspend fun trySms(urgent: Boolean): String {
        refreshLink(online = false)
        val p = outbox.inflight() ?: return "queued"
        val gws = prefs.gatewayNumbers
        if (gws.isEmpty() || !SmsSender.canSend(ctx)) return "queued"
        if (!outbox.smsDue()) return "queued"                          // left by SMS already; receipt not due yet
        val hasItem = p.itemId != null || outbox.pendingItems().any { it.state == TeamOutbox.QUEUED }
        // Plain location by SMS only every few minutes (a text costs money and the gateway's time).
        val gap = if (synced.activeTasks.isNotEmpty()) SMS_GAP_ACTIVE_MS else SMS_GAP_IDLE_MS
        if (!hasItem && !urgent && System.currentTimeMillis() - prefs.lastSmsAt < gap) return "queued"
        if (outbox.inflightWentBySms()) prefs.gatewayIndex = prefs.gatewayIndex + 1      // no receipt: next gateway
        val gw = gws[prefs.gatewayIndex.mod(gws.size)]
        val text = TeamLogic.smsText(outbox.uplink(p, synced.v, battery()))
        val err = SmsSender.sendAll(ctx, gw, listOf(text), preferNumber = prefs.memberPhone)
        if (err.isNotEmpty()) {
            Log.w(TAG, "SMS to the gateway failed: $err")
            smsError = err; refreshLink(); return "queued"
        }
        smsError = null
        outbox.sentBySms()
        val now = System.currentTimeMillis()
        prefs.lastSmsAt = now; prefs.lastUpAt = now; prefs.lastUpVia = "sms"
        refreshLink()
        return "sms"
    }

    /** {a, n, v, s?}: `n` = seconds to the next fix (30 with an active task, 300 otherwise); `s` = new state. */
    private fun handleReply(o: JSONObject) {
        if (o.has("n")) prefs.nextPingS = o.optInt("n", prefs.nextPingS)
        o.optJSONObject("s")?.let {
            applyState(it.toString())
            prefs.etag = null                // the next sync fetches the body once, then 304s again
        }
    }

    private fun refuse(itemId: Long, text: String) {
        val item = outbox.items().firstOrNull { it.id == itemId }
        outbox.refused(itemId, text)
        val what = item?.let { if (it.kind == TeamOutbox.KIND_MSG) "Message" else TeamLogic.actionLabel(it.action) } ?: "Last action"
        _notices.tryEmit("$what not done: $text")
        refreshItems()
    }

    // ---------- SMS from the gateway ----------

    /** A text from a gateway number. True if it was ours to handle. */
    fun onSms(from: String, body: String): Boolean {
        if (prefs.gatewayNumbers.none { SmsSender.samePhone(from, it) }) return false
        val t = body.trim()
        when {
            t.startsWith(Wire.SMS_ACK_PREFIX) -> {
                val a = runCatching { Wire.parseAckSms(t) }.getOrNull() ?: return true
                if (outbox.receipt(a.seq)) prefs.lastReceiptAt = System.currentTimeMillis()
                refreshAll()
            }
            t.startsWith(Wire.SMS_ASSIGN_PREFIX) -> {
                val a = runCatching { Wire.parseAssignSms(t) }.getOrNull() ?: return true
                val now = System.currentTimeMillis()
                inbox = inbox.copy(stubs = inbox.stubs.filter { it.first.id != a.taskId } + (TeamLogic.stubTask(a, now) to now))
                writeFile(INBOX_FILE, inbox.toJson())
                // Always announce an assignment text (also a re-assignment of a task already in the list).
                Notify.text(ctx, "Rescue task assigned (SMS)", "${a.label.ifBlank { "Task ${a.taskId}" }} · ${a.people} ${if (a.people == 1) "person" else "people"} · priority ${a.priority}", a.taskId)
                prefs.notified = prefs.notified + "task:${a.taskId}"
                publish()
            }
            t.startsWith(Wire.SMS_MSG_PREFIX) -> {
                val m = runCatching { Wire.parseMsgSms(t) }.getOrNull() ?: return true
                if (TeamLogic.isRefusal(m)) {
                    val why = m.text.removePrefix("Not done:").trim()
                    outbox.latestBySms()?.let { refuse(it.id, why) } ?: _notices.tryEmit("Not done: $why")
                    Notify.text(ctx, "Not done", why, m.taskId)
                    refreshAll()
                    return true
                }
                val (task, msg) = TeamLogic.smsMsg(m, serverNowMs())
                // The server's notices by SMS ("Task 17: the person cannot see the team") are how a team with no
                // data learns of a reply: always announce them.
                if (msg.from == "system") Notify.text(ctx, if (task > 0) "Task $task" else "Command center", msg.text, task)
                if (inbox.msgs.none { it.first == task && it.second.id == msg.id }) {
                    inbox = inbox.copy(msgs = (inbox.msgs + (task to msg)).takeLast(100))
                    writeFile(INBOX_FILE, inbox.toJson())
                    publish()
                }
            }
            t.isNotBlank() -> Notify.text(ctx, "Command center (SMS)", t)
        }
        return true
    }

    // ---------- server clock ----------

    /** (server time ms, elapsedRealtime when read, replay speed). */
    @Volatile private var clockAnchor: Triple<Long, Long, Double>? = null

    /** Server time now: fixes, countdowns and "x min ago" all use it (the Michaung replay runs in Dec 2023). */
    fun serverNowMs(): Long {
        val a = clockAnchor ?: return System.currentTimeMillis()
        return a.first + ((SystemClock.elapsedRealtime() - a.second) * a.third).toLong()
    }

    private fun setClock(ms: Long, speed: Double) {
        if (ms <= 0) return
        clockAnchor = Triple(ms, SystemClock.elapsedRealtime(), if (speed.isNaN()) clockAnchor?.third ?: 1.0 else speed)
    }

    private fun fetchClock() = runCatching {
        val o = JSONObject(api.get("/api/ops/clock").body)
        setClock(timeMs(o.getString("now")), o.optDouble("speed", 1.0))
    }

    // ---------- status for the UI ----------

    data class LinkStatus(
        val online: Boolean? = null,       // null = not tried yet
        val queued: Int = 0,               // fixes + actions / messages waiting
        val queuedItems: Int = 0,          // actions / messages waiting
        val lastUpAt: Long = 0, val lastUpVia: String = "",
        val lastSyncAt: Long = 0,
        val smsError: String? = null,
        val awaitingReceipt: Boolean = false,
        val receiptAt: Long = 0,
        val gateway: Boolean = false,      // an SMS gateway number is set
        val battery: Int? = null,
    ) {
        /** "online" | "sms" | "offline" | "unknown" for the link pill. */
        val mode: String get() = when {
            online == true -> "online"
            online == null -> "unknown"
            gateway -> "sms"
            else -> "offline"
        }
    }

    @Volatile private var smsError: String? = null

    private fun refreshItems() { _items.value = outbox.items() }

    private fun refreshAll() { refreshItems(); refreshLink() }

    private fun refreshLink(online: Boolean? = _link.value.online) {
        val pending = outbox.pendingItems()
        _link.value = LinkStatus(online, outbox.size(), pending.size, prefs.lastUpAt, prefs.lastUpVia, prefs.lastSyncAt,
            smsError, awaitingReceipt = pending.any { it.state == TeamOutbox.SMS }, receiptAt = prefs.lastReceiptAt,
            gateway = prefs.gatewayNumbers.isNotEmpty(), battery = battery())
    }

    fun battery(): Int? = runCatching {
        ctx.getSystemService(BatteryManager::class.java).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).takeIf { it in 0..100 }
    }.getOrNull()

    companion object {
        const val TAG = "SurakshaTeam"
        private const val STATE_FILE = "team_state.json"
        private const val INBOX_FILE = "team_sms_inbox.json"
        private const val DROPOFF_FILE = "team_dropoffs.json"
        private const val MAX_PACKETS_PER_FLUSH = 8
        private const val SEQ_JUMP = 1000L
        const val SMS_GAP_ACTIVE_MS = 5 * 60_000L       // the team's location by SMS: every 5 min on a task
        const val SMS_GAP_IDLE_MS = 30 * 60_000L        // ... every 30 min otherwise
    }
}
