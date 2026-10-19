package org.surakshasetu.app.data

import org.json.JSONObject

/** "ev" in the sync state: an evacuation order this household was told about (services/evacuation.py). */
data class Evac(
    val id: Long, val level: String,               // EVACUATE | WARNING
    val zone: String, val leaveByMs: Long, val impactMs: Long?, val message: String, val vulnerable: Boolean,
) {
    val evacuate get() = level == "EVACUATE"

    companion object {
        fun parse(o: JSONObject?): Evac? = o?.let {
            Evac(it.getLong("id"), it.optString("l", "WARNING"), it.optString("z"), isoMs(it.str("lb")) ?: 0,
                isoMs(it.str("ia")), it.optString("m"), it.optBoolean("v"))
        }
    }
}

/** "bc": a broadcast from the command center (newest first). */
data class Broadcast(val id: Long, val level: String, val text: String, val atMs: Long)

/** "in": the shelter this person is checked in at. */
data class AtShelter(val id: Long, val name: String)

/** "sr": a job the shelter desk asked this person to do (or that they accepted). */
data class RoleRequest(val id: Long, val role: String, val label: String, val status: String, val startMs: Long?, val endMs: Long?) {
    val asked get() = status == "asked"
}

/** Skills a person can offer at sign-up (keys = core/shelter_ops.SKILLS on the server). */
object Skills {
    val ALL = listOf(
        "doctor" to "Doctor", "nurse" to "Nurse", "first_aid" to "First aid", "pharmacist" to "Pharmacist",
        "electrician" to "Electrician", "plumber" to "Plumber", "carpenter" to "Carpenter", "labour" to "General labour",
        "driver" to "Driver", "boat" to "Boat owner", "swimmer" to "Strong swimmer", "fisher" to "Fisher",
        "cook" to "Cook", "teacher" to "Teacher", "childcare" to "Child care", "counsellor" to "Counsellor",
        "translator" to "Translator", "security" to "Security", "ex_service" to "Ex-serviceman",
        "ncc_nss" to "NCC / NSS", "civil_defence" to "Civil Defence", "ham_radio" to "Ham radio",
    )
}

fun parseBroadcasts(o: JSONObject) = o.optJSONArray("bc").objects().map {
    Broadcast(it.getLong("id"), it.optString("l", "info"), it.optString("x"), isoMs(it.str("at")) ?: 0)
}

fun parseRoles(o: JSONObject) = o.optJSONArray("sr").objects().map {
    RoleRequest(it.getLong("id"), it.optString("r"), it.optString("rl"), it.optString("s"), isoMs(it.str("st")), isoMs(it.str("en")))
}
