"""Unit tests for EclipseWorkBench_copy.is_eclipse_workspace."""

from __future__ import annotations

import EclipseWorkBench_copy as wb


def test_true_when_metadata_directory_exists(tmp_path):
    (tmp_path / ".metadata").mkdir()
    assert wb.is_eclipse_workspace(str(tmp_path)) is True


def test_true_for_workspace_with_projects(tmp_path):
    (tmp_path / ".metadata" / ".plugins").mkdir(parents=True)
    (tmp_path / "MyProject").mkdir()
    assert wb.is_eclipse_workspace(str(tmp_path)) is True


def test_false_when_metadata_is_a_file(tmp_path):
    (tmp_path / ".metadata").write_text("not a directory", encoding="utf-8")
    assert wb.is_eclipse_workspace(str(tmp_path)) is False


def test_false_for_empty_directory(tmp_path):
    assert wb.is_eclipse_workspace(str(tmp_path)) is False


def test_false_for_missing_path(tmp_path):
    assert wb.is_eclipse_workspace(str(tmp_path / "does-not-exist")) is False


def test_false_when_path_is_a_file(tmp_path):
    path = tmp_path / "ws"
    path.write_text("x", encoding="utf-8")
    assert wb.is_eclipse_workspace(str(path)) is False


def test_metadata_directory_nested_deeper_is_not_enough(tmp_path):
    (tmp_path / "project" / ".metadata").mkdir(parents=True)
    assert wb.is_eclipse_workspace(str(tmp_path)) is False
