package org.surakshasetu.app.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.TaskSms

/**
 * My rescue, from the sync state's "t" (docs/RESCUE_CONTRACT.md): the task, its team, how far the team
 * is, the question the team is asking ("confirm" = have you been rescued? / "see_team" = can you see
 * us?) and the last messages of its thread. [question] is null once I answered it.
 */
data class Rescue(
    val id: Long,
    val status: String,                 // open assigned en_route on_scene searching awaiting_confirm | closed dismissed cancelled
    val team: String?,
    val teamKind: String?,              // boat | foot | vehicle | medical ...
    val distanceM: Long?,               // team to me, rounded to 50 m
    val question: String?,              // confirm | see_team
    val questionDeadlineMs: Long?,
    val messages: List<RescueMsg>,
    val fromSms: Boolean = false,
    val kind: String = "cluster",       // cluster (my own rescue) | zone (a sweep of the danger zone I am counted in)
) {
    val sweep get() = kind == "zone"
    val active get() = status in ACTIVE
    val withTeam get() = active && status != "open"

    companion object {
        val ACTIVE = setOf("open", "assigned", "en_route", "on_scene", "searching", "awaiting_confirm")

        fun parse(o: JSONObject?): Rescue? = o?.let {
            Rescue(
                id = it.getLong("id"), status = it.optString("st", "open"), team = it.str("tm"), teamKind = it.str("tk"),
                kind = it.optString("k", "cluster"),
                distanceM = if (it.isNull("d") || !it.has("d")) null else it.optLong("d"),
                question = it.str("q"), questionDeadlineMs = isoMs(it.str("qd")),
                messages = it.optJSONArray("m").objects().map { m ->
                    RescueMsg(m.optLong("id"), m.optString("f", "cc"), m.optString("n"), m.optString("x"), isoMs(m.str("at")) ?: 0)
                },
            )
        }

        /** An "S2T" text (task status by SMS) on top of what the phone knew. */
        fun fromTaskSms(s: TaskSms, old: Rescue?): Rescue {
            val same = old?.id == s.taskId
            return Rescue(
                id = s.taskId, status = s.status, team = s.team.ifBlank { if (same) old?.team else null },
                teamKind = if (same) old?.teamKind else null,
                distanceM = s.teamDistanceM.takeIf { it > 0 } ?: if (same) old?.distanceM else null,
                question = s.question, questionDeadlineMs = if (same && s.question == old?.question) old?.questionDeadlineMs else null,
                messages = if (same) old!!.messages else emptyList(), fromSms = true,
            )
        }
    }
}

/** [from] me | team | cc | system. [id] < 0 = mine, not confirmed by the server yet. */
data class RescueMsg(val id: Long, val from: String, val name: String, val text: String, val atMs: Long, val pending: Boolean = false,
                     val taskId: Long = 0)          // set for messages kept on the phone (SMS, mine): 0 = unknown

/**
 * What came by SMS since the last synced state ("S2T" status, "S2M" messages) and the messages I sent
 * that the server has not shown back yet. Saved, so a phone with no data keeps them after a restart;
 * cleared piece by piece as the synced state catches up.
 */
data class RescueOverlay(val task: TaskSms? = null, val smsMsgs: List<RescueMsg> = emptyList(), val mine: List<RescueMsg> = emptyList()) {
    fun toJson(): String = JSONObject()
        .put("task", task?.let { JSONObject().put("id", it.taskId).put("st", it.status).put("q", it.question ?: "")
            .put("d", it.teamDistanceM).put("tm", it.team) })
        .put("sms", msgsJson(smsMsgs)).put("mine", msgsJson(mine)).toString()

