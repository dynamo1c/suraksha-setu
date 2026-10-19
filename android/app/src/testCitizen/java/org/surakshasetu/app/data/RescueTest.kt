package org.surakshasetu.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.surakshasetu.app.wire.TaskSms
import org.surakshasetu.app.wire.Wire
import java.io.File

/** My rescue: the sync state's "t", SMS updates on top, answers hidden while they travel, the queue's REPLY / MSG. */
class RescueTest {
    private val stateJson = """
        {"tr": true, "v": 7, "t": {"id": 45, "st": "awaiting_confirm", "tm": "Alpha", "tk": "boat", "d": 600, "q": "confirm",
         "qd": "2026-10-19T10:20:00+00:00",
         "m": [{"id": 3, "f": "team", "n": "Alpha (Ravi)", "x": "We are at the gate", "at": "2026-10-19T10:05:00"},
               {"id": 4, "f": "me", "n": "tanmay", "x": "Coming down", "at": "2026-10-19T10:06:00+05:30"}]}}
    """.trimIndent()

    @Test fun parsesTask() {
        val r = SyncState.parse(stateJson).rescue!!
        assertEquals(45L, r.id); assertEquals("awaiting_confirm", r.status); assertEquals("Alpha", r.team)
        assertEquals("boat", r.teamKind); assertEquals(600L, r.distanceM); assertEquals("confirm", r.question)
        assertTrue(r.active); assertTrue(r.withTeam)
        assertEquals(2, r.messages.size)
        assertEquals(isoMs("2026-10-19T10:05:00Z"), r.messages[0].atMs)        // no offset = UTC
        assertEquals(isoMs("2026-10-19T04:36:00Z"), r.messages[1].atMs)
        assertNull(SyncState.parse("""{"tr": true, "v": 1}""").rescue)
    }

    @Test fun answeredQuestionStaysHidden() {
        val r = SyncState.parse(stateJson).rescue
        assertEquals("confirm", mergeRescue(r, RescueOverlay(), null)!!.question)
        assertNull(mergeRescue(r, RescueOverlay(), "45:confirm")!!.question)
        assertEquals("confirm", mergeRescue(r, RescueOverlay(), "44:confirm")!!.question)   // another task's answer
    }

    @Test fun smsStatusAndMessagesOnTop() {
        val synced = SyncState.parse(stateJson).rescue
        val ov = RescueOverlay(
            task = TaskSms(45, "searching", "see_team", 0, "Alpha"),
            smsMsgs = listOf(RescueMsg(3, "team", "Alpha (Ravi)", "We are at the gate", 1), RescueMsg(9, "cc", "CC", "Hold on", Long.MAX_VALUE)),
            mine = listOf(RescueMsg(-5, "me", "tanmay", "Coming down", 2), RescueMsg(-6, "me", "tanmay", "On the roof", Long.MAX_VALUE - 1)),
        )
        val m = mergeRescue(synced, ov, null)!!
        assertEquals("searching", m.status); assertEquals("see_team", m.question); assertEquals(600L, m.distanceM)
        assertTrue(m.fromSms)
        // the duplicate team message and my delivered message are not doubled; new ones are added, mine pending
        assertEquals(listOf("Coming down", "We are at the gate", "On the roof", "Hold on"), m.messages.map { it.text })
        assertTrue(m.messages.first { it.text == "On the roof" }.pending)
        // An SMS about a rescue the phone never synced still shows
        val only = mergeRescue(null, RescueOverlay(task = TaskSms(50, "assigned", null, 1200, "Bravo")), null)!!
        assertEquals(50L, only.id); assertEquals("Bravo", only.team); assertEquals(1200L, only.distanceM)
    }

    @Test fun overlayRoundTrip() {
        val ov = RescueOverlay(TaskSms(45, "en_route", null, 300, "Alpha"), listOf(RescueMsg(9, "cc", "CC", "Hold on", 5)),
            listOf(RescueMsg(-1, "me", "t", "Hi", 6)))
        val back = RescueOverlay.parse(ov.toJson())
        assertEquals(ov.task, back.task)
        assertEquals("Hold on", back.smsMsgs.single().text); assertEquals("Hi", back.mine.single().text)
        assertEquals(RescueOverlay(), RescueOverlay.parse(null))
        assertNull(RescueOverlay.parse("""{"task": null, "sms": [], "mine": []}""").task)
    }

