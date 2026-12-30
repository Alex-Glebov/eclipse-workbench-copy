# How it works — Eclipse Workbench Copier

Technical notes on what `src/EclipseWorkBench_copy.py` does on disk, what the
copy contains, and what happens to the new workspace when the original is
deleted. See [EclipseWorkBench_copy.md](EclipseWorkBench_copy.md) for usage and
the list of checks that cancel a run.

Throughout, `<old>` is the original workspace (`--source`) and `<new>` is the
copy (`--dest`).

## Order of operations

1. **Arguments** — `parse_argv()`: `--source`, `--dest`, `--dry-run`,
   `--ignore-lock`, `--delete-obj`, `--help`, or positional paths.
2. **Checks** — `validate()`: source is an Eclipse workspace, Eclipse is not
   running on it, no symlink in it points outside the copy, the destination is
   not the source / inside it / containing it, and it is missing or empty. Any
   problem cancels the run (exit 1) — in `--dry-run` too.
3. **Dry run** — with `--dry-run` nothing is written: the source is scanned and
   every file that would be rewritten (and every artefact `--delete-obj` would
   remove) is reported, then the script stops.
4. **Copy** — `copy_tree()`: the whole tree is copied to `<new>`.
5. **Object cleanup** — only with `--delete-obj`: build artefacts are removed
   from `<new>` (never from `<old>`).
6. **Rewrite** — `rewrite_tree()`: every text file in `<new>` has the old path
   replaced by the new one.
7. **Log** — `<new>/copyworkbench.log` gets every line of the run.

## How the content is copied

One call, `copy_tree()`:

```python
shutil.copytree(src, dst, symlinks=True, copy_function=shutil.copy2,
                dirs_exist_ok=True)
```

What that means in practice:

- **Everything is copied**, with no filtering: `.metadata` (including its
  `.log` and `.bak_*.log` files), every project, `.git` / `.svn` / `.hg` /
  `node_modules`, binaries, hidden files. The skip lists only affect the
  *rewrite* pass, not the copy.
- **Files are copied as raw bytes** — `copy2` → `copyfile` streams each file
  with no decoding and no newline translation, so a `.jar` arrives
  byte-identical.
- **Metadata travels too** — `copy2` also calls `copystat`: permission bits,
  atime/mtime and extended attributes where the OS supports them. That is why a
  file with `chmod 444` stays read-only in the copy.
- **Symlinks are recreated as symlinks** (`symlinks=True`), never dereferenced:
  the link text is copied verbatim and the target is not followed.
- **Empty directories** are recreated as well.
- **Destination rules**: `<new>` must be missing or an empty directory
  (`dirs_exist_ok=True` permits the empty dir). A non-empty destination is
  refused before anything is written.
- **No staging**: the copy is written straight into `<new>`. There is no temp
  directory, no atomic rename, no checksum verification and no free-space
  check — an interrupted run leaves a half-written `<new>`, the next run
  refuses that non-empty destination, so you delete it and retry.
- **The source is only read**: `copytree` reads `<old>`, the format sniff opens
  files `'rb'`, and the rewrite pass walks `<new>`. Nothing under `<old>` is
  opened for writing, created or removed.

## The rewrite pass

`rewrite_tree(root, …)` walks the **copy** and, for each text file, replaces
the old path with the new one:

