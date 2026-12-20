"""Follow-up rules for Ghar Sathi. Pure functions: no network, no clock.

decide() looks at one lead and the current time and returns the actions the
worker should take. Everything that talks to Kipps lives in kipps_client.py,
so these rules can be tested without WhatsApp or credits.

Rules in short:
- Quiet hours 9 PM to 9 AM (IST): no nudges and no no-show rescue.
- At most 2 nudges. A student who replies after a nudge starts again from 0.
- About 48 hours of silence after the second nudge: stage lost, reason
  no_response, and no message.
- opted_out, lost, booked and visit_done leads are never touched.
- Leads marked needs_human get no nudges (the team is handling them). They get
  one team alert (template team_alert) and, if the student is still waiting
  after 4 hours, one reminder alert. When needs_human is cleared again the alert
  log is cleared too, so the next handoff alerts again.
- Visit templates are only for stage visit_scheduled.
- Nothing is sent twice: every send is written to a small log in the contact's
  last_follow_up_at field ("template@iso;template@iso").
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30))
TERMINAL = {"opted_out", "lost", "booked", "visit_done"}
NUDGE_STAGES = {"", "qualifying", "qualified"}
NUDGE_TEMPLATES = ("lead_nudge_1", "lead_nudge_2")
HANDOFF_KEYS = ("team_alert_handoff", "team_alert_handoff_2")


@dataclass(frozen=True)
class Config:
    time_scale: float = 1.0          # demo mode: 60 turns every hour into a minute
    quiet_enabled: bool = True
    quiet_start_hour: int = 21
    quiet_end_hour: int = 9
    nudge1_h: float = 4
    nudge2_h: float = 22
    lost_h: float = 48
    team_after_request_min: float = 30
    handoff_realert_h: float = 4          # student still unanswered this long after the first handoff alert
    reminder24_h: float = 24
    reminder24_stop_h: float = 3          # no 24h reminder in the last 3 hours before the visit
    reminder24_min_gap_after_confirm_h: float = 3
    reminder1_h: float = 1
    team_status_after_h: float = 1
    noshow_after_h: float = 3
    noshow_until_h: float = 24
    clash_limit: int = 3

    def hours(self, h):
        return timedelta(hours=h / self.time_scale)

    def minutes(self, m):
        return timedelta(minutes=m / self.time_scale)


@dataclass
class Lead:
    phone: str
    name: str = ""
    stage: str = ""
    needs_human: bool = False
    area: str = ""
    visit_date: str = ""
    visit_time: str = ""
    follow_up_count: int = 0
    sent: dict = field(default_factory=dict)          # template or key -> aware datetime
    last_inbound: Optional[datetime] = None            # last message from the student
    last_role: Optional[str] = None                    # role of the very last message
    contact_id: str = ""


@dataclass
class Action:
    kind: str                       # "send" or "set"
    template: str = ""
    to: str = "student"             # "student" or "team"
    params: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)
    key: str = ""                   # name recorded in the sent log
    reason: str = ""


# ---------- small helpers ----------

def to_bool(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def to_int(v, default=0):
    try:
        return int(float(str(v)))
    except (TypeError, ValueError):
        return default


def parse_sent_log(text):
    out = {}
    for part in str(text or "").split(";"):
        if "@" not in part:
            continue
        name, iso = part.split("@", 1)
        try:
            dt = datetime.fromisoformat(iso.strip())
        except ValueError:
            continue
        out[name.strip()] = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return out


MAX_REFUSALS = 2    # Meta refused the same send this many times: stop trying and let the team handle it


def refusal_count(sent, key):
    """How many times a send with this key was refused (counted by refusedN_<key> entries in the log)."""
    return sum(1 for k in sent if k.startswith("refused") and k.endswith("_" + key))


def format_sent_log(sent, keep=14):
    items = sorted(sent.items(), key=lambda kv: kv[1])[-keep:]
    return ";".join(f"{k}@{v.isoformat()}" for k, v in items)


def in_quiet_hours(now, cfg):
    if not cfg.quiet_enabled or cfg.time_scale != 1.0:
        return False
    h = now.astimezone(IST).hour
    return h >= cfg.quiet_start_hour or h < cfg.quiet_end_hour


def visit_datetime(lead):
    """The visit as an aware IST datetime, or None if the fields are missing."""
    try:
        d = datetime.strptime(str(lead.visit_date)[:10], "%Y-%m-%d")
        hh, mm = str(lead.visit_time).strip().split(":")[:2]
        return d.replace(hour=int(hh), minute=int(mm), tzinfo=IST)
    except (ValueError, TypeError):
        return None


def show_date(dt):
    return dt.strftime("%d %b").lstrip("0")


def show_time(dt):
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d}"


def show_stamp(dt):
    """Date and 24-hour time for the team, e.g. '17 Dec 23:08' (no AM/PM to misread)."""
    return f"{show_date(dt)} {dt:%H:%M}"


def first_name(lead):
    return (lead.name or "").strip().split(" ")[0] or "dost"


# ---------- the rules ----------

def decide(lead, now, cfg=Config()):
    """Return the list of Actions for one lead at time `now` (aware datetime)."""
    stage = (lead.stage or "").strip().lower()
    if stage in TERMINAL:
        return []
    handoff = _handoff_actions(lead, now, cfg, stage)
    if handoff is not None:
        return handoff
    if stage == "visit_scheduled":
        return _visit_actions(lead, now, cfg)
    if stage == "visit_requested":
        return _requested_actions(lead, now, cfg)
    if stage in NUDGE_STAGES:
        return _nudge_actions(lead, now, cfg)
    return []


def _handoff_actions(lead, now, cfg, stage):
    """A student the agent passed to a person (complaint, asked for someone).

    Returns None when this rule does not apply (normal rules continue). The visit stages have
    their own team alerts, so they are left alone.
    """
    if stage in ("visit_requested", "visit_scheduled"):
        return None
    if not lead.needs_human:
        if any(k in lead.sent for k in HANDOFF_KEYS):
            rest = {k: v for k, v in lead.sent.items() if k not in HANDOFF_KEYS}
            return [Action("set", fields={"last_follow_up_at": format_sent_log(rest)},
                           reason="handled by the team, alert log cleared")]
        return None
    since = (lead.last_inbound or now).astimezone(IST)
    when = show_stamp(since)
    first, second = HANDOFF_KEYS
    if first not in lead.sent:
        return [Action("send", "team_alert", to="team", key=first,
                       params=[first_name(lead), lead.phone, "Student ko insaan se baat karni hai ya complaint hai", when],
                       reason="student needs a person")]
    if (second not in lead.sent and lead.last_role == "user" and lead.last_inbound is not None
            and now - lead.sent[first] >= cfg.hours(cfg.handoff_realert_h)):
        return [Action("send", "team_alert", to="team", key=second,
                       params=[first_name(lead), lead.phone, "Reminder: student reply ka intezaar kar raha hai", when],
                       reason="student still waiting after the first alert")]
    return []


def _nudge_actions(lead, now, cfg):
    if lead.needs_human or lead.last_inbound is None:
        return []
    sent_nudges = {k: v for k, v in lead.sent.items() if k in NUDGE_TEMPLATES}
    # The student answered after our last nudge: forget the nudges and start again.
    if sent_nudges and lead.last_inbound > max(sent_nudges.values()):
        rest = {k: v for k, v in lead.sent.items() if k not in NUDGE_TEMPLATES}
        return [Action("set", fields={"follow_up_count": 0, "last_follow_up_at": format_sent_log(rest)},
                       reason="student replied after a nudge, counter reset")]
    if lead.last_role == "user":
        return []   # the student wrote last; the agent owes them a reply, not a nudge
    silent = now - lead.last_inbound
    count = max(lead.follow_up_count, len(sent_nudges))
    if count >= 2:
        if silent >= cfg.hours(cfg.lost_h):
            return [Action("set", fields={"stage": "lost", "lost_reason": "no_response"},
                           reason="silent after two nudges")]
        return []
    if in_quiet_hours(now, cfg):
        return []
    if count == 0 and silent >= cfg.hours(cfg.nudge1_h):
        return [Action("send", "lead_nudge_1", params=[first_name(lead)], key="lead_nudge_1",
                       reason="first nudge")]
    nudge1_at = sent_nudges.get("lead_nudge_1")
    gap_ok = nudge1_at is None or now - nudge1_at >= cfg.hours(max(cfg.nudge2_h - cfg.nudge1_h, 1))
    if count == 1 and silent >= cfg.hours(cfg.nudge2_h) and gap_ok:
        return [Action("send", "lead_nudge_2", params=[first_name(lead)], key="lead_nudge_2",
                       reason="second nudge")]
    return []


def _requested_actions(lead, now, cfg):
    """Visit asked for but the team has not scheduled it yet."""
    if lead.last_inbound is None or "team_alert_requested" in lead.sent:
        return []
    if now - lead.last_inbound >= cfg.minutes(cfg.team_after_request_min):
        since = lead.last_inbound.astimezone(IST)
        return [Action("send", "team_alert", to="team", key="team_alert_requested",
                       params=[first_name(lead), lead.phone, "Visit request, confirm karna baaki hai",
                               show_stamp(since)],
                       reason="visit requested, team has not scheduled it")]
    return []


def _visit_actions(lead, now, cfg):
    vdt = visit_datetime(lead)
    if vdt is None:
        return []
    sent, out = lead.sent, []
    until = vdt - now
    name = first_name(lead)

    if "visit_confirmation" not in sent:
        if until > timedelta(0):
            out.append(Action("send", "visit_confirmation", key="visit_confirmation",
                              params=[name, show_date(vdt), show_time(vdt), lead.area or "aapke"],
                              reason="visit scheduled"))
        return out

    confirm_age = now - sent["visit_confirmation"]
    if ("visit_reminder_24h" not in sent
            and cfg.hours(cfg.reminder24_stop_h) < until <= cfg.hours(cfg.reminder24_h)
            and confirm_age >= cfg.hours(cfg.reminder24_min_gap_after_confirm_h)):
        out.append(Action("send", "visit_reminder_24h", key="visit_reminder_24h",
                          params=[name, show_date(vdt), show_time(vdt)], reason="24 hours before"))
    if "visit_reminder_1h" not in sent and timedelta(0) < until <= cfg.hours(cfg.reminder1_h):
        out.append(Action("send", "visit_reminder_1h", key="visit_reminder_1h",
                          params=[name, show_time(vdt)], reason="1 hour before"))

    after = now - vdt
    if after >= cfg.hours(cfg.team_status_after_h) and "team_alert_status" not in sent:
        out.append(Action("send", "team_alert", to="team", key="team_alert_status",
                          params=[name, lead.phone, "Visit ho gayi? Status update karein",
                                  show_stamp(vdt)],
                          reason="visit time passed, status not updated"))
    if (cfg.hours(cfg.noshow_after_h) <= after <= cfg.hours(cfg.noshow_until_h)
            and "noshow_rescue" not in sent and not in_quiet_hours(now, cfg)):
        out.append(Action("send", "noshow_rescue", key="noshow_rescue", params=[name],
                          reason="visit time passed, still not marked done"))
    return out


def find_clashes(leads, limit=3):
    """Slots (date, time) that more than `limit` students have asked for or booked."""
    slots = {}
    for l in leads:
        if (l.stage or "").lower() in ("visit_requested", "visit_scheduled") and l.visit_date and l.visit_time:
            slots.setdefault((str(l.visit_date)[:10], str(l.visit_time)[:5]), []).append(l)
    return [(d, t, len(v)) for (d, t), v in sorted(slots.items()) if len(v) > limit]


def record_send(lead, action, now):
    """Fields to write back to the contact after an action was really sent."""
    sent = dict(lead.sent)
    if action.key:
        sent[action.key] = now
    fields = {"last_follow_up_at": format_sent_log(sent)}
    if action.template in NUDGE_TEMPLATES:
        fields["follow_up_count"] = lead.follow_up_count + 1
    return fields
