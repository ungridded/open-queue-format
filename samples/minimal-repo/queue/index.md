---
oqf_version: "0.1"
title: TinyCache Work Queue
description: Bug fixes, feature tasks, and maintainer decisions for the TinyCache Python library.
license: MIT
workspace_root: ".."
---

# TinyCache Work Queue

- [Raise ValueError on empty cache keys](fix-empty-key-error.md) - Reject blank string keys in `TTLCache.set()` and `TTLCache.get()`.
- [q-4b2c: Add optional TTL jitter](q-4b2c-add-ttl-jitter.md) - Spread expiration timestamps with `jitter_ratio` once key validation lands.
- [q-9e1a: Confirm minimum Python version](q-9e1a-confirm-min-python.md) - Decide between Python 3.9+ and Python 3.10+ before tagging v0.2.
