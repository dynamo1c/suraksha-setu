package org.surakshasetu.app.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Uplink
import org.surakshasetu.app.wire.Wire
import java.io.File

/**
 * What the phone still has to tell the command center, saved in a file so nothing is lost when the
 * phone restarts or the battery dies.
 *
 *  pending  = fixes + flags (SOS, SAFE, "I reached shelter X", note) not yet put in a packet.
 *  inflight = ONE frozen packet with a fixed seq. Retries resend the same seq, so if the first try
 *             did arrive (but the answer was lost) the server drops the copy as a duplicate.
 */
class UplinkQueue(private val file: File) {
    private val pendingFixes = ArrayList<Fix>()
    private var sos = false
    private var safe = false
    private var atShelter: Long? = null
    private var note = ""
    private var report: Int? = null          // REPORT kind waiting to go
    private var reportPeople = 0
    private var reportNote = ""
    private var inflight: Uplink? = null
    /** A flagged packet (SOS / safe / arrived / report) that left by SMS and has no S2A receipt yet. */
    private var awaiting: Uplink? = null
    private var awaitingSince = 0L

    init { load() }

    @Synchronized fun addFix(f: Fix) {
        // Keep at most 2 x 255 fixes (~2 days at 5 min); the oldest go first.
        pendingFixes.add(f)
        while (pendingFixes.size > 2 * Wire.MAX_FIXES) pendingFixes.removeAt(0)
        save()
    }

    @Synchronized fun markSos(text: String) { sos = true; safe = false; note = text.take(120); save() }
    @Synchronized fun markSafe() { safe = true; sos = false; save() }
    @Synchronized fun markAtShelter(id: Long) { atShelter = id; save() }
    @Synchronized fun markReport(kind: Int, people: Int, text: String) {
        report = kind; reportPeople = people; reportNote = text.take(120); save()
    }

    /** Fixes + flags waiting (shown in the UI as "3 reports queued"). */
    @Synchronized fun size(): Int = pendingFixes.size + (inflight?.fixes?.size ?: 0) + (if (hasFlags()) 1 else 0)

    @Synchronized fun isEmpty() = size() == 0

    @Synchronized fun hasFlags() = sos || safe || atShelter != null || report != null ||
        inflight?.let { it.sos || it.safe || it.atShelter != null || it.report != null } == true

    /**
     * The packet to send now: the inflight one if a send is still open, else pending frozen into a new
     * packet with seq = lastSeq + 1. [nextSeq] gives that number (and stores it).
     */
    @Synchronized fun packet(stateV: Long, battery: Int?, nextSeq: () -> Long): Uplink? {
        inflight?.let { return it.copy(stateV = stateV, batteryPct = battery) }
        if (pendingFixes.isEmpty() && !sos && !safe && atShelter == null && report == null) return null
        val take = pendingFixes.take(Wire.MAX_FIXES)
        // SOS and a report both use the NOTE field: SOS goes first, the report in the next packet.
        val withReport = report != null && !sos
        val u = Uplink(seq = nextSeq(), fixes = take, batteryPct = battery, sos = sos, safe = safe,
            atShelter = atShelter, note = if (sos) note else if (withReport) reportNote else "", stateV = stateV,
            report = if (withReport) report else null, reportPeople = if (withReport) reportPeople else 0)
        pendingFixes.subList(0, take.size).clear()
        sos = false; safe = false; atShelter = null; note = ""
        if (withReport) { report = null; reportPeople = 0; reportNote = "" }
        inflight = u
        save()
        return u
    }

    /** The server acknowledged [seq] (reply `a`): everything up to it is delivered. */
    @Synchronized fun ack(seq: Long) {
        if (inflight != null && seq >= inflight!!.seq) { inflight = null; save() }
    }

