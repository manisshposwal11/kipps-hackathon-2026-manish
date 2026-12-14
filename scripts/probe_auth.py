"""Read-only probe: find which Authorization format Kipps accepts. Never prints the key."""
import os, json, urllib.request, urllib.error
env = dict(l.strip().split("=", 1) for l in open(".env") if "=" in l and not l.startswith("#"))
base, key = env["KIPPS_BASE_URL"], env["KIPPS_API_KEY"]
def call(path, auth):
    req = urllib.request.Request(base + path, headers={"Authorization": auth, "Accept": "application/json", "User-Agent": "kipps-hackathon-manish/1.0 (python-urllib; read-only probe)"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read().decode()[:300]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
    except Exception as e:
        return "ERR", str(e)[:200]
mask = lambda s: s.replace(key, "<KEY>")
for label, auth in [("raw", key), ("Api-Key", f"Api-Key {key}"), ("Bearer", f"Bearer {key}"), ("Token", f"Token {key}")]:
    s, b = call("/api/v1/contacts/tags/", auth)
    print(label, s, mask(b).replace("\n", " "))
