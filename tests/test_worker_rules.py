import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.rules import (Action, Config, IST, Lead, decide, find_clashes, format_sent_log,  # noqa: E402
                          in_quiet_hours, parse_sent_log, record_send, visit_datetime)

CFG = Config()
# Wednesday 16 Dec 2026, 12:00 IST (daytime, outside quiet hours)
NOON = datetime(2026, 12, 16, 12, 0, tzinfo=IST)


def lead(**kw):
    base = dict(phone="910000000001", name="Amit Kumar", stage="qualifying", last_role="assistant",
                last_inbound=NOON - timedelta(hours=5))
    base.update(kw)
    return Lead(**base)


def names(actions):
    return [a.template or a.kind for a in actions]


class Nudges(unittest.TestCase):
    def test_first_nudge_after_four_hours(self):
        a = decide(lead(), NOON, CFG)
        self.assertEqual(names(a), ["lead_nudge_1"])
        self.assertEqual(a[0].params, ["Amit"])

    def test_nothing_before_four_hours(self):
        self.assertEqual(decide(lead(last_inbound=NOON - timedelta(hours=3)), NOON, CFG), [])

    def test_second_nudge_after_22_hours(self):
        l = lead(last_inbound=NOON - timedelta(hours=23), follow_up_count=1,
                 sent={"lead_nudge_1": NOON - timedelta(hours=18)})
        self.assertEqual(names(decide(l, NOON, CFG)), ["lead_nudge_2"])

    def test_no_second_nudge_too_early(self):
        l = lead(last_inbound=NOON - timedelta(hours=10), follow_up_count=1,
                 sent={"lead_nudge_1": NOON - timedelta(hours=5)})
        self.assertEqual(decide(l, NOON, CFG), [])

    def test_never_a_third_nudge_and_lost_after_48h(self):
        l = lead(last_inbound=NOON - timedelta(hours=30), follow_up_count=2,
                 sent={"lead_nudge_1": NOON - timedelta(hours=26), "lead_nudge_2": NOON - timedelta(hours=8)})
        self.assertEqual(decide(l, NOON, CFG), [])
        l.last_inbound = NOON - timedelta(hours=49)
        a = decide(l, NOON, CFG)
        self.assertEqual(a[0].fields, {"stage": "lost", "lost_reason": "no_response"})

    def test_reply_after_nudge_resets_counter(self):
        l = lead(last_inbound=NOON - timedelta(hours=1), follow_up_count=1,
                 sent={"lead_nudge_1": NOON - timedelta(hours=3)})
        a = decide(l, NOON, CFG)
        self.assertEqual(a[0].fields["follow_up_count"], 0)
        self.assertNotIn("lead_nudge_1", a[0].fields["last_follow_up_at"])

    def test_skips(self):
        for kw in ({"stage": "opted_out"}, {"stage": "lost"}, {"stage": "booked"}, {"stage": "visit_done"},
                   {"last_role": "user"}, {"last_inbound": None}):
            self.assertEqual(decide(lead(**kw), NOON, CFG), [], kw)

    def test_needs_human_gets_no_nudge_only_a_team_alert(self):
        a = decide(lead(needs_human=True), NOON, CFG)
        self.assertEqual([(x.template, x.to) for x in a], [("team_alert", "team")])

    def test_quiet_hours_block_nudges_but_not_lost(self):
        night = datetime(2026, 12, 16, 22, 0, tzinfo=IST)
        self.assertTrue(in_quiet_hours(night, CFG))
        self.assertEqual(decide(lead(last_inbound=night - timedelta(hours=6)), night, CFG), [])
        l = lead(last_inbound=night - timedelta(hours=50), follow_up_count=2)
        self.assertEqual(decide(l, night, CFG)[0].fields["stage"], "lost")

    def test_early_morning_is_quiet_too(self):
        self.assertTrue(in_quiet_hours(datetime(2026, 12, 17, 8, 59, tzinfo=IST), CFG))
        self.assertFalse(in_quiet_hours(datetime(2026, 12, 17, 9, 0, tzinfo=IST), CFG))

    def test_demo_mode_scales_time_and_ignores_quiet_hours(self):
        demo = Config(time_scale=60)
        night = datetime(2026, 12, 16, 23, 0, tzinfo=IST)
        l = lead(last_inbound=night - timedelta(minutes=5))
        self.assertEqual(names(decide(l, night, demo)), ["lead_nudge_1"])


