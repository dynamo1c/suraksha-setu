package org.surakshasetu.app.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.Wire

/** The phone's state, from GET /api/citizens/sync (format in docs/WIRE_PROTOCOL.md "Downlink state"). */
data class SyncState(
    val tracking: Boolean,                 // "tr": location is reported only while this is true
    val emergency: Emergency?,             // "e"
    val shelter: Shelter?,                 // "sh"
    val route: Route?,                     // "r"
    val notice: Notice?,                   // "nt"
    val family: List<FamilyStatus>,        // "f": the other household members, during an emergency
    val v: Long,                           // CRC32 version, sent back as state_v
    val fromSms: Boolean = false,          // built from an "S2E" text, not from the server yet
) {
    companion object {
        val EMPTY = SyncState(false, null, null, null, null, emptyList(), 0)

        fun parse(json: String): SyncState {
            val o = JSONObject(json)
            val e = o.optJSONObject("e")
            val sh = o.optJSONObject("sh")
            val r = o.optJSONObject("r")
            val nt = o.optJSONObject("nt")
            return SyncState(
                tracking = o.optBoolean("tr", false),
                emergency = e?.let { Emergency(it.getLong("id"), it.optString("n"), it.optString("k"), decode(it.str("z")), it.optDouble("m", 3000.0)) },
                shelter = sh?.let {
                    Shelter(it.getLong("id"), shelterName(it.optString("n")), it.getDouble("la"), it.getDouble("lo"),
                        it.str("ph"), it.optString("st", "open"), it.optString("k", "official"))
                },
                route = r?.let {
                    val sn = it.optJSONArray("sn")
                    Route(it.optLong("d"), it.optLong("t"), it.optString("p"),
                        // each street is [name, metres] (or a plain name); unnamed pieces are skipped
                        (0 until (sn?.length() ?: 0)).mapNotNull { i ->
                            (sn!!.optJSONArray(i)?.optString(0) ?: sn.optString(i)).takeIf { n -> n.isNotBlank() }
                        })
                },
                notice = nt?.let { Notice(it.optString("t"), it.str("at")) },
                family = o.optJSONArray("f").objects().map { FamilyStatus(it.optString("n"), it.optString("s"), it.str("sh")?.let(::shelterName)) },
                v = o.optLong("v", 0),
            )
        }
    }
}

/** [zone] = the boundary as [lon, lat] points ("z", empty if unknown); [marginM] = how far outside still counts ("m"). */
data class Emergency(val id: Long, val name: String, val kind: String, val zone: List<DoubleArray> = emptyList(), val marginM: Double = 3000.0)
/** [kind] official | building | camp (docs/SHELTER_WORKFLOW.md); [status] open | standby | closed. */
data class Shelter(val id: Long, val name: String, val lat: Double, val lon: Double, val phone: String?, val status: String,
                   val kind: String = "official")
data class FamilyStatus(val name: String, val status: String, val shelter: String?)

/** [polyline] = Google encoded polyline (precision 5). [streets] = main streets on the way. */
data class Route(val distanceM: Long, val timeS: Long, val polyline: String, val streets: List<String>) {
    /** [lon, lat] points. */
    val points: List<DoubleArray> by lazy { decode(polyline) }
}

data class Notice(val text: String, val at: String?)

/** A route update that came by SMS ("S2R ..." from the gateway number). */
data class SmsRoute(val shelterId: Long, val distanceM: Long, val reason: String, val polyline: String, val receivedAt: Long) {
    fun toJson(): String = JSONObject().put("sid", shelterId).put("d", distanceM).put("r", reason)
        .put("p", polyline).put("at", receivedAt).toString()

    companion object {
        fun parse(json: String): SmsRoute {
            val o = JSONObject(json)
            return SmsRoute(o.getLong("sid"), o.getLong("d"), o.getString("r"), o.getString("p"), o.getLong("at"))
        }
    }
}

// ---------- Home screen: GET /api/citizens/outlook ----------

