package org.surakshasetu.app.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.Wire

// Small helpers both apps (citizen, rescue team) use.

/**
 * A typed command center address made usable: spaces and a trailing "/" dropped, the scheme in
 * lower case (phone keyboards write "Http://"), "http://" added when only "192.168.1.2:8000" was typed.
 */
fun normalizeServer(raw: String): String {
    val s = raw.trim().trimEnd('/')
    if (s.isEmpty()) return s
    val i = s.indexOf("://")
    return if (i < 0) "http://$s" else s.substring(0, i).lowercase() + s.substring(i)
}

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
