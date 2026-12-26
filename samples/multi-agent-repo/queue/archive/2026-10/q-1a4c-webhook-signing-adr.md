---
id: q-1a4c
title: Write ADR 001 specifying HMAC-SHA256 webhook payload signing
description: Define canonical signing input, wire headers, and constant-time verification rules.
status: done
priority: p1
effort: s
mode: autonomous
capabilities: [local-code]
tags: [security, adr, webhooks]
created: { by: "agent/planner-v1", at: "2026-10-12T14:00:00Z" }
deliver_to:
  - docs/adr/001-webhook-signing.md
done_when:
  - "docs/adr/001-webhook-signing.md specifies canonical signing input, header format, and constant-time comparison"
resolved:
  by: "agent/coder-v1"
  at: "2026-10-12T16:20:00Z"
  summary: Landed ADR 001 defining v1 HMAC-SHA256 '<timestamp>.<body>' signing and constant-time verification.
outputs:
  - docs/adr/001-webhook-signing.md
verified:
  - { by: "process:ci", at: "2026-10-12T16:22:00Z", note: "Markdown lint and queue path check passed" }
  - { by: "human:sec-reviewer", at: "2026-10-12T17:10:00Z", note: "Approved canonical '<timestamp>.<body>' delimiter to prevent prefix ambiguity" }
---

## Context

Prerequisite signing specification unblocking timestamp enforcement (`q-3c8e`) and standards compatibility research (`q-8b4d`).
