# Eclipse Workbench Copier

A small Python utility to **relocate an Eclipse workspace** (workbench) to a new
directory while rewriting all embedded absolute paths so projects, run
configurations, and metadata keep working.

## Why this exists

Eclipse stores many **absolute paths** inside the workspace's `.metadata/`
directory and inside project files (`.classpath`, `.project`, launch
configurations, preference files, etc.). Renaming or moving the workspace folder
by hand breaks those references. This script:

1. Copies the whole workspace to a new location.
2. Scans every text file in the copy and replaces the old absolute path with the
   new one.
3. Writes a full change log to `copyworkbench.log` inside the new workspace.

## Requirements

- Python **3.8+**
- No third-party dependencies (standard library only)
- Eclipse **must be closed** while the script runs

## Usage

```bash
python copy_workbench.py "<original_path>" "<new_path>"
```

### Example

Windows:

```bat
python copy_workbench.py "C:\Users\dev\workspace_old" "C:\Users\dev\workspace_new"
```

Linux / macOS:

```bash
python copy_workbench.py /home/dev/workspace_old /home/dev/workspace_new
```

## What it does, step by step

| Step | Action                                                                                                                     |
| ---- | -------------------------------------------------------------------------------------------------------------------------- |
| 1    | Checks the source directory contains `.metadata/` (confirms it is a real Eclipse workspace).                               |
| 2    | Refuses to run if the destination already exists or equals the source.                                                     |
| 3    | Copies the entire tree to the destination, preserving symlinks and file metadata.                                          |
| 4    | Walks the copy and, for every **text** file, replaces occurrences of the old path with the new path.                       |
| 5    | Handles both slash styles (`\` and `/`) and the double-backslash escaped form (`\\`) common in `.properties` / JSON files. |
| 6    | Writes `copyworkbench.log` into the new workspace with a timestamped entry per change.                                     |

### Files and folders skipped during path rewriting

- Known **binary extensions** (`.jar`, `.zip`, `.class`, images, archives, etc.)
- Any file whose first 8 KB contains a NUL byte
- Directories: `.git`, `.svn`, `.hg`, `node_modules` *(copied, but not rewritten)*

## Output

- A complete copy of the workspace at `<new_path>`
- `<new_path>/copyworkbench.log` — timestamped log listing every modified file
  and the number of replacements made in it

Example log excerpt:

```
[2024-06-01 14:22:10] Source workspace : C:\Users\dev\workspace_old
[2024-06-01 14:22:10] Dest workspace   : C:\Users\dev\workspace_new
[2024-06-01 14:22:10] Copied tree: C:\Users\dev\workspace_old -> C:\Users\dev\workspace_new
[2024-06-01 14:22:11] Rewrote C:\Users\dev\workspace_new\.metadata\.plugins\org.eclipse.debug.core\.launches\MyApp.launch: 3 replacement(s)
[2024-06-01 14:22:11] Rewrote C:\Users\dev\workspace_new\MyProject\.classpath: 1 replacement(s)
[2024-06-01 14:22:12] Scan complete: 1482 text files scanned, 27 modified, 41 total replacements.
```

## After running

1. Open Eclipse and point it at the **new workspace** (`File → Switch Workspace → Other…`).
2. Verify **Java → Installed JREs** and any **Run/Debug configurations** — if
   these referenced external JDK paths outside the workspace, they are unchanged
   and may need to be re-selected.
3. If projects are missing, use **File → Import → Existing Projects into Workspace**
   on the new workspace folder.

## Known limitations

- **Non-UTF-8 text files** (e.g. some legacy `.properties` in Latin-1) are
  skipped to avoid corrupting them. To force-rewrite, change `errors='strict'`
  to `errors='ignore'` in `is_probably_text()` and `rewrite_file()` — do so at
  your own risk.
- Configurations stored **outside** the workspace (e.g. `~/.eclipse`, global
  `eclipse.ini`, user home preferences) are **not** modified.
- Case sensitivity: matching is case-sensitive. On Windows filesystems that are
  case-insensitive, a file containing a differently-cased variant of the old
  path will not be rewritten.

## Safety recommendations

- **Back up** the original workspace before running (e.g. zip it).
- **Close Eclipse** before running.
- Run once, open the new workspace, and check that projects build. If something
  looks wrong, the original is untouched — just delete the new folder and retry.

## Project layout

```
.
├── copy_workbench.py   # the utility
└── README.md           # this file
```

## License

MIT — do whatever you want. No warranty; use at your own risk.
```