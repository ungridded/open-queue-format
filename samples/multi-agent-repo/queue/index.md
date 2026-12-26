---
oqf_version: "0.1"
title: Webhook Relay Service Work Queue
description: Engineering tasks, protocol research, deep credit-burn evaluations, and human release decisions for the webhook relay service.
license: MIT
workspace_root: ".."
capabilities:
  local-code: Read/write workspace access and local pytest execution
  external-research: Public standards, RFC, and external documentation lookup
  review: Fresh-context security and specification verification
---

# Webhook Relay Service Work Queue

Start with [handoff.md](handoff.md) for live session context. Drop quick mid-task tangents in [triage.md](triage.md); view completed history in [log.md](log.md).

## Engineering (`work/`)

- [q-3c8e: Enforce signature timestamp tolerance](work/q-3c8e-verify-signature-timestamp.md) - Reject stale or future-skewed `X-Webhook-Timestamp` headers in `verify_signature()`.
- [q-5d2a: Add decorrelated retry jitter](work/q-5d2a-decorrelated-retry-jitter.md) - Spread outbound retry delays under downstream HTTP 429 bursts (actively claimed).
- [q-7f1b: Emit circuit-breaker trip counters](work/q-7f1b-circuit-breaker-metrics.md) - Record per-endpoint failure counters once retry refactoring (`q-5d2a`) lands.

## Research & Deep Credit-Burn (`research/`)

- [q-8b4d: Audit Standard Webhooks header compatibility](research/q-8b4d-audit-ietf-webhook-draft.md) - Compare ADR 001 headers against the Standard Webhooks specification and draft a migration ADR.
- [q-c90f: Evaluate Ed25519 asymmetric signing trade-offs](research/q-c90f-benchmark-ed25519-batch-verify.md) - Low-urgency (`p4`) deep evaluation of Ed25519 key rotation and verification throughput.

## Human Gates (`human/`)

- [q-6e3a: Select default webhook replay tolerance window](human/q-6e3a-select-replay-window.md) - Choose 300-second vs. 60-second default timestamp skew tolerance.
