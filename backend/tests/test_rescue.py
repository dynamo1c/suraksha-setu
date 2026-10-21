import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core import rescue as r  # noqa: E402

NOW = datetime(2026, 10, 19, 6, 0, tzinfo=timezone.utc)


class RescueFlowTests(unittest.TestCase):
    def test_happy_path_needs_the_citizens_yes(self):
        t = r.TaskView(r.ASSIGNED, team=1)
        self.assertEqual(r.team_action(t, "en_route", NOW).status, r.EN_ROUTE)
        t.status = r.EN_ROUTE
        self.assertEqual(r.team_action(t, "on_scene", NOW).status, r.ON_SCENE)
        t.status = r.ON_SCENE
        o = r.team_action(t, "rescued", NOW)
        self.assertEqual((o.status, o.question, o.resolve_sos), (r.AWAITING, "confirm", False))   # not closed yet
        t.status, t.question = r.AWAITING, "confirm"
        o = r.citizen_reply(t, "rescued_yes", NOW)
        self.assertEqual((o.status, o.resolve_sos, o.mark_safe), (r.CLOSED, True, True))

    def test_no_reopens_at_the_top_with_the_same_team(self):
        o = r.citizen_reply(r.TaskView(r.AWAITING, team=3, question="confirm"), "rescued_no", NOW)
        self.assertEqual((o.status, o.boost, o.resolve_sos), (r.ASSIGNED, r.BOOST_NO, False))
        self.assertIn("team", o.notify)

    def test_im_safe_closes_an_active_rescue_and_tells_the_team(self):
        for s in (r.OPEN, r.EN_ROUTE, r.AWAITING):
            o = r.marked_safe(r.TaskView(s, team=2))
            self.assertEqual((o.status, o.resolve_sos), (r.CLOSED, True))
            self.assertIn("team", o.notify)
        self.assertIsNone(r.marked_safe(r.TaskView(r.CLOSED, team=2)))

    def test_zone_sweep_closes_on_the_teams_word(self):
        o = r.team_action(r.TaskView(r.ON_SCENE, kind="zone", team=1), "rescued", NOW)
        self.assertEqual((o.status, o.resolve_sos), (r.CLOSED, True))

    def test_dismiss_only_after_the_wait_and_no_reply(self):
        t = r.TaskView(r.ON_SCENE, team=1)
        self.assertFalse(r.team_action(t, "dismiss", NOW).ok)                   # must ask first
        o = r.team_action(t, "not_found", NOW)
        self.assertEqual((o.status, o.question, o.question_deadline), (r.SEARCHING, "see_team", NOW + r.WAIT))
        t = r.TaskView(r.SEARCHING, team=1, question="see_team", question_at=NOW, question_deadline=NOW + r.WAIT)
        early = r.team_action(t, "dismiss", NOW + timedelta(minutes=4))
        self.assertFalse(early.ok)
        self.assertIn("7 min left", early.error)
        self.assertTrue(r.team_action(t, "dismiss", NOW + r.WAIT).ok)
        t.reply_at = NOW + timedelta(minutes=3)                                 # "I can't see the team"
        late = r.team_action(t, "dismiss", NOW + timedelta(minutes=30))
        self.assertFalse(late.ok)
        self.assertIn("replied", late.error)

    def test_cant_see_team_keeps_the_search_going(self):
        o = r.citizen_reply(r.TaskView(r.SEARCHING, team=1, question="see_team"), "see_team_no", NOW)
        self.assertEqual((o.status, o.resolve_sos), (r.SEARCHING, False))
        o = r.citizen_reply(r.TaskView(r.SEARCHING, team=1, question="see_team"), "see_team_yes", NOW)
        self.assertEqual((o.status, o.resolve_sos), (r.CLOSED, True))

    def test_cancel_only_soon_after_the_sos(self):
        t = r.TaskView(r.OPEN)
        self.assertTrue(r.citizen_reply(t, "cancel_sos", NOW, sos_at=NOW - timedelta(seconds=60)).ok)
        self.assertFalse(r.citizen_reply(t, "cancel_sos", NOW, sos_at=NOW - timedelta(minutes=5)).ok)
        self.assertFalse(r.citizen_reply(r.TaskView(r.ON_SCENE, team=1), "cancel_sos", NOW, sos_at=NOW).ok)

    def test_cant_reach_goes_back_to_the_queue(self):
        o = r.team_action(r.TaskView(r.EN_ROUTE, team=2), "cant_reach", NOW)
        self.assertEqual((o.status, o.clear_team, o.boost), (r.OPEN, True, r.BOOST_CANT_REACH))

    def test_finished_tasks_refuse_everything(self):
        for st in (r.CLOSED, r.DISMISSED, r.CANCELLED, "done"):
            self.assertFalse(r.team_action(r.TaskView(st, team=1), "on_scene", NOW).ok)
            self.assertFalse(r.citizen_reply(r.TaskView(st, team=1), "rescued_yes", NOW).ok)

    def test_unassigned_task_cannot_be_worked(self):
        self.assertFalse(r.team_action(r.TaskView(r.OPEN), "rescued", NOW).ok)

    def test_check_in_counts_as_confirmation(self):
        self.assertEqual(r.checked_in(r.TaskView(r.AWAITING, team=1)).status, r.CLOSED)
        self.assertIsNone(r.checked_in(r.TaskView(r.OPEN)))

    def test_dismissed_reopens_when_the_phone_is_heard_again(self):
        self.assertTrue(r.should_reopen(r.DISMISSED, NOW, NOW + timedelta(hours=1)))
        self.assertFalse(r.should_reopen(r.DISMISSED, NOW, NOW + timedelta(hours=7)))
        self.assertFalse(r.should_reopen(r.CLOSED, NOW, NOW + timedelta(hours=1)))


if __name__ == "__main__":
    unittest.main()
