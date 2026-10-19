package org.surakshasetu.app.rescue.data

import org.json.JSONArray
import org.json.JSONObject
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Uplink
import org.surakshasetu.app.wire.Wire
import java.io.File

/**
 * Everything the team still has to tell the command center (docs/RESCUE_CONTRACT.md, "exactly once"),
 * in ONE file written atomically after every change, so nothing is lost when the phone restarts, the
 * app is killed or the battery dies.
 *
 *  items    = actions (on the way, rescued 4 ...) and messages, in the order they were made. One item
 *             rides in one Wire packet with the location fixes gathered so far.
 *  inflight = the ONE packet on its way, frozen with its seq. Every retry (data or SMS, any gateway)
 *             resends the SAME seq, so a packet that did arrive is dropped by the server as a copy.
 *  order    = no newer packet is made while one is in flight. The server keeps only the highest seq
 *             per device, so a newer seq arriving first would make it ignore the older packet; waiting
 *             for the answer (data) or the S2A receipt (SMS) keeps the order and loses nothing.
 *
 * Over SMS a packet with an item waits for its S2A receipt; with none in [ACK_WAIT_MS] it goes again
 * (same seq, next gateway). After [MAX_SMS_TRIES] it is released as "unconfirmed" (the team sees it and
 * can send it again) so one lost receipt never blocks the team's later actions. Plain location packets
 * by SMS count as sent (store-and-forward; a newer fix follows anyway).
 *
 * The seq counter lives in this same file (not in SharedPreferences, whose writes are asynchronous), so a
 * crash can never hand out a seq twice.
 *
 * Pure Kotlin + org.json: unit-tested on the JVM (TeamOutboxTest). [clock] is replaceable for tests.
 */
class TeamOutbox(private val file: File, private val clock: () -> Long = System::currentTimeMillis) {

    data class Item(
        val id: Long,
        val kind: String,                  // KIND_ACTION | KIND_MSG
        val action: Int = 0,               // Wire.ACTIONS code
        val task: Long = 0,                // action: the task (0 = team-wide); message: 0 = the team channel
        val count: Int = 0,                // rescued: people
        val place: Long = 0,               // rescued: drop-off shelter id (0 = none)
        val reason: Int = 0,               // dismiss / can't reach reason code
        val text: String = "",             // message text, or the action's free text (NOTE)
        val createdAt: Long = 0,
        val state: String = QUEUED,        // QUEUED, SENDING, SMS, DELIVERED, UNCONFIRMED, FAILED
        val seq: Long = 0,
        val via: String = "",              // "data" | "sms"
        val doneAt: Long = 0,
        val error: String? = null,
    ) {
        val pending: Boolean get() = state == QUEUED || state == SENDING || state == SMS
    }

    /** The frozen packet in flight. [smsAt] = when it last left by SMS (0 = never). */
    data class Packet(val seq: Long, val fixes: List<Fix>, val itemId: Long?, val attempts: Int = 0,
                      val smsAt: Long = 0, val smsTries: Int = 0)

    private val fixes = ArrayList<Fix>()
    private val items = ArrayList<Item>()
    private var inflight: Packet? = null
    private var lastSeq = 0L
    private var lastItemId = 0L

    init { load() }

    // ---------- adding ----------

    @Synchronized fun addFix(f: Fix) {
        fixes.add(f)
        while (fixes.size > Wire.MAX_FIXES) fixes.removeAt(0)       // oldest first: the newest position matters most
        save()
    }

    /** Queues a team action (Wire.ACTIONS code). Returns the item id. */
    @Synchronized fun action(action: Int, task: Long = 0, count: Int = 0, place: Long = 0, reason: Int = 0, note: String = ""): Long =
        add(Item(++lastItemId, KIND_ACTION, action = action, task = task, count = count, place = place, reason = reason,
            text = note.trim(), createdAt = clock()))

    /** Queues a message for a task thread ([task] > 0) or the team channel (0). Returns the item id. */
    @Synchronized fun message(task: Long, text: String): Long =
        add(Item(++lastItemId, KIND_MSG, task = task, text = text.trim(), createdAt = clock()))

