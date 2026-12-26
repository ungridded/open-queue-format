"""Unit tests for TinyCache."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


def _load_cache_module():
    module_path = Path(__file__).resolve().parents[1] / "src" / "cache.py"
    spec = importlib.util.spec_from_file_location("minimal_repo_cache", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TTLCache = _load_cache_module().TTLCache


def test_set_and_get_before_expiry() -> None:
    now = [100.0]
    cache = TTLCache(default_ttl=10.0, clock=lambda: now[0])
    cache.set("user:42", {"role": "reader"})
    assert cache.get("user:42") == {"role": "reader"}

    now[0] = 110.0
    assert cache.get("user:42") is None


def test_clear_expired_prunes_stale_entries() -> None:
    now = [0.0]
    cache = TTLCache(default_ttl=5.0, clock=lambda: now[0])
    cache.set("short", 1, ttl=2.0)
    cache.set("long", 2, ttl=10.0)

    now[0] = 3.0
    assert cache.clear_expired() == 1
    assert cache.get("short") is None
    assert cache.get("long") == 2
