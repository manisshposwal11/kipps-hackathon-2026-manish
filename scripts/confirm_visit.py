"""The team confirms a visit after talking to the student.

Moves the contact to stage visit_scheduled and clears needs_human. The follow-up
worker then sends the visit_confirmation template and the reminders on its own
(python3 -m worker.run --send --only <phone>).

It only prints the plan unless you pass --send. Nothing is sent to the student here.

    python3 scripts/confirm_visit.py 91XXXXXXXXXX                       # plan, uses the saved date and time
    python3 scripts/confirm_visit.py 91XXXXXXXXXX --date 2026-12-19 --time 11:00 --send
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.handoff import plan_confirm  # noqa: E402
from worker.kipps_client import KippsClient  # noqa: E402
from worker.rules import IST  # noqa: E402
from worker.run import load_env  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phone", help="the student's number, digits with country code")
    ap.add_argument("--date", help="visit date YYYY-MM-DD (default: the saved visit_date)")
    ap.add_argument("--time", help="visit time 11:00, 15:00 or 17:00 (default: the saved visit_time)")
    ap.add_argument("--send", action="store_true", help="really write the change to the contact")
    a = ap.parse_args(argv)
    env = load_env()
    if not env.get("KIPPS_API_KEY") or not env.get("KIPPS_BASE_URL"):
        print("KIPPS_BASE_URL and KIPPS_API_KEY must be in .env")
        return 2
    client = KippsClient(env["KIPPS_BASE_URL"], env["KIPPS_API_KEY"], env.get("AGENT_UUID", ""))
    matches = [c for c in client.list_contacts() if str(c.get("phone_number")) == a.phone]
    if not matches:
        print("no contact with that number")
        return 1
    c = matches[0]
    cf = dict(c.get("custom_fields") or {})
    who = f"{cf.get('student_name') or c.get('first_name') or 'unknown'} (...{a.phone[-4:]})"
    fields, problems = plan_confirm(cf, datetime.now(IST).date(), a.date, a.time)
    if problems:
        print(f"not confirming {who}:")
        for p in problems:
            print(f"- {p}")
        return 1
    print(f"[{'SET ' if a.send else 'dry '}] {who}: {fields}")
    if a.send:
        client.update_contact(str(c.get("id", "")), {**cf, **fields})
        print("done. The worker will send the visit_confirmation and the reminders.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
