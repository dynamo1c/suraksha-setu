package org.surakshasetu.app.rescue.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.surakshasetu.app.wire.Fix
import org.surakshasetu.app.wire.Uplink
import org.surakshasetu.app.wire.Wire

/** SMS packet text, the status shown while an action is on its way, SMS stubs / messages merged into the state. */
class TeamLogicTest {
    private fun task(id: Long, status: String, kind: String = "cluster", msgs: List<Msg> = emptyList()) = TeamTask(
        id, kind, status, 50.0, 12.97, 80.22, "T$id", 1, emptyList(), emptyList(), null, null, false, msgs, 0)

    private fun item(id: Long, action: Int, task: Long, state: String) =
        TeamOutbox.Item(id, TeamOutbox.KIND_ACTION, action = action, task = task, state = state)

    @Test fun smsTextIsOneTextWithOneSeqAndTheNewestFixes() {
        val fixes = (0 until 20).map { Fix(1_701_680_400_000L + it * 30_000L, 12.97 + it * 1e-4, 80.22 + it * 1e-4) }
        val u = Uplink(seq = 77, fixes = fixes, batteryPct = 64, stateV = 123456789, action = TeamLogic.A_ON_SCENE, actionTask = 17)
        val t = TeamLogic.smsText(u)
        assertTrue(t.length <= Wire.SMS_MAX)
        val d = Wire.decodeUplink(Wire.b64d(t.removePrefix(Wire.SMS_UP_PREFIX)))
        assertEquals(77L, d.seq)
        assertEquals(TeamLogic.A_ON_SCENE, d.action); assertEquals(17L, d.actionTask)
        assertTrue(d.fixes.size in 1..3)
        assertEquals(fixes.last().lat, d.fixes.last().lat, 1e-6)       // the newest fix is in
        assertEquals(t, TeamLogic.smsText(u))                          // a resend is the same text
    }

    @Test fun smsTextForALongMessageStillHasOneSeq() {
        val msg = "Boat 3: water rising fast near the temple, need a second boat and life jackets for 6 people, two elderly. Over."
        val u = Uplink(seq = 9, fixes = listOf(Fix(1_701_680_400_000L, 12.97, 80.22)), msg = msg, msgTask = 0)
        val t = TeamLogic.smsText(u)
        val d = Wire.decodeUplink(Wire.b64d(t.removePrefix(Wire.SMS_UP_PREFIX)))
        assertEquals(9L, d.seq); assertEquals(msg, d.msg); assertEquals(1, d.fixes.size)
    }

    @Test fun smsTextWithoutFixes() {
        val t = TeamLogic.smsText(Uplink(seq = 3, action = TeamLogic.A_TEAM_SOS))
        assertEquals(TeamLogic.A_TEAM_SOS, Wire.decodeUplink(Wire.b64d(t.removePrefix("S2 "))).action)
    }

    @Test fun pendingActionMovesTheShownStatus() {
        val t = task(17, "assigned")
        assertEquals("assigned" to null, TeamLogic.effectiveStatus(t, emptyList()))
        val items = listOf(item(1, TeamLogic.A_EN_ROUTE, 17, TeamOutbox.DELIVERED), item(2, TeamLogic.A_ON_SCENE, 17, TeamOutbox.SMS),
            item(3, TeamLogic.A_ON_SCENE, 99, TeamOutbox.QUEUED))
        val (s, p) = TeamLogic.effectiveStatus(t, items)
        assertEquals("on_scene", s); assertEquals(2L, p!!.id)
        // Backup requests do not change the status.
        assertEquals("assigned", TeamLogic.effectiveStatus(t, listOf(item(4, TeamLogic.A_BACKUP, 17, TeamOutbox.QUEUED))).first)
        // Rescued: a zone sweep closes, a cluster waits for the person's confirmation.
        assertEquals("closed", TeamLogic.effectiveStatus(task(18, "on_scene", "zone"), listOf(item(5, TeamLogic.A_RESCUED, 18, TeamOutbox.QUEUED))).first)
        assertEquals("awaiting_confirm", TeamLogic.effectiveStatus(task(17, "on_scene"), listOf(item(6, TeamLogic.A_RESCUED, 17, TeamOutbox.QUEUED))).first)
        assertTrue(TeamLogic.accepted(17, listOf(item(7, TeamLogic.A_ACCEPT, 17, TeamOutbox.SMS))))
        assertTrue(!TeamLogic.accepted(17, listOf(item(8, TeamLogic.A_ACCEPT, 17, TeamOutbox.FAILED))))
    }

