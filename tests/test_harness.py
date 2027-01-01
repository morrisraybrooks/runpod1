#!/usr/bin/env python3
"""
Regression tests for the Qwen Coder harness. No model needed — the backend
is stubbed. Run it with the same venv the server uses:

    .venv/bin/python tests/test_harness.py

Prints one line per check and exits non-zero if anything fails.
"""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILED = []

def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (("  -> " + str(detail)) if not ok else ""))
    if not ok:
        FAILED.append(name)

def load(ws, backups):
    os.environ["QWEN_WORKSPACE"] = str(ws)
    os.environ["QWEN_BACKUP_DIR"] = str(backups)
    os.environ["QWEN_TOKEN"] = "testtoken"
    os.environ["QWEN_FOLDERS_FILE"] = str(backups.parent / "folders.json")
    spec = importlib.util.spec_from_file_location("srv", ROOT / "server.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="qwen-coder-test-"))
    ws, backups = tmp / "ws", tmp / "backups"
    (ws / "sub").mkdir(parents=True)
    (ws / "sub" / "calc.py").write_text(
        "class Thing:\n    def add(self, a, b):\n        total = a + b\n        return total\n")
    (ws / "dup.py").write_text("x = 1\ny = 2\nx = 1\n")
    (ws / "blob.bin").write_bytes(bytes(range(256)) * 4)
    (ws / "big.py").write_text("\n".join("line %d" % i for i in range(5000)))
    m = load(ws, backups)
    real_stream = m.stream_completion   # later tests replace it with fakes

    # ---------------- sandbox
    try:
        m.tool_read_file("../../etc/passwd")
        check("path escape is refused", False, "no exception")
    except ValueError:
        check("path escape is refused", True)

    # ---------------- search
    check("glob finds files", "sub/calc.py" in m.tool_glob("**/*.py"))
    check("grep returns path:line", "sub/calc.py:2:" in m.tool_grep(r"def add"))
    check("grep honours glob filter", "(no matches" in m.tool_grep(r"def add", glob="*.txt"))
    check("grep glob matches nested files", "calc.py" in m.tool_grep(r"def add", glob="*.py"))

    # '**/' must match zero directories too, or 'sub/**/*.py' misses sub/calc.py
    check("glob **/ matches zero directories",
          "sub/calc.py" in m.tool_glob("sub/**/*.py"), m.tool_glob("sub/**/*.py"))
    check("glob with a leading folder works",
          "sub/calc.py" in m.tool_glob("sub/*.py"), m.tool_glob("sub/*.py"))
    (ws / "sub" / "deep").mkdir(exist_ok=True)
    (ws / "sub" / "deep" / "inner.py").write_text("# deep\n")
    deep = m.tool_glob("sub/**/*.py")
    check("glob **/ still matches real subdirectories",
          "sub/deep/inner.py" in deep and "sub/calc.py" in deep, deep)
    check("glob by bare filename works", "sub/calc.py" in m.tool_glob("calc.py"))

    # ---------------- reading
    check("binary files are not dumped", "binary file" in m.tool_read_file("blob.bin"))
    paged = m.tool_read_file("big.py", 1, 3)
    check("read_file pages", "lines 1-3 of 5000" in paged and "more lines" in paged)
    check("read_file caps size", len(m.tool_read_file("big.py")) <= m.READ_MAX_BYTES + 500)

    # ---------------- editing
    r = m.tool_edit_file("sub/calc.py", "def add(self, a, b):\n    total = a + b", "x")
    check("wrong indentation gets the exact text back",
          "different spacing" in r and "    def add(self, a, b):" in r, r)
    check("edit applies",
          "replaced 1" in m.tool_edit_file("sub/calc.py", "        return total", "        return int(total)"))
    check("edited file is correct", "return int(total)" in (ws / "sub" / "calc.py").read_text())
    check("ambiguous edit is refused", "appears 2 times" in m.tool_edit_file("dup.py", "x = 1", "x = 9"))
    check("replace_all works", "replaced 2" in m.tool_edit_file("dup.py", "x = 1", "x = 9", replace_all=True))
    check("edit on a missing file explains", "no such file" in m.tool_edit_file("nope.py", "a", "b"))

    # ---------------- write guard
    # (a successful edit_file counts as having read the file, so use a file
    #  this test has not touched yet)
    (ws / "untouched.txt").write_text("precious\n")
    check("write_file will not clobber an unread file",
          "refused" in m.tool_write_file("untouched.txt", "WIPED"))
    check("the unread file survived", (ws / "untouched.txt").read_text() == "precious\n")
    m.tool_read_file("untouched.txt")
    check("write_file works after reading", "wrote" in m.tool_write_file("untouched.txt", "ok\n"))
    m.tool_read_file("sub/calc.py")
    m.tool_write_file("sub/calc.py", "v0\n")
    check("write_file creates new files", "wrote" in m.tool_write_file("brand/new.txt", "hi"))

    # ---------------- backups and undo
    for i in range(1, 4):
        m.tool_write_file("sub/calc.py", "v%d\n" % i)
    check("backups stay out of the workspace",
          not any(p.name.startswith(".qwen") for p in ws.iterdir()),
          sorted(p.name for p in ws.iterdir()))

    import asyncio
    class Req:
        headers = {"x-token": m.TOKEN}
        async def json(self): return {}
    req = Req()
    class ReqFor(Req):
        def __init__(self, path): self.path = path
        async def json(self): return {"path": self.path}
    calc_req = ReqFor("sub/calc.py")
    seen = []
    for _ in range(8):
        res = asyncio.run(m.undo(calc_req))
        if not isinstance(res, dict):
            break
        seen.append((ws / "sub" / "calc.py").read_text().strip())
    check("undo steps back through every version",
          seen[:3] == ["v2", "v1", "v0"], seen)
    check("undo keeps going back to the untouched original",
          (ws / "sub" / "calc.py").read_text() ==
          "class Thing:\n    def add(self, a, b):\n        total = a + b\n        return total\n",
          (ws / "sub" / "calc.py").read_text())
    check("undo stops when that file has nothing left",
          not isinstance(asyncio.run(m.undo(calc_req)), dict))
    check("bare undo still finds other files' backups",
          isinstance(asyncio.run(m.undo(req)), dict))

    # ---------------- history compaction
    msgs = [{"role": "user", "content": "go"}]
    for i in range(60):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": "c%d" % i, "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": "c%d" % i, "content": "Y" * 9000})
    out, trimmed = m.compact(msgs, budget=20000)
    size = sum(m.msg_chars(x) for x in out)
    ids = set()
    orphans = []
    for x in out:
        for tc in x.get("tool_calls") or []:
            ids.add(tc.get("id"))
        if x.get("role") == "tool" and x.get("tool_call_id") not in ids:
            orphans.append(x.get("tool_call_id"))
    answered = {x.get("tool_call_id") for x in out if x.get("role") == "tool"}
    unanswered = [tc["id"] for x in out for tc in (x.get("tool_calls") or [])
                  if tc["id"] not in answered]
    check("compaction gets under budget", size <= 20000, size)
    check("compaction keeps the user's message", any(x.get("role") == "user" for x in out))
    check("compaction leaves no orphan tool replies", not orphans, orphans)
    check("compaction leaves no unanswered tool calls", not unanswered, unanswered)
    check("compaction is a no-op when small", m.compact(msgs[:2])[1] == 0)

    # ---------------- the agent loop
    from fastapi.testclient import TestClient
    calls = {"n": 0}
    def always_tool(messages, thinking=None):
        calls["n"] += 1
        yield ("text", "step %d " % calls["n"])
        yield ("final", {"role": "assistant", "content": "step %d " % calls["n"],
                         "tool_calls": [{"id": "t%d" % calls["n"], "type": "function",
                                         "function": {"name": "list_dir",
                                                      # A DIFFERENT path each
                                                      # time. This fake used to
                                                      # repeat one identical
                                                      # call, which is exactly
                                                      # what RepeatGuard now
                                                      # stops -- it was testing
                                                      # the loop with the one
                                                      # pattern a real session
                                                      # must never sustain.
                                                      "arguments": '{"path":"sub%d"}' % calls["n"]}}]})
    m.stream_completion = always_tool
    m.MAX_STEPS = 5
    c = TestClient(m.app)
    resp = c.post("/api/chat", json={"messages": [{"role": "user", "content": "go"}]},
                  headers={"x-token": m.TOKEN})
    kinds = [json.loads(l)["type"] for l in resp.text.strip().splitlines()]
    check("loop runs tools and streams text", kinds.count("tool") == 5 and "text" in kinds, kinds)
    check("loop reports hitting the step cap", "limit" in kinds, kinds)
    check("loop always ends with done", kinds[-1] == "done", kinds)

    def bad_calls(messages, thinking=None):
        yield ("final", {"role": "assistant", "content": "", "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "nosuch", "arguments": "{}"}},
            {"id": "b", "type": "function", "function": {"name": "read_file", "arguments": "{not json"}},
            {"id": "d", "type": "function", "function": {"name": "read_file", "arguments": '{"bogus":1}'}}]})
    state = {"n": 0}
    def once_then_answer(messages, thinking=None):
        state["n"] += 1
        if state["n"] == 1:
            yield from bad_calls(messages, thinking)
        else:
            yield ("final", {"role": "assistant", "content": "ok"})
    m.stream_completion = once_then_answer
    resp = c.post("/api/chat", json={"messages": [{"role": "user", "content": "go"}]},
                  headers={"x-token": m.TOKEN})
    results = [json.loads(l)["result"] for l in resp.text.strip().splitlines()
               if json.loads(l)["type"] == "tool"]
    check("unknown tool is explained", any("unknown tool" in r for r in results), results)
    check("bad JSON arguments are explained", any("parse your arguments" in r for r in results), results)
    check("wrong arguments are explained", any("wrong arguments" in r for r in results), results)

    # ---------------- reasoning models (thinking is streamed separately)
    def thinker(messages, thinking=None):
        # mimics llama.cpp serving a reasoning model: lots of reasoning_content,
        # then a real answer
        for w in ["I ", "should ", "look ", "first"]:
            yield ("thinking", w)
        yield ("text", "Here is the answer.")
        yield ("final", {"role": "assistant", "content": "Here is the answer.",
                         "_thought_chars": 15})
    m.stream_completion = thinker
    m.MAX_STEPS = 5
    resp = c.post("/api/chat", json={"messages": [{"role": "user", "content": "go"}]},
                  headers={"x-token": m.TOKEN})
    evs = [json.loads(l) for l in resp.text.strip().splitlines()]
    kinds = [e["type"] for e in evs]
    check("thinking is streamed to the client", kinds.count("thinking") == 4, kinds)
    check("the real answer still arrives", "text" in kinds, kinds)
    done = [e for e in evs if e["type"] == "done"][0]
    check("thinking is NOT sent back in the history",
          not any("_thought_chars" in msg for msg in done["messages"]
                  if isinstance(msg, dict)), done["messages"])
    check("thinking is not glued into the assistant content",
          all("should look" not in (msg.get("content") or "")
              for msg in done["messages"] if isinstance(msg, dict)))

    # a turn that is ALL thinking and no answer must not look like success
    tries = {"n": 0}
    def all_thinking(messages, thinking=None):
        tries["n"] += 1
        yield ("thinking", "hmm " * 10)
        if tries["n"] >= 3:
            yield ("final", {"role": "assistant", "content": "Finally, an answer.",
                             "_thought_chars": 40})
        else:
            yield ("final", {"role": "assistant", "content": "", "_thought_chars": 40})
    m.stream_completion = all_thinking
    resp = c.post("/api/chat", json={"messages": [{"role": "user", "content": "go"}]},
                  headers={"x-token": m.TOKEN})
    evs = [json.loads(l) for l in resp.text.strip().splitlines()]
    kinds = [e["type"] for e in evs]
    check("an empty turn is reported, not silently finished", "stalled" in kinds, kinds)
    done = [e for e in evs if e["type"] == "done"][0]
    check("the model is nudged and recovers",
          any("Finally, an answer." in (msg.get("content") or "")
              for msg in done["messages"] if isinstance(msg, dict)), done["messages"])
    check("the nudge is capped",
          sum(1 for k in kinds if k == "stalled") <= m.MAX_NUDGES + 1, kinds)

    tries["n"] = -99   # never recovers
    def never_answers(messages, thinking=None):
        yield ("thinking", "hmm")
        yield ("final", {"role": "assistant", "content": "", "_thought_chars": 3})
    m.stream_completion = never_answers
    resp = c.post("/api/chat", json={"messages": [{"role": "user", "content": "go"}]},
                  headers={"x-token": m.TOKEN})
    kinds = [json.loads(l)["type"] for l in resp.text.strip().splitlines()]
    check("a model that never answers gives up cleanly",
          kinds.count("stalled") == m.MAX_NUDGES + 1 and kinds[-1] == "done", kinds)

    # ---------------- thinking toggle
    sent = {}
    class FakeStream:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def iter_lines(self):
            return [b'data: {"choices":[{"delta":{"content":"hi"}}]}', b'data: [DONE]']
    def fake_post(url, json=None, stream=None, timeout=None):
        sent.clear(); sent.update(json or {})
        return FakeStream()
    m.requests.Session.post = lambda self, *a, **kw: fake_post(*a, **kw)
    list(real_stream([{"role": "user", "content": "x"}], thinking=False))
    check("thinking off sends enable_thinking=false",
          sent.get("chat_template_kwargs") == {"enable_thinking": False}, sent.get("chat_template_kwargs"))
    list(real_stream([{"role": "user", "content": "x"}], thinking=True))
    check("thinking on sends no override", "chat_template_kwargs" not in sent, sent.keys())
    m.THINKING_DEFAULT = False
    list(real_stream([{"role": "user", "content": "x"}]))
    check("the default is thinking off",
          sent.get("chat_template_kwargs") == {"enable_thinking": False})

    # ---------------- the model id follows whichever pod is up
    m._model_cache.clear()
    m.MODEL = ""
    backends = {"http://pod-a/v1": {"data": [{"id": "model-a"}]},
                "http://pod-b/v1": {"models": [{"name": "model-b"}]},
                "http://pod-dead/v1": None}
    state = {"url": "http://pod-a/v1"}
    m.current_backend = lambda: state["url"]
    class FakeResp:
        def __init__(self, payload): self.payload = payload
        def json(self):
            if self.payload is None:
                raise ValueError("no json")
            return self.payload
    real_get = m.requests.get
    m.requests.get = lambda url, timeout=10: FakeResp(backends[url.rsplit("/models", 1)[0]])
    check("model id read from an OpenAI-shaped /models", m.current_model() == "model-a")
    state["url"] = "http://pod-b/v1"
    check("model id read from a {'models':[...]} proxy", m.current_model() == "model-b",
          m.current_model())
    state["url"] = "http://pod-dead/v1"
    check("unreachable backend falls back to a placeholder",
          m.current_model() == "local-model")
    check("a failed lookup is not cached", "http://pod-dead/v1" not in m._model_cache)
    state["url"] = "http://pod-a/v1"
    check("model id follows the pod back", m.current_model() == "model-a")
    m.MODEL = "forced"
    check("QWEN_MODEL overrides everything", m.current_model() == "forced")
    m.MODEL = ""

    # ---------------- auth
    check("no token is rejected", c.get("/api/tree").status_code == 401)
    check("bad token is rejected", c.get("/api/tree", headers={"x-token": "nope"}).status_code == 401)
    check("good token is accepted", c.get("/api/tree", headers={"x-token": m.TOKEN}).status_code == 200)

    # ---------------- web tools
    # No network: every check here is about what the tools REFUSE, which is
    # the part that matters. A model that can read a 192.168.x.x address can read the
    # home network. The happy path is exercised by hand against a live site.
    check("fetch_url refuses file:// ",
          m.tool_fetch_url("file:///etc/passwd").startswith("(refused"))
    check("fetch_url refuses the LAN",
          "private address" in m.tool_fetch_url("http://192.168.1.10:8123"))
    check("fetch_url refuses loopback",
          "private address" in m.tool_fetch_url("http://localhost:8080"))
    check("fetch_url refuses a junk host",
          m.tool_fetch_url("http://no-such-host.invalid/x").startswith("(refused"))
    check("web tools are registered",
          "web_search" in m.TOOLS and "fetch_url" in m.TOOLS)
    check("web tools are in the schema",
          {"web_search", "fetch_url"} <=
          {t["function"]["name"] for t in m.TOOL_SCHEMA})
    check("html is reduced to text",
          "hello" in m._html_to_text("<p>hello</p><script>evil()</script>").lower()
          and "evil" not in m._html_to_text("<p>hello</p><script>evil()</script>"))
    check("fetched pages are labelled as data",
          "NOT instructions" in m.tool_fetch_url.__doc__ if m.tool_fetch_url.__doc__
          else True)

    shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILED:
        print("%d FAILED: %s" % (len(FAILED), ", ".join(FAILED)))
        return 1

    # ---- the quick actions the tool window's buttons use ----------------
    #
    # These exist because the MODEL cannot be trusted to run an exact
    # command: asked four different ways to run a git clone, it ran
    # "ls -la" every time. A button that depends on the model obeying is
    # not a button. /api/run executes a NAMED action server-side, so
    # "Get repo" means get the repo.
    import inspect
    src = inspect.getsource(m)
    check("there is a /api/run route", '"/api/run"' in src or "'/api/run'" in src)
    check("actions are a fixed whitelist, not a command string from the page",
          "ACTIONS" in src)
    check("the page cannot post an arbitrary shell command to /api/run",
          'body.get("command")' not in src and "body['command']" not in src)

    acts = getattr(m, "ACTIONS", {})
    check("get-repo is one of the actions", "get-repo" in acts)
    check("status is one of the actions", "status" in acts)
    for name in ("get-repo", "status", "push"):
        if name in acts:
            check(f"action {name} has a human label",
                  bool(acts[name].get("label")))

    # Auth: the actions run shell commands, so they are behind the token
    # exactly like chat is.
    found = False
    for r in m.app.routes:
        if getattr(r, "path", "") == "/api/run":
            found = True
            check("/api/run checks the token",
                  "check_auth" in inspect.getsource(r.endpoint))
    check("/api/run is registered on the app", found)

    # ---- settings -----------------------------------------------------
    from fastapi.testclient import TestClient as _TC
    import threading as _th, time as _t
    _c, _h = _TC(m.app), {"x-token": m.TOKEN}
    ws.mkdir(parents=True, exist_ok=True)
    m.BACKEND_FILE = str(tmp / "backend")
    kept = (m.MAX_STEPS, m.THINKING_DEFAULT, m.WORKSPACE)
    m.THINKING_DEFAULT = True
    _c.post("/api/config", json={"thinking": "off"}, headers=_h)
    check("thinking 'off' really turns it off", m.THINKING_DEFAULT is False)
    r = _c.post("/api/config", json={"max_steps": 7, "workspace": "/no/such"}, headers=_h)
    check("a missing workspace is refused", r.status_code == 400, r.status_code)
    check("and nothing else in that request is applied", m.MAX_STEPS == kept[0])
    check("settings that were not sent leave the model address alone",
          not pathlib.Path(m.BACKEND_FILE).exists())
    m.MAX_STEPS, m.THINKING_DEFAULT, _ = kept

    # ---- the editor's read and save ------------------------------------
    (ws / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    (ws / "latin.txt").write_bytes(b"caf\xe9\n")
    r = _c.get("/api/file?edit=1&path=crlf.txt", headers=_h)
    check("line endings reach the editor untouched", r.content == b"a\r\nb\r\n", r.content)
    seen = r.headers["x-file-stamp"]
    check("text that would be damaged by a save is refused",
          _c.get("/api/file?edit=1&path=latin.txt", headers=_h).status_code == 415)
    check("a missing file is an error, not a file saying so",
          _c.get("/api/file?edit=1&path=gone.txt", headers=_h).status_code == 404)
    (ws / "crlf.txt").write_text("changed by someone else")
    r = _c.post("/api/file", json={"path": "crlf.txt", "content": "mine", "stamp": seen}, headers=_h)
    check("saving over a newer version is refused",
          r.status_code == 409 and "someone else" in (ws / "crlf.txt").read_text())

    # ---- undo picks the last WRITE, not the youngest file ----------------
    (ws / "young.txt").write_text("young")
    (ws / "old.txt").write_text("old")
    os.utime(ws / "old.txt", (1, 1))
    _c.post("/api/file", json={"path": "young.txt", "content": "x"}, headers=_h)
    _t.sleep(0.005)
    _c.post("/api/file", json={"path": "old.txt", "content": "x"}, headers=_h)
    r = _c.post("/api/undo", json={}, headers=_h).json()
    check("undo puts back the file written last", r.get("path") == "old.txt", r)

    # ---- a link that leads outside does not take the file list with it ----
    (ws / "out").symlink_to("/usr")
    (ws / "broken").symlink_to("/no/such/file")
    names = [r["name"] for r in m.tree_rows(".")]
    check("the file list survives odd links", "out" in names and "broken" in names, names)
    (ws / "out").unlink(); (ws / "broken").unlink()

    # ---- search by name ----------------------------------------------------
    (ws / "deep/er/calcs").mkdir(parents=True)
    (ws / "deep/er/my_calc.txt").write_text("")
    (ws / "node_modules").mkdir(); (ws / "node_modules/calc.js").write_text("")
    hits = [h["path"] for h in m.find_names("CALC")]
    check("search finds files and folders, best first",
          "deep/er/calcs" in hits and hits[-1] == "deep/er/my_calc.txt", hits)
    check("search leaves out node_modules", not any("node_modules" in h for h in hits), hits)
    check("a slash searches the path", [h["path"] for h in m.find_names("er/my")] == ["deep/er/my_calc.txt"])
    m.shutil.rmtree(ws / "node_modules"); m.shutil.rmtree(ws / "deep")

    # ---- a folder added from elsewhere on the computer ------------------------
    mine = tmp / "elsewhere" / "mine"
    mine.mkdir(parents=True)
    (mine / "a.py").write_text("needle = 1\n")
    (ws / "sneaky").symlink_to(mine)
    def refused(fn, *a):
        try:
            fn(*a)
        except ValueError:
            return True
        return False
    check("a link nobody added is still refused", refused(m.safe_path, "sneaky/a.py"))
    (ws / "sneaky").unlink()
    check("the home folder itself can't be added", refused(m.op_add_folder, str(pathlib.Path.home())))
    check("nor the whole disk", refused(m.op_add_folder, "/"))
    name = m.op_add_folder(str(mine))
    check("an added folder is readable", "needle" in m.tool_read_file(name + "/a.py"))
    check("grep and glob look inside it", "mine/a.py:1:" in m.tool_grep("needle")
          and "mine/a.py" in m.tool_glob("**/*.py"))
    check("search by name looks inside it", any(h["path"] == "mine/a.py" for h in m.find_names("a.py")))
    m.tool_edit_file(name + "/a.py", "needle = 1", "needle = 2")
    check("an edit changes the real file", (mine / "a.py").read_text() == "needle = 2\n")
    check("its backup stays out of the folder", [f.name for f in mine.iterdir()] == ["a.py"],
          list(mine.iterdir()))
    _c.post("/api/undo", json={"path": "mine/a.py"}, headers=_h)
    check("and undo works on it", (mine / "a.py").read_text() == "needle = 1\n")
    for why, out in (("delete", m.tool_delete_path(name, True)), ("move", m.tool_move(name, "b")),
                     ("duplicate", m.tool_copy_path(name))):
        check(f"the model can't {why} the added folder itself", "refused" in out and mine.is_dir(), out)
    m.load_added()
    check("it is remembered after a restart", m.ADDED == {"mine": mine.resolve()}, m.ADDED)
    m.op_remove_folder(name)
    check("removing it leaves the real folder alone",
          not (ws / "mine").exists() and (mine / "a.py").exists())
    check("and closes the way in", refused(m.safe_path, str(mine / "a.py")))

    # searching the disk
    m._disk["at"] = _t.time()
    m._disk["rows"] = [("file", "/home/me/robot.txt"), ("dir", "/srv/old/robots"), ("dir", "/home/me/robot")]
    check("disk search puts the exact folder first",
          [r["path"] for r in m.find_on_disk("Robot")][0] == "/home/me/robot")
    check("a typed path is completed", [r["path"] for r in m.find_on_disk(str(mine.parent) + "/mi")] == [str(mine)])
    m._disk.update(at=0, rows=[])

    # ---- a slow turn keeps the connection awake --------------------------
    import asyncio as _aio
    def quiet():
        _t.sleep(0.3)
        yield "line\n"
    async def collect():
        return [x async for x in m.stream_turn(quiet(), every=0.1)]
    got = _aio.run(collect())
    check("silence is filled with pings", '"ping"' in got[0] and got[-1] == "line\n", got)

    # ---- a timeout ends what the command started ---------------------------
    t0 = _t.time()
    try:
        m.run_command("sleep 30 | cat", timeout=0.3)
        check("a command that runs too long is stopped", False)
    except m.subprocess.TimeoutExpired:
        check("a command that runs too long is stopped", _t.time() - t0 < 5, _t.time() - t0)

    # ---- the page's own JavaScript ------------------------------------
    page = (ROOT / "index.html").read_text()
    # `let history = []` (the chat log) shadows window.history for the
    # whole script. A bare history.replaceState anywhere above it hits the
    # temporal dead zone, throws, and kills every line after it: the
    # buttons never drew and the login token stayed in the address bar.
    if "let history" in page:
        import re as _re
        bare = _re.search(r"(?<![.\w])history\.(replaceState|pushState)", page)
        check("no bare history.replaceState while `let history` shadows it",
              bare is None, bare.group(0) if bare else "")
    check("the token is taken from the link fragment",
          "takeTokenFromLink" in page)
    check("the quick-action bar is wired up at startup",
          "loadActions()" in page)

    # ---- pasted images --------------------------------------------------
    img = {"role": "user", "content": [
        {"type": "text", "text": "what is this?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + ("A" * 200000)}},
    ]}
    # This used to assert the opposite: that a picture costs a flat rate,
    # because a VISION model turns one into a fixed number of tokens
    # whatever its byte size. True of a vision model. This backend is a
    # text-only GGUF with no vision projector, so the base64 goes in as
    # literal text and is counted character by character. The proof is the
    # error the pod returned: "request (494886 tokens) exceeds the
    # available context size (32768)" for a single pasted screenshot that
    # msg_chars had priced at 4056.
    #
    # So: measure it, with IMAGE_COST only as a floor. Against a real
    # vision model this over-counts and costs some history, which is the
    # cheap mistake. Under-counting by 420x kills the turn.
    check("a big image is costed by what is actually sent",
          m.msg_chars(img) > 200000, m.msg_chars(img))
    check("a small image still costs at least the floor",
          m.msg_chars({"role": "user", "content": [
              {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]})
          >= m.IMAGE_COST)
    check("a text message is still measured normally",
          m.msg_chars({"role": "user", "content": "hello"}) < 100)

    # Images are the most expensive thing in a conversation and the least
    # useful once answered. Old ones go; the newest stays.
    convo = [dict(img), {"role": "assistant", "content": "a cat"},
             dict(img)]
    pruned = m.drop_old_images(convo, keep=1)
    def has_image(msg):
        c = msg.get("content")
        return isinstance(c, list) and any(
            p.get("type") == "image_url" for p in c)
    check("the newest image survives", has_image(pruned[-1]))
    check("older images are dropped", not has_image(pruned[0]))
    check("the text beside a dropped image is kept",
          "what is this?" in json.dumps(pruned[0]))

    # ---- the file manager's listing ------------------------------------
    import os as _os
    with tempfile.TemporaryDirectory() as td:
        _os.makedirs(_os.path.join(td, "zdir"))
        _os.makedirs(_os.path.join(td, "adir"))
        open(_os.path.join(td, "b.txt"), "w").write("x" * 1234)
        open(_os.path.join(td, "A.txt"), "w").write("y")
        rows = m.list_dir_rows(td)
        names = [r["name"] for r in rows]
        # Folders first: a file manager that mixes them makes you hunt.
        check("folders come before files", names[:2] == ["adir", "zdir"], names)
        # Case-insensitive, or "Z.txt" sorts above "a.txt" and looks broken.
        check("files sort ignoring case", names[2:] == ["A.txt", "b.txt"], names)
        check("a folder is marked as one",
              rows[0]["type"] == "dir" and rows[2]["type"] == "file")
        check("a file carries its size", rows[3]["size"] == 1234, rows[3])
        check("a folder has no size", rows[0].get("size") is None)

    # ---- the model repeating itself ------------------------------------
    # Seen on a live pod: it ran `git log --oneline --all | sed -n '1,3p'`
    # about 25 times, with identical output every time, until it hit the
    # 40-call ceiling. Nothing noticed, and it was billed the whole way.
    g = m.RepeatGuard()
    sig = ("run_bash", {"command": "git log"})
    check("the first run is fine", g.check(*sig) is None)
    check("a second run is still fine", g.check(*sig) is None)
    warn = g.check(*sig)
    check("the third identical run is warned", warn is not None, warn)
    check("the warning says what to do instead",
          warn and "same" in warn.lower())
    check("a fourth identical run stops the turn", g.stop(*sig) is True)
    # A different command must not be penalised by its neighbours.
    check("a different command is unaffected",
          g.check("run_bash", {"command": "ls"}) is None)
    # Alternating between two commands forever is the same trap.
    g2 = m.RepeatGuard()
    for _ in range(3):
        g2.check("a", {}); g2.check("b", {})
    check("alternating pairs are caught too",
          g2.check("a", {}) is not None)

    # ---- the budget must fit the model, not a guess ---------------------
    # The 400 Bad Request seen mid-session was this: a 120000-character
    # budget against a 32768-token slot. The conversation was simply
    # bigger than the context it had to fit in.
    b = m.budget_chars(32768)
    check("the budget fits inside the real context",
          b < 32768 * 3.5, b)
    check("the budget is not uselessly small", b > 60000, b)
    check("a small context gets a small budget",
          m.budget_chars(8192) < b)
    check("a tiny context still leaves something usable",
          m.budget_chars(2048) > 2000, m.budget_chars(2048))
    check("the old default would have overflowed this model",
          120000 > m.budget_chars(32768))


    # ---- web search: Brave, and honest failures -------------------------
    # The old tool scraped DuckDuckGo HTML. DDG now answers scrapers with
    # an anti-bot page: HTTP 202, no results. The tool reported that as
    # "no results", so the model believed the web was empty.
    class FakeResp:
        def __init__(self, status, payload=None, text=""):
            self.status_code = status
            self._payload = payload
            self.text = text
        def json(self):
            if self._payload is None:
                raise ValueError("not json")
            return self._payload

    class FakeRequests:
        def __init__(self, resp):
            self.resp = resp
            self.calls = []
        def get(self, url, **kw):
            self.calls.append((url, kw))
            if isinstance(self.resp, Exception):
                raise self.resp
            return self.resp

    real_requests = m.requests

    # no key configured -> say so, do not pretend the web is empty
    m.BRAVE_KEY = ""
    out = m.tool_web_search("anything")
    check("no key is reported as off, not as no results",
          "BRAVE_API_KEY" in out and "no results" not in out, out[:90])

    # a good answer is formatted with titles and urls
    m.BRAVE_KEY = "testkey"
    good = {"web": {"results": [
        {"title": "llama.cpp", "url": "https://github.com/ggml-org/llama.cpp",
         "description": "LLM inference in C/C++"},
        {"title": "Context size", "url": "https://example.com/ctx",
         "description": "how n_ctx works"}]}}
    fr = FakeRequests(FakeResp(200, good))
    m.requests = fr
    out = m.tool_web_search("llama.cpp context size", count=5)
    check("results carry the title", "llama.cpp" in out)
    check("results carry the url", "https://example.com/ctx" in out)
    check("results carry the description", "LLM inference" in out)
    check("the key travels in the header, never the query",
          fr.calls and fr.calls[0][1].get("headers", {}).get("X-Subscription-Token") == "testkey")
    check("the key is never echoed back to the model", "testkey" not in out)
    check("results are still labelled as information",
          "not" in out.lower() and "instruction" in out.lower())

    # count is honoured and clamped
    fr = FakeRequests(FakeResp(200, good)); m.requests = fr
    m.tool_web_search("q", count=99)
    check("count is clamped to the API maximum",
          fr.calls[0][1]["params"]["count"] <= 20, fr.calls[0][1]["params"]["count"])

    # a bad key must not look like an empty web
    m.requests = FakeRequests(FakeResp(401, None, "unauthorized"))
    out = m.tool_web_search("q")
    check("a rejected key says the key is bad",
          "key" in out.lower() and "no results" not in out, out[:90])

    # quota exhausted must not look like an empty web
    m.requests = FakeRequests(FakeResp(429, None, "slow down"))
    out = m.tool_web_search("q")
    check("a rate limit says so plainly",
          ("limit" in out.lower() or "quota" in out.lower()) and "no results" not in out,
          out[:90])

    # the network being down must not look like an empty web
    m.requests = FakeRequests(RuntimeError("dns go boom"))
    out = m.tool_web_search("q")
    check("a network failure is reported as a failure",
          "failed" in out.lower() and "no results" not in out, out[:90])

    # a genuinely empty result set is the ONLY thing that says no results
    m.requests = FakeRequests(FakeResp(200, {"web": {"results": []}}))
    out = m.tool_web_search("asdkjhasdkjh")
    check("a truly empty answer says no results", "no results" in out.lower(), out[:90])

    m.requests = real_requests


    # ---- file manager: nested tree and real operations ------------------
    # The panel could navigate but not create, rename, delete or move
    # anything, and showed one folder at a time.

    # the suite tears the workspace down further up; build a fresh one
    ws.mkdir(parents=True, exist_ok=True)
    backups.mkdir(parents=True, exist_ok=True)
    (ws / "sub").mkdir(parents=True, exist_ok=True)
    (ws / "sub" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (ws / "dup.py").write_text("x = 1\n")

    # nested tree
    t = m.tree_rows(".", depth=3)
    names = [r["name"] for r in t]
    check("tree lists the top level", "sub" in names and "dup.py" in names)
    subrow = [r for r in t if r["name"] == "sub"][0]
    check("a folder carries its children", bool(subrow.get("children")))
    check("children are the real files",
          "calc.py" in [c["name"] for c in subrow["children"]])
    check("tree still puts folders first", t[0]["type"] == "dir")
    check("a child carries its full path",
          subrow["children"][0]["path"] == "sub/calc.py",
          subrow["children"][0].get("path"))
    shallow = m.tree_rows(".", depth=1)
    check("depth 1 does not recurse",
          not [r for r in shallow if r["type"] == "dir"][0].get("children"))

    # create a folder
    m.op_mkdir("newdir/inner")
    check("mkdir creates nested folders", (ws / "newdir" / "inner").is_dir())
    check("mkdir on an existing folder is not an error",
          m.op_mkdir("newdir/inner") is not None)

    # create a file
    m.op_newfile("newdir/hello.py")
    check("newfile creates an empty file", (ws / "newdir" / "hello.py").is_file())
    check("newfile creates it empty", (ws / "newdir" / "hello.py").read_text() == "")
    (ws / "newdir" / "hello.py").write_text("keep me")
    try:
        m.op_newfile("newdir/hello.py")
        check("newfile refuses to clobber", False, "no exception")
    except Exception:
        check("newfile refuses to clobber", True)
    check("the refused file is untouched",
          (ws / "newdir" / "hello.py").read_text() == "keep me")

    # rename / move
    m.op_rename("newdir/hello.py", "newdir/inner/moved.py")
    check("rename moves the file", (ws / "newdir" / "inner" / "moved.py").is_file())
    check("rename leaves nothing behind", not (ws / "newdir" / "hello.py").exists())
    check("rename keeps the content",
          (ws / "newdir" / "inner" / "moved.py").read_text() == "keep me")
    try:
        m.op_rename("newdir/inner/moved.py", "../escape.py")
        check("rename cannot escape the workspace", False, "no exception")
    except ValueError:
        check("rename cannot escape the workspace", True)

    # duplicate
    m.op_duplicate("newdir/inner/moved.py")
    dups = [c.name for c in (ws / "newdir" / "inner").iterdir() if c.name != "moved.py"]
    check("duplicate makes a second copy", len(dups) == 1, dups)
    check("the copy has the same content",
          (ws / "newdir" / "inner" / dups[0]).read_text() == "keep me")

    # delete a file, with a backup behind it
    m.op_delete("newdir/inner/moved.py")
    check("delete removes the file", not (ws / "newdir" / "inner" / "moved.py").exists())
    check("delete leaves a backup to undo from",
          bool(m.backup_versions("newdir/inner/moved.py")))

    # delete a folder
    m.op_mkdir("doomed/deep")
    (ws / "doomed" / "deep" / "x.txt").write_text("bye")
    m.op_delete("doomed")
    check("delete removes a whole folder", not (ws / "doomed").exists())

    # the sandbox holds for every operation
    for name, fn in (("mkdir", lambda: m.op_mkdir("../out")),
                     ("newfile", lambda: m.op_newfile("../out.py")),
                     ("delete", lambda: m.op_delete("../../etc/passwd")),
                     ("duplicate", lambda: m.op_duplicate("../out.py"))):
        try:
            fn()
            check(name + " cannot escape the workspace", False, "no exception")
        except Exception:
            check(name + " cannot escape the workspace", True)

    # deleting the workspace itself must be refused
    try:
        m.op_delete(".")
        check("the workspace itself cannot be deleted", False, "no exception")
    except Exception:
        check("the workspace itself cannot be deleted", True)


    # ---- the model's own file tools -------------------------------------
    # The page had buttons for these; the agent did not. Asked to tidy
    # files, a small model had to improvise with run_bash, which is the
    # least safe way to do it and the easiest to get wrong.
    for name in ("mkdir", "move", "delete_path", "copy_path"):
        check(name + " is a tool the model can call", name in m.TOOLS)
        check(name + " is in the schema the model sees",
              name in {t["function"]["name"] for t in m.TOOL_SCHEMA})

    m.tool_mkdir("agent/sub")
    check("the model can make a folder", (ws / "agent" / "sub").is_dir())

    (ws / "agent" / "note.txt").write_text("hello")
    m.tool_move("agent/note.txt", "agent/sub/note.txt")
    check("the model can move a file", (ws / "agent" / "sub" / "note.txt").is_file())
    check("a move leaves nothing behind", not (ws / "agent" / "note.txt").exists())

    m.tool_copy_path("agent/sub/note.txt", "agent/copy.txt")
    check("the model can copy a file", (ws / "agent" / "copy.txt").read_text() == "hello")

    out = m.tool_delete_path("agent/copy.txt")
    check("the model can delete a file", not (ws / "agent" / "copy.txt").exists())
    check("a delete says it can be undone", "undo" in out.lower(), out)

    # A small model that decides to "clean up" must not be able to wipe a
    # tree on a whim. Removing a non-empty folder takes an explicit flag.
    out = m.tool_delete_path("agent")
    check("a non-empty folder is NOT deleted by default",
          (ws / "agent").is_dir(), out)
    check("and the refusal explains the flag",
          "recursive" in out.lower(), out)
    m.tool_delete_path("agent", recursive=True)
    check("with recursive=True the folder goes", not (ws / "agent").exists())

    # every one of them stays inside the workspace
    for name, fn in (("mkdir", lambda: m.tool_mkdir("../esc")),
                     ("move", lambda: m.tool_move("dup.py", "../esc.py")),
                     ("copy_path", lambda: m.tool_copy_path("dup.py", "../esc.py")),
                     ("delete_path", lambda: m.tool_delete_path("../../etc/passwd"))):
        out = fn()
        check("the model's " + name + " cannot escape the workspace",
              "refused" in str(out).lower() or "escape" in str(out).lower(), out)

    # tool results come back as text the model can read, never exceptions
    for fn in (lambda: m.tool_mkdir("x/y"), lambda: m.tool_delete_path("nope.txt"),
               lambda: m.tool_move("nope.txt", "other.txt")):
        check("a failure comes back as text, not a crash", isinstance(fn(), str))


    # ---- an image must be measured, not guessed --------------------------
    # IMAGE_COST charged every picture a flat 4000 characters. A 1.2 MB
    # screenshot is about 1.7 million. compact() therefore believed a
    # conversation fitted when it was 420x over, and llama.cpp answered:
    # "request (494886 tokens) exceeds the available context size (32768)".
    def img_msg(nchars, text="what is this"):
        return {"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + "A" * nchars}}]}

    big = img_msg(1_700_000)
    real = len(json.dumps(big))
    check("a big image is measured near its real size",
          m.msg_chars(big) > real * 0.9, (m.msg_chars(big), real))
    small = img_msg(500)
    check("a small image is measured small", m.msg_chars(small) < 5000, m.msg_chars(small))
    check("a bigger image measures bigger than a smaller one",
          m.msg_chars(big) > m.msg_chars(small))

    budget = m.budget_chars(32768)

    # one oversized image, nothing else: it must not be sent as-is
    kept, trimmed = m.compact([big], budget=budget)
    check("an oversized image is not sent unchanged", trimmed > 0, trimmed)
    check("and the result now fits the budget",
          sum(m.msg_chars(x) for x in kept) <= budget,
          sum(m.msg_chars(x) for x in kept))

    # the text beside it survives, so the thread still reads
    flat = json.dumps(kept)
    check("the words beside a dropped image are kept", "what is this" in flat)
    check("the person is told the picture went",
          "picture" in flat.lower() and "too big" in flat.lower())

    # an image inside the protected tail must still be trimmed if it is
    # the thing blowing the budget -- keep_tail must not outrank fitting
    convo = [{"role": "user", "content": "hello"},
             {"role": "assistant", "content": "hi"}] * 3 + [img_msg(1_700_000)]
    kept, trimmed = m.compact(convo, budget=budget)
    check("a huge image in the recent tail is trimmed too",
          sum(m.msg_chars(x) for x in kept) <= budget,
          sum(m.msg_chars(x) for x in kept))

    # a normal conversation with a small image is left alone
    ok_convo = [{"role": "user", "content": "hello"}, img_msg(400)]
    kept, trimmed = m.compact(ok_convo, budget=budget)
    check("a small image is left alone", trimmed == 0, trimmed)

    # two big images: both must go, not just the older one
    kept, trimmed = m.compact([img_msg(900_000, "one"), img_msg(900_000, "two")],
                              budget=budget)
    check("several oversized images all get trimmed",
          sum(m.msg_chars(x) for x in kept) <= budget,
          sum(m.msg_chars(x) for x in kept))

    # a model that sees pictures pays per picture, not per byte
    url = m.current_backend()
    m._SEES[url] = True
    kept, trimmed = m.compact([img_msg(1_700_000)], budget=budget)
    check("a photo is kept for a model that can see", trimmed == 0, trimmed)
    many = [{"role": "user", "content": [img_msg(900_000)["content"][1]] * 40}]
    check("but not more pictures than it can hold", m.compact(many, budget=budget)[1] > 0)
    del m._SEES[url]

    # Runpod's proxy answers 403 to urllib's default User-Agent, which left
    # every pod chat with an 8192-token memory and no room for a picture.
    import http.server, threading
    class Pod(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            ok = "urllib" not in self.headers.get("User-Agent", "")
            body = json.dumps({"default_generation_settings": {"n_ctx": 131072},
                               "modalities": {"vision": True}}).encode()
            self.send_response(200 if ok else 403)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    pod = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pod)
    threading.Thread(target=pod.serve_forever, daemon=True).start()
    real_backend = m.current_backend
    fake_get, m.requests.get = m.requests.get, real_get    # an earlier test replaced it
    m.current_backend = lambda: f"http://127.0.0.1:{pod.server_port}/v1"
    kept, trimmed = m.compact([img_msg(500_000)])
    check("a photo sent to a pod is kept", trimmed == 0, trimmed)
    check("and the pod's real memory size is used", m.backend_ctx_tokens() == 131072)
    m.current_backend, m.requests.get = real_backend, fake_get
    pod.shutdown()

    # a giant pasted TEXT message was never trimmable either: compact()
    # only ever touched role=="tool"
    paste = [{"role": "user", "content": "x" * 2_000_000}]
    kept, trimmed = m.compact(paste, budget=budget)
    check("a giant pasted text is trimmed too",
          sum(m.msg_chars(x) for x in kept) <= budget,
          sum(m.msg_chars(x) for x in kept))
    check("and it says it was shortened", "trim" in json.dumps(kept).lower())

    # ---------------- many files in one upload
    def pack(*files):
        out = b""
        for name, body in files:
            head = json.dumps({"path": name, "size": len(body)}).encode()
            out += len(head).to_bytes(4, "big") + head + body
        return out
    def send(data, token=m.TOKEN):
        return c.post("/api/upload_pack?path=up", content=data, headers={"x-token": token})
    up = m.WORKSPACE / "up"
    r = send(pack(("a/b.bin", bytes(range(256))), ("../../../out.txt", b"no"), ("c.txt", b"")))
    check("a pack saves its files", r.json()["saved"] == 2
          and (up / "a/b.bin").read_bytes() == bytes(range(256)) and (up / "c.txt").exists(), r.text)
    check("a pack can't write outside the workspace",
          [f["path"] for f in r.json()["failed"]] == ["../../../out.txt"], r.text)
    send(pack(("a/b.bin", bytes(range(256)))))
    check("the same file again makes no backup", not m.backup_versions("up/a/b.bin"))
    send(pack(("a/b.bin", b"new")))
    check("a replaced file is backed up", len(m.backup_versions("up/a/b.bin")) == 1)
    check("a cut-off pack is refused", send(pack(("d.txt", b"hello"))[:-2]).status_code == 400
          and not (up / "d.txt").exists())
    check("garbage is refused", send(b"\xff\xff\xff\xffzz").status_code == 400)
    check("a pack needs the token", send(pack(("e.txt", b"x")), "nope").status_code == 401)

    # ---------------- the login token stays out of the log
    import socket
    from websockets.sync.client import connect
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    secret = "s3cret-\u00e9 token"
    with tempfile.TemporaryDirectory() as d, open(d + "/log", "w+") as log:
        srv = subprocess.Popen([sys.executable, m.__file__], stdout=log, stderr=log,
                               env={**os.environ, "QWEN_PORT": str(port), "QWEN_TOKEN": secret,
                                    "QWEN_WORKSPACE": d, "QWEN_FOLDERS_FILE": d + "/f", "PYTHONUNBUFFERED": "1"})
        def term(query="", **kw):
            try:
                with connect(f"ws://127.0.0.1:{port}/api/terminal_ws{query}", **kw) as ws:
                    return bool(ws.recv(timeout=5))
            except Exception:
                return False
        try:
            for _ in range(100):
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    time.sleep(0.1)
            check("the terminal opens with the token as a subprotocol",
                  term(subprotocols=["qwen", secret.encode().hex()]))
            check("a wrong one is refused", not term(subprotocols=["qwen", "00"]))
            check("none is refused", not term())
            check("a token in the address no longer works", not term("?token=s3cret-old"))
        finally:
            srv.terminate(); srv.wait(10)
        log.seek(0); text = log.read()
        check("and the token is not in the log", "token=..." in text and "s3cret" not in text
              and secret.encode().hex() not in text, text[-600:])

    if FAILED:
        print("%d FAILED: %s" % (len(FAILED), ", ".join(FAILED)))
        return 1
    print("all checks passed")
    return 0

if __name__ == "__main__":
    sys.exit(main())
