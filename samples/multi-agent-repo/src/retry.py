"""Exponential backoff schedule for outbound webhook delivery."""

from __future__ import annotations


def compute_backoff_seconds(
    attempt: int,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
) -> float:
    """Return bounded deterministic exponential backoff delay for 1-based attempt."""
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    if base_delay <= 0 or max_delay < base_delay:
        raise ValueError("invalid delay bounds")
    delay = base_delay * (2 ** (attempt - 1))
    return float(min(delay, max_delay))
