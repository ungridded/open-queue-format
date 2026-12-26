---
id: q-7f1b
title: Emit per-endpoint circuit-breaker trip counters
description: Track consecutive delivery failures and expose trip state after retry refactoring completes.
status: open
priority: p2
effort: m
mode: autonomous
capabilities: [local-code]
tags: [observability, reliability]
blocked_by: [q-5d2a]
created: { by: "agent/planner-v1", at: "2026-10-15T09:30:00Z" }
start_from:
  - src/retry.py
  - src/webhook.py
deliver_to:
  - src/retry.py
  - tests/test_webhook.py
done_when:
  - "CircuitBreaker state machine in src/retry.py opens after configurable consecutive_failures threshold and records trip_count"
  - "Unit tests in tests/test_webhook.py cover closed -> open -> half-open transitions and pass"
---

## Context

Waits on [q-5d2a](q-5d2a-decorrelated-retry-jitter.md) so `src/retry.py` edits land cleanly without parallel file conflicts.
