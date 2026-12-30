"""Unit tests for EclipseWorkBench_copy.normalize_variants.

The function returns every textual form the workspace path may take inside
Eclipse files: native slashes, the opposite slash style, and the
double-backslash escaped form used by JSON / .properties files.
"""

from __future__ import annotations

import EclipseWorkBench_copy as wb


def test_linux_path_has_forward_and_backslash_forms(tmp_path):
    root = str(tmp_path / "ws")
    variants = wb.normalize_variants(root)
    assert root in variants
    assert root.replace("/", "\\") in variants


def test_relative_input_is_made_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    variants = wb.normalize_variants("ws")
    expected = str(tmp_path / "ws")
    assert expected in variants
    assert all(
        v.replace("\\", "/").rstrip("/") == expected for v in variants
    ), variants


def test_variants_are_unique(tmp_path):
    variants = wb.normalize_variants(str(tmp_path / "ws"))
    assert isinstance(variants, list)
    assert len(variants) == len(set(variants))


def test_variants_are_sorted_longest_first(tmp_path):
    lengths = [len(v) for v in wb.normalize_variants(str(tmp_path / "ws" / "deep"))]
    assert lengths == sorted(lengths, reverse=True)


def test_windows_path_yields_double_backslash_variant(monkeypatch):
    monkeypatch.setattr(wb.os.path, "abspath", lambda p: r"C:\Users\dev\ws")
    variants = wb.normalize_variants(r"C:\Users\dev\ws")
    assert set(variants) == {
        r"C:\Users\dev\ws",
        r"C:\\Users\\dev\\ws",
        "C:/Users/dev/ws",
    }


def test_double_backslash_variant_is_first_for_windows_paths(monkeypatch):
    """It is the longest form, so it must be tried before the single form."""
    monkeypatch.setattr(wb.os.path, "abspath", lambda p: r"C:\Users\dev\ws")
    variants = wb.normalize_variants(r"C:\Users\dev\ws")
    assert variants[0] == r"C:\\Users\\dev\\ws"
