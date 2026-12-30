#!/usr/bin/env python3
"""
copy_workbench.py - Copy an Eclipse workspace to a new location and rewrite
absolute path references from the old location to the new one.

Usage:
    python copy_workbench.py "C:\\Users\\dev\\workspace_old" "C:\\Users\\dev\\workspace_new"
"""

import os
import shutil
import sys
import datetime

# Files we refuse to treat as text (fast binary skip)
BINARY_EXTENSIONS = {
    '.jar', '.zip', '.class', '.war', '.ear', '.png', '.jpg', '.jpeg', '.gif',
    '.bmp', '.ico', '.pdf', '.exe', '.dll', '.so', '.dylib', '.bin', '.obj',
    '.o', '.a', '.lib', '.mp3', '.mp4', '.avi', '.mov', '.gz', '.tar', '.tgz',
    '.7z', '.rar', '.db', '.sqlite', '.woff', '.woff2', '.ttf', '.eot',
}

# Directories we skip entirely (VCS / build output that we still copy but never
# need to rewrite, and huge caches we can leave alone if you want speed).
SKIP_REWRITE_DIRS = {'.git', '.svn', '.hg', 'node_modules'}


def is_eclipse_workspace(path: str) -> bool:
    """An Eclipse workspace contains a .metadata directory."""
    return os.path.isdir(os.path.join(path, '.metadata'))


def is_probably_text(file_path: str) -> bool:
    """Heuristic: skip known binaries and files containing NUL bytes."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext in BINARY_EXTENSIONS:
        return False
    try:
        with open(file_path, 'rb') as f:
            chunk = f.read(8192)
        if b'\x00' in chunk:
            return False
        chunk.decode('utf-8')
        return True
    except (UnicodeDecodeError, OSError):
        return False


def normalize_variants(path: str):
    """Return path variants that might appear in files (forward/back slash)."""
    abs_path = os.path.abspath(path)
    variants = {abs_path, abs_path.replace('\\', '/'), abs_path.replace('/', '\\')}
    # Also handle double-backslash escaped form common in .properties / JSON
    variants.add(abs_path.replace('\\', '\\\\'))
    return sorted(variants, key=len, reverse=True)


def copy_tree(src: str, dst: str, log) -> None:
    """Copy entire tree, preserving symlinks and metadata where possible."""
    if os.path.exists(dst):
        raise FileExistsError(f"Destination already exists: {dst}")
    shutil.copytree(src, dst, symlinks=True, copy_function=shutil.copy2)
    log(f"Copied tree: {src} -> {dst}")


def rewrite_file(file_path: str, old_variants, new_variants, log) -> int:
    """Replace old path variants with new path variants. Returns replacement count."""
    try:
        with open(file_path, 'r', encoding='utf-8', errors='strict') as f:
            original = f.read()
    except (UnicodeDecodeError, OSError):
        return 0

    updated = original
    total = 0
    for old, new in zip(old_variants, new_variants):
        if old and old in updated:
            count = updated.count(old)
            updated = updated.replace(old, new)
            total += count

    if total == 0:
        return 0

    try:
        with open(file_path, 'w', encoding='utf-8', newline='') as f:
            f.write(updated)
    except OSError as e:
        log(f"ERROR writing {file_path}: {e}")
        return 0

    log(f"Rewrote {file_path}: {total} replacement(s)")
    return total


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)

    old_root = os.path.abspath(sys.argv[1])
    new_root = os.path.abspath(sys.argv[2])

    if not os.path.isdir(old_root):
        print(f"ERROR: source directory does not exist: {old_root}")
        sys.exit(1)

    if not is_eclipse_workspace(old_root):
        print(f"ERROR: '{old_root}' is not an Eclipse workspace "
              f"(no .metadata directory found).")
        sys.exit(1)

    if os.path.abspath(old_root) == os.path.abspath(new_root):
        print("ERROR: source and destination are the same.")
        sys.exit(1)

    if os.path.exists(new_root):
        print(f"ERROR: destination already exists: {new_root}")
        sys.exit(1)

    log_lines = []
    def log(msg: str):
        timestamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        line = f"[{timestamp}] {msg}"
        log_lines.append(line)
        print(line)

    log(f"Source workspace : {old_root}")
    log(f"Dest workspace   : {new_root}")

    # --- copy ---------------------------------------------------------------
    try:
        copy_tree(old_root, new_root, log)
    except Exception as e:
        log(f"FATAL copy error: {e}")
        sys.exit(1)

    # --- rewrite paths ------------------------------------------------------
    old_variants = normalize_variants(old_root)
    new_variants = normalize_variants(new_root)
    # Pad new_variants if some old variants had no matching new form
    while len(new_variants) < len(old_variants):
        new_variants.append(new_variants[-1])

    total_files = 0
    total_repl = 0
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(new_root):
        # Skip VCS/build dirs from rewriting (still copied above)
        dirnames[:] = [d for d in dirnames if d not in SKIP_REWRITE_DIRS]

        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            if not is_probably_text(fpath):
                continue
            scanned += 1
            n = rewrite_file(fpath, old_variants, new_variants, log)
            if n:
                total_files += 1
                total_repl += n

    log(f"Scan complete: {scanned} text files scanned, "
        f"{total_files} modified, {total_repl} total replacements.")

    # --- write log file -----------------------------------------------------
    log_path = os.path.join(new_root, 'copyworkbench.log')
    try:
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(log_lines) + '\n')
    except OSError as e:
        print(f"ERROR: could not write log file: {e}")
        sys.exit(1)

    print(f"\nLog written to: {log_path}")


if __name__ == '__main__':
    main()