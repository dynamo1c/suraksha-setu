package org.surakshasetu.app.rescue.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.AssignSms
import org.surakshasetu.app.wire.MsgSms
import org.surakshasetu.app.wire.Uplink
import org.surakshasetu.app.wire.Wire
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The team app's rules that do not need Android: SMS packet text, what the screens show while an
 * action is still on its way, and merging what came by SMS into the synced state. Unit-tested (JVM).
 */
object TeamLogic {

    /** Wire action codes (docs/RESCUE_CONTRACT.md). */
    const val A_ACCEPT = 1; const val A_EN_ROUTE = 2; const val A_ON_SCENE = 3; const val A_RESCUED = 4
    const val A_NOT_FOUND = 5; const val A_DISMISS = 6; const val A_CANT_REACH = 7; const val A_BACKUP = 8
    const val A_TEAM_SOS = 9; const val A_AVAILABLE = 10; const val A_OFF_DUTY = 11

    /**
     * One "S2 ..." text for a packet: ONE seq (a resend is the same text, so the server drops a copy).
     * Only the newest fixes ride along (where the team is now is what matters); the most that fit in
     * 160 characters, at least one. A long message may still need a 2-part SMS (the phone joins it).
     */
    fun smsText(u: Uplink): String {
        val fixes = u.fixes.sortedBy { it.atMs }
        fun text(k: Int) = Wire.SMS_UP_PREFIX + Wire.b64e(Wire.encodeUplink(u.copy(fixes = fixes.takeLast(k))))
        if (fixes.isEmpty()) return text(0)
        for (k in minOf(3, fixes.size) downTo 1) text(k).let { if (it.length <= Wire.SMS_MAX) return it }
        return text(1)
    }

    /** The status a task will have once [action] is applied (zone sweeps close at once on "rescued"). */
    fun statusAfter(action: Int, task: TeamTask): String? = when (action) {
        A_ACCEPT -> "assigned"
        A_EN_ROUTE -> "en_route"
        A_ON_SCENE -> "on_scene"
        A_RESCUED -> if (task.isZone) "closed" else "awaiting_confirm"
        A_NOT_FOUND -> "searching"
        A_DISMISS -> "dismissed"
        A_CANT_REACH -> "open"
        else -> null
    }

    /**
     * What the task screen shows: the server's status, or, while one of our actions for this task has
     * not reached the server yet, the status it will lead to (the buttons move on at once, offline too).
     * Returns (status, the pending item or null).
     */
    fun effectiveStatus(task: TeamTask, items: List<TeamOutbox.Item>): Pair<String, TeamOutbox.Item?> {
        val pending = items.lastOrNull { it.kind == TeamOutbox.KIND_ACTION && it.task == task.id && it.pending && statusAfter(it.action, task) != null }
            ?: return task.status to null
        return (statusAfter(pending.action, task) ?: task.status) to pending
    }

    /** True if the team already accepted this task (an accept item was made on this phone). */
    fun accepted(taskId: Long, items: List<TeamOutbox.Item>): Boolean =
        items.any { it.kind == TeamOutbox.KIND_ACTION && it.task == taskId && it.action == A_ACCEPT &&
            it.state != TeamOutbox.FAILED && it.state != TeamOutbox.RESENT }

    // ---------- what came by SMS ----------

    /** An "S2K" assignment as a task stub, shown until the next data sync brings the full task. */
    fun stubTask(a: AssignSms, receivedAtMs: Long): TeamTask = TeamTask(
        id = a.taskId, kind = a.kind, status = "assigned", priority = a.priority.toDouble(), lat = a.lat, lon = a.lon,
        label = a.label.ifBlank { "Task ${a.taskId}" }, households = 0, reasons = listOf("Assigned by SMS: details when data is back"),
        people = emptyList(), question = null, reply = null, dismissAllowed = false, messages = emptyList(),
        updatedAtMs = receivedAtMs, fromSms = true, peopleCount = a.people,
    )