    private fun add(i: Item): Long {
        items.add(i)
        trim()
        save()
        return i.id
    }

    /** Sends an unconfirmed / failed item again, as a new item (new seq) at the end of the queue. */
    @Synchronized fun resend(id: Long): Long? {
        val old = items.firstOrNull { it.id == id && (it.state == UNCONFIRMED || it.state == FAILED) } ?: return null
        replace(old.copy(state = RESENT))
        return add(old.copy(id = ++lastItemId, state = QUEUED, seq = 0, via = "", doneAt = 0, error = null, createdAt = clock()))
    }

    // ---------- sending ----------

    /**
     * The packet to send now: the one in flight, else a new one (the oldest queued item + every fix
     * gathered so far) with the next seq. Null = nothing to send.
     */
    @Synchronized fun next(): Packet? {
        inflight?.let { return it }
        val item = items.firstOrNull { it.state == QUEUED }
        if (item == null && fixes.isEmpty()) return null
        val p = Packet(seq = ++lastSeq, fixes = ArrayList(fixes), itemId = item?.id)
        fixes.clear()
        if (item != null) replace(item.copy(state = SENDING, seq = p.seq))
        inflight = p
        save()
        return p
    }

    /** The Wire uplink for [p] (state_v and battery are added at send time; they do not change the meaning). */
    @Synchronized fun uplink(p: Packet, stateV: Long, battery: Int?): Uplink {
        val it = p.itemId?.let { id -> items.firstOrNull { i -> i.id == id } }
        val base = Uplink(seq = p.seq, fixes = p.fixes, batteryPct = battery, stateV = stateV)
        return when (it?.kind) {
            KIND_ACTION -> base.copy(action = it.action, actionTask = it.task, actionCount = it.count,
                actionPlace = it.place, actionReason = it.reason, note = it.text)
            KIND_MSG -> base.copy(msg = it.text, msgTask = it.task)
            else -> base
        }
    }

    /** Counts a try of the packet in flight; returns how many tries came before (0 = the first ever). */
    @Synchronized fun markAttempt(): Int {
        val p = inflight ?: return 0
        inflight = p.copy(attempts = p.attempts + 1)
        save()
        return p.attempts
    }

    /** The server answered for [seq] (reply `a`): the packet and its item are delivered. */
    @Synchronized fun delivered(seq: Long, via: String = "data"): Boolean {
        val p = inflight ?: return false
        if (seq < p.seq) return false
        finish(p, DELIVERED, via)
        return true
    }

    /** The server refused the packet for good (HTTP 4xx): drop it, show the item as failed. */
    @Synchronized fun rejected(seq: Long, error: String) {
        val p = inflight ?: return
        if (p.seq != seq) return
        finish(p, FAILED, "data", error)
    }

    /**
     * The server says our very first send of [seq] was a copy: it already holds a higher seq for this
     * device (app reinstalled, data cleared, a second phone signed in as the same member). The packet
     * was NOT applied, so it goes again with a seq above anything the server can hold.
     */
    @Synchronized fun reseq(minSeq: Long) {
        val p = inflight ?: return
        lastSeq = maxOf(lastSeq, minSeq) + 1
        inflight = p.copy(seq = lastSeq, attempts = 0, smsAt = 0, smsTries = 0)
        p.itemId?.let { id -> items.firstOrNull { it.id == id }?.let { replace(it.copy(seq = lastSeq)) } }
        save()
    }

    /** Never hand out a seq at or below [seq] (e.g. the member's stored seq from the login answer). */
    @Synchronized fun bumpSeq(seq: Long) {
        if (seq > lastSeq) { lastSeq = seq; save() }
    }

    /** True if the packet in flight should go by SMS now (never sent by SMS, or no receipt in time). */
    @Synchronized fun smsDue(): Boolean {
        val p = inflight ?: return false
        return p.smsAt == 0L || clock() - p.smsAt >= ACK_WAIT_MS
    }

    /** True if the packet in flight carries an action or a message (it waits for a receipt over SMS). */
    @Synchronized fun inflightHasItem(): Boolean = inflight?.itemId != null

