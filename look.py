"""
Opens a web page that the agent made, in a hidden browser on this computer, so
that the model can see it and its mistakes before the person does.

  look(...)       load it at computer and phone size, take pictures, list what
                  is wrong, and try its buttons
  find_page(...)  which page shows the files that changed

The browser is Chrome or Chromium, driven over its own debugging protocol with
the websockets package that uvicorn already needs.
"""
import base64
import functools
import glob
import http.server
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request

SIZES = (("computer", 1280, 800, False), ("phone", 390, 844, True))
MAX_CLICKS = 25
MAX_SECONDS = 75


def find_browser() -> str:
    """Path of a Chrome-like browser, or ""."""
    if os.environ.get("QWEN_BROWSER"):
        return os.environ["QWEN_BROWSER"]
    found = [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium",
                                       "chromium-browser", "brave-browser", "microsoft-edge")]
    found += sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome")), reverse=True)
    found = [f for f in found if f]
    # The snap one cannot open files in /tmp, so only if there is no other.
    found.sort(key=lambda f: "/snap/" in os.path.realpath(f) or os.path.realpath(f).endswith("/snap"))
    return found[0] if found else ""


class NoBrowser(Exception):
    pass


class Browser:
    """One hidden browser tab."""

    def __init__(self, program: str):
        from websockets.sync.client import connect
        self.home = tempfile.mkdtemp(prefix="qwen-look-")
        args = [program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.home}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
                "--disable-background-networking", "--disable-component-update", "--hide-scrollbars", "about:blank"]
        if os.geteuid() == 0:
            args.insert(1, "--no-sandbox")      # Chrome refuses to start as root without it
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        self.ws = None
        try:
            port_file = pathlib.Path(self.home) / "DevToolsActivePort"
            end = time.time() + 20
            while True:
                lines = port_file.read_text().split() if port_file.exists() else []
                if len(lines) == 2:
                    break
                if time.time() > end or self.proc.poll() is not None:
                    raise NoBrowser(f"{program} did not start")
                time.sleep(0.05)
            local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            tabs = json.load(local.open(f"http://127.0.0.1:{lines[0]}/json", timeout=10))
            url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
            self.ws = connect(url, max_size=None, proxy=None)
        except BaseException:
            self.close()
            raise
        self.last = 0
        self.loaded = False
        self.errors = []
        self.requests = 0
        self.blocked = 0
        self.only_read = False      # answer no request that could change something
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.call(domain + ".enable")
        self.call("Fetch.enable", patterns=[{"urlPattern": "http*"}])

    def close(self):
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.proc.wait()
        shutil.rmtree(self.home, ignore_errors=True)

    def post(self, method, **params):
        self.last += 1
        self.ws.send(json.dumps({"id": self.last, "method": method, "params": params}))
        return self.last

    def call(self, method, **params):
        want, end = self.post(method, **params), time.time() + 20
        while True:
            m = json.loads(self.ws.recv(timeout=max(0.1, end - time.time())))
            if m.get("id") == want:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error'].get('message')}")
                return m["result"]
            self.event(m)

    def wait(self, seconds, until=lambda: False):
        end = time.time() + seconds
        while not until() and time.time() < end:
            try:
                self.event(json.loads(self.ws.recv(timeout=max(0.01, end - time.time()))))
            except TimeoutError:
                return

    def event(self, m):
        kind, p = m.get("method"), m.get("params", {})
        if kind == "Page.loadEventFired":
            self.loaded = True
        elif kind == "Page.javascriptDialogOpening":
            self.requests += 1      # it did something
            self.post("Page.handleJavaScriptDialog", accept=True)
        elif kind == "Network.requestWillBeSent":
            self.requests += 1
        elif kind == "Fetch.requestPaused":
            if self.only_read and p["request"]["method"] not in ("GET", "HEAD", "OPTIONS"):
                self.blocked += 1
                self.post("Fetch.failRequest", requestId=p["requestId"], errorReason="BlockedByClient")
            else:
                self.post("Fetch.continueRequest", requestId=p["requestId"])
        elif kind == "Runtime.exceptionThrown":
            d = p["exceptionDetails"]
            said = (d.get("exception") or {}).get("description") or d.get("text", "")
            where = f"{os.path.basename(urllib.parse.urlparse(d.get('url') or '').path)}:{d.get('lineNumber', 0) + 1}"
            self.error(f"script error at {where}: {said.splitlines()[0] if said else '?'}")
        elif kind == "Runtime.consoleAPICalled" and p["type"] in ("error", "assert"):
            self.error("console error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p["args"]))
        elif kind == "Log.entryAdded" and p["entry"]["level"] == "error":
            e = p["entry"]
            if "favicon.ico" not in e.get("url", "") and "ERR_BLOCKED_BY_CLIENT" not in e["text"]:
                self.error(f"{e['text']} {e.get('url', '')}".strip())

    def error(self, text):
        text = re.sub(r"http://127\.0\.0\.1:\d+/", "/", text)[:300]
        if text not in self.errors:
            self.errors.append(text)

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(str(r["exceptionDetails"].get("exception", {}).get("description"))[:300])
        return r["result"].get("value")

    def size(self, width, height, phone):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                  deviceScaleFactor=1, mobile=phone)

    def open(self, url):
        self.loaded = False
        r = self.call("Page.navigate", url=url)
        if r.get("errorText"):
            self.error(f"the page did not open: {r['errorText']}")
            return False
        self.wait(15, lambda: self.loaded)
        self.wait(0.7)              # scripts that draw after loading
        return True

    def picture(self, width, height):
        tall = self.js("document.documentElement.scrollHeight") or height
        shot = self.call("Page.captureScreenshot", format="jpeg", quality=75, captureBeyondViewport=True,
                         clip={"x": 0, "y": 0, "width": width, "height": min(max(tall, height), height * 2), "scale": 1})
        return "data:image/jpeg;base64," + shot["data"]