data class Outlook(
    val mode: String, val scenario: String,
    val weather: Weather?, val risk: Risk?, val rivers: List<River>, val cyclones: List<Cyclone>, val alerts: List<Alert>,
) {
    companion object {
        fun parse(json: String): Outlook {
            val o = JSONObject(json)
            val w = o.optJSONObject("weather")
            val r = o.optJSONObject("risk")
            return Outlook(
                mode = o.optString("mode"), scenario = o.optString("scenario"),
                weather = w?.let {
                    Weather(it.num("temp_c"), it.num("feels_c"), it.num("humidity_pct"), it.num("wind_kt"), it.num("wind_dir_deg"),
                        it.num("gust_kt"), it.num("pressure_hpa"), it.num("rain_24h_mm"), it.optString("source"), it.str("at"),
                        it.optJSONArray("days").objects().map { d ->
                            Day(d.optString("date"), d.num("t_max"), d.num("t_min"), d.num("rain_mm"), d.num("rain_prob"), d.num("gust_kt"))
                        })
                },
                risk = r?.let { Risk(it.optString("level"), it.optDouble("score"), it.optString("reason"), it.optJSONArray("reasons").strings()) },
                rivers = o.optJSONArray("rivers").objects().map {
                    River(it.optString("name"), it.optString("river"), it.optString("state"), it.optDouble("distance_km"),
                        it.num("ratio_to_normal"), it.str("severity"), it.str("forecast_severity"), it.str("trend"),
                        it.num("discharge_cms"), it.optDouble("lat"), it.optDouble("lon"),
                        it.optJSONArray("forecast_7d")?.let { a -> (0 until a.length()).map { i -> a.optDouble(i) } } ?: emptyList())
                },
                cyclones = o.optJSONArray("cyclones").objects().map {
                    Cyclone(it.optString("name"), it.num("wind_kt"), it.optString("grade"), it.optDouble("distance_km"),
                        it.optDouble("lat"), it.optDouble("lon"), it.str("at"),
                        it.optJSONArray("track").let { a -> (0 until (a?.length() ?: 0)).map { i -> a!!.getJSONArray(i).let { p -> doubleArrayOf(p.getDouble(0), p.getDouble(1)) } } })
                },
                alerts = o.optJSONArray("alerts").objects().map {
                    Alert(it.optString("level"), it.optString("title"), it.optString("text"), it.optString("kind"), it.optBoolean("in_zone", false))
                },
            )
        }
    }
}

data class Weather(
    val tempC: Double?, val feelsC: Double?, val humidity: Double?, val windKt: Double?, val windDir: Double?,
    val gustKt: Double?, val pressure: Double?, val rain24: Double?, val source: String, val at: String?, val days: List<Day>,
)
data class Day(val date: String, val tMax: Double?, val tMin: Double?, val rainMm: Double?, val rainProb: Double?, val gustKt: Double?)
data class Risk(val level: String, val score: Double, val reason: String, val reasons: List<String>)
data class River(
    val name: String, val river: String, val state: String, val distanceKm: Double, val ratio: Double?, val severity: String?,
    val forecastSeverity: String?, val trend: String?, val discharge: Double?, val lat: Double, val lon: Double, val forecast: List<Double>,
)
data class Cyclone(val name: String, val windKt: Double?, val grade: String, val distanceKm: Double, val lat: Double, val lon: Double,
                   val at: String?, val track: List<DoubleArray>)
data class Alert(val level: String, val title: String, val text: String, val kind: String, val inZone: Boolean)

// ---------- Map layers: GET /api/citizens/area ----------

data class Area(
    val emergencyZone: List<DoubleArray>,
    val hazards: List<AreaHazard>, val roads: List<AreaRoad>, val shelters: List<AreaShelter>,
    val sensors: List<AreaPoint>, val reports: List<AreaPoint>,
) {
    companion object {
        val EMPTY = Area(emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList())

        fun parse(json: String): Area {
            val o = JSONObject(json)
            return Area(
                emergencyZone = decode(o.optJSONObject("emergency")?.str("zone")),
                hazards = o.optJSONArray("hazards").objects().map {
                    AreaHazard(it.optString("name"), it.optString("kind"), it.optDouble("severity"), decode(it.optString("p")))
                },
                roads = o.optJSONArray("roads").objects().map {
                    val line = it.str("line")
                    AreaRoad(it.optString("status"), it.str("cause"), it.str("name"), decode(line ?: it.optString("p")), line == null)
                },
                shelters = o.optJSONArray("shelters").objects().map {
                    AreaShelter(it.getLong("id"), shelterName(it.optString("name")), it.getDouble("la"), it.getDouble("lo"), it.optInt("cap"),
                        it.optInt("free"), it.str("ph"), it.optDouble("km"), it.optString("k", "official"), it.optString("st", "open"))
                },
                sensors = o.optJSONArray("sensors").objects().map {
                    AreaPoint(it.optString("name"), it.getDouble("la"), it.getDouble("lo"), if (it.optBoolean("over")) "flooded" else "ok")
                },
                reports = o.optJSONArray("reports").objects().map {
                    AreaPoint(it.optString("kind"), it.getDouble("la"), it.getDouble("lo"), "verified")
                },
            )
        }
    }
}

