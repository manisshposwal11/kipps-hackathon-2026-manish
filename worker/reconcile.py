"""Safety net for the WhatsApp agent. No LLM, no network, only plain functions.

The agent runs on a small model that sometimes says "done" without calling
manage_contact. This module reads the saved contact and the last messages and
works out what should have been saved, so the Contacts data stays right even
when the agent forgets.

Two repairs:
  1. Visit recovery. The agent asks "confirm your visit request for <date> at
     <time>?" and the student says yes, but nothing was saved. We save
     visit_date, visit_time, stage visit_requested and needs_human true.
  2. Stage repair. With all six facts saved the stage must be qualified
     (never new or qualifying).

It never touches a contact that is already past visit_requested, opted out or
lost, and running it twice gives the same result (idempotent).
"""
import re
from datetime import date, datetime

SLOTS = ("11:00", "15:00", "17:00")
SIX_FACTS = ("student_name", "area", "budget_inr", "room_type", "food_pref", "move_in_date")
# the visit repair leaves these alone: the team or the student already decided
SKIP_VISIT_STAGES = {"visit_scheduled", "visit_done", "booked", "opted_out", "lost"}
RECONCILE_STAGES = {"", "new", "qualifying", "qualified", "visit_requested"}

MONTHS = {m: i + 1 for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"])}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9

YES_WORDS = {"yes", "yep", "yeah", "y", "haan", "han", "haa", "ha", "hanji", "ji", "ok", "okay", "confirm",
             "karo", "kardo", "kar", "sure", "pakka", "done", "bilkul", "theek", "thik",
             "हाँ", "हां", "जी", "ठीक", "कर", "करो", "कन्फर्म"}
NO_WORDS = {"no", "nahi", "nahin", "nhi", "not", "mat", "cancel", "baad", "later", "change", "wait", "ruk",
            "but", "par", "lekin", "magar", "other", "another", "different", "नहीं", "मत", "पर", "लेकिन"}


def norm_words(text):
    # keep Devanagari vowel signs / chandrabindu (they are combining marks, not \w)
    return re.sub(r"[^\w\s:\u0900-\u097F]", " ", text.lower()).split()


WEAK_YES = {"kar", "karo", "कर", "करो"}      # only a yes in a very short reply ("kar do"), not "price kam kar do"
QUESTION_WORDS = {"kya", "kab", "kaise", "kaisa", "kyu", "kyun", "kitna", "kitne", "kahan", "kaun", "kam",
                  "price", "rent", "sakte", "sakta", "sakti", "rahe", "raha", "what", "when", "how", "why",
                  "which", "can", "could", "क्या", "कब", "कैसे", "कितना", "कम"}


def is_clear_yes(text):
    """A short, plain yes. A reply with a number, a "but", a no or a question is not clear."""
    words = norm_words(text or "")
    if not words or len(words) > 6 or re.search(r"\d", text) or "?" in text:
        return False
    if any(w in NO_WORDS or w in QUESTION_WORDS for w in words):
        return False
    strong = [w for w in words if w in YES_WORDS and w not in WEAK_YES]
    if strong:
        return True
    return len(words) <= 2 and any(w in WEAK_YES for w in words)


def _time_of(text):
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text, re.I)
    if m:
        h = int(m.group(1))
        if m.group(3):
            h = h % 12 + (12 if m.group(3).lower() == "pm" else 0)
        t = f"{h:02d}:{m.group(2)}"
    else:
        m = re.search(r"\b(\d{1,2})\s*(am|pm)\b", text, re.I)
        if m:
            h = int(m.group(1)) % 12 + (12 if m.group(2).lower() == "pm" else 0)
            t = f"{h:02d}:00"
        else:
            m = re.search(r"\b(\d{1,2})\s*baje\b", text, re.I)
            if not m:
                return None
            h = int(m.group(1))
            t = f"{h + 12 if h < 9 else h:02d}:00"
    return t if t in SLOTS else None


def _date_of(text, today):
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\b", text.lower()):
            if m.group(2) in MONTHS:
                d = date(today.year, MONTHS[m.group(2)], int(m.group(1)))
                if (today - d).days > 1:        # a past date means next year
                    d = date(today.year + 1, d.month, d.day)
                return d.isoformat()
    except ValueError:
        return None
    return None


def parse_confirm_question(text, today):
    """(visit_date, visit_time) if this is the agent's 'confirm your visit request' question, else None."""
    if not text or "?" not in text or not re.search(r"confirm|कन्फर्म", text, re.I):
        return None
    d, t = _date_of(text, today), _time_of(text)
    return (d, t) if d and t else None


def pending_visit(messages, today):
    """messages: [(datetime, role, text)] oldest first.
    Returns (visit_date, visit_time) when the newest confirm question was answered with a clear yes."""
    idx = None
    for i, (_, role, text) in enumerate(messages):
        if role == "assistant" and parse_confirm_question(text, today):
            idx = i
    if idx is None:
        return None
    for _, role, text in messages[idx + 1:]:
        if role == "user":                          # only the first answer after the question counts
            return parse_confirm_question(messages[idx][2], today) if is_clear_yes(text) else None
    return None


def fix_visit(fields, messages, today):
    stage = str(fields.get("stage") or "").lower()
    if stage in SKIP_VISIT_STAGES:
        return {}
    found = pending_visit(messages, today)
    if not found:
        return {}
    want = {"visit_date": found[0], "visit_time": found[1], "stage": "visit_requested", "needs_human": "true"}
    return {k: v for k, v in want.items() if str(fields.get(k) or "").lower() != v}


def fix_stage(fields):
    stage = str(fields.get("stage") or "").lower()
    if stage in ("", "new", "qualifying") and all(fields.get(k) for k in SIX_FACTS):
        return {"stage": "qualified"}
    if stage in ("", "new") and any(fields.get(k) for k in SIX_FACTS):
        return {"stage": "qualifying"}
    return {}


def warnings(fields):
    stage = str(fields.get("stage") or "").lower()
    notes = []
    if fields.get("visit_date") and not fields.get("visit_time") and stage in RECONCILE_STAGES - {"visit_requested"}:
        notes.append("visit_date is saved without visit_time and before any confirmed visit (agent saved it too early)")
    return notes


def reconcile(fields, messages, today):
    """Return [(fields_to_save, reason)] for one contact. Empty list means nothing to fix."""
    stage = str(fields.get("stage") or "").lower()
    if stage not in RECONCILE_STAGES:
        return []
    out = []
    visit = fix_visit(fields, messages, today)
    if visit:
        out.append((visit, "student said yes to the visit confirmation but it was not saved"))
        fields = {**fields, **visit}
    stage_fix = fix_stage(fields)
    if stage_fix:
        out.append((stage_fix, "all six facts are saved, so the stage cannot be below qualified"
                    if stage_fix["stage"] == "qualified" else "facts are saved but stage is still new"))
    return out
