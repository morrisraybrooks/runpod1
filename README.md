# Qwen Coder

A web-based AI coding tool in one page: files, editor, git changes,
terminal and chat.
The agent searches, reads and edits files and runs shell commands inside
ONE workspace folder, powered by your llama.cpp (OpenAI-compatible)
endpoint. Replies stream token-by-token.

## What the agent can do
| Tool | What it does |
|------|--------------|
| `glob` | find files by name pattern (`**/*.py`) |
| `grep` | search file contents by regex, returns `path:line: text` |
| `list_dir` | list a folder |
| `read_file` | read a text file, in pages for big ones |
| `edit_file` | search-and-replace one exact chunk of a file |
| `write_file` | create a file (or rewrite one it has already read) |
| `run_bash` | run a shell command in the workspace |
| `run_tests` | find out how the project is tested, build it, run the tests and show what fails |
| `check_page` | open a web page in a hidden browser, take pictures and try its buttons |

## It looks at the pages it makes
When the model changes a web page, the page is opened in a hidden Chrome or
Chromium on the computer that runs the server, before the reply ends.

- **Pictures** at computer and phone size go to the model, if it can see, and
  into the chat for you.
- **Broken things:** script errors, files that don't load, and buttons that do
  nothing. It fills in the boxes with test words and
  presses up to 25 buttons, and nothing they try to send goes out.
- **The page with things on it.** If pressing a button adds something, such as a
  row to a list, the page is checked and pictured again.
- **Hard to use:** text that is small, pale or cut off, sideways scrolling,
  things lying on top of buttons, boxes without a label.
- Problems go back to the model, up to 3 times per reply. The last line tells
  you what is left.
- Plain HTML pages are found and opened by themselves. For Flask, React and the
  like the model has to say how to start the program.
- 3D pages (WebGL) are drawn with the computer's graphics chip, or slowly
  without one. If neither works, it says so and doesn't blame the page.
- `QWEN_BROWSER` picks the browser. Without one, pages are not looked at.

## It checks its own work
- **Code is tested before a reply ends.** If the model changes code and stops
  without testing it, the tests are run for it. If they fail, it is shown the
  failure and carries on, up to 5 times.
- **You are told what happened, not what the model claims.** The last line of a
  reply that changed code says whether the tests passed, still fail, or could
  not be run, and names any existing test the model changed.
- **No tests in the project?** It is told once to run the code and look at it.
- It knows unittest, pytest, plain `tests/test_*.py` scripts, `npm test`, CMake
  (built in the temporary folder), `make test`, `cargo test` and `go test`.
- `QWEN_VERIFY=off` turns this off.

## What protects your files from its commands
- **Undo covers commands.** Files that a command overwrites or deletes go into
  the same undo as edits. Not covered: folders with more than 20,000 files or
  300 MB (the reply says so), single files over 5 MB, `.git`, and build and
  package folders such as `node_modules`.
- **Commands write only inside the workspace**, temporary folders and download
  caches, if `bwrap` works on the computer (`sudo apt install bubblewrap`).
  They can still read other files and use the network, so this stops mistakes,
  not attacks. `QWEN_CONFINE=off` turns it off. A Runpod pod usually can't do this.

## Built for small local models
A 7B model is not a careful typist, so the harness guards the places it
slips:

- **Edits, not rewrites.** `edit_file` replaces an exact chunk. If the
  model retypes the code with the wrong indentation, the error hands back
  the file's own text, character for character, to copy. Whole-file
  rewrites are what makes small models delete your code.
- **No blind clobbering.** `write_file` refuses to overwrite a file the
  model has not read in that turn.
- **Undo.** Every write is backed up first. **Changes > Undo last write**
  rolls the last one back, and pressing it again steps further back.
  Backups live in `~/.cache/qwen-coder/backups`, deliberately OUTSIDE the
  workspace, so they can never land in your git repo.
- **Context that does not overflow.** Reads are capped and paged. When the
  history gets long, old tool output is trimmed (oldest first, in matching
  pairs) instead of blowing the context window.
- **It does not quit halfway.** 40 tool calls per turn; if it hits the cap
  the chat shows a **Continue** button that picks up where it stopped.
- **Useful errors.** Bad tool name, bad JSON, wrong arguments and ambiguous
  edits all come back as a message telling the model how to fix the call.

## The page
- **Chat** keeps the whole conversation, survives a reload, and keeps your
  last 20 chats in the browser. **Stop** ends the reply and any command it
  is running; the model still remembers what it had done.
- **Files** searches every file and folder in the workspace by name. New file
  and New folder have the same search, to choose where it goes.
- **Add a folder from this computer** (under + in Files) searches the disk of
  the machine the server runs on and adds a folder in place: the model then
  works on the real files. The folder shows up in the workspace as a link, and
  "Remove from this page" takes only the link away. On a pod, which can't see
  your computer, the same menu uploads a copy instead, and any folder can be
  downloaded as a zip.
- **Editor** opens several files in tabs and saves with Ctrl+S. If a file
  changed on disk since you opened it, it asks before replacing it.
- **Changes** shows everything that differs from the last commit.
- **Terminal** is a real shell in the workspace.
- **Commands** runs the ready-made commands without asking the model.
- Settings has a text size control. Drag the lines between panels to resize.

The editor and terminal are loaded from cdn.jsdelivr.net. Without it, files
open in a plain text box and the terminal is unavailable.

## Use it in a terminal, on a folder on your computer
Install it once:

    mkdir -p ~/.local/bin && ln -s "$PWD/qwen-coder" ~/.local/bin/qwen-coder

Then, in any folder:

    cd ~/my-project
    qwen-coder

Your files stay on your computer, and the chat edits them in place. The pod
only runs the model, though what the model reads is sent to it. No password is
needed. `qwen-coder ~/my-project` works from anywhere, and `qwen-coder file list`
or `qwen-coder shell -c "git status"` runs one command in the folder you are in.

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
- QWEN_MAX_STEPS  tool calls per turn, default 40
- QWEN_CTX_CHARS  history size before trimming, default 400000, or less if the
                  model holds less
- QWEN_VERIFY     off: don't test code after the model changes it
- QWEN_TEST_TIMEOUT seconds one test run may take, default 300
- QWEN_CONFINE    off: let the model's commands write anywhere
- QWEN_FOLDERS_FILE the list of added folders, default ~/.config/qwen-coder-folders.json
- QWEN_BACKUP_DIR where undo backups go, default ~/.cache/qwen-coder/backups

## Tests
No model needed — the backend is stubbed:

    .venv/bin/pip install httpx2
    .venv/bin/python tests/test_harness.py
    .venv/bin/python tests/test_cli.py
    .venv/bin/python tests/test_checking.py
    .venv/bin/python tests/test_look.py

The page is tested in a real browser against a stand-in model:

    npm install && npx playwright install chromium
    npx playwright test

### Scoring the real model
`evals/` has small broken Python and C++ projects. With a pod up, this asks the
model to fix each one in a throwaway folder and checks the result with tests it
never saw:

    .venv/bin/python evals/run.py

Use it before and after changing the prompt, the tools or the model.

## Needs
- Start llama.cpp with --jinja so tool calls actually run.

## Safety
- The token is the ONLY thing between the public proxy URL and a shell on
  your pod. Use a long one.
- Mounted over Tailscale, the agent writes REAL files on your ODROID.
  Camper is a PUBLIC git repo: keep secrets/VIN/address out of commits
  (the loaded CLAUDE.md tells the agent this, but check diffs yourself).
- Undo covers one file at a time, newest change first. It is a safety net,
  not a substitute for committing before you let the agent loose.
