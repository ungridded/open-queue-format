---
id: q-c90f
title: Evaluate Ed25519 asymmetric webhook signing for zero-shared-secret receivers
description: Deep credit-burn research writing ADR 003 on Ed25519 public-key distribution, rotation, and verification cost.
status: open
priority: p4
effort: l
mode: autonomous
capabilities: [external-research]
tags: [cryptography, credit-burn, adr]
created: { by: "agent/planner-v1", at: "2026-10-15T10:20:00Z" }
start_from:
  - docs/adr/001-webhook-signing.md
  - src/webhook.py
deliver_to:
  - docs/adr/003-asymmetric-signing-eval.md
done_when:
  - "docs/adr/003-asymmetric-signing-eval.md evaluates Ed25519 key-ID header format (v1a=), JWKS caching hazards, and Python library licensing (MIT/Apache-2.0/BSD)"
  - "ADR 003 includes a concrete recommendation on whether to ship asymmetric signing in v1.x or defer to v2.0"
---

## Context

Low-urgency (`priority: p4`) deep architectural evaluation ideal for spare `external-research` quota windows. Assesses whether offering an optional asymmetric `v1a=` signature eliminates shared-secret storage risk for third-party receivers without introducing fragile runtime dependencies.
