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
  python3 -m worker.run --repair-only --only 91XXXXXXXXXX   # fix contact fields, send NO template
  python3 -m worker.run --loop 5             # repeat every 5 minutes

Settings come from .env: KIPPS_BASE_URL, KIPPS_API_KEY, AGENT_UUID (optional),
TEAM_PHONE (where team alerts go), AGENT_WHATSAPP (the agent's own WhatsApp number,
digits, needed to send templates). Nothing secret is stored in the repo.

Before sending, the worker looks at the contacts it messaged recently. If Meta refused a
message (delivery_failed), that send is removed from the contact's send log so it is tried
again, and if the error means no template can go out at all (131042, billing not set up in
Meta) it holds every template send for the run, because Kipps charges credits for failed ones.
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .delivery import blocking, failed_keys
from .kipps_client import KippsClient
from .reconcile import RECONCILE_STAGES, reconcile, warnings
from .rules import (Config, Lead, decide, find_clashes, format_sent_log, parse_sent_log, record_send,
                    refusal_count, MAX_REFUSALS, to_bool, to_int, IST, NUDGE_STAGES)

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


def safe_update(client, contact_id, base_fields, changes, out=print):
    """Write `changes` on top of the contact's CURRENT fields, so a stale copy never overwrites newer data.

    Returns the merged fields. If the fresh read fails the stale copy is used rather than losing the change.
    """
    try:
        fresh = (client.get_contact(contact_id) or {}).get("custom_fields")
    except Exception as e:
        out(f"[note] could not re-read contact {contact_id} before writing, using the earlier copy: {e}")
        fresh = None
    merged = {**(fresh if isinstance(fresh, dict) and fresh else base_fields),
              **{k: str(v) for k, v in changes.items()}}
    client.update_contact(contact_id, merged)
    return merged


def lead_from_contact(c, client, out=print):
    cf = c.get("custom_fields") or {}
    name = cf.get("student_name") or c.get("first_name") or ""
    lead = Lead(phone=str(c.get("phone_number", "")), name=name, contact_id=str(c.get("id", "")),
                stage=str(cf.get("stage") or ""), needs_human=to_bool(cf.get("needs_human")),
                area=str(cf.get("area") or ""), visit_date=str(cf.get("visit_date") or ""),
                visit_time=str(cf.get("visit_time") or ""),
                follow_up_count=to_int(cf.get("follow_up_count")),
                sent=parse_sent_log(cf.get("last_follow_up_at")))
    stage = lead.stage.lower()
    if stage in NUDGE_STAGES or stage == "visit_requested" or lead.needs_human:    # only these need the chat history
        try:
            lead.last_inbound, lead.last_role = client.last_messages(lead.phone)
        except Exception as e:      # unknown chat: send nothing for this lead this run, never crash
            out(f"[note] could not read the chat of ...{lead.phone[-4:]}, skipping its nudges: {e}")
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
            cf = safe_update(client, str(c.get("id", "")), cf, fields, out)
    c["custom_fields"] = cf
    return count


RECENT_SENDS = timedelta(hours=24)    # only chats we messaged in the last 24 hours are checked


def check_deliveries(contacts, client, now, send, out=print):
    """Find sends that Meta refused. Returns the reason sending must stop, or None.

    A refused send is removed from the contact's send log (written back only with --send), so
    the worker does not think the student or the team was reached.
    """
    reason = None
    for c in contacts:
        cf = dict(c.get("custom_fields") or {})
        sent = parse_sent_log(cf.get("last_follow_up_at"))
        recent = {k: v for k, v in sent.items() if now - v <= RECENT_SENDS}
        phone = str(c.get("phone_number", ""))
        if not recent or not phone:
            continue
        try:
            failures = client.failed_sends(phone)
        except Exception as e:      # never crash the run because the chat could not be read
            out(f"[note] could not check deliveries for ...{phone[-4:]}: {e}")
            continue
        who = f"{cf.get('student_name') or c.get('first_name') or 'unknown'} (...{phone[-4:]})"
        drop = failed_keys(recent, failures)
        if drop:
            out(f"[warn] {who}: Meta refused {', '.join(drop)}; removed from the send log so it is tried again")
            kept = {k: v for k, v in sent.items() if k not in drop}
            for k in drop:      # remember the refusal so the same send is not retried forever
                kept[f"refused{refusal_count(sent, k) + 1}_{k}"] = now
            cf["last_follow_up_at"] = format_sent_log(kept)
            if send:
                cf = safe_update(client, str(c.get("id", "")), cf, {"last_follow_up_at": cf["last_follow_up_at"]}, out)
            c["custom_fields"] = cf
        hit = blocking(failures, min(recent.values()) - timedelta(minutes=1))
        if hit:
            reason = f"Meta error {hit[0]} ({hit[1]}): templates are held until this is fixed"
    if reason:
        out(f"[HOLD] {reason}")
    return reason


