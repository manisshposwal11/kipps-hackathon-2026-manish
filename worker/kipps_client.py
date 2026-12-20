"""Thin Kipps API client for the worker. Standard library only.

Reads (contacts, conversations) are safe. send_template() and update_contact()
change things: the run script only calls them when you pass --send.

Checked against the real API on 17 Dec 2026:
- send_template: the working call is POST /integrations/whatsapp-agent/send-template/
  with the agent's own WhatsApp number (whatsapp_number) and `parameters` as a
  dict keyed by component, {"body": ["value for {{1}}", ...]}. A plain list of
  values (what this client sent before) gives HTTP 500.
- Kipps answers "sent" even when Meta refuses the message later. The real result
  shows up in the chat as delivery_status "delivery_failed" with an error code
  (131042 = the WhatsApp Business account has no billing currency/payment set up).
  Read it with failed_sends(). Kipps still charges credits for such messages.
- update_contact: PATCH merges custom_fields; the full merged dict is still sent.
"""
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .delivery import parse_error

UA = "kipps-hackathon-manish/1.0 (python-urllib; follow-up worker)"


class KippsError(RuntimeError):
    pass


class KippsClient:
    def __init__(self, base_url, api_key, agent_uuid="", retries=3, agent_number=""):
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.agent_uuid = agent_uuid
        self.retries = retries
        self.agent_number = "".join(ch for ch in str(agent_number or "") if ch.isdigit())

    def _request(self, method, path, body=None, retries=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Api-Key {self.key}", "Accept": "application/json", "User-Agent": UA}
        if data is not None:
            headers["Content-Type"] = "application/json"
        last = None
        for attempt in range(self.retries if retries is None else retries):
            req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    raw = r.read().decode()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                text = e.read().decode().replace(self.key, "<KEY>")[:300]
                last = KippsError(f"{method} {path} -> HTTP {e.code}: {text}")
                if e.code < 500 and e.code != 429:
                    raise last
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:   # incl. connection reset, bad JSON
                last = KippsError(f"{method} {path} -> {e}")
            time.sleep(2 ** attempt)
        raise last

    # ----- reads -----
    def list_contacts(self):
        out, path = [], "/api/v1/contacts/contacts/"
        while path:
            page = self._request("GET", path)
            if isinstance(page, list):
                return page
            out += page.get("results", [])
            nxt = page.get("next")
            path = nxt.replace(self.base, "") if nxt else None
        return out

    def get_contact(self, contact_id):
        """The single contact as it is now (used to merge, so a write never overwrites newer fields)."""
        return self._request("GET", f"/api/v1/contacts/contacts/{contact_id}/")

    def last_messages(self, phone):
        """Return (last_inbound_datetime_utc, role_of_last_message) from the newest conversation data."""
        data = self._request("GET", f"/integrations/whatsapp-conversation-by-number/?phone_number={phone}")
        msgs = []
        for conv in data.get("results", []):
            if str(conv.get("phone_number")) != str(phone):
                continue    # the endpoint can also return neighbouring numbers
            msgs += conv.get("messages", [])
        stamped = []
        for m in msgs:
            try:
                dt = datetime.fromisoformat(m["created_at"])
            except (KeyError, ValueError):
                continue
            stamped.append((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc), m.get("role")))
        if not stamped:
            return None, None
        stamped.sort(key=lambda x: x[0])
        inbound = [t for t, r in stamped if r == "user"]
        return (inbound[-1] if inbound else None), stamped[-1][1]

    def conversation(self, phone):
        """[(datetime_utc, role, text)] for this number, oldest first. Only the latest ~10 messages exist."""
        data = self._request("GET", f"/integrations/whatsapp-conversation-by-number/?phone_number={phone}")
        out, seen = [], set()
        for conv in data.get("results", []):
            if str(conv.get("phone_number")) != str(phone):
                continue
            for m in conv.get("messages", []):
                try:
                    dt = datetime.fromisoformat(m["created_at"])
                except (KeyError, ValueError):
                    continue
                item = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc), m.get("role"), str(m.get("content") or ""))
                if item not in seen:
                    seen.add(item)
                    out.append(item)
        return sorted(out, key=lambda x: x[0])

    def failed_sends(self, phone):
        """[(datetime_utc, error_code, error_title)] for messages Meta refused, oldest first.

        Only the latest ~10 messages of the chat are available.
        """
        data = self._request("GET", f"/integrations/whatsapp-conversation-by-number/?phone_number={phone}")
        out = []
        for conv in data.get("results", []):
            if str(conv.get("phone_number")) != str(phone):
                continue
            for m in conv.get("messages", []):
                if m.get("delivery_status") != "delivery_failed":
                    continue
                try:
                    dt = datetime.fromisoformat(m["created_at"])
                except (KeyError, ValueError):
                    continue
                code, title = parse_error(m.get("error_message"))
                out.append((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc), code, title))
        return sorted(out, key=lambda x: x[0])

    # ----- writes (only used with --send) -----
    def send_template(self, template_name, to, parameters):
        if not self.agent_number:
            raise KippsError("AGENT_WHATSAPP (the agent's own WhatsApp number, digits) is not set in .env")
        body = {"template_name": template_name, "to": to, "whatsapp_number": self.agent_number,
                "parameters": {"body": [str(p) for p in parameters]}}
        if self.agent_uuid:
            body["agent_uuid"] = self.agent_uuid
        # one try only: a timeout may still have sent it, and a retry would message the student twice
        return self._request("POST", "/integrations/whatsapp-agent/send-template/", body, retries=1)

    def update_contact(self, contact_id, custom_fields):
        return self._request("PATCH", f"/api/v1/contacts/contacts/{contact_id}/", {"custom_fields": custom_fields})
