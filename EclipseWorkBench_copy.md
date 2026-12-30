# Eclipse Workbench Copier

A small Python utility to **relocate an Eclipse workspace** (workbench) to a new
directory while rewriting all embedded absolute paths so projects, run
configurations, and metadata keep working.

## Why this exists

Eclipse stores many **absolute paths** inside the workspace's `.metadata/`
directory and inside project files (`.classpath`, `.project`, launch
configurations, preference files, etc.). Renaming or moving the workspace folder
by hand breaks those references. This script:

1. Validates the pair of locations and cancels on anything unsafe
   (see [Checks that cancel a run](#checks-that-cancel-a-run)).
2. Copies the whole workspace to a new location.
3. Scans every text file in the copy and replaces the old absolute path with the
   new one.
4. Writes a full change log to `copyworkbench.log` inside the new workspace.

See [HOW_IT_WORKS.md](HOW_IT_WORKS.md) for the technical details: how the tree
is copied, what the rewrite pass touches and skips, what happens to the copy
when the original workspace is deleted, and what `--delete-obj` removes.

## Requirements

- Python **3.8+**
- No third-party dependencies (standard library only)
- Eclipse **must be closed** while the script runs

## Usage

```bash
python EclipseWorkBench_copy.py [--source PATH] [--dest PATH] [--dry-run] [--ignore-lock] [--delete-obj] [--help] [ORIGINAL [NEW]]
```

| Switch          | Meaning                                                                                     |
| --------------- | ------------------------------------------------------------------------------------------- |
| `-h`, `--help`  | Print the help, the values every option resolves to right now, and warnings about them.      |
| `--source PATH` | Original workspace to copy. Also accepted as the **first** positional argument.              |
| `--dest PATH`   | Where the new workspace goes. Also accepted as the **second** positional argument.           |
| `--dry-run`     | Run every check, report which files would be rewritten and how many replacements each gets.  |
| `--ignore-lock` | Copy even when `.metadata/.lock` is present (use it when the holder cannot be verified).      |
| `--delete-obj`  | After copying, delete build artefacts from the NEW workspace: `*.o`, `*.obj`, `*.a`, `*.pyc`, `*.pyo`, `__pycache__` directories **and the Eclipse lock** (`.metadata/.lock`, `.metadata/.lock_info`) so the copy does not arrive locked. Never touches the source. Alias `--delete_obj`. |

- Both locations **default to the current directory** — `cd` into the workspace
  and only `--dest` is needed.
- The destination must be **missing or an empty directory**; anything else cancels the run.
- `--source=PATH` / `--dest=PATH` (with `=`) is accepted too.
- Exit code `0` = success, `1` = bad arguments or a cancelled run.

### Examples

```bash
# from inside the workspace you want to copy
python EclipseWorkBench_copy.py --dest /home/dev/workspace_new

# explicit, positional form (Windows)
python EclipseWorkBench_copy.py "C:\Users\dev\workspace_old" "C:\Users\dev\workspace_new"

# look before you leap: report only, write nothing
python EclipseWorkBench_copy.py --dry-run --source /home/dev/workspace_old --dest /home/dev/workspace_new

# what are the switches, and what do they resolve to right now?
python EclipseWorkBench_copy.py --help
```

## Checks that cancel a run

Before anything is copied the script validates the pair of locations and
**cancels with a message** (in a real run *and* in `--dry-run`) when any of
these is true:

| # | Condition                                                                                                          |
| - | ------------------------------------------------------------------------------------------------------------------- |
| 1 | **A symlink in the source points outside the copy** — absolute links, links leaving the workspace, dangling links.    |
| 2 | **The destination is nested** — it is the source, lies inside it, or contains it.                                     |
| 3 | **Eclipse is running on the original** — see [the workspace lock](#the-workspace-lock): the holder named in `.metadata/.lock_info` is alive, or cannot be verified. |
| 4 | The destination exists and is **not an empty directory** (or is a file).                                              |
| 5 | The source is missing, or has no `.metadata/` directory (not an Eclipse workspace).                                   |

All problems found are listed at once, each as `ERROR: …`, followed by
`Cancelled: nothing was copied.` With `--help` the same checks are printed as
`WARNING:` lines for the current values, and nothing is changed.

### The workspace lock

Eclipse keeps two files while a workspace is open:

- `.metadata/.lock` — empty marker file;
- `.metadata/.lock_info` — who holds it, Java-properties style:

  ```
  #Wed Dec 30 13:52:45 AEDT 2026
  display=\:0
  host=Alex-Admin-L
  process-id=956970
  user=alex
  ```

The script reads both and decides:

| `workspace_lock()` status | When | What the run does |
| ------------------------- | ---- | ----------------- |
| `none`    | no `.lock`                              | nothing to report |
| `stale`   | the pid in `.lock_info` is gone, **or** it is alive but is not Eclipse (recycled pid), **or** the entry cannot be probed | **continues**, with a `NOTE:` naming the pid, user, host and date, and telling you to delete `.metadata/.lock` and `.metadata/.lock_info` |
| `running` | the pid is alive on this host and its command line looks like Eclipse | cancels: `Eclipse is running on the original workspace: … is held by process 956970, user alex, host …` |
| `unknown` | no usable `.lock_info`, lock taken on another host, or a platform where the pid cannot be probed | cancels: `the original workspace may be locked by Eclipse: …` — pass `--ignore-lock` to copy anyway |

A killed Eclipse leaves `.lock` and `.lock_info` behind; that is the `stale`
case, so the copy goes ahead — and those two files are copied with it, so the
new workspace would start out locked. Pass `--delete-obj` to drop them from the
copy (it never touches the source). `--ignore-lock` skips the lock check
entirely (also reported as a `NOTE:`).

Why these guards: the copy step only *reads* the source, but a symlink whose
target lies outside the copy would make the rewrite pass write through the link
into the original (or any other) location, and a destination inside the source
would nest the copy into the original.

## What it does, step by step

| Step | Action                                                                                                                     |
| ---- | -------------------------------------------------------------------------------------------------------------------------- |
| 1    | Validates the locations: source is an Eclipse workspace, no unsafe symlinks, Eclipse not running on it, destination not nested, not the source, and missing or empty. Cancels on any problem. |
| 2    | With `--dry-run`: scans the source, reports every file that would be rewritten with its replacement count, and a summary — creates and writes nothing. |
| 3    | Copies the entire tree to the destination, preserving symlinks and file metadata.                                          |
| 4    | Walks the copy and, for every **text** file, replaces occurrences of the old path with the new path.                       |
| 5    | Handles both slash styles (`\` and `/`) and the double-backslash escaped form (`\\`) common in `.properties` / JSON files; each style is paired with the same style of the new path. |
| 6    | Writes `copyworkbench.log` into the new workspace with a timestamped entry per change.                                     |

### Files and folders skipped during path rewriting

- Known **binary extensions** (`.jar`, `.zip`, `.class`, images, archives, etc.)
- Any file whose first 8 KB contains a NUL byte or is not valid UTF-8
- Directories: `.git`, `.svn`, `.hg`, `node_modules` *(copied, but not rewritten)*
- **Symlinks** *(copied as links, but never written through)*

## Output

- A complete copy of the workspace at `<new_path>`
- `<new_path>/copyworkbench.log` — timestamped log listing every modified file
  and the number of replacements made in it

Example log excerpt:

```
[2024-06-01 14:22:10] Source workspace : C:\Users\dev\workspace_old
[2024-06-01 14:22:10] Dest workspace   : C:\Users\dev\workspace_new
[2024-06-01 14:22:10] Copied tree: C:\Users\dev\workspace_old -> C:\Users\dev\workspace_new
[2024-06-01 14:22:11] Rewrote .metadata\.plugins\org.eclipse.debug.core\.launches\MyApp.launch: 3 replacement(s)
[2024-06-01 14:22:11] Rewrote MyProject\.classpath: 1 replacement(s)
[2024-06-01 14:22:12] Scan complete: 1482 text files scanned, 27 modified, 41 total replacements.
```

Example `--dry-run` outcome (nothing is written, the destination is not created):

```
[2024-06-01 14:22:10] DRY RUN - nothing will be written
[2024-06-01 14:22:10] Source workspace : /home/dev/workspace_old
[2024-06-01 14:22:10] Dest workspace   : /home/dev/workspace_new
[2024-06-01 14:22:11] Would rewrite .metadata/prefs.txt: 2 replacement(s)
[2024-06-01 14:22:11] Would rewrite Proj/.classpath: 1 replacement(s)
[2024-06-01 14:22:11] DRY RUN summary: 2 text files scanned, 2 would be modified, 3 total replacements. Nothing was written.
```

## After running

1. Open Eclipse and point it at the **new workspace** (`File → Switch Workspace → Other…`).
2. Verify **Java → Installed JREs** and any **Run/Debug configurations** — if
   these referenced external JDK paths outside the workspace, they are unchanged
   and may need to be re-selected.
3. If projects are missing, use **File → Import → Existing Projects into Workspace**
   on the new workspace folder.
4. Run a full rebuild — **Project → Clean…** (all projects) or **Project → Build
   All** — so compiled artefacts (`.class`, `.o`, `.a`, Python byte-code) are
   regenerated against the new location; the copy still carries the binaries
   built in the old workspace. For object files and `__pycache__` directories
   you can also drop them during the copy with `--delete-obj`.

## Known limitations

- **Non-UTF-8 text files** (e.g. some legacy `.properties` in Latin-1) are
  skipped to avoid corrupting them. To force-rewrite, loosen the decoding in
  `rewrite_file()` (`errors='ignore'`) — do so at your own risk.
- Only the **first 8 KB** of a file is sniffed for binary content, so a NUL byte
  beyond that offset is not detected.
- Configurations stored **outside** the workspace (e.g. `~/.eclipse`, global
  `eclipse.ini`, user home preferences) are **not** modified.
- Case sensitivity: matching is case-sensitive. On Windows filesystems that are
  case-insensitive, a file containing a differently-cased variant of the old
  path will not be rewritten.
- Symlinks pointing outside the copy are **refused**, not repaired: break or
  remove such links before copying.

## Safety recommendations

- **Close Eclipse** before running. The script also refuses while a live
  Eclipse holds `.metadata/.lock`; a lock left by a killed session is detected
  as **stale** (its pid is gone), reported as a `NOTE:` and does not block the
  copy — delete `.metadata/.lock` and `.metadata/.lock_info` when you see it.
- Prefer `--dry-run` first: it reports exactly which files would change.
- The copy step only reads the original and the guards above cover the cases
  that could otherwise touch it (symlinks, nested destination, running Eclipse);
  keeping a zip of the original is still cheap insurance before the first run.
- Run once, open the new workspace, and check that projects build. If something
  looks wrong, the original is untouched — just delete the new folder and retry.

## Tests

The suite lives in `tests/`. The utility itself needs nothing beyond the Python
standard library, but the tests need **pytest**, which is not part of it — so
they must run from a Python environment that has pytest installed, i.e. a
virtual environment (`venv`). Any such environment will do: a shared one used
for several projects, or a fresh one:

```bash
python -m venv <venv> && <venv>/bin/pip install pytest
```

`tests/run_tests.sh` runs the whole suite and forwards any extra arguments to
pytest. It takes the interpreter from `$TEST_VENV`, which defaults to the shared
venv used by the other projects on this machine:

```bash
bash tests/run_tests.sh                          # whole suite
bash tests/run_tests.sh -k guard                 # only the cancel guards
bash tests/run_tests.sh -k regressions           # only the fixed-defect regressions
TEST_VENV=<venv> bash tests/run_tests.sh -q      # run with another venv
```

Or, with a venv that has pytest installed, activate it and call pytest directly
from the repository root:

```bash
source <venv>/bin/activate
(.venv)>>> python -m pytest -q
```

What the suite covers:

- `tests/test_cli_main.py` — end-to-end `main()`: the success path, the log
  counts, binary / `.git` / `.hg` / `node_modules` handling, the new
  `--source` / `--dest` / `--dry-run` / `--help` switches (including both
  locations defaulting to the current directory), argument errors and two real
  subprocess runs.
- `tests/test_guards.py` — the checks that cancel a run (unsafe symlink, nested
  destination, Eclipse lock, destination not empty), each verified through
  `validate()` and through the CLI in a normal run and in `--dry-run`. The lock
  part covers all four `workspace_lock()` states: `running` (live process with
  "eclipse" on its command line) cancels, `stale` (dead pid, or a pid that now
  belongs to another program) only adds a `NOTE:`, `unknown` (no `.lock_info`,
  other host) cancels unless `--ignore-lock` is given.
- `tests/test_regressions.py` — the four defects fixed on 2026-12-30, now
  asserted as normal passing tests: slash-style pairing
  (`normalize_variants()` used to sort a set by length, so `/x/ws` could become
  `\x\ws_new` and `ws` → `ws_new` could be substituted twice), CRLF
  survival, the 8 KB UTF-8 boundary, and symlinks never being written through.
- `tests/test_delete_objects.py` — `--delete-obj` / `--delete_obj`: `*.o`,
  `*.obj`, `*.a`, `*.pyc`, `*.pyo`, `__pycache__` **and the Eclipse lock**
  (`.metadata/.lock`, `.metadata/.lock_info`) are removed from the copy only,
  the source keeps them, a symlinked `__pycache__` is unlinked rather than
  traversed, the copy stays locked without the switch, and `--dry-run` reports
  everything without deleting.
- unit tests for `workspace_lock()`, `read_lock_info()`, `is_eclipse_workspace()`,
  `is_probably_text()`, `normalize_variants()`, `copy_tree()`, `plan_rewrite()`
  and `rewrite_file()`.

## Project layout

```
.
├── src/EclipseWorkBench_copy.py   # the utility (PyDev source folder)
├── tests/                         # pytest suite
│   ├── conftest.py                # fixtures: fake workspace, in-process CLI, subprocess CLI
│   ├── test_is_eclipse_workspace.py
│   ├── test_is_probably_text.py
│   ├── test_normalize_variants.py
│   ├── test_copy_tree.py
│   ├── test_rewrite_file.py
│   ├── test_cli_main.py           # end-to-end main(), switches, --dry-run, --help
│   ├── test_guards.py             # cancel guards: symlink, nesting, Eclipse lock, dest state
│   ├── test_regressions.py        # the four fixed defects as passing tests
│   ├── test_delete_objects.py     # --delete-obj: object files / __pycache__ dropped from the copy
│   └── run_tests.sh
├── pytest.ini                     # testpaths=tests, pythonpath=src
├── HOW_IT_WORKS.md                # technical notes: copy, rewrite, deleting the original, --delete-obj
└── EclipseWorkBench_copy.md       # this file
```

## License

MIT — do whatever you want. No warranty; use at your own risk.