def _handle_contact(c, client, cfg, team_phone, send, templates, blocked, now, today, leads, out):
    """Repairs and actions for one contact. Returns how many actions were planned."""
    planned = repair_contact(c, client, today, send, out)
    lead, cf = lead_from_contact(c, client, out)
    leads.append(lead)
    for a in decide(lead, now, cfg):
        planned += 1
        who = f"{lead.name or 'unknown'} ({lead.phone[-4:].rjust(len(lead.phone), '*')})"
        if a.kind == "set":
            out(f"[{'SET ' if send else 'dry '}] {who}: {a.fields} - {a.reason}")
            if send:
                cf = safe_update(client, lead.contact_id, cf, a.fields, out)
            continue
        to = team_phone if a.to == "team" else lead.phone
        if blocked:
            out(f"[hold] {who}: {a.template} -> {a.to} not sent - {blocked}")
            continue
        if a.key and refusal_count(lead.sent, a.key) >= MAX_REFUSALS:
            out(f"[give up] {who}: {a.template} was refused by Meta {MAX_REFUSALS} times, not retried - the team should check")
            continue
        if a.to == "team" and not to:
            out(f"[skip] {who}: {a.template} not sent, TEAM_PHONE is not set")
            continue
        really = send and templates
        out(f"[{'SEND' if really else 'dry '}] {who}: {a.template} -> {a.to} {a.params} - {a.reason}")
        if really:
            client.send_template(a.template, to, a.params)
            fields = record_send(lead, a, now)
            lead.sent = parse_sent_log(fields["last_follow_up_at"])    # remembered even if the write below fails
            lead.follow_up_count = to_int(fields.get("follow_up_count", lead.follow_up_count))
            for attempt in range(3):
                try:
                    cf = safe_update(client, lead.contact_id, cf, fields, out)
                    break
                except Exception as e:
                    out(f"[warn] {who}: template sent but the send log could not be saved (try {attempt + 1}/3): {e}")
                    time.sleep(2)
            else:
                out(f"[ALERT] {who}: {a.template} WAS SENT but not logged; fix last_follow_up_at by hand or it may repeat")
                break
    return planned


def run_once(client, cfg, team_phone, send, only=None, now=None, out=print, templates=True):
    """send=True writes to Contacts; templates=False keeps every WhatsApp template unsent (repair only)."""
    now = now or datetime.now(timezone.utc)
    contacts = client.list_contacts()
    if only:
        contacts = [c for c in contacts if str(c.get("phone_number")).endswith(only)]    # full number or just its last digits
    leads, planned = [], 0
    today = now.astimezone(IST).date()
    blocked = check_deliveries(contacts, client, now, send, out)
    for c in contacts:
        try:
            planned += _handle_contact(c, client, cfg, team_phone, send, templates, blocked, now, today, leads, out)
        except Exception as e:      # one bad contact must never stop the others
            out(f"[error] contact {c.get('id')} skipped this run: {e}")
    for d, t, n in find_clashes(leads, cfg.clash_limit):
        out(f"[note] {n} students want {d} {t} (limit {cfg.clash_limit}): the team should move some")
    mode = ("SENT" if templates else "repairs written, no templates sent") if send else "dry run"
    out(f"checked {len(contacts)} contacts at {now.astimezone(IST):%d %b %H:%M} IST, {planned} action(s), {mode}")
    return planned


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--send", action="store_true", help="really send templates and update contacts")
    ap.add_argument("--repair-only", action="store_true",
                    help="write contact fixes (repairs, stage changes) but never send a template")
    ap.add_argument("--only", help="only this phone number (full number, or its last 4+ digits)")
    ap.add_argument("--scale", type=float, default=1.0, help="demo mode: 60 = every hour becomes a minute")
    ap.add_argument("--no-quiet", action="store_true", help="ignore quiet hours")
    ap.add_argument("--loop", type=float, help="repeat every N minutes")
    a = ap.parse_args(argv)
    env = load_env()
    if not env.get("KIPPS_API_KEY") or not env.get("KIPPS_BASE_URL"):
        print("KIPPS_BASE_URL and KIPPS_API_KEY must be in .env")
        return 2
    client = KippsClient(env["KIPPS_BASE_URL"], env["KIPPS_API_KEY"], env.get("AGENT_UUID", ""),
                         agent_number=env.get("AGENT_WHATSAPP", ""))
    cfg = Config(time_scale=a.scale, quiet_enabled=not a.no_quiet)
    while True:
        try:
            run_once(client, cfg, env.get("TEAM_PHONE", ""), a.send or a.repair_only, a.only,
                     templates=not a.repair_only)
        except Exception as e:      # a failed run (network, Kipps down) must not kill --loop
            print(f"[error] run failed, will retry: {e}")
            if not a.loop:
                return 1
        if not a.loop:
            return 0
        time.sleep(a.loop * 60)


if __name__ == "__main__":
    sys.exit(main())
