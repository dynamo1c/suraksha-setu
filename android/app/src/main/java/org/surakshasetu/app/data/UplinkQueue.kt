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
 *  pending  = fixes + flags (SOS, SAFE, "I reached shelter X", note, a rescue reply, messages) not yet put in a packet.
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
    private var reply: Int? = null           // REPLY kind waiting to go (only the newest answer matters)
    private var replyReason = 0
    private var replyPeople = 0
    private var replyTask = 0L
    private var replyNote = ""
    private val msgs = ArrayList<Pair<String, Long>>()   // thread messages waiting (text, task id); one per packet
    private var inflight: Uplink? = null
    /** Flagged packets (SOS / safe / arrived / report / reply / message) that left by SMS with no S2A receipt yet, with when they left. */
    private val awaiting = ArrayList<Pair<Uplink, Long>>()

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

    /** An answer about my rescue (Wire REPLY_KINDS / REPLY_REASONS); [note] goes with reason "other". */
    @Synchronized fun markReply(kind: Int, reason: Int, people: Int, task: Long, note: String = "") {
        reply = kind; replyReason = reason; replyPeople = people; replyTask = task; replyNote = note.take(120); save()
    }

    /** A message for my rescue's thread. */
    @Synchronized fun markMsg(text: String, task: Long) { msgs.add(text.take(120) to task); save() }

    /** Fixes + flags waiting (shown in the UI as "3 reports queued"). */
    @Synchronized fun size(): Int = pendingFixes.size + (inflight?.fixes?.size ?: 0) + (if (hasFlags()) 1 else 0)

    @Synchronized fun isEmpty() = size() == 0

    @Synchronized fun hasFlags() = sos || safe || atShelter != null || report != null || reply != null || msgs.isNotEmpty() ||
        inflight?.let { flagged(it) } == true

    private fun flagged(u: Uplink) = u.sos || u.safe || u.atShelter != null || u.report != null || u.reply != null || u.msg.isNotEmpty()

    /**
     * The packet to send now: the inflight one if a send is still open, else pending frozen into a new
     * packet with seq = lastSeq + 1. [nextSeq] gives that number (and stores it).
     */
    @Synchronized fun packet(stateV: Long, battery: Int?, nextSeq: () -> Long): Uplink? {
        inflight?.let { return it.copy(stateV = stateV, batteryPct = battery) }
        if (pendingFixes.isEmpty() && !sos && !safe && atShelter == null && report == null && reply == null && msgs.isEmpty()) return null
        val take = pendingFixes.take(Wire.MAX_FIXES)
        // SOS, a report and a reply's "other" text all use the NOTE field: SOS first, then the report, then the reply.
        val withReport = report != null && !sos
        val withReply = reply != null && !sos && !withReport
        val m = msgs.firstOrNull()
        val u = Uplink(seq = nextSeq(), fixes = take, batteryPct = battery, sos = sos, safe = safe,
            atShelter = atShelter, note = if (sos) note else if (withReport) reportNote else if (withReply) replyNote else "", stateV = stateV,
            report = if (withReport) report else null, reportPeople = if (withReport) reportPeople else 0,
            reply = if (withReply) reply else null, replyReason = if (withReply) replyReason else 0,
            replyPeople = if (withReply) replyPeople else 0, replyTask = if (withReply) replyTask else 0,
            msg = m?.first ?: "", msgTask = m?.second ?: 0)
        pendingFixes.subList(0, take.size).clear()
        sos = false; safe = false; atShelter = null; note = ""
        if (withReport) { report = null; reportPeople = 0; reportNote = "" }
        if (withReply) { reply = null; replyReason = 0; replyPeople = 0; replyTask = 0; replyNote = "" }
        if (m != null) msgs.removeAt(0)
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
        if (u != null && flagged(u)) awaiting.add(u to now)
        inflight = null; save()
    }

    /**
     * An S2A receipt arrived. True if it covered a packet we were waiting for. A packet split into several
     * texts uses seq, seq+1 ...; the flags (and so the receipt) ride on its last text.
     */
    @Synchronized fun receipt(seq: Long): Boolean {
        val hit = awaiting.filter { seq in it.first.seq..(it.first.seq + MAX_TEXTS) }.maxByOrNull { it.first.seq } ?: return false
        awaiting.remove(hit); save(); return true
    }

    @Synchronized fun awaitingReceipt() = awaiting.isNotEmpty()

    /** Thread messages not delivered yet: waiting, in the open packet, or sent by SMS without a receipt. */
    @Synchronized fun undeliveredMsgs(): Set<String> =
        (msgs.map { it.first } + listOfNotNull(inflight?.msg) + awaiting.map { it.first.msg }).filter { it.isNotEmpty() }.toSet()

    /** No receipt in time: put the packet back to be sent again (to the next gateway). True if it did. */
    @Synchronized fun retryUnreceipted(now: Long = System.currentTimeMillis()): Boolean {
        if (inflight != null) return false
        val a = awaiting.firstOrNull { now - it.second >= ACK_WAIT_MS } ?: return false
        awaiting.remove(a); inflight = a.first; save(); return true
    }

    @Synchronized fun clear() {
        pendingFixes.clear(); sos = false; safe = false; atShelter = null; note = ""; inflight = null; awaiting.clear()
        report = null; reportPeople = 0; reportNote = ""
        reply = null; replyReason = 0; replyPeople = 0; replyTask = 0; replyNote = ""; msgs.clear(); save()
    }

    // ---------- file ----------

    private fun save() {
        val o = JSONObject()
            .put("fixes", fixesJson(pendingFixes))
            .put("sos", sos).put("safe", safe).put("note", note)
            .put("at_shelter", atShelter ?: 0)
            .put("report", report ?: 0).put("report_people", reportPeople).put("report_note", reportNote)
            .put("reply", reply ?: 0).put("reply_reason", replyReason).put("reply_people", replyPeople)
            .put("reply_task", replyTask).put("reply_note", replyNote)
            .put("msgs", JSONArray().apply { msgs.forEach { put(JSONArray().put(it.first).put(it.second)) } })
        inflight?.let { o.put("inflight", packetJson(it)) }
        o.put("awaiting_list", JSONArray().apply { awaiting.forEach { put(packetJson(it.first).put("since", it.second)) } })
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
            reply = o.optInt("reply").takeIf { it > 0 }; replyReason = o.optInt("reply_reason"); replyPeople = o.optInt("reply_people")
            replyTask = o.optLong("reply_task"); replyNote = o.optString("reply_note")
            o.optJSONArray("msgs")?.let { a -> for (i in 0 until a.length()) a.getJSONArray(i).let { msgs.add(it.getString(0) to it.getLong(1)) } }
            o.optJSONObject("inflight")?.let { inflight = parsePacket(it) }
            o.optJSONObject("awaiting")?.let { awaiting.add(parsePacket(it) to o.optLong("awaiting_since")) }      // older file
            o.optJSONArray("awaiting_list")?.let { a -> for (i in 0 until a.length()) a.getJSONObject(i).let { awaiting.add(parsePacket(it) to it.optLong("since")) } }
        }
    }

    private fun packetJson(u: Uplink) = JSONObject().put("seq", u.seq).put("fixes", fixesJson(u.fixes))
        .put("sos", u.sos).put("safe", u.safe).put("note", u.note).put("at_shelter", u.atShelter ?: 0)
        .put("report", u.report ?: 0).put("report_people", u.reportPeople)
        .put("reply", u.reply ?: 0).put("reply_reason", u.replyReason).put("reply_people", u.replyPeople).put("reply_task", u.replyTask)
        .put("msg", u.msg).put("msg_task", u.msgTask)

    private fun parsePacket(it: JSONObject) = Uplink(seq = it.getLong("seq"), fixes = parseFixes(it.getJSONArray("fixes")),
        sos = it.optBoolean("sos"), safe = it.optBoolean("safe"), note = it.optString("note"),
        atShelter = it.optLong("at_shelter").takeIf { s -> s > 0 },
        report = it.optInt("report").takeIf { r -> r > 0 }, reportPeople = it.optInt("report_people"),
        reply = it.optInt("reply").takeIf { r -> r > 0 }, replyReason = it.optInt("reply_reason"), replyPeople = it.optInt("reply_people"),
        replyTask = it.optLong("reply_task"), msg = it.optString("msg"), msgTask = it.optLong("msg_task"))

    companion object {
        const val ACK_WAIT_MS = 4 * 60_000L      // no S2A receipt this long after a flagged SMS: send again
        const val MAX_TEXTS = 8                  // texts one packet can take (60 fixes ~ 4)
    }

    private fun fixesJson(fs: List<Fix>) = JSONArray().apply {
        fs.forEach { put(JSONArray().put(it.atMs).put(it.lat).put(it.lon)) }
    }

    private fun parseFixes(a: JSONArray) = (0 until a.length()).map {
        val f = a.getJSONArray(it)
        Fix(f.getLong(0), f.getDouble(1), f.getDouble(2))
    }
}
