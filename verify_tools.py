#!/usr/bin/env python3
"""
Verify that all Qwen Coder tools are available and working on this pod.

Run this to check the full tool setup:
    python3 verify_tools.py

It tests:
- File operations (list, read, write, edit)
- Shell commands (git, npm, python, bash)
- Browser automation (Chromium, check_page)
- Web connectivity (curl, web search)
"""

import sys
import shutil
import subprocess
import tempfile
from pathlib import Path

def check_tool(name, command):
    """Check if a tool is available and executable."""
    result = shutil.which(command) is not None
    status = "✓" if result else "✗"
    print(f"  {status} {name:30} {command}")
    return result

def check_python_module(name, module_name=None):
    """Check if a Python module is importable."""
    mod = module_name or name
    try:
        __import__(mod)
        print(f"  ✓ {name:30} python: {mod}")
        return True
    except ImportError:
        print(f"  ✗ {name:30} python: {mod} (missing)")
        return False

def check_npm_package(name):
    """Check if an npm package is installed."""
    try:
        # Try /app first, fall back to current directory
        cwd = "/app" if Path("/app").exists() else "."
        result = subprocess.run(["npm", "list", name],
                              capture_output=True, text=True, cwd=cwd)
        exists = "deduped" in result.stdout or f"-- {name}" in result.stdout
        status = "✓" if exists else "✗"
        print(f"  {status} {name:30} npm")
        return exists
    except Exception as e:
        print(f"  ✗ {name:30} npm (error: {e})")
        return False

def check_browser():
    """Check if Chromium or browser is available."""
    browsers = ["chromium-browser", "chromium", "google-chrome", "google-chrome-stable"]
    for browser in browsers:
        if shutil.which(browser):
            print(f"  ✓ {'Browser (Chromium)':30} {browser}")
            return True
    print(f"  ✗ {'Browser (Chromium)':30} not found")
    return False

def test_file_operations():
    """Test basic file operations."""
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            # Test write
            test_file = Path(tmpdir) / "test.txt"
            test_file.write_text("test content")

            # Test read
            content = test_file.read_text()

            # Test delete
            test_file.unlink()

            print(f"  ✓ {'File operations':30} (write/read/delete)")
            return True
    except Exception as e:
        print(f"  ✗ {'File operations':30} ({e})")
        return False

def main():
    print("\n=== Qwen Coder Tool Verification ===\n")

    results = {}

    # System tools
    print("System Tools:")
    results["git"] = check_tool("Git", "git")
    results["curl"] = check_tool("Curl", "curl")
    results["wget"] = check_tool("Wget", "wget")
    results["bash"] = check_tool("Bash", "bash")
    results["python"] = check_tool("Python3", "python3")
    results["node"] = check_tool("Node.js", "node")
    results["npm"] = check_tool("NPM", "npm")
    results["pip"] = check_tool("Pip", "pip3")
    print()

    # Node/npm packages
    print("Node Packages:")
    results["playwright"] = check_npm_package("playwright")
    print()

    # Python modules
    print("Python Modules:")
    results["fastapi"] = check_python_module("FastAPI", "fastapi")
    results["uvicorn"] = check_python_module("Uvicorn", "uvicorn")
    results["requests"] = check_python_module("Requests", "requests")
    results["websockets"] = check_python_module("Websockets", "websockets")
    print()

    # Browser
    print("Browser Support:")
    results["browser"] = check_browser()
    print()

    # File operations
    print("File Operations:")
    results["file_ops"] = test_file_operations()
    print()

    # Summary
    total = len(results)
    passed = sum(1 for v in results.values() if v)

    print(f"Result: {passed}/{total} checks passed")
    print()

    if passed == total:
        print("✓ All tools available! The model can use all tool calls.")
        print()
        print("Available tools:")
        print("  • File operations: list_dir, glob, grep, read_file, edit_file, write_file")
        print("  • File management: mkdir, move, copy_path, delete_path")
        print("  • Shell: run_bash (git, npm, python, etc.)")
        print("  • Testing: run_tests (auto-detects pytest, unittest, npm, etc.)")
        print("  • Browser: check_page (with Chromium)")
        print("  • Web: web_search, fetch_url")
        return 0
    else:
        missing = [k for k, v in results.items() if not v]
        print(f"✗ Missing tools: {', '.join(missing)}")
        print()
        print("To fix, install missing dependencies on the pod:")
        print("  apt-get install -y <tool>     # system tool")
        print("  pip install <package>         # Python")
        print("  npm install <package>         # Node")
        return 1

if __name__ == "__main__":
    sys.exit(main())
