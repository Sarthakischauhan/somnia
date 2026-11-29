"""Snapshot the running Somnia dashboard (basePath /app) into a static site.
Each page is the real server-rendered HTML with its RSC payload, so it hydrates and runs client-side.
python3 -I somnia_snapshot.py OUTDIR"""
import os, re, shutil, subprocess, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

OUT = sys.argv[1]
BASE = "http://127.0.0.1:3001"
# the dashboard checkout that was built with basePath "/app" and is running under `next start`
DASH = os.environ.get("SOMNIA_DASHBOARD_DIR", os.path.join(HERE, "..", "..", "dashboard"))
cookie = subprocess.check_output([sys.executable, os.path.join(HERE, "somnia_session_cookie.py")]).decode().strip()

def get(path):
    req = urllib.request.Request(BASE + path, headers={"Cookie": cookie})
    with urllib.request.urlopen(req) as r:
        return r.read().decode()

def save(path_out, html):
    d = os.path.join(OUT, path_out.strip("/"))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "index.html"), "w").write(html)

pages = {
    "app/sessions": "/app/sessions",
    "app/memories": "/app/memories",
    "app/memories/all": "/app/memories?include_superseded=true&include_archived=true",
    "app/conflicts": "/app/conflicts",
    "app/conflicts/resolved": "/app/conflicts?status=resolved",
    "app/dreaming": "/app/dreaming",
    "app/usage": "/app/usage",
    "app/devices": "/app/devices",
    "app/project": "/app/project",
}
for out, src in pages.items():
    save(out, get(src))

# project page per repo, and every memory's detail page
proj = get("/app/project")
for repo in sorted(set(re.findall(r'repo=(acme(?:/|%2F)[a-z]+)', proj))):
    r = repo.replace("%2F", "/")
    save(f"app/project/{r.replace('/', '-')}", get(f"/app/project?repo={repo}"))
ids = set()
for f in ("app/memories", "app/memories/all", "app/conflicts", "app/conflicts/resolved"):
    ids |= set(re.findall(r'/app/memories/([0-9a-f-]{36})', open(os.path.join(OUT, f, "index.html")).read()))
for i in sorted(ids):
    save(f"app/memories/{i}", get(f"/app/memories/{i}"))

# the dashboard's root goes straight to session handoffs
os.makedirs(os.path.join(OUT, "app"), exist_ok=True)
open(os.path.join(OUT, "app", "index.html"), "w").write(get("/app/sessions"))

# static assets
shutil.copytree(os.path.join(DASH, ".next/static"), os.path.join(OUT, "app/_next/static"), dirs_exist_ok=True)
for f in [x for x in os.listdir(os.path.join(DASH, "public")) if os.path.isfile(os.path.join(DASH, "public", x))]:
    shutil.copy(os.path.join(DASH, "public", f), os.path.join(OUT, "app", f))
print(len(pages), "pages +", len(ids), "memory pages")