    /**
     * Synced state + what arrived by SMS since. A stub task is shown only while the synced state does
     * not have that task and the state is OLDER than the text (a newer sync without it = reassigned).
     * SMS messages are added to their thread unless the synced thread already has that message id.
     */
    fun merge(state: TeamState, syncedAtMs: Long, inbox: SmsInbox): TeamState {
        val known = state.tasks.map { it.id }.toSet()
        val stubs = inbox.stubs.filter { (t, at) -> t.id !in known && at > syncedAtMs }.map { it.first }
        // An assignment text newer than the synced state for a task we already hold: it was (re)assigned since,
        // so it starts again from "assigned" (the old question no longer applies).
        val reassigned = inbox.stubs.filter { (t, at) -> t.id in known && at > syncedAtMs }.map { it.first.id }.toSet()
        fun withSms(taskId: Long, msgs: List<Msg>): List<Msg> {
            val ids = msgs.map { it.id }.toSet()
            val extra = inbox.msgs.filter { it.first == taskId && it.second.id !in ids }.map { it.second }
            return if (extra.isEmpty()) msgs else (msgs + extra).sortedBy { it.atMs }
        }
        return state.copy(
            tasks = (state.tasks.map { if (it.id in reassigned) it.copy(status = "assigned", question = null, dismissAllowed = false) else it } + stubs)
                .map { t -> t.copy(messages = withSms(t.id, t.messages)) },
            channel = withSms(0, state.channel),
        )
    }

    /**
     * A message from an "S2M" text, stamped with the phone's arrival time ([atMs], server time). The server's
     * own notices come as sender "cc" named "System", often with msg id 0 (not stored as a message): they
     * become "system" messages with a local negative id, so two of them never collide.
     */
    fun smsMsg(m: MsgSms, atMs: Long): Pair<Long, Msg> {
        val system = m.name == "System"
        val id = if (m.msgId > 0) m.msgId else -(atMs.coerceAtLeast(1) + (m.text.hashCode().toLong() and 0xFFFF))
        return m.taskId to Msg(id, if (system) "system" else m.sender, m.name, m.text, atMs, via = "sms")
    }

    /** An SMS refusal of our last action / message ("Not done: ..."). */
    fun isRefusal(m: MsgSms) = m.name == "System" && m.msgId == 0L && m.text.startsWith("Not done:")

    /**
     * May the team dismiss now? The server keeps dismiss_allowed out of the state version (it flips at the
     * deadline with nothing else changing), so the app decides from the question itself, the same rule as
     * core/rescue.dismiss_allowed: searching, "can you see the team?" asked, the deadline passed, and no
     * reply since the question. The server checks again when the action arrives.
     */
    fun dismissAllowed(t: TeamTask, nowMs: Long): Boolean {
        if (t.dismissAllowed) return true
        val q = t.question ?: return false
        return t.status == "searching" && q.kind == "see_team" && q.deadlineMs > 0 && nowMs >= q.deadlineMs &&
            (t.reply == null || t.reply.atMs < q.askedAtMs)
    }

    // ---------- notifications ----------

    /** Something to announce once. [key] goes into the "notified" set. */
    data class Event(val key: String, val kind: String, val title: String, val text: String, val taskId: Long)

    /**
     * Everything in [new] worth announcing: active assignments, citizen replies, messages from others
     * (the command center's channel messages are its alerts). The repo shows those whose [Event.key]
     * is not in its "notified" set; a message has the same key whether it came by SMS or by data, so
     * it is announced once.
     */
    fun events(new: TeamState): List<Event> {
        val out = ArrayList<Event>()
        for (t in new.tasks) {
            if (t.active) out += Event("task:${t.id}", "task", "New rescue task: ${t.label}",
                "${t.peopleCount} ${if (t.peopleCount == 1) "person" else "people"} · priority ${t.priority.toInt()}", t.id)
            t.reply?.let { r ->
                out += Event("reply:${t.id}:${r.atMs}:${r.kind}", if (r.negative) "reply_bad" else "reply",
                    if (r.negative) "${t.label}: STILL NEEDS HELP" else "${t.label}: reply", replyText(r), t.id)
            }
            for (m in t.messages) if (m.from != "team" && m.from != "system") out += Event("msg:${t.id}:${m.id}", "msg",
                m.name.ifBlank { fromLabel(m.from) }.let { n -> if (n == t.label) n else "$n · ${t.label}" }, m.text, t.id)
        }
        for (m in new.channel) if (m.from != "team" && m.from != "system") out += Event("msg:0:${m.id}", "alert", "Command center", m.text, 0)
        return out
    }

    fun fromLabel(from: String) = when (from) { "cc" -> "Command center"; "citizen" -> "Person"; "team" -> "Team"; else -> "System" }

