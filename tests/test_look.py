#!/usr/bin/env python3
"""
Tests for opening the pages the agent makes. Each reply is scripted, the
browser is real. Skipped if there is no Chrome or Chromium (or set QWEN_BROWSER).

    .venv/bin/python tests/test_look.py
"""
import importlib.util
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="qwen-look-test-"))
WS = TMP / "ws"
WS.mkdir()
os.environ.update(QWEN_WORKSPACE=str(WS), QWEN_BACKUP_DIR=str(TMP / "backups"),
                  QWEN_TOKEN="testtoken", QWEN_FOLDERS_FILE=str(TMP / "folders.json"),
                  QWEN_BACKEND_FILE=str(TMP / "backend"), QWEN_BASE_URL="http://127.0.0.1:1/v1")
spec = importlib.util.spec_from_file_location("srv", ROOT / "server.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import look
from fastapi.testclient import TestClient

if not look.find_browser():
    print("SKIP  no Chrome or Chromium on this computer")
    sys.exit(bool(os.environ.get("NEED_BROWSER")))
client = TestClient(m.app)
FAILED = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def project(files):
    for p in WS.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    for name, text in files.items():
        (WS / name).parent.mkdir(parents=True, exist_ok=True)
        (WS / name).write_text(text)


def say(text):
    return {"role": "assistant", "content": text}


def use(tool, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{time.time_ns()}", "type": "function",
         "function": {"name": tool, "arguments": json.dumps(args)}}]}


def reply(*script):
    sent, left = [], list(script)

    def fake(messages, thinking=None):
        sent.append(json.loads(json.dumps(m.with_pictures(messages))))
        yield ("final", json.loads(json.dumps(left.pop(0) if left else say("(script over)"))))
    m.stream_completion = fake
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "make a page"}]},
                    headers={"x-token": m.TOKEN})
    return [json.loads(l) for l in r.text.strip().splitlines()], sent


def tools(events):
    return [e["tool"] for e in events if e["type"] == "tool"]


def verdict(events):
    return [(e["ok"], e["note"]) for e in events if e["type"] == "check"]


