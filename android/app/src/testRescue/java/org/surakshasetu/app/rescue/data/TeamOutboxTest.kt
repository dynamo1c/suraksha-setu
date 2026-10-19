package org.surakshasetu.app.rescue.data

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Wire
import java.io.File
import java.nio.file.Files

/** The outbox: one seq per packet, the same seq on every retry, strict order, receipts, and a file that survives a restart. */
class TeamOutboxTest {
    private lateinit var dir: File
    private lateinit var file: File
    private var now = 1_000_000L
    private fun box() = TeamOutbox(file) { now }
    private val fix1 = Fix(1_701_680_400_000L, 12.9716, 80.2209)
    private val fix2 = Fix(1_701_680_430_000L, 12.9718, 80.2211)

    @Before fun setUp() { dir = Files.createTempDirectory("outbox").toFile(); file = File(dir, "team_outbox.json") }
    @After fun tearDown() { dir.deleteRecursively() }

    @Test fun emptyOutboxHasNothingToSend() {
        val b = box()
        assertNull(b.next())
        assertEquals(0, b.size())
    }

    @Test fun seqGrowsAndARetryKeepsTheSameSeq() {
        val b = box()
        b.addFix(fix1)
        b.action(TeamLogic.A_EN_ROUTE, task = 17)
        val p = b.next()!!
        assertEquals(1L, p.seq)
        assertEquals(listOf(fix1), p.fixes)
        assertEquals(0, b.markAttempt())
        // Network error: the next try gets the very same packet.
        assertEquals(p.seq, b.next()!!.seq)
        assertEquals(1, b.markAttempt())
        assertTrue(b.delivered(1))
        assertEquals(TeamOutbox.DELIVERED, b.items().single().state)
        // Nothing left but a later fix: a new packet, seq 2.
        b.addFix(fix2)
        assertEquals(2L, b.next()!!.seq)
    }

    @Test fun aNewerPacketNeverOvertakesTheOneInFlight() {
        val b = box()
        b.action(TeamLogic.A_ACCEPT, task = 17)
        b.action(TeamLogic.A_EN_ROUTE, task = 17)
        b.message(17, "On our way")
        val first = b.next()!!
        b.addFix(fix1)
        // Still the first packet until it is answered for.
        assertEquals(first, b.next())
        assertEquals(3, b.pendingItems().size)
        b.delivered(first.seq)
        val second = b.next()!!
        assertEquals(2L, second.seq)
        assertEquals(TeamLogic.A_EN_ROUTE, b.items().first { it.id == second.itemId }.action)
        assertEquals(listOf(fix1), second.fixes)                    // fixes ride with the next packet
        b.delivered(2)
        val third = b.next()!!
        assertEquals(TeamOutbox.KIND_MSG, b.items().first { it.id == third.itemId }.kind)
    }

    @Test fun uplinkCarriesTheActionOrTheMessage() {
        val b = box()
        b.addFix(fix1)
        b.action(TeamLogic.A_RESCUED, task = 17, count = 4, place = 116)
        val p = b.next()!!
        val u = Wire.decodeUplink(Wire.encodeUplink(b.uplink(p, stateV = 99, battery = 55)))
        assertEquals(1L, u.seq); assertEquals(99L, u.stateV); assertEquals(55, u.batteryPct)
        assertEquals(TeamLogic.A_RESCUED, u.action); assertEquals(17L, u.actionTask); assertEquals(4, u.actionCount); assertEquals(116L, u.actionPlace)
        assertEquals("", u.msg)
        b.delivered(1)

        b.action(TeamLogic.A_DISMISS, task = 17, reason = 8, note = "house empty, neighbours say family left")
        val d = Wire.decodeUplink(Wire.encodeUplink(b.uplink(b.next()!!, 0, null)))
        assertEquals(TeamLogic.A_DISMISS, d.action); assertEquals(8, d.actionReason); assertEquals("house empty, neighbours say family left", d.note)
        b.delivered(2)

        b.message(0, "Need water for 20")
        val m = Wire.decodeUplink(Wire.encodeUplink(b.uplink(b.next()!!, 0, null)))
        assertEquals("Need water for 20", m.msg); assertEquals(0L, m.msgTask); assertNull(m.action)
    }

