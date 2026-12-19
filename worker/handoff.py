"""What the team sets when it confirms a visit. Pure function: no network.

A student asks for a visit, the agent saves visit_date, visit_time, stage
visit_requested and needs_human true, and the worker alerts the team. When the
team has really confirmed the visit with the student, this plan moves the
contact to visit_scheduled and clears needs_human. The worker then sends the
visit_confirmation template and the 24 h and 1 h reminders by itself.

plan_resolve() is for the other kind of handoff (a complaint or a student who asked
for a person): when the team has dealt with it, it clears needs_human and the alert log,
so the next handoff alerts the team again.
"""
from datetime import datetime

from .rules import HANDOFF_KEYS, format_sent_log, parse_sent_log

SLOTS = ("11:00", "15:00", "17:00")
STOP_STAGES = ("opted_out", "lost", "visit_done", "booked")


def plan_confirm(cf, today, date=None, time=None):
    """Return (fields_to_write, problems). Nothing is written when there are problems."""
    d = str(date or cf.get("visit_date") or "")[:10]
    t = str(time or cf.get("visit_time") or "")[:5]
    problems = []
    day = None
    try:
        day = datetime.strptime(d, "%Y-%m-%d").date()
    except ValueError:
        problems.append("visit_date is missing or not YYYY-MM-DD")
    if t not in SLOTS:
        problems.append("visit_time must be 11:00, 15:00 or 17:00")
    if day is not None:
        if day < today:
            problems.append("the visit date is in the past")
        if day.weekday() == 6:
            problems.append("visits are never on a Sunday")
    stage = str(cf.get("stage") or "").lower()
    if stage in STOP_STAGES:
        problems.append(f"the stage is {stage}, so the visit is not confirmed")
    if problems:
        return {}, problems
    return {"visit_date": d, "visit_time": t, "stage": "visit_scheduled", "needs_human": "false"}, []


def plan_resolve(cf):
    """Return (fields_to_write, problems) for a handoff the team has finished."""
    log = parse_sent_log(cf.get("last_follow_up_at"))
    has_alert = any(k in log for k in HANDOFF_KEYS)
    flagged = str(cf.get("needs_human") or "").strip().lower() in ("true", "1", "yes")
    if not flagged and not has_alert:
        return {}, ["nothing to resolve: needs_human is not set and no handoff alert is logged"]
    kept = {k: v for k, v in log.items() if k not in HANDOFF_KEYS}
    return {"needs_human": "false", "last_follow_up_at": format_sent_log(kept)}, []
