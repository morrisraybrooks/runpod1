#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
# ---- settings (edit these) ----
export QWEN_BASE_URL="${QWEN_BASE_URL:-http://localhost:8080/v1}"
export QWEN_WORKSPACE="${QWEN_WORKSPACE:-$PWD/workspace}"
export QWEN_PORT="${QWEN_PORT:-8000}"
# Set a real password here, or leave blank and the server prints a random one:
export QWEN_TOKEN="${QWEN_TOKEN:-}"
# --------------------------------
if [ ! -d .venv ]; then python3 -m venv .venv; fi
. .venv/bin/activate
pip install -q -r requirements.txt

# Install Node dependencies (Playwright for browser automation)
if [ -f package.json ] && command -v npm >/dev/null; then
    npm ci --quiet
    # Install Playwright browsers
    npx playwright install chromium --with-deps --quiet 2>/dev/null || true
fi

exec python3 server.py
