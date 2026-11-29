"""Record short flows in the working Somnia demo as videos (then GIFs).
python3 -I somnia_record.py OUTDIR"""
import os, shutil, sys
from playwright.sync_api import sync_playwright

OUT = [a for a in sys.argv[1:] if not a.startswith("--")][0]; os.makedirs(OUT, exist_ok=True)
U = "http://127.0.0.1:8093"
W, H = 1280, 720
CURSOR = """
(() => {
  const c = document.createElement('div');
  c.style.cssText = 'position:fixed;left:0;top:0;width:18px;height:18px;z-index:2147483647;pointer-events:none;transition:transform .05s linear;transform:translate(-100px,-100px)';
  c.innerHTML = '<svg viewBox="0 0 18 18" width="18" height="18"><path d="M2 1.5 15 9.2l-6.1 1.3L5.6 16z" fill="#fff" stroke="#000" stroke-width="1.2" stroke-linejoin="round"/></svg>';
  const add = () => document.body && !c.isConnected && document.body.appendChild(c);
  document.addEventListener('mousemove', e => { add(); c.style.transform = `translate(${e.clientX - 2}px, ${e.clientY - 1}px)`; }, true);
  document.addEventListener('mousedown', () => { c.firstChild.style.transform = 'scale(.85)'; }, true);
  document.addEventListener('mouseup', () => { c.firstChild.style.transform = ''; }, true);
  try { localStorage.setItem('theme', 'dark'); } catch (e) {}
})();
"""

def glide(p, loc, steps=22):
    box = loc.bounding_box()
    p.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)

def flow(b, name, start, act):
    tmp = os.path.join(OUT, "_" + name); shutil.rmtree(tmp, ignore_errors=True)
    ctx = b.new_context(viewport={"width": W, "height": H}, color_scheme="dark", record_video_dir=tmp, record_video_size={"width": W, "height": H})
    ctx.add_init_script(CURSOR)
    p = ctx.new_page()
    p.goto(U + start, wait_until="networkidle"); p.wait_for_timeout(500)
    p.mouse.move(W * .55, H * .55); p.wait_for_timeout(400)
    act(p)
    p.wait_for_timeout(1200)
    vid = p.video.path(); ctx.close()
    shutil.move(vid, os.path.join(OUT, name + ".webm")); shutil.rmtree(tmp, ignore_errors=True)

def handoff(p):
    glide(p, p.get_by_text("Add exponential backoff to outbound webhooks").first); p.wait_for_timeout(700)
    btn = p.get_by_role("button", name="Copy resume prompt").first
    glide(p, btn); p.wait_for_timeout(300); btn.click(); p.wait_for_timeout(1400)
    glide(p, p.get_by_text("Switch the test runner").first); p.wait_for_timeout(900)

def search(p):
    box = p.locator("#memory-search"); glide(p, box); box.click(); p.wait_for_timeout(300)
    box.press_sequentially("cache", delay=140); p.wait_for_timeout(1300)
    box.fill(""); p.wait_for_timeout(700)
    trig = p.locator("main [data-slot=select-trigger]").nth(2); glide(p, trig); trig.click(); p.wait_for_timeout(500)
    opt = p.get_by_role("option", name="gotcha"); glide(p, opt, 10); opt.click(); p.wait_for_timeout(1500)

def conflict(p):
    glide(p, p.get_by_text("the response cache is not shared across workers").first); p.wait_for_timeout(900)
    btn = p.get_by_role("button", name="Keep new").first
    glide(p, btn); p.wait_for_timeout(300); btn.click(); p.wait_for_timeout(1800)

def dream(p):
    glide(p, p.locator("tbody tr").nth(4)); p.wait_for_timeout(800)
    btn = p.get_by_role("button", name="Run dream now")
    if not btn.count(): btn = p.locator("main form button").first
    glide(p, btn); p.wait_for_timeout(300); btn.click(); p.wait_for_timeout(1800)

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path="/usr/bin/google-chrome")
    import sys as _s
    if "--all" in _s.argv:
        flow(b, "handoff", "/app/sessions/", handoff)
        flow(b, "search", "/app/memories/", search)
    flow(b, "conflict", "/app/conflicts/", conflict)
    flow(b, "dream", "/app/dreaming/", dream)
    b.close()
print(sorted(os.listdir(OUT)))