    @Test fun survivesARestartMidSend() {
        val b = box()
        b.addFix(fix1)
        b.action(TeamLogic.A_ON_SCENE, task = 17)
        b.message(17, "We are here")
        val p = b.next()!!
        b.markAttempt()
        // App killed. A new process reads the same file: the same packet, same seq, and the queue behind it.
        val b2 = box()
        val again = b2.next()!!
        assertEquals(p.seq, again.seq)
        assertEquals(p.fixes, again.fixes)
        assertEquals(p.itemId, again.itemId)
        assertEquals(1, again.attempts)
        assertEquals(2, b2.pendingItems().size)
        b2.delivered(p.seq)
        assertEquals(2L, b2.next()!!.seq)                            // the counter survived too
    }

    @Test fun anItemFrozenWithoutItsPacketGoesBackToTheQueue() {
        // A file written between "item marked sending" and "packet saved" (simulated): the item must not be stuck.
        file.writeText("""{"last_seq": 4, "last_item": 1, "fixes": [], "items": [
            {"id": 1, "kind": "action", "action": 3, "task": 17, "count": 0, "place": 0, "reason": 0, "text": "", "created": 1,
             "state": "sending", "seq": 5, "via": "", "done": 0, "error": ""}]}""")
        val b = box()
        assertEquals(TeamOutbox.QUEUED, b.items().single().state)
        assertEquals(5L, b.next()!!.seq)
    }

    @Test fun smsPacketWaitsForItsReceipt() {
        val b = box()
        b.action(TeamLogic.A_EN_ROUTE, task = 17)
        val p = b.next()!!
        assertTrue(b.smsDue())
        b.sentBySms()
        assertEquals(TeamOutbox.SMS, b.items().single().state)
        assertFalse(b.smsDue())                                       // not again before the receipt is due
        b.action(TeamLogic.A_ON_SCENE, task = 17)
        assertEquals(p.seq, b.next()!!.seq)                           // the newer action waits behind it
        assertFalse(b.receipt(p.seq - 1))                             // an older receipt does not count
        assertTrue(b.receipt(p.seq))
        assertEquals(TeamOutbox.DELIVERED, b.items().first().state)
        assertEquals("sms", b.items().first().via)
        assertEquals(2L, b.next()!!.seq)
    }

    @Test fun noReceiptMeansResendWithTheSameSeqThenRelease() {
        val b = box()
        b.message(17, "Coming")
        val p = b.next()!!
        repeat(TeamOutbox.MAX_SMS_TRIES) { k ->
            assertTrue("try $k due", b.smsDue())
            assertTrue(k == 0 || b.inflightWentBySms())
            assertFalse(b.releaseUnreceipted())
            b.sentBySms()
            assertEquals(p.seq, b.inflight()!!.seq)
            now += TeamOutbox.ACK_WAIT_MS
        }
        // Three texts, no receipt: released so later actions are not blocked; the team can send it again.
        assertTrue(b.releaseUnreceipted())
        assertNull(b.inflight())
        val item = b.items().single()
        assertEquals(TeamOutbox.UNCONFIRMED, item.state)
        // A late receipt still marks it delivered.
        assertTrue(b.receipt(p.seq))
        assertEquals(TeamOutbox.DELIVERED, b.items().single().state)
    }

    @Test fun dataAnswerAlsoSettlesAnSmsPacket() {
        val b = box()
        b.action(TeamLogic.A_NOT_FOUND, task = 17)
        val p = b.next()!!
        b.sentBySms()
        // Data came back: the same packet goes by data (same seq) and is answered.
        assertEquals(p.seq, b.next()!!.seq)
        assertTrue(b.delivered(p.seq))
        assertNull(b.inflight())
    }

