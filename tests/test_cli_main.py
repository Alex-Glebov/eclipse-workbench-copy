"""End-to-end tests for EclipseWorkBench_copy.main().

Most tests call main() in-process through the run_main fixture (fast, keeps
stdout); two tests run the script as a real subprocess to prove the CLI entry
point works on its own.
"""

from __future__ import annotations

import os

import pytest


def _populate(src, files=()):
    """Write files whose content embeds ``src``; return the written mapping."""
    written = {}
    for rel, template in files:
        content = template.format(root=src)
        path = src / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written[rel] = content
    return written


# --------------------------------------------------------------------------- #
# success path
# --------------------------------------------------------------------------- #


def test_successful_run_copies_and_rewrites(make_workspace, run_main, tmp_path):
    src = make_workspace("ws_alpha")
    _populate(
        src,
        [
            (
                ".metadata/.plugins/org.eclipse.debug.core/prefs.txt",
                "last={root}/project\n",
            ),
            (".metadata/.plugins/other.txt", "unrelated value\n"),
            ("MyProject/.classpath", '<classpathentry path="{root}/MyProject/src"/>\n'),
        ],
    )
    (src / "MyProject" / "lib.jar").write_bytes(b"PK\x03\x04" + str(src).encode())
    dst = tmp_path / "ws_beta"

    exit_code, out = run_main(src, dst)

    assert exit_code is None
    assert dst.is_dir()
    prefs = (dst / ".metadata/.plugins/org.eclipse.debug.core/prefs.txt").read_text(
        encoding="utf-8"
    )
    assert prefs == f"last={dst}/project\n"
    classpath = (dst / "MyProject" / ".classpath").read_text(encoding="utf-8")
    assert classpath == f'<classpathentry path="{dst}/MyProject/src"/>\n'
    assert (dst / ".metadata/.plugins/other.txt").read_text(encoding="utf-8") == (
        "unrelated value\n"
    )
    assert f"Log written to: {dst / 'copyworkbench.log'}" in out


def test_log_file_records_counts(make_workspace, run_main, tmp_path):
    src = make_workspace("ws_alpha")
    _populate(
        src,
        [
            (".metadata/.plugins/prefs.txt", "a={root}\nb={root}\n"),
            (".metadata/.plugins/other.txt", "nothing here\n"),
            ("MyProject/.project", "<project>{root}/MyProject</project>\n"),
        ],
    )
    (src / "MyProject" / "lib.jar").write_bytes(b"\x00\x01" + str(src).encode())
    dst = tmp_path / "ws_beta"

    exit_code, _ = run_main(src, dst)
    assert exit_code is None

    log = (dst / "copyworkbench.log").read_text(encoding="utf-8")
    assert f"Source workspace : {src}" in log
    assert f"Dest workspace   : {dst}" in log
    assert "Copied tree:" in log
    # 3 text files scanned (the .jar is binary, the .log is written afterwards),
    # 2 modified: prefs.txt (2 replacements) + .project (1) = 3 total.
    assert (
        "Scan complete: 3 text files scanned, 2 modified, 3 total replacements." in log
    )
    assert log.endswith("\n")


def test_binary_files_are_copied_but_not_rewritten(make_workspace, run_main, tmp_path):
    src = make_workspace()
    payload = b"PK\x03\x04" + str(src).encode() + b"\x00"
    (src / "lib.jar").write_bytes(payload)
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    assert (dst / "lib.jar").read_bytes() == payload


def test_vcs_and_node_modules_are_copied_but_not_rewritten(
    make_workspace, run_main, tmp_path
):
    src = make_workspace()
    written = _populate(
        src,
        [
            (".git/config", "[core]\n\tworktree = {root}\n"),
            (".svn/entries", "{root}\n"),
            (".hg/hgrc", "worktree={root}\n"),
            ("node_modules/pkg/index.js", "// {root}\n"),
        ],
    )
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    for rel, content in written.items():
        assert (dst / rel).read_text(encoding="utf-8") == content, rel
    log = (dst / "copyworkbench.log").read_text(encoding="utf-8")
    assert "Scan complete: 0 text files scanned, 0 modified, 0 total replacements." in log


