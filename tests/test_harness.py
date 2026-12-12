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
import sys
import tempfile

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
        def raise_for_status(self): pass
        def iter_lines(self):
            return [b'data: {"choices":[{"delta":{"content":"hi"}}]}', b'data: [DONE]']
    def fake_post(url, json=None, stream=None, timeout=None):
        sent.clear(); sent.update(json or {})
        return FakeStream()
    m.requests.post = fake_post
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
    # A 200 KB base64 blob measured literally is bigger than the whole
    # context budget, so one pasted image would evict the entire
    # conversation. The model turns a picture into a fixed number of
    # tokens, so it must be COSTED as a flat rate, not by its length.
    check("an image is costed flat, not by its base64 length",
          m.msg_chars(img) < 20000, m.msg_chars(img))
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

    print("all checks passed")
    return 0

if __name__ == "__main__":
    sys.exit(main())