    @Test fun plainFixesBySmsCountAsSent() {
        val b = box()
        b.addFix(fix1)
        b.next()
        b.sentBySms()
        assertNull(b.inflight())
        assertEquals(0, b.size())
    }

    @Test fun resendMakesANewItemWithANewSeq() {
        val b = box()
        b.message(17, "Hello")
        val p = b.next()!!
        repeat(TeamOutbox.MAX_SMS_TRIES) { b.sentBySms(); now += TeamOutbox.ACK_WAIT_MS }
        b.releaseUnreceipted()
        val old = b.items().single()
        val id = b.resend(old.id)
        assertNotNull(id)
        assertEquals(TeamOutbox.RESENT, b.items().first { it.id == old.id }.state)
        val again = b.next()!!
        assertEquals(p.seq + 1, again.seq)
        assertEquals(id, again.itemId)
        assertNull(b.resend(id!!))                                    // only unconfirmed / failed items can be resent
    }

    @Test fun reseqAndBumpKeepSeqAboveTheServer() {
        val b = box()
        b.bumpSeq(41)
        b.action(TeamLogic.A_ACCEPT, task = 3)
        assertEquals(42L, b.next()!!.seq)
        b.markAttempt()
        // The server says "copy" on our first try: it holds a higher seq. Renumber above it.
        b.reseq(1042)
        val p = b.inflight()!!
        assertEquals(1043L, p.seq)
        assertEquals(0, p.attempts)
        assertEquals(1043L, b.items().single().seq)
        b.delivered(1043)
        b.addFix(fix1)
        assertEquals(1044L, b.next()!!.seq)
        b.bumpSeq(10)                                                 // never goes down
        assertEquals(1044L, b.seq())
    }

    @Test fun refusedPacketIsDroppedAndShownAsFailed() {
        val b = box()
        b.action(TeamLogic.A_DISMISS, task = 17, reason = 1)
        val p = b.next()!!
        b.rejected(p.seq, "refused by the server (409)")
        assertNull(b.inflight())
        assertEquals(TeamOutbox.FAILED, b.items().single().state)
        assertEquals(0, b.size())
    }

    @Test fun refusedItemIsNotPendingAndNotResent() {
        val b = box()
        val id = b.action(TeamLogic.A_DISMISS, task = 17, reason = 1)
        val p = b.next()!!
        b.delivered(p.seq)
        b.refused(id, "wait for a reply: 6 min left")
        val i = b.items().single()
        assertEquals(TeamOutbox.REFUSED, i.state); assertEquals("wait for a reply: 6 min left", i.error)
        assertEquals(0, b.size())
        assertNull(b.resend(id))
        assertNull(b.next())
    }

    @Test fun smsRefusalFindsTheLatestSmsItem() {
        val b = box()
        b.action(TeamLogic.A_ON_SCENE, task = 17)
        b.delivered(b.next()!!.seq)                                   // by data
        val id = b.action(TeamLogic.A_NOT_FOUND, task = 17)
        b.next(); b.sentBySms()
        assertEquals(id, b.latestBySms()!!.id)
        b.receipt(b.items().last().seq)
        assertEquals(id, b.latestBySms()!!.id)                        // still found after the receipt
        b.refused(id, "the task is not on scene")
        assertEquals(TeamOutbox.REFUSED, b.items().last().state)
    }

    @Test fun keepsOnlyTheNewestFinishedItems() {
        val b = box()
        repeat(TeamOutbox.KEEP_DONE + 10) { b.message(0, "m$it"); val p = b.next()!!; b.delivered(p.seq) }
        assertEquals(TeamOutbox.KEEP_DONE, b.items().size)
        assertEquals("m${TeamOutbox.KEEP_DONE + 9}", b.items().last().text)
    }

    @Test fun clearKeepsTheSeqCounter() {
        val b = box()
        b.message(0, "x"); b.next()
        b.clear()
        assertEquals(0, b.size())
        b.message(0, "y")
        assertEquals(2L, b.next()!!.seq)
    }
}