# What is measured in the page. Returns {problem: [where, ...]}.
MEASURE = r"""((phone) => {
  const out = {};
  const say = (what, where) => { const l = out[what] ||= []; if (!l.includes(where)) l.push(where); };
  const name = e => {
    const words = (e.innerText || e.value || e.placeholder || e.getAttribute('aria-label') || e.alt || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return e.tagName.toLowerCase() + (e.id ? '#' + e.id : e.classList[0] ? '.' + e.classList[0] : '') + (words ? ' "' + words + '"' : '');
  };
  const seen = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > .05 && r.width > 1 && r.height > 1; };
  const rgb = c => { const m = /^rgba?\(([\d.]+), ([\d.]+), ([\d.]+)(?:, ([\d.]+))?\)$/.exec(c); return m && [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]]; };
  const light = c => { const f = v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const behind = e => { for (; e; e = e.parentElement) { const s = getComputedStyle(e); if (s.backgroundImage !== 'none') return null;
    const c = rgb(s.backgroundColor); if (!c) return null; if (c[3] === 1) return c; if (c[3] > 0) return null; } return [255, 255, 255, 1]; };
  const all = [...document.body.querySelectorAll('*')].slice(0, 4000).filter(seen);
  const wide = document.documentElement.clientWidth;     // innerWidth grows when a phone zooms out to fit
  const page = document.documentElement.scrollWidth;
  if (page > wide + 2) {
    const over = all.filter(e => e.getBoundingClientRect().right + scrollX > wide + 2);
    const deepest = over.filter(e => !over.some(o => o !== e && e.contains(o)));
    say('runs off the side of the screen, so it scrolls sideways', deepest.slice(0, 3).map(name).join(', ') || 'the page is ' + page + ' px wide');
  }
  if (phone && !document.querySelector('meta[name=viewport]')) say('has no viewport tag, so phones show it tiny', 'add <meta name="viewport" content="width=device-width, initial-scale=1">');
  for (const e of all) {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    if (own) {
      const px = parseFloat(s.fontSize);
      if (px < 14) say('has text smaller than 14 px', name(e) + ' ' + px.toFixed(0) + ' px');
      const a = rgb(s.color), b = behind(e);
      if (a && b && a[3] === 1 && !e.closest('[disabled]')) {
        const [x, y] = [light(a), light(b)].sort((p, q) => q - p), c = (x + .05) / (y + .05);
        if (c < (px >= 24 || (px >= 18.5 && +s.fontWeight >= 700) ? 3 : 4.5)) say('has text that is hard to read against its background', name(e) + ' contrast ' + c.toFixed(1));
      }
      if (s.overflowX === 'hidden' && s.textOverflow !== 'ellipsis' && e.scrollWidth > e.clientWidth + 2) say('has text that is cut off', name(e));
    }
    if (e.tagName === 'IMG' && e.complete && !e.naturalWidth) say('has a picture that does not load', e.getAttribute('src') || name(e));
    const control = e.matches('button, [role=button], input:not([type=hidden]), select, textarea, a[href]');
    if (!control) continue;
    const inText = e.tagName === 'A' && s.display === 'inline';
    const tick = e.matches('input[type=checkbox], input[type=radio], input[type=range]');
    if (phone && !inText && !tick && r.height < 40) say('has buttons or boxes too small for a finger (under 40 px high)', name(e) + ' ' + r.height.toFixed(0) + ' px');
    if (e.matches('input, select, textarea') && !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.title && !['submit', 'button', 'reset', 'image'].includes(e.type))
      say('has boxes with no label saying what they are for', name(e));
    if (e.matches('button, [role=button], a[href]') && !(e.innerText || '').trim() && !e.getAttribute('aria-label') && !e.title && !e.querySelector('img[alt]:not([alt=""]), svg title'))
      say('has buttons with no name', name(e));
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x > 0 && y > 0 && x < wide && y < innerHeight && !e.disabled) {
      const top = document.elementFromPoint(x, y);
      if (top && top !== e && !e.contains(top) && !top.contains(e) && ![...(e.labels || [])].some(l => l.contains(top)))
        say('has something lying on top of a button or box', name(e) + ' is under ' + name(top));
    }
  }
  return out;
})(%s)"""

