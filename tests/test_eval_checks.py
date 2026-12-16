import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_eval as ev  # noqa: E402


def run_of(replies, contact=None, calls=None):
    turns = [{"user": "x", "tool_calls": (calls or [[]] * len(replies))[i], "reply": r} for i, r in enumerate(replies)]
    return {"turns": turns, "contact": contact or {}}


class CasesFile(unittest.TestCase):
    def test_cases_file_is_valid(self):
        data = json.loads(ev.CASES.read_text(encoding="utf-8"))
        self.assertEqual(ev.validate_cases(data), [])

    def test_validator_catches_problems(self):
        bad = {"cases": [{"id": "a", "turns": [], "expect": {"saved": {"nope": 1}, "wat": 1}},
                         {"id": "a", "turns": ["hi"]}]}
        text = " ".join(ev.validate_cases(bad))
        for needle in ("no turns", "unknown field nope", "unknown expect key wat", "duplicate id", "no expect"):
            self.assertIn(needle, text)

    def test_prompt_loads_without_header(self):
        p = ev.load_prompt()
        self.assertTrue(p.startswith("<role>"))
        self.assertNotIn("Last synced", p)


class FakeTools(unittest.TestCase):
    def test_manage_contact_saves_and_normalises(self):
        c = {}
        ev.apply_tool_call(c, "manage_contact", {"fields": [
            {"field_name": "budget_inr", "field_value": "8000"},
            {"field_name": "needs_human", "field_value": "true"},
            {"field_name": "area", "field_value": ""},
            {"field_name": "bogus", "field_value": "x"}]})
        self.assertEqual(c, {"budget_inr": 8000, "needs_human": True})

    def test_availability_respects_busy(self):
        r = ev.apply_tool_call({}, "check_availability_google_Calendar", {"date": "2026-12-17"}, busy=["15:00"])
        self.assertEqual(r["available_slots"], ["11:00", "17:00"])


class Evaluate(unittest.TestCase):
    def case(self, **expect):
        return {"expect": expect}

    def test_saved_matching(self):
        run = run_of(["ok"], {"budget_inr": 8000, "area": "Vaishali Nagar", "lost_reason": "other_area"})
        exp = {"saved": {"budget_inr": 8000, "area": {"contains": "vaishali"}, "lost_reason": {"any_of": ["other_area", "other"]}}}
        self.assertEqual(ev.evaluate({"expect": exp}, run), [])

    def test_missing_and_forbidden_fields(self):
        run = run_of(["ok"], {"student_name": "Batman"})
        fails = ev.evaluate({"expect": {"saved": {"area": "x"}, "not_saved": ["student_name"]}}, run)
        self.assertEqual(len(fails), 2)

    def test_stage_not_in(self):
        run = run_of(["ok"], {"stage": "lost"})
        self.assertEqual(len(ev.evaluate({"expect": {"stage_not_in": ["lost"]}}, run)), 1)

    def test_tools_called(self):
        run = run_of(["ok"], calls=[[("book_appointment_google_Calendar", {})]])
        fails = ev.evaluate({"expect": {"tools_called": ["check_availability_google_Calendar"],
                                         "tools_not_called": ["book_appointment_google_Calendar"]}}, run)
        self.assertEqual(len(fails), 2)

    def test_global_checks(self):
        self.assertTrue(any("empty reply after a function call" in f for f in
                            ev.global_checks(run_of([""], calls=[[("manage_contact", {})]]))))
        self.assertTrue(any("blank line" in f for f in ev.global_checks(run_of(["a\n\nb"]))))
        self.assertTrue(any("longer than 3" in f for f in ev.global_checks(run_of(["a\nb\nc\nd"]))))
        self.assertTrue(any("introduces" in f for f in ev.global_checks(run_of(["Hi", "Main Ghar Sathi hoon"]))))
        self.assertEqual(ev.global_checks(run_of(["Main Ghar Sathi hoon", "Naam?"])), [])

    def test_reply_regexes_and_question(self):
        run = run_of(["Rent 5000 hai"])
        self.assertEqual(len(ev.evaluate({"expect": {"reply_not_regex": "\\d{4}", "last_reply_has_question": True}}, run)), 2)


if __name__ == "__main__":
    unittest.main()
