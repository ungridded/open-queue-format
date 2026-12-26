---
id: q-6e3a
title: Select default webhook replay tolerance window
description: Choose 300-second vs. 60-second default timestamp skew tolerance before enforcing replay checks.
status: needs-human
priority: p0
effort: xs
tags: [security, policy]
created: { by: "agent/planner-v1", at: "2026-10-15T10:30:00Z" }
start_from:
  - docs/adr/001-webhook-signing.md
  - src/webhook.py
deliver_to:
  - src/webhook.py
---

## Human Gate

Choose `DEFAULT_TOLERANCE_SECONDS` for `src/webhook.py` replay protection:

- **Option A (300 seconds / 5 minutes):** Matches common webhook industry defaults and tolerates minor NTP drift across self-hosted receivers.
- **Option B (60 seconds / 1 minute):** Minimizes replay window for high-value financial events, requiring tighter clock sync on receiver hosts.

**To resolve:** Set `DEFAULT_TOLERANCE_SECONDS` in `src/webhook.py` (or note `Option A` or `Option B` under `## Notes` and switch `status: open`, `capabilities: [local-code]`) and mark `status: done`.
