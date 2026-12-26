# TinyCache

A small, dependency-free in-memory TTL cache library in Python, paired with a minimal four-file Open Queue Format (OQF) v0.1 work queue in [`queue/`](queue/).

## Layout

```text
minimal-repo/
  README.md
  src/cache.py
  tests/test_cache.py
  queue/
    index.md                          # Bundle root marker (oqf_version: "0.1")
    fix-empty-key-error.md            # 1-key minimal item (status: open)
    q-4b2c-add-ttl-jitter.md          # Dependency-linked item (blocked_by: [fix-empty-key-error])
    q-9e1a-confirm-min-python.md      # Single-step human decision (status: needs-human)
```

## License

MIT
