# Runpod setup — the whole thing

Two apps plus a service that make an uncensored model on a rented Runpod GPU
usable as a coding tool from a browser.

```
You (browser) -> Qwen Coder (ODROID, localhost:8000) -> whichever pod is up
                         ^
   Runpod Monitor writes the live pod's /v1 URL to a file each poll;
   the coder re-reads it every request, so it follows the pod with
   nothing to restart.
```

## Pieces
- **Qwen Coder** (`server.py`, `index.html`): web coding tool — file tree,
  editor, streaming chat. The model does real work via tools (glob, grep,
  list, read, surgical edit, write, run shell) inside a workspace folder,
  with automatic backups and undo. Token-gated.
- **runpod-monitor/**: Qt desktop app that rents / watches cost / destroys
  pods, and writes the live pod URL to `~/.config/qwen-coder-backend`.
- **deploy/**: the systemd user service + an env template.

## Install the coder as an always-on service
    python3 -m venv ~/qwen-coder/.venv
    ~/qwen-coder/.venv/bin/pip install -r ~/qwen-coder/requirements.txt
    cp deploy/qwen-coder.env.example ~/.config/qwen-coder.env   # edit the token
    chmod 600 ~/.config/qwen-coder.env
    cp deploy/qwen-coder.service ~/.config/systemd/user/
    systemctl --user daemon-reload
    systemctl --user enable --now qwen-coder
    loginctl enable-linger "$USER"      # survive reboot

## Build the monitor
    cd runpod-monitor && cmake -B build && cmake --build build -j
    ./build/runpod-monitor
Add your Runpod API key on first run (stored in ~/.config/runpod-monitor.conf,
never in this repo). Set `deploycoder=true` there to turn on the coding
workflow (the TEXT-slot link + the backend file).

## Daily use
1. Start a TEXT pod in the monitor
2. Open http://localhost:8000
3. Code. Destroy/swap pods freely — the tool follows.
