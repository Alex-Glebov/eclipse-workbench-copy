"""Unit tests for EclipseWorkBench_copy.rewrite_file and plan_rewrite.

old_variants / new_variants are passed explicitly here so the tests exercise
the rewriting logic itself and not the variant ordering (see
tests/test_regressions.py and tests/test_normalize_variants.py for that).
"""

from __future__ import annotations

import os

import pytest

import EclipseWorkBench_copy as wb


def _messages():
    log = []
    return log, log.append


def test_replaces_single_occurrence(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("a /old/ws b\n", encoding="utf-8")
    log, record = _messages()

    count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record)

    assert count == 1
    assert path.read_text(encoding="utf-8") == "a /new/ws b\n"
    assert any("1 replacement(s)" in m for m in log)


def test_counts_every_occurrence(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("/old/ws/a\n/old/ws/b\n/old/ws/c\n", encoding="utf-8")
    _, record = _messages()

    count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record)

    assert count == 3
    assert path.read_text(encoding="utf-8") == "/new/ws/a\n/new/ws/b\n/new/ws/c\n"


def test_replaces_occurrences_on_the_same_line(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("x /o /o /o\n", encoding="utf-8")
    _, record = _messages()

    assert wb.rewrite_file(str(path), ["/o"], ["/n"], record) == 3
    assert path.read_text(encoding="utf-8") == "x /n /n /n\n"


def test_each_old_variant_maps_to_its_paired_new_variant(tmp_path):
    path = tmp_path / "prefs.txt"
    path.write_text(
        "linux=/old/ws/sub/a\nwin=\\old\\ws\\sub\\a\n", encoding="utf-8"
    )
    _, record = _messages()

    count = wb.rewrite_file(
        str(path),
        ["/old/ws/sub", "\\old\\ws\\sub"],
        ["/new/ws/sub", "\\new\\ws\\sub"],
        record,
    )

    assert count == 2
    assert path.read_text(encoding="utf-8") == (
        "linux=/new/ws/sub/a\nwin=\\new\\ws\\sub\\a\n"
    )


def test_no_match_leaves_file_untouched(tmp_path):
    path = tmp_path / "f.txt"
    original = "nothing to see here\n"
    path.write_text(original, encoding="utf-8")
    log, record = _messages()

    count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record)

    assert count == 0
    assert path.read_text(encoding="utf-8") == original
    assert log == []


def test_new_path_containing_the_old_path_is_not_rewritten_twice(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("/ws/config\n", encoding="utf-8")
    _, record = _messages()

    count = wb.rewrite_file(str(path), ["/ws"], ["/ws_new"], record)

    assert count == 1
    assert path.read_text(encoding="utf-8") == "/ws_new/config\n"


def test_empty_old_variant_is_ignored(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("unchanged\n", encoding="utf-8")
    _, record = _messages()

    assert wb.rewrite_file(str(path), [""], ["/new"], record) == 0
    assert path.read_text(encoding="utf-8") == "unchanged\n"


def test_non_utf8_file_is_skipped_silently(tmp_path):
    path = tmp_path / "legacy.properties"
    original = "caf\u00e9=/old/ws\n".encode("latin-1")
    path.write_bytes(original)
    log, record = _messages()

    assert wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record) == 0
    assert path.read_bytes() == original
    assert log == []


def test_missing_file_returns_zero(tmp_path):
    log, record = _messages()
    count = wb.rewrite_file(str(tmp_path / "nope.txt"), ["/o"], ["/n"], record)
    assert count == 0
    assert log == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file permissions")
def test_unwritable_file_is_logged_and_left_alone(tmp_path):
    path = tmp_path / "ro.txt"
    path.write_text("/old/ws\n", encoding="utf-8")
    path.chmod(0o444)
    log, record = _messages()
    try:
        count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record)
        assert count == 0
        assert any("ERROR writing" in m for m in log)
        assert path.read_text(encoding="utf-8") == "/old/ws\n"
    finally:
        path.chmod(0o600)


def test_non_ascii_content_and_trailing_newline_survive(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("caf\u00e9=/old/ws\n\u00fcber\n", encoding="utf-8")
    _, record = _messages()

    assert wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record) == 1
    assert path.read_text(encoding="utf-8") == "caf\u00e9=/new/ws\n\u00fcber\n"


def test_utf8_bom_is_preserved(tmp_path):
    path = tmp_path / "with-bom.txt"
    path.write_bytes("\ufeffpath=/old/ws\n".encode("utf-8"))
    _, record = _messages()

    assert wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record) == 1
    assert path.read_bytes() == "\ufeffpath=/new/ws\n".encode("utf-8")


def test_file_without_trailing_newline_keeps_its_shape(tmp_path):
    path = tmp_path / "no-eol.txt"
    path.write_text("path=/old/ws", encoding="utf-8")
    _, record = _messages()

    assert wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record) == 1
    assert path.read_text(encoding="utf-8") == "path=/new/ws"


def test_plan_rewrite_returns_new_text_and_count(tmp_path):
    updated, count = wb.plan_rewrite(
        "a=/old/ws\nb=/old/ws\n", ["/old/ws"], ["/new/ws"]
    )

    assert count == 2
    assert updated == "a=/new/ws\nb=/new/ws\n"


def test_dry_run_reports_without_writing(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("a=/old/ws\n", encoding="utf-8")
    log, record = _messages()

    count = wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record, dry_run=True)

    assert count == 1
    assert path.read_text(encoding="utf-8") == "a=/old/ws\n"
    assert any(m.startswith("Would rewrite ") for m in log)
    assert any("1 replacement(s)" in m for m in log)


def test_rel_path_is_used_in_the_log_message(tmp_path):
    path = tmp_path / "prefs.txt"
    path.write_text("a=/old/ws\n", encoding="utf-8")
    log, record = _messages()

    wb.rewrite_file(str(path), ["/old/ws"], ["/new/ws"], record, rel="sub/prefs.txt")

    assert log and log[0].endswith("Rewrote sub/prefs.txt: 1 replacement(s)")


def test_dry_run_does_not_log_when_nothing_matches(tmp_path):
    path = tmp_path / "f.txt"
    path.write_text("nothing here\n", encoding="utf-8")
    log, record = _messages()

    assert wb.rewrite_file(
        str(path), ["/old/ws"], ["/new/ws"], record, dry_run=True
    ) == 0
    assert log == []
