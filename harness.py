"""
What makes the agent check its own work, and what protects the files while it does.

  find_check()  how this project is tested
  judge()       whether a test run passed
  Turn          what one reply has changed, and whether that has been tested
  Snapshots     copies of the files, so a shell command can be undone
  confined()    runs a shell command that can only write inside the project

Nothing here talks to the model. server.py does that.
"""
import filecmp
import functools
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import look

FAMILY = {}
for _family, _exts in {
        "python": ".py .pyi .pyx",
        "node": ".js .mjs .cjs .ts .tsx .jsx .vue .svelte",
        "c": ".c .cc .cpp .cxx .h .hh .hpp .hxx .ipp .cu",
        "rust": ".rs",
        "go": ".go",
        "other": ".sh .bash .java .kt .rb .php .lua .cs .swift .pl"}.items():
    for _ext in _exts.split():
        FAMILY[_ext] = _family
FAMILY_BY_NAME = {"CMakeLists.txt": "c", "Makefile": "c", "makefile": "c",
                  "Cargo.toml": "rust", "go.mod": "go", "package.json": "node"}


def family(path) -> str:
    """Which language a file belongs to, or "" if it is not code."""
    p = pathlib.PurePath(path)
    return FAMILY_BY_NAME.get(p.name) or FAMILY.get(p.suffix.lower(), "")


TEST_NAME = re.compile(r"^(test_.*|.*_test|.*\.(test|spec)|tests?|conftest)\.\w+$", re.I)


def is_test(path) -> bool:
    p = pathlib.PurePath(path)
    return bool(TEST_NAME.match(p.name)
                or any(d.lower() in ("test", "tests", "__tests__") for d in p.parts[:-1]))


# ------------------------------------------------------- how to test a project

def _text(p: pathlib.Path) -> str:
    try:
        return p.read_text(errors="replace")[:200_000]
    except OSError:
        return ""


def _python_for(d: pathlib.Path) -> str:
    for name in (".venv", "venv"):
        if (d / name / "bin" / "python").exists():
            return f"{name}/bin/python"
    return "python3"