    /**
     * The open packet left by SMS. Plain fixes count as delivered (SMS is store-and-forward); a packet
     * with a flag waits for its S2A receipt and is sent again (same seq: the server drops a copy) if
     * none comes within [ACK_WAIT_MS].
     */
    @Synchronized fun sentBySms(now: Long = System.currentTimeMillis()) {
        val u = inflight
        if (u != null && (u.sos || u.safe || u.atShelter != null || u.report != null)) { awaiting = u; awaitingSince = now }
        inflight = null; save()
    }

    /** An S2A receipt arrived. True if it covered the packet we were waiting for. */
    @Synchronized fun receipt(seq: Long): Boolean {
        val a = awaiting ?: return false
        if (seq < a.seq) return false
        awaiting = null; save(); return true
    }

    @Synchronized fun awaitingReceipt() = awaiting != null

    /** No receipt in time: put the packet back to be sent again (to the next gateway). True if it did. */
    @Synchronized fun retryUnreceipted(now: Long = System.currentTimeMillis()): Boolean {
        val a = awaiting ?: return false
        if (now - awaitingSince < ACK_WAIT_MS || inflight != null) return false
        inflight = a; awaiting = null; save(); return true
    }

    @Synchronized fun clear() {
        pendingFixes.clear(); sos = false; safe = false; atShelter = null; note = ""; inflight = null; awaiting = null
        report = null; reportPeople = 0; reportNote = ""; save()
    }

    // ---------- file ----------

    private fun save() {
        val o = JSONObject()
            .put("fixes", fixesJson(pendingFixes))
            .put("sos", sos).put("safe", safe).put("note", note)
            .put("at_shelter", atShelter ?: 0)
            .put("report", report ?: 0).put("report_people", reportPeople).put("report_note", reportNote)
        inflight?.let { o.put("inflight", packetJson(it)) }
        awaiting?.let { o.put("awaiting", packetJson(it)).put("awaiting_since", awaitingSince) }
        val tmp = File(file.path + ".tmp")
        tmp.writeText(o.toString())
        tmp.renameTo(file)          // atomic replace: a crash never leaves half a file
    }

    private fun load() {
        if (!file.exists()) return
        runCatching {
            val o = JSONObject(file.readText())
            pendingFixes += parseFixes(o.getJSONArray("fixes"))
            sos = o.optBoolean("sos"); safe = o.optBoolean("safe"); note = o.optString("note")
            atShelter = o.optLong("at_shelter").takeIf { it > 0 }
            report = o.optInt("report").takeIf { it > 0 }; reportPeople = o.optInt("report_people"); reportNote = o.optString("report_note")
            o.optJSONObject("inflight")?.let { inflight = parsePacket(it) }
            o.optJSONObject("awaiting")?.let { awaiting = parsePacket(it); awaitingSince = o.optLong("awaiting_since") }
        }
    }

    private fun packetJson(u: Uplink) = JSONObject().put("seq", u.seq).put("fixes", fixesJson(u.fixes))
        .put("sos", u.sos).put("safe", u.safe).put("note", u.note).put("at_shelter", u.atShelter ?: 0)
        .put("report", u.report ?: 0).put("report_people", u.reportPeople)

    private fun parsePacket(it: JSONObject) = Uplink(seq = it.getLong("seq"), fixes = parseFixes(it.getJSONArray("fixes")),
        sos = it.optBoolean("sos"), safe = it.optBoolean("safe"), note = it.optString("note"),
        atShelter = it.optLong("at_shelter").takeIf { s -> s > 0 },
        report = it.optInt("report").takeIf { r -> r > 0 }, reportPeople = it.optInt("report_people"))

    companion object {
        const val ACK_WAIT_MS = 4 * 60_000L      // no S2A receipt this long after a flagged SMS: send again
    }

    private fun fixesJson(fs: List<Fix>) = JSONArray().apply {
        fs.forEach { put(JSONArray().put(it.atMs).put(it.lat).put(it.lon)) }
    }

    private fun parseFixes(a: JSONArray) = (0 until a.length()).map {
        val f = a.getJSONArray(it)
        Fix(f.getLong(0), f.getDouble(1), f.getDouble(2))
    }
}
