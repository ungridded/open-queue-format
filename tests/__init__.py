# SPDX-License-Identifier: MIT
"""Automated test suite for Open Queue Format (OQF) v0.1.

Compatible with both Python stdlib `unittest` (`python3 -m unittest discover -s tests -v`)
and `pytest`, requiring zero third-party test dependencies.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
from pathlib import Path
import sys
from types import ModuleType
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATE_SCRIPT = REPO_ROOT / "skills" / "oqf-manage" / "scripts" / "validate.py"
SCAN_SCRIPT = REPO_ROOT / "skills" / "oqf-work" / "scripts" / "scan.py"


def load_script_module(module_name: str, script_path: Path) -> ModuleType:
    """Import a standalone script file by path into a fresh or named module."""
    existing = sys.modules.get(module_name)
    if existing is not None and Path(getattr(existing, "__file__", "")) == script_path:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec from {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def load_script_without_pyyaml(module_name: str, script_path: Path) -> ModuleType:
    """Load a script module in an environment where `import yaml` raises ModuleNotFoundError."""
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load module spec from {script_path}")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"yaml": None}):
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(module_name, None)
    return module


def run_cli_main(main_fn: Any, argv: list[str]) -> tuple[int, str, str]:
    """Invoke a `main(argv)` CLI entrypoint in-process, capturing `(exit_code, stdout, stderr)`."""
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        try:
            code = main_fn(argv)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else 1
    return code, out_buf.getvalue(), err_buf.getvalue()


def write_files(root: Path, files: dict[str, str | bytes]) -> None:
    """Write a mapping of relative POSIX paths to UTF-8 text or raw bytes under `root`."""
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
