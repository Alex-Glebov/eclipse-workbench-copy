"""Tests for --delete-obj: build artefacts dropped from the copy.

`delete_objects()` removes *.o, *.obj, *.a, *.pyc, *.pyo files and
__pycache__ directories, plus the Eclipse runtime lock (.metadata/.lock and
.metadata/.lock_info) so the new workspace does not arrive locked.  It is only
ever run on the destination tree - the source keeps its files - and --dry-run
only reports them.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys

import pytest

import EclipseWorkBench_copy as wb


def _add_artefacts(root):
    """Put object files and a __pycache__ dir under ``root``/Proj."""
    proj = root / "Proj"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "main.o").write_bytes(b"\x7fELF")
    (proj / "obj.OBJ").write_bytes(b"obj")
    (proj / "lib.a").write_bytes(b"!<arch>")
    (proj / "module.pyc").write_bytes(b"\x00pyc")
    (proj / "module.pyo").write_bytes(b"\x00pyo")
    (proj / "__pycache__").mkdir(exist_ok=True)
    (proj / "__pycache__" / "module.cpython-312.pyc").write_bytes(b"\x00pyc")
    (proj / "module.py").write_text("x = 1\n", encoding="utf-8")
    (proj / "Makefile").write_text("all:\n", encoding="utf-8")


def _names(root):
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in list(dirnames) + list(filenames):
            found.append(os.path.relpath(os.path.join(dirpath, name), root))
    return sorted(found)


def test_delete_objects_removes_artefacts_and_keeps_sources(tmp_path):
    _add_artefacts(tmp_path)
    log = []

    files, dirs = wb.delete_objects(str(tmp_path), log.append)

    assert (files, dirs) == (5, 1)
    assert _names(tmp_path) == [
        "Proj",
        os.path.join("Proj", "Makefile"),
        os.path.join("Proj", "module.py"),
    ]
    assert any(line.startswith("Deleted Proj") for line in log), log
    assert any("__pycache__" in line for line in log), log


def test_delete_objects_dry_run_only_reports(tmp_path):
    _add_artefacts(tmp_path)
    before = _names(tmp_path)
    log = []

    files, dirs = wb.delete_objects(str(tmp_path), log.append, dry_run=True)

    assert (files, dirs) == (5, 1)
    assert _names(tmp_path) == before
    assert any(line.startswith("Would delete ") for line in log), log
    assert not any(line.startswith("Deleted ") for line in log), log


def test_delete_objects_is_case_insensitive(tmp_path):
    (tmp_path / "A.O").write_bytes(b"o")
    (tmp_path / "b.A").write_bytes(b"a")
    (tmp_path / "keep.o.txt").write_text("not an object\n", encoding="utf-8")

    files, dirs = wb.delete_objects(str(tmp_path), lambda m: None)

    assert (files, dirs) == (2, 0)
    assert _names(tmp_path) == ["keep.o.txt"]


def test_symlinked_pycache_is_unlinked_not_traversed(tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "important.txt").write_text("keep me\n", encoding="utf-8")
    os.symlink(real, tmp_path / "__pycache__")

    files, dirs = wb.delete_objects(str(tmp_path), lambda m: None)

    assert (files, dirs) == (0, 1)
    assert not (tmp_path / "__pycache__").exists()
    assert (real / "important.txt").read_text(encoding="utf-8") == "keep me\n"


def test_artefacts_are_kept_without_the_switch(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _add_artefacts(src)
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    assert (dst / "Proj" / "main.o").is_file()
    assert (dst / "Proj" / "__pycache__").is_dir()


# --------------------------------------------------------------------------- #
# the Eclipse runtime lock is dropped by the same switch
# --------------------------------------------------------------------------- #


def _add_lock(root):
    (root / ".metadata").mkdir(parents=True, exist_ok=True)
    (root / ".metadata" / ".lock").write_text("", encoding="utf-8")
    (root / ".metadata" / ".lock_info").write_text(
        "host=somehost\nprocess-id=1\nuser=someone\n", encoding="utf-8"
    )


def test_delete_objects_removes_the_eclipse_lock(tmp_path):
    _add_lock(tmp_path)
    log = []

    files, dirs = wb.delete_objects(str(tmp_path), log.append)

    assert (files, dirs) == (2, 0)
    assert not (tmp_path / ".metadata" / ".lock").exists()
    assert not (tmp_path / ".metadata" / ".lock_info").exists()
    assert (tmp_path / ".metadata").is_dir()  # the directory itself stays
    assert any(".lock_info" in line for line in log), log


def test_delete_objects_ignores_a_missing_lock(tmp_path):
    files, dirs = wb.delete_objects(str(tmp_path), lambda m: None)
    assert (files, dirs) == (0, 0)


def test_delete_objects_dry_run_reports_the_lock(tmp_path):
    _add_lock(tmp_path)
    log = []

    files, dirs = wb.delete_objects(str(tmp_path), log.append, dry_run=True)

    assert (files, dirs) == (2, 0)
    assert (tmp_path / ".metadata" / ".lock").exists()
    assert (tmp_path / ".metadata" / ".lock_info").exists()
    assert any(line.startswith("Would delete .metadata") for line in log), log


def _add_stale_lock(root):
    """A lock whose process is already gone (so the run is not cancelled)."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=30)
    (root / ".metadata" / ".lock").write_text("", encoding="utf-8")
    (root / ".metadata" / ".lock_info").write_text(
        "#Wed Dec 30 13:52:45 AEDT 2026\n"
        f"host={platform.node()}\n"
        f"process-id={proc.pid}\n"
        "user=alex\n",
        encoding="utf-8",
    )


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_lock_is_copied_when_the_switch_is_absent(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _add_stale_lock(src)
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    assert (dst / ".metadata" / ".lock").is_file()
    assert (dst / ".metadata" / ".lock_info").is_file()


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_delete_obj_leaves_the_copy_unlocked(make_workspace, run_main, tmp_path):
    """A stale lock in the source is reported, copied, then removed from the copy."""
    src = make_workspace()
    _add_stale_lock(src)
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--delete-obj", src, dst)

    assert exit_code is None
    assert "is a stale lock" in out
    assert not (dst / ".metadata" / ".lock").exists()
    assert not (dst / ".metadata" / ".lock_info").exists()
    assert (dst / ".metadata").is_dir()
    assert "Deleted .metadata/.lock_info" in out.replace(os.sep, "/")
    # the original keeps its files
    assert (src / ".metadata" / ".lock").is_file()
    assert (src / ".metadata" / ".lock_info").is_file()


def test_delete_obj_removes_artefacts_from_the_copy_only(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    _add_artefacts(src)
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--delete-obj", src, dst)

    assert exit_code is None
    assert _names(dst / "Proj") == [
        "Makefile",
        "module.py",
    ]
    assert "Object cleanup: removed 5 file(s) and 1 __pycache__ folder(s)" in out
    assert "Deleted Proj/main.o" in out.replace(os.sep, "/")
    # the original is untouched
    assert (src / "Proj" / "main.o").is_file()
    assert (src / "Proj" / "__pycache__").is_dir()
    log = (dst / "copyworkbench.log").read_text(encoding="utf-8")
    assert "Object cleanup: removed 5 file(s) and 1 __pycache__ folder(s)" in log


def test_delete_obj_underscore_alias(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _add_artefacts(src)
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--delete_obj", src, dst)

    assert exit_code is None
    assert not (dst / "Proj" / "main.o").exists()
    assert "Object cleanup:" in out


def test_delete_obj_dry_run_reports_and_removes_nothing(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    _add_artefacts(src)
    before = _names(src)
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--dry-run", "--delete-obj", src, dst)

    assert exit_code is None
    assert "Would delete Proj/main.o" in out.replace(os.sep, "/")
    assert (
        "DRY RUN: would remove 5 file(s) and 1 __pycache__ folder(s) "
        "(--delete-obj)" in out
    )
    assert _names(src) == before
    assert not dst.exists()


def test_delete_obj_is_shown_in_help(make_workspace, run_main, tmp_path):
    src = make_workspace()

    exit_code, out = run_main(
        "--help", "--delete-obj", "--source", src, "--dest", tmp_path / "ws_new"
    )

    assert exit_code == 0
    assert "--delete-obj" in out
    assert "delete objects    : yes" in out


def test_delete_obj_default_is_no_in_help(make_workspace, run_main, tmp_path):
    src = make_workspace()

    exit_code, out = run_main(
        "--help", "--source", src, "--dest", tmp_path / "ws_new"
    )

    assert exit_code == 0
    assert "delete objects    : no" in out