    companion object {
        fun parse(json: String?): RescueOverlay = runCatching {
            val o = JSONObject(json!!)
            RescueOverlay(
                task = o.optJSONObject("task")?.let { TaskSms(it.getLong("id"), it.getString("st"), it.str("q"), it.optLong("d"), it.optString("tm")) },
                smsMsgs = parseMsgs(o.optJSONArray("sms")), mine = parseMsgs(o.optJSONArray("mine")),
            )
        }.getOrDefault(RescueOverlay())

        private fun msgsJson(l: List<RescueMsg>) = JSONArray().apply {
            l.forEach { put(JSONObject().put("id", it.id).put("f", it.from).put("n", it.name).put("x", it.text).put("at", it.atMs).put("t", it.taskId)) }
        }

        private fun parseMsgs(a: JSONArray?) = a.objects().map {
            RescueMsg(it.optLong("id"), it.optString("f"), it.optString("n"), it.optString("x"), it.optLong("at"), taskId = it.optLong("t"))
        }
    }
}

/**
 * The rescue the screens show: the synced one, the SMS status on top when it is newer, SMS messages
 * the server state does not hold yet, and my own messages still on their way (marked pending).
 * [answered] = "task:question" I already answered here, so the prompt does not come back while the
 * answer travels.
 */
fun mergeRescue(synced: Rescue?, ov: RescueOverlay, answered: String?): Rescue? {
    var r = synced
    ov.task?.let { r = Rescue.fromTaskSms(it, synced) }
    val base = r ?: return null
    val msgs = base.messages.toMutableList()
    fun mine(m: RescueMsg) = m.taskId == 0L || m.taskId == base.id
    ov.smsMsgs.filter(::mine).filter { m -> m.id <= 0 || msgs.none { it.id == m.id } }
        .filter { m -> msgs.none { it.text == m.text && it.from == m.from } }.forEach { msgs += it }
    ov.mine.filter(::mine).filter { m -> msgs.none { it.from == "me" && it.text == m.text } }.forEach { msgs += it.copy(pending = true) }
    msgs.sortBy { it.atMs }
    val q = base.question?.takeIf { answered != "${base.id}:$it" }
    return base.copy(messages = msgs, question = q)
}

/** ISO-8601 with or without an offset (no offset = UTC), else null. */
fun isoMs(s: String?): Long? {
    if (s.isNullOrBlank()) return null
    return runCatching { java.time.OffsetDateTime.parse(s).toInstant().toEpochMilli() }.getOrNull()
        ?: runCatching { java.time.LocalDateTime.parse(s).toInstant(java.time.ZoneOffset.UTC).toEpochMilli() }.getOrNull()
}

/** Reasons a person can give with a NO (Wire REPLY_REASONS codes). */
object Reasons {
    const val CANT_SEE_TEAM = 1; const val WRONG_PLACE = 2; const val STUCK_WATER = 3; const val STUCK_ROOF = 4
    const val TRAPPED_INSIDE = 5; const val OTHERS_NEED_HELP = 6; const val MEDICAL = 7; const val OTHER = 8

    /** "Have you been rescued?" -> No. */
    val NOT_RESCUED = listOf(
        CANT_SEE_TEAM to "No team has reached me", WRONG_PLACE to "The team went to the wrong place",
        OTHERS_NEED_HELP to "Others here still need help", STUCK_WATER to "Stuck in deep water", STUCK_ROOF to "Stuck on a roof",
        TRAPPED_INSIDE to "Trapped inside", MEDICAL to "Someone needs medical help", OTHER to "Something else",
    )

    /** "Can you see the team?" -> No. */
    val CANT_SEE = listOf(
        CANT_SEE_TEAM to "I cannot see anyone", WRONG_PLACE to "They are at the wrong place", STUCK_ROOF to "I am on a roof",
        TRAPPED_INSIDE to "I am trapped inside", STUCK_WATER to "Deep water between us", MEDICAL to "Someone needs medical help",
        OTHER to "Something else",
    )
}

/** Wire REPLY_KINDS codes. */
object Replies {
    const val RESCUED_YES = 1; const val RESCUED_NO = 2; const val SEE_TEAM_YES = 3; const val SEE_TEAM_NO = 4; const val CANCEL = 5
}
