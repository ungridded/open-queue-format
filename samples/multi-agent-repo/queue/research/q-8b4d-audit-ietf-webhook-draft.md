---
id: q-8b4d
title: Audit Standard Webhooks header compatibility and draft ADR 002
description: Compare ADR 001 wire headers against the Standard Webhooks spec and recommend a dual-header migration plan.
status: open
priority: p2
effort: s
mode: autonomous
capabilities: [external-research]
tags: [standards, research, adr]
created: { by: "human:maintainer", at: "2026-10-15T10:00:00Z" }
start_from:
  - docs/adr/001-webhook-signing.md
  - src/webhook.py
deliver_to:
  - docs/adr/002-standard-webhooks-compat.md
done_when:
  - "docs/adr/002-standard-webhooks-compat.md compares X-Webhook-* headers from ADR 001 against webhook-id, webhook-timestamp, and base64 v1 signatures"
  - "ADR 002 recommends a zero-downtime dual-header rollout plan with concrete verification test vectors"
---

## Context

Several enterprise consumers use generic Standard Webhooks SDKs expecting `webhook-id`, `webhook-timestamp`, and base64-encoded `v1,` signatures rather than hex-encoded `X-Webhook-Signature` values.

## Steps

1. Review `docs/adr/001-webhook-signing.md` and current signing logic in `src/webhook.py`.
2. Look up the public Standard Webhooks specification signing string (`<msg_id>.<timestamp>.<body>`) and encoding rules.
3. Write durable findings and migration recommendation to `docs/adr/002-standard-webhooks-compat.md`.
