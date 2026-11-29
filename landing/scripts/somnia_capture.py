"""Capture the running Somnia dashboard (signed in as the local stub user), both themes.
python3 -I somnia_capture.py OUTDIR WIDTH HEIGHT [route ...]"""
import base64, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "..", "public", "fonts")
from playwright.sync_api import sync_playwright

OUT, W, H = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
ROUTES = sys.argv[4:] or ["/memories", "/sessions", "/dreaming", "/project", "/conflicts", "/devices", "/usage"]
BASE = "http://127.0.0.1:3000"
cookie = subprocess.check_output([sys.executable, os.path.join(HERE, "somnia_session_cookie.py")]).decode().strip()
name, value = cookie.split("=", 1)

def face(family, path):
    b = base64.b64encode(open(path, "rb").read()).decode()
    return f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{b}) format("woff2");font-weight:100 900}}'

FONTS = face("GeistLocal", os.path.join(FONT_DIR, "geist-latin-wght-normal.woff2")) + \
        face("GeistMonoLocal", os.path.join(FONT_DIR, "geist-mono-latin-wght-normal.woff2"))
CSS = FONTS + """
html, html * { --font-geist-sans: "GeistLocal", ui-sans-serif, sans-serif !important;
               --font-geist-mono: "GeistMonoLocal", ui-monospace, monospace !important; }
*{caret-color:transparent!important} ::-webkit-scrollbar{display:none}
nextjs-portal, [data-nextjs-toast], [data-next-badge-root]{display:none!important}"""

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path="/usr/bin/google-chrome")
    for theme in ("light", "dark"):
        c = b.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme=theme)
        c.add_cookies([{"name": name, "value": value, "domain": "127.0.0.1", "path": "/"}])
        c.add_init_script(f"try{{localStorage.setItem('theme','{theme}')}}catch(e){{}}")
        p = c.new_page()
        for r in ROUTES:
            p.goto(BASE + r, wait_until="networkidle")
            p.add_style_tag(content=CSS)
            p.wait_for_timeout(900)
            p.mouse.move(0, 0)
            slug = r.strip("/").replace("/", "-") or "home"
            p.screenshot(path=f"{OUT}/{slug}-{theme}-{W}.png")
        c.close()
    b.close()
print("ok")
