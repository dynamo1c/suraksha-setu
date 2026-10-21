package org.surakshasetu.app.data

import android.content.Context
import android.os.BatteryManager
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.sms.SmsSender
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Uplink
import org.surakshasetu.app.wire.Wire
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Everything the app knows and every call it makes to the command center, in one place.
 * The screens only read the StateFlows below and call the functions.
 *
 * Order of trying for reports (docs/WIRE_PROTOCOL.md): data -> SMS to the gateway phone -> keep queued.
 * Everything the screens show is also saved to a file, so a phone with no network still shows the
 * last outlook, map layers and family list.
 */
class Repo(private val ctx: Context) {
    val prefs = Prefs(ctx)
    private val api = Api({ prefs.serverUrl }, { prefs.token }, onClock = { ms, speed -> setClock(ms, speed) })
    val queue = UplinkQueue(File(ctx.filesDir, "uplink_queue.json"))
    private val sendLock = Mutex()

    private fun file(name: String) = File(ctx.filesDir, name)
    private fun readFile(name: String): String? = runCatching { file(name).readText() }.getOrNull()
    private fun writeFile(name: String, text: String) = runCatching { file(name).writeText(text) }

    private val _state = MutableStateFlow(prefs.stateJson?.let { runCatching { SyncState.parse(it) }.getOrNull() } ?: SyncState.EMPTY)
    val state: StateFlow<SyncState> = _state.asStateFlow()

    private val _smsRoute = MutableStateFlow(prefs.smsRouteJson?.let { runCatching { SmsRoute.parse(it) }.getOrNull() })
    val smsRoute: StateFlow<SmsRoute?> = _smsRoute.asStateFlow()

    private val _link = MutableStateFlow(LinkStatus())
    val link: StateFlow<LinkStatus> = _link.asStateFlow()

    private val _registered = MutableStateFlow(prefs.token != null)
    val registered: StateFlow<Boolean> = _registered.asStateFlow()

    private val _onboarded = MutableStateFlow(prefs.onboarded)
    val onboarded: StateFlow<Boolean> = _onboarded.asStateFlow()

    private val _outlook = MutableStateFlow(readFile("outlook.json")?.let { runCatching { Outlook.parse(it) }.getOrNull() })
    val outlook: StateFlow<Outlook?> = _outlook.asStateFlow()

    private val _area = MutableStateFlow(readFile("area.json")?.let { runCatching { Area.parse(it) }.getOrNull() } ?: Area.EMPTY)
    val area: StateFlow<Area> = _area.asStateFlow()

    private val _family = MutableStateFlow(readFile("family.json")?.let { runCatching { Family.parse(it) }.getOrNull() })
    val family: StateFlow<Family?> = _family.asStateFlow()

    /** Raw /api/live/overview (weather grid + gauges) for the map's weather field. */
    private val _overview = MutableStateFlow(readFile("overview.json")?.let { runCatching { JSONObject(it) }.getOrNull() })
    val overview: StateFlow<JSONObject?> = _overview.asStateFlow()

    private val _hospitals = MutableStateFlow<List<AreaPoint>>(emptyList())
    val hospitals: StateFlow<List<AreaPoint>> = _hospitals.asStateFlow()

    private val _shelters = MutableStateFlow(loadPackShelters())
    val shelters: StateFlow<List<PackShelter>> = _shelters.asStateFlow()

    /** Last known position for local-only use (outlook, map centre). Never sent outside an emergency. */
    private val _here = MutableStateFlow<Pair<Double, Double>?>(null)
    val here: StateFlow<Pair<Double, Double>?> = _here.asStateFlow()

    // ---------- my rescue (docs/RESCUE_CONTRACT.md, data/Rescue.kt) ----------

    /** SMS status / messages since the last synced state + my messages still on their way. */
    private var overlay = RescueOverlay.parse(prefs.rescueOverlayJson)
    private val _rescue = MutableStateFlow(mergeRescue(_state.value.rescue, overlay, prefs.rescueAnswered))
    /** My rescue as the screens show it: synced state, SMS updates on top, my pending messages. */
    val rescue: StateFlow<Rescue?> = _rescue.asStateFlow()

    /** Answers the server refused ("too late to cancel: tell the team in a message"), shown once. */
    private val _refusals = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val refusals: SharedFlow<String> = _refusals

    private fun setOverlay(o: RescueOverlay) { overlay = o; prefs.rescueOverlayJson = o.toJson(); recomputeRescue() }

    @Synchronized private fun recomputeRescue() {
        val old = _rescue.value
        val raw = mergeRescue(_state.value.rescue, overlay, null)
        // The server (or an SMS) shows no open question any more: my answer arrived, forget it.
        if (raw?.question == null && prefs.rescueAnswered != null) prefs.rescueAnswered = null
        val new = mergeRescue(_state.value.rescue, overlay, prefs.rescueAnswered)
        _rescue.value = new
        if (new != null && new.status in FINAL_SHOWN && old?.status != new.status) prefs.helpActive = false
        notifyRescue(old, new)
    }

