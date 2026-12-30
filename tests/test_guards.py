"""Guards that cancel a run before anything is copied or rewritten.

The three dangerous cases detected here are:

1. a symlink in the original workspace that would make the rewrite pass write
   through to a file outside the copy;
2. a destination nested in the original workspace, or one that contains it;
3. Eclipse still running on the original workspace - decided from
   .metadata/.lock plus .metadata/.lock_info (host, user, process-id): a lock
   whose process is gone is *stale* and only produces a NOTE, a lock held by a
   live Eclipse process cancels the run, and a lock that cannot be verified
   (no .lock_info, another host, platform without pid probing) cancels unless
   --ignore-lock is passed.

On top of those the destination must be missing or an empty directory.  Every
guard is checked at unit level (validate()/find_unsafe_symlinks()/
workspace_lock()) and through the CLI, in a real run and in --dry-run, so the
message and the "nothing was written" promise are covered.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

import pytest

import EclipseWorkBench_copy as wb

# --------------------------------------------------------------------------- #
# validate() on a clean pair
# --------------------------------------------------------------------------- #


def test_clean_pair_has_no_problems(make_workspace, tmp_path):
    src = make_workspace()
    assert wb.validate(str(src), str(tmp_path / "ws_new")) == []


# --------------------------------------------------------------------------- #
# case 1: symlinks pointing outside the copy
# --------------------------------------------------------------------------- #


def test_absolute_symlink_to_outside_is_flagged(make_workspace, tmp_path):
    src = make_workspace(files={"real.txt": "x\n"})
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    os.symlink(outside, src / "link.txt")

    unsafe = wb.find_unsafe_symlinks(str(src))

    assert unsafe == [("link.txt", f"absolute link -> {outside}")]


def test_absolute_symlink_into_the_workspace_is_flagged(make_workspace):
    """In the copy it would still point at the ORIGINAL file."""
    src = make_workspace(files={"real.txt": "x\n"})
    os.symlink(src / "real.txt", src / "link.txt")

    assert [rel for rel, _ in wb.find_unsafe_symlinks(str(src))] == ["link.txt"]


def test_escaping_relative_symlink_is_flagged(make_workspace, tmp_path):
    src = make_workspace()
    (tmp_path / "outside.txt").write_text("outside\n", encoding="utf-8")
    os.symlink("../outside.txt", src / "link.txt")

    unsafe = wb.find_unsafe_symlinks(str(src))

    assert [rel for rel, _ in unsafe] == ["link.txt"]
    assert "leaves the workspace" in unsafe[0][1]


def test_dangling_symlink_is_flagged(make_workspace, tmp_path):
    src = make_workspace()
    os.symlink(str(tmp_path / "missing.txt"), src / "dangling.txt")

    assert [rel for rel, _ in wb.find_unsafe_symlinks(str(src))] == ["dangling.txt"]


def test_relative_symlink_inside_the_workspace_is_fine(make_workspace):
    src = make_workspace(files={"real.txt": "x\n"})
    os.symlink("real.txt", src / "link.txt")

    assert wb.find_unsafe_symlinks(str(src)) == []


def test_symlink_to_an_outside_directory_is_ignored(make_workspace, tmp_path):
    src = make_workspace()
    other = tmp_path / "other"
    other.mkdir()
    os.symlink(other, src / "linked_dir")

    assert wb.find_unsafe_symlinks(str(src)) == []


def test_symlink_guard_cancels_a_real_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    outside = tmp_path / "outside.txt"
    original = f"shared={src}\n"
    outside.write_text(original, encoding="utf-8")
    os.symlink(outside, src / "MyProject.link")
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "symlink" in out
    assert "MyProject.link" in out
    assert "Cancelled: nothing was copied." in out
    assert not dst.exists()
    assert outside.read_text(encoding="utf-8") == original


def test_symlink_guard_cancels_a_dry_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    outside = tmp_path / "outside.txt"
    outside.write_text(f"shared={src}\n", encoding="utf-8")
    os.symlink(outside, src / "MyProject.link")

    exit_code, out = run_main("--dry-run", src, tmp_path / "ws_new")

    assert exit_code == 1
    assert "symlink" in out
    assert "DRY RUN" not in out
    assert not (tmp_path / "ws_new").exists()


# --------------------------------------------------------------------------- #
# case 2: destination nested in / around the source
# --------------------------------------------------------------------------- #


def test_destination_inside_the_source_is_refused(make_workspace, run_main):
    src = make_workspace()
    dst = src / "copy"

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "is inside the original workspace" in out
    assert not dst.exists()


def test_destination_inside_the_source_is_refused_in_dry_run(make_workspace, run_main):
    src = make_workspace()
    dst = src / "copy"

    exit_code, out = run_main("--dry-run", src, dst)

    assert exit_code == 1
    assert "is inside the original workspace" in out
    assert not dst.exists()


def test_destination_containing_the_source_is_refused(make_workspace, run_main, tmp_path):
    src = make_workspace("parent/ws")

    exit_code, out = run_main("--source", src, "--dest", tmp_path / "parent")

    assert exit_code == 1
    assert "contains the original workspace" in out


def test_deeply_nested_destination_is_refused(make_workspace, run_main):
    src = make_workspace()

    exit_code, out = run_main(src, src / "a" / "b" / "c")

    assert exit_code == 1
    assert "is inside the original workspace" in out


# --------------------------------------------------------------------------- #
# case 3: Eclipse still running on the original workspace
# --------------------------------------------------------------------------- #

# Taken verbatim from a real workspace left behind by a killed Eclipse.
LOCK_INFO_SAMPLE = (
    "#Wed Dec 30 13:52:45 AEDT 2026\n"
    "display=\\:0\n"
    "host=Alex-Admin-L\n"
    "process-id=956970\n"
    "user=alex\n"
)


def _dead_pid():
    """Return the pid of a process that has certainly exited."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=30)
    return proc.pid


