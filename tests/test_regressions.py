"""Regression tests for the four defects fixed on 2026-12-30.

They used to be pinned as strict xfails in test_known_defects.py; the fixes are
in src/EclipseWorkBench_copy.py, so the tests now assert the correct behaviour:

1. normalize_variants() returned a set sorted by length only, so the
   equal-length forward-slash and backslash forms were ordered by
   PYTHONHASHSEED.  The old/new lists could be paired cross-style ("/x/ws"
   became "\\x\\ws_new") and with "ws" -> "ws_new" the path was substituted
   twice ("ws_new_new").  Variants are now built in the fixed PATH_STYLES
   order, which pairs every style with itself.
2. rewrite_file() read with universal newlines and wrote with newline='',
   which stripped the CR from CRLF files.  It now reads with newline='' too.
3. is_probably_text() decoded only the first 8192 bytes, so a multi-byte
   character cut by that boundary made valid UTF-8 text look binary.  The
   chunk now goes through an incremental decoder with final=False.
4. The rewrite pass followed symlinks, so a link pointing outside the copy
   rewrote the file it pointed at.  Symlinks are skipped by the rewrite pass
   and a link pointing outside the copy now cancels the whole run.
"""

from __future__ import annotations

import os
import subprocess
import sys

import EclipseWorkBench_copy as wb

# --------------------------------------------------------------------------- #
# defect 1: slash variants are paired by style, deterministically
# --------------------------------------------------------------------------- #


def test_old_and_new_variants_are_paired_by_style(tmp_path):
    old = wb.normalize_variants(str(tmp_path / "ws"))
    new = wb.normalize_variants(str(tmp_path / "ws_new"))

    assert len(old) == len(new)
    for old_form, new_form in zip(old, new):
        assert old_form.count("\\") == new_form.count("\\"), (old_form, new_form)


def test_windows_variants_come_in_a_fixed_order(monkeypatch):
    monkeypatch.setattr(wb.os.path, "abspath", lambda p: p)

    old = wb.normalize_variants("C:\\ws\\old")
    new = wb.normalize_variants("C:\\ws\\new")

    assert old == ["C:\\\\ws\\\\old", "C:/ws/old", "C:\\ws\\old"]
    assert new == ["C:\\\\ws\\\\new", "C:/ws/new", "C:\\ws\\new"]


def test_forward_slash_old_path_becomes_forward_slash_new_path(tmp_path):
    old_path = str(tmp_path / "ws")
    new_path = str(tmp_path / "ws_new")

    updated, count = wb.plan_rewrite(
        f"a={old_path}\n",
        wb.normalize_variants(old_path),
        wb.normalize_variants(new_path),
    )

    assert count == 1
    assert updated == f"a={new_path}\n"


def test_backslash_old_path_becomes_backslash_new_path(tmp_path):
    old_path = str(tmp_path / "ws")
    new_path = str(tmp_path / "ws_new")

    updated, count = wb.plan_rewrite(
        "win=" + old_path.replace("/", "\\") + "\n",
        wb.normalize_variants(old_path),
        wb.normalize_variants(new_path),
    )

    assert count == 1
    assert updated == "win=" + new_path.replace("/", "\\") + "\n"


def test_variant_order_is_independent_of_the_hash_seed(src_dir):
    code = (
        f"import sys; sys.path.insert(0, {str(src_dir)!r});"
        "import EclipseWorkBench_copy as wb;"
        "print('|'.join(wb.normalize_variants('/tmp/work/ws_new')))"
    )
    orders = {}
    for seed in range(16):
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        orders.setdefault(result.stdout.strip(), []).append(seed)

    assert len(orders) == 1, f"variant order depends on the hash seed: {orders}"


