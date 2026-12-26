---
id: q-5d2a
title: Add decorrelated jitter to outbound webhook retry backoff
description: Prevent synchronized retry storms across relay workers with seeded jitter support.
status: open
priority: p1
effort: m
mode: autonomous
capabilities: [local-code]
tags: [reliability, retry]
claim:
  by: "agent/coder-v2"
  at: "2026-10-15T14:30:00Z"
  expires_at: "2027-12-31T23:59:59Z"
created: { by: "human:maintainer", at: "2026-10-15T09:15:00Z" }
start_from:
  - src/retry.py
  - tests/test_webhook.py
deliver_to:
  - src/retry.py
  - tests/test_webhook.py
done_when:
  - "compute_backoff_seconds() supports optional rng callable for bounded full-jitter delays in [base_delay, capped_delay]"
  - "Unit tests in tests/test_webhook.py verify deterministic seeded jitter bounds and pass"
---

## Context

Pure power-of-two backoff in `src/retry.py` causes retry waves to collide after a downstream endpoint recovers from brief maintenance.

## Notes

- Designing backward-compatible `rng` parameter so existing deterministic callers keep exact defaults when `rng=None`.