    /** Notifications: a team assigned / on the way / here, a question, a closed rescue, a new message. */
    private fun notifyRescue(old: Rescue?, new: Rescue?) {
        if (new == null) return
        val key = "${new.id}:${new.status}:${new.team}:${new.question}"
        if (key != prefs.rescueNotified && (old?.id != new.id || old.status != new.status || old.team != new.team || old.question != new.question)) {
            prefs.rescueNotified = key
            val team = new.team ?: "A rescue team"
            val away = new.distanceM?.let { " · ${if (it >= 1000) "%.1f km".format(it / 1000.0) else "$it m"} away" } ?: ""
            when {
                new.question == "confirm" -> Notifier.rescue(ctx, "Have you been rescued?", "$team marked you rescued. Open the app and answer Yes or No.")
                new.question == "see_team" -> Notifier.rescue(ctx, "Can you see the rescue team?", "$team is at your location. Open the app and answer.")
                else -> when (new.status) {
                    "open" -> if (!prefs.helpActive && !new.sweep) Notifier.rescue(ctx, "A rescue team will check on you", "You are inside a danger zone. Open the app: I'M SAFE or NEED HELP.")
                        else if (!prefs.helpActive) Notifier.rescue(ctx, "You are inside a flood danger zone", "Rescue teams will sweep this area. Go to your shelter if it is safe; trapped? Press NEED HELP.")
                        else Notifier.rescue(ctx, "Help request received", "The command center has your request. A team will be assigned.")
                    "assigned" -> Notifier.rescue(ctx, "Rescue team assigned", "$team${new.teamKind?.let { " ($it)" } ?: ""} is coming for you$away.")
                    "en_route" -> Notifier.rescue(ctx, "Rescue team on the way", "$team is on the way$away.")
                    "on_scene" -> Notifier.rescue(ctx, "Rescue team has arrived", "$team is at your location. Make yourself seen and heard.")
                    "searching" -> Notifier.rescue(ctx, "The team is searching for you", "$team cannot see you. Shout, wave a light, or reply in the app.")
                    "closed" -> Notifier.rescue(ctx, "Rescue complete", "You are marked safe. Stay with the team or go to your shelter.")
                    "dismissed" -> Notifier.rescue(ctx, "Help request closed", "The team found no one at your location. Press NEED HELP again if you still need help.")
                    "cancelled" -> Notifier.rescue(ctx, "Help request cancelled", "If you need help again, press NEED HELP.")
                }
            }
        }
        val m = new.messages.lastOrNull { (it.from == "team" || it.from == "cc") && it.id > prefs.rescueMsgNotified }
        if (m != null) {
            prefs.rescueMsgNotified = m.id
            Notifier.rescueMessage(ctx, m.name.ifBlank { if (m.from == "team") "Rescue team" else "Command center" }, m.text)
        }
    }

    // ---------- evacuation orders, broadcasts, shelter jobs (need data; SMS copies come as plain texts) ----------

    private fun notifyOrders(s: SyncState) {
        s.evac?.let { e ->
            val key = "${e.id}:${e.level}"
            if (key != prefs.evacNotified) {
                prefs.evacNotified = key
                Notifier.evacuation(ctx, if (e.evacuate) "EVACUATE: ${e.zone}" else "PREPARE TO LEAVE: ${e.zone}", e.message)
            }
        }
        s.broadcasts.firstOrNull()?.let { b ->
            if (b.id > prefs.broadcastNotified) {
                prefs.broadcastNotified = b.id
                Notifier.broadcast(ctx, b.level, b.text)
            }
        }
        s.roles.firstOrNull { it.asked }?.let { r ->
            if (r.id > prefs.roleNotified) {
                prefs.roleNotified = r.id
                Notifier.shelterJob(ctx, r.label)
            }
        }
    }

    /** The server's own words ("already declined") from an error answer. */
    private fun detail(e: Api.HttpError): String =
        runCatching { JSONObject(e.message!!.substringAfter(": ")).optString("detail") }.getOrNull()?.takeIf { it.isNotBlank() } ?: (e.message ?: "Failed")

    /** The app showed this broadcast: the command center counts it as seen. */
    suspend fun broadcastSeen(id: Long) = withContext(Dispatchers.IO) {
        runCatching { api.postJson("/api/citizens/broadcasts/$id/seen", "{}") }.isSuccess
    }

    /** Answer the shelter desk: will I do this job? Returns an error text or null. */
    suspend fun answerRole(id: Long, accept: Boolean): String? = withContext(Dispatchers.IO) {
        try { api.postJson("/api/citizens/roles/$id", JSONObject().put("accept", accept).toString()); sync(); null }
        catch (e: Api.HttpError) { detail(e) } catch (e: IOException) { "No network: tell the desk instead." }
    }

    suspend fun checkout(): String? = withContext(Dispatchers.IO) {
        try { api.postJson("/api/citizens/checkout", "{}"); prefs.reachedShelter = 0; sync(); null }
        catch (e: Api.HttpError) { detail(e) } catch (e: IOException) { "No network: tell the desk you are leaving." }
    }

    suspend fun shelterRequest(kind: String, text: String): String? = withContext(Dispatchers.IO) {
        try { api.postJson("/api/citizens/shelter-requests", JSONObject().put("kind", kind).put("text", text.trim()).toString()); null }
        catch (e: Api.HttpError) { detail(e) } catch (e: IOException) { "No network: tell the desk instead." }
    }

    /** My skills (null when the server cannot be reached). */
    suspend fun mySkills(): Pair<List<String>, Boolean>? = withContext(Dispatchers.IO) {
        runCatching {
            val o = JSONObject(api.get("/api/citizens/skills").body)
            o.optJSONArray("skills").strings() to o.optBoolean("volunteer")
        }.getOrNull()
    }