def test_source_workspace_is_left_untouched(make_workspace, run_main, tmp_path):
    src = make_workspace()
    written = _populate(src, [(".metadata/.plugins/prefs.txt", "last={root}\n")])
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    assert (src / ".metadata/.plugins/prefs.txt").read_text(encoding="utf-8") == (
        written[".metadata/.plugins/prefs.txt"]
    )
    assert not (src / "copyworkbench.log").exists()


def test_symlink_inside_workspace_is_preserved(make_workspace, run_main, tmp_path):
    src = make_workspace(files={"MyProject/target.txt": "plain\n"})
    os.symlink("target.txt", src / "MyProject" / "link.txt")
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    copied = dst / "MyProject" / "link.txt"
    assert copied.is_symlink()
    assert os.readlink(copied) == "target.txt"


def test_destination_parent_directories_are_created(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "nested" / "deeper" / "ws_new"

    exit_code, _ = run_main(src, dst)

    assert exit_code is None
    assert (dst / "copyworkbench.log").is_file()


def test_relative_arguments_are_accepted(make_workspace, run_main, monkeypatch, tmp_path):
    src = make_workspace()
    _populate(src, [(".metadata/.plugins/prefs.txt", "last={root}\n")])
    monkeypatch.chdir(tmp_path)

    exit_code, _ = run_main("ws", "ws_new")

    assert exit_code is None
    assert (tmp_path / "ws_new" / "copyworkbench.log").is_file()


# --------------------------------------------------------------------------- #
# argument / validation failures
# --------------------------------------------------------------------------- #


def test_no_arguments_defaults_to_current_directory(
    make_workspace, run_main, monkeypatch
):
    """Both locations default to the current directory, i.e. the same path."""
    src = make_workspace()
    monkeypatch.chdir(src)

    exit_code, out = run_main()

    assert exit_code == 1
    assert "source and destination are the same directory" in out
    assert "--dest PATH" in out
    assert "Cancelled: nothing was copied." in out


def test_unknown_option_is_rejected(run_main, tmp_path):
    exit_code, out = run_main("--nope", tmp_path / "ws_new")

    assert exit_code == 1
    assert "unknown option: --nope" in out
    assert "usage: EclipseWorkBench_copy.py" in out


def test_option_without_value_is_rejected(run_main):
    exit_code, out = run_main("--source")

    assert exit_code == 1
    assert "--source needs a path argument" in out
    assert "usage: EclipseWorkBench_copy.py" in out


def test_option_given_twice_is_rejected(run_main, make_workspace):
    src = make_workspace()

    exit_code, out = run_main("--source", src, "--source", src)

    assert exit_code == 1
    assert "--source given more than once" in out


def test_extra_path_argument_is_rejected(run_main, make_workspace, tmp_path):
    src = make_workspace()

    exit_code, out = run_main(src, tmp_path / "a", tmp_path / "b")

    assert exit_code == 1
    assert "unexpected extra path argument" in out


def test_missing_source_directory_is_reported(run_main, tmp_path):
    exit_code, out = run_main(tmp_path / "nope", tmp_path / "ws_new")

    assert exit_code == 1
    assert "source directory does not exist" in out
    assert not (tmp_path / "ws_new").exists()


def test_directory_without_metadata_is_rejected(make_workspace, run_main, tmp_path):
    src = make_workspace(metadata=False, files={"readme.txt": "not a workspace"})

    exit_code, out = run_main(src, tmp_path / "ws_new")

    assert exit_code == 1
    assert "is not an Eclipse workspace" in out
    assert not (tmp_path / "ws_new").exists()


def test_same_source_and_destination_is_refused(make_workspace, run_main):
    src = make_workspace()

    exit_code, out = run_main(src, src)

    assert exit_code == 1
    assert "source and destination are the same" in out
    assert (src / ".metadata").is_dir()
    assert not (src / "copyworkbench.log").exists()


def test_existing_destination_is_refused(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"
    dst.mkdir()
    (dst / "keep.txt").write_text("keep", encoding="utf-8")

    exit_code, out = run_main(src, dst)

    assert exit_code == 1
    assert "destination already exists" in out
    assert (dst / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert not (dst / "copyworkbench.log").exists()


def test_existing_empty_destination_is_allowed(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"
    dst.mkdir()

    exit_code, out = run_main(src, dst)

    assert exit_code is None
    assert (dst / "copyworkbench.log").is_file()
    assert "Copied tree:" in out


# --------------------------------------------------------------------------- #
# real subprocess runs
# --------------------------------------------------------------------------- #


def test_cli_subprocess_success(make_workspace, run_script, tmp_path):
    src = make_workspace()
    _populate(src, [(".metadata/.plugins/prefs.txt", "last={root}\n")])
    dst = tmp_path / "ws_new"

    result = run_script(src, dst)

    assert result.returncode == 0, result.stderr
    assert "Log written to" in result.stdout
    assert (dst / "copyworkbench.log").is_file()


def test_cli_subprocess_failure_exit_code(run_script, tmp_path):
    result = run_script(tmp_path / "missing", tmp_path / "ws_new")

    assert result.returncode == 1
    assert "ERROR: source directory does not exist" in result.stdout


# --------------------------------------------------------------------------- #
# switches --source / --dest
# --------------------------------------------------------------------------- #


def test_source_and_dest_switches(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _populate(src, [(".metadata/.plugins/prefs.txt", "last={root}\n")])
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--source", src, "--dest", dst)

    assert exit_code is None
    assert (dst / "copyworkbench.log").is_file()
    assert (dst / ".metadata/.plugins/prefs.txt").read_text(encoding="utf-8") == (
        f"last={dst}\n"
    )


def test_equals_form_of_the_switches(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main(f"--source={src}", f"--dest={dst}")

    assert exit_code is None
    assert dst.is_dir()


def test_positional_path_fills_the_missing_switch(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"

    exit_code, _ = run_main("--source", src, dst)

    assert exit_code is None
    assert (dst / "copyworkbench.log").is_file()


def test_source_defaults_to_the_current_directory(
    make_workspace, run_main, tmp_path, monkeypatch
):
    src = make_workspace()
    _populate(src, [(".metadata/.plugins/prefs.txt", "last={root}\n")])
    dst = tmp_path / "ws_new"
    monkeypatch.chdir(src)

    exit_code, _ = run_main("--dest", dst)

    assert exit_code is None
    assert (dst / ".metadata/.plugins/prefs.txt").read_text(encoding="utf-8") == (
        f"last={dst}\n"
    )


def test_destination_defaults_to_the_current_directory(
    make_workspace, run_main, tmp_path, monkeypatch
):
    src = make_workspace()
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "busy.txt").write_text("x", encoding="utf-8")
    monkeypatch.chdir(busy)

    exit_code, out = run_main("--source", src)

    assert exit_code == 1
    assert "destination already exists and is not empty" in out


# --------------------------------------------------------------------------- #
# --dry-run
# --------------------------------------------------------------------------- #


def _snapshot(root):
    """Return {relative path: bytes} for every file under ``root``."""
    data = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = os.path.join(dirpath, name)
            data[os.path.relpath(path, root)] = open(path, "rb").read()
    return data


def test_dry_run_reports_and_writes_nothing(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _populate(
        src,
        [
            (".metadata/.plugins/prefs.txt", "a={root}\nb={root}\n"),
            ("Proj/.classpath", '<cp path="{root}/Proj"/>\n'),
        ],
    )
    before = _snapshot(src)
    dst = tmp_path / "ws_new"
    prefs_rel = os.path.join(".metadata", ".plugins", "prefs.txt")
    classpath_rel = os.path.join("Proj", ".classpath")

    exit_code, out = run_main("--dry-run", "--source", src, "--dest", dst)

    assert exit_code is None
    assert "DRY RUN - nothing will be written" in out
    assert f"Would rewrite {prefs_rel}: 2 replacement(s)" in out
    assert f"Would rewrite {classpath_rel}: 1 replacement(s)" in out
    assert (
        "DRY RUN summary: 2 text files scanned, 2 would be modified, "
        "3 total replacements. Nothing was written." in out
    )
    assert not dst.exists()
    assert _snapshot(src) == before


def test_dry_run_counts_match_the_real_run(make_workspace, run_main, tmp_path):
    src = make_workspace()
    _populate(
        src,
        [
            (".metadata/.plugins/prefs.txt", "a={root}\nb={root}\n"),
            ("Proj/.classpath", '<cp path="{root}/Proj"/>\n'),
        ],
    )

    _, dry_out = run_main("--dry-run", "--source", src, "--dest", tmp_path / "ws_new")
    exit_code, real_out = run_main("--source", src, "--dest", tmp_path / "ws_new2")

    assert exit_code is None
    assert "2 text files scanned, 2 would be modified, 3 total replacements." in dry_out
    assert "Scan complete: 2 text files scanned, 2 modified, 3 total replacements." in (
        real_out
    )


def test_dry_run_cancels_on_problems(make_workspace, run_main, tmp_path):
    src = make_workspace(metadata=False)

    exit_code, out = run_main("--dry-run", "--source", src, "--dest", tmp_path / "new")

    assert exit_code == 1
    assert "is not an Eclipse workspace" in out
    assert "DRY RUN" not in out
    assert not (tmp_path / "new").exists()


# --------------------------------------------------------------------------- #
# --help
# --------------------------------------------------------------------------- #


def test_help_explains_switches_and_actual_values(
    make_workspace, run_main, tmp_path, monkeypatch
):
    src = make_workspace()
    dst = tmp_path / "ws_new"
    monkeypatch.chdir(tmp_path)

    exit_code, out = run_main("--help", "--source", src, "--dest", dst)

    assert exit_code == 0
    for switch in ("--help", "--source", "--dest", "--dry-run"):
        assert switch in out
    assert "Values for this invocation:" in out
    assert f"current directory : {tmp_path}" in out
    assert f"source            : {src}  [given]" in out
    assert f"destination       : {dst}  [given]" in out
    assert "dry run           : no" in out
    assert "Checks for the current values: all clear." in out
    assert "WARNING" not in out
    assert not dst.exists()


def test_help_shows_the_current_directory_as_the_default(
    make_workspace, run_main, monkeypatch
):
    src = make_workspace()
    monkeypatch.chdir(src)

    exit_code, out = run_main("--help")

    assert exit_code == 0
    assert f"current directory : {src}" in out
    assert f"source            : {src}  [default: current directory]" in out
    assert f"destination       : {src}  [default: current directory]" in out
    assert "dry run           : no" in out


def test_help_reports_the_dry_run_flag(make_workspace, run_main, tmp_path):
    src = make_workspace()
    dst = tmp_path / "ws_new"

    exit_code, out = run_main("--help", "--dry-run", "--source", src, "--dest", dst)

    assert exit_code == 0
    assert "dry run           : yes" in out


def test_help_warns_about_the_current_values(make_workspace, run_main, monkeypatch):
    bad = make_workspace("no_metadata", metadata=False, files={"a.txt": "x\n"})
    monkeypatch.chdir(bad)

    exit_code, out = run_main("--help")

    assert exit_code == 0
    assert "Warnings for the current values:" in out
    assert "WARNING: source and destination are the same directory" in out
    assert "WARNING: " in out and "is not an Eclipse workspace" in out
    assert "WARNING: destination already exists and is not empty" in out


def test_help_short_form(make_workspace, run_main, tmp_path):
    src = make_workspace()

    exit_code, out = run_main("-h", "--source", src, "--dest", tmp_path / "ws_new")

    assert exit_code == 0
    assert "Options:" in out


def test_help_via_subprocess(run_script):
    result = run_script("--help")

    assert result.returncode == 0
    assert "--source" in result.stdout
    assert "--dest" in result.stdout
    assert "Values for this invocation:" in result.stdout