- **Paired by style** — `normalize_variants()` builds the forms of `<old>` and
  `<new>` in the fixed `PATH_STYLES` order (escaped `\\`, forward `/`,
  backslash `\`, native), so a forward-slash path is only ever replaced by a
  forward-slash path, and an escaped path by an escaped path.
- **Line endings are preserved** — the file is read and written with
  `newline=''`, so CRLF and lone-CR files keep their carriage returns.
- **UTF-8 only** — a file that does not decode as UTF-8 is skipped silently
  (counted as scanned, not as modified).
- **Skipped during rewriting**: the extensions in `BINARY_EXTENSIONS`
  (`.jar`, `.zip`, `.class`, images, archives, …), any file whose first 8 KB
  contains a NUL byte or is not valid UTF-8, the directories `.git`, `.svn`,
  `.hg`, `node_modules`, and every symlink.
- **Read-only files**: `copy2` preserved the permissions, so the rewrite hits
  `Permission denied`; the run logs `ERROR writing …`, counts the file as not
  modified and **continues** (exit code stays 0). That file keeps the old path.

## Deleting the original afterwards

The copy is a self-contained tree: once the rewrite has finished, nothing the
tool rewrote points back at `<old>`, so deleting `<old>` does not break the new
workspace. Verified on a real copy (copy → remove the source → inspect the
copy):

| In the copy after `<old>` is gone | Result |
| --------------------------------- | ------ |
| `.metadata/.plugins/prefs.txt`   | rewritten to `<new>/…` |
| `Proj/.classpath` (CRLF file)    | rewritten and the CRLF survived |
| `Proj/link.txt` → `real.txt`     | relative link still resolves inside the copy and reads the rewritten text |
| `Proj/readonly.properties` (mode 444) | **still has the old path** — rewrite failed with `ERROR writing … Permission denied` |
| `Proj/lib.jar`                   | **still has the old path bytes** — binary, skipped by design |
| `copyworkbench.log`              | mentions the old path (it is the log — harmless) |

So what keeps pointing at the deleted original is exactly what the tool
deliberately does not touch:

1. **Binary files** (`.jar`, `.zip`, images, …) — old path bytes stay inside
   them; usually irrelevant for Eclipse.
2. **Non-UTF-8 text files** — skipped so they are not corrupted.
3. **Files inside `.git`, `.svn`, `.hg`, `node_modules`** — copied, never
   rewritten.
4. **Read-only files** — the rewrite fails and is logged (see above).
5. **Paths outside the workspace by design** — global JREs, linked projects
   stored elsewhere, `~/.eclipse`, `eclipse.ini`. Deleting `<old>` does not
   affect them, and they were never rewritten.
6. **Symlinks** — never rewritten, but absolute and escaping links are refused
   up front, so a copy made by this tool has no link pointing back at `<old>`.
   Relative links inside the tree stay valid in the copy.
7. **`.metadata/.lock` and `.metadata/.lock_info`** — plain files, so they are
   copied too and the new workspace arrives with a stale lock. That is harmless
   (a later copy reports it as stale with a `NOTE:` and Eclipse takes the lock
   over) but the clean move is to delete those two files from `<new>` before
   opening it in Eclipse — or simply pass `--delete-obj`, which does exactly
   that on the copy (never on `<old>`).

To see what was left behind after a run:

```bash
grep -rl '<old path>' <new>                    # files still mentioning the old path
grep 'ERROR writing' <new>/copyworkbench.log   # files that could not be rewritten
```

If `<old>` is deleted **before** the tool runs, it stops at
`ERROR: source directory does not exist: …` and writes nothing.

## Run "Build All" in Eclipse afterwards

The copy keeps the compiled artefacts exactly as they were in `<old>`
(`.class`, `.o`, `.a`, Python byte-code) and some of them embed the old
location. After switching to `<new>`, run a full rebuild in Eclipse:

**Project → Clean…** (clean all projects) or **Project → Build All**.

That regenerates the binaries against the new workspace, so no stale compiled
artefact keeps the old path around.

## `--delete-obj`: drop build artefacts and the lock from the copy

`delete_objects()` removes these from `<new>` after the copy:

- files ending in `.o`, `.obj`, `.a`, `.pyc`, `.pyo` (any case);
- `__pycache__` directories (removed with their contents);
- the Eclipse runtime lock — `.metadata/.lock` and `.metadata/.lock_info` —
  so the new workspace does not arrive already locked (a `.lock` copied over
  from a killed session is the `stale` case described above).

Details:

- **Only the copy is touched** — the same files in `<old>` are left alone,
  including the original's own `.lock` / `.lock_info`.
- **Symlinks are never followed**: a `__pycache__` that is a symlink is
  unlinked, not traversed.
- **`--dry-run --delete-obj`** prints `Would delete …` for each artefact (and
  `Would delete .metadata/.lock` for the lock) plus a summary line, and removes
  nothing.
- In a real run every removal is logged (`Deleted <relative path>`) followed by
  `Object cleanup: removed N file(s) and M __pycache__ folder(s) (--delete-obj)`,
  and that line lands in `copyworkbench.log` too.  The lock files count towards
  `N`.
- Everything else is untouched — `.class` files, `bin/` directories and other
  compiled output are left as they are; use **Project → Clean… / Build All**
  for those.
- The `.metadata` directory itself stays; only the two lock files go.
