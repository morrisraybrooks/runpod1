#!/usr/bin/env python3
"""
Qwen Coder — a tiny web-based AI coding tool.

Serves a single web page (chat + file tree + editor) and gives the model
real tools: list_dir, read_file, write_file, run_bash — all confined to one
workspace folder on this machine. Talks to a llama.cpp / OpenAI-compatible
endpoint.

Config via environment variables (all optional, sensible defaults):
  QWEN_BASE_URL   OpenAI-compatible base, default http://localhost:8080/v1
  QWEN_MODEL      model id, default read from the server, else a placeholder
  QWEN_WORKSPACE  folder the agent may touch, default ./workspace
  QWEN_TOKEN      shared password. If unset, a random one is printed at startup.
  QWEN_PORT       listen port, default 8000
"""

import os
import json
import subprocess
import secrets
import pathlib
import requests
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse

# ------------------------------------------------------------------ config
BASE_URL  = os.environ.get("QWEN_BASE_URL", "http://localhost:8080/v1").rstrip("/")
# A file the monitor app rewrites with the live pod's /v1 URL. When present
# and non-empty it WINS over QWEN_BASE_URL and is re-read on every request, so
# the tool follows whatever pod is currently up with nothing to restart.
BACKEND_FILE = os.environ.get("QWEN_BACKEND_FILE",
    os.path.expanduser("~/.config/qwen-coder-backend"))

def current_backend():
    try:
        with open(BACKEND_FILE) as f:
            u = f.read().strip()
            if u:
                return u.rstrip("/")
    except Exception:
        pass
    return BASE_URL
MODEL     = os.environ.get("QWEN_MODEL", "").strip()
WORKSPACE = pathlib.Path(os.environ.get("QWEN_WORKSPACE", "./workspace")).resolve()
TOKEN     = os.environ.get("QWEN_TOKEN", "").strip()
PORT      = int(os.environ.get("QWEN_PORT", "8000"))
MAX_STEPS = 12          # safety cap on tool-call iterations per turn
BASH_TIMEOUT = 120      # seconds per shell command

WORKSPACE.mkdir(parents=True, exist_ok=True)
if not TOKEN:
    TOKEN = secrets.token_urlsafe(12)
    print(f"\n*** No QWEN_TOKEN set. Your login token is:  {TOKEN}\n")

if not MODEL:
    # try to learn the model id from the server
    try:
        r = requests.get(f"{current_backend()}/models", timeout=10)
        MODEL = r.json()["data"][0]["id"]
    except Exception:
        MODEL = "local-model"
print(f"Model: {MODEL}  |  Backend: {BASE_URL}  |  Workspace: {WORKSPACE}")

app = FastAPI()

# ------------------------------------------------------------------ helpers
def safe_path(rel: str) -> pathlib.Path:
    """Resolve rel inside WORKSPACE; refuse to escape it."""
    p = (WORKSPACE / rel).resolve()
    if p != WORKSPACE and WORKSPACE not in p.parents:
        raise ValueError(f"path escapes workspace: {rel}")
    return p

def check_auth(request: Request):
    if request.headers.get("x-token", "") != TOKEN:
        raise HTTPException(status_code=401, detail="bad or missing token")

# ------------------------------------------------------------------ tools
def tool_list_dir(path: str = ".") -> str:
    p = safe_path(path)
    if not p.exists():
        return f"(no such path: {path})"
    if p.is_file():
        return f"{path} is a file ({p.stat().st_size} bytes)"
    out = []
    for c in sorted(p.iterdir()):
        tag = "/" if c.is_dir() else ""
        out.append(c.name + tag)
    return "\n".join(out) if out else "(empty)"

def tool_read_file(path: str) -> str:
    p = safe_path(path)
    if not p.exists() or not p.is_file():
        return f"(no such file: {path})"
    try:
        return p.read_text(errors="replace")
    except Exception as e:
        return f"(error reading {path}: {e})"

def tool_write_file(path: str, content: str) -> str:
    p = safe_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return f"wrote {len(content)} bytes to {path}"

def tool_run_bash(command: str) -> str:
    try:
        r = subprocess.run(
            command, shell=True, cwd=str(WORKSPACE),
            capture_output=True, text=True, timeout=BASH_TIMEOUT,
        )
        out = (r.stdout or "") + (r.stderr or "")
        out = out[-8000:] if len(out) > 8000 else out
        return f"(exit {r.returncode})\n{out}" if out else f"(exit {r.returncode}, no output)"
    except subprocess.TimeoutExpired:
        return f"(command timed out after {BASH_TIMEOUT}s)"
    except Exception as e:
        return f"(error: {e})"

TOOLS = {
    "list_dir":   tool_list_dir,
    "read_file":  tool_read_file,
    "write_file": tool_write_file,
    "run_bash":   tool_run_bash,
}