    fun replyText(r: Reply): String {
        val what = when (r.kind) {
            "rescued_yes" -> "Confirmed: rescued"
            "rescued_no" -> "NOT rescued"
            "see_team_yes" -> "Can see the team / is safe"
            "see_team_no" -> "CANNOT see the team"
            "cancel_sos" -> "Cancelled the help request"
            else -> r.kind.replace('_', ' ')
        }
        val why = reasonLabel(r.reason)
        return buildString {
            append(what)
            if (why.isNotEmpty()) append(": ").append(why)
            if (r.peopleLeft > 0) append(" · ").append(r.peopleLeft).append(if (r.peopleLeft == 1) " person still there" else " people still there")
            r.note?.takeIf { it.isNotBlank() }?.let { append(" · \"").append(it).append('"') }
        }
    }

    fun reasonLabel(reason: String) = when (reason) {
        "cant_see_team" -> "can't see any team"
        "wrong_place" -> "team went to the wrong place"
        "stuck_water" -> "stuck in deep water"
        "stuck_roof" -> "stuck on a roof"
        "trapped_inside" -> "trapped inside"
        "others_need_help" -> "others here still need help"
        "medical" -> "medical emergency"
        "other" -> "other"
        else -> reason.replace('_', ' ')
    }

    fun statusLabel(s: String) = when (s) {
        "open" -> "Open"; "assigned" -> "Assigned"; "en_route" -> "On the way"; "on_scene" -> "On scene"
        "searching" -> "Searching"; "awaiting_confirm" -> "Awaiting confirmation"; "closed" -> "Closed"
        "dismissed" -> "Dismissed"; "cancelled" -> "Cancelled"; else -> s.replace('_', ' ')
    }

    fun actionLabel(a: Int) = when (a) {
        A_ACCEPT -> "Accepted"; A_EN_ROUTE -> "On the way"; A_ON_SCENE -> "On scene"; A_RESCUED -> "Rescued"
        A_NOT_FOUND -> "Not found"; A_DISMISS -> "Dismissed"; A_CANT_REACH -> "Can't reach"; A_BACKUP -> "Backup requested"
        A_TEAM_SOS -> "TEAM SOS"; A_AVAILABLE -> "Available"; A_OFF_DUTY -> "Off duty"; else -> "Action $a"
    }

    fun distanceM(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
        val r = 6_371_000.0
        val dLat = Math.toRadians(lat2 - lat1); val dLon = Math.toRadians(lon2 - lon1)
        val a = sin(dLat / 2).pow(2) + cos(Math.toRadians(lat1)) * cos(Math.toRadians(lat2)) * sin(dLon / 2).pow(2)
        return 2 * r * asin(sqrt(a))
    }
}

/** What came by SMS: task stubs (with arrival time, phone clock) and messages (task id 0 = team channel). */
data class SmsInbox(val stubs: List<Pair<TeamTask, Long>> = emptyList(), val msgs: List<Pair<Long, Msg>> = emptyList()) {
    fun toJson(): String = JSONObject()
        .put("stubs", JSONArray().apply {
            stubs.forEach { (t, at) ->
                put(JSONObject().put("id", t.id).put("kind", t.kind).put("priority", t.priority).put("lat", t.lat).put("lon", t.lon)
                    .put("people", t.peopleCount).put("label", t.label).put("at", at))
            }
        })
        .put("msgs", JSONArray().apply {
            msgs.forEach { (task, m) ->
                put(JSONObject().put("task", task).put("id", m.id).put("from", m.from).put("name", m.name).put("text", m.text).put("at", m.atMs))
            }
        }).toString()

    companion object {
        fun parse(json: String): SmsInbox {
            val o = JSONObject(json)
            val stubs = o.optJSONArray("stubs")?.let { a ->
                (0 until a.length()).map {
                    val s = a.getJSONObject(it)
                    TeamLogic.stubTask(AssignSms(s.getLong("id"), s.optString("kind", "cluster"), s.optInt("priority"),
                        s.getDouble("lat"), s.getDouble("lon"), s.optInt("people"), s.optString("label")), s.optLong("at")) to s.optLong("at")
                }
            } ?: emptyList()
            val msgs = o.optJSONArray("msgs")?.let { a ->
                (0 until a.length()).map {
                    val m = a.getJSONObject(it)
                    m.getLong("task") to Msg(m.getLong("id"), m.optString("from", "cc"), m.optString("name"), m.optString("text"), m.optLong("at"), "sms")
                }
            } ?: emptyList()
            return SmsInbox(stubs, msgs)
        }
    }
}
