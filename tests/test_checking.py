#!/usr/bin/env python3
"""
Tests for how the agent checks its own work and how files are protected.
No model needed: each reply is scripted.

    .venv/bin/python tests/test_checking.py
"""
import importlib.util
import json
import os
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="qwen-checking-"))
WS = TMP / "home" / "ws"            # its parent stands for the rest of the computer
WS.mkdir(parents=True)
os.environ.update(QWEN_WORKSPACE=str(WS), QWEN_BACKUP_DIR=str(TMP / "backups"),
                  QWEN_TOKEN="testtoken", QWEN_FOLDERS_FILE=str(TMP / "folders.json"),
                  QWEN_BACKEND_FILE=str(TMP / "backend"), QWEN_BASE_URL="http://127.0.0.1:1/v1")
spec = importlib.util.spec_from_file_location("srv", ROOT / "server.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import harness
from fastapi.testclient import TestClient

client = TestClient(m.app)
FAILED = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def project(files):
    for p in WS.iterdir():
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    for name, text in files.items():
        (WS / name).parent.mkdir(parents=True, exist_ok=True)
        (WS / name).write_text(text)


def say(text):
    return {"role": "assistant", "content": text}


def use(tool, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{id(args)}", "type": "function",
         "function": {"name": tool, "arguments": json.dumps(args)}}]}


def reply(*script):
    """Send a message to a model that answers with script. Returns (events,
    what the model was sent each time)."""
    sent, left = [], list(script)

    def fake(messages, thinking=None):
        sent.append(json.loads(json.dumps(messages)))
        yield ("final", json.loads(json.dumps(left.pop(0) if left else say("(script over)"))))
    m.stream_completion = fake
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "fix it"}]},
                    headers={"x-token": m.TOKEN})
    return [json.loads(l) for l in r.text.strip().splitlines()], sent


def verdict(events):
    return next(((e["ok"], e["note"]) for e in events if e["type"] == "check"), None)


def tools(events):
    return [e["tool"] for e in events if e["type"] == "tool"]


BAD = "def add(a, b):\n    return a - b\n"
TEST = ("import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n"
        "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n")
WRONG = use("edit_file", path="calc.py", old_text="a - b", new_text="a * b")
RIGHT = use("edit_file", path="calc.py", old_text="a - b", new_text="a + b")
THEN_RIGHT = use("edit_file", path="calc.py", old_text="a * b", new_text="a + b")

# ------------------------------------------------ sent back until it works
project({"calc.py": BAD, "test_calc.py": TEST})
ev, sent = reply(WRONG, say("Done!"), THEN_RIGHT, say("Now it works."))
check("a wrong fix is tested without being asked", tools(ev) ==
      ["edit_file", "run_tests", "edit_file", "run_tests"], tools(ev))
check("the model is shown the failure", "6 != 5" in sent[2][-1]["content"], sent[2][-1])
check("it ends when the tests pass, with no extra reply", len(sent) == 4, len(sent))
check("the person is told it passed", verdict(ev)[0] is True, verdict(ev))
done = ev[-1]
check("the reply ends with done", done["type"] == "done")
ids = {c["id"] for x in done["messages"] for c in x.get("tool_calls") or []}
check("every added call has its answer",
      ids == {x["tool_call_id"] for x in done["messages"] if x["role"] == "tool"})
check("nothing is put in the person's mouth",
      [x["content"] for x in done["messages"] if x["role"] == "user"] == ["fix it"])

project({"calc.py": BAD, "test_calc.py": TEST})
ev, sent = reply(WRONG, say("Done!"), say("Really done!"), say("Still done!"), say("x"))
check("a model that gives up is let go", len(sent) == 4, len(sent))
check("and the person is told it fails, whatever it claims",
      verdict(ev)[0] is False and "still fails" in verdict(ev)[1], verdict(ev))

project({"calc.py": BAD, "test_calc.py": TEST})
ev, sent = reply(RIGHT, use("run_tests"), say("Fixed."))
check("tests it ran itself are not run again", tools(ev) == ["edit_file", "run_tests"], tools(ev))
ev, sent = reply(say("Hello."))
check("a question runs nothing", tools(ev) == [] and verdict(ev) is None)
ev, sent = reply(use("write_file", path="notes.md", content="hi"), say("ok"))
check("a change that is not code runs nothing", tools(ev) == ["write_file"] and verdict(ev) is None)

project({"calc.py": BAD, "test_calc.py": TEST})
ev, sent = reply(use("read_file", path="test_calc.py"),
                 use("edit_file", path="test_calc.py", old_text="5)", new_text="-1)"), say("Fixed."))
check("editing a test to pass is pointed out", "test_calc.py" in verdict(ev)[1], verdict(ev))
ev, sent = reply(use("write_file", path="test_new.py", content=TEST), say("Added a test."))
check("adding a test is not", "changed tests" not in verdict(ev)[1], verdict(ev))

