---
name: oqf-manage
description: Initialize, adopt, update, groom, compact, or validate an Open Queue Format (OQF) v0.1 queue/ bundle. Use this skill when the user asks to set up or adopt OQF in a repository; offload tangents, bugs, follow-ups, or research tasks mid-conversation into triage.md or standalone item .md files without derailing active work; groom triage bullets into scoped tasks with done_when, deliver_to, and capabilities; write a bounded handoff.md session snapshot; compact finished items via Archive Move or Log-and-Evict; or validate a queue with scripts/validate.py. Use this skill, not oqf-work, to create, groom, compact, repair, or validate queue files.
license: MIT
metadata:
  version: "0.1.0"
---

# Manage an OQF queue

If the user wants to orient a fresh session, find runnable tasks, check `needs-human`
gates, claim and execute an item, or run an autonomous credit-burn wave, stop and use
the `oqf-work` skill instead.

This skill creates, updates, compacts, and validates Open Queue Format (OQF) v0.1
bundles (`SPEC.md`). An OQF bundle is a directory tree rooted at `<bundle_root>/index.md`
carrying `oqf_version: "0.1"` in YAML frontmatter. Every entry under `<bundle_root>` falls
into one of five buckets: reserved files (`index.md`, `handoff.md`, `triage.md`, `log.md`
at any depth), items (non-reserved `.md` files whose frontmatter has a non-empty `status`:
active outside `archive/`, archived inside `archive/`), non-item `.md` files, non-`.md`
assets (such as [assets/item.md.tmpl](assets/item.md.tmpl)), and excluded dot-paths.
`status` is the **only** required key on an item.

## Rules

1. **Protect the live conversation.** When offloading a mid-session tangent, capture it in one quick write (`triage.md` bullet or item `.md` file) and immediately resume the user's active task.
2. **Enforce Deliverable Gravity (`deliver_to`).** Queue items coordinate transient work; durable code, ADRs, configs, and research belong in workspace files listed in `deliver_to`, never trapped solely inside closed queue prose.
3. **Keep routing vendor-neutral.** Express worker requirements with lowercase `capabilities` slugs (`local-code`, `external-research`, `browser-qa`, `review`, `human`)—never hardcoded AI vendor or model identifiers.
4. **Record actors honestly.** Use `<producer>/<version>` (e.g., `agent/planner-v1`) for automated agents/tools and `process:<id>` or `team:<id>` for pipelines/groups. Record `human:<id>` **only** when a person directly performed or confirmed the action and stated their ID—never infer it from OS login or `git config`.
5. **Make diff-preserving YAML edits.** Quote values that look like numbers, booleans, or timestamps (`oqf_version: "0.1"`, `"2026-10-15T14:00:00Z"`), adhere to the Flat-Plus-1 YAML 1.2 profile (no anchors, tags, or duplicate keys), and update only changed fields while preserving unknown/`x-*` keys and human prose.
6. **Respect two-context paths and frontmatter-free files.** Bare frontmatter paths (`start_from`, `deliver_to`, `outputs`) resolve as literal POSIX paths from `<workspace_root>`; Markdown body links resolve file-relative (or from `<bundle_root>` with a leading `/`). Never put `---` frontmatter in `triage.md`, `log.md`, or subdirectory `index.md` files.

## Workflows

### 1. Initialize or adopt OQF (`queue/`)

1. Choose `<bundle_root>` (typically `queue/` at the repository root) and write
   `<bundle_root>/index.md` (adding `workspace_root: ".."` only when `<workspace_root>`
   cannot be inferred from an enclosing `.git` root):

   ```markdown
   ---
   oqf_version: "0.1"
   title: Project Work Queue
   description: One-sentence scope summary used by agents and multi-repo scanners.
   license: MIT
   capabilities:
     local-code: Read/write workspace access and local test execution
     external-research: Public web and standards documentation lookup
   ---
   ```

2. Start minimal: a small project needs only `queue/index.md` and item `.md` files. Add
   `handoff.md`, `triage.md`, `log.md`, lane subdirectories (`work/`, `research/`,
   `human/`), or `item.md.tmpl` only when needed.

### 2. Offload tangents mid-conversation

- **Zero-ceremony inbox (<5 seconds):** Append `- [ ] <concise note + file path>` to
  `<bundle_root>/triage.md` (no frontmatter).