    @Test fun smsStubShowsUntilANewerSyncHasTheTask() {
        val a = Wire.parseAssignSms(Wire.assignSms(21, "cluster", 140.0, 12.9716, 80.2209, 3, "Velachery 3 people"))
        val inbox = SmsInbox(stubs = listOf(TeamLogic.stubTask(a, 5_000L) to 5_000L))
        val synced = TeamState(1, null, null, listOf(task(17, "assigned")), emptyList())
        // State older than the SMS: the stub shows.
        val m = TeamLogic.merge(synced, 4_000L, inbox)
        assertEquals(listOf(17L, 21L), m.tasks.map { it.id })
        val stub = m.tasks.last()
        assertTrue(stub.fromSms); assertEquals("assigned", stub.status); assertEquals(3, stub.peopleCount)
        assertEquals(12.9716, stub.lat, 1e-9); assertEquals("Velachery 3 people", stub.label)
        // A newer sync without it: reassigned meanwhile, the stub goes.
        assertEquals(listOf(17L), TeamLogic.merge(synced, 6_000L, inbox).tasks.map { it.id })
        // A sync that has the task: the real one wins, no duplicate.
        val withIt = synced.copy(tasks = synced.tasks + task(21, "en_route"))
        assertEquals(listOf("assigned", "en_route"), TeamLogic.merge(withIt, 6_000L, inbox).tasks.map { it.status })
        // ... but an S2K newer than the sync means it was re-assigned since: back to "assigned", old question gone.
        val searching = synced.copy(tasks = synced.tasks + task(21, "searching").copy(question = Question("see_team", 1, 2)))
        val r = TeamLogic.merge(searching, 4_000L, inbox).tasks.first { it.id == 21L }
        assertEquals("assigned", r.status); assertNull(r.question); assertEquals(2, TeamLogic.merge(searching, 4_000L, inbox).tasks.size)
    }

    @Test fun smsMessagesJoinTheirThreadOnce() {
        val sms = Wire.parseMsgSms(Wire.msgSms(17, 91, "citizen", "Lakshmi", "We are on the roof"))
        val (taskId, msg) = TeamLogic.smsMsg(sms, 9_000L)
        assertEquals(17L, taskId); assertEquals("citizen", msg.from); assertEquals("sms", msg.via)
        val chan = TeamLogic.smsMsg(Wire.parseMsgSms(Wire.msgSms(0, 70, "cc", "CC", "Fuel at depot")), 8_000L)
        val inbox = SmsInbox(msgs = listOf(taskId to msg, chan))
        val synced = TeamState(1, null, null, listOf(task(17, "on_scene", msgs = listOf(Msg(90, "cc", "CC", "hi", 1_000L)))), emptyList())
        val m = TeamLogic.merge(synced, 0, inbox)
        assertEquals(listOf(90L, 91L), m.tasks[0].messages.map { it.id })
        assertEquals(listOf(70L), m.channel.map { it.id })
        // The same message arrives by data: shown once.
        val synced2 = synced.copy(tasks = listOf(task(17, "on_scene", msgs = listOf(Msg(90, "cc", "CC", "hi", 1_000L), Msg(91, "citizen", "Lakshmi", "We are on the roof", 9_500L)))))
        assertEquals(listOf(90L, 91L), TeamLogic.merge(synced2, 0, inbox).tasks[0].messages.map { it.id })
    }

