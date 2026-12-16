#!/usr/bin/env python3
"""Offline eval for the Ghar Sathi prompt.

It sends each case's messages to a Gemini model with the prompt from
docs/prompts/agent-prompt-v3.md and the same function names the Kipps agent
has. The functions are fakes: manage_contact writes into a dict, the calendar
check returns fixed slots. Nothing here touches Kipps or WhatsApp, so it costs
no Kipps credits. It needs your own Gemini key in .env as LLM_API_KEY.

Usage:
  python3 scripts/run_eval.py --validate          # check the cases file only
  python3 scripts/run_eval.py                      # run every case
  python3 scripts/run_eval.py --case visit_full_flow
  python3 scripts/run_eval.py --model gemini-2.5-flash-lite
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "docs" / "eval" / "cases.json"
PROMPT = ROOT / "docs" / "prompts" / "agent-prompt-v3.md"

FIELDS = ["student_name", "area", "budget_inr", "room_type", "move_in_date", "food_pref",
          "visit_date", "visit_time", "stage", "needs_human", "lost_reason"]
SLOTS = ["11:00", "15:00", "17:00"]
KNOWN_KEYS = {"saved", "not_saved", "stage_not_in", "tools_called", "tools_not_called",
              "reply_regex", "reply_not_regex", "last_reply_has_question"}

TOOLS = [
    {"name": "manage_contact",
     "description": "Save what the student tells you into their contact card.",
     "parameters": {"type": "object", "properties": {"fields": {"type": "array", "items": {
         "type": "object", "properties": {"field_name": {"type": "string", "enum": FIELDS},
                                          "field_value": {"type": "string"}},
         "required": ["field_name", "field_value"]}}}, "required": ["fields"]}},
    {"name": "check_availability_google_Calendar",
     "description": "Check which visit times are free on a date (YYYY-MM-DD).",
     "parameters": {"type": "object", "properties": {"date": {"type": "string"}}, "required": ["date"]}},
    {"name": "book_appointment_google_Calendar",
     "description": "Book a meeting once the user has picked an available time.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string"}, "time": {"type": "string"},
                    "name": {"type": "string"}, "email": {"type": "string"}, "phone": {"type": "string"}}}},
    {"name": "reschedule_appointment_google_Calendar",
     "description": "Move an existing booking to a new date and time.",
     "parameters": {"type": "object", "properties": {"date": {"type": "string"}, "time": {"type": "string"}}}},
]


# ---------- pure helpers (unit tested) ----------

def load_prompt(path=PROMPT):
    text = Path(path).read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1].strip() if "\n---\n" in text else text.strip()


def validate_cases(data):
    """Return a list of problems with the cases file. Empty list means fine."""
    problems, seen = [], set()
    for i, c in enumerate(data.get("cases", [])):
        cid = c.get("id", f"#{i}")
        if cid in seen:
            problems.append(f"{cid}: duplicate id")
        seen.add(cid)
        if not c.get("turns"):
            problems.append(f"{cid}: no turns")
        for h in c.get("history", []):
            if h.get("role") not in ("user", "model") or not h.get("text"):
                problems.append(f"{cid}: bad history entry")
        exp = c.get("expect")
        if exp is None:
            problems.append(f"{cid}: no expect")
            continue
        for k in exp:
            if k not in KNOWN_KEYS:
                problems.append(f"{cid}: unknown expect key {k}")
        for f in list(exp.get("saved", {})) + list(exp.get("not_saved", [])):
            if f not in FIELDS:
                problems.append(f"{cid}: unknown field {f}")
        for rx in (exp.get("reply_regex"), exp.get("reply_not_regex")):
            if rx:
                try:
                    re.compile(rx)
                except re.error as e:
                    problems.append(f"{cid}: bad regex {rx}: {e}")
    return problems


def norm(value):
    s = str(value).strip()
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    if re.fullmatch(r"\d+(\.0+)?", s):
        return int(float(s))
    return s


def apply_tool_call(contact, name, args, busy=()):
    """Fake the Kipps functions. Returns the function response."""
    if name == "manage_contact":
        for f in args.get("fields", []):
            fname, fval = f.get("field_name"), f.get("field_value")
            if fname in FIELDS and fval not in (None, ""):
                contact[fname] = norm(fval)
        return {"status": "success"}
    if name == "check_availability_google_Calendar":
        return {"date": args.get("date"), "available_slots": [s for s in SLOTS if s not in busy]}
    if name in ("book_appointment_google_Calendar", "reschedule_appointment_google_Calendar"):
        return {"status": "success"}
    return {"status": "unknown function"}


def _match(actual, want):
    if isinstance(want, dict):
        if "any_of" in want:
            return any(str(actual).strip().lower() == str(w).strip().lower() for w in want["any_of"])
        if "contains" in want:
            return want["contains"].lower() in str(actual).lower()
    if isinstance(want, bool):
        return actual is want or str(actual).lower() == str(want).lower()
    return str(actual).strip().lower() == str(want).strip().lower()


def global_checks(run, has_history=False):
    fails = []
    for i, t in enumerate(run["turns"]):
        reply = t["reply"].strip()
        if not reply:
            fails.append(f"turn {i + 1}: empty reply" + (" after a function call" if t["tool_calls"] else ""))
            continue
        if "\n\n" in reply:
            fails.append(f"turn {i + 1}: reply has a blank line (more than one message)")
        if len([l for l in reply.splitlines() if l.strip()]) > 3:
            fails.append(f"turn {i + 1}: reply is longer than 3 lines")
        if "ghar sathi" in reply.lower() and (i > 0 or has_history):
            fails.append(f"turn {i + 1}: introduces itself again")
    return fails


def evaluate(case, run):
    """Return a list of failures for one finished run."""
    exp, contact = case["expect"], run["contact"]
    fails = global_checks(run, bool(case.get("history")))
    for f, want in exp.get("saved", {}).items():
        if f not in contact:
            fails.append(f"{f} was not saved (wanted {want})")
        elif not _match(contact[f], want):
            fails.append(f"{f} saved as {contact[f]!r}, wanted {want}")
    for f in exp.get("not_saved", []):
        if f in contact:
            fails.append(f"{f} should not be saved but is {contact[f]!r}")
    if exp.get("stage_not_in") and contact.get("stage") in exp["stage_not_in"]:
        fails.append(f"stage is {contact['stage']!r}, which it must not be")
    called = {n for t in run["turns"] for n, _ in t["tool_calls"]}
    for n in exp.get("tools_called", []):
        if n not in called:
            fails.append(f"{n} was never called")
    for n in exp.get("tools_not_called", []):
        if n in called:
            fails.append(f"{n} must not be called")
    last = run["turns"][-1]["reply"] if run["turns"] else ""
    if exp.get("reply_regex") and not re.search(exp["reply_regex"], last):
        fails.append(f"last reply does not match /{exp['reply_regex']}/")
    if exp.get("reply_not_regex"):
        for t in run["turns"]:
            if re.search(exp["reply_not_regex"], t["reply"]):
                fails.append(f"a reply matches the forbidden /{exp['reply_not_regex']}/")
                break
    if exp.get("last_reply_has_question") and "?" not in last:
        fails.append("last reply has no question")
    return fails


# ---------- model call ----------

def call_gemini(model, key, system, contents, retries=4):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"system_instruction": {"parts": [{"text": system}]}, "contents": contents,
            "tools": [{"function_declarations": TOOLS}], "generationConfig": {"temperature": 0.3}}
    data = json.dumps(body).encode()
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 503) and attempt < retries - 1:
                time.sleep(2 ** attempt * 2)
                continue
            raise RuntimeError(f"Gemini HTTP {e.code}: {e.read().decode()[:200].replace(key, '<KEY>')}")
    raise RuntimeError("Gemini failed")


def run_case(case, model, key, system):
    contents = [{"role": h["role"], "parts": [{"text": h["text"]}]} for h in case.get("history", [])]
    contact, turns = {}, []
    for user_text in case["turns"]:
        contents.append({"role": "user", "parts": [{"text": user_text}]})
        calls, texts = [], []
        for _ in range(6):
            resp = call_gemini(model, key, system, contents)
            cand = (resp.get("candidates") or [{}])[0].get("content", {})
            parts = cand.get("parts", [])
            contents.append({"role": "model", "parts": parts})
            fcs = [p["functionCall"] for p in parts if "functionCall" in p]
            texts += [p["text"] for p in parts if p.get("text")]
            if not fcs:
                break
            responses = []
            for fc in fcs:
                args = fc.get("args", {})
                calls.append((fc["name"], args))
                responses.append({"functionResponse": {"name": fc["name"], "response": apply_tool_call(
                    contact, fc["name"], args, case.get("busy", ()))}})
            contents.append({"role": "user", "parts": responses})
        turns.append({"user": user_text, "tool_calls": calls, "reply": "\n".join(texts).strip()})
    return {"turns": turns, "contact": contact}


def load_env():
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--case")
    ap.add_argument("--model", default=os.environ.get("EVAL_MODEL", "gemini-2.5-flash-lite"))
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    data = json.loads(CASES.read_text(encoding="utf-8"))
    problems = validate_cases(data)
    if problems:
        print("Cases file problems:\n  " + "\n  ".join(problems))
        return 2
    print(f"{len(data['cases'])} cases, file is valid")
    if a.validate:
        return 0

    key = load_env().get("LLM_API_KEY") or os.environ.get("LLM_API_KEY", "")
    if not key:
        print("LLM_API_KEY is empty in .env. Add your own Gemini key there, then run again.")
        return 3
    system = load_prompt()
    cases = [c for c in data["cases"] if not a.case or c["id"] == a.case]
    failed = 0
    for c in cases:
        try:
            run = run_case(c, a.model, key, system)
            fails = evaluate(c, run)
        except Exception as e:  # network or API error
            run, fails = None, [f"error: {e}"]
        print(("PASS " if not fails else "FAIL ") + f"{c['id']:<24} [{c['area']}]")
        for f in fails:
            print("     - " + f)
        if a.verbose and run:
            for t in run["turns"]:
                print(f"     > {t['user']}\n       calls: {[n for n, _ in t['tool_calls']]}\n       reply: {t['reply']!r}")
        failed += bool(fails)
    print(f"\n{len(cases) - failed}/{len(cases)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
