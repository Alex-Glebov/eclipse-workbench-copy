"""End-to-end tests for EclipseWorkBench_copy.main().

Most tests call main() in-process through the run_main fixture (fast, keeps
stdout); two tests run the script as a real subprocess to prove the CLI entry
point works on its own.
"""

from __future__ import annotations

import os

import pytest


def _norm(text: str) -> str:
    """Compare paths ignoring slash style.

    normalize_variants() can pair a forward-slash old path with a backslash new
    path (see tests/test_known_defects.py), so functional tests assert on the
    slash-normalised text while the defect test pins the exact style.
    """
    return text.replace("\\", "/")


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
    # Names deliberately do not extend each other ("ws_alpha" -> "ws_beta"): when
    # the destination name is a prefix-extension of the source name ("ws" ->
    # "ws_new") a defective variant pairing can substitute the path twice, see
    # tests/test_known_defects.py.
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
    assert _norm(prefs) == _norm(f"last={dst}/project\n")
    classpath = (dst / "MyProject" / ".classpath").read_text(encoding="utf-8")
    assert _norm(classpath) == _norm(f'<classpathentry path="{dst}/MyProject/src"/>\n')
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


@pytest.mark.parametrize("extra", [0, 1, 3])
def test_wrong_argument_count_prints_usage(run_main, make_workspace, tmp_path, extra):
    src = make_workspace()
    args = [src, tmp_path / "ws_new", tmp_path / "ws_third"][:extra]

    exit_code, out = run_main(*args)

    assert exit_code == 1
    assert "Usage:" in out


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