def _write_lock(src, pid=None, host=None, user="alex", since=None, info=True):
    """Create .metadata/.lock, plus a .lock_info describing the holder."""
    (src / ".metadata" / ".lock").write_text("", encoding="utf-8")
    if not info:
        return
    lines = []
    if since:
        lines.append(f"#{since}")
    if host is not None:
        lines.append(f"host={host}")
    if pid is not None:
        lines.append(f"process-id={pid}")
    if user is not None:
        lines.append(f"user={user}")
    (src / ".metadata" / ".lock_info").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


@pytest.fixture
def fake_eclipse():
    """A live process whose command line mentions "eclipse" (stands in for Eclipse)."""
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", "eclipse"]
    )
    try:
        yield proc.pid
    finally:
        proc.terminate()
        proc.wait(timeout=30)


@pytest.fixture
def other_process():
    """A live process that is clearly not Eclipse (e.g. a recycled pid)."""
    if shutil.which("sleep") is None:
        pytest.skip("needs the sleep(1) command")
    proc = subprocess.Popen(["sleep", "60"])
    try:
        yield proc.pid
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def test_free_workspace_has_no_lock(make_workspace):
    lock = wb.workspace_lock(str(make_workspace()))

    assert lock["present"] is False
    assert lock["status"] == "none"
    assert lock["path"].endswith(os.path.join(".metadata", ".lock"))


def test_lock_info_is_parsed(make_workspace):
    src = make_workspace()
    (src / ".metadata" / ".lock_info").write_text(LOCK_INFO_SAMPLE, encoding="utf-8")

    assert wb.read_lock_info(str(src)) == {
        "since": "Wed Dec 30 13:52:45 AEDT 2026",
        "display": ":0",
        "host": "Alex-Admin-L",
        "process-id": "956970",
        "user": "alex",
    }


