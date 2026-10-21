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
    const val SMS_END_PREFIX = "S2X "             // emergency over:           "S2X <base64url>"
    const val SMS_ACK_PREFIX = "S2A "             // receipt for an SMS packet: "S2A <base64url>"
    const val SMS_TASK_PREFIX = "S2T "            // rescue task status (citizen)
    const val SMS_MSG_PREFIX = "S2M "             // a message in a rescue thread (citizen or team)
    const val SMS_ASSIGN_PREFIX = "S2K "          // a task for a rescue team
    const val SMS_MAX = 160
    const val MAX_FIXES = 255
    const val MAX_NOTE = 120

    const val F_SOS = 1
    const val F_SAFE = 2
    const val F_AT_SHELTER = 4
    const val F_NOTE = 8
    const val F_REPORT = 16
    const val F_REPLY = 32                        // rescue: a citizen's answer (docs/RESCUE_CONTRACT.md)
    const val F_MSG = 64                          // rescue: a message for a thread
    const val F_ACTION = 128                      // rescue: a team's action
    const val MAX_MSG = 120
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

    /** Rescue codes, mirrors of core/wire.py (docs/RESCUE_CONTRACT.md). */
    val REPLY_KINDS = mapOf(1 to "rescued_yes", 2 to "rescued_no", 3 to "see_team_yes", 4 to "see_team_no", 5 to "cancel_sos")
    val REPLY_REASONS = mapOf(0 to "", 1 to "cant_see_team", 2 to "wrong_place", 3 to "stuck_water", 4 to "stuck_roof",
        5 to "trapped_inside", 6 to "others_need_help", 7 to "medical", 8 to "other")
    val ACTIONS = mapOf(1 to "accept", 2 to "en_route", 3 to "on_scene", 4 to "rescued", 5 to "not_found", 6 to "dismiss",
        7 to "cant_reach", 8 to "need_backup", 9 to "team_sos", 10 to "available", 11 to "off_duty")
    val DISMISS_REASONS = mapOf(1 to "nobody_no_reply", 2 to "safe_elsewhere", 3 to "duplicate", 4 to "false_alarm", 8 to "other")
    val CANT_REACH_REASONS = mapOf(1 to "road_blocked", 2 to "water_too_deep", 3 to "vehicle_problem", 8 to "other")
    val TASK_STATUSES = mapOf(1 to "open", 2 to "assigned", 3 to "en_route", 4 to "on_scene", 5 to "searching",
        6 to "awaiting_confirm", 7 to "closed", 8 to "dismissed", 9 to "cancelled")
    val TASK_STATUS_CODES = TASK_STATUSES.entries.associate { (k, v) -> v to k }
    val QUESTIONS = mapOf(1 to "confirm", 2 to "see_team")
    val QUESTION_CODES = QUESTIONS.entries.associate { (k, v) -> v to k }
    val MSG_FROM = mapOf(1 to "team", 2 to "cc", 3 to "citizen")
    val MSG_FROM_CODES = MSG_FROM.entries.associate { (k, v) -> v to k }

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
        val msgAll = u.msg.toByteArray(Charsets.UTF_8)
        val msg = if (msgAll.size > MAX_MSG) msgAll.copyOf(MAX_MSG) else msgAll
        val reply = u.reply?.takeIf { it != 0 }
        val action = u.action?.takeIf { it != 0 }
        val flags = (if (u.sos) F_SOS else 0) or (if (u.safe) F_SAFE else 0) or
            (if (atShelter != null) F_AT_SHELTER else 0) or (if (note.isNotEmpty()) F_NOTE else 0) or
            (if (u.report != null && u.report != 0) F_REPORT else 0) or (if (reply != null) F_REPLY else 0) or
            (if (msg.isNotEmpty()) F_MSG else 0) or (if (action != null) F_ACTION else 0)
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
        if (reply != null) {
            out.add(reply); out.add(u.replyReason)
            putVarint(out, u.replyPeople.coerceIn(0, MAX_PEOPLE).toLong())
            putVarint(out, max(0L, u.replyTask))
        }
        if (msg.isNotEmpty()) {
            putVarint(out, msg.size.toLong())
            out.addAll(msg)
            putVarint(out, max(0L, u.msgTask))
        }
        if (action != null) {
            out.add(action)
            putVarint(out, max(0L, u.actionTask))
            putVarint(out, u.actionCount.coerceIn(0, MAX_PEOPLE).toLong())
            putVarint(out, max(0L, u.actionPlace))
            out.add(u.actionReason)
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
        var reply: Int? = null; var reason = 0; var rPeople = 0; var rTask = 0L
        if (flags and F_REPLY != 0) {
            reply = r.u8(); reason = r.u8(); val p = r.varint(); rTask = r.varint()
            if (reply !in REPLY_KINDS || p > MAX_PEOPLE) throw WireException("bad reply")
            rPeople = p.toInt()
        }
        var msg = ""; var msgTask = 0L
        if (flags and F_MSG != 0) {
            val k = r.varint()
            if (k > MAX_MSG) throw WireException("message too long")
            msg = String(r.take(k.toInt()), Charsets.UTF_8); msgTask = r.varint()
        }
        var action: Int? = null; var aTask = 0L; var aCount = 0; var aPlace = 0L; var aReason = 0
        if (flags and F_ACTION != 0) {
            action = r.u8(); aTask = r.varint(); val c = r.varint(); aPlace = r.varint(); aReason = r.u8()
            if (action !in ACTIONS || c > MAX_PEOPLE) throw WireException("bad action")
            aCount = c.toInt()
        }
        return Uplink(
            seq = seq, fixes = fixes,
            batteryPct = if (batt == BATTERY_UNKNOWN.toLong()) null else min(batt, 100L).toInt(),
            sos = flags and F_SOS != 0, safe = flags and F_SAFE != 0,
            atShelter = shelter, note = note, stateV = stateV, report = report, reportPeople = people,
            reply = reply, replyReason = reason, replyPeople = rPeople, replyTask = rTask, msg = msg, msgTask = msgTask,
            action = action, actionTask = aTask, actionCount = aCount, actionPlace = aPlace, actionReason = aReason,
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
        reply = if (last) u.reply else null, replyReason = u.replyReason, replyPeople = u.replyPeople, replyTask = u.replyTask,
        msg = if (last) u.msg else "", msgTask = u.msgTask,
        action = if (last) u.action else null, actionTask = u.actionTask, actionCount = u.actionCount,
        actionPlace = u.actionPlace, actionReason = u.actionReason,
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

    /** "S2X <base64url>": u8 version, varint emergency id. Mirror of wire.end_sms. */
    fun endSms(emergencyId: Long): String {
        val out = ByteBuf()
        out.add(VERSION)
        putVarint(out, emergencyId)
        return SMS_END_PREFIX + b64e(out.toByteArray())
    }

    fun parseEndSms(text: String): Long {
        if (!text.startsWith(SMS_END_PREFIX)) throw WireException("not an emergency-over SMS")
        val r = Reader(b64d(text.substring(SMS_END_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        return r.varint()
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

    // ---------- rescue downlink texts (S2T / S2M / S2K, mirrors of core/wire.py) ----------

    /** At most [n] bytes, never ending inside a UTF-8 character. */
    fun cutUtf8(b: ByteArray, n: Int): ByteArray {
        if (b.size <= n) return b
        var k = max(n, 0)
        while (k > 0 && (b[k - 1].toInt() and 0xC0) == 0x80) k--
        if (k > 0 && (b[k - 1].toInt() and 0xFF) >= 0xC0) k--
        return b.copyOf(k)
    }

    private fun fit(prefix: String, head: ByteArray, tail: ByteArray): String {
        val room = (SMS_MAX - prefix.length) * 3 / 4 - head.size
        return prefix + b64e(head + cutUtf8(tail, max(room, 0)))
    }

    fun taskSms(taskId: Long, status: String, question: String?, teamDistanceM: Double?, team: String): String {
        val h = ByteBuf()
        h.add(VERSION); putVarint(h, taskId)
        h.add(TASK_STATUS_CODES.getValue(status)); h.add(question?.let { QUESTION_CODES[it] } ?: 0)
        putVarint(h, max(0L, pyRound((teamDistanceM ?: 0.0) / 10.0)))
        return fit(SMS_TASK_PREFIX, h.toByteArray(), cutUtf8(team.toByteArray(Charsets.UTF_8), 24))
    }

    fun parseTaskSms(text: String): TaskSms {
        if (!text.startsWith(SMS_TASK_PREFIX)) throw WireException("not a task SMS")
        val r = Reader(b64d(text.substring(SMS_TASK_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        val id = r.varint(); val st = r.u8(); val q = r.u8(); val d = r.varint()
        val status = TASK_STATUSES[st] ?: throw WireException("bad status")
        return TaskSms(id, status, QUESTIONS[q], d * 10, String(r.take(r.remaining()), Charsets.UTF_8))
    }

    fun msgSms(taskId: Long, msgId: Long, sender: String, name: String, text: String): String {
        val nm = cutUtf8(name.toByteArray(Charsets.UTF_8), 20)
        val h = ByteBuf()
        h.add(VERSION); putVarint(h, taskId); putVarint(h, msgId)
        h.add(MSG_FROM_CODES.getValue(sender)); h.add(nm.size); h.addAll(nm)
        return fit(SMS_MSG_PREFIX, h.toByteArray(), text.toByteArray(Charsets.UTF_8))
    }

    fun parseMsgSms(text: String): MsgSms {
        if (!text.startsWith(SMS_MSG_PREFIX)) throw WireException("not a message SMS")
        val r = Reader(b64d(text.substring(SMS_MSG_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        val tid = r.varint(); val mid = r.varint(); val from = r.u8(); val k = r.u8()
        val name = String(r.take(k), Charsets.UTF_8)
        return MsgSms(tid, mid, MSG_FROM[from] ?: "cc", name, String(r.take(r.remaining()), Charsets.UTF_8))
    }

    fun assignSms(taskId: Long, kind: String, priority: Double, lat: Double, lon: Double, people: Int, label: String): String {
        val h = ByteBuf()
        h.add(VERSION); putVarint(h, taskId)
        h.add(if (kind == "zone") 1 else 0); h.add(pyRound(priority).coerceIn(0, 255).toInt())
        putVarint(h, zigzag(pyRound(lat * SCALE))); putVarint(h, zigzag(pyRound(lon * SCALE)))
        putVarint(h, people.coerceIn(0, MAX_PEOPLE).toLong())
        return fit(SMS_ASSIGN_PREFIX, h.toByteArray(), cutUtf8(label.toByteArray(Charsets.UTF_8), 30))
    }

    fun parseAssignSms(text: String): AssignSms {
        if (!text.startsWith(SMS_ASSIGN_PREFIX)) throw WireException("not an assignment SMS")
        val r = Reader(b64d(text.substring(SMS_ASSIGN_PREFIX.length)))
        if (r.u8() != VERSION) throw WireException("unknown version")
        val id = r.varint(); val kind = r.u8(); val prio = r.u8()
        val lat = r.svarint() / SCALE; val lon = r.svarint() / SCALE; val people = r.varint()
        return AssignSms(id, if (kind == 1) "zone" else "cluster", prio, lat, lon, people.toInt(), String(r.take(r.remaining()), Charsets.UTF_8))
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
    val reply: Int? = null,            // REPLY_KINDS code: a citizen's answer about their rescue
    val replyReason: Int = 0,          // REPLY_REASONS code
    val replyPeople: Int = 0,          // people still there
    val replyTask: Long = 0,           // 0 = my active task
    val msg: String = "",              // a message for a thread
    val msgTask: Long = 0,             // citizen: 0 = my active task; team: 0 = the team channel
    val action: Int? = null,           // ACTIONS code (rescue team app)
    val actionTask: Long = 0,
    val actionCount: Int = 0,
    val actionPlace: Long = 0,
    val actionReason: Int = 0,
)

data class TaskSms(val taskId: Long, val status: String, val question: String?, val teamDistanceM: Long, val team: String)
data class MsgSms(val taskId: Long, val msgId: Long, val sender: String, val name: String, val text: String)
data class AssignSms(val taskId: Long, val kind: String, val priority: Int, val lat: Double, val lon: Double, val people: Int, val label: String)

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
