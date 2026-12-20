"""What to do when Meta refuses a template that Kipps said it sent. Pure functions: no network.

Kipps answers "sent" at once and the real result arrives later in the chat as
delivery_status "delivery_failed" with an error code. Two things follow:

- A send that failed must not stay in the contact's send log, or the worker would
  believe the student was nudged (or the team alerted) when nobody was.
- Some errors mean no template can go out at all (for example 131042: the WhatsApp
  Business account has no billing currency or payment method). Kipps still charges
  credits for every failed template, so the worker stops sending until it is fixed.
"""
import json
from datetime import timedelta

# 131042 billing not set up; 132001/132012/132015/132016 template missing, mismatched, paused or disabled
BLOCKING_CODES = {131042, 132001, 132012, 132015, 132016}


def parse_error(raw):
    """(code, title) from Kipps' error_message (a JSON list of Meta errors, as text)."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        first = data[0] if isinstance(data, list) else data
        return int(first.get("code")), str(first.get("title") or first.get("message") or "")
    except (TypeError, ValueError, AttributeError, IndexError, KeyError):
        return None, str(raw or "")[:80]


def failed_keys(sent, failures, before=timedelta(minutes=1), after=timedelta(minutes=15)):
    """Keys of the send log that match a failed message (the failure follows the send by seconds).

    sent: {key: aware datetime}; failures: [(aware datetime, code, title)].
    Each failure explains at most one send.
    """
    left = list(failures)
    out = []
    for key, at in sorted(sent.items(), key=lambda kv: kv[1]):
        for f in left:
            if at - before <= f[0] <= at + after:
                out.append(key)
                left.remove(f)
                break
    return out


def blocking(failures, since):
    """(code, title) of the newest failure since `since` that stops all templates, else None."""
    hits = [f for f in failures if f[0] >= since and f[1] in BLOCKING_CODES]
    if not hits:
        return None
    last = max(hits, key=lambda f: f[0])
    return last[1], last[2]