- **Standalone item file:** Name new items `<id>-<slug>.md` with a branch-safe random
  short ID `q-<4..8 lowercase hex>` (e.g., `q-a7f3-fix-null-token.md`) to prevent
  cross-branch numbering collisions:
  - *1-key minimal item:* `---\nstatus: open\n---` followed by `# Title` and a short note.
  - *Self-contained delegated item:* Copy [assets/item.md.tmpl](assets/item.md.tmpl) and
    populate `start_from`, `deliver_to`, `done_when`, and `capabilities` so a fresh
    session needs zero chat history.

### 3. Groom triage into runnable or burn-eligible items

1. Promote worthwhile bullets from `triage.md` into item `.md` files and delete processed
   lines so `triage.md` stays well below **50 open bullets** and **8 KiB**.
2. Scope each promoted or `status: triage` item across OQF's six `status` values
   (`triage | open | blocked | needs-human | done | dropped`):
   - Set `status: open`, `priority` (`p0..p4`, default `p2`), `effort` (`xs..xl`, default
     `m`), `capabilities`, `start_from`, and `deliver_to`.
   - Set `mode: autonomous` **only** when the item is safe for unattended execution and
     defines at least one concrete, checkable `done_when` string; otherwise omit `mode`
     or set `mode: interactive`.
   - Keep in-bundle dependent items `status: open` with `blocked_by: [<item-id>]` so they
     unblock automatically when prerequisites reach `done`. Reserve `status: blocked` +
     `blocked_reason` for external non-item obstacles.
   - Park human decisions or credentials on `status: needs-human` with a concise,
     single-step `## Human Gate` listing options and exact unblock instructions.

### 4. Write a bounded `handoff.md` snapshot

Overwrite `<bundle_root>/handoff.md` in place—never append unbounded history—keeping it
strictly within **150 lines** and **8 KiB**:

```markdown
---
updated_at: "2026-10-15T14:50:00Z"
updated_by: "agent/coder-v1"
focus: [q-a7f3]
---

# Session Handoff
- **Current state:** Branch/test status and what just landed.
- **Active leases & hazards:** In-flight claims or known gotchas.
- **Next focus:** Immediate human gates and top runnable items.
```

### 5. Compact finished (`done` / `dropped`) items

Compact before active directories exceed **20 terminal items** outside `archive/`, ideally
in a single-owner maintenance pass (preserving `<bundle_root>/index.md` frontmatter on link
updates):

- **Archive Move (preserves verification history and `blocked_by` targets):** Confirm
  `claim` is deleted, move the file to `<bundle_root>/archive/YYYY-MM/<filename>.md`, and
  optionally add a summary bullet to `log.md`.
- **Log-and-Evict (zero archive files):** Prepend `- **Done** \`<id>\`: <summary> ->
  \`<deliver_to>\`` under `## YYYY-MM-DD` (newest date first, no frontmatter) in `log.md`,
  remove `<id>` from any active item's `blocked_by`, and delete the closed item file.

### 6. Validate conformance and hygiene

1. Run the validator from this skill's directory (exit `0` conformant, `1` errors or
   `--strict` warnings, `2` usage/environment failure):

   ```bash
   python3 scripts/validate.py [BUNDLE_ROOT] [--strict] [--json] [--now DATETIME]
   ```

2. Fix every **Error** (`E0xx`, formal conformance) and fix or explain every **Warning**
   (`W1xx`), then report files changed and validation status.
3. **Manual validation fallback** (when Python 3.9+ / PyYAML cannot run):
   - `<bundle_root>/index.md` starts with `---` frontmatter declaring quoted
     `oqf_version: "0.1"`.
   - Every file starting with `---` closes with `---`, parses as a YAML mapping with no
     duplicate keys, and quotes timestamp/numeric/boolean strings.
   - `triage.md`, `log.md`, and subdirectory `index.md` files have no `---` frontmatter,
     and every `## ` heading in `log.md` outside code blocks is a valid `YYYY-MM-DD` date
     ordered newest first.
   - Effective item `id`s match `^[a-z0-9][a-z0-9._-]{0,63}$`, align with `<id>.md` or
     `<id>-*.md` filenames, and are unique across active items and `archive/`.
   - `blocked_by` has no cycles and no dangling/blank/`dropped` targets on active
     non-terminal items; timestamps use RFC 3339 with explicit `Z`/offset (`date-time` on
     leases/events); actors match `<producer>/<version>` or `<scheme>:<id>`; active `done`
     items have existing local `deliver_to` files and no leftover `claim`; no local path
     escapes `<workspace_root>`; and `handoff.md`/`triage.md` stay under 8 KiB.
