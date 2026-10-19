package org.surakshasetu.app.rescue.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.data.decode
import org.surakshasetu.app.data.num
import org.surakshasetu.app.data.objects
import org.surakshasetu.app.data.str
import org.surakshasetu.app.data.strings
import org.surakshasetu.app.wire.Wire
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset

/**
 * The team state from GET /api/team/sync (docs/RESCUE_CONTRACT.md), parsed once into plain classes.
 * Pure Kotlin + org.json: the parser runs in JVM unit tests on fixtures written from the contract.
 * Unknown / missing fields fall back to defaults, so a newer server never breaks an older app.
 */
data class TeamState(
    val v: Long,
    val team: Team?,
    val emergency: TeamEmergency?,
    val tasks: List<TeamTask>,
    val channel: List<Msg>,
) {
    /** Tasks the team still works on, highest priority first (the server's order wins on ties). */
    val activeTasks: List<TeamTask> get() = tasks.filter { it.active }.sortedByDescending { it.priority }

    companion object {
        val EMPTY = TeamState(0, null, null, emptyList(), emptyList())

        fun parse(json: String): TeamState = parse(JSONObject(json))

        fun parse(o: JSONObject): TeamState = TeamState(
            v = o.optLong("v"),
            team = o.optJSONObject("team")?.let { Team.parse(it) },
            emergency = o.optJSONObject("emergency")?.let { e ->
                TeamEmergency(e.optLong("id"), e.optString("name"), decode(e.str("z")))
            },
            tasks = o.optJSONArray("tasks").objects().map { TeamTask.parse(it) },
            channel = o.optJSONArray("channel").objects().map { Msg.parse(it) },
        )
    }
}

data class Team(val id: Long, val name: String, val kind: String, val capacity: Int, val status: String) {
    companion object {
        fun parse(t: JSONObject) = Team(t.optLong("id"), t.optString("name"), t.optString("kind", "vehicle"),
            t.optInt("capacity"), t.optString("status", "available"))
    }
}

/** [zone] = the emergency boundary as [lon, lat] points (empty if not sent). */
data class TeamEmergency(val id: Long, val name: String, val zone: List<DoubleArray>)

data class TeamTask(
    val id: Long,
    val kind: String,                  // "cluster" (people near each other) | "zone" (zone sweep)
    val status: String,                // Wire.TASK_STATUSES names: open, assigned, en_route, on_scene, searching ...
    val priority: Double,
    val lat: Double, val lon: Double,
    val label: String,
    val households: Int,
    val reasons: List<String>,
    val people: List<Person>,
    val question: Question?,
    val reply: Reply?,
    val dismissAllowed: Boolean,
    val messages: List<Msg>,
    val updatedAtMs: Long,
    val fromSms: Boolean = false,      // a stub from an "S2K" text: details come with the next data sync
    val peopleCount: Int = people.size,
) {
    val active: Boolean get() = status in ACTIVE
    val final: Boolean get() = status in FINAL
    val isZone: Boolean get() = kind == "zone"

    companion object {
        val ACTIVE = setOf("open", "assigned", "en_route", "on_scene", "searching", "awaiting_confirm")
        val FINAL = setOf("closed", "dismissed", "cancelled")

        fun parse(t: JSONObject): TeamTask {
            val people = t.optJSONArray("people").objects().map { Person.parse(it) }
            return TeamTask(
                id = t.optLong("id"),
                kind = when (val k = t.optString("kind", "cluster")) { "zone", "sweep", "zone_sweep" -> "zone"; else -> if (k.isBlank()) "cluster" else k },
                status = status(t.opt("status")),
                priority = t.num("priority") ?: 0.0,
                lat = t.num("lat") ?: 0.0, lon = t.num("lon") ?: 0.0,
                label = t.optString("label").ifBlank { "Task ${t.optLong("id")}" },
                households = t.optInt("households"),
                reasons = when (val r = t.opt("reasons")) {
                    is JSONArray -> r.strings().filter { it.isNotBlank() }
                    is String -> listOf(r).filter { it.isNotBlank() }
                    else -> emptyList()
                },
                people = people,
                question = t.optJSONObject("question")?.let { Question.parse(it) },
                reply = t.optJSONObject("reply")?.let { Reply.parse(it) },
                dismissAllowed = t.optBoolean("dismiss_allowed"),
                messages = t.optJSONArray("messages").objects().map { Msg.parse(it) },
                updatedAtMs = timeMs(t.opt("updated_at")),
                peopleCount = maxOf(people.size, t.optInt("people_count", 0)),
            )
        }

        /** A status as a name, whether the server sends "en_route" or the Wire code 3. */
        fun status(v: Any?): String = when (v) {
            is Number -> Wire.TASK_STATUSES[v.toInt()] ?: "open"
            is String -> if (v.isBlank()) "open" else v.lowercase()
            else -> "open"
        }
    }
}