def test_missing_lock_info_is_an_empty_dict(make_workspace):
    assert wb.read_lock_info(str(make_workspace())) == {}


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_lock_held_by_live_eclipse_is_running(make_workspace, fake_eclipse):
    src = make_workspace()
    _write_lock(src, pid=fake_eclipse, host=platform.node(),
                since="Wed Dec 30 13:52:45 AEDT 2026")

    lock = wb.workspace_lock(str(src))

    assert lock["status"] == "running"
    assert lock["pid"] == fake_eclipse
    assert lock["user"] == "alex"
    assert lock["host"] == platform.node()
    assert lock["since"] == "Wed Dec 30 13:52:45 AEDT 2026"
    assert wb.eclipse_running(str(src)) is True


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_lock_with_dead_pid_is_stale(make_workspace):
    """Eclipse was killed and left .lock behind - that is not a running Eclipse."""
    src = make_workspace()
    pid = _dead_pid()
    _write_lock(src, pid=pid, host=platform.node())

    lock = wb.workspace_lock(str(src))

    assert lock["status"] == "stale"
    assert f"process {pid} is no longer running" in lock["detail"]
    assert wb.eclipse_running(str(src)) is False


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_lock_whose_pid_belongs_to_another_program_is_stale(
    make_workspace, other_process
):
    src = make_workspace()
    _write_lock(src, pid=other_process, host=platform.node())

    lock = wb.workspace_lock(str(src))

    assert lock["status"] == "stale"
    assert "not Eclipse" in lock["detail"]


def test_lock_without_lock_info_is_unknown(make_workspace):
    src = make_workspace()
    _write_lock(src, info=False)

    lock = wb.workspace_lock(str(src))

    assert lock["status"] == "unknown"
    assert "no usable .lock_info" in lock["detail"]
    assert wb.eclipse_running(str(src)) is False


def test_lock_from_another_host_is_unknown(make_workspace):
    src = make_workspace()
    _write_lock(src, pid=os.getpid(), host="SOME-OTHER-HOST")

    lock = wb.workspace_lock(str(src))

    assert lock["status"] == "unknown"
    assert "SOME-OTHER-HOST" in lock["detail"]


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_running_eclipse_cancels_a_real_run(
    make_workspace, run_main, tmp_path, fake_eclipse
):
    src = make_workspace()
    _write_lock(src, pid=fake_eclipse, host=platform.node(), user="alex",
                since="Wed Dec 30 13:52:45 AEDT 2026")
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "Eclipse is running on the original workspace" in out
    assert f"process {fake_eclipse}" in out
    assert "user alex" in out
    assert "Wed Dec 30 13:52:45 AEDT 2026" in out
    assert "Cancelled: nothing was copied." in out
    assert not dst.exists()


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_running_eclipse_cancels_a_dry_run(
    make_workspace, run_main, tmp_path, fake_eclipse
):
    src = make_workspace()
    _write_lock(src, pid=fake_eclipse, host=platform.node())

    exit_code, out = run_main("--dry-run", src, tmp_path / "ws_new")

    assert exit_code == 1
    assert "Eclipse is running on the original workspace" in out
    assert "DRY RUN" not in out


def test_unknown_lock_cancels_a_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _write_lock(src, info=False)
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "may be locked by Eclipse" in out
    assert "--ignore-lock" in out
    assert not dst.exists()


