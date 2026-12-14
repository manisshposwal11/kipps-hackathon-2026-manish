"""Read-only GET probe using Api-Key auth. Never prints the key."""
import json, urllib.request, urllib.error, time
env = dict(l.strip().split("=", 1) for l in open(".env") if "=" in l and not l.startswith("#"))
base, key = env["KIPPS_BASE_URL"], env["KIPPS_API_KEY"]
H = {"Authorization": f"Api-Key {key}", "Accept": "application/json", "User-Agent": "kipps-hackathon-manish/1.0 (python-urllib; read-only probe)"}
paths = ["/api/v1/contacts/contacts/", "/api/v1/contacts/custom-fields/", "/api/v1/contacts/tags/",
         "/api/v1/contacts/fields-names/", "/api/v1/contacts/contacts/assignees/",
         "/campaign/campaigns/", "/campaign/leads/", "/campaign/workflow-templates/",
         "/campaign/lead-qualification-templates/", "/integrations/whatsapp-user/",
         "/kipps/chatbot/", "/tenant/organizations/", "/tenant/user-profile/"]
for p in paths:
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(base + p, headers=H), timeout=40) as r:
            s, b = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        s, b = e.code, e.read().decode()
    except Exception as e:
        s, b = "ERR", str(e)
    b = b.replace(key, "<KEY>").replace("\n", " ")
    print(f"{s} {time.time()-t:.1f}s {p} :: {b[:260]}")