# Put something in the empty boxes, then list what can be clicked.
PREPARE = r"""(() => {
  for (const e of document.querySelectorAll('input, textarea')) {
    if (e.disabled || e.readOnly || e.value) continue;
    const v = {number: '3', email: 'ann@example.com', date: '2026-01-15', url: 'https://example.com', tel: '5550100',
      text: 'Test', search: 'Test', password: 'Test1234', textarea: 'Test'}[e.type];
    if (!v) continue;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, v);
    e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true}));
  }
  window.__n = 0;
  new MutationObserver(l => window.__n += l.length).observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  for (const ev of ['play', 'scroll', 'fullscreenchange', 'toggle']) document.addEventListener(ev, () => window.__n++, true);
  window.open = () => { window.__n++; return null; };
  window.__els = [...document.querySelectorAll('button, [role=button], input[type=submit], input[type=button], input[type=checkbox], input[type=radio], select, a[href^="#"], summary, [onclick]')];
  return {count: window.__els.length, drawn: !!document.querySelector('canvas, audio, video')};
})()"""

AIM = r"""((i) => { const e = window.__els?.[i]; if (!e || !e.isConnected || e.disabled) return null;
  e.scrollIntoView({block: 'center', behavior: 'instant'}); const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  if (r.width < 2 || r.height < 2 || s.visibility === 'hidden') return null;
  const x = r.left + r.width / 2, y = r.top + r.height / 2, top = document.elementFromPoint(x, y);
  if (!top || (top !== e && !e.contains(top))) return null;
  return {x, y, button: e.matches('button, [role=button], input[type=submit], input[type=button], [onclick]'),
    name: (e.innerText || e.value || e.getAttribute('aria-label') || e.id || e.tagName).trim().slice(0, 40)}; })(%d)"""

STATE = r"""JSON.stringify([window.__n, location.href, document.activeElement?.matches('input, textarea') ? document.activeElement.id : '',
  [...document.querySelectorAll('input, textarea, select')].map(e => [e.value, e.checked])])"""


def try_buttons(b, url, until):
    """Click everything once. Returns problems found by doing that."""
    problems = []
    b.only_read = True              # a button must not really send or delete anything
    ready = b.js(PREPARE)
    clicked = 0
    for i in range(min(ready["count"], MAX_CLICKS)):
        if time.time() > until:
            break
        at = b.js(AIM % i)
        if not at:
            continue
        b.wait(0.05)
        state, asked, before, blocked = b.js(STATE), b.requests, len(b.errors), b.blocked
        b.loaded = False
        for kind in ("mousePressed", "mouseReleased"):
            b.call("Input.dispatchMouseEvent", type=kind, x=at["x"], y=at["y"], button="left", clickCount=1)
        b.wait(0.25)
        clicked += 1
        fresh = b.errors[before:]
        del b.errors[before:]
        if b.blocked > blocked:
            fresh = []              # it failed because nothing may be sent
        problems += [f'clicking "{at["name"]}" gives a {e}' for e in fresh]
        gone = not b.js("!!window.__els")
        if gone:                    # it went to another page
            b.wait(5, lambda: b.loaded)
            b.open(url)
            b.js(PREPARE)
        elif (at["button"] and not fresh and not ready["drawn"] and b.requests == asked
              and b.js(STATE) == state):
            problems.append(f'clicking "{at["name"]}" changes nothing on the page')
    b.only_read = False
    return problems, clicked


