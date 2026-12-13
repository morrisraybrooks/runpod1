# File manager panel — design

Date: 2026-12-13
Status: approved by Morris 2026-12-13

## Intent and why

The left panel of the Qwen Coder page can navigate files but cannot
create, rename, delete, move or upload one. Morris opened it, tried to
add a file, and nothing happened — because there is nothing there to do
it with. The panel also shows one folder at a time, so the shape of a
repo is invisible.

Two further things made it look broken, and are not code problems:

* He was on port 8080, which is llama.cpp's own chat page and has no
  file tools at all. The harness is on port 8000.
* The workspace was empty until "Get the repo" was pressed, and the
  empty state said only "This folder is empty."

## Goals

* Create a file or folder from the panel.
* See the shape of a repo without hopping in and out of folders.
* Rename, delete, duplicate and download a single item.
* Upload a file from the laptop or tablet.
* Stay readable: tall rows, large text, fat hit targets (low vision).

## Non-goals

* Multi-select and bulk operations.
* Drag to move. (Deferred: fiddly, and bad for low vision.)
* Any change to the chat side of the page.
* Any change to pod configuration. Port 8000 is already exposed.

## Anti-goals

* A dense IDE-style tree with small type. Readability beats density.
* Deleting anything without a confirmation and an undo path.
* Letting a path escape the workspace sandbox.

## Constraints

* Single-file front end (`index.html`), no build step, no framework.
* FastAPI back end (`server.py`); every path goes through the existing
  workspace sandbox helper.
* Tests are `tests/test_harness.py`, plain asserts, no pytest, run with
  `.venv/bin/python tests/test_harness.py`.
* Writes must go through the existing backup/undo system.

## Approaches considered

1. **Drop in an off-the-shelf file-tree library.**
   Rejected: adds a build step and a dependency to a deliberately
   single-file page, and its default row sizes are too small.

2. **Keep one-folder-at-a-time, just add the buttons.**
   Rejected: cheapest, but leaves the real navigation complaint —
   you still cannot see a repo's shape.

3. **Nested expanding tree plus a toolbar and a per-row menu.** CHOSEN.
   Fits the existing page, no dependencies, answers both halves of the
   complaint (finding things, and doing things to them).

## The design

### Back end — new endpoints in server.py

All reject paths outside the workspace, reusing the existing resolver.

* `GET  /api/tree?path=&depth=` — returns nested children, not one level.
* `POST /api/mkdir`    `{path}`            — create a folder.
* `POST /api/newfile`  `{path}`            — create an empty file; refuses
  to clobber an existing one.
* `POST /api/rename`   `{path, to}`        — rename or move one item.
* `POST /api/delete`   `{path}`            — backup first, then delete.
* `POST /api/upload`   multipart           — write an uploaded file.
* `GET  /api/download?path=` — stream one file back.

### Front end — index.html

    FILES                    [+ New ▾] [↑ Upload] [↻]
    workspace/
      ▾ repo/
          src/
            main.py      4 KB   ⋯
          README.md      1 KB   ⋯
      ▸ notes/

* Folders expand and collapse in place; state kept per session.
* `+ New` offers File or Folder, created in the selected folder.
* `⋯` per row: Rename, Duplicate, Download, Delete.
* Delete confirms by name and says it can be undone.
* Filter box filters the whole visible tree, not one folder.
* Empty state reads: "Nothing here yet — press Get the repo, or + New to
  start a file."
* Row height and font size match the current list. No shrinking.

## Left to the builder

* Exact HTTP status codes and error text.
* Whether the tree fetches all at once or lazily per folder — either is
  fine at repo size; measure if it feels slow.
* Icon choices.

## Out of scope, still open

* `IMAGE_COST = 4000` understates a real image by ~420x, so a pasted
  screenshot overflows the model's context. Separate fix.
* `tool_web_search` scrapes DuckDuckGo HTML, which now answers with an
  anti-bot page; the tool reports "no results" instead of "blocked".
  Needs a different backend.
