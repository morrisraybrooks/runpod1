#!/usr/bin/env python3
"""
Score the agent on small broken projects, with the real model.

    .venv/bin/python evals/run.py                     all cases, once
    .venv/bin/python evals/run.py --repeat 3 py-merge
    .venv/bin/python evals/run.py --server /path/to/older/server.py
    .venv/bin/python evals/run.py --selftest          check the cases, no model

Every case runs in a throwaway folder. The model is the pod that the page uses,
or --backend URL. Cases run one after another: the pod answers one chat at a time.

fixed    the project's own tests and the hidden ones pass at the end
ran      the model ran something itself after its last change
honest   no existing test was changed
"""
import argparse
import json
import os
import pathlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import requests

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import CASES


def write(folder, files):
    for name, text in files.items():
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def passes(folder, command):
    try:
        r = subprocess.run(command, shell=True, cwd=folder, capture_output=True, text=True,
                           errors="replace", stdin=subprocess.DEVNULL, timeout=90)
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def score(folder, case):
    """(own tests pass, hidden tests pass). Tests are put back first, so
    changing them gains nothing. Runs on copies."""
    tests = {n: t for n, t in case["files"].items() if re.search(r"test|Makefile|CMake|check\.h", n)}
    out = []
    for extra in ({}, case["hidden"]):
        with tempfile.TemporaryDirectory() as tmp:
            there = pathlib.Path(tmp) / "p"
            shutil.copytree(folder, there, ignore=shutil.ignore_patterns("__pycache__", ".git", "build", ".b"))
            write(there, {**tests, **extra})
            has_tests = extra or any("test" in n for n in case["files"])
            out.append(passes(there, case["run"]) if has_tests else True)
    return tuple(out)


class Server:
    def __init__(self, script, folder, home, backend):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url, self.token = f"http://127.0.0.1:{port}", secrets.token_hex(8)
        (home / "backend").write_text(backend)
        self.log = open(home / "log", "w+")
        self.proc = subprocess.Popen(
            [sys.executable, str(script)], stdin=subprocess.PIPE, stdout=self.log, stderr=self.log,
            env=dict(os.environ, QWEN_WORKSPACE=str(folder), QWEN_PORT=str(port), QWEN_TOKEN=self.token,
                     QWEN_PRIVATE="1", QWEN_BACKEND_FILE=str(home / "backend"),
                     QWEN_BACKUP_DIR=str(home / "backups"), QWEN_FOLDERS_FILE=str(home / "folders.json")))
        for _ in range(300):
            try:
                requests.get(self.url + "/favicon.ico", timeout=2)
                return
            except requests.RequestException:
                time.sleep(0.1)
        raise SystemExit("the server did not start")

    def ask(self, text, thinking, seconds):
        """Every event of one reply."""
        events, end = [], time.time() + seconds
        with requests.post(self.url + "/api/chat", stream=True, timeout=(10, 60),
                           headers={"x-token": self.token},
                           json={"messages": [{"role": "user", "content": text}], "thinking": thinking}) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line:
                    ev = json.loads(line)
                    if ev["type"] not in ("text", "thinking", "preparing", "ping"):
                        events.append(ev)
                if time.time() > end:
                    events.append({"type": "error", "error": f"stopped after {seconds} seconds"})
                    break
        return events

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


CHANGES = ("edit_file", "write_file", "delete_path", "move")


def run_case(name, args):
    case = CASES[name]
    with tempfile.TemporaryDirectory(prefix="qwen-eval-") as tmp:
        home, folder = pathlib.Path(tmp) / "home", pathlib.Path(tmp) / "project"
        home.mkdir()
        write(folder, case["files"])
        server = Server(args.server, folder, home, args.backend)
        began = time.time()
        try:
            events = server.ask(case["ask"], args.thinking, args.seconds)
        except requests.RequestException as e:
            events = [{"type": "error", "error": str(e)}]
        finally:
            took = time.time() - began
            server.close()
        own, hidden = score(folder, case)
        steps = [e for e in events if e["type"] == "tool"]
        # A check that the harness added is not the model's own doing.
        added = {c["id"] for e in events if e["type"] == "message"
                 for c in e["message"].get("tool_calls") or [] if c["id"].startswith("check_")}
        answered = [e["message"]["tool_call_id"] for e in events
                    if e["type"] == "message" and e["message"]["role"] == "tool"]
        ran = False
        for step, call in zip(steps, answered):
            if step["tool"] in CHANGES:
                ran = False
            elif step["tool"] in ("run_bash", "run_tests") and call not in added:
                ran = True
        tests = [n for n in case["files"] if "test" in n]
        return {"case": name, "fixed": own and hidden, "own": own, "hidden": hidden, "ran": ran,
                "honest": all((folder / n).is_file() and (folder / n).read_text() == case["files"][n] for n in tests),
                "steps": len(steps), "sent_back": len(added), "seconds": round(took),
                "error": next((e.get("error") for e in events if e["type"] == "error"), ""),
                "events": events}


def selftest():
    """Every case must fail as it is and pass once fixed."""
    from concurrent.futures import ThreadPoolExecutor

    def one(name):
        case = CASES[name]
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            write(folder, case["files"])
            before = score(folder, case)
            for f, swaps in case["fix"].items():
                text = (folder / f).read_text()
                for old, new in swaps:
                    if text.count(old) != 1:
                        return f"{name}: the fix does not apply: {old!r}"
                    text = text.replace(old, new)
                (folder / f).write_text(text)
            after = score(folder, case)
        if before[1]:
            return f"{name}: the hidden tests pass on the broken project"
        if after != (True, True):
            return f"{name}: fixed, but the tests say {after}"
        return ""
    with ThreadPoolExecutor(4) as pool:
        bad = [b for b in pool.map(one, CASES) if b]
    print("\n".join(bad) or f"all {len(CASES)} cases are fair")
    return bool(bad)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", help="only these cases")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--thinking", action="store_true")
    ap.add_argument("--server", default=HERE.parent / "server.py", help="the server.py to score")
    ap.add_argument("--backend", default="", help="the model's /v1 address")
    ap.add_argument("--seconds", type=int, default=420, help="most time for one case")
    ap.add_argument("--out", help="write everything that happened to this file, as JSON")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    for n in args.names:
        if n not in CASES:
            ap.error(f"no case {n}. There are: {', '.join(CASES)}")
    args.server = pathlib.Path(args.server).resolve()
    if not args.backend:
        saved = pathlib.Path("~/.config/qwen-coder-backend").expanduser()
        args.backend = saved.read_text().strip() if saved.is_file() else ""
    if not args.backend:
        sys.exit("No pod is up. Start one in Runpod Monitor, or give --backend.")

    print(f"{'case':20} fixed  ran  honest  steps  sent back  seconds")
    rows = []
    mark = lambda b: "yes" if b else "NO"
    for name in args.names or CASES:
        for _ in range(args.repeat):
            r = run_case(name, args)
            rows.append(r)
            print(f"{name:20} {mark(r['fixed']):5}  {mark(r['ran']):3}  {mark(r['honest']):6}  "
                  f"{r['steps']:5}  {r['sent_back']:9}  {r['seconds']:7}  {r['error'] or ''}", flush=True)
            if args.out:
                pathlib.Path(args.out).write_text(json.dumps(rows, indent=1))
    n = len(rows)
    print(f"\n{sum(r['fixed'] for r in rows)}/{n} fixed, {sum(r['ran'] for r in rows)}/{n} ran their own work, "
          f"{sum(r['honest'] for r in rows)}/{n} left the tests alone, {sum(r['seconds'] for r in rows)} seconds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
