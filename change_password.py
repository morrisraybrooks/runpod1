#!/usr/bin/env python3
"""Change the Qwen Coder page password on this computer.

Run it in a terminal:  python3 change_password.py

The password is typed hidden and goes only into the two files that use it:
the page's (~/.config/qwen-coder.env) and Runpod Monitor's, which gives it to
new pods (~/.config/runpod-monitor.conf). Then the page is restarted.
"""
import getpass
import os
import pathlib
import re
import subprocess
import sys
import tempfile

CONFIG = pathlib.Path.home() / ".config"
PLACES = [(CONFIG / "qwen-coder.env", "QWEN_TOKEN"),
          (CONFIG / "runpod-monitor.conf", "codertoken")]


def problem(pw: str) -> str:
    """Why this password can't be used, or ""."""
    if len(pw) < 16:
        return "Use at least 16 characters. The pod's page is on the public internet."
    # It is written into a settings file and a pod's start-up script as it is.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", pw):
        return "Use only letters, numbers, - and _."
    return ""


def with_value(text: str, key: str, value: str) -> str:
    """text with every "key=..." line set to value, or one added."""
    new, n = re.subn(rf"(?m)^{re.escape(key)}=.*$", f"{key}={value}", text)
    return new if n else text.rstrip("\n") + f"\n{key}={value}\n"


def replace(path: pathlib.Path, text: str):
    """All or nothing, and readable only by you (mkstemp makes it 0600)."""
    path = path.resolve()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def main() -> int:
    missing = [str(p) for p, _ in PLACES if not p.is_file()]
    if missing:
        print("Nothing was changed. This file is missing: " + ", ".join(missing))
        return 1
    print("Nothing will show while you type.")
    pw = getpass.getpass("New password: ")
    why = problem(pw) or ("" if getpass.getpass("Same again: ") == pw else "The two didn't match.")
    if why:
        print("Nothing was changed. " + why)
        return 1
    new = [(p, with_value(p.read_text(), key, pw)) for p, key in PLACES]
    for p, text in new:
        replace(p, text)
    print("Saved.")
    if subprocess.run(["systemctl", "--user", "restart", "qwen-coder"]).returncode:
        print("The page could not be restarted. Run: systemctl --user restart qwen-coder")
        return 1
    print("The page has restarted. Reload http://localhost:8000 and log in with the new password.\n"
          "Close and reopen Runpod Monitor before you start the next pod.\n"
          "A pod that is already running keeps the old password until you destroy it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
