"""Shared fixtures for the EclipseWorkBench_copy test suite.

The module under test lives in ``src/`` and is imported by module name, so the
suite puts that directory on ``sys.path`` before test collection (``pytest.ini``
does the same via ``pythonpath = src`` for plain ``pytest`` invocations).

Standard library + pytest only, exactly like the code under test.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPT = SRC_DIR / "EclipseWorkBench_copy.py"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import EclipseWorkBench_copy as wb  # noqa: E402  (import after the sys.path tweak)


@pytest.fixture
def src_dir() -> Path:
    """Absolute path of the directory holding the module under test."""
    return SRC_DIR


@pytest.fixture
def script_path() -> Path:
    """Absolute path of the CLI script, for subprocess runs."""
    return SCRIPT


@pytest.fixture
def make_workspace(tmp_path):
    """Factory that builds a fake Eclipse workspace on disk and returns its Path.

    Every workspace gets a ``.metadata/.plugins`` directory (so it passes
    ``is_eclipse_workspace``) unless ``metadata=False`` is passed.
    """

    def _make(name="ws", *, files=None, dirs=None, metadata=True):
        root = tmp_path / name
        root.mkdir(parents=True, exist_ok=True)
        if metadata:
            (root / ".metadata" / ".plugins").mkdir(parents=True, exist_ok=True)
        for rel in dirs or ():
            (root / rel).mkdir(parents=True, exist_ok=True)
        for rel, content in (files or {}).items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
        return root

    return _make


@pytest.fixture
def run_main(monkeypatch):
    """Call ``wb.main()`` in-process with the given argv.

    Returns ``(exit_code, stdout)`` where ``exit_code`` is ``None`` when
    ``main()`` returned normally (success path) and the ``SystemExit`` code
    otherwise.
    """

    def _run(*args):
        monkeypatch.setattr(
            sys, "argv", ["EclipseWorkBench_copy.py", *[str(a) for a in args]]
        )
        out = io.StringIO()
        exit_code = None
        with contextlib.redirect_stdout(out):
            try:
                wb.main()
            except SystemExit as exc:
                exit_code = exc.code
        return exit_code, out.getvalue()

    return _run


@pytest.fixture
def run_script():
    """Run the script as a real subprocess and return the CompletedProcess.

    ``hash_seed`` pins ``PYTHONHASHSEED``, which the regression tests in
    tests/test_regressions.py use to prove that the rewritten path style does
    not depend on the hash seed any more.
    """

    def _run(*args, hash_seed=None, cwd=None):
        env = dict(os.environ)
        if hash_seed is not None:
            env["PYTHONHASHSEED"] = str(hash_seed)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *[str(a) for a in args]],
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd,
        )

    return _run
