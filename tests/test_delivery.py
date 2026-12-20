import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.delivery import blocking, failed_keys, parse_error  # noqa: E402
from worker.kipps_client import KippsClient, KippsError  # noqa: E402
from worker.rules import Config, IST, Lead, decide, format_sent_log, parse_sent_log  # noqa: E402
from worker.run import check_deliveries, run_once  # noqa: E402

UTC = timezone.utc
T0 = datetime(2026, 12, 17, 17, 39, 1, tzinfo=UTC)
RAW = json.dumps([{"code": 131042, "title": "Business eligibility payment issue", "message": "x"}])


class ParseAndMatch(unittest.TestCase):
    def test_parse_error(self):
        self.assertEqual(parse_error(RAW), (131042, "Business eligibility payment issue"))
        self.assertEqual(parse_error(None), (None, ""))
        self.assertEqual(parse_error("not json")[0], None)

    def test_failed_keys_match_by_time(self):
        sent = {"team_alert_handoff": T0, "lead_nudge_1": T0 - timedelta(hours=3)}
        fails = [(T0 + timedelta(seconds=20), 131042, "t")]
        self.assertEqual(failed_keys(sent, fails), ["team_alert_handoff"])

    def test_one_failure_explains_one_send(self):
        sent = {"a": T0, "b": T0 + timedelta(seconds=5)}
        self.assertEqual(len(failed_keys(sent, [(T0 + timedelta(seconds=20), 1, "t")])), 1)

    def test_no_failure_no_drop(self):
        self.assertEqual(failed_keys({"a": T0}, []), [])
        self.assertEqual(failed_keys({"a": T0}, [(T0 + timedelta(hours=2), 1, "t")]), [])

    def test_blocking_only_for_billing_error_and_recent(self):
        f = [(T0 + timedelta(seconds=20), 131042, "billing")]
        self.assertEqual(blocking(f, T0 - timedelta(minutes=1)), (131042, "billing"))
        self.assertIsNone(blocking(f, T0 + timedelta(hours=1)))
        self.assertIsNone(blocking([(T0, 131026, "other")], T0 - timedelta(minutes=1)))


class Capture(KippsClient):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.calls = []
        self.chat = {"results": []}

    def _request(self, method, path, body=None, retries=None):
        self.calls.append((method, path, body))
        return self.chat if method == "GET" else {"result": {"delivery_status": "sent"}}


class ClientFormat(unittest.TestCase):
    def test_send_template_uses_the_working_format(self):
        c = Capture("https://x", "k", "uuid-1", agent_number="+91 80000 00001")
        c.send_template("lead_nudge_1", "919000000001", ["Karan"])
        method, path, body = c.calls[0]
        self.assertEqual((method, path), ("POST", "/integrations/whatsapp-agent/send-template/"))
        self.assertEqual(body["parameters"], {"body": ["Karan"]})
        self.assertEqual(body["whatsapp_number"], "918000000001")
        self.assertEqual((body["template_name"], body["to"], body["agent_uuid"]), ("lead_nudge_1", "919000000001", "uuid-1"))

    def test_parameters_are_strings(self):
        c = Capture("https://x", "k", agent_number="918000000001")
        c.send_template("visit_reminder_1h", "9190", ["Karan", 3])
        self.assertEqual(c.calls[0][2]["parameters"], {"body": ["Karan", "3"]})

    def test_refuses_without_the_agent_number(self):
        with self.assertRaises(KippsError):
            Capture("https://x", "k").send_template("t", "9190", ["a"])

    def test_failed_sends_reads_the_chat(self):
        c = Capture("https://x", "k")
        c.chat = {"results": [{"phone_number": "9190", "messages": [
            {"role": "assistant", "delivery_status": "read", "created_at": "2026-12-17T17:00:00"},
            {"role": "assistant", "delivery_status": "delivery_failed", "error_message": RAW,
             "created_at": "2026-12-17T17:39:21.900000"}]}]}
        self.assertEqual(c.failed_sends("9190"),
                         [(datetime(2026, 12, 17, 17, 39, 21, 900000, tzinfo=UTC), 131042,
                           "Business eligibility payment issue")])


class Fake:
    """A tiny stand-in for the Kipps client: one contact that was alerted a moment ago."""
    def __init__(self, sent_at, failures):
        self.cf = {"student_name": "Karan", "stage": "qualified", "needs_human": "true",
                   "last_follow_up_at": format_sent_log({"team_alert_handoff": sent_at})}
        self.failures, self.sent, self.updates = failures, [], []

    def list_contacts(self):
        return [{"id": "1", "phone_number": "919000000001", "first_name": "K", "custom_fields": dict(self.cf)}]

    def last_messages(self, phone):
        return T0 - timedelta(minutes=5), "user"

    def conversation(self, phone):
        return []

    def failed_sends(self, phone):
        return self.failures

    def update_contact(self, cid, cf):
        self.updates.append(cf)

    def send_template(self, name, to, params):
        self.sent.append(name)


