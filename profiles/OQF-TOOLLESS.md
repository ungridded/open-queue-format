# OQF-Toolless (Tier 2 Operating Profile — Open Queue Format v0.1)

Copy-paste into `AGENTS.md` or your project agent instructions / system prompt for **100% toolless, full single-repository OQF v0.1** queues—including dependencies, session handoffs, triage parking, and optional parallel leases—with zero custom Python scripts required. (Upgrade to `OQF-Plugin` / Tier 3 only for multi-repository sweeps, unattended batch scanners, or automated CI linting.)

## 1. Bootstrap & Zero-Script Progressive Disclosure

Create `queue/index.md` once with quoted `"0.1"` (add `workspace_root: ".."` only in non-Git folders; never list every active item or edit `index.md` per task transition):

```yaml
---
oqf_version: "0.1"
---
```

At session start, orient via progressive disclosure instead of reading every file in `queue/`:
1. **Read `queue/handoff.md` first** (if present): overwritten in place (`<=150` lines, `<=8 KiB`) with live project state, recent completions, hazards, and optional frontmatter (`updated_at`, `updated_by`, `focus: [<active-item-id>]`).
2. **Scan active frontmatter headers:** read only up to the closing `---` of `.md` files in `queue/` outside `queue/archive/`, skipping reserved `index.md`, `handoff.md`, `triage.md`, and `log.md`. Open the full Markdown body only for the item you pick.
3. **Inspect `queue/archive/` lazily:** check `queue/archive/` only when an active item lists an unresolved `blocked_by` ID not present among active items.

```markdown
---
updated_at: "2026-10-15T14:30:00Z"
updated_by: "agent/worker-1"
focus: [enforce-webhook-timestamp]
---

# Session Handoff
- **State:** `write-webhook-signing-adr` archived to `archive/2026-10/`, unblocking `enforce-webhook-timestamp`.
- **Next pick:** Claim and execute `enforce-webhook-timestamp` (`p1`, `s`, `mode: autonomous`).
```

## 2. Filenames & Full Single-Repo Item Semantics

Name items `<verb>-<target>-<detail>.md` using 3–6 specific lowercase words (`a-z0-9-`, `<=64` chars, e.g. `queue/enforce-webhook-timestamp.md`, never generic `fix-bug.md`), unique across both `queue/` and `queue/archive/` (append `-v2` or `-YYYY-MM` on collision). Omit `id:` in frontmatter so the filename stem serves directly as the item ID—making `blocked_by: [write-webhook-signing-adr]` and `handoff.md` `focus: [enforce-webhook-timestamp]` readable without scanner scripts. Optional lane subfolders (such as `queue/work/` or `queue/human/`) may include a frontmatter-free `index.md`.

```markdown
---
status: open
priority: p1
effort: s
mode: autonomous
blocked_by: [write-webhook-signing-adr]
start_from: [docs/adr/001-signing.md, src/webhook.py]
deliver_to: [src/webhook.py, tests/test_webhook.py]
done_when:
  - "verify_signature() rejects timestamps older than 300s"
  - "unit tests pass in tests/test_webhook.py"
---

## Context
Enforce replay protection specified in `docs/adr/001-signing.md`.

## Done When
- [ ] Reject stale or future-skewed timestamps in `src/webhook.py`
- [ ] Add boundary tests in `tests/test_webhook.py`

## Notes
```

- **6 canonical statuses:** `triage` (unrefined intake), `open` (eligible once `blocked_by` items are `done` and `claim:` is absent/expired), `blocked` (external hold), `needs-human` (decision/approval gate), `done` (completed), `dropped` (cancelled; optional `superseded_by: <item-id>`). Do not invent `claimed`, `in-progress`, or `review`.
- **Routing & criteria:** `priority` (`p0`..`p4`, default `p2`), `effort` (`xs` | `s` | `m` | `l` | `xl`), `mode` (`autonomous` | `interactive`; `mode: autonomous` requires non-empty `done_when`). Always wrap list fields (`start_from`, `deliver_to`, `done_when`, `blocked_by`, `outputs`) in `[...]` brackets or YAML `-` lists.
- **Dependencies vs. external holds:** Keep `status: open` with `blocked_by: [<prereq-id>]` for in-bundle prerequisites (satisfied only when every target item has `status: done`). Reserve `status: blocked` + `blocked_reason: "<why>"` for external non-item blockers.
- **Resolution fields:** On `done` or `dropped`, record `resolved: { by: "<actor>", at: "<utc>", summary: "<1-line outcome>" }` (plus `outputs: [<produced-paths>]` on `done`).

## 3. Optional Parallel Safety (`claim:`)