GOOD = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Count</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{font:18px sans-serif;margin:16px;color:#222}button,input{font:inherit;min-height:44px}</style></head><body>
<h1>Counter</h1><p id="n">0</p><label>Step <input id="by" type="number" value="1"></label>
<button onclick="n.textContent=+n.textContent+ +by.value">Add</button>
<button onclick="n.textContent='zero'">Reset</button></body></html>"""
BAD = GOOD.replace("n.textContent='zero'", "nope()").replace("<h1>", '<div style="width:900px">wide</div><h1 style="color:#eee">')
m._SEES[m.current_backend()] = True

# ------------------------------------------------ sent back to fix the page
project({})
ev, sent = reply(use("write_file", path="index.html", content=BAD), say("Done!"),
                 use("write_file", path="index.html", content=GOOD), say("Fixed the page."), say("All good."))
check("a page is looked at without being asked", tools(ev) == ["write_file", "check_page", "write_file", "check_page"], tools(ev))
told = next(e["result"] for e in ev if e.get("tool") == "check_page" and e["type"] == "tool")
for what, words in (("a button that breaks", 'clicking "Reset" gives a script error'), ("sideways scrolling", "scrolls sideways"),
                    ("pale text", "hard to read")):
    check(f"it finds {what}", words in told, told)
pics = [x for x in sent[2] if isinstance(x["content"], list)]
check("the model is shown two pictures", len(pics) == 1 and sum(p["type"] == "image_url" for p in pics[0]["content"]) == 2)
check("only the newest pictures are sent", len([x for x in sent[4] if isinstance(x["content"], list)]) == 1)
check("the page gets them too", [p["size"] for e in ev for p in e.get("pictures", [])] == ["computer", "phone"] * 2)
check("they are not kept in the chat", "image_url" not in json.dumps(ev[-1]["messages"]))
check("the person is told it was looked at", verdict(ev) and verdict(ev)[-1][0] is True, verdict(ev))

m._SEES[m.current_backend()] = False
project({})
ev, sent = reply(use("write_file", path="index.html", content=BAD), say("Done!"), say("Still done!"), say("x"))
check("a model that can't see pictures gets the words only", "image_url" not in json.dumps(sent) and "scrolls sideways" in json.dumps(sent))
check("one that gives up is let go, and the person is told", len(sent) == 4 and verdict(ev)[-1][0] is False, (len(sent), verdict(ev)))
m._SEES[m.current_backend()] = True

# ------------------------------------------------ the right page, or none
project({"index.html": GOOD.replace("<style>", '<link rel="stylesheet" href="css/a.css"><style>'), "css/a.css": "p{color:#111}"})
ev, _ = reply(use("write_file", path="css/b.css", content="p{}"), say("ok"))
check("a style no page uses opens nothing", tools(ev) == ["write_file"], tools(ev))
ev, _ = reply(use("edit_file", path="css/a.css", old_text="#111", new_text="#222"), say("ok"), say("ok"))
check("a style is looked at on the page that uses it", "Opened index.html" in str(ev), tools(ev))
project({"app.js": "console.log(1)\n"})
ev, _ = reply(use("edit_file", path="app.js", old_text="1", new_text="2"), use("run_bash", command="true"), say("ok"))
check("a script with no page opens nothing", "check_page" not in tools(ev), tools(ev))

APP = """import http.server
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
        self.wfile.write(open("templates/a.html").read().replace("{{ name }}", "Ann").encode())
    def do_POST(self):
        open("sent.txt", "w").write("x"); self.send_response(200); self.end_headers()
http.server.HTTPServer(("127.0.0.1", 18765), H).serve_forever()
"""
T = GOOD.replace("Counter", "{{ name }}").replace("n.textContent='zero'", "fetch('/x',{method:'POST'})")
project({"app.py": APP, "templates/a.html": T})
ev, _ = reply(use("edit_file", path="templates/a.html", old_text="Step", new_text="Steps"), say("ok"),
              use("check_page", page="http://localhost:18765/", start="python3 app.py"), say("ok"))
results = [e["result"] for e in ev if e["type"] == "tool"]
check("a page made by a program asks to be started", "made by a program" in results[1], results[1])
check("and is then opened", "Opened http://localhost:18765/" in results[2], results[2])
check("trying the buttons sends nothing", not (WS / "sent.txt").exists())
check("the program is stopped afterwards", not look.wait_for("http://127.0.0.1:18765/", 0.5, lambda: True))
check("websites are refused", m.tool_check_page("https://example.com/").startswith("(refused"))
check("a broken start command says why", "No such file" in m.tool_check_page("http://localhost:18766/", "python3 nope.py"))

# ------------------------------------------------ a page that fills up
TRIPS = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Trips</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{font:18px sans-serif;margin:16px;color:#222}button,input{font:inherit;min-height:44px;max-width:100%}
li{white-space:nowrap}li small{font-size:16px;color:#bbb}</style></head><body><h1>Trips</h1>
<form id="f"><label>Place <input id="place" required></label><button>Add</button></form><ul id="l"></ul>
<script>f.onsubmit = e => { e.preventDefault(); const li = document.createElement('li'), b = document.createElement('button');
li.innerHTML = '<span></span> <small>today</small>'; li.firstChild.textContent = place.value; b.textContent = 'Delete';
b.onclick = () => gone(); li.append(b); l.append(li); f.reset(); }</script></body></html>"""
project({"index.html": TRIPS})
told = m.tool_check_page("index.html")
check("a row that runs off a phone is found once there is one", "at phone size it runs off the side" in told, told)
check("and pale text in it", "small \"today\"" in told, told)
check("and its Delete button is pressed", 'clicking "Delete" gives a script error' in told, told)
check("the pictures show the page with things on it", len(m.this_turn().pictures[1]) == 2)
project({"index.html": TRIPS.replace("white-space:nowrap", "overflow-wrap:anywhere").replace("#bbb", "#444").replace("gone()", "li.remove()").replace("</h1>", "</h1><p style=color:#eee>🏕</p>")})
told = m.tool_check_page("index.html")
check("and nothing is found once those are fixed", told.startswith("(no problems found)"), told)

# ------------------------------------------------ 3D
CUBE = """<!DOCTYPE html><html lang="en"><meta name="viewport" content="width=device-width"><title>3D</title>
<body style="font:18px sans-serif"><h1>Cube</h1><canvas id="c"></canvas><script>
const g = c.getContext('webgl'); if (!g) throw new Error('Error creating WebGL context.');</script></html>"""
project({"index.html": CUBE})
told = m.tool_check_page("index.html")
check("a 3D page works", told.startswith("(no problems found)") and "cannot show" not in told, told)
plain = look.Browser.__init__
look._draw.clear()
look.Browser.__init__ = lambda self, program, flags=(): plain(self, program, ["--disable-gpu", "--disable-3d-apis"])
told = m.tool_check_page("index.html")
check("without 3D the page is not blamed", told.startswith("(no problems found)") and "not a fault in the page" in told, told)
look.Browser.__init__ = plain
look._draw.clear()
project({"index.html": GOOD.replace("</h1>", "</h1><b style='position:absolute;top:30px;left:20px;pointer-events:none'>Label</b>")})
check("words over other words are found", "on top of each other" in m.tool_check_page("index.html"))

project({"index.html": GOOD.replace("</body>", "<div style='position:fixed;inset:0;background:#fff'><label>Password <input></label></div></body>")})
told = m.tool_check_page("index.html")
check("a full-screen login box is not blamed for covering the page", "on top of" not in told, told)

# ------------------------------------------------ no browser
project({})
real, look.find_browser = look.find_browser, lambda: ""
ev, _ = reply(use("write_file", path="index.html", content=BAD), say("Done."))
check("with no browser it just finishes", tools(ev) == ["write_file"] and not verdict(ev), (tools(ev), verdict(ev)))
look.find_browser = real

m._drop_snaps()
shutil.rmtree(TMP, ignore_errors=True)
print("%d FAILED: %s" % (len(FAILED), ", ".join(FAILED)) if FAILED else "all checks passed")
sys.exit(bool(FAILED))