def _has_pytest(python: str) -> bool:
    try:
        return subprocess.run([python, "-c", "import pytest"], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _check_python(d):
    homes = [x for x in (d / "tests", d / "test") if x.is_dir()]
    files = sorted(d.glob("test_*.py")) + sorted(d.glob("*_test.py"))
    for home in homes:
        files += sorted(home.rglob("test_*.py")) + sorted(home.rglob("*_test.py"))
    if not files:
        return None
    files = files[:200]
    py = _python_for(d)
    sources = {f: _text(f) for f in files}
    pytest_style = any(re.search(r"(?m)^(async )?def test|^\s*(import|from) pytest", s)
                       for s in sources.values())
    unittest_style = any("TestCase" in s for s in sources.values())
    if pytest_style or unittest_style:
        if _has_pytest(str(d / py) if "/" in py else py):
            return f"{py} -m pytest -q -p no:cacheprovider"
        if unittest_style and not pytest_style:
            runs = [f"{py} -m unittest discover -s {h.name}" for h in homes
                    if any(h in f.parents for f in files)]
            if any(f.parent == d for f in files):
                runs.insert(0, f"{py} -m unittest discover")
            return " && ".join(runs)
        return ("missing", "The tests need pytest, which is not installed for "
                f"{py}. Run the code another way, or ask the person to install it.")
    scripts = [f for f, s in sources.items() if "__main__" in s]
    if scripts:
        return " && ".join(f"{py} {shlex.quote(str(f.relative_to(d)))}" for f in scripts[:20])
    return None


def _check_node(d):
    try:
        test = json.loads(_text(d / "package.json")).get("scripts", {}).get("test", "")
    except (ValueError, AttributeError):
        return None
    if not test or "no test specified" in test:
        return None
    return "CI=1 npm test --silent"          # CI=1: some runners wait for a key without it


def _check_c(d):
    cm = d / "CMakeLists.txt"
    if cm.is_file():
        # Built outside the project, so testing leaves nothing behind in it.
        b = os.path.join(tempfile.gettempdir(),
                         "qwen-build-" + hashlib.sha1(str(d.resolve()).encode()).hexdigest()[:10])
        run = f"cmake -S . -B {b} -DCMAKE_BUILD_TYPE=Debug >/dev/null && cmake --build {b} -j 4"
        if re.search(r"(?i)enable_testing|include\s*\(\s*ctest|add_test", _text(cm)):
            run += f" && ctest --test-dir {b} --output-on-failure"
        return run
    for name in ("Makefile", "makefile", "GNUmakefile"):
        m = re.search(r"(?m)^(test|check)\s*:(?!=)", _text(d / name))
        if m:
            return f"make {m.group(1)}"
    return None


def _check_rust(d):
    return "cargo test" if (d / "Cargo.toml").is_file() else None


def _check_go(d):
    return "go test ./..." if (d / "go.mod").is_file() else None


CHECKS = {"python": _check_python, "node": _check_node, "c": _check_c,
          "rust": _check_rust, "go": _check_go}


def find_check(workspace: pathlib.Path, changed=()):
    """How to test what changed: (shell command, why there is none).

    Looks from the top of the workspace down towards each changed file, because
    a workspace may hold several projects, and a project's tests run from its
    own top folder. Tests in the changed file's language come first.
    """
    why, seen = "", {}

    def look(d):
        nonlocal why
        if d not in seen:
            seen[d] = {}
            for name, fn in CHECKS.items():
                got = fn(d)
                if isinstance(got, tuple):
                    why = why or got[1]
                elif got:
                    seen[d][name] = got
        return seen[d]

    def at(d, command):
        if d == workspace:
            return command
        return f"(cd {shlex.quote(str(d.relative_to(workspace)))} && {command})"

    commands = []
    for c in sorted(changed):
        dirs = [workspace]
        for part in pathlib.PurePath(c).parts[:-1]:
            dirs.append(dirs[-1] / part)
        dirs = [d for d in dirs if d.is_dir()]
        own = [(d, look(d)[family(c)]) for d in dirs if family(c) in look(d)]
        other = [(d, command) for d in dirs for command in look(d).values()]
        for d, command in (own or other)[:1]:
            commands.append(at(d, command))
    if not changed:
        found = list(look(workspace).values())[:1]
        if not found:
            try:
                below = [d for d in sorted(workspace.iterdir())
                         if d.is_dir() and not d.name.startswith(".")][:50]
            except OSError:
                below = []
            hits = [at(d, command) for d in below for command in list(look(d).values())[:1]]
            found = hits if len(hits) == 1 else []
        commands = found
    commands = list(dict.fromkeys(commands))
    return " && ".join(commands), "" if commands else why


NOTHING_RAN = re.compile(r"(?m)^(no tests ran|Ran 0 tests|No tests were found)")


def judge(code: int, out: str):
    """True passed, False failed, None if nothing was really tested."""
    if code in (126, 127):
        return None             # the test program itself is not there
    if NOTHING_RAN.search(out) and not re.search(r"\b[1-9]\d* (passed|failed)|Ran [1-9]", out):
        return None
    return code == 0


TROUBLE = re.compile(r"(?i)\b(fail(ed|ure|ures)?|error|errors|assert\w*|exception|panicked|"
                     r"expected|actual|undefined reference|segmentation|traceback)\b|^E  |^\s*>")


def trim_output(out: str, most: int = 12000) -> str:
    """Shorten test output, keeping the lines about what went wrong. Cutting out
    the middle blindly can cut out the one failure that matters."""
    if len(out) <= most:
        return out
    lines = [l if len(l) <= 400 else l[:400] + " ..." for l in out.splitlines()]
    last = len(lines)
    keep = set(range(min(5, last)))
    size = sum(len(lines[i]) + 1 for i in keep)

    def take(i):
        nonlocal size
        if 0 <= i < last and i not in keep and size + len(lines[i]) < most:
            keep.add(i)
            size += len(lines[i]) + 1
    for i in range(last - 1, max(-1, last - 41), -1):
        take(i)                 # the summary is at the end
    for i, l in enumerate(lines):
        if TROUBLE.search(l):
            for j in range(i - 2, i + 4):
                take(j)
    text, before = [], -1
    for i in sorted(keep):
        if i != before + 1:
            text.append(f"(... {i - before - 1} lines left out ...)")
        text.append(lines[i])
        before = i
    return "\n".join(text)


# ------------------------------------------------------------ one reply's work

class Turn:
    """What has been changed during one reply, and whether it has been tested."""

    def __init__(self):
        self.code = set()           # code files changed
        self.created = set()        # files that did not exist before this reply
        self.tests_changed = set()  # tests that did
        self.dirty = False          # code changed since the last test run
        self.passed = None          # how the last test run went
        self.command = ""           # what that run was
        self.ran = False            # some command ran after the last change
        self.pushed = False         # already sent back once since the last change
        self.rounds = 0             # test runs the harness started by itself
        self.output = ""
        self.pages = set()          # files changed that a web page is made of
        self.page_dirty = False     # one changed since the page was last looked at
        self.page_rounds = 0        # looks the harness took by itself
        self.page_pushed = False    # already sent back once since the last change
        self.page_seen = None       # (page, problems, smaller faults, buttons tried)
        self.pictures = ("", [])    # (tool call, pictures) from the last look
        self.no_undo = ""           # why commands could not be made undoable

    def change(self, path: str, new: bool = False):
        """Note that a file was written, moved or deleted. True if it is code."""
        if new:
            self.created.add(path)
        if look.about_pages(path) and not is_test(path):
            self.pages.add(path)
            self.page_dirty, self.page_pushed = True, False
        if not family(path):
            return False
        self.code.add(path)
        if is_test(path) and path not in self.created:
            self.tests_changed.add(path)
        self.dirty, self.ran, self.pushed = True, False, False
        return True

    def tested(self, command: str, passed, output: str):
        self.command, self.passed, self.output = command, passed, output
        if passed is not None:
            self.dirty = False

    def wants_check(self, most_rounds: int, has_tests) -> bool:
        """Whether the model may not stop here yet. has_tests is only called
        when it matters, because it looks through the files."""
        if not self.code or self.pushed or self.rounds >= most_rounds:
            return False
        if self.dirty:
            return not self.ran or has_tests()
        return self.passed is False

    def wants_look(self, most_rounds: int, has_page) -> bool:
        """Whether the page it changed has to be looked at before it stops."""
        if not self.pages or self.page_pushed or self.page_rounds >= most_rounds:
            return False
        if self.page_dirty:
            return has_page()
        return bool(self.page_seen and self.page_seen[1])

    def page_verdict(self):
        """Like verdict(), for the page. None if it was never looked at."""
        if not self.page_seen:
            return None
        page, broken, faults, tried = self.page_seen
        if self.page_dirty:
            return False, f"{page} was changed again after it was last looked at."
        if broken:
            return False, f"{page} still has {len(broken)} problem(s): " + "; ".join(broken[:4]) + "."
        seen = f"Opened {page} at computer and phone size"
        if tried:
            seen += f" and pressed {tried} button(s)"
        if faults:
            return None, f"{seen}. It works, but {len(faults)} thing(s) could be better: " + "; ".join(faults[:3]) + "."
        return True, seen + ". No problems found."

    def verdict(self):
        """(ok, sentence) for the person, from what happened and not from what
        the model says happened. None if no code changed."""
        if not self.code:
            return None
        if not self.dirty and self.passed:
            ok, text = True, f"Checked: {self.command} passed after the last change."
        elif not self.dirty and self.passed is False:
            ok, text = False, f"Not working yet: {self.command} still fails."
        elif self.ran:
            ok, text = None, ("Not tested: no tests could be run here. The model ran a command "
                              "after its last change, so read its output above.")
        else:
            ok, text = False, "Not tested: nothing was run after the last change."
        if self.tests_changed:
            text += (" It also changed tests that were already there, so check those edits: "
                     + ", ".join(sorted(self.tests_changed)) + ".")
        return ok, text


# ------------------------------------------------------------ undo for commands

class TooBig(Exception):
    pass


class Snapshots:
    """Copies of the workspace's files, so that what a shell command overwrites
    or deletes can be put back.

    The file tools back up the one file they touch. A command can touch
    anything, so everything is copied before the first one runs. After that
    only files that changed are copied again.
    """
    FILE_MAX = 5_000_000
    FILES_MAX = 20_000
    TOTAL_MAX = 300_000_000
    SECONDS_MAX = 20

    def __init__(self, folder: pathlib.Path):
        self.home = folder
        self._clear_abandoned()
        self.dir = folder / f"snap-{os.getpid()}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True, mode=0o700)
        self.known = {}             # path -> (stat, copy, size)
        self.skipped = set()        # files too big to copy

    def _clear_abandoned(self):
        """Delete copies left by servers that are gone."""
        for old in self.home.glob("snap-*") if self.home.is_dir() else ():
            try:
                os.kill(int(old.name[5:]), 0)
            except ProcessLookupError:
                shutil.rmtree(old, ignore_errors=True)
            except (ValueError, OSError):
                pass

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def _stat(p):
        try:
            s = os.lstat(p)
        except OSError:
            return None
        if not os.path.isfile(p) or os.path.islink(p):
            return None
        return (s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino)

    def _look(self, files):
        end = time.time() + self.SECONDS_MAX
        now = {}
        for n, p in enumerate(files):
            if n >= self.FILES_MAX:
                raise TooBig(f"more than {self.FILES_MAX} files")
            if time.time() > end:
                raise TooBig("too slow to copy")
            s = self._stat(p)
            if s:
                now[str(p)] = s
        return now

    def before(self, files):
        """Copy whatever is new or different. Raises TooBig past the limits."""
        now = self._look(files)
        for gone in set(self.known) - set(now):
            self.known.pop(gone)[1].unlink(missing_ok=True)
        self.skipped = {p for p, s in now.items() if s[0] > self.FILE_MAX}
        if sum(s[0] for p, s in now.items() if p not in self.skipped) > self.TOTAL_MAX:
            raise TooBig(f"more than {self.TOTAL_MAX // 1_000_000} MB")
        end = time.time() + self.SECONDS_MAX
        for p, s in now.items():
            if p in self.skipped or (p in self.known and self.known[p][0] == s):
                continue
            if time.time() > end:
                raise TooBig("too slow to copy")
            copy = self.dir / hashlib.sha1(p.encode("utf-8", "surrogateescape")).hexdigest()
            try:
                shutil.copy2(p, copy)
            except OSError:
                self.known.pop(p, None)
                continue            # unreadable, or gone again
            self.known[p] = (s, copy)
        self.seen = now

    def after(self, files):
        """What a command did: (changed or deleted {path: old copy}, new paths)."""
        now = self._look(files)
        lost = {}
        for p, (s, copy) in self.known.items():
            if now.get(p) == s:
                continue
            if p in now and now[p][0] == s[0] and filecmp.cmp(p, copy, shallow=False):
                continue            # only touched
            lost[p] = copy
        return lost, [p for p in now if p not in self.seen]


# ---------------------------------------------------- commands kept to one folder

# Where package managers and compilers keep their downloads.
CACHES = ("~/.cache", "~/.npm", "~/.cargo", "~/.rustup", "~/.ccache", "~/go", "~/.gradle", "~/.m2")


@functools.lru_cache(maxsize=32)
def _works(argv) -> bool:
    try:
        return subprocess.run([*argv, "true"], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _git_dir(folder):
    """The project's git data, when it is kept outside the folder."""
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           cwd=folder, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def confined(workspace, others=(), keep_out=()):
    """The start of a command line that can read everything but write only to
    the project, temporary files and download caches. None if this computer
    cannot do that.

    This is for a model that slips, not one that attacks: it can still read
    files and use the network.
    """
    if sys.platform != "linux" or not shutil.which("bwrap"):
        return None
    argv = ["bwrap", "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev"]
    writable = ["/tmp", "/var/tmp", tempfile.gettempdir(), *map(os.path.expanduser, CACHES)]
    writable += [str(workspace), *map(str, others), _git_dir(workspace)]
    for w in dict.fromkeys(w for w in writable if w):
        argv += ["--bind-try", w, w]
    for k in keep_out:          # last, so it wins over the folders above it
        argv += ["--ro-bind-try", str(k), str(k)]
    argv += ["--chdir", str(workspace)]
    return argv if _works(tuple(argv)) else None