    suspend fun saveSkills(skills: List<String>, volunteer: Boolean): Boolean = withContext(Dispatchers.IO) {
        runCatching { api.putJson("/api/citizens/skills", JSONObject().put("skills", JSONArray(skills)).put("volunteer", volunteer).toString()) }.isSuccess
    }

    /** What the server holds about me (raw JSON for the Settings screen), null offline. */
    suspend fun myData(): JSONObject? = withContext(Dispatchers.IO) { runCatching { JSONObject(api.get("/api/citizens/my-data").body) }.getOrNull() }

    /** Right to erasure: delete my account and all its data on the server, then this phone's copy. */
    suspend fun deleteMe(): String? = withContext(Dispatchers.IO) {
        try {
            api.delete("/api/citizens/me")
            queue.clear(); prefs.forgetRegistration(); prefs.token = null
            listOf("outlook.json", "area.json", "family.json", "offline_pack.json").forEach { runCatching { file(it).delete() } }
            _registered.value = false; _onboarded.value = false
            null
        } catch (e: Api.HttpError) { detail(e) } catch (e: IOException) { "No network: try again when you are online." }
    }

    /** Answer the team's question / cancel the help request. Wire REPLY over data, else SMS. */
    suspend fun rescueReply(kind: Int, reason: Int = 0, people: Int = 0, note: String = ""): String {
        val r = _rescue.value
        r?.question?.let { prefs.rescueAnswered = "${r.id}:$it" }
        queue.markReply(kind, reason, people, r?.id ?: 0, note.trim())
        recomputeRescue()
        return sent(flush(urgent = true))
    }

    /** A message for my rescue's thread (team + command center read it). */
    suspend fun rescueMessage(text: String): String {
        val t = text.trim().take(MSG_MAX)
        if (t.isEmpty()) return "nothing"
        queue.markMsg(t, _rescue.value?.id ?: 0)
        val now = serverNowMs()
        setOverlay(overlay.copy(mine = overlay.mine + RescueMsg(-now, "me", prefs.name, t, now, pending = true, taskId = _rescue.value?.id ?: 0)))
        return sent(flush(urgent = true))
    }

    /** Called after every state change (TrackingService / offline map / notifications react to it). */
    var onStateChanged: ((old: SyncState, new: SyncState) -> Unit)? = null

    init { refreshLink() }

    // ---------- registration ----------

    data class RegisterForm(
        val name: String, val phone: String, val age: Int?, val gender: String?,
        val bloodGroup: String?, val medicalNotes: String, val address: String, val pincode: String?,
        val contactName: String, val contactPhone: String,
        val homeLat: Double?, val homeLon: Double?,
        val elderly: Int = 0, val disabled: Int = 0, val pregnant: Int = 0,
        val skills: List<String> = emptyList(), val volunteer: Boolean = false,
    )

