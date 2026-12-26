---
id: q-4b2c
title: Add optional TTL jitter to prevent synchronized cache stampedes
description: Support optional jitter_ratio on TTLCache.set() after empty-key validation lands.
status: open
priority: p2
effort: s
mode: autonomous
tags: [feature, reliability]
blocked_by: [fix-empty-key-error]
created: { by: "agent/planner-v1", at: "2026-10-15T10:00:00Z" }
start_from:
  - src/cache.py
  - tests/test_cache.py
deliver_to:
  - src/cache.py
  - tests/test_cache.py
done_when:
  - "TTLCache.set() accepts optional jitter_ratio in [0.0, 0.5] and raises ValueError outside that range"
  - "Unit tests in tests/test_cache.py verify deterministic jitter bounds and pass"
---

## Context

Callers warming hundreds of keys in one batch set identical TTLs, causing simultaneous expiration spikes. This task waits on [fix-empty-key-error](fix-empty-key-error.md) so `TTLCache.set()` edits do not conflict.

## Steps

1. Add an injectable random float source (defaulting to `random.uniform`) on `TTLCache.__init__` in `src/cache.py`.
2. Add `jitter_ratio: float = 0.0` to `TTLCache.set()`, perturbing `effective_ttl` within `[ttl * (1 - jitter_ratio), ttl * (1 + jitter_ratio)]`.
3. Add deterministic tests in `tests/test_cache.py`.
