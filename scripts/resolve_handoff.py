"""The team has dealt with a student who needed a person (complaint, asked for a human).

Clears needs_human and the handoff alert log in the contact, so the follow-up worker
treats the lead normally again and alerts the team if the student needs a person later.
It does not touch the stage and sends nothing to the student.

It only prints the plan unless you pass --send.

    python3 scripts/resolve_handoff.py 91XXXXXXXXXX          # plan
    python3 scripts/resolve_handoff.py 91XXXXXXXXXX --send   # really write it
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from worker.handoff import plan_resolve  # noqa: E402
from worker.kipps_client import KippsClient  # noqa: E402
from worker.run import load_env  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("phone", help="the student's number, digits with country code")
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
    fields, problems = plan_resolve(cf)
    if problems:
        print(f"{who}: {problems[0]}")
        return 1
    print(f"[{'SET ' if a.send else 'dry '}] {who}: {fields}")
    if a.send:
        client.update_contact(str(c.get("id", "")), {**cf, **fields})
        print("done. The handoff is closed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