    suspend fun register(f: RegisterForm): String? = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("name", f.name.trim()).put("phone", f.phone.trim()).put("language", "en")
            .put("elderly", f.elderly).put("disabled", f.disabled).put("pregnant", f.pregnant)
            .put("smartphone", true).put("consent", true).put("create_group", true)
            .put("group_name", "${f.name.trim()}'s family").put("relation", "self")
        f.age?.let { body.put("age", it) }
        f.gender?.let { body.put("gender", it) }
        f.bloodGroup?.let { body.put("blood_group", it) }
        f.medicalNotes.trim().takeIf { it.isNotEmpty() }?.let { body.put("medical_notes", it) }
        f.address.trim().takeIf { it.isNotEmpty() }?.let { body.put("address", it) }
        f.pincode?.trim()?.takeIf { it.length == 6 }?.let { body.put("home_pincode", it) }
        f.contactName.trim().takeIf { it.isNotEmpty() }?.let { body.put("emergency_contact_name", it) }
        f.contactPhone.trim().takeIf { it.length == 10 }?.let { body.put("emergency_contact_phone", it) }
        if (f.homeLat != null && f.homeLon != null) body.put("home_lat", f.homeLat).put("home_lon", f.homeLon)
        if (f.skills.isNotEmpty()) body.put("skills", JSONArray(f.skills))
        body.put("volunteer", f.volunteer)
        try {
            val r = JSONObject(api.postJson("/api/citizens/register", body.toString()).body)
            if (prefs.phone != f.phone) { prefs.forgetRegistration(); queue.clear() }
            prefs.token = r.getString("token")
            prefs.citizenId = r.getLong("citizen_id")
            prefs.groupCode = r.str("group_code")
            prefs.name = f.name.trim(); prefs.phone = f.phone.trim()
            if (f.homeLat != null && f.homeLon != null) { prefs.homeLat = f.homeLat; prefs.homeLon = f.homeLon }
            _registered.value = true
            sync()
            null
        } catch (e: Api.HttpError) {
            if (e.code == 422) "Please check the phone numbers (10 digits, starting 6-9) and the PIN code (6 digits)." else e.message
        } catch (e: IOException) {
            "Cannot reach the command center at ${prefs.serverUrl}. Check the address (Settings) and the network."
        }
    }

    fun finishOnboarding() { prefs.onboarded = true; _onboarded.value = true }

    /** Server said 401: our token is unknown (e.g. the demo database was reset). Register again. */
    private fun registrationLost() {
        prefs.token = null
        prefs.onboarded = false
        _registered.value = false
        _onboarded.value = false
    }

    // ---------- family ----------

    suspend fun fetchFamily(): Boolean = withContext(Dispatchers.IO) {
        if (prefs.token == null) return@withContext false
        try {
            val body = api.get("/api/citizens/family").body
            writeFile("family.json", body)
            val f = Family.parse(body)
            prefs.groupCode = f.code
            _family.value = f
            refreshLink(); true
        } catch (e: IOException) { if (e is Api.HttpError && e.code == 401) registrationLost(); false }
    }

    suspend fun joinFamily(code: String): String? = withContext(Dispatchers.IO) {
        try {
            val r = JSONObject(api.postJson("/api/citizens/group/join/${code.trim().uppercase()}", "{}").body)
            prefs.groupCode = r.optString("group_code"); fetchFamily(); null
        } catch (e: Api.HttpError) { if (e.code == 404) "No family with that code. Check the 6 letters." else e.message }
        catch (e: IOException) { "No connection. Try again when you have network." }
    }

    suspend fun addMember(name: String, phone: String, age: Int?, relation: String): String? = withContext(Dispatchers.IO) {
        val body = JSONObject().put("name", name.trim()).put("phone", phone.trim()).put("relation", relation)
        age?.let { body.put("age", it) }
        try {
            api.postJson("/api/citizens/family/members", body.toString()); fetchFamily(); null
        } catch (e: Api.HttpError) {
            when (e.code) { 409 -> "This phone number is already registered."; 422 -> "Check the phone number (10 digits)."; else -> e.message }
        } catch (e: IOException) { "No connection. Try again when you have network." }
    }

    suspend fun removeMember(id: Long): Boolean = withContext(Dispatchers.IO) {
        try { api.delete("/api/citizens/family/members/$id"); fetchFamily() } catch (e: IOException) { false }
    }

    // ---------- outlook, map layers, weather grid ----------

    fun setHere(lat: Double, lon: Double) { _here.value = lat to lon }

    /**
     * Is this phone part of the emergency? Decided HERE, from the phone's own position (or home pin)
     * against the boundary the server sent; the position never leaves the phone for this. Inside or
     * within the margin, already given a shelter, alerted by SMS, or position / boundary unknown =
     * yes (a false alarm is better than a missed one).
     */
    fun inArea(s: SyncState = _state.value, at: Pair<Double, Double>? = place()): Boolean {
        val e = s.emergency ?: return false
        if (s.shelter != null || s.fromSms || e.zone.size < 3 || at == null) return true
        return insideOrNear(at.first, at.second, e.zone, e.marginM)
    }

    /** Where "my area" is: the phone's position if known, else the home pin. */
    fun place(): Pair<Double, Double>? = _here.value ?: if (prefs.hasHome) prefs.homeLat to prefs.homeLon else null

    private var outlookEtag: String? = null

    suspend fun fetchOutlook(): Boolean = withContext(Dispatchers.IO) {
        val (lat, lon) = place() ?: return@withContext false
        try {
            val r = api.get("/api/citizens/outlook?lat=${"%.2f".format(java.util.Locale.US, lat)}&lon=${"%.2f".format(java.util.Locale.US, lon)}",
                outlookEtag)
            if (r.code == 200) {
                outlookEtag = r.etag
                writeFile("outlook.json", r.body)
                _outlook.value = Outlook.parse(r.body)
            }
            refreshLink(online = true); true
        } catch (e: IOException) { refreshLink(online = false); false }
    }

    private var areaEtag: String? = null

    suspend fun fetchArea(rKm: Int = 15): Boolean = withContext(Dispatchers.IO) {
        val (lat, lon) = place() ?: return@withContext false
        try {
            val r = api.get("/api/citizens/area?lat=${"%.2f".format(java.util.Locale.US, lat)}&lon=${"%.2f".format(java.util.Locale.US, lon)}&r_km=$rKm",
                areaEtag)
            if (r.code == 200) {
                areaEtag = r.etag
                writeFile("area.json", r.body)
                _area.value = Area.parse(r.body)
            }
            true
        } catch (e: IOException) { false }
    }

    private var overviewEtag: String? = null

    suspend fun fetchOverview(): Boolean = withContext(Dispatchers.IO) {
        try {
            val r = api.get("/api/live/overview", overviewEtag, 30_000)
            if (r.code == 200) {
                overviewEtag = r.etag
                writeFile("overview.json", r.body)
                _overview.value = JSONObject(r.body)
            }
            true
        } catch (e: Exception) { false }
    }

    /** Hospitals and clinics around a place (map layer). */
    suspend fun fetchHospitals(lat: Double, lon: Double, dDeg: Double = 0.15): Boolean = withContext(Dispatchers.IO) {
        try {
            val bbox = URLEncoder.encode("%.3f,%.3f,%.3f,%.3f".format(java.util.Locale.US, lon - dDeg, lat - dDeg, lon + dDeg, lat + dDeg), "UTF-8")
            val o = JSONObject(api.get("/api/facilities?bbox=$bbox&kinds=hospital,clinic&limit=150").body)
            _hospitals.value = o.optJSONArray("facilities").objects().mapNotNull {
                val la = it.num("lat") ?: return@mapNotNull null; val lo = it.num("lon") ?: return@mapNotNull null
                AreaPoint(it.optString("name").ifBlank { "Hospital" }, la, lo, it.optString("kind"))
            }
            true
        } catch (e: Exception) { false }
    }

    // ---------- downlink: state sync ----------

    /** GET /api/citizens/sync with If-None-Match: an unchanged state costs a bodiless 304. */
    suspend fun sync(): Boolean = withContext(Dispatchers.IO) {
        if (prefs.token == null) return@withContext false
        try {
            if (clockAnchor == null || SystemClock.elapsedRealtime() - clockAnchor!!.second > 10 * 60_000L) fetchClock()
            val r = api.get("/api/citizens/sync", prefs.etag)
            if (r.code == 200) { applyState(r.body); prefs.etag = r.etag }
            onSynced()
            prefs.lastSyncAt = System.currentTimeMillis()
            refreshLink(online = true)
            true
        } catch (e: Api.HttpError) {
            if (e.code == 401) registrationLost()
            refreshLink(online = false); false
        } catch (e: IOException) {
            refreshLink(online = false); false
        }
    }

    /**
     * Long-poll: the server holds the request until this phone's state changes (an emergency is
     * declared, a reroute ...) or [waitS] pass. Called in a loop while the app is open: the switch to
     * emergency mode takes about a second, with no push service. Returns false on network trouble.
     */
    suspend fun longPoll(waitS: Int = 50): Boolean = withContext(Dispatchers.IO) {
        if (prefs.token == null) return@withContext false
        try {
            val r = api.get("/api/citizens/sync?wait=$waitS&v=${_state.value.v}", prefs.etag, (waitS + 15) * 1000)
            if (r.code == 200) { applyState(r.body); prefs.etag = r.etag }
            onSynced()
            prefs.lastSyncAt = System.currentTimeMillis()
            refreshLink(online = true); true
        } catch (e: Api.HttpError) {
            if (e.code == 401) registrationLost()
            refreshLink(online = false); false
        } catch (e: IOException) { refreshLink(online = false); false }
    }

    /**
     * The server answered (new state or 304 = unchanged): what it says is current, so a route or rescue
     * status that came by SMS earlier is replaced by the synced one (an SMS is only a copy of it).
     */
    private fun onSynced() {
        if (_smsRoute.value != null && _state.value.route != null) clearSmsRoute()
        if (overlay.task != null || overlay.smsMsgs.isNotEmpty()) setOverlay(overlay.copy(task = null, smsMsgs = emptyList()))
    }

    /**
     * A help request belongs to one emergency: when the phone sees a different one (a new
     * declaration, or the emergency ended), the "help sent" chip and the old rescue card go.
     */
    private fun forgetHelpIfNewEmergency(old: SyncState, new: SyncState) {
        val was = old.emergency?.id ?: return
        if (new.emergency?.id == was) return
        prefs.helpActive = false; prefs.helpSentAt = 0; prefs.helpSupersedes = 0; prefs.rescueAnswered = null
        overlay = RescueOverlay.parse(null); prefs.rescueOverlayJson = overlay.toJson()
    }

    private fun applyState(json: String) {
        val new = runCatching { SyncState.parse(json) }.getOrElse { Log.w(TAG, "bad state", it); return }
        val old = _state.value
        prefs.stateJson = json
        forgetHelpIfNewEmergency(old, new)
        _state.value = new
        notifyOrders(new)
        // The server's state is the truth: SMS status / messages are in it now; my messages it shows are delivered.
        val now = serverNowMs()
        setOverlay(overlay.copy(task = null, smsMsgs = emptyList(), mine = overlay.mine.filter { m ->
            now - m.atMs < 3600_000 && new.rescue?.messages?.none { it.from == "me" && it.text == m.text } != false
        }))
        // A newer synced route replaces a route that came by SMS.
        if (new.route != null && new.route.polyline != old.route?.polyline) clearSmsRoute()
        onStateChanged?.invoke(old, new)
    }

    // ---------- server clock (the demo replays Cyclone Michaung, Dec 2023) ----------

    /** (server time ms, elapsedRealtime ms when read, replay speed). */
    @Volatile private var clockAnchor: Triple<Long, Long, Double>? = null

    /**
     * Fixes are stamped in SERVER time: during a replay the command center's clock is in Dec 2023
     * (and runs at `speed`), and in live mode this also corrects a phone with a wrong clock.
     */
    fun serverNowMs(): Long {
        val a = clockAnchor ?: return System.currentTimeMillis()
        return a.first + ((SystemClock.elapsedRealtime() - a.second) * a.third).toLong()
    }

    private fun fetchClock() = runCatching {
        val o = JSONObject(api.get("/api/ops/clock").body)
        val ms = java.time.OffsetDateTime.parse(o.getString("now")).toInstant().toEpochMilli()
        setClock(ms, o.optDouble("speed", 1.0))
    }

    /** From /api/ops/clock or any answer's X-Clock header (the demo can jump the replay clock hours ahead). */
    private fun setClock(ms: Long, speed: Double) {
        if (ms <= 0) return
        clockAnchor = Triple(ms, SystemClock.elapsedRealtime(), if (speed.isNaN()) clockAnchor?.third ?: 1.0 else speed)
    }

    // ---------- uplink: fixes + SOS / SAFE / reached / report ----------

    /** Called by TrackingService. Fixes are queued ONLY during a declared emergency (privacy by design). */
    fun addFix(f: Fix) {
        prefs.lastFixJson = JSONArray().put(f.atMs).put(f.lat).put(f.lon).toString()
        _here.value = f.lat to f.lon
        if (_state.value.tracking) queue.addFix(f)
        refreshLink()
    }

    fun lastFix(): Fix? = prefs.lastFixJson?.let {
        runCatching { val a = JSONArray(it); Fix(a.getLong(0), a.getDouble(1), a.getDouble(2)) }.getOrNull()
    }

    /** Each returns how it left the phone: "data", "sms" or "queued". */
    suspend fun help(what: String, people: Int, note: String): String {
        // e.g. "[trapped] 3 people · water rising" (the NOTE field, max 120 bytes)
        val text = buildString {
            append("[").append(what).append("]")
            if (people > 0) append(" ").append(people).append(if (people == 1) " person" else " people")
            if (note.isNotBlank()) append(" · ").append(note.trim())
        }
        queue.markSos(text)
        return sent(flush(urgent = true))
    }

    suspend fun safe(): String { queue.markSafe(); return sent(flush(urgent = true)) }

    suspend fun reached(shelterId: Long): String {
        prefs.reachedShelter = shelterId
        queue.markAtShelter(shelterId); return sent(flush(urgent = true))
    }

    /** "I see a flooded road ..." [kind] = Wire.REPORT_KINDS code. Location = the newest fix. */
    suspend fun report(kind: Int, people: Int, note: String): String {
        queue.markReport(kind, people, note.trim())
        return sent(flush(urgent = true))
    }

    private fun sent(via: String) = if (queue.hasFlags()) "queued" else if (via == "nothing") prefs.lastUpVia else via

    /**
     * Send what is queued: Wire v1 over data; if that fails, the same packet as "S2 ..." SMS to the
     * gateway phone (at once for SOS/SAFE/reached/report, otherwise at most every [SMS_GAP_MS]); else
     * keep it. Returns how it went out: "data", "sms", "queued" or "nothing".
     */
    suspend fun flush(urgent: Boolean = false): String = withContext(Dispatchers.IO) {
        sendLock.withLock {
            if (prefs.token == null) return@withLock "queued"
            // A help / safe text got no receipt in time: send it again, to the next gateway number.
            if (queue.retryUnreceipted()) {
                prefs.gatewayIndex = prefs.gatewayIndex + 1
                Log.i(TAG, "no SMS receipt: resending via gateway #${prefs.gatewayIndex}")
            }
            var via = "nothing"
            var dataDown = false
            for (i in 0 until 4) {                        // a few packets at most per call
                val u = queue.packet(_state.value.v, battery()) { (prefs.lastSeq + 1).also { prefs.lastSeq = it } }
                    ?: return@withLock via
                if (!dataDown) try {
                    val r = api.postBytes("/api/citizens/up", Wire.encodeUplink(u))
                    handleReply(JSONObject(r.body))
                    queue.ack(u.seq)
                    prefs.lastUpAt = System.currentTimeMillis(); prefs.lastUpVia = "data"
                    via = "data"
                    refreshLink(online = true)
                    continue
                } catch (e: Api.HttpError) {
                    when {
                        e.code == 401 -> { registrationLost(); return@withLock "queued" }
                        e.code in 400..499 -> { queue.ack(u.seq); continue }   // a packet the server rejects will never pass: drop it
                        else -> dataDown = true                                // 5xx: server trouble, try SMS
                    }
                } catch (e: IOException) {
                    dataDown = true
                }
                // No data: this packet by SMS, then the next one (an SOS must not wait behind older fixes).
                val r = trySms(u, urgent)
                if (r != "sms") return@withLock if (via == "sms") "sms" else r
                via = "sms"
            }
            via
        }
    }

    private suspend fun trySms(u: Uplink, urgent: Boolean): String {
        refreshLink(online = false)
        val gws = prefs.gatewayNumbers
        val gw = if (gws.isEmpty()) "" else gws[prefs.gatewayIndex.mod(gws.size)]
        val due = urgent || queue.hasFlags() || System.currentTimeMillis() - prefs.lastSmsAt >= SMS_GAP_MS
        if (gw.isBlank() || !due || !SmsSender.canSend(ctx)) return "queued"
        // The newest 60 fixes at most (~4 SMS): rescue teams need where the person is now.
        val texts = Wire.uplinkSms(u.copy(fixes = u.fixes.sortedBy { it.atMs }.takeLast(60)))
        // Wait for the network's answer: a text that never left must stay queued (and be shown), not vanish.
        val err = SmsSender.sendAll(ctx, gw, texts, preferNumber = prefs.phone)
        prefs.lastSeq = maxOf(prefs.lastSeq, u.seq + texts.size - 1)   // each text used its own seq (resends keep them)
        if (err.isNotEmpty()) {
            Log.w(TAG, "SMS to the gateway failed: $err")
            smsError = err
            refreshLink()
            return "queued"
        }
        smsError = null
        queue.sentBySms()
        val now = System.currentTimeMillis()
        prefs.lastSmsAt = now; prefs.lastUpAt = now; prefs.lastUpVia = "sms"
        refreshLink()
        return "sms"
    }

    /** Reply to an uplink: {a: acked seq, n: seconds to next fix, v: state version, s?: new state}. */
    private fun handleReply(o: JSONObject) {
        prefs.nextPingS = o.optInt("n", prefs.nextPingS)
        // Refused answers / messages ("too late to cancel ..."): show them, and ask the question again.
        o.optJSONArray("e")?.strings()?.filter { it.isNotBlank() }?.takeIf { it.isNotEmpty() }?.let { errs ->
            prefs.rescueAnswered = null
            recomputeRescue()
            errs.forEach { _refusals.tryEmit(it) }
        }
        o.optJSONObject("s")?.let {
            applyState(it.toString())
            prefs.etag = null                 // the next sync fetches the body once, then 304s again
        }
    }

    // ---------- SMS from the gateway: "S2R" route, "S2E" emergency ----------

    /** "S2A ...": the server got our SMS packet (help / safe / arrived / report). */
    fun onAckSms(text: String): Boolean {
        val a = runCatching { Wire.parseAckSms(text.trim()) }.getOrElse { return false }
        if (queue.receipt(a.seq) || a.seq >= prefs.lastSeq - 8) prefs.lastReceiptAt = System.currentTimeMillis()
        // My messages the receipt covered: delivered (no longer "sending..."), until the synced state shows them.
        if (a.flags and Wire.F_MSG != 0) {
            val waiting = queue.undeliveredMsgs()
            val (left, done) = overlay.mine.partition { it.text in waiting }
            if (done.isNotEmpty()) setOverlay(overlay.copy(mine = left, smsMsgs = overlay.smsMsgs + done.map { it.copy(pending = false) }))
        }
        refreshLink()
        return true
    }

    /** A one-SMS route update sent by the gateway phone. */
    fun onRouteSms(text: String): Boolean {
        val r = runCatching { Wire.parseRouteSms(text.trim()) }.getOrElse { return false }
        val first = _smsRoute.value == null && _state.value.shelter == null
        val sr = SmsRoute(r.shelterId, r.distanceM, r.reason, Wire.encodePolyline(r.coords), System.currentTimeMillis())
        prefs.smsRouteJson = sr.toJson()
        _smsRoute.value = sr
        // Never the old shelter's name for a new shelter: the saved list, else the name from the gateway's text.
        val shelter = _shelters.value.firstOrNull { it.id == r.shelterId }?.name
            ?: _state.value.shelter?.takeIf { it.id == r.shelterId }?.name ?: prefs.smsShelterName ?: "a new shelter"
        val km = "%.1f".format(r.distanceM / 1000.0)
        Notifier.notice(ctx, if (first) "YOUR SHELTER: $shelter, $km km. Follow the route on the map."
                             else "ROUTE CHANGED (${r.reason}). New route to $shelter: $km km.")
        return true
    }

    /**
     * "S2E ...": an emergency was declared and this phone may have no data. Switch to emergency mode
     * now (tracking on); the next sync that gets through replaces this with the server's full state.
     */
    fun onEmergencySms(text: String): Boolean {
        val e = runCatching { Wire.parseEmergencySms(text.trim()) }.getOrElse { return false }
        val old = _state.value
        if (old.tracking && old.emergency?.id == e.emergencyId) return true
        // v = 0: the next sync / long-poll that gets through returns the server's full state at once.
        val new = old.copy(tracking = true, emergency = Emergency(e.emergencyId, e.name, e.kind), fromSms = true, v = 0)
        forgetHelpIfNewEmergency(old, new)
        prefs.etag = null
        _state.value = new
        onStateChanged?.invoke(old, new)
        return true
    }

    /**
     * "S2X ...": the emergency is over (or switched off). A phone on SMS only would otherwise stay in
     * emergency mode, tracking. Back to normal mode; the next sync that gets through confirms it.
     */
    fun onEmergencyEndSms(text: String): Boolean {
        val id = runCatching { Wire.parseEndSms(text.trim()) }.getOrElse { return false }
        val old = _state.value
        val em = old.emergency ?: return true
        // One emergency at a time: "N is over" also ends an older one this phone missed the end of.
        if (em.id > id) return true
        val new = SyncState.EMPTY
        forgetHelpIfNewEmergency(old, new)
        clearSmsRoute()
        prefs.etag = null
        prefs.stateJson = null
        _state.value = new
        onStateChanged?.invoke(old, new)
        Notifier.emergencyOver(ctx, em.name)
        return true
    }

    /** "S2T ...": my rescue's status changed (team assigned, on the way, have you been rescued? ...). */
    fun onTaskSms(text: String): Boolean {
        val t = runCatching { Wire.parseTaskSms(text.trim()) }.getOrElse { return false }
        setOverlay(overlay.copy(task = t))
        return true
    }

    /** "S2M ...": a message in my rescue's thread from the team or the command center. */
    fun onMsgSms(text: String): Boolean {
        val m = runCatching { Wire.parseMsgSms(text.trim()) }.getOrElse { return false }
        val msg = RescueMsg(m.msgId, if (m.sender == "citizen") "me" else m.sender, m.name, m.text, serverNowMs(), taskId = m.taskId)
        // A message about a rescue this phone has not heard of yet: a team is on it.
        val task = overlay.task ?: if (_state.value.rescue?.id == m.taskId) null else
            org.surakshasetu.app.wire.TaskSms(m.taskId, "assigned", null, 0, if (m.sender == "team") m.name.substringBefore(" (") else "")
        setOverlay(overlay.copy(task = task, smsMsgs = (overlay.smsMsgs + msg).takeLast(20)))
        return true
    }

    /** A plain-text message from the gateway (e.g. "ROUTE CHANGED: ... is flooded"). */
    fun onGatewayText(text: String) {
        // "SHELTER CHANGED: ... Go to Ananda Bhavan, 530 m." / "... New route to X: 2.4 km": remember the
        // name, so a new shelter that is not in the saved offline list still shows by name.
        Regex("""(?:Go to|New route to) (.+?)(?:,|:) [\d.]+ (?:km|m)""").find(text)?.groupValues?.get(1)?.let {
            prefs.smsShelterName = it.trim()
        }
        Notifier.notice(ctx, text)
    }

    private fun clearSmsRoute() { prefs.smsRouteJson = null; _smsRoute.value = null }

    // ---------- offline pack ----------

    /** All open shelters, emergency contacts and the SMS gateway number, saved for zero-network use. */
    suspend fun fetchOfflinePack(): Boolean = withContext(Dispatchers.IO) {
        try {
            val body = api.get("/api/citizens/offline-pack").body
            writeFile("offline_pack.json", body)
            val o = JSONObject(body)
            o.str("sms_gateway")?.takeIf { prefs.gatewayNumber.isBlank() }?.let { prefs.gatewayNumber = it }
            _shelters.value = loadPackShelters()
            refreshLink()
            true
        } catch (e: IOException) { false }
    }

    fun hasOfflinePack() = file("offline_pack.json").exists()

    private fun loadPackShelters(): List<PackShelter> = runCatching {
        val a = JSONObject(file("offline_pack.json").readText()).getJSONArray("shelters")
        (0 until a.length()).map {
            val s = a.getJSONObject(it)
            PackShelter(s.getLong("id"), shelterName(s.optString("name")), s.getDouble("lat"), s.getDouble("lon"), s.str("phone"),
                s.optString("kind", "official"))
        }
    }.getOrDefault(emptyList())

    // ---------- status for the UI ----------

    data class LinkStatus(
        val online: Boolean? = null,       // null = not tried yet
        val queued: Int = 0,
        val lastUpAt: Long = 0, val lastUpVia: String = "",
        val lastSyncAt: Long = 0,
        val nextPingS: Int = 900,
        val groupCode: String? = null,
        val battery: Int? = null,
        val awaitingReceipt: Boolean = false,   // a help / safe SMS left, its "delivered" receipt has not come yet
        val smsError: String? = null,           // the last SMS did not leave the phone (no balance, no signal ...)
        val receiptAt: Long = 0,                // when the last SMS receipt arrived
    )

    private fun refreshLink(online: Boolean? = _link.value.online) {
        _link.value = LinkStatus(online, queue.size(), prefs.lastUpAt, prefs.lastUpVia, prefs.lastSyncAt,
            prefs.nextPingS, prefs.groupCode, battery(), awaitingReceipt = queue.awaitingReceipt(), smsError = smsError, receiptAt = prefs.lastReceiptAt)
    }

    @Volatile private var smsError: String? = null

    fun battery(): Int? = runCatching {
        ctx.getSystemService(BatteryManager::class.java).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            .takeIf { it in 0..100 }
    }.getOrNull()

    companion object {
        const val TAG = "SurakshaRepo"
        const val SMS_GAP_MS = 15 * 60_000L       // plain location reports by SMS at most every 15 min
        const val MSG_MAX = 100                   // a thread message (fits one SMS with the packet header)
        val FINAL_SHOWN = setOf("closed", "dismissed", "cancelled")

        /** Point in polygon ([lon, lat] ring), or within [marginM] of its edge (flat approximation, fine for a city). */
        fun insideOrNear(lat: Double, lon: Double, ring: List<DoubleArray>, marginM: Double): Boolean {
            var inside = false
            var j = ring.size - 1
            for (i in ring.indices) {
                val xi = ring[i][0]; val yi = ring[i][1]; val xj = ring[j][0]; val yj = ring[j][1]
                if ((yi > lat) != (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) inside = !inside
                j = i
            }
            if (inside) return true
            val kx = 111_320.0 * cos(Math.toRadians(lat)); val ky = 110_574.0
            var best = Double.MAX_VALUE
            for (i in ring.indices) {
                val a = ring[i]; val b = ring[(i + 1) % ring.size]
                val ax = (a[0] - lon) * kx; val ay = (a[1] - lat) * ky
                val dx = (b[0] - a[0]) * kx; val dy = (b[1] - a[1]) * ky
                val l2 = dx * dx + dy * dy
                val t = if (l2 == 0.0) 0.0 else ((-ax * dx - ay * dy) / l2).coerceIn(0.0, 1.0)
                best = minOf(best, kotlin.math.hypot(ax + t * dx, ay + t * dy))
            }
            return best <= marginM
        }

        fun distanceM(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
            val r = 6_371_000.0
            val dLat = Math.toRadians(lat2 - lat1); val dLon = Math.toRadians(lon2 - lon1)
            val a = sin(dLat / 2).pow(2) + cos(Math.toRadians(lat1)) * cos(Math.toRadians(lat2)) * sin(dLon / 2).pow(2)
            return 2 * r * asin(sqrt(a))
        }
    }
}