project({"calc.py": BAD, "test_calc.py": TEST})
ev, sent = reply(use("run_bash", command="sed -i 's/a - b/a * b/' calc.py"), say("Done."))
check("a change made by a command is tested too", tools(ev)[:2] == ["run_bash", "run_tests"], tools(ev))

project({"calc.py": BAD})
ev, sent = reply(RIGHT, say("Done."), use("run_bash", command="python3 -c 'import calc; print(calc.add(2,3))'"),
                 say("It prints 5."))
check("with no tests it is asked to run the code", "no tests found" in sent[2][-1]["content"]
      and "have not run anything" in sent[2][-1]["content"], sent[2][-1])
check("and is asked only once", len(sent) == 4, len(sent))
check("and the person is told it was not tested", verdict(ev)[0] is None, verdict(ev))

project({"calc.py": BAD, "test_calc.py": TEST})
m.VERIFY = False
ev, sent = reply(WRONG, say("Done."))
m.VERIFY = True
check("it can be turned off", tools(ev) == ["edit_file"], tools(ev))

m.TEST_TIMEOUT = 2
project({"calc.py": "def add(a, b):\n    return a - b\n", "test_calc.py": TEST})
ev, sent = reply(use("edit_file", path="calc.py", old_text="return a - b", new_text="while True: pass"), say("Done."))
check("an endless loop counts as a failure", "Still running after 2 seconds" in sent[2][-1]["content"]
      and verdict(ev)[0] is False, sent[2][-1])
m.TEST_TIMEOUT = 300

project({"calc.py": BAD, "test_calc.py": TEST})
ev, _ = reply(use("run_tests"), RIGHT, say("Done."))
check("a quick fix of the same length is really tested", verdict(ev)[0] is True, verdict(ev))

# ------------------------------------------------ edit, test, edit, test
project({"calc.py": "x = 0\n", "test_calc.py": TEST})
steps = []
for n in range(6):
    steps += [use("edit_file", path="calc.py", old_text=f"x = {n}", new_text=f"x = {n + 1}"), use("run_tests")]
ev, sent = reply(*steps, say("I could not fix it."))
check("testing after each change is not mistaken for a loop",
      tools(ev).count("run_tests") >= 6 and not any(e["type"] == "limit" for e in ev), tools(ev))
ev, sent = reply(*[use("run_tests")] * 6)
check("testing over and over with no change still is", any(e["type"] == "limit" for e in ev), tools(ev))

# ------------------------------------------------ undo for commands
project({"keep.txt": "precious", "sub/a.py": "a = 1\n", "same.txt": "same"})
ev, _ = reply(use("run_bash", command="rm -r keep.txt sub; touch same.txt"), say("Cleaned."))
result = next(e["result"] for e in ev if e["type"] == "tool")
check("the model is told what its command deleted", "deleted 2 file(s)" in result, result)
for path, text in (("keep.txt", "precious"), ("sub/a.py", "a = 1\n")):
    r = client.post("/api/undo", json={"path": path}, headers={"x-token": m.TOKEN}).json()
    check(f"undo brings back {path}", r["ok"] and (WS / path).read_text() == text, r)
check("a file that was only touched is not in undo", not m.backup_versions("same.txt"))
reply(use("run_bash", command="echo one > keep.txt"), use("run_bash", command="echo two > keep.txt"), say("ok"))
client.post("/api/undo", json={"path": "keep.txt"}, headers={"x-token": m.TOKEN})
check("undo steps back one command at a time", (WS / "keep.txt").read_text() == "one\n")
client.post("/api/undo", json={"path": "keep.txt"}, headers={"x-token": m.TOKEN})
check("and then another", (WS / "keep.txt").read_text() == "precious")

mine = TMP / "mine"
mine.mkdir()
(mine / "song.txt").write_text("la")
m.op_add_folder(str(mine))
reply(use("run_bash", command="rm mine/song.txt"), say("ok"))
r = client.post("/api/undo", json={"path": "mine/song.txt"}, headers={"x-token": m.TOKEN}).json()
check("undo covers a folder that was added", r["ok"] and (mine / "song.txt").read_text() == "la", r)

limit, harness.Snapshots.FILES_MAX = harness.Snapshots.FILES_MAX, 1
ev, _ = reply(use("run_bash", command="echo still runs"), say("ok"))
check("a folder too big to copy still works, and the person is told",
      "still runs" in str(ev) and "Undo does not cover" in verdict(ev)[1], verdict(ev))
harness.Snapshots.FILES_MAX = limit
m._SNAP_OFF = (None, 0, "")

