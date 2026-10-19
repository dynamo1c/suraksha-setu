package org.surakshasetu.app.wire

import java.util.Base64
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Suraksha Wire v1, Kotlin port of backend/app/core/wire.py (spec: docs/WIRE_PROTOCOL.md).
 *
 * The phone and the server must produce EXACTLY the same bytes, so this file follows the Python
 * line by line. Two Python habits matter:
 *  - Python's round() rounds halves to even  -> we use Math.rint, not Math.round.
 *  - Python 3.12+ sum() of floats is compensated (Neumaier) -> see [pySum].
 * The unit tests in src/test check the fixed vectors byte for byte.
 *
 * Pure code: no Android classes, so it runs in plain JVM unit tests.
 */
object Wire {
    const val VERSION = 1
    const val EPOCH_MS = 1_577_836_800_000L      // 2020-01-01T00:00:00Z
    const val SCALE = 100_000.0                   // 1e-5 degree = 1.1 m
    const val SMS_UP_PREFIX = "S2 "               // uplink packet in an SMS:  "S2 <base64url>"
    const val SMS_DOWN_PREFIX = "S2R "            // route update in an SMS:   "S2R <base64url>"
    const val SMS_EMERGENCY_PREFIX = "S2E "       // emergency declared:       "S2E <base64url>"
    const val SMS_ACK_PREFIX = "S2A "             // receipt for an SMS packet: "S2A <base64url>"
    const val SMS_MAX = 160
    const val MAX_FIXES = 255
    const val MAX_NOTE = 120

    const val F_SOS = 1
    const val F_SAFE = 2
    const val F_AT_SHELTER = 4
    const val F_NOTE = 8
    const val F_REPORT = 16
    const val BATTERY_UNKNOWN = 127
    const val MAX_PEOPLE = 10_000
    const val MAX_EM_NAME = 40

    /** Why a route changed, one byte on the wire. */
    val REASONS = mapOf(
        0 to "update", 1 to "road blocked", 2 to "road flooded", 3 to "shelter full",
        4 to "shelter closed", 5 to "zone closed", 6 to "new shelter",
    )
    val REASON_CODES = REASONS.entries.associate { (k, v) -> v to k }

    /** What a citizen reports seeing (REPORT flag). */
    val REPORT_KINDS = mapOf(
        1 to "flooded_road", 2 to "landslide", 3 to "tree_obstacle", 4 to "building_collapse",
        5 to "fire", 6 to "live_wire", 7 to "people_trapped", 8 to "other",
    )

    /** Emergency kind in an "S2E" text. */
    val EMERGENCY_KINDS = mapOf(0 to "other", 1 to "cyclone", 2 to "flood", 3 to "landslide")
    val EMERGENCY_CODES = EMERGENCY_KINDS.entries.associate { (k, v) -> v to k }

    // ---------- primitives ----------

    fun zigzag(n: Long): Long = (n shl 1) xor (n shr 63)

    fun unzigzag(z: Long): Long = (z ushr 1) xor -(z and 1)

    fun putVarint(out: ByteBuf, n: Long) {
        if (n < 0) throw WireException("varint must be >= 0")
        var v = n
        while (true) {
            val b = (v and 0x7F).toInt()
            v = v ushr 7
            if (v != 0L) out.add(b or 0x80) else { out.add(b); return }
        }
    }

