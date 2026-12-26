---
status: open
---

# Raise ValueError on empty cache keys

`TTLCache.set()` and `TTLCache.get()` in `src/cache.py` currently accept `""` and whitespace-only keys silently. Raise `ValueError("key must be non-empty")` when `not key or not key.strip()`, and add regression coverage in `tests/test_cache.py`.
