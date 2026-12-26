"""Unit tests for webhook signing and retry backoff."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


def _load_src_module(module_name: str, filename: str):
    module_path = Path(__file__).resolve().parents[1] / "src" / filename
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


webhook = _load_src_module("multi_agent_repo_webhook", "webhook.py")
retry = _load_src_module("multi_agent_repo_retry", "retry.py")


def test_sign_and_verify_roundtrip() -> None:
    body = b'{"event":"invoice.paid","id":"evt_01"}'
    sig = webhook.sign_payload("whsec_test_key", 1760500000, body)
    assert sig.startswith("v1=")
    assert webhook.verify_signature("whsec_test_key", 1760500000, body, sig) is True
    assert webhook.verify_signature("whsec_wrong", 1760500000, body, sig) is False
    assert webhook.verify_signature("whsec_test_key", 1760500001, body, sig) is False


def test_compute_backoff_caps_at_max_delay() -> None:
    assert retry.compute_backoff_seconds(1, base_delay=1.0, max_delay=10.0) == 1.0
    assert retry.compute_backoff_seconds(3, base_delay=1.0, max_delay=10.0) == 4.0
    assert retry.compute_backoff_seconds(6, base_delay=1.0, max_delay=10.0) == 10.0