def test_other_host_lock_cancels_a_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _write_lock(src, pid=os.getpid(), host="SOME-OTHER-HOST")

    exit_code, out = run_main(src, tmp_path / "ws_new")

    assert exit_code == 1
    assert "may be locked by Eclipse" in out
    assert "SOME-OTHER-HOST" in out


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_stale_lock_does_not_cancel_and_is_reported(make_workspace, run_main, tmp_path):
    """The reported case: Eclipse is closed but .lock and .lock_info remain."""
    src = make_workspace()
    pid = _dead_pid()
    _write_lock(src, pid=pid, host=platform.node(), user="alex",
                since="Wed Dec 30 13:52:45 AEDT 2026")
    dst = tmp_path / "ws_new"

    exit_code, out = run_main(src, dst)

    assert exit_code is None
    assert "NOTE:" in out
    assert "is a stale lock" in out
    assert f"process {pid} is no longer running" in out
    assert "user alex" in out
    assert "delete .metadata/.lock and .metadata/.lock_info" in out
    assert (dst / "copyworkbench.log").is_file()
    log = (dst / "copyworkbench.log").read_text(encoding="utf-8")
    assert "is a stale lock" in log


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_stale_lock_does_not_cancel_a_dry_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _write_lock(src, pid=_dead_pid(), host=platform.node())
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--dry-run", src, dst)

    assert exit_code is None
    assert "DRY RUN" in out
    assert "is a stale lock" in out
    assert not dst.exists()


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_ignore_lock_allows_a_run_with_a_live_lock(
    make_workspace, run_main, tmp_path, fake_eclipse
):
    src = make_workspace()
    _write_lock(src, pid=fake_eclipse, host=platform.node())
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--ignore-lock", src, dst)

    assert exit_code is None
    assert "NOTE: workspace lock check skipped (--ignore-lock)" in out
    assert (dst / "copyworkbench.log").is_file()


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_ignore_lock_is_reported_in_help(
    make_workspace, run_main, tmp_path, fake_eclipse
):
    src = make_workspace()
    _write_lock(src, pid=fake_eclipse, host=platform.node())

    exit_code, out = run_main(
        "--help", "--ignore-lock", "--source", src, "--dest", tmp_path / "ws_new"
    )

    assert exit_code == 0
    assert "ignore lock       : yes" in out
    assert "Warnings for the current values:" not in out
    assert "NOTE: workspace lock check skipped (--ignore-lock)" in out


@pytest.mark.skipif(os.name == "nt", reason="pid probing is POSIX only")
def test_help_shows_the_stale_lock_note(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _write_lock(src, pid=_dead_pid(), host=platform.node())

    exit_code, out = run_main(
        "--help", "--source", src, "--dest", tmp_path / "ws_new"
    )

    assert exit_code == 0
    assert "Notes for the current values:" in out
    assert "is a stale lock" in out
    assert "Warnings for the current values:" not in out


# --------------------------------------------------------------------------- #
# destination state
# --------------------------------------------------------------------------- #


def test_destination_that_is_a_file_is_refused(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"
    dst.write_text("i am a file", encoding="utf-8")

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "destination exists and is not a directory" in out
    assert dst.read_text(encoding="utf-8") == "i am a file"


def test_destination_with_contents_is_refused_and_reports_the_count(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    dst = tmp_path / "ws_new"
    dst.mkdir()
    (dst / "one.txt").write_text("1", encoding="utf-8")
    (dst / "two.txt").write_text("2", encoding="utf-8")

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "destination already exists and is not empty" in out
    assert "(2 item(s))" in out
    assert sorted(p.name for p in dst.iterdir()) == ["one.txt", "two.txt"]


# --------------------------------------------------------------------------- #
# several problems are reported together
# --------------------------------------------------------------------------- #


def test_all_problems_are_reported_together(make_workspace, run_main, tmp_path):
    src = make_workspace("not_a_workspace", metadata=False, files={"a.txt": "x\n"})
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "old.txt").write_text("old", encoding="utf-8")

    exit_code, out = run_main(src, busy)

    assert exit_code == 1
    assert "is not an Eclipse workspace" in out
    assert "destination already exists and is not empty" in out
    assert sum(1 for line in out.splitlines() if line.startswith("ERROR: ")) >= 2
    assert "Cancelled: nothing was copied." in out


def test_nothing_is_written_when_a_guard_fires(make_workspace, run_main, tmp_path):
    src = make_workspace()
    (src / ".metadata" / ".lock").write_text("", encoding="utf-8")
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main("--dry-run", src, dst)

    assert exit_code == 1
    assert not dst.exists()
    assert not (src / "copyworkbench.log").exists()