class Worker(unittest.TestCase):
    NOW = T0 + timedelta(minutes=10)

    def test_failed_send_is_removed_from_the_log_and_sends_are_held(self):
        fake = Fake(T0, [(T0 + timedelta(seconds=20), 131042, "billing")])
        lines = []
        reason = check_deliveries(fake.list_contacts(), fake, self.NOW, True, lines.append)
        self.assertIn("131042", reason)
        self.assertEqual(len(fake.updates), 1)
        self.assertEqual(set(parse_sent_log(fake.updates[0]["last_follow_up_at"])), {"refused1_team_alert_handoff"})
        self.assertTrue(any("[HOLD]" in l for l in lines))

    def test_dry_run_changes_nothing(self):
        fake = Fake(T0, [(T0 + timedelta(seconds=20), 131042, "billing")])
        check_deliveries(fake.list_contacts(), fake, self.NOW, False, lambda s: None)
        self.assertEqual(fake.updates, [])

    def test_nothing_is_sent_while_held(self):
        fake = Fake(T0, [(T0 + timedelta(seconds=20), 131042, "billing")])
        lines = []
        run_once(fake, Config(), "919111111111", True, now=self.NOW, out=lines.append)
        self.assertEqual(fake.sent, [])
        self.assertTrue(any("[hold]" in l and "team_alert" in l for l in lines))

    def test_without_failures_the_alert_is_not_repeated_and_nothing_changes(self):
        fake = Fake(T0, [])
        run_once(fake, Config(), "919111111111", True, now=self.NOW, out=lambda s: None)
        self.assertEqual((fake.sent, fake.updates), ([], []))

    def test_old_sends_are_not_checked(self):
        fake = Fake(T0 - timedelta(hours=30), [(T0 - timedelta(hours=30), 131042, "billing")])
        self.assertIsNone(check_deliveries(fake.list_contacts(), fake, self.NOW, True, lambda s: None))
        self.assertEqual(fake.updates, [])

    def test_a_failure_from_nine_hours_ago_is_still_caught(self):
        sent = T0 - timedelta(hours=9)
        fake = Fake(sent, [(sent + timedelta(seconds=20), 131042, "billing")])
        reason = check_deliveries(fake.list_contacts(), fake, self.NOW, True, lambda s: None)
        self.assertIn("131042", reason)
        self.assertEqual(set(parse_sent_log(fake.updates[0]["last_follow_up_at"])), {"refused1_team_alert_handoff"})

    def test_repair_only_sends_no_template_and_writes_no_send_log(self):
        fake = Fake(T0 - timedelta(hours=40), [])
        fake.cf["last_follow_up_at"] = ""            # nobody alerted yet: the worker plans a team alert
        lines = []
        run_once(fake, Config(), "919111111111", True, now=self.NOW, out=lines.append, templates=False)
        self.assertEqual((fake.sent, fake.updates), ([], []))
        self.assertTrue(any("[dry ]" in l and "team_alert" in l for l in lines))
        self.assertTrue(any("no templates sent" in l for l in lines))

    def test_repair_only_still_writes_contact_changes(self):
        fake = Fake(T0 - timedelta(hours=40), [])
        fake.cf["needs_human"] = "false"             # handled: the worker clears the old alert log
        fake.cf["last_follow_up_at"] = format_sent_log({"team_alert_handoff": T0 - timedelta(hours=40)})
        run_once(fake, Config(), "919111111111", True, now=self.NOW, out=lambda s: None, templates=False)
        self.assertEqual(fake.sent, [])
        self.assertEqual(len(fake.updates), 1)
        self.assertEqual(parse_sent_log(fake.updates[0]["last_follow_up_at"]), {})


class TeamAlertClock(unittest.TestCase):
    def test_team_alert_time_is_24_hour(self):
        now = datetime(2026, 12, 17, 23, 9, tzinfo=IST)
        lead = Lead(phone="919000000001", name="Karan", stage="qualified", needs_human=True,
                    last_role="user", last_inbound=datetime(2026, 12, 17, 23, 8, tzinfo=IST))
        a = decide(lead, now, Config())
        self.assertEqual(a[0].params[3], "17 Dec 23:08")


if __name__ == "__main__":
    unittest.main()
