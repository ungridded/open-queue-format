---
id: q-9e1a
title: Confirm minimum supported Python version for v0.2
description: Decide whether TinyCache v0.2 retains Python 3.9 compatibility or targets Python 3.10+.
status: needs-human
priority: p1
effort: xs
tags: [release, packaging]
created: { by: "agent/planner-v1", at: "2026-10-15T10:05:00Z" }
start_from:
  - README.md
  - src/cache.py
deliver_to:
  - README.md
---

## Human Gate

Choose the minimum supported Python runtime to document in `README.md` for TinyCache v0.2:

- **Option A (Python 3.9+):** Keeps compatibility with older LTS containers using `from __future__ import annotations`.
- **Option B (Python 3.10+):** Drops EOL Python 3.9 and allows native `slots=True` dataclasses and runtime union types.

**To resolve:** Document the chosen minimum version in `README.md` and set `status: done` with `resolved` metadata (or record `Option A` or `Option B` under `## Notes` and change `status: open` for an agent worker to apply).