class VisitRequested(unittest.TestCase):
    def test_team_alert_after_30_minutes_once(self):
        l = lead(stage="visit_requested", last_inbound=NOON - timedelta(minutes=31), needs_human=True)
        a = decide(l, NOON, CFG)
        self.assertEqual((a[0].template, a[0].to), ("team_alert", "team"))
        l.sent["team_alert_requested"] = NOON
        self.assertEqual(decide(l, NOON, CFG), [])

    def test_no_alert_too_early(self):
        l = lead(stage="visit_requested", last_inbound=NOON - timedelta(minutes=10))
        self.assertEqual(decide(l, NOON, CFG), [])


class Visits(unittest.TestCase):
    def sched(self, hours_until, **kw):
        v = NOON + timedelta(hours=hours_until)
        base = dict(stage="visit_scheduled", visit_date=v.strftime("%Y-%m-%d"), visit_time=v.strftime("%H:%M"),
                    area="Vaishali Nagar")
        base.update(kw)
        return lead(**base)

    def test_confirmation_first(self):
        a = decide(self.sched(26), NOON, CFG)
        self.assertEqual(names(a), ["visit_confirmation"])
        self.assertEqual(len(a[0].params), 4)

    def test_no_confirmation_for_a_visit_in_the_past(self):
        self.assertEqual(decide(self.sched(-2), NOON, CFG), [])

    def test_24h_reminder_needs_confirmation_a_few_hours_old(self):
        l = self.sched(23, sent={"visit_confirmation": NOON - timedelta(hours=1)})
        self.assertEqual(decide(l, NOON, CFG), [])
        l.sent["visit_confirmation"] = NOON - timedelta(hours=5)
        self.assertEqual(names(decide(l, NOON, CFG)), ["visit_reminder_24h"])

    def test_1h_reminder_once(self):
        l = self.sched(0.5, sent={"visit_confirmation": NOON - timedelta(hours=30)})
        a = decide(l, NOON, CFG)
        self.assertEqual(names(a), ["visit_reminder_1h"])
        l.sent["visit_reminder_1h"] = NOON
        self.assertEqual(decide(l, NOON, CFG), [])

    def test_team_status_alert_then_noshow_rescue(self):
        l = self.sched(-1.5, sent={"visit_confirmation": NOON - timedelta(hours=40)})
        self.assertEqual(names(decide(l, NOON, CFG)), ["team_alert"])
        l = self.sched(-3.5, sent={"visit_confirmation": NOON - timedelta(hours=40), "team_alert_status": NOON})
        self.assertEqual(names(decide(l, NOON, CFG)), ["noshow_rescue"])

    def test_no_noshow_rescue_at_night_or_after_a_day(self):
        night = datetime(2026, 12, 16, 22, 0, tzinfo=IST)
        v = night - timedelta(hours=4)
        l = lead(stage="visit_scheduled", visit_date=v.strftime("%Y-%m-%d"), visit_time=v.strftime("%H:%M"),
                 sent={"visit_confirmation": night - timedelta(days=2), "team_alert_status": night})
        self.assertEqual(decide(l, night, CFG), [])
        self.assertEqual(decide(self.sched(-30, sent={"visit_confirmation": NOON - timedelta(days=3),
                                                       "team_alert_status": NOON}), NOON, CFG), [])

    def test_missing_visit_fields(self):
        self.assertEqual(decide(lead(stage="visit_scheduled"), NOON, CFG), [])
        self.assertIsNone(visit_datetime(lead(visit_date="2026-12-17", visit_time="soon")))


class Helpers(unittest.TestCase):
    def test_sent_log_roundtrip(self):
        s = {"a": NOON, "b": NOON + timedelta(hours=1)}
        self.assertEqual(parse_sent_log(format_sent_log(s)), s)
        self.assertEqual(parse_sent_log("garbage;;x@notadate"), {})

    def test_record_send_counts_nudges_only(self):
        l = lead(follow_up_count=1)
        f = record_send(l, Action("send", "lead_nudge_2", key="lead_nudge_2"), NOON)
        self.assertEqual(f["follow_up_count"], 2)
        self.assertIn("lead_nudge_2@", f["last_follow_up_at"])
        f = record_send(l, Action("send", "visit_reminder_1h", key="visit_reminder_1h"), NOON)
        self.assertNotIn("follow_up_count", f)

    def test_find_clashes(self):
        mk = lambda p, t: Lead(phone=p, stage="visit_scheduled", visit_date="2026-12-17", visit_time=t)
        leads = [mk(str(i), "15:00") for i in range(4)] + [mk("9", "11:00")]
        self.assertEqual(find_clashes(leads, 3), [("2026-12-17", "15:00", 4)])


if __name__ == "__main__":
    unittest.main()
