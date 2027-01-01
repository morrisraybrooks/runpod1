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


# Ways to give a hidden browser 3D (WebGL), which it may lack by default: the
# computer's graphics chip, or else the processor, which is far slower.
DRAW = (["--use-angle=gl-egl", "--ignore-gpu-blocklist"], ["--enable-unsafe-swiftshader"])
_draw = {}                      # browser -> (which of these works here, whether 3D does)
HAS_3D = "!!(c => c.getContext('webgl2') || c.getContext('webgl'))(document.createElement('canvas'))"
ABOUT_3D = re.compile(r"webgl", re.I)


def open_browser(program):
    """A Browser with 3D if this computer can. Returns (browser, has 3D)."""
    if program in _draw:
        flags, works = _draw[program]
        return Browser(program, flags), works
    for flags in DRAW:
        b = None
        try:
            b = Browser(program, flags)
            if b.js(HAS_3D):
                _draw[program] = flags, True
                return b, True
        except Exception:       # some computers can't even start it that way
            pass
        if b:
            b.close()
    b = Browser(program)
    _draw[program] = (), False
    return b, False


class NoBrowser(Exception):
    pass


class Browser:
    """One hidden browser tab."""

    def __init__(self, program: str, flags=()):
        from websockets.sync.client import connect
        self.home = tempfile.mkdtemp(prefix="qwen-look-")
        args = [program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.home}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
                "--disable-background-networking", "--disable-component-update", "--hide-scrollbars", *flags, "about:blank"]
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
    const words = (e.innerText || (e.type === 'submit' || e.type === 'button' ? e.value : '') || e.placeholder || e.getAttribute('aria-label') || e.alt || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return e.tagName.toLowerCase() + (e.id ? '#' + e.id : e.classList[0] ? '.' + e.classList[0] : '') + (words ? ' "' + words + '"' : '');
  };
  const seen = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > .05 && r.width > 1 && r.height > 1; };
  const rgb = c => { const m = /^rgba?\(([\d.]+), ([\d.]+), ([\d.]+)(?:, ([\d.]+))?\)$/.exec(c); return m && [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]]; };
  const light = c => { const f = v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const behind = e => { for (; e; e = e.parentElement) { const s = getComputedStyle(e); if (s.backgroundImage !== 'none') return null;
    const c = rgb(s.backgroundColor); if (!c) return null; if (c[3] === 1) return c; if (c[3] > 0) return null; } return [255, 255, 255, 1]; };
  // A login box or dialog that fills the screen hides what is behind it on purpose.
  let sheet = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
  for (; sheet; sheet = sheet.parentElement) { const r = sheet.getBoundingClientRect();
    if (sheet.matches('dialog') || (getComputedStyle(sheet).position === 'fixed' && r.width * r.height > .8 * innerWidth * innerHeight && sheet.querySelector('button, input, a[href]'))) break; }
  const all = [...(sheet || document.body).querySelectorAll('*')].slice(0, 4000).filter(seen);
  const wide = document.documentElement.clientWidth;     // innerWidth grows when a phone zooms out to fit
  const page = document.documentElement.scrollWidth;
  if (page > wide + 2) {
    const over = all.filter(e => e.getBoundingClientRect().right + scrollX > wide + 2);
    const deepest = over.filter(e => !over.some(o => o !== e && e.contains(o)));
    say('runs off the side of the screen, so it scrolls sideways', deepest.slice(0, 3).map(name).join(', ') || 'the page is ' + page + ' px wide');
  }
  if (phone && !document.querySelector('meta[name=viewport]')) say('has no viewport tag, so phones show it tiny', 'add <meta name="viewport" content="width=device-width, initial-scale=1">');
  // Words drawn over other words. Labels that let clicks through are only found this way.
  const words = all.filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())).slice(0, 300).map(e => {
    const g = document.createRange(); g.selectNodeContents(e);
    return [e, [...g.getClientRects()].filter(r => r.width && r.height).slice(0, 20)]; });     // one per line
  const area = l => l.reduce((n, r) => n + r.width * r.height, 0);
  for (let i = 0; i < words.length; i++) for (let k = i + 1; k < words.length; k++) {
    const [e, a] = words[i], [f, b] = words[k];
    let both = 0;
    for (const p of a) for (const q of b) {
      const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (w > 4 && h > 4) both += w * h;
    }
    if (both > .25 * Math.min(area(a), area(b)) && !e.contains(f) && !f.contains(e)) say('has words lying on top of each other', name(e) + ' and ' + name(f));
  }
  for (const e of all) {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const own = [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    if (own) {
      const px = parseFloat(s.fontSize);
      if (px < 16) say('has text smaller than 16 px', name(e) + ' ' + px.toFixed(0) + ' px');
      const a = rgb(s.color), b = behind(e);
      if (a && b && a[3] === 1 && !e.closest('[disabled]') && /[\p{L}\p{N}]/u.test(e.innerText)) {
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

# Helpers for pressing buttons. __n counts visible effects.
PREPARE = r"""(() => {
  window.__n = 0;
  window.__used = new WeakSet();
  new MutationObserver(l => window.__n += l.length).observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  for (const ev of ['play', 'scroll', 'fullscreenchange', 'toggle']) document.addEventListener(ev, () => window.__n++, true);
  window.open = () => { window.__n++; return null; };
  return !!document.querySelector('canvas, audio, video');
})()"""

# Put something in the empty boxes. Long words, because short ones always fit.
FILL = r"""(() => {
  for (const e of document.querySelectorAll('input, textarea')) {
    if (e.disabled || e.readOnly || e.value || !e.offsetParent) continue;
    const long = 'A rather long name that may not fit on one line';
    const v = {number: '3', email: 'ann@example.com', date: '2026-01-15', time: '10:30', month: '2026-01', url: 'https://example.com',
      tel: '5550100', text: long, search: 'a', password: 'Test1234', textarea: long}[e.type];
    if (!v) continue;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, v);
    e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true}));
  }
})()"""

# The next thing to press, also if it appeared only now. Whatever takes things
# away comes last, so that the page has been seen full by then. At most two
# with the same name: a list may have a Delete in every row.
NEXT = r"""((done) => {
  const name = e => (e.innerText || (e.type === 'checkbox' || e.type === 'radio' ? '' : e.value) || e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.id || e.tagName).trim().slice(0, 40);
  const away = e => /delete|remove|clear|reset|cancel|close|log ?out|×|✕|🗑/i.test(name(e) + ' ' + e.id + ' ' + e.className + ' ' + (e.title || ''));
  const all = [...document.querySelectorAll('button, [role=button], input[type=submit], input[type=button], input[type=checkbox], input[type=radio], select, a[href^="#"], summary, [onclick]')]
    .filter(e => !window.__used.has(e) && !e.disabled && (done[name(e)] || 0) < 2);
  for (const e of [...all.filter(e => !away(e)), ...all.filter(away)]) {
    window.__used.add(e);
    e.scrollIntoView({block: 'center', behavior: 'instant'});
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || s.visibility === 'hidden') continue;
    const x = r.left + r.width / 2, y = r.top + r.height / 2, top = document.elementFromPoint(x, y);
    if (!top || (top !== e && !e.contains(top))) continue;
    return {x, y, name: name(e), button: e.matches('button, [role=button], input[type=submit], input[type=button], [onclick]')};
  }
  return null;
})(%s)"""

STATE = r"""JSON.stringify([window.__n, location.href, document.activeElement?.matches('input, textarea') ? document.activeElement.id : '',
  [...document.querySelectorAll('input, textarea, select')].map(e => [e.value, e.checked])])"""

MUCH = "document.body ? document.body.querySelectorAll('*').length : 0"


def try_buttons(b, url, until, grown):
    """Press everything once. Returns problems found by doing that. Calls
    grown() when the page has more on it than ever before."""
    problems, done = [], {}
    b.only_read = True              # a button must not really send or delete anything
    drawn = b.js(PREPARE)
    most, clicked = b.js(MUCH), 0
    while clicked < MAX_CLICKS and time.time() < until:
        b.js(FILL)
        at = b.js(NEXT % json.dumps(done))
        if not at:
            break
        done[at["name"]] = done.get(at["name"], 0) + 1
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
        if not b.js("!!window.__used"):     # it went to another page
            b.wait(5, lambda: b.loaded)
            b.open(url)
            b.js(PREPARE)
        elif (at["button"] and not fresh and not drawn and b.requests == asked
              and b.js(STATE) == state):
            problems.append(f'clicking "{at["name"]}" changes nothing on the page')
        now = b.js(MUCH)
        if now > most:
            most = now
            grown()
    b.only_read = False
    return problems, clicked


class Result:
    def __init__(self):
        self.pictures = []          # (name, data URL)
        self.broken = []            # errors, and buttons that do nothing
        self.looks = []             # what is hard to see, read or press
        self.clicked = 0
        self.no_3d = False          # it has 3D, which could not be shown here


def look(url: str, click: bool) -> Result:
    """Open url and report. Raises NoBrowser if there is none to use."""
    program = find_browser()
    if not program:
        raise NoBrowser("no Chrome or Chromium on this computer")
    until = time.time() + MAX_SECONDS
    r = Result()
    b, has_3d = open_browser(program)
    looks = {}                      # what -> size -> where
    full = []                       # pictures of the page with the most on it

    def measure(name, phone):
        for what, where in (b.js(MEASURE % json.dumps(phone)) or {}).items():
            known = looks.setdefault(what, {}).setdefault(name, [])
            known += [w for w in where if w not in known]

    def grown():
        """Something was added to the page, so look at it again."""
        pictures = []
        for name, width, height, phone in reversed(SIZES):      # ends at computer size
            b.size(width, height, phone)
            b.wait(0.15)
            measure(name, phone)
            pictures.insert(0, (name, b.picture(width, height)))
        full[:] = pictures

    try:
        for name, width, height, phone in SIZES:
            b.size(width, height, phone)
            if not b.open(url):
                break
            if not (b.js("document.body?.innerText.trim().length") or
                    b.js("!!document.querySelector('canvas, img, svg, video, input, button')")):
                b.error("the page is empty")
            measure(name, phone)
            r.pictures.append((name, b.picture(width, height)))
        r.broken += b.errors
        if click and r.pictures and time.time() < until:
            b.size(*SIZES[0][1:])
            b.open(url)
            b.errors.clear()
            found, r.clicked = try_buttons(b, url, until, grown)
            r.broken += [f for f in dict.fromkeys(found) if f not in r.broken]
            r.pictures = full or r.pictures
        for what, by_size in looks.items():
            where = list(dict.fromkeys(w for l in by_size.values() for w in l))
            more = f", and {len(where) - 6} more" if len(where) > 6 else ""
            r.looks.append(f"at {' and '.join(by_size)} size it {what}: {'; '.join(where[:6])}{more}")
        if not has_3d:
            # The page is not at fault, so it must not be "fixed" for this.
            r.no_3d = any(ABOUT_3D.search(x) for x in r.broken)
            r.broken = [x for x in r.broken if not ABOUT_3D.search(x)]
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
