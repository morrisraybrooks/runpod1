#!/usr/bin/env python3
"""
Runpod handler for Qwen Coder.

When deployed on Runpod, this handler:
1. Starts the Qwen Coder server
2. Exposes the model API via /run endpoint
3. Routes tool calls (file ops, shell, browser, etc.)

Run on Runpod: Start this script, then connect to the pod's URL.
"""

import os
import sys
import json
import asyncio
import subprocess
import signal
from pathlib import Path

# Add app to path
sys.path.insert(0, str(Path(__file__).resolve().parent))

async def start_server():
    """Start the Qwen Coder server."""
    env = os.environ.copy()

    # Ensure all config is set for runpod environment
    env.setdefault("QWEN_PORT", "8000")
    env.setdefault("QWEN_WORKSPACE", "/app/workspace")
    env.setdefault("QWEN_MAX_STEPS", "40")
    env.setdefault("QWEN_CTX_CHARS", "400000")
    env.setdefault("QWEN_VERIFY", "on")
    env.setdefault("QWEN_CONFINE", "on")
    env.setdefault("RUNPOD_POD_ID", "1")  # Mark as running on pod

    # Create workspace if needed
    Path(env["QWEN_WORKSPACE"]).mkdir(parents=True, exist_ok=True)

    # Start server
    proc = subprocess.Popen(
        [sys.executable, "server.py"],
        env=env,
        cwd=Path(__file__).resolve().parent
    )

    return proc


def handle_sigterm(signum, frame):
    """Graceful shutdown."""
    print("SIGTERM received, shutting down gracefully...")
    sys.exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, handle_sigterm)

    # Start the server
    proc = asyncio.run(start_server())

    # Wait for it
    print("Qwen Coder server started. All tools available:")
    print("  ✓ File operations (list, read, write, edit, move, copy, delete)")
    print("  ✓ Shell commands (bash, git, npm, python, etc.)")
    print("  ✓ File search (glob, grep)")
    print("  ✓ Testing (run_tests)")
    print("  ✓ Browser automation (check_page with Chromium)")
    print("  ✓ Web search & fetch")
    print()
    print(f"Connect to: http://localhost:8000")
    print(f"Workspace: {os.environ.get('QWEN_WORKSPACE', '/app/workspace')}")

    # Wait for completion
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait()
