#!/usr/bin/env python3
"""
Tests for the command-line tool. The real server runs on a local port with a
stubbed model, and cli.py talks to it over HTTP. Run it with the server's venv:

    .venv/bin/python tests/test_cli.py

Prints one line per check and exits non-zero if anything fails.
"""
import builtins
import contextlib
import importlib.util
import io
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILED = []

def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (("  -> " + str(detail)) if not ok else ""))
    if not ok:
        FAILED.append(name)

def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def start_server(app):
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
    deadline = time.time() + 10
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.02)
    return server, "http://127.0.0.1:%d" % sock.getsockname()[1]

def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="qwen-cli-test-"))
    (tmp / "ws").mkdir()
    (tmp / "ws" / "a.txt").write_text("hello from a file\n")
    os.environ["QWEN_WORKSPACE"] = str(tmp / "ws")
    os.environ["QWEN_BACKUP_DIR"] = str(tmp / "backups")
    # never the real ones: these tests must not reach the person's pod
    os.environ["QWEN_BACKEND_FILE"] = str(tmp / "backend")
    os.environ["QWEN_FOLDERS_FILE"] = str(tmp / "folders.json")
    os.environ["QWEN_BASE_URL"] = "http://127.0.0.1:1/v1"
    os.environ["QWEN_TOKEN"] = "testtoken"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
    srv = load("srv", "server.py")
    server, os.environ["QWEN_SERVER"] = start_server(srv.app)
    cli = load("cli", "cli.py")

    system = []    # the system prompt of the latest call
    seen = []      # what the model was sent on each call, minus the system prompt

    def model(messages, thinking=None):
        system[:] = [messages[0]["content"]]
        seen.append([dict(m) for m in messages[1:]])
        last = messages[-1]
        said = last["content"]
        if said == "boom":
            raise RuntimeError("backend fell over")
        if said == "read it":
            yield ("final", {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {
                    "name": "read_file", "arguments": '{"path": "a.txt"}'}}]})
            return
        if said == "stall" or said.startswith("You stopped after thinking"):
            yield ("final", {"role": "assistant", "content": "", "_thought_chars": 9})
            return
        reply = "file read" if last["role"] == "tool" else "reply to " + said
        yield ("text", reply)
        yield ("final", {"role": "assistant", "content": reply})
    srv.stream_completion = model

    def chat(*lines):
        """Type these lines into an interactive chat; returns what it printed."""
        seen.clear()
        typed = iter(lines)
        def fake_input(prompt=""):
            try:
                line = next(typed)
            except StopIteration:
                raise EOFError
            if callable(line):
                line = line()
            return line
        out = io.StringIO()
        real_input = builtins.input
        builtins.input = fake_input
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    cli.cmd_chat(types.SimpleNamespace(
                        prompt=None, interactive=True, thinking=False))
                except SystemExit:
                    print("<<chat exited>>")
        finally:
            builtins.input = real_input
        return out.getvalue()

    def contents(call):
        return [m["content"] for m in call]

    # ---------------- memory
    out = chat("one", "two", "three", "quit")
    check("replies are printed", "reply to three" in out, out)
    check("the first turn sends only the first message", contents(seen[0]) == ["one"], seen[0])
    check("later turns send the whole conversation",
          contents(seen[-1]) == ["one", "reply to one", "two", "reply to two", "three"], seen[-1])
    check("roles alternate",
          [m["role"] for m in seen[-1]] == ["user", "assistant", "user", "assistant", "user"],
          seen[-1])

    chat("fresh", "quit")
    check("a new chat starts empty", contents(seen[0]) == ["fresh"], seen[0])

    chat("read it", "what did it say", "quit")
    tools = [m for m in seen[-1] if m["role"] == "tool"]
    check("tool results are remembered",
          len(tools) == 1 and "hello from a file" in tools[0]["content"], seen[-1])
    check("with the tool call they answer",
          any(m.get("tool_calls") for m in seen[-1]), seen[-1])

    # ---------------- turns that fail
    good = ["one", "reply to one", "after"]
    out = chat("one", "boom", "after", "quit")
    check("a server error is shown", "backend fell over" in out, out)
    check("a failed turn is left out of the history", contents(seen[-1]) == good, seen[-1])

    def interrupted():
        """The next reply is cut by Ctrl-C after some of it has been printed."""
        def ctrl_c(*args, **kw):
            builtins.print(*args, **kw)
            if args and args[0] == "reply to slow":
                del cli.print
                raise KeyboardInterrupt
        cli.print = ctrl_c
        return "slow"
    out = chat("one", interrupted, "after", "quit")
    check("Ctrl-C mid-reply keeps the chat and its earlier history",
          contents(seen[-1]) == good, (seen[-1], out))

    def dropped():
        """The next connection ends before the server says it is done."""
        real = cli.api_stream
        def once(endpoint, data=None):
            cli.api_stream = real
            return types.SimpleNamespace(
                iter_lines=lambda: iter([b'{"type": "text", "delta": "half"}']),
                close=lambda: None)
        cli.api_stream = once
        return "lost"
    out = chat("one", dropped, "after", "quit")
    check("a reply cut short is left out of the history", contents(seen[-1]) == good, seen[-1])
    check("and the person is told", "before the reply finished" in out, out)

    def unreachable():
        real = cli.QWEN_SERVER
        cli.QWEN_SERVER = "http://127.0.0.1:1"
        def back():
            cli.QWEN_SERVER = real
            return "after"
        lines_after.append(back)
        return "nobody home"
    lines_after = []
    out = chat("one", unreachable, lambda: lines_after[0](), "quit")
    check("an unreachable server does not end the chat or lose its history",
          contents(seen[-1]) == good, (seen[-1], out))

    out = chat("one")
    check("end of input ends the chat", "Chat session ended" in out, out)

    # ---------------- the rest of the stream
    out = chat("stall", "quit")
    check("a stalled model is reported, not silent", "no answer" in out, out)

    steps = srv.MAX_STEPS
    srv.MAX_STEPS = 1
    out = chat("read it", "quit")
    srv.MAX_STEPS = steps
    check("hitting the step limit is reported", "Stopped after 1 tool calls" in out, out)

    # ---------------- single prompt
    seen.clear()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.cmd_chat(types.SimpleNamespace(prompt="just once", interactive=False, thinking=False))
    check("a single prompt still works",
          "reply to just once" in out.getvalue() and contents(seen[0]) == ["just once"],
          out.getvalue())

    srv.PRIVATE = True
    with contextlib.redirect_stdout(io.StringIO()):
        cli.cmd_chat(types.SimpleNamespace(prompt="hi", interactive=False, thinking=False))
    srv.PRIVATE = False
    check("on a local folder the model is told where it is, and not to commit unasked",
          str(tmp / "ws") in system[0] and "Do not commit" in system[0], system[0][-600:])

    # ---------------- files and shell, run the way a person runs them
    ws = tmp / "ws"

    def run(*args):
        p = subprocess.run([sys.executable, str(ROOT / "cli.py"), *args],
                           capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    (ws / "src").mkdir()
    (ws / "src" / "app.py").write_text("print('hi')\n")
    code, out, err = run("file", "list")
    check("file list shows files inside folders",
          code == 0 and "a.txt" in out and "app.py" in out, (code, out, err))

    code, out, err = run("file", "read", "--path", "a.txt")
    check("file read prints the file", code == 0 and "hello from a file" in out, (code, out, err))
    code, out, err = run("file", "read", "--path", "gone.txt")
    check("reading a missing file is an error", code == 1 and "gone.txt" in err, (code, out, err))

    odd = "src/r&d #1.txt"
    code, out, err = run("file", "write", "--path", odd, "--content", "caf\u00e9")
    check("file write saves and says so",
          code == 0 and "Written" in out and (ws / odd).read_text(encoding="utf-8") == "caf\u00e9",
          (code, out, err))
    code, out, err = run("file", "read", "--path", odd)
    check("names with & and # can be read", code == 0 and "caf\u00e9" in out, (code, out, err))
    (ws / "a&b").mkdir()
    (ws / "a&b" / "inner.txt").write_text("x")
    code, out, err = run("file", "list", "--path", "a&b")
    check("and listed", code == 0 and "inner.txt" in out, (code, out, err))

    (tmp / "local.txt").write_text("from my computer\n")
    code, out, err = run("file", "write", "--path", "a.txt", "--file", str(tmp / "local.txt"))
    check("file write can send a local file",
          code == 0 and (ws / "a.txt").read_text() == "from my computer\n", (code, out, err))
    code, out, err = run("file", "write", "--path", "a.txt")
    check("file write without content does not blank the file",
          code != 0 and (ws / "a.txt").read_text() == "from my computer\n", (code, out, err))

    code, out, err = run("file", "delete", "--path", "src")
    check("a folder is not deleted without --recursive",
          code == 1 and "--recursive" in err and (ws / "src").is_dir(), (code, out, err))
    code, out, err = run("file", "delete", "--path", "src", "--recursive")
    check("and is with it", code == 0 and not (ws / "src").exists(), (code, out, err))
    code, out, err = run("file", "delete", "--path", "a.txt")
    check("file delete removes a file", code == 0 and not (ws / "a.txt").exists(), (code, out, err))

    code, out, err = run("shell", "-c", "echo made > made.txt; cat made.txt")
    check("shell runs in the workspace",
          code == 0 and out.strip() == "made" and (ws / "made.txt").is_file(), (code, out, err))
    code, out, err = run("shell", "-c", "exit 3")
    check("shell passes on the exit code", code == 3, (code, out, err))

    # ---------------- qwen-coder: point it at a folder, no service, no password
    proj = tmp / "my project"
    (proj / "sub").mkdir(parents=True)
    (proj / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    env = dict(os.environ, PATH=os.path.dirname(sys.executable) + ":" + os.environ["PATH"])
    # Only a wrong turn would use these: the folder must win over both.
    env.update(QWEN_SERVER="http://127.0.0.1:1", QWEN_WORKSPACE=str(ws))
    del env["QWEN_TOKEN"]

    def qwen(*args, cwd=proj, typed=""):
        p = subprocess.run([str(ROOT / "qwen-coder"), *args], env=env, cwd=cwd,
                           input=typed, capture_output=True, text=True, timeout=90)
        return p.returncode, p.stdout, p.stderr

    def leftovers():
        """Private servers still running."""
        out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        return [l for l in out.splitlines() if str(ROOT / "server.py") in l]

    code, out, err = qwen("file", "list")
    check("qwen-coder works on the current folder",
          code == 0 and "calc.py" in out and "made.txt" not in out, (code, out, err))
    code, out, err = qwen("file", "write", "--path", "new.txt", "--content", "mine")
    check("files it writes land in that folder",
          code == 0 and (proj / "new.txt").read_text() == "mine", (code, out, err))

    code, out, err = qwen()
    check("without a model the chat says so and stops",
          code == 1 and "Runpod Monitor" in err, (code, out, err))

    model_port = socket.socket()
    model_port.bind(("127.0.0.1", 0))
    port = model_port.getsockname()[1]
    model_port.close()
    fake = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_model.py"), str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        (tmp / "backend").write_text("http://127.0.0.1:%d/v1" % port)

        code, out, err = qwen(str(proj), cwd=tmp, typed="please edit it\nquit\n")
        check("a chat pointed at a folder edits the files in it",
              code == 0 and "# checked" in (proj / "calc.py").read_text(), (code, out, err))
        check("and says which folder it is using", str(proj) in out, out)
        check("its server is gone afterwards", not leftovers(), leftovers())

        # closing the terminal kills the tool without letting it tidy up
        p = subprocess.Popen([str(ROOT / "qwen-coder")], env=env, cwd=proj, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
        while "Interactive" not in (p.stdout.readline() or "Interactive"):
            pass
        running = leftovers()
        p.kill()
        p.wait()
        deadline = time.time() + 10
        while leftovers() and time.time() < deadline:
            time.sleep(0.1)
        check("and gone even if the tool is killed",
              len(running) == 1 and not leftovers(), (running, leftovers()))
    finally:
        fake.kill()
        fake.wait()

    code, out, err = qwen(str(tmp / "nowhere"))
    check("a folder that isn't there is an error, and is not created",
          code == 1 and "no folder" in err and not (tmp / "nowhere").exists(), (code, out, err))
    code, out, err = qwen(str(pathlib.Path.home()))
    check("a whole home folder is refused", code == 1 and "inside it" in err, (code, out, err))

    server.should_exit = True
    if FAILED:
        print("%d FAILED: %s" % (len(FAILED), ", ".join(FAILED)))
        return 1
    print("all checks passed")
    return 0

if __name__ == "__main__":
    sys.exit(main())
