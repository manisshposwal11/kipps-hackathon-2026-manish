import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.reconcile import is_clear_yes  # noqa: E402
from worker.rules import Config, Lead, decide, format_sent_log, refusal_count  # noqa: E402
from worker.run import run_once  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)     # 17:30 IST, outside quiet hours


class Fake:
    def __init__(self, cf, fresh=None, update_fails=False, chat=None):
        self.cf, self.fresh, self.update_fails = cf, fresh, update_fails
        self.chat = chat or (NOW - timedelta(minutes=5), "user")
        self.sent, self.updates = [], []

    def list_contacts(self):
        return [{"id": "1", "phone_number": "919000000001", "first_name": "K", "custom_fields": dict(self.cf)}]

    def get_contact(self, cid):
        return {"custom_fields": dict(self.fresh if self.fresh is not None else self.cf)}

    def last_messages(self, phone):
        return self.chat

    def conversation(self, phone):
        return []

    def failed_sends(self, phone):
        return []

    def update_contact(self, cid, cf):
        if self.update_fails:
            raise RuntimeError("kipps down")
        self.updates.append(cf)

    def send_template(self, name, to, params):
        self.sent.append(name)


class RefusalCap(unittest.TestCase):
    def test_a_send_refused_twice_is_not_tried_again(self):
        log = format_sent_log({"refused1_team_alert_handoff": NOW - timedelta(hours=1),
                               "refused2_team_alert_handoff": NOW - timedelta(minutes=30)})
        fake = Fake({"student_name": "Karan", "stage": "qualified", "needs_human": "true",
                     "last_follow_up_at": log})
        lines = []
        run_once(fake, Config(), "919111111111", True, now=NOW, out=lines.append)
        self.assertEqual(fake.sent, [])
        self.assertTrue(any("[give up]" in l for l in lines))

    def test_one_refusal_still_retries(self):
        log = format_sent_log({"refused1_team_alert_handoff": NOW - timedelta(hours=1)})
        fake = Fake({"student_name": "Karan", "stage": "qualified", "needs_human": "true",
                     "last_follow_up_at": log})
        run_once(fake, Config(), "919111111111", True, now=NOW, out=lambda s: None)
        self.assertEqual(fake.sent, ["team_alert"])

    def test_refusal_count(self):
        self.assertEqual(refusal_count({"refused1_x": NOW, "refused2_x": NOW, "refused1_y": NOW}, "x"), 2)


class SafeWrites(unittest.TestCase):
    def test_write_keeps_fields_changed_since_the_list_was_read(self):
        fake = Fake({"student_name": "Karan", "stage": "qualified", "needs_human": "true"},
                    fresh={"student_name": "Karan", "stage": "qualified", "needs_human": "true", "area": "Mansarovar"})
        run_once(fake, Config(), "919111111111", True, now=NOW, out=lambda s: None)
        self.assertEqual(fake.updates[-1]["area"], "Mansarovar")
        self.assertIn("team_alert_handoff", fake.updates[-1]["last_follow_up_at"])

    def test_log_write_failure_does_not_crash_and_raises_an_alert(self):
        fake = Fake({"student_name": "Karan", "stage": "qualified", "needs_human": "true"}, update_fails=True)
        lines = []
        run_once(fake, Config(), "919111111111", True, now=NOW, out=lines.append)
        self.assertEqual(fake.sent, ["team_alert"])
        self.assertTrue(any("[ALERT]" in l for l in lines))

    def test_unreadable_chat_does_not_crash(self):
        class Broken(Fake):
            def last_messages(self, phone):
                raise ConnectionResetError("reset")
        fake = Broken({"student_name": "Karan", "stage": "qualified"})
        lines = []
        run_once(fake, Config(), "919111111111", True, now=NOW, out=lines.append)
        self.assertEqual(fake.sent, [])
        self.assertTrue(any("could not read the chat" in l for l in lines))

    def test_missing_team_phone_is_skipped_without_a_send_line(self):
        fake = Fake({"student_name": "Karan", "stage": "qualified", "needs_human": "true"})
        lines = []
        run_once(fake, Config(), "", True, now=NOW, out=lines.append)
        self.assertEqual(fake.sent, [])
        self.assertFalse(any("[SEND]" in l for l in lines))


class NudgeGap(unittest.TestCase):
    def test_second_nudge_waits_after_the_first(self):
        last_in = NOW - timedelta(days=10)
        lead = Lead(phone="919000000001", name="K", stage="qualified", follow_up_count=1,
                    sent={"lead_nudge_1": NOW - timedelta(minutes=5)}, last_inbound=last_in, last_role="assistant")
        self.assertEqual(decide(lead, NOW, Config()), [])

    def test_second_nudge_goes_after_the_gap(self):
        lead = Lead(phone="919000000001", name="K", stage="qualified", follow_up_count=1,
                    sent={"lead_nudge_1": NOW - timedelta(hours=19)},
                    last_inbound=NOW - timedelta(days=10), last_role="assistant")
        self.assertEqual([a.template for a in decide(lead, NOW, Config())], ["lead_nudge_2"])


class YesParser(unittest.TestCase):
    def test_real_yes(self):
        for t in ("yes", "haan", "ok confirm", "haan kar do", "kar do", "theek hai"):
            self.assertTrue(is_clear_yes(t), t)

    def test_questions_are_not_yes(self):
        for t in ("price kam kar do?", "kya kar sakte ho", "kab kar rahe ho", "ok but price?", "kar sakte ho kya"):
            self.assertFalse(is_clear_yes(t), t)


if __name__ == "__main__":
    unittest.main()