def test_cli_keeps_the_forward_slash_style(make_workspace, script_path, tmp_path):
    src = make_workspace()
    prefs = src / ".metadata" / ".plugins" / "prefs.txt"
    prefs.write_text(f"last={src}\n", encoding="utf-8")

    for seed in range(16):
        dst = tmp_path / f"ws_new_{seed}"
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        result = subprocess.run(
            [sys.executable, str(script_path), str(src), str(dst)],
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        content = (dst / ".metadata" / ".plugins" / "prefs.txt").read_text(
            encoding="utf-8"
        )
        assert content == f"last={dst}\n", f"seed {seed}"


def test_destination_name_extending_source_name_is_not_substituted_twice(
    make_workspace, script_path, tmp_path
):
    """The everyday case "ws" -> "ws_new"."""
    src = make_workspace("ws")
    (src / ".metadata" / "prefs.txt").write_text(f"last={src}\n", encoding="utf-8")

    for seed in range(16):
        dst = tmp_path / f"ws_new_{seed}"
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        result = subprocess.run(
            [sys.executable, str(script_path), str(src), str(dst)],
            capture_output=True,
            text=True,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        content = (dst / ".metadata" / "prefs.txt").read_text(encoding="utf-8")
        assert content == f"last={dst}\n", f"seed {seed}: {content!r}"


# --------------------------------------------------------------------------- #
# defect 2: CRLF line endings survive a rewrite
# --------------------------------------------------------------------------- #


def test_crlf_line_endings_survive_a_rewrite(tmp_path):
    path = tmp_path / "MyApp.launch"
    path.write_bytes(
        b'<launch>\r\n<stringAttribute value="/old/ws"/>\r\n</launch>\r\n'
    )

    count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], lambda m: None)

    assert count == 1
    assert path.read_bytes() == (
        b'<launch>\r\n<stringAttribute value="/new/ws"/>\r\n</launch>\r\n'
    )


def test_lone_cr_line_endings_survive_a_rewrite(tmp_path):
    path = tmp_path / "old-mac.properties"
    path.write_bytes(b"path=/old/ws\rnext=/old/ws\r")

    wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], lambda m: None)

    assert path.read_bytes() == b"path=/new/ws\rnext=/new/ws\r"


# --------------------------------------------------------------------------- #
# defect 3: a multi-byte character at the 8 KB boundary stays text
# --------------------------------------------------------------------------- #


def test_multibyte_character_at_the_8kb_boundary_stays_text(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"a" * 8191 + "\u00e9".encode("utf-8") + b" /old/ws\n")

    assert wb.is_probably_text(str(path)) is True


def test_such_a_file_is_actually_rewritten(make_workspace, run_main, tmp_path):
    src = make_workspace("ws_alpha")
    notes = src / ".metadata" / "notes.txt"
    notes.write_bytes(b"a" * 8191 + "\u00e9".encode("utf-8") + f" {src}\n".encode())
    dst = tmp_path / "ws_beta"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    rewritten = (dst / ".metadata" / "notes.txt").read_bytes()
    assert str(dst).encode() in rewritten
    assert str(src).encode() not in rewritten


# --------------------------------------------------------------------------- #
# defect 4: a symlink pointing outside the copy cancels the run
# --------------------------------------------------------------------------- #


def test_symlink_target_outside_the_tree_is_not_rewritten(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    outside = tmp_path / "shared-outside.txt"
    original = f"shared={src}\n"
    outside.write_text(original, encoding="utf-8")
    os.symlink(outside, src / "MyProject.link")
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "symlink" in out
    assert outside.read_text(encoding="utf-8") == original
    assert not dst.exists()


def test_rewrite_file_never_writes_through_a_symlink(tmp_path):
    """Belt and braces: even called directly, rewrite_file skips links."""
    real = tmp_path / "real.txt"
    real.write_text("path=/old/ws\n", encoding="utf-8")
    link = tmp_path / "link.txt"
    os.symlink(real, link)

    assert wb.rewrite_file(str(link), ["/old/ws"], ["/new/ws"], lambda m: None) == 0
    assert real.read_text(encoding="utf-8") == "path=/old/ws\n"


def test_safe_relative_symlink_is_copied_and_skipped_by_the_rewrite(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    real = src / ".metadata" / "real.txt"
    real.write_text(f"path={src}\n", encoding="utf-8")
    os.symlink("real.txt", src / ".metadata" / "link.txt")
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code is None
    assert (dst / ".metadata" / "link.txt").is_symlink()
    assert (dst / ".metadata" / "real.txt").read_text(encoding="utf-8") == (
        f"path={dst}\n"
    )
    assert "1 modified" in out