data class AreaHazard(val name: String, val kind: String, val severity: Double, val ring: List<DoubleArray>)
data class AreaRoad(val status: String, val cause: String?, val name: String?, val points: List<DoubleArray>, val closed: Boolean)
/** In an emergency: the shelters open for it. With none: the official (fixed) shelters near the point, standby or open. */
data class AreaShelter(val id: Long, val name: String, val lat: Double, val lon: Double, val capacity: Int, val free: Int,
                       val phone: String?, val km: Double, val kind: String = "official", val status: String = "open")
data class AreaPoint(val name: String, val lat: Double, val lon: Double, val status: String)

// ---------- Family: GET /api/citizens/family ----------

data class Family(val code: String?, val emergency: Boolean, val members: List<Member>) {
    companion object {
        fun parse(json: String): Family {
            val o = JSONObject(json)
            return Family(o.str("code"), o.optBoolean("emergency"), o.optJSONArray("members").objects().map {
                Member(it.getLong("id"), it.optString("name"), it.str("relation"), it.optInt("age", -1).takeIf { a -> a >= 0 },
                    it.optBoolean("me"), it.optBoolean("smartphone", true), it.optString("phone"), it.str("s"), it.str("shelter")?.let(::shelterName))
            })
        }
    }
}

data class Member(val id: Long, val name: String, val relation: String?, val age: Int?, val me: Boolean, val smartphone: Boolean,
                  val phone: String, val status: String?, val shelter: String?)

/** A shelter from the offline pack (this emergency's open shelters, kept for zero-network use). */
data class PackShelter(val id: Long, val name: String, val lat: Double, val lon: Double, val phone: String?, val kind: String = "official")

/**
 * Map icon id for a shelter (map/MapIcons.kt): official open = green house, official standby = white disc
 * with a green ring, building opened for the day = house with a thin inner ring, relief camp = tent.
 * [mine] = my assigned shelter (bigger, blue ring).
 */
fun shelterIcon(kind: String, status: String = "open", mine: Boolean = false): String = when {
    kind == "camp" -> if (mine) "shelter_mine_camp" else "shelter_camp"
    kind == "building" -> if (mine) "shelter_mine_building" else "shelter_building"
    mine -> "shelter_mine"
    status == "standby" -> "shelter_standby"
    else -> "shelter"
}

/**
 * The nearest OFFICIAL (fixed) shelter to [lat]/[lon] within [maxKm], with its distance in km (Home card
 * "Your nearest official shelter"). Standby ones count: they are where people would go.
 */
fun nearestOfficial(shelters: List<AreaShelter>, lat: Double, lon: Double, maxKm: Double = 10.0): Pair<AreaShelter, Double>? =
    shelters.filter { it.kind == "official" && it.status != "closed" }
        .map { it to haversineKm(lat, lon, it.lat, it.lon) }
        .filter { it.second <= maxKm }
        .minByOrNull { it.second }

fun haversineKm(lat1: Double, lon1: Double, lat2: Double, lon2: Double): Double {
    val r = Math.toRadians(1.0)
    val dLat = (lat2 - lat1) * r; val dLon = (lon2 - lon1) * r
    val a = Math.sin(dLat / 2).let { it * it } + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dLon / 2).let { it * it }
    return 6371.0088 * 2 * Math.asin(Math.sqrt(a))
}

// ---------- display names ----------

/**
 * A shelter's name as citizens see it: the demo data's "DEMO " prefix (seed_demo.py) is dropped, as the
 * dashboard's hover cards do. Applied once where shelter names are parsed, so every screen, map label,
 * tap card, family status and notification uses the same text. Server-written notices are left as they are.
 */
fun shelterName(raw: String): String = raw.trim().removePrefix("DEMO ").trim()

/** At most [max] characters (two label lines of ~12 em), cut at a word boundary, with "…" (MapLibre native cannot ellipsize). */
fun shortLabel(s: String, max: Int = 36): String {
    if (s.length <= max) return s
    val cut = s.take(max).substringBeforeLast(' ').trimEnd(',', ' ', '-').ifBlank { s.take(max) }
    return "$cut…"
}

// ---------- small JSON helpers ----------

fun JSONObject.str(k: String): String? = if (!has(k) || isNull(k)) null else optString(k).takeIf { it.isNotEmpty() }
fun JSONObject.num(k: String): Double? = if (!has(k) || isNull(k)) null else optDouble(k).takeIf { !it.isNaN() }
fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }
fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else (0 until length()).map { optString(it) }

/** Encoded polyline -> [lon, lat] points (empty on bad input). */
fun decode(p: String?): List<DoubleArray> = if (p.isNullOrEmpty()) emptyList() else runCatching { Wire.decodePolyline(p) }.getOrDefault(emptyList())