    /** True if the packet in flight already left by SMS once (a resend goes to the next gateway). */
    @Synchronized fun inflightWentBySms(): Boolean = (inflight?.smsAt ?: 0L) > 0L

    /**
     * The packet in flight left by SMS. Plain fixes: done. With an item: wait for the S2A receipt
     * (or a data answer) before anything newer goes.
     */
    @Synchronized fun sentBySms() {
        val p = inflight ?: return
        if (p.itemId == null) { inflight = null; save(); return }
        inflight = p.copy(smsAt = clock(), smsTries = p.smsTries + 1)
        p.itemId.let { id -> items.firstOrNull { it.id == id }?.let { replace(it.copy(state = SMS, via = "sms")) } }
        save()
    }

    /**
     * Called before each send: a packet that went by SMS [MAX_SMS_TRIES] times with no receipt is
     * released as UNCONFIRMED so the queue moves on. True if it did.
     */
    @Synchronized fun releaseUnreceipted(): Boolean {
        val p = inflight ?: return false
        if (p.itemId == null || p.smsTries < MAX_SMS_TRIES || clock() - p.smsAt < ACK_WAIT_MS) return false
        finish(p, UNCONFIRMED, "sms", "no receipt after $MAX_SMS_TRIES texts")
        return true
    }

    /**
     * The server took the packet but refused its action / message (reply `e`, or an SMS "Not done: ..."):
     * e.g. "wait for a reply: 6 min left". Not sent again (it would be refused again); the team sees why.
     */
    @Synchronized fun refused(itemId: Long, text: String) {
        val i = items.firstOrNull { it.id == itemId } ?: return
        replace(i.copy(state = REFUSED, error = text, doneAt = clock()))
        if (inflight?.itemId == itemId) inflight = null
        save()
    }

    /** The newest action / message that went by SMS (an SMS refusal names no seq: it is about that one). */
    @Synchronized fun latestBySms(): Item? = items.lastOrNull { it.via == "sms" && (it.state == SMS || it.state == DELIVERED || it.state == UNCONFIRMED) }

    /** An "S2A" receipt for [seq]: the packet (or an earlier one released as unconfirmed) arrived. */
    @Synchronized fun receipt(seq: Long): Boolean {
        var hit = false
        val p = inflight
        if (p != null && p.smsAt > 0 && seq >= p.seq) { finish(p, DELIVERED, "sms"); hit = true }
        items.filter { it.state == UNCONFIRMED && it.seq in 1..seq }.forEach {
            replace(it.copy(state = DELIVERED, via = "sms", doneAt = clock(), error = null)); hit = true
        }
        if (hit) save()
        return hit
    }

    private fun finish(p: Packet, state: String, via: String, error: String? = null) {
        p.itemId?.let { id ->
            items.firstOrNull { it.id == id }?.let { replace(it.copy(state = state, via = via, doneAt = clock(), error = error)) }
        }
        inflight = null
        trim()
        save()
    }

    // ---------- reading (UI) ----------

    @Synchronized fun items(): List<Item> = items.toList()
    @Synchronized fun pendingItems(): List<Item> = items.filter { it.pending }
    @Synchronized fun inflight(): Packet? = inflight
    @Synchronized fun fixCount(): Int = fixes.size + (inflight?.fixes?.size ?: 0)
    @Synchronized fun seq(): Long = lastSeq

    /** What waits: queued fixes + actions / messages not delivered yet (the "n queued" chip). */
    @Synchronized fun size(): Int = fixCount() + items.count { it.pending }

    /** Signing out of a team: forget its queue (the seq counter stays: it only ever grows). */
    @Synchronized fun clear() {
        fixes.clear(); items.clear(); inflight = null; save()
    }

    // ---------- file ----------

    /** Keeps every pending item and the newest [KEEP_DONE] finished ones (delivery states in the UI). */
    private fun trim() {
        val done = items.filter { !it.pending }
        if (done.size > KEEP_DONE) {
            val drop = done.sortedBy { it.id }.take(done.size - KEEP_DONE).map { it.id }.toSet()
            items.removeAll { it.id in drop }
        }
    }

