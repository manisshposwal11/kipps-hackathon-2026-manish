#!/usr/bin/env python3
"""Follow-up worker. Looks at every contact and decides what to send.

By default it is a DRY RUN: it only prints what it would do and changes
nothing. To really send templates and write back to Contacts, pass --send.
Real sends spend Kipps credits and need approved templates, so use --only
with one test number first.

  python3 -m worker.run                      # dry run, all contacts
  python3 -m worker.run --only 91XXXXXXXXXX  # dry run, one contact
  python3 -m worker.run --scale 60 --no-quiet   # demo mode: hours become minutes
  python3 -m worker.run --send --only 91XXXXXXXXXX
  python3 -m worker.run --loop 5             # repeat every 5 minutes

Settings come from .env: KIPPS_BASE_URL, KIPPS_API_KEY, AGENT_UUID (optional),
TEAM_PHONE (where team alerts go). Nothing secret is stored in the repo.
"""
import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .kipps_client import KippsClient
from .reconcile import RECONCILE_STAGES, reconcile, warnings
from .rules import (Config, Lead, decide, find_clashes, parse_sent_log, record_send, to_bool, to_int,
                    IST, NUDGE_STAGES)

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    env = dict(os.environ)
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    return env


def lead_from_contact(c, client):
    cf = c.get("custom_fields") or {}
    name = cf.get("student_name") or c.get("first_name") or ""
    lead = Lead(phone=str(c.get("phone_number", "")), name=name, contact_id=str(c.get("id", "")),
                stage=str(cf.get("stage") or ""), needs_human=to_bool(cf.get("needs_human")),
                area=str(cf.get("area") or ""), visit_date=str(cf.get("visit_date") or ""),
                visit_time=str(cf.get("visit_time") or ""),
                follow_up_count=to_int(cf.get("follow_up_count")),
                sent=parse_sent_log(cf.get("last_follow_up_at")))
    stage = lead.stage.lower()
    if stage in NUDGE_STAGES or stage == "visit_requested":    # only these need the chat history
        lead.last_inbound, lead.last_role = client.last_messages(lead.phone)
    return lead, dict(cf)


def repair_contact(c, client, today, send, out=print):
    """Fix what the agent forgot to save (see reconcile.py). Updates c in place so later steps see it."""
    cf = dict(c.get("custom_fields") or {})
    if str(cf.get("stage") or "").lower() not in RECONCILE_STAGES:
        return 0
    phone = str(c.get("phone_number", ""))
    try:
        messages = client.conversation(phone) if phone else []
    except Exception as e:  # the conversation endpoint is flaky; skip this contact, never crash the run
        out(f"[note] could not read the chat of ...{phone[-4:]}: {e}")
        messages = []
    who = f"{cf.get('student_name') or c.get('first_name') or 'unknown'} (...{phone[-4:]})"
    for note in warnings(cf):
        out(f"[warn] {who}: {note}")
    count = 0
    for fields, reason in reconcile(cf, messages, today):
        count += 1
        out(f"[{'FIX ' if send else 'dry '}] {who}: {fields} - {reason}")
        cf = {**cf, **{k: str(v) for k, v in fields.items()}}
        if send:
            client.update_contact(str(c.get("id", "")), cf)
    c["custom_fields"] = cf
    return count


def run_once(client, cfg, team_phone, send, only=None, now=None, out=print):
    now = now or datetime.now(timezone.utc)
    contacts = client.list_contacts()
    if only:
        contacts = [c for c in contacts if str(c.get("phone_number")) == only]
    leads, planned = [], 0
    today = now.astimezone(IST).date()
    for c in contacts:
        fixes = repair_contact(c, client, today, send, out)
        planned += fixes
        lead, cf = lead_from_contact(c, client)
        leads.append(lead)
        for a in decide(lead, now, cfg):
            planned += 1
            who = f"{lead.name or 'unknown'} ({lead.phone[-4:].rjust(len(lead.phone), '*')})"
            if a.kind == "set":
                out(f"[{'SET ' if send else 'dry '}] {who}: {a.fields} - {a.reason}")
                if send:
                    client.update_contact(lead.contact_id, {**cf, **{k: str(v) for k, v in a.fields.items()}})
                continue
            to = team_phone if a.to == "team" else lead.phone
            out(f"[{'SEND' if send else 'dry '}] {who}: {a.template} -> {a.to} {a.params} - {a.reason}")
            if a.to == "team" and not to:
                out("       skipped: TEAM_PHONE is not set")
                continue
            if send:
                client.send_template(a.template, to, a.params)
                fields = record_send(lead, a, now)
                cf = {**cf, **{k: str(v) for k, v in fields.items()}}
                client.update_contact(lead.contact_id, cf)
                lead.sent = parse_sent_log(fields["last_follow_up_at"])
                lead.follow_up_count = to_int(fields.get("follow_up_count", lead.follow_up_count))
    for d, t, n in find_clashes(leads, cfg.clash_limit):
        out(f"[note] {n} students want {d} {t} (limit {cfg.clash_limit}): the team should move some")
    out(f"checked {len(contacts)} contacts at {now.astimezone(IST):%d %b %H:%M} IST, {planned} action(s), "
        f"{'SENT' if send else 'dry run'}")
    return planned


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--send", action="store_true", help="really send templates and update contacts")
    ap.add_argument("--only", help="only this phone number (digits with country code)")
    ap.add_argument("--scale", type=float, default=1.0, help="demo mode: 60 = every hour becomes a minute")
    ap.add_argument("--no-quiet", action="store_true", help="ignore quiet hours")
    ap.add_argument("--loop", type=float, help="repeat every N minutes")
    a = ap.parse_args(argv)
    env = load_env()
    if not env.get("KIPPS_API_KEY") or not env.get("KIPPS_BASE_URL"):
        print("KIPPS_BASE_URL and KIPPS_API_KEY must be in .env")
        return 2
    client = KippsClient(env["KIPPS_BASE_URL"], env["KIPPS_API_KEY"], env.get("AGENT_UUID", ""))
    cfg = Config(time_scale=a.scale, quiet_enabled=not a.no_quiet)
    while True:
        run_once(client, cfg, env.get("TEAM_PHONE", ""), a.send, a.only)
        if not a.loop:
            return 0
        time.sleep(a.loop * 60)


if __name__ == "__main__":
    sys.exit(main())
