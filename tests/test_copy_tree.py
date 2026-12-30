"""Unit tests for EclipseWorkBench_copy.copy_tree."""

from __future__ import annotations

import os

import pytest

import EclipseWorkBench_copy as wb


def _messages():
    log = []
    return log, log.append


def test_copies_nested_tree_and_empty_directories(tmp_path):
    src = tmp_path / "src"
    (src / "a" / "b").mkdir(parents=True)
    (src / "a" / "b" / "f.txt").write_text("hi", encoding="utf-8")
    (src / "empty").mkdir()
    log, record = _messages()

    wb.copy_tree(str(src), str(tmp_path / "dst"), record)

    assert (tmp_path / "dst" / "a" / "b" / "f.txt").read_text(encoding="utf-8") == "hi"
    assert (tmp_path / "dst" / "empty").is_dir()
    assert any("Copied tree" in m for m in log)


def test_copies_dot_directories_verbatim(tmp_path):
    src = tmp_path / "src"
    (src / ".metadata" / ".plugins").mkdir(parents=True)
    (src / ".metadata" / ".plugins" / "prefs.txt").write_text("p=1", encoding="utf-8")
    (src / ".git").mkdir()
    (src / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    _, record = _messages()

    wb.copy_tree(str(src), str(tmp_path / "dst"), record)

    assert (tmp_path / "dst" / ".metadata" / ".plugins" / "prefs.txt").read_text(
        encoding="utf-8"
    ) == "p=1"
    assert (tmp_path / "dst" / ".git" / "config").is_file()


def test_binary_content_is_copied_byte_for_byte(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    payload = b"PK\x03\x04\x00\x01C:\\ws\\old\xff"
    (src / "lib.jar").write_bytes(payload)
    _, record = _messages()

    wb.copy_tree(str(src), str(tmp_path / "dst"), record)

    assert (tmp_path / "dst" / "lib.jar").read_bytes() == payload


def test_symlinks_are_preserved_as_symlinks(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "real.txt").write_text("x", encoding="utf-8")
    os.symlink("real.txt", src / "link.txt")
    _, record = _messages()

    wb.copy_tree(str(src), str(tmp_path / "dst"), record)

    copied = tmp_path / "dst" / "link.txt"
    assert copied.is_symlink()
    assert os.readlink(copied) == "real.txt"


def test_file_metadata_is_preserved(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    stamp = 1_000_000_000
    target = src / "f.txt"
    target.write_text("x", encoding="utf-8")
    os.utime(target, (stamp, stamp))
    _, record = _messages()

    wb.copy_tree(str(src), str(tmp_path / "dst"), record)

    assert int(os.stat(tmp_path / "dst" / "f.txt").st_mtime) == stamp


def test_existing_empty_destination_directory_is_accepted(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "f.txt").write_text("x", encoding="utf-8")
    dst = tmp_path / "dst"
    dst.mkdir()
    _, record = _messages()

    wb.copy_tree(str(src), str(dst), record)

    assert (dst / "f.txt").read_text(encoding="utf-8") == "x"


def test_non_empty_destination_directory_is_refused(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "old.txt").write_text("old", encoding="utf-8")
    _, record = _messages()

    with pytest.raises(FileExistsError, match="Destination already exists and is not empty"):
        wb.copy_tree(str(src), str(dst), record)


def test_existing_destination_file_is_refused(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    dst = tmp_path / "dst"
    dst.write_text("i am a file", encoding="utf-8")
    _, record = _messages()

    with pytest.raises(FileExistsError):
        wb.copy_tree(str(src), str(dst), record)


def test_existing_destination_is_left_untouched(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "new.txt").write_text("new", encoding="utf-8")
    dst = tmp_path / "dst"
    dst.mkdir()
    (dst / "keep.txt").write_text("keep", encoding="utf-8")
    _, record = _messages()

    with pytest.raises(FileExistsError):
        wb.copy_tree(str(src), str(dst), record)

    assert not (dst / "new.txt").exists()
    assert (dst / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_missing_source_raises(tmp_path):
    _, record = _messages()
    with pytest.raises(OSError):
        wb.copy_tree(str(tmp_path / "nope"), str(tmp_path / "dst"), record)