    @Test fun eventsHaveTheSameKeyWhetherBySmsOrData() {
        val bySms = TeamState(1, null, null, listOf(task(17, "assigned", msgs = listOf(Msg(91, "citizen", "L", "help", 1, "sms")))), emptyList())
        val byData = TeamState(2, null, null, listOf(task(17, "assigned", msgs = listOf(Msg(91, "citizen", "L", "help", 1, "data")))), emptyList())
        assertEquals(TeamLogic.events(bySms).map { it.key }, TeamLogic.events(byData).map { it.key })
        // Our own team's messages are not announced; finished tasks are not "new tasks".
        val own = TeamState(1, null, null, listOf(task(12, "closed", msgs = listOf(Msg(5, "team", "Ravi", "done", 1)))), emptyList())
        assertTrue(TeamLogic.events(own).isEmpty())
        // A citizen's "no" is its own loud event.
        val no = TeamState(1, null, null, listOf(task(17, "open").copy(reply = Reply("rescued_no", "others_need_help", 2, 5))), emptyList())
        val e = TeamLogic.events(no).first { it.kind == "reply_bad" }
        assertTrue(e.text.contains("NOT rescued")); assertTrue(e.text.contains("others here still need help")); assertTrue(e.text.contains("2 people"))
    }

    @Test fun dismissIsAllowedOnlyAfterAnUnansweredWait() {
        val asked = 1_000_000L; val deadline = asked + 600_000L
        val t = task(17, "searching").copy(question = Question("see_team", asked, deadline))
        assertTrue(!TeamLogic.dismissAllowed(t, deadline - 1))                      // still waiting
        assertTrue(TeamLogic.dismissAllowed(t, deadline))                            // no reply, wait over
        // A reply after the question blocks it; an older reply (before the question) does not.
        assertTrue(!TeamLogic.dismissAllowed(t.copy(reply = Reply("see_team_no", "stuck_roof", 2, asked + 5)), deadline + 1))
        assertTrue(TeamLogic.dismissAllowed(t.copy(reply = Reply("rescued_no", "", 0, asked - 5)), deadline + 1))
        // Only while searching with the "can you see the team?" question.
        assertTrue(!TeamLogic.dismissAllowed(t.copy(status = "on_scene"), deadline + 1))
        assertTrue(!TeamLogic.dismissAllowed(t.copy(question = Question("confirm", asked, deadline)), deadline + 1))
        assertTrue(!TeamLogic.dismissAllowed(task(17, "searching"), deadline + 1))   // no question known yet
        assertTrue(TeamLogic.dismissAllowed(task(17, "searching").copy(dismissAllowed = true), 0))   // the server said so
    }

    @Test fun serverNoticesBySmsBecomeSystemMessagesAndRefusalsAreRecognised() {
        val notice = Wire.parseMsgSms(Wire.msgSms(17, 0, "cc", "System", "Task 17: the person cannot see the team"))
        val (task, m) = TeamLogic.smsMsg(notice, 5_000L)
        assertEquals(17L, task); assertEquals("system", m.from); assertTrue(m.id < 0)
        val other = TeamLogic.smsMsg(Wire.parseMsgSms(Wire.msgSms(17, 0, "cc", "System", "Task 17: the person was rescued")), 5_000L).second
        assertTrue(m.id != other.id)                                                 // two id-0 notices never collide
        assertTrue(!TeamLogic.isRefusal(notice))
        assertTrue(TeamLogic.isRefusal(Wire.parseMsgSms(Wire.msgSms(17, 0, "cc", "System", "Not done: wait for a reply: 6 min left"))))
        assertTrue(!TeamLogic.isRefusal(Wire.parseMsgSms(Wire.msgSms(17, 44, "cc", "Command center", "Not done: really"))))
        // System messages are not announced as messages (replies have their own event).
        val s = TeamState(1, null, null, listOf(task(17, "searching", msgs = listOf(m))), listOf(Msg(3, "system", "System", "Boat 3 is available", 1)))
        assertTrue(TeamLogic.events(s).none { it.kind == "msg" || it.kind == "alert" })
    }

    @Test fun smsInboxRoundTrip() {
        val a = Wire.parseAssignSms(Wire.assignSms(21, "zone", 80.0, 12.95, 80.21, 40, "Sweep: marsh"))
        val inbox = SmsInbox(listOf(TeamLogic.stubTask(a, 7L) to 7L), listOf(0L to Msg(70, "cc", "CC", "Fuel", 8L, "sms")))
        val back = SmsInbox.parse(inbox.toJson())
        assertEquals(21L, back.stubs.single().first.id); assertEquals("zone", back.stubs.single().first.kind)
        assertEquals(40, back.stubs.single().first.peopleCount); assertEquals(7L, back.stubs.single().second)
        assertEquals(inbox.msgs, back.msgs)
        assertNull(SmsInbox().stubs.firstOrNull())
    }
}
