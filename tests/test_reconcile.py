import sys, unittest
from datetime import date, datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.reconcile import is_clear_yes, parse_confirm_question, pending_visit, reconcile, fix_stage

TODAY = date(2026, 12, 16)
T = lambda m: datetime(2026, 12, 16, 18, m, tzinfo=timezone.utc)
Q = "Kya main 2026-12-17 ko 15:00 baje ke liye aapki visit request confirm kar doon?"
SIX = dict(student_name="Rohan", area="MBM", budget_inr="7000", room_type="any", food_pref="veg", move_in_date="2027-02-07")


class T1(unittest.TestCase):
    def test_yes(self):
        for s in ["haan", "Haan confirm karo", "yes", "ok", "हाँ", "Yes please confirm"]:
            self.assertTrue(is_clear_yes(s), s)
        for s in ["nahi", "haan but 17 ko nahi", "kal 5 baje", "haan par time change karo", "kitna rent hai", ""]:
            self.assertFalse(is_clear_yes(s), s)

    def test_parse(self):
        self.assertEqual(parse_confirm_question(Q, TODAY), ("2026-12-17", "15:00"))
        self.assertEqual(parse_confirm_question("Should I confirm your visit request for 17 December at 3:00 PM?", TODAY), ("2026-12-17", "15:00"))
        self.assertIsNone(parse_confirm_question("Kab aana hai? 17 ko 15:00 free hai", TODAY))
        self.assertIsNone(parse_confirm_question("Confirm for 2026-12-17 at 09:00?", TODAY))

    def test_pending(self):
        m = [(T(1), "assistant", Q), (T(2), "user", "haan confirm karo"), (T(3), "assistant", "Theek hai")]
        self.assertEqual(pending_visit(m, TODAY), ("2026-12-17", "15:00"))
        self.assertIsNone(pending_visit([(T(1), "assistant", Q), (T(2), "user", "nahi")], TODAY))
        self.assertIsNone(pending_visit([(T(1), "assistant", Q)], TODAY))

    def test_reconcile_visit_and_idempotent(self):
        m = [(T(1), "assistant", Q), (T(2), "user", "haan")]
        cf = {**SIX, "stage": "qualified", "visit_date": "2026-12-17"}
        out = reconcile(cf, m, TODAY)
        fields = out[0][0]
        self.assertEqual(fields, {"visit_time": "15:00", "stage": "visit_requested", "needs_human": "true"})
        self.assertEqual(reconcile({**cf, **fields}, m, TODAY), [])

    def test_no_touch_later_stage(self):
        m = [(T(1), "assistant", Q), (T(2), "user", "haan")]
        self.assertEqual(reconcile({**SIX, "stage": "visit_scheduled"}, m, TODAY), [])
        self.assertEqual(reconcile({**SIX, "stage": "opted_out"}, m, TODAY), [])

    def test_stage(self):
        self.assertEqual(fix_stage({**SIX, "stage": "qualifying"}), {"stage": "qualified"})
        self.assertEqual(fix_stage({"area": "MBM", "stage": "new"}), {"stage": "qualifying"})
        self.assertEqual(fix_stage({**SIX, "stage": "qualified"}), {})


if __name__ == "__main__":
    unittest.main()
