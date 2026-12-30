"""Unit tests for EclipseWorkBench_copy.is_probably_text.

The function decides which copied files get scanned for path rewrites, so a
false negative silently leaves stale absolute paths behind.
"""

from __future__ import annotations

import os

import pytest

import EclipseWorkBench_copy as wb


def test_plain_utf8_text_is_text(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello caf\u00e9\n", encoding="utf-8")
    assert wb.is_probably_text(str(path)) is True


def test_file_without_extension_is_text(tmp_path):
    path = tmp_path / "README"
    path.write_text("plain", encoding="utf-8")
    assert wb.is_probably_text(str(path)) is True


def test_empty_file_is_text(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_bytes(b"")
    assert wb.is_probably_text(str(path)) is True


def test_nul_byte_marks_file_as_binary(tmp_path):
    path = tmp_path / "blob.txt"
    path.write_bytes(b"abc\x00def")
    assert wb.is_probably_text(str(path)) is False


def test_nul_byte_beyond_first_8kb_is_not_detected(tmp_path):
    """Only the first 8 KB is sniffed, so a late NUL slips through (by design)."""
    path = tmp_path / "late-nul.dat"
    path.write_bytes(b"a" * 8192 + b"\x00")
    assert wb.is_probably_text(str(path)) is True


def test_multibyte_character_cut_by_the_8kb_boundary_is_still_text(tmp_path):
    """The sniff decodes incrementally, so a split character is not an error."""
    path = tmp_path / "boundary.txt"
    path.write_bytes(b"a" * 8191 + "\u00e9".encode("utf-8") + b"tail\n")
    assert wb.is_probably_text(str(path)) is True


def test_invalid_utf8_inside_the_first_8kb_is_rejected(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_bytes(b"a" * 100 + b"\xff\xfe" + b"b" * 100)
    assert wb.is_probably_text(str(path)) is False


def test_latin1_text_is_rejected(tmp_path):
    path = tmp_path / "legacy.properties"
    path.write_bytes("caf\u00e9=/ws/old\n".encode("latin-1"))
    assert wb.is_probably_text(str(path)) is False


def test_missing_file_returns_false(tmp_path):
    assert wb.is_probably_text(str(tmp_path / "missing.txt")) is False


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_unreadable_file_returns_false(tmp_path):
    path = tmp_path / "secret.txt"
    path.write_text("text", encoding="utf-8")
    path.chmod(0o000)
    try:
        assert wb.is_probably_text(str(path)) is False
    finally:
        path.chmod(0o600)


@pytest.mark.parametrize("ext", sorted(wb.BINARY_EXTENSIONS))
def test_every_listed_binary_extension_is_rejected(tmp_path, ext):
    """Each extension in BINARY_EXTENSIONS short-circuits, even with text content."""
    path = tmp_path / f"file{ext}"
    path.write_text("plain text content", encoding="utf-8")
    assert wb.is_probably_text(str(path)) is False


@pytest.mark.parametrize("ext", [".JAR", ".Png", ".SQlite", ".Zip"])
def test_extension_matching_is_case_insensitive(tmp_path, ext):
    path = tmp_path / f"file{ext}"
    path.write_text("plain text content", encoding="utf-8")
    assert wb.is_probably_text(str(path)) is False
