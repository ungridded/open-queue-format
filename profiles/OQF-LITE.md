# OQF-Lite (Tier 1 Operating Profile — Open Queue Format v0.1)

Copy-paste into `AGENTS.md` or your project agent instructions / system prompt for **1 worker at a time** and **`<20` active items** in `queue/` (zero custom scripts, zero nested YAML, zero timestamps).
- **Anti-drift:** Do not invent extra statuses or frontmatter keys; upgrade to `OQF-Toolless` (Tier 2) or `OQF-Plugin` (Tier 3) if you need dependencies, parallel leases, or multi-repo sweeps.
- **Mixed-tier safety:** Skip any file whose frontmatter contains `claim:` or `blocked_by:` (isolate Lite items in a lane subfolder like `queue/local/` when paired with a multi-agent coordinator).

## 1. One-Time Bootstrap (`queue/index.md`)

Create once with quoted `"0.1"` (no item list needed; never edit per item; add `workspace_root: ".."` only in non-Git folders):

```yaml
---
oqf_version: "0.1"
---
```

## 2. Item File & 4-Key Flat Schema (`queue/<verb>-<target>-<detail>.md`)

- **Filename & ID:** Use 3–6 specific lowercase words (`a-z0-9-`, `<=64` chars, e.g. `queue/fix-cache-ttl-zero.md`, never generic `fix-bug.md`; append `-v2` or `-YYYY-MM` if already in `queue/` or `queue/archive/`). Omit `id:` in frontmatter—never invent random hex IDs.
- **4 flat keys only:** `status` (`open` | `done` | `needs-human`), `priority` (`p0`..`p4`, default `p2`), `start_from: [existing/path]` (or `[]` for brand-new files; always `[...]` brackets, listed paths must exist), `deliver_to: [target/path]` (always `[...]` brackets; paths must exist before `done`).
- **Body sections:** `## Context`, `## Done When` (`- [ ]` checkboxes), and `## Notes` (add `## Human Gate` only when `status: needs-human`).

```markdown
---
status: open
priority: p1
start_from: [src/cache.py, tests/test_cache.py]
deliver_to: [src/cache.py, tests/test_cache.py]
---

## Context
`TTLCache.set(key, val, ttl=0)` stores entries indefinitely instead of expiring immediately.

## Done When
- [ ] `ttl <= 0` expires immediately in `src/cache.py`
- [ ] Regression test passes in `tests/test_cache.py`

## Notes
- Checked `src/cache.py`: `0` falls through `if ttl:` truthiness check.
```

## 3. Work Loop

1. **Pick:** Choose the highest-priority (`p0` first) `status: open` `.md` file in `queue/` outside `queue/archive/` (ignoring `index.md`, `triage.md`, `handoff.md`, `log.md`, and skipping any file with `claim:` or `blocked_by:`).
2. **Progressive check-off:** Read `start_from` files and work through `## Done When`. Mark each `- [x]` in `## Done When` (and optional 1-line breadcrumb in `## Notes`) **immediately as each check passes** so mid-turn cutoffs leave resume state on disk.
3. **2-path unknowns stop rule:**
   - **Non-blocking unknown / unrelated bug** (not required for `## Done When`): **do NOT investigate**; append `- [ ] **Unknown:** <question> (<file:line>)` to `queue/triage.md` (plain Markdown, **no** `---` frontmatter) and stay on task.
   - **Blocking unknown** (cannot satisfy `## Done When`): leave workspace clean, set `status: needs-human`, add a 1-step `## Human Gate`, and stop.
4. **Self-cleaning close:** When all `- [x]` pass and `deliver_to` files exist, set `status: done`, add 1 summary line in `## Notes`, and move immediately to `queue/archive/`:
   `mkdir -p queue/archive && mv queue/<file>.md queue/archive/`