TOOL_SCHEMA = [
    {"type": "function", "function": {
        "name": "list_dir", "description": "List files in a workspace directory.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "relative path, default '.'"}}}}},
    {"type": "function", "function": {
        "name": "read_file", "description": "Read a text file's full contents.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "Create or overwrite a file with content.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "run_bash", "description": "Run a shell command in the workspace and return its output.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}}, "required": ["command"]}}},
]

SYSTEM_PROMPT = (
    "You are a coding assistant working inside a sandboxed workspace folder. "
    "You can list, read and write files and run shell commands using the provided tools. "
    "Always inspect files before editing them. Make small, clear changes and explain what you did. "
    "Prefer short, plain answers."
)

# ------------------------------------------------------------------ routes
@app.get("/", response_class=HTMLResponse)
def index():
    return pathlib.Path(__file__).with_name("index.html").read_text()

@app.get("/api/config")
def config(request: Request):
    check_auth(request)
    return {"model": MODEL, "workspace": str(WORKSPACE), "backend": current_backend()}

@app.get("/api/tree")
def tree(request: Request, path: str = "."):
    check_auth(request)
    try:
        return PlainTextResponse(tool_list_dir(path))
    except Exception as e:
        raise HTTPException(400, str(e))

@app.get("/api/file")
def get_file(request: Request, path: str):
    check_auth(request)
    try:
        return PlainTextResponse(tool_read_file(path))
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/file")
async def put_file(request: Request):
    check_auth(request)
    body = await request.json()
    try:
        return PlainTextResponse(tool_write_file(body["path"], body.get("content", "")))
    except Exception as e:
        raise HTTPException(400, str(e))

def stream_completion(messages):
    """Stream one model turn. Yields ('text', delta) as tokens arrive, then
    one final ('final', assistant_message) with content + any tool_calls."""
    payload = {"model": MODEL, "messages": messages, "tools": TOOL_SCHEMA,
               "temperature": 0.3, "stream": True}
    r = requests.post(f"{current_backend()}/chat/completions", json=payload,
                      stream=True, timeout=600)
    r.raise_for_status()
    parts = []
    tcs = {}   # index -> {id, name, args}
    for raw in r.iter_lines():
        if not raw:
            continue
        line = raw.decode("utf-8", "replace")
        if line.startswith("data: "):
            line = line[6:]
        if line.strip() == "[DONE]":
            break
        try:
            chunk = json.loads(line)
        except Exception:
            continue
        choices = chunk.get("choices") or [{}]
        delta = choices[0].get("delta", {}) or {}
        if delta.get("content"):
            parts.append(delta["content"])
            yield ("text", delta["content"])
        for tc in delta.get("tool_calls") or []:
            idx = tc.get("index", 0)
            slot = tcs.setdefault(idx, {"id": "", "name": "", "args": ""})
            if tc.get("id"):
                slot["id"] = tc["id"]
            fn = tc.get("function", {}) or {}
            if fn.get("name"):
                slot["name"] = fn["name"]
            if fn.get("arguments"):
                slot["args"] += fn["arguments"]
    msg = {"role": "assistant", "content": "".join(parts)}
    if tcs:
        msg["tool_calls"] = [
            {"id": v["id"] or f"call_{i}", "type": "function",
             "function": {"name": v["name"], "arguments": v["args"]}}
            for i, v in sorted(tcs.items())]
    yield ("final", msg)


@app.get("/api/gitdiff")
def gitdiff(request: Request):
    check_auth(request)
    out = []
    for label, cmd in (("status", "git status -s -b"), ("diff", "git diff")):
        try:
            r = subprocess.run(cmd, shell=True, cwd=str(WORKSPACE),
                               capture_output=True, text=True, timeout=30)
            body = (r.stdout or "") + (r.stderr or "")
        except Exception as e:
            body = f"(error: {e})"
        out.append(f"===== {label} =====\n{body.strip() or '(nothing)'}")
    text = "\n\n".join(out)
    return PlainTextResponse(text[-40000:])


@app.post("/api/chat")
async def chat(request: Request):
    check_auth(request)
    body = await request.json()
    history = body.get("messages", [])

    # fold workspace house-rules (CLAUDE.md / AGENTS.md) into the system prompt
    sysprompt = SYSTEM_PROMPT
    for rulefile in ("AGENTS.md", "CLAUDE.md"):
        rp = WORKSPACE / rulefile
        if rp.is_file():
            try:
                sysprompt += "\n\n--- Project rules (" + rulefile + ") ---\n" + rp.read_text(errors="replace")[:6000]
                break
            except Exception:
                pass

    def gen():
        messages = [{"role": "system", "content": sysprompt}] + history
        try:
            for _ in range(MAX_STEPS):
                final = None
                for kind, data in stream_completion(messages):
                    if kind == "text":
                        yield json.dumps({"type": "text", "delta": data}) + "\n"
                    else:
                        final = data
                messages.append(final)
                calls = final.get("tool_calls") or []
                if not calls:
                    break
                for call in calls:
                    fn = call["function"]["name"]
                    try:
                        args = json.loads(call["function"].get("arguments") or "{}")
                    except Exception:
                        args = {}
                    try:
                        result = TOOLS[fn](**args) if fn in TOOLS else f"(unknown tool {fn})"
                    except Exception as e:
                        result = f"(tool error: {e})"
                    yield json.dumps({"type": "tool", "tool": fn, "args": args,
                                      "result": result[:4000]}) + "\n"
                    messages.append({"role": "tool",
                                     "tool_call_id": call.get("id", ""),
                                     "content": result})
            yield json.dumps({"type": "done", "messages": messages[1:]}) + "\n"
        except Exception as e:
            yield json.dumps({"type": "error", "error": str(e)}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