    fun b64e(b: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(b)

    fun b64d(s: String): ByteArray = try {
        Base64.getUrlDecoder().decode(s.trim().trimEnd('='))
    } catch (e: IllegalArgumentException) {
        throw WireException("bad base64: ${e.message}")
    }

    /** Python round(x) for the values we use (half to even), as a Long. */
    fun pyRound(x: Double): Long = Math.rint(x).toLong()

    // ---------- uplink ----------

    private fun secs(atMs: Long): Long = max(0L, pyRound((atMs - EPOCH_MS) / 1000.0))

    fun encodeUplink(u: Uplink): ByteArray {
        val fixes = u.fixes.sortedBy { it.atMs }.takeLast(MAX_FIXES)
        val noteAll = u.note.toByteArray(Charsets.UTF_8)
        val note = if (noteAll.size > MAX_NOTE) noteAll.copyOf(MAX_NOTE) else noteAll
        val atShelter = u.atShelter?.takeIf { it != 0L }
        val flags = (if (u.sos) F_SOS else 0) or (if (u.safe) F_SAFE else 0) or
            (if (atShelter != null) F_AT_SHELTER else 0) or (if (note.isNotEmpty()) F_NOTE else 0) or
            (if (u.report != null && u.report != 0) F_REPORT else 0)
        val out = ByteBuf()
        out.add(VERSION)
        out.add(flags)
        putVarint(out, u.seq)
        putVarint(out, u.stateV)
        putVarint(out, u.batteryPct?.coerceIn(0, 100)?.toLong() ?: BATTERY_UNKNOWN.toLong())
        putVarint(out, fixes.size.toLong())
        var pt = 0L; var pa = 0L; var po = 0L
        fixes.forEachIndexed { i, f ->
            val t = secs(f.atMs)
            val a = pyRound(f.lat * SCALE)
            val o = pyRound(f.lon * SCALE)
            if (i == 0) {
                putVarint(out, t); putVarint(out, zigzag(a)); putVarint(out, zigzag(o))
            } else {
                putVarint(out, max(0L, t - pt)); putVarint(out, zigzag(a - pa)); putVarint(out, zigzag(o - po))
            }
            pt = t; pa = a; po = o
        }
        if (atShelter != null) putVarint(out, atShelter)
        if (note.isNotEmpty()) {
            putVarint(out, note.size.toLong())
            out.addAll(note)
        }
        if (u.report != null && u.report != 0) {
            out.add(u.report)
            putVarint(out, u.reportPeople.coerceIn(0, MAX_PEOPLE).toLong())
        }
        return out.toByteArray()
    }

    fun decodeUplink(data: ByteArray): Uplink {
        val r = Reader(data)
        if (r.u8() != VERSION) throw WireException("unknown version")
        val flags = r.u8()
        val seq = r.varint(); val stateV = r.varint(); val batt = r.varint(); val n = r.varint()
        if (n > MAX_FIXES) throw WireException("too many fixes")
        val fixes = ArrayList<Fix>()
        var t = 0L; var a = 0L; var o = 0L
        for (i in 0 until n.toInt()) {
            if (i == 0) { t = r.varint(); a = r.svarint(); o = r.svarint() }
            else { t += r.varint(); a += r.svarint(); o += r.svarint() }
            val lat = a / SCALE; val lon = o / SCALE
            if (lat < -90 || lat > 90 || lon < -180 || lon > 180) throw WireException("fix out of range")
            fixes.add(Fix(EPOCH_MS + t * 1000, lat, lon))
        }
        val shelter = if (flags and F_AT_SHELTER != 0) r.varint() else null
        var note = ""
        if (flags and F_NOTE != 0) {
            val k = r.varint()
            if (k > MAX_NOTE) throw WireException("note too long")
            note = String(r.take(k.toInt()), Charsets.UTF_8)
        }
        var report: Int? = null; var people = 0
        if (flags and F_REPORT != 0) {
            report = r.u8(); val p = r.varint()
            if (report == 0 || p > MAX_PEOPLE) throw WireException("bad report")
            people = p.toInt()
        }
        return Uplink(
            seq = seq, fixes = fixes,
            batteryPct = if (batt == BATTERY_UNKNOWN.toLong()) null else min(batt, 100L).toInt(),
            sos = flags and F_SOS != 0, safe = flags and F_SAFE != 0,
            atShelter = shelter, note = note, stateV = stateV, report = report, reportPeople = people,
        )
    }

    /**
     * One or more SMS texts carrying the packet. Older fixes go first; each text stands alone
     * (own seq), so a lost SMS only loses its own fixes. Flags + note ride on the last text.
     */
    fun uplinkSms(u: Uplink): List<String> {
        val texts = ArrayList<String>()
        var fixes = u.fixes.sortedBy { it.atMs }
        var seq = u.seq
        while (true) {
            var k = fixes.size
            fun text(k: Int) = SMS_UP_PREFIX + b64e(encodeUplink(part(u, fixes.subList(0, k), seq, last = k == fixes.size)))
            while (k > 1 && text(k).length > SMS_MAX) k--
            texts.add(text(k))
            fixes = fixes.subList(k, fixes.size)
            seq += 1
            if (fixes.isEmpty()) return texts
        }
    }

    private fun part(u: Uplink, fixes: List<Fix>, seq: Long, last: Boolean) = Uplink(
        seq = seq, fixes = fixes, batteryPct = u.batteryPct, stateV = u.stateV,
        sos = u.sos && last, safe = u.safe && last,
        atShelter = if (last) u.atShelter else null, note = if (last) u.note else "",
        report = if (last) u.report else null, reportPeople = if (last) u.reportPeople else 0,
    )

    // ---------- polyline (Google encoded polyline, precision 5) ----------

    /** [coords] as [lon, lat] pairs (GeoJSON order); the string is in the standard lat,lon order. */
    fun encodePolyline(coords: List<DoubleArray>): String {
        val sb = StringBuilder()
        var pa = 0L; var po = 0L
        for (p in coords) {
            val a = pyRound(p[1] * SCALE); val o = pyRound(p[0] * SCALE)
            for (d in longArrayOf(a - pa, o - po)) {
                var v = if (d < 0) (d shl 1).inv() else d shl 1
                while (v >= 0x20) {
                    sb.append(((0x20 or (v and 0x1F).toInt()) + 63).toChar())
                    v = v shr 5
                }
                sb.append((v + 63).toInt().toChar())
            }
            pa = a; po = o
        }
        return sb.toString()
    }

    /** Back to [lon, lat] pairs. */
    fun decodePolyline(s: String): List<DoubleArray> {
        val coords = ArrayList<DoubleArray>()
        var i = 0; var a = 0L; var o = 0L
        while (i < s.length) {
            val vals = LongArray(2)
            for (j in 0..1) {
                var shift = 0; var result = 0L
                while (true) {
                    if (i >= s.length) throw WireException("polyline ends early")
                    val b = s[i].code - 63
                    i++
                    result = result or ((b and 0x1F).toLong() shl shift)
                    shift += 5
                    if (b < 0x20) break
                }
                vals[j] = if (result and 1L != 0L) (result shr 1).inv() else result shr 1
            }
            a += vals[0]; o += vals[1]
            coords.add(doubleArrayOf(o / SCALE, a / SCALE))
        }
        return coords
    }

    /** Douglas-Peucker on [lon, lat] points with a tolerance in metres (local flat projection). */
    fun simplify(coords: List<DoubleArray>, tolM: Double): List<DoubleArray> {
        val pts = coords.map { it.copyOf() }
        if (pts.size <= 2) return pts
        val lat0 = Math.toRadians(pySum(pts.map { it[1] }) / pts.size)
        val kx = 111_320 * cos(lat0); val ky = 110_540.0
        val xs = DoubleArray(pts.size) { pts[it][0] * kx }
        val ys = DoubleArray(pts.size) { pts[it][1] * ky }

        fun dist(p: Int, a: Int, b: Int): Double {
            val x = xs[p]; val y = ys[p]; val x1 = xs[a]; val y1 = ys[a]
            val dx = xs[b] - x1; val dy = ys[b] - y1
            if (dx == 0.0 && dy == 0.0) return hypot(x - x1, y - y1)
            val t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
            return hypot(x - x1 - t * dx, y - y1 - t * dy)
        }

        val keep = sortedSetOf(0, pts.size - 1)
        val stack = ArrayDeque<Pair<Int, Int>>()
        stack.addLast(0 to pts.size - 1)
        while (stack.isNotEmpty()) {
            val (i, j) = stack.removeLast()
            var k = 0; var dmax = -1.0
            for (q in i + 1 until j) {
                val d = dist(q, i, j)
                if (d > dmax) { k = q; dmax = d }
            }
            if (dmax > tolM) {
                keep.add(k)
                stack.addLast(i to k); stack.addLast(k to j)
            }
        }
        return keep.map { pts[it] }
    }

    /** Python 3.12+ sum() over floats: Neumaier compensated summation (same result bit for bit). */
    fun pySum(xs: List<Double>): Double {
        var s = 0.0; var c = 0.0
        for (x in xs) {
            val t = s + x
            c += if (Math.abs(s) >= Math.abs(x)) (s - t) + x else (x - t) + s
            s = t
        }
        return s + c
    }

    // ---------- downlink over SMS ----------

    /** "S2R <base64url>" that fits one SMS: the route is simplified (10 m, 20 m, 40 m ...) until it does. */
    fun routeSms(shelterId: Long, distanceM: Double, reason: String, coords: List<DoubleArray>): String {
        var tol = 10.0
        while (true) {
            val line = if (coords.isNotEmpty()) simplify(coords, tol) else emptyList()
            val out = ByteBuf()
            out.add(VERSION)
            putVarint(out, shelterId)
            putVarint(out, max(0L, pyRound(distanceM / 10)))
            out.add(REASON_CODES[reason] ?: 0)
            out.addAll(encodePolyline(line).toByteArray(Charsets.US_ASCII))
            val text = SMS_DOWN_PREFIX + b64e(out.toByteArray())
            if (text.length <= SMS_MAX || line.size <= 2) {
                return if (line.size <= 2 && text.length > SMS_MAX) text.substring(0, SMS_MAX) else text
            }
            tol *= 2
        }
    }

    fun parseRouteSms(text: String): RouteSms {
        if (!text.startsWith(SMS_DOWN_PREFIX)) throw WireException("not a route SMS")
        val r = Reader(b64d(text.substring(SMS_DOWN_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        val sid = r.varint(); val dist = r.varint() * 10; val code = r.u8()
        val poly = String(r.take(r.remaining()), Charsets.US_ASCII)
        return RouteSms(sid, dist, REASONS[code] ?: "update", decodePolyline(poly))
    }

    // ---------- emergency declared, by SMS ----------

    /** "S2E <base64url>": u8 version, varint emergency id, u8 kind, ASCII name (<= 40 bytes). */
    /** Same folding as Python wire.ascii_name: dashes/quotes to ASCII, accents dropped, the rest left out. */
    fun asciiName(name: String): String {
        val punct = name.replace('\u2013', '-').replace('\u2014', '-').replace('\u2018', '\'').replace('\u2019', '\'')
            .replace('\u201c', '"').replace('\u201d', '"').replace("\u2026", "...")
        return java.text.Normalizer.normalize(punct, java.text.Normalizer.Form.NFKD).filter { it.code < 128 }
    }

    fun emergencySms(emergencyId: Long, kind: String, name: String): String {
        val out = ByteBuf()
        out.add(VERSION)
        putVarint(out, emergencyId)
        out.add(EMERGENCY_CODES[kind] ?: 0)
        val ascii = asciiName(name).toByteArray(Charsets.US_ASCII)
        out.addAll(if (ascii.size > MAX_EM_NAME) ascii.copyOf(MAX_EM_NAME) else ascii)
        return SMS_EMERGENCY_PREFIX + b64e(out.toByteArray())
    }

    fun parseEmergencySms(text: String): EmergencySms {
        if (!text.startsWith(SMS_EMERGENCY_PREFIX)) throw WireException("not an emergency SMS")
        val r = Reader(b64d(text.substring(SMS_EMERGENCY_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        val id = r.varint(); val code = r.u8()
        return EmergencySms(id, EMERGENCY_KINDS[code] ?: "other", String(r.take(r.remaining()), Charsets.US_ASCII))
    }

    // ---------- receipt for an SMS packet (S2A) ----------

    /** u8 version, varint seq, u8 flags of the packet that arrived. Mirror of wire.ack_sms. */
    fun ackSms(seq: Long, flags: Int): String {
        val out = ByteBuf()
        out.add(VERSION)
        putVarint(out, seq)
        out.add(flags)
        return SMS_ACK_PREFIX + b64e(out.toByteArray())
    }

    fun parseAckSms(text: String): AckSms {
        if (!text.startsWith(SMS_ACK_PREFIX)) throw WireException("not an ack SMS")
        val r = Reader(b64d(text.substring(SMS_ACK_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        return AckSms(r.varint(), r.u8())
    }

    // ---------- how often a phone should report ----------

    /** Mirror of the server's wire.next_ping_s (the server's `n` in a reply always wins). */
    fun nextPingS(status: String, inHazard: Boolean, checkedIn: Boolean, batteryPct: Int?): Int {
        var s = when {
            checkedIn || status == "SAFE" -> 1800
            status == "RESCUE" -> 120
            status == "WATCH" || inHazard -> 300
            else -> 900
        }
        if (batteryPct != null && batteryPct < 15) s *= 3
        else if (batteryPct != null && batteryPct < 30) s *= 2
        return s
    }
}

class WireException(msg: String) : IllegalArgumentException(msg)

/** One location fix. [atMs] = Unix time in milliseconds. */
data class Fix(val atMs: Long, val lat: Double, val lon: Double)

data class Uplink(
    val seq: Long,
    val fixes: List<Fix> = emptyList(),
    val batteryPct: Int? = null,
    val sos: Boolean = false,
    val safe: Boolean = false,
    val atShelter: Long? = null,
    val note: String = "",
    val stateV: Long = 0,
    val report: Int? = null,           // REPORT_KINDS code: "I see a flooded road ..." at the last fix
    val reportPeople: Int = 0,
)

data class EmergencySms(val emergencyId: Long, val kind: String, val name: String)

data class AckSms(val seq: Long, val flags: Int)

data class RouteSms(val shelterId: Long, val distanceM: Long, val reason: String, val coords: List<DoubleArray>)

/** Growable byte list (unsigned values 0..255). */
class ByteBuf {
    private val list = java.io.ByteArrayOutputStream()
    fun add(b: Int) = list.write(b and 0xFF)
    fun addAll(bs: ByteArray) = list.write(bs, 0, bs.size)
    fun toByteArray(): ByteArray = list.toByteArray()
}

class Reader(private val data: ByteArray) {
    private var i = 0
    fun remaining() = data.size - i

    fun u8(): Int {
        if (i >= data.size) throw WireException("packet ends early")
        return data[i++].toInt() and 0xFF
    }

    fun varint(): Long {
        var n = 0L; var shift = 0
        while (true) {
            val b = u8()
            n = n or ((b and 0x7F).toLong() shl shift)
            if (b and 0x80 == 0) return n
            shift += 7
            if (shift > 63) throw WireException("varint too long")
        }
    }

    fun svarint(): Long = Wire.unzigzag(varint())

    fun take(k: Int): ByteArray {
        if (k < 0 || i + k > data.size) throw WireException("packet ends early")
        val b = data.copyOfRange(i, i + k)
        i += k
        return b
    }
}