Skip `claim:` when working solo. When multiple workers share `queue/`, treat any active unexpired lease (`expires_at > now`) or malformed `claim:` as off-limits; an expired lease (`expires_at <= now`) may be overwritten. Always fetch real UTC time via `date -u +%Y-%m-%dT%H:%M:%SZ` (never invent or copy example timestamps) and format actors as `<producer>/<version>` (e.g. `"agent/worker-1"`) or `<scheme>:<id>` (e.g. `"human:reviewer"`).

**Claiming (`Before` → `After`, keep `status: open`—never `status: claimed`):**
```yaml
# Before
status: open
priority: p1

# After
status: open
priority: p1
claim:
  by: "agent/worker-1"
  at: "2026-10-15T14:00:00Z"
  expires_at: "2026-10-15T14:45:00Z"
```

**Closing or parking (`Before` → `After`—delete `claim:` in the same write on `done`, `dropped`, `needs-human`, or `blocked`):**
```yaml
# Before
status: open
claim: { by: "agent/worker-1", at: "2026-10-15T14:00:00Z", expires_at: "2026-10-15T14:45:00Z" }

# After (closed; if parking on needs-human or blocked, delete claim: the same way)
status: done
resolved: { by: "agent/worker-1", at: "2026-10-15T14:28:00Z", summary: "Enforced 300s replay window with tests." }
outputs: [src/webhook.py, tests/test_webhook.py]
```

## 4. Anti-Rabbit-Hole `queue/triage.md`

`queue/triage.md` is plain CommonMark (**no `---` frontmatter**, `<=50` open `- [ ]` bullets, `<=8 KiB`), optionally organized under CommonMark headings such as `## Unknowns to Assess` and `## Follow-Ups`. Apply the 2-path unknowns stop rule whenever you uncover a surprise mid-task:
- **Non-blocking unknown / unrelated bug** (not required for `done_when` / `## Done When`): **do NOT investigate**; append `- [ ] **Unknown:** <question> (<file:line>)` to `queue/triage.md` and stay on task.
- **Blocking unknown** (cannot satisfy completion criteria safely): leave workspace clean, **delete `claim:`**, set `status: needs-human`, add a concise `## Human Gate` section stating the decision options and exact unblock step, and stop.

```markdown
# Triage

## Unknowns to Assess
- [ ] **Unknown:** Legacy `X-Signature` fallback ignores clock skew (`src/webhook.py:88`).

## Follow-Ups
- [ ] Benchmark batch signature verification under burst traffic (`src/webhook.py`).
```

## 5. Progressive Check-Off & Self-Cleaning Close

- **Progressive check-off:** Mark `- [x]` on completed body steps and jot 1-line `## Notes` breadcrumbs **as each sub-milestone passes**, preserving on-disk resume state across mid-turn usage cutoffs without mandatory version-control commands.
- **Archive on close (default):** Verify all `deliver_to` and `outputs` files exist on disk, delete `claim:`, record `status: done` + `resolved` + `outputs`, and move immediately to `queue/archive/YYYY-MM/` (or `queue/archive/`):
  `mkdir -p "queue/archive/$(date -u +%Y-%m)" && mv queue/<file>.md "queue/archive/$(date -u +%Y-%m)/"`
- **Refresh orientation:** Overwrite `queue/handoff.md` (`focus: [...]` must list only active non-terminal item IDs). Optionally add a 1-line completion bullet under today's `## YYYY-MM-DD` heading (newest date first; reuse an existing same-day heading and never add non-date `## ` headings) in frontmatter-free `queue/log.md`.
- **Human-review opt-out:** Teams holding `status: done` items in active `queue/` awaiting human review or `verified: [{ by: "human:reviewer", at: "...", note: "..." }]` sign-off may keep up to `<=20` active terminal items before archiving.

## 6. Manual Self-Check (6-Point Conformance Guard)

- `queue/index.md` exists and quotes `oqf_version: "0.1"`.
- `queue/triage.md`, `queue/log.md`, and any subdirectory `index.md` contain **no `---` frontmatter** (line 1 is never `---`), and every `## ` heading in `queue/log.md` is a unique `YYYY-MM-DD` date.
- Every item uses a valid status (`triage` | `open` | `blocked` | `needs-human` | `done` | `dropped`—never `claimed`) and **no residual `claim:`** remains on `done`, `dropped`, `triage`, `blocked`, or agent-parked `needs-human` items.
- List keys (`start_from`, `deliver_to`, `done_when`, `blocked_by`, `outputs`, `focus`) use `[...]` brackets or `-` lists, and timestamps come from `date -u` ending in `Z` (or `±HH:MM`).
- Declared `deliver_to`/`outputs` paths exist on disk before `status: done` (`start_from` exists while runnable), and every `mode: autonomous` item defines non-empty `done_when`.
- `queue/handoff.md` is `<=150` lines / `8 KiB` (only active non-terminal `focus` IDs) and `queue/triage.md` has `<=50` open `- [ ]` bullets / `8 KiB`.
