"""HMAC-SHA256 webhook payload signing and verification."""

from __future__ import annotations

import hashlib
import hmac

SIGNATURE_PREFIX = "v1="


def sign_payload(secret: str, timestamp: int, body: bytes) -> str:
    """Compute v1 HMAC-SHA256 signature over '<timestamp>.<body>' per ADR 001."""
    if not secret:
        raise ValueError("secret must be non-empty")
    signing_input = f"{timestamp}.".encode("ascii") + body
    digest = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_signature(secret: str, timestamp: int, body: bytes, header: str) -> bool:
    """Constant-time verification of a v1 webhook signature header."""
    if not header.startswith(SIGNATURE_PREFIX):
        return False
    expected = sign_payload(secret, timestamp, body)
    return hmac.compare_digest(expected, header)