data class Person(
    val id: Long, val name: String, val age: Int?, val gender: String?, val phone: String?,
    val bloodGroup: String?, val medicalNotes: String?,
    val elderly: Int, val disabled: Int, val pregnant: Int,
    val fixLat: Double?, val fixLon: Double?, val fixAtMs: Long,
    val battery: Int?,
) {
    val hasFix get() = fixLat != null && fixLon != null
    val needs: List<String> get() = buildList {
        if (elderly > 0) add(if (elderly > 1) "$elderly elderly" else "Elderly")
        if (disabled > 0) add(if (disabled > 1) "$disabled disabled" else "Disabled")
        if (pregnant > 0) add(if (pregnant > 1) "$pregnant pregnant" else "Pregnant")
    }

    companion object {
        fun parse(p: JSONObject): Person {
            val n = p.optJSONObject("needs")
            val f = p.optJSONObject("fix")
            return Person(
                id = p.optLong("id"), name = p.optString("name").ifBlank { "Unknown" },
                age = p.num("age")?.toInt(), gender = p.str("gender"), phone = p.str("phone"),
                bloodGroup = p.str("blood_group"), medicalNotes = p.str("medical_notes"),
                elderly = count(n?.opt("elderly")), disabled = count(n?.opt("disabled")), pregnant = count(n?.opt("pregnant")),
                fixLat = f?.num("lat"), fixLon = f?.num("lon"), fixAtMs = timeMs(f?.opt("at")),
                battery = p.num("battery")?.toInt()?.takeIf { it in 0..100 },
            )
        }

        /** needs may be counts (2) or flags (true). */
        private fun count(v: Any?): Int = when (v) {
            is Boolean -> if (v) 1 else 0
            is Number -> v.toInt().coerceAtLeast(0)
            else -> 0
        }
    }
}

/** The question the server asked the person: "confirm" (have you been rescued?) or "see_team". */
data class Question(val kind: String, val askedAtMs: Long, val deadlineMs: Long) {
    companion object {
        fun parse(q: JSONObject) = Question(
            kind = when (val k = q.opt("kind")) { is Number -> Wire.QUESTIONS[k.toInt()] ?: "see_team"; else -> q.optString("kind", "see_team") },
            askedAtMs = timeMs(q.opt("asked_at")), deadlineMs = timeMs(q.opt("deadline")),
        )
    }
}

/**
 * The person's answer. [kind] = Wire.REPLY_KINDS name (rescued_yes, rescued_no, see_team_yes, see_team_no,
 * cancel_sos), [reason] = Wire.REPLY_REASONS name ("" = none).
 */
data class Reply(val kind: String, val reason: String, val peopleLeft: Int, val atMs: Long, val note: String? = null) {
    /** The person still needs help: show it big and red. */
    val negative: Boolean get() = kind == "rescued_no" || kind == "see_team_no"

    companion object {
        fun parse(r: JSONObject) = Reply(
            kind = when (val k = r.opt("kind")) { is Number -> Wire.REPLY_KINDS[k.toInt()] ?: "rescued_no"; else -> r.optString("kind") },
            reason = when (val k = r.opt("reason")) { is Number -> Wire.REPLY_REASONS[k.toInt()] ?: ""; null, JSONObject.NULL -> ""; else -> k.toString() },
            peopleLeft = r.optInt("people_left"), atMs = timeMs(r.opt("at")), note = r.str("note") ?: r.str("text"),
        )
    }
}

/** A message in a task thread or the team channel. [from] = "team" | "cc" | "citizen" | "system". */
data class Msg(val id: Long, val from: String, val name: String, val text: String, val atMs: Long, val via: String = "data") {
    companion object {
        fun parse(m: JSONObject) = Msg(
            id = m.optLong("id"),
            from = when (val f = m.opt("from") ?: m.opt("sender")) {
                is Number -> Wire.MSG_FROM[f.toInt()] ?: "cc"
                is String -> if (f == "me") "team" else f
                else -> "cc"
            },
            name = m.optString("name").ifBlank { m.optString("sender_name") },
            text = m.optString("text"), atMs = timeMs(m.opt("at")), via = m.optString("via", "data"),
        )
    }
}

/** GET /api/team/route: points as [lon, lat] (the map's order; the server sends [lat, lon]). */
data class TeamRoute(val distanceM: Double, val timeS: Double, val points: List<DoubleArray>, val profile: String) {
    companion object {
        fun parse(json: String, profile: String): TeamRoute {
            val o = JSONObject(json)
            val pts = o.optJSONArray("points")
            val list = if (pts == null) emptyList() else (0 until pts.length()).mapNotNull {
                val p = pts.optJSONArray(it) ?: return@mapNotNull null
                doubleArrayOf(p.optDouble(1), p.optDouble(0))
            }
            return TeamRoute(o.num("distance_m") ?: 0.0, o.num("time_s") ?: 0.0, list, profile)
        }
    }
}

/** A drop-off place for "rescued n people" (GET /api/shelters, open ones only). */
data class DropOff(val id: Long, val name: String, val lat: Double, val lon: Double, val free: Int?, val kind: String) {
    companion object {
        fun parseList(json: String): List<DropOff> = JSONArray(json).objects().filter {
            it.optString("status", "open") == "open" && it.optBoolean("in_scope", true)
        }.mapNotNull {
            val la = it.num("lat") ?: return@mapNotNull null; val lo = it.num("lon") ?: return@mapNotNull null
            val cap = it.num("capacity")?.toInt()
            val used = maxOf(it.optInt("assigned"), it.optInt("checked_in"))
            DropOff(it.optLong("id"), org.surakshasetu.app.data.shelterName(it.optString("name")), la, lo,
                cap?.let { c -> (c - used).coerceAtLeast(0) }, it.optString("kind", "official"))
        }
    }
}

/**
 * Server time string -> epoch ms. Accepts ISO with an offset ("2023-12-04T03:00:00+00:00", "...Z"),
 * ISO without one (taken as UTC, the server's habit) and epoch seconds / ms as numbers. 0 = unknown.
 */
fun timeMs(v: Any?): Long = when (v) {
    null, JSONObject.NULL -> 0L
    is Number -> v.toLong().let { if (it in 1..99_999_999_999L) it * 1000 else it }
    is String -> if (v.isBlank()) 0L else runCatching { OffsetDateTime.parse(v).toInstant().toEpochMilli() }.getOrElse {
        runCatching { LocalDateTime.parse(v.removeSuffix("Z")).toInstant(ZoneOffset.UTC).toEpochMilli() }.getOrDefault(0L)
    }
    else -> 0L
}