class Result:
    def __init__(self):
        self.pictures = []          # (name, data URL)
        self.broken = []            # errors, and buttons that do nothing
        self.looks = []             # what is hard to see, read or press
        self.clicked = 0


def look(url: str, click: bool) -> Result:
    """Open url and report. Raises NoBrowser if there is none to use."""
    program = find_browser()
    if not program:
        raise NoBrowser("no Chrome or Chromium on this computer")
    until = time.time() + MAX_SECONDS
    r = Result()
    b = Browser(program)
    try:
        looks = {}
        for name, width, height, phone in SIZES:
            b.size(width, height, phone)
            if not b.open(url):
                break
            if not (b.js("document.body?.innerText.trim().length") or
                    b.js("!!document.querySelector('canvas, img, svg, video, input, button')")):
                b.error("the page is empty")
            for what, where in (b.js(MEASURE % json.dumps(phone)) or {}).items():
                looks.setdefault(what, {}).setdefault(name, where)
            r.pictures.append((name, b.picture(width, height)))
        r.broken += b.errors
        for what, by_size in looks.items():
            sizes = " and ".join(by_size)
            where = next(iter(by_size.values()))
            more = f", and {len(where) - 6} more" if len(where) > 6 else ""
            r.looks.append(f"at {sizes} size it {what}: {'; '.join(where[:6])}{more}")
        if click and r.pictures and time.time() < until:
            b.size(*SIZES[0][1:])
            b.open(url)
            b.errors.clear()
            found, r.clicked = try_buttons(b, url, until)
            r.broken += [f for f in dict.fromkeys(found) if f not in r.broken]
    finally:
        b.close()
    return r


# ------------------------------------------------------------- serving the page

class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class Served:
    """Serves one folder on this computer only, for as long as the check runs.
    Opening the file directly would block its scripts from loading each other."""

    def __init__(self, page: pathlib.Path, top: pathlib.Path):
        folder = page.parent if "../" not in _text(page) else top
        handler = functools.partial(_Quiet, directory=str(folder))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = (f"http://127.0.0.1:{self.server.server_port}/"
                    + urllib.parse.quote(str(page.relative_to(folder))))

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def is_local(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    return u.scheme in ("http", "https") and u.hostname in ("localhost", "127.0.0.1", "::1")


def wait_for(url: str, seconds: float, alive) -> bool:
    """Wait until a program that was just started answers."""
    import socket
    u = urllib.parse.urlparse(url)
    end = time.time() + seconds
    while time.time() < end and alive():
        try:
            socket.create_connection((u.hostname, u.port or 80), 1).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False


# ------------------------------------------------------- which page to look at

PAGE_FILES = {".html", ".htm", ".css", ".js", ".mjs"}
# These only become a page once a program has filled them in or built them.
NEEDS_PROGRAM = {".jsx", ".tsx", ".vue", ".svelte", ".scss", ".sass", ".less"}
TEMPLATE = re.compile(r"\{\{|\{%|<%|<\?php")


def _text(p: pathlib.Path) -> str:
    try:
        return p.read_text(errors="replace")[:2_000_000]
    except OSError:
        return ""


def about_pages(path) -> bool:
    return pathlib.PurePath(path).suffix.lower() in PAGE_FILES | NEEDS_PROGRAM


def find_page(workspace: pathlib.Path, changed):
    """(the page to open for these changes, or None; whether they belong to a
    page that only a running program can show)."""
    program = False
    for c in sorted(changed, key=lambda c: (not c.lower().endswith((".html", ".htm")), c)):
        p = workspace / c
        ext = p.suffix.lower()
        if ext in NEEDS_PROGRAM:
            program = True
        if ext not in PAGE_FILES or not p.is_file():
            continue
        if ext in (".html", ".htm"):
            if TEMPLATE.search(_text(p)):
                program = True
                continue
            return p, False
        d = p.parent                # a style or a script: the page that uses it
        while True:
            for page in sorted(d.glob("*.html"), key=lambda q: (q.name != "index.html", q.name))[:50]:
                if p.name in _text(page):
                    if TEMPLATE.search(_text(page)):
                        program = True
                        continue
                    return page, False
            if d == workspace or workspace not in d.parents:
                break
            d = d.parent
    return None, program
