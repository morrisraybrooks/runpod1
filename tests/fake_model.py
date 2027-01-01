#!/usr/bin/env python3
"""A stand-in for llama.cpp, so the page can be tested without a pod.

It streams canned replies. Which one depends on words in the last message:
"edit" edits calc.py, "story" writes a long file, "ponder" says nothing for 30s, "slow" trickles text, "sleep" runs a long command,
"mistake" edits calc.py wrongly and fixes it once the tests have failed, "break" answers with an error, "hostile" replies with HTML.
Run:  python tests/fake_model.py 8091
"""
import json
import select
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARKDOWN = """## What it does

`calc.py` adds numbers. Two things stand out:

1. **No tests.** Nothing checks `add`.
2. It has no types.
   - Add them
   - Then run *mypy*

```python
def add(a: int, b: int) -> int:
    return a + b
```

| File | Lines |
|------|-------|
| calc.py | 2 |

See [the docs](https://docs.python.org/3/).
"""
SEEN = []


def call(name, **args):
    return {"tool_calls": [{"index": 0, "id": f"c{time.time_ns()}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


def reply(messages):
    """The chunks to stream for this conversation."""
    last = messages[-1]
    asked = next(m["content"] for m in reversed(messages) if m["role"] == "user")
    if isinstance(asked, list):
        asked = " ".join(p.get("text", "picture") for p in asked)
    done = 0
    for m in reversed(messages):
        if m["role"] == "user":
            break
        done += m["role"] == "tool"
    if "mistake" in asked:
        def swap(old, new):
            return call("edit_file", path="calc.py", old_text=old, new_text=new)
        steps = [[swap("a + b", "a - b")], [{"content": "All done."}],
                 [swap("a - b", "b + a")], [{"content": "Fixed it."}]]
        return steps[min(done, 3)]
    if "webpage" in asked:
        page = ('<!DOCTYPE html><meta name="viewport" content="width=device-width"><title>Hi</title>'
                '<body style="font:20px sans-serif"><h1>Hello</h1>')
        steps = [[call("write_file", path="hello.html", content=page)], [{"content": "Here it is."}], [{"content": "It looks right."}]]
        return steps[min(done, 2)]
    if "edit" in asked:
        steps = [call("read_file", path="calc.py"),
                 call("edit_file", path="calc.py", old_text="    return a + b",
                      new_text="    # checked\n    return a + b"),
                 call("run_bash", command="python3 -c 'import calc; print(calc.add(2, 3))'")]
        if done < len(steps):
            return [steps[done]]
        return [{"content": "I added the comment and ran it. "}, {"content": "`add(2, 3)` gives **5**."}]
    if "sleep" in asked and last["role"] != "tool":
        return [call("run_bash", command="sleep 47.11; echo finished")]
    if "story" in asked and last["role"] != "tool":
        whole = call("write_file", path="story.md", content="Once. " * 2000)["tool_calls"][0]
        args = whole["function"].pop("arguments")
        return [{"tool_calls": [whole]}] + [
            {"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + 10]}}]}
            for i in range(0, len(args), 10)]
    if "slow" in asked:
        return [{"content": f"word{i} "} for i in range(400)]
    if "hostile" in asked:
        return [{"content": "<img src=x onerror=\"window.pwned=1\"> [x](javascript:window.pwned=1) "
                            "```html\n<script>window.pwned=1</script>\n```"}]
    return ([{"reasoning_content": "Let me look at the file first. "}]
            + [{"content": line + "\n"} for line in MARKDOWN.split("\n")])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/seen":
            self.send_json(SEEN)
        elif self.path == "/props":
            self.send_json({"default_generation_settings": {"n_ctx": 131072}})
        else:
            self.send_json({"data": [{"id": "Qwen-Coder-Stand-in-Q8.gguf"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body["messages"])
        if "break" in str(body["messages"][-1]["content"]):
            return self.send_json({"error": {"message": "the request is too long"}}, 400)
        # Like a model reading a long prompt: not even headers until it is done.
        if "ponder" in str(body["messages"][-1]["content"]):
            if select.select([self.connection], [], [], 30)[0]:
                SEEN.append("hung up")
                self.close_connection = True
                return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for delta in reply(body["messages"]):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(0.02)
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            SEEN.append("hung up")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