    @Test fun queueCarriesReplyAndMessages() {
        val f = File.createTempFile("queue", ".json").apply { delete() }
        val q = UplinkQueue(f)
        q.markReply(Replies.RESCUED_NO, Reasons.OTHER, 3, 45, "behind the temple")
        q.markMsg("Water is rising", 45)
        q.markMsg("Please hurry", 45)
        assertTrue(q.hasFlags())
        var seq = 10L
        val u = q.packet(1, 50) { ++seq }!!
        assertEquals(Replies.RESCUED_NO, u.reply); assertEquals(Reasons.OTHER, u.replyReason); assertEquals(3, u.replyPeople)
        assertEquals(45L, u.replyTask); assertEquals("behind the temple", u.note); assertEquals("Water is rising", u.msg)
        // survives a restart (same frozen packet, same seq) and decodes byte for byte
        val again = UplinkQueue(f).packet(1, 50) { ++seq }!!
        assertEquals(u.seq, again.seq); assertEquals(u.msg, again.msg); assertEquals(u.reply, again.reply)
        val d = Wire.decodeUplink(Wire.encodeUplink(again))
        assertEquals(Replies.RESCUED_NO, d.reply); assertEquals("Water is rising", d.msg); assertEquals(45L, d.msgTask)
        q.ack(u.seq)
        val next = q.packet(1, 50) { ++seq }!!
        assertNull(next.reply); assertEquals("Please hurry", next.msg)
        q.ack(next.seq)
        assertNull(q.packet(1, 50) { ++seq })
        assertFalse(q.hasFlags())
    }

    @Test fun sosNoteWinsOverReplyNote() {
        val q = UplinkQueue(File.createTempFile("queue", ".json").apply { delete() })
        q.markSos("[trapped] 2 people")
        q.markReply(Replies.SEE_TEAM_NO, Reasons.OTHER, 2, 45, "blue door")
        val a = q.packet(0, null) { 1 }!!
        assertTrue(a.sos); assertNull(a.reply); assertEquals("[trapped] 2 people", a.note)
        q.ack(1)
        val b = q.packet(0, null) { 2 }!!
        assertEquals(Replies.SEE_TEAM_NO, b.reply); assertEquals("blue door", b.note)
    }

    @Test fun twoSmsPacketsWaitForTheirOwnReceipts() {
        val f = File.createTempFile("queue", ".json").apply { delete() }
        val q = UplinkQueue(f)
        q.markSos("[trapped] 1 person")
        val a = q.packet(0, null) { 20 }!!; q.sentBySms(now = 0)
        q.markMsg("On the roof", 0)
        val b = q.packet(0, null) { 21 }!!; q.sentBySms(now = 1000)
        assertTrue(q.awaitingReceipt())
        assertTrue(q.receipt(b.seq))                     // the newer receipt does not clear the older packet
        assertTrue(UplinkQueue(f).awaitingReceipt())     // and both survive a restart
        assertTrue(q.retryUnreceipted(now = UplinkQueue.ACK_WAIT_MS + 1))
        assertEquals(a.seq, q.packet(0, null) { 99 }!!.seq)
        assertFalse(q.receipt(500))
    }

    @Test fun smsPacketWithMessageWaitsForReceipt() {
        val q = UplinkQueue(File.createTempFile("queue", ".json").apply { delete() })
        q.markMsg("I am here", 45)
        val u = q.packet(0, null) { 7 }!!
        assertTrue(Wire.uplinkSms(u).all { it.length <= 160 })
        q.sentBySms(now = 0)
        assertTrue(q.awaitingReceipt())
        assertTrue(q.retryUnreceipted(now = UplinkQueue.ACK_WAIT_MS + 1))
        assertNotNull(q.packet(0, null) { 99 }?.takeIf { it.seq == 7L })
    }
}
