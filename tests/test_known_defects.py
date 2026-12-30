"""Confirmed defects in src/EclipseWorkBench_copy.py, pinned by strict xfails.

Every test here asserts the *correct* behaviour and is marked
``xfail(strict=True)``: it fails today (the defect is real) and turns into an
XPASS failure the moment the code is fixed -- that is the prompt to delete the
marker. ``src/`` is untouched by this suite.

Run just these with:  pytest -m known_defect -rx
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

import EclipseWorkBench_copy as wb


# --------------------------------------------------------------------------- #
# DEFECT 1 -- normalize_variants(): slash variants are paired by luck
# --------------------------------------------------------------------------- #
# normalize_variants() returns sorted(set_of_variants, key=len, reverse=True).
# The forward-slash and backslash forms of a path have the SAME length, so
# their relative order comes from set iteration, i.e. from PYTHONHASHSEED.
# main() zips the old list with the new list, so a file containing
# "/tmp/work/ws" can be rewritten to "\tmp\work\ws_new" (~50% of runs).


@pytest.mark.known_defect
@pytest.mark.xfail(
    strict=True,
    reason="DEFECT 1: sorting by length leaves equal-length variants unordered",
)
def test_variant_lengths_are_distinct_so_the_order_is_unique(tmp_path):
    lengths = [len(v) for v in wb.normalize_variants(str(tmp_path / "ws_new"))]
    assert len(set(lengths)) == len(lengths), lengths


@pytest.mark.known_defect
@pytest.mark.xfail(
    strict=True,
    reason="DEFECT 1: variant order changes with PYTHONHASHSEED",
)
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


@pytest.mark.known_defect
@pytest.mark.xfail(
    strict=True,
    reason="DEFECT 1: forward-slash paths can be rewritten to backslash paths",
)
def test_cli_keeps_the_forward_slash_style(make_workspace, script_path, tmp_path):
    src = make_workspace()
    prefs = src / ".metadata" / ".plugins" / "prefs.txt"
    prefs.write_text(f"last={src}\n", encoding="utf-8")

    wrong = []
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
        content = (
            dst / ".metadata" / ".plugins" / "prefs.txt"
        ).read_text(encoding="utf-8")
        if content != f"last={dst}\n":
            wrong.append((seed, content.strip()))
    assert not wrong, f"{len(wrong)}/16 runs wrote a wrong path style: {wrong[:3]}"


@pytest.mark.known_defect
@pytest.mark.xfail(
    strict=True,
    reason="DEFECT 1b: a destination name extending the source name is substituted twice",
)
def test_destination_name_extending_source_name_is_not_substituted_twice(
    make_workspace, script_path, tmp_path
):
    """The everyday case "ws" -> "ws_new".

    A crossed pairing rewrites /x/ws to \\x\\ws_new first, and the backslash
    variant /x/ws (still a prefix of \\x\\ws_new) then matches a second time,
    yielding /x/ws_new_new.
    """
    src = make_workspace("ws")
    (src / ".metadata" / "prefs.txt").write_text(f"last={src}\n", encoding="utf-8")

    wrong = []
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
        if content != f"last={dst}\n":
            wrong.append((seed, content.strip()))
    assert not wrong, f"{len(wrong)}/16 runs mangled the path: {wrong[:3]}"


# --------------------------------------------------------------------------- #
# DEFECT 2 -- rewrite_file() strips CR from CRLF files
# --------------------------------------------------------------------------- #
# It reads with the default newline=None (universal newlines, "\r\n" -> "\n")
# and writes with newline='' (no translation), so any rewritten file loses its
# carriage returns -- damaging Eclipse .launch / .properties files on Windows.


@pytest.mark.known_defect
@pytest.mark.xfail(strict=True, reason="DEFECT 2: CRLF endings are flattened to LF")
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


# --------------------------------------------------------------------------- #
# DEFECT 3 -- is_probably_text() rejects valid UTF-8 at the 8 KB boundary
# --------------------------------------------------------------------------- #
# Only the first 8192 bytes are decoded, without incremental decoding, so a
# multi-byte character straddling that offset raises UnicodeDecodeError and a
# perfectly good text file is classified as binary -- its stale absolute paths
# are then never rewritten.


@pytest.mark.known_defect
@pytest.mark.xfail(strict=True, reason="DEFECT 3: 8192-byte sniff cuts UTF-8 characters")
def test_multibyte_character_at_the_8kb_boundary_stays_text(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"a" * 8191 + "\u00e9".encode("utf-8") + b" /old/ws\n")

    assert wb.is_probably_text(str(path)) is True


# --------------------------------------------------------------------------- #
# DEFECT 4 -- rewriting follows symlinks out of the copied tree
# --------------------------------------------------------------------------- #
# copy_tree() preserves symlinks, but the rewrite pass opens them normally, so
# a symlink pointing outside the workspace rewrites the file it points at --
# which can be a file in the ORIGINAL workspace or elsewhere on disk.


@pytest.mark.known_defect
@pytest.mark.xfail(strict=True, reason="DEFECT 4: symlink targets outside the tree are rewritten")
def test_symlink_target_outside_the_tree_is_not_rewritten(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    outside = tmp_path / "shared-outside.txt"
    original = f"shared={src}\n"
    outside.write_text(original, encoding="utf-8")
    os.symlink(outside, src / "MyProject.link")

    exit_code, _ = run_main(src, tmp_path / "ws_new")

    assert exit_code is None
    assert outside.read_text(encoding="utf-8") == original
