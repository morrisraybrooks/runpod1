# Qwen Coder

A tiny web-based AI coding tool. One page: file tree + editor + chat.
The agent lists/reads/writes files and runs shell commands inside ONE
workspace folder, powered by your llama.cpp (OpenAI-compatible) endpoint.
Replies stream token-by-token.

## Run (on the pod)
    export QWEN_TOKEN="pick-a-long-password"
    ./run.sh
Open the pod's port 8000 (RunPod proxy URL), enter the token.

## Edit the ODROID Camper repo (over Tailscale)
On the pod, before (or after) starting the server:
    ODROID_TS=100.x.y.z ./mount-camper.sh     # ODROID tailscale IP
This mounts the ODROID ~/Camper into ./workspace, so the agent edits the
real repo. The server auto-loads the repo's CLAUDE.md / AGENTS.md as rules.
Unmount with ./unmount-camper.sh

## Settings (env vars)
- QWEN_BASE_URL   default http://localhost:8080/v1
- QWEN_WORKSPACE  folder the agent may touch, default ./workspace
- QWEN_TOKEN      login password (if blank, a random one is printed)
- QWEN_PORT       default 8000

## Needs
- Start llama.cpp with --jinja so tool calls actually run.

## Safety
- The token is the ONLY thing between the public proxy URL and a shell on
  your pod. Use a long one.
- Mounted over Tailscale, the agent writes REAL files on your ODROID.
  Camper is a PUBLIC git repo: keep secrets/VIN/address out of commits
  (the loaded CLAUDE.md tells the agent this, but check diffs yourself).