    private fun replace(i: Item) {
        val k = items.indexOfFirst { it.id == i.id }
        if (k >= 0) items[k] = i
    }

    private fun save() {
        val o = JSONObject().put("last_seq", lastSeq).put("last_item", lastItemId)
            .put("fixes", fixesJson(fixes))
            .put("items", JSONArray().apply { items.forEach { put(itemJson(it)) } })
        inflight?.let {
            o.put("inflight", JSONObject().put("seq", it.seq).put("fixes", fixesJson(it.fixes)).put("item", it.itemId ?: 0)
                .put("attempts", it.attempts).put("sms_at", it.smsAt).put("sms_tries", it.smsTries))
        }
        file.parentFile?.mkdirs()
        val tmp = File(file.path + ".tmp")
        tmp.writeText(o.toString())
        if (!tmp.renameTo(file)) { file.delete(); tmp.renameTo(file) }    // atomic replace on Android; Windows JVM tests need the delete
    }

    private fun load() {
        if (!file.exists()) return
        runCatching {
            val o = JSONObject(file.readText())
            lastSeq = o.optLong("last_seq"); lastItemId = o.optLong("last_item")
            fixes += parseFixes(o.optJSONArray("fixes"))
            val a = o.optJSONArray("items") ?: JSONArray()
            for (k in 0 until a.length()) items += parseItem(a.getJSONObject(k))
            o.optJSONObject("inflight")?.let {
                inflight = Packet(it.getLong("seq"), parseFixes(it.optJSONArray("fixes")), it.optLong("item").takeIf { i -> i > 0 },
                    it.optInt("attempts"), it.optLong("sms_at"), it.optInt("sms_tries"))
            }
            // A crash between "frozen" and "saved": an item marked SENDING with no packet goes back to the queue.
            items.forEachIndexed { k, i -> if (i.state == SENDING && inflight?.itemId != i.id) items[k] = i.copy(state = QUEUED, seq = 0) }
        }
    }

    private fun itemJson(i: Item) = JSONObject().put("id", i.id).put("kind", i.kind).put("action", i.action).put("task", i.task)
        .put("count", i.count).put("place", i.place).put("reason", i.reason).put("text", i.text).put("created", i.createdAt)
        .put("state", i.state).put("seq", i.seq).put("via", i.via).put("done", i.doneAt).put("error", i.error ?: "")

    private fun parseItem(o: JSONObject) = Item(o.getLong("id"), o.getString("kind"), o.optInt("action"), o.optLong("task"),
        o.optInt("count"), o.optLong("place"), o.optInt("reason"), o.optString("text"), o.optLong("created"),
        o.optString("state", QUEUED), o.optLong("seq"), o.optString("via"), o.optLong("done"), o.optString("error").ifBlank { null })

    private fun fixesJson(fs: List<Fix>) = JSONArray().apply { fs.forEach { put(JSONArray().put(it.atMs).put(it.lat).put(it.lon)) } }

    private fun parseFixes(a: JSONArray?): List<Fix> = if (a == null) emptyList() else (0 until a.length()).map {
        val f = a.getJSONArray(it)
        Fix(f.getLong(0), f.getDouble(1), f.getDouble(2))
    }

    companion object {
        const val KIND_ACTION = "action"
        const val KIND_MSG = "msg"
        const val QUEUED = "queued"
        const val SENDING = "sending"
        const val SMS = "sms"                       // left by SMS, receipt not back yet
        const val DELIVERED = "delivered"
        const val UNCONFIRMED = "unconfirmed"       // went by SMS, never receipted
        const val FAILED = "failed"                 // the server refused it (4xx)
        const val REFUSED = "refused"               // arrived, but the rules said no (reply `e`)
        const val RESENT = "resent"   // replaced by a new copy ("Send again")
        const val ACK_WAIT_MS = 4 * 60_000L         // no S2A receipt this long after an SMS: send again
        const val MAX_SMS_TRIES = 3
        const val KEEP_DONE = 60
    }
}
