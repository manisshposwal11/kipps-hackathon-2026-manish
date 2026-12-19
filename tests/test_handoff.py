import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.handoff import plan_confirm, plan_resolve  # noqa: E402
from worker.rules import Config, IST, Lead, decide, format_sent_log, parse_sent_log  # noqa: E402

CFG = Config()
NOW = datetime(2026, 12, 17, 15, 0, tzinfo=IST)


def lead(**kw):
    base = dict(phone="910000000001", name="Rohan Kumar", stage="qualified", needs_human=True,
                last_role="user", last_inbound=NOW - timedelta(minutes=5))
    base.update(kw)
    return Lead(**base)


class HandoffAlerts(unittest.TestCase):
    def test_alert_once_for_a_student_who_needs_a_person(self):
        a = decide(lead(), NOW, CFG)
        self.assertEqual([(x.template, x.to, x.key) for x in a], [("team_alert", "team", "team_alert_handoff")])
        self.assertEqual(a[0].params[0], "Rohan")
        self.assertEqual(len(a[0].params), 4)

    def test_works_in_any_open_stage(self):
        for stage in ("", "qualifying", "qualified"):
            self.assertEqual(len(decide(lead(stage=stage), NOW, CFG)), 1, stage)

    def test_no_alert_without_the_flag(self):
        self.assertEqual(decide(lead(needs_human=False, last_role="assistant",
                                     last_inbound=NOW - timedelta(minutes=5)), NOW, CFG), [])

    def test_no_second_alert_right_after_the_first(self):
        l = lead(sent={"team_alert_handoff": NOW - timedelta(minutes=10)})
        self.assertEqual(decide(l, NOW, CFG), [])

    def test_reminder_after_four_hours_if_student_still_waiting(self):
        l = lead(sent={"team_alert_handoff": NOW - timedelta(hours=5)}, last_inbound=NOW - timedelta(hours=5))
        a = decide(l, NOW, CFG)
        self.assertEqual([x.key for x in a], ["team_alert_handoff_2"])

    def test_no_reminder_if_someone_already_answered(self):
        l = lead(sent={"team_alert_handoff": NOW - timedelta(hours=5)}, last_role="assistant",
                 last_inbound=NOW - timedelta(hours=5))
        self.assertEqual(decide(l, NOW, CFG), [])

    def test_only_one_reminder(self):
        l = lead(sent={"team_alert_handoff": NOW - timedelta(hours=9),
                       "team_alert_handoff_2": NOW - timedelta(hours=5)}, last_inbound=NOW - timedelta(hours=9))
        self.assertEqual(decide(l, NOW, CFG), [])

    def test_alert_log_is_cleared_when_the_team_is_done(self):
        l = lead(needs_human=False, sent={"team_alert_handoff": NOW - timedelta(hours=2),
                                          "lead_nudge_1": NOW - timedelta(hours=30)})
        a = decide(l, NOW, CFG)
        self.assertEqual([x.kind for x in a], ["set"])
        kept = parse_sent_log(a[0].fields["last_follow_up_at"])
        self.assertEqual(list(kept), ["lead_nudge_1"])

    def test_a_new_handoff_alerts_again_after_the_log_was_cleared(self):
        self.assertEqual(len(decide(lead(sent={}), NOW, CFG)), 1)

    def test_never_for_finished_leads(self):
        for stage in ("opted_out", "lost", "booked", "visit_done"):
            self.assertEqual(decide(lead(stage=stage), NOW, CFG), [], stage)

    def test_visit_stages_keep_their_own_alerts(self):
        # visit_requested: the old rule (30 minutes after the last message), not the handoff alert
        l = lead(stage="visit_requested", last_inbound=NOW - timedelta(minutes=5))
        self.assertEqual(decide(l, NOW, CFG), [])
        l = lead(stage="visit_requested", last_inbound=NOW - timedelta(minutes=40))
        self.assertEqual([x.key for x in decide(l, NOW, CFG)], ["team_alert_requested"])

    def test_no_student_message_is_sent_to_a_handoff_lead(self):
        for x in decide(lead(last_role="assistant", last_inbound=NOW - timedelta(hours=9)), NOW, CFG):
            self.assertEqual(x.to, "team")


class ConfirmPlan(unittest.TestCase):
    TODAY = date(2026, 12, 17)
    CF = {"stage": "visit_requested", "visit_date": "2026-12-18", "visit_time": "15:00", "needs_human": "true"}

    def test_confirms_with_saved_values(self):
        fields, problems = plan_confirm(self.CF, self.TODAY)
        self.assertEqual(problems, [])
        self.assertEqual(fields, {"visit_date": "2026-12-18", "visit_time": "15:00",
                                  "stage": "visit_scheduled", "needs_human": "false"})

    def test_team_can_override_date_and_time(self):
        fields, problems = plan_confirm(self.CF, self.TODAY, "2026-12-19", "11:00")
        self.assertEqual((fields["visit_date"], fields["visit_time"], problems), ("2026-12-19", "11:00", []))

    def test_refuses_missing_wrong_or_past_values(self):
        for cf, d, t in [({}, None, None), (self.CF, "2026-12-16", None), (self.CF, None, "12:30"),
                         (self.CF, "2026-12-20", None)]:     # 20 Dec 2026 is a Sunday
            fields, problems = plan_confirm(cf, self.TODAY, d, t)
            self.assertEqual(fields, {})
            self.assertTrue(problems, (cf, d, t))

    def test_refuses_students_who_opted_out_or_are_lost(self):
        for stage in ("opted_out", "lost", "visit_done", "booked"):
            fields, problems = plan_confirm({**self.CF, "stage": stage}, self.TODAY)
            self.assertEqual(fields, {})
            self.assertTrue(problems)

class ResolveHandoff(unittest.TestCase):
    def test_clears_the_flag_and_only_the_handoff_alerts(self):
        log = format_sent_log({"team_alert_handoff": NOW, "team_alert_handoff_2": NOW, "lead_nudge_1": NOW})
        fields, problems = plan_resolve({"needs_human": "true", "last_follow_up_at": log})
        self.assertEqual(problems, [])
        self.assertEqual(fields["needs_human"], "false")
        self.assertEqual(list(parse_sent_log(fields["last_follow_up_at"])), ["lead_nudge_1"])

    def test_log_is_empty_when_only_alerts_were_in_it(self):
        fields, _ = plan_resolve({"needs_human": "true",
                                  "last_follow_up_at": format_sent_log({"team_alert_handoff": NOW})})
        self.assertEqual(fields["last_follow_up_at"], "")

    def test_nothing_to_resolve(self):
        fields, problems = plan_resolve({"needs_human": "false", "last_follow_up_at": ""})
        self.assertEqual(fields, {})
        self.assertEqual(len(problems), 1)

    def test_an_alert_without_the_flag_is_still_cleared(self):
        fields, problems = plan_resolve({"needs_human": "false",
                                         "last_follow_up_at": format_sent_log({"team_alert_handoff": NOW})})
        self.assertEqual((problems, fields["needs_human"]), ([], "false"))


if __name__ == "__main__":
    unittest.main()