# ------------------------------------------------ commands stay in the folder
if m.confinement():
    os.environ["HOME"] = str(TMP / "home")
    outside = WS.parent / "diary.txt"
    outside.write_text("mine")
    # /tmp is open to commands, and this test lives in it, so close this part.
    real = harness.confined
    harness.confined = lambda ws, others=(), keep=(): (
        lambda a: a and a[:-2] + ["--ro-bind", str(WS.parent), str(WS.parent),
                                  "--bind", str(WS), str(WS)] + a[-2:])(real(ws, others, keep))
    out = m.tool_run_bash("rm -f ../diary.txt; echo no > ../new.txt; cat ../diary.txt; echo ok > in.txt")
    check("a command cannot delete a file outside", outside.read_text() == "mine", out)
    check("or make one", not (WS.parent / "new.txt").exists())
    check("but can read outside and write inside", "mine" in out and (WS / "in.txt").exists(), out)
    harness.confined = real
    m.tool_run_bash(f"rm -rf {m.BACKUP_ROOT}/*")
    check("a command cannot delete the undo copies", any(m.BACKUP_DIR.rglob("*")))
    check("the person's own commands are not held in", m.run_fixed(f"touch {m.BACKUP_ROOT}/x") == "(exit 0, no output)")
elif os.environ.get("NEED_BWRAP"):
    check("bwrap works here", False)
else:
    print("SKIP  commands kept inside the folder: bwrap does not work on this computer")

# ------------------------------------------------ finding the tests
CASES = [
    ("unittest in tests/", {"tests/test_a.py": TEST, "a.py": ""}, ["a.py"], "python3 -m"),
    ("a test script", {"tests/test_a.py": "if __name__ == '__main__': pass", "a.py": ""}, ["a.py"],
     "python3 tests/test_a.py"),
    ("npm", {"package.json": '{"scripts":{"test":"node t.js"}}', "a.js": ""}, ["a.js"], "CI=1 npm test --silent"),
    ("npm's placeholder", {"package.json": '{"scripts":{"test":"echo \\"Error: no test specified\\" && exit 1"}}'}, ["a.js"], ""),
    ("make", {"Makefile": "all:\n\techo\ntest: all\n\t./t\n"}, ["a.cpp"], "make test"),
    ("a project in a subfolder", {"repo/tests/test_a.py": TEST, "repo/src/a.py": ""}, ["repo/src/a.py"], "(cd repo && python3 -m"),
    ("the changed language first", {"tests/test_a.py": TEST, "web/package.json": '{"scripts":{"test":"x"}}', "web/a.ts": ""},
     ["web/a.ts"], "(cd web && CI=1 npm"),
    ("nothing changed yet", {"repo/Makefile": "test:\n\ttrue\n"}, [], "(cd repo && make test)"),
    ("no tests", {"a.py": ""}, ["a.py"], ""),
]
for name, files, changed, want in CASES:
    project(files)
    got = harness.find_check(WS, changed)[0]
    check(f"finds the tests: {name}", got.startswith(want) and bool(got) == bool(want), got)
project({"test_a.py": "import pytest\ndef test_a(): pass\n"})
real, harness._has_pytest = harness._has_pytest, lambda py: False
check("says so when pytest is missing", "not installed" in harness.find_check(WS, ["test_a.py"])[1])
harness._has_pytest = real

check("no tests collected is not a pass", harness.judge(5, "\nno tests ran in 0.01s") is None
      and harness.judge(0, "Ran 0 tests in 0.0s\n\nOK") is None)
check("passing is a pass", harness.judge(0, "Ran 3 tests in 0.0s\n\nOK") is True)
long = "\n".join(["ok %d" % i for i in range(5000)] + ["AssertionError: 6 != 5"] + ["ok %d" % i for i in range(5000)])
cut = harness.trim_output(long)
check("long test output keeps the failure", "6 != 5" in cut and len(cut) < 13000, len(cut))

# ------------------------------------------------ the model breaking down
class Broken:
    status_code = 200

    def __init__(self, deltas):
        self.deltas = deltas

    def iter_lines(self):
        for d in self.deltas:
            yield b"data: " + json.dumps({"choices": [{"delta": d}]}).encode()


def stops(deltas):
    try:
        list(m._read_completion(Broken(deltas)))
        return False
    except RuntimeError:
        return True


check("endless slashes are stopped", stops([{"content": "//"}] * 1000))
check("also inside a file being written",
      stops([{"tool_calls": [{"index": 0, "function": {"arguments": "////"}}]}] * 500))
check("a banner comment is not", not stops([{"content": "/" * 120 + "\n"}] * 50))
check("a long conversation is kept when the model can hold it",
      m.compact([{"role": "user", "content": "x"}, {"role": "tool", "content": "y" * 200_000}] + [say("z")] * 12,
                budget=min(m.CTX_CHARS, m.budget_chars(131072)))[1] == 0)

m._drop_snaps()
shutil.rmtree(TMP, ignore_errors=True)
print("%d FAILED: %s" % (len(FAILED), ", ".join(FAILED)) if FAILED else "all checks passed")
sys.exit(bool(FAILED))
