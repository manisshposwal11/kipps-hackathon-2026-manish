"""Show the leads that need a person on the team (needs_human = true).

Read-only. Students who opted out or are lost are hidden (they must not be contacted). It uses the Kipps contact filter with the custom field id, which is
how the API wants custom fields ("custom_<id>"). Run it before a demo or in the
morning to see who the team should call or message.

    python3 scripts/needs_human_queue.py
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "kipps-hackathon-manish/1.0 (python-urllib)"
HIDDEN_STAGES = ("opted_out", "lost")


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def call(base, key, method, path, body=None):
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Api-Key " + key, "User-Agent": UA, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    env = load_env()
    base, key = env["KIPPS_BASE_URL"].rstrip("/"), env["KIPPS_API_KEY"]
    fields = call(base, key, "GET", "/api/v1/contacts/custom-fields/")
    field_id = next(f["id"] for f in fields if f["name"] == "needs_human")
    rule = {"field": f"custom_{field_id}", "operator": "equals", "value": "true"}
    res = call(base, key, "POST", "/api/v1/contacts/contacts/filter/", {"filters": [rule], "filter_logic": "AND"})
    shown, hidden = [], 0
    for c in res["contacts"]:
        if str((c.get("custom_fields") or {}).get("stage") or "").lower() in HIDDEN_STAGES:
            hidden += 1
        else:
            shown.append(c)
    note = f" ({hidden} hidden: opted out or lost)" if hidden else ""
    print(f"{len(shown)} lead(s) need a person{note}:")
    for c in shown:
        cf = c.get("custom_fields") or {}
        phone = c["phone_number"]
        print(f"- {c.get('first_name') or '-'} (...{phone[-4:]}) stage={cf.get('stage', '-')}"
              f" visit={cf.get('visit_date', '-')} {cf.get('visit_time', '')}".rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
