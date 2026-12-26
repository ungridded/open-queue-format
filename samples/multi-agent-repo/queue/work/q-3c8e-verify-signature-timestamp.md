---
id: q-3c8e
title: Enforce signature timestamp tolerance in verify_signature
description: Reject expired or future-skewed webhook timestamps using configurable tolerance_seconds.
status: open
priority: p1
effort: s
mode: autonomous
capabilities: [local-code]
tags: [security, webhooks]
blocked_by: [q-1a4c]
due: "2027-06-01T00:00:00Z"
created: { by: "agent/planner-v1", at: "2026-10-13T09:00:00Z" }
start_from:
  - docs/adr/001-webhook-signing.md
  - src/webhook.py
  - tests/test_webhook.py
deliver_to:
  - src/webhook.py
  - tests/test_webhook.py
done_when:
  - "verify_signature() accepts optional now and tolerance_seconds parameters and returns False when abs(now - timestamp) > tolerance_seconds"
  - "Unit tests in tests/test_webhook.py cover expired, future-skewed, and in-window timestamps and pass"
---

## Context

`verify_signature()` in `src/webhook.py` implements the `HMAC-SHA256` check from [ADR 001](../archive/2026-10/q-1a4c-webhook-signing-adr.md) (`docs/adr/001-webhook-signing.md`), but does not yet enforce a replay window when `now` is supplied.

## Steps

1. Add optional `now: int | None = None` and `tolerance_seconds: int = 300` parameters to `verify_signature()` in `src/webhook.py`.
2. When `now is not None`, reject headers where `abs(now - timestamp) > tolerance_seconds` before returning `True`.
3. Add boundary tests in `tests/test_webhook.py`.
