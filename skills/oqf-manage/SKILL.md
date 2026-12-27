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

1. **Treat `scripts/validate.py` and `scan.py` as read-only black-box CLIs.** **Never open, read, or edit `scripts/validate.py` (or `scan.py`).** On exit `2`, run `--help` to fix CLI flags or paths; on exit `1`, fix the flagged queue `.md` files directly using the diagnostic line numbers and `fix:` hints.
2. **Protect the live conversation.** When offloading a mid-session tangent or non-blocking unknown, capture it in one quick write (`triage.md` bullet or item `.md` file) and immediately resume the user's active task.
3. **Query the real UTC clock and use collision-safe IDs.** Always run `date -u +%Y-%m-%dT%H:%M:%SZ` for `created.at`, `updated_at`, `resolved.at`, and `verified[].at`—never invent timestamps or copy example dates from docs or templates. Mint random `q-<4..8 lowercase hex>` IDs via shell/Python entropy (never sequential numbers or placeholder `q-0000`), or omit `id:` in solo/low-concurrency queues and use a descriptive `<verb>-<target>-<detail>.md` filename stem.
4. **Enforce Deliverable Gravity (`deliver_to`).** Queue items coordinate transient work; durable code, ADRs, configs, and research belong in workspace files listed in `deliver_to`, never trapped solely inside closed queue prose.
5. **Keep routing vendor-neutral and actors honest.** Express worker requirements with lowercase `capabilities` slugs (`local-code`, `external-research`, `browser-qa`, `review`, `human`)—never hardcoded AI vendor or model identifiers. Use `<producer>/<version>` (e.g., `agent/planner-v1`) for automated agents/tools and `process:<id>` or `team:<id>` for pipelines/groups; record `human:<id>` **only** when a person directly performed or confirmed the action and stated their ID.
6. **Make diff-preserving YAML edits and respect frontmatter-free files.** Quote values that look like numbers, booleans, or timestamps (`oqf_version: "0.1"`, quoted RFC 3339 `Z`/offset strings), follow the Flat-Plus-1 YAML 1.2 profile (no anchors, tags, or duplicate keys), and preserve unknown/`x-*` keys. Bare frontmatter paths (`start_from`, `deliver_to`, `outputs`) resolve from `<workspace_root>`; Markdown body links resolve file-relative (or from `<bundle_root>` with `/`). Never put `---` frontmatter in `triage.md`, `log.md`, or subdirectory `index.md` files.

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
   `handoff.md`, `triage.md`, `log.md`, or lane subdirectories (`work/`, `research/`,
   `human/`) only when needed.

### 2. Offload tangents & unknowns mid-conversation

- **2-path unknowns & rapid-capture parking lot (`<bundle_root>/triage.md`, no frontmatter):**
  - *Non-blocking unknown, follow-up, or unrelated bug* spotted mid-task → **do NOT investigate**; append `- [ ] **Unknown:** <question> (<file:line>)` (or `- [ ] <concise note + file path>`) to `<bundle_root>/triage.md` and keep working. Keep `triage.md` frontmatter-free (no `---` on line 1) and within **50 open bullets** and **8 KiB**; plain CommonMark headings such as `## Unknowns to Assess` and `## Follow-Ups` are optional.
  - *Blocking unknown* (cannot complete the active task safely without human judgment or credentials) → create or park an item with `status: needs-human` and a concrete 1-step `## Human Gate` rather than burying a blocker in `triage.md`.
- **Standalone item file (`id` & filename conventions):**
  - *Multi-agent / multi-branch queues:* Mint a collision-free `q-<4..8 lowercase hex>` ID using real entropy and name the file `<id>-<slug>.md` (e.g., `q-a7f3-fix-null-token.md`):

    ```bash
    python3 -c "import secrets; print('q-' + secrets.token_hex(2))"
    ```

  - *Solo / low-concurrency queues:* Omit `id:` in frontmatter and name the file with a specific lowercase `<verb>-<target>-<detail>.md` stem (3–6 words, `<= 64` chars matching `^[a-z0-9][a-z0-9._-]{0,63}$`, e.g., `fix-cache-ttl-zero.md`); consumers derive effective `id` deterministically from the filename stem.
  - *1-key minimal item:* `---\nstatus: open\n---` followed by `# Title` and a short note.
  - *Self-contained delegated item:* Copy [assets/item.md.tmpl](assets/item.md.tmpl), query `date -u +%Y-%m-%dT%H:%M:%SZ` if recording `created.at`, and populate `start_from`, `deliver_to`, `done_when`, and `capabilities` so a fresh session needs zero chat history.

### 3. Groom `triage.md` unknowns & bullets into scoped items

1. Process `<bundle_root>/triage.md` (preserving frontmatter-free format and any optional `## Unknowns to Assess` / `## Follow-Ups` headings):
   - Promote actionable `**Unknown:**` and follow-up bullets into standalone item `.md` files—either scoped implementation work, a time-boxed investigation landing findings in `deliver_to`, or a `status: needs-human` decision item with a 1-step `## Human Gate`.
   - Mark trivial/answered bullets `- [x]` or delete resolved/promoted lines so `triage.md` stays well below **50 open top-level bullets** and **8 KiB**.
2. Scope each promoted or `status: triage` item across OQF's six `status` values
   (`triage | open | blocked | needs-human | done | dropped`):
   - Set `status: open`, `priority` (`p0..p4`, default `p2`), `effort` (`xs..xl`, default
     `m`), `capabilities`, `start_from`, and `deliver_to` (using YAML `[...]` list syntax).
   - Set `mode: autonomous` **only** when the item is safe for unattended execution and
     defines at least one concrete, runnable `done_when` check; otherwise keep
     `mode: interactive` (or omit `mode`).
   - Keep in-bundle dependent items `status: open` with `blocked_by: [<item-id>]` so they
     unblock automatically when prerequisites reach `done`. Reserve `status: blocked` +
     `blocked_reason` for external non-item obstacles.
   - Park human decisions or credentials on `status: needs-human` with a concise,
     single-step `## Human Gate` listing options and exact unblock instructions.

### 4. Write a bounded `handoff.md` snapshot

Query `date -u +%Y-%m-%dT%H:%M:%SZ` and overwrite `<bundle_root>/handoff.md` in place—never
append unbounded history—keeping it strictly within **150 lines** and **8 KiB**:

```markdown
---
updated_at: "<UTC_NOW>"          # output of `date -u +%Y-%m-%dT%H:%M:%SZ`
updated_by: "agent/worker-v1"
focus: [<ACTIVE_ITEM_ID>]
---

# Session Handoff
- **Current state:** Workspace/test status and what just landed.
- **Active leases & hazards:** In-flight claims or known gotchas.
- **Next focus:** Immediate human gates and top runnable items.
```

### 5. Compact finished (`done` / `dropped`) items

Compact before active directories exceed **20 terminal items** outside `archive/`, ideally
in a single-owner maintenance pass (preserving `<bundle_root>/index.md` frontmatter on link
updates):

- **Archive Move (preserves verification history and `blocked_by` targets):** Confirm
  `claim` is deleted, move the file to `<bundle_root>/archive/YYYY-MM/<filename>.md` (or
  `<bundle_root>/archive/<filename>.md`), and optionally add a summary bullet to `log.md`.
- **Log-and-Evict (zero archive files):** Prepend `- **Done** \`<id>\`: <summary> ->
  \`<deliver_to>\`` under `## YYYY-MM-DD` (newest date first, no frontmatter) in `log.md`,
  remove `<id>` from any active item's `blocked_by`, and delete the closed item file.

### 6. Validate conformance and hygiene

1. Run the validator as a black-box CLI from this skill's directory (**never open, read, or edit `scripts/validate.py` or `scan.py`**):

   ```bash
   python3 scripts/validate.py [BUNDLE_ROOT] [--strict] [--json] [--now DATETIME]
   ```

   - **Exit `0`:** Bundle is conformant.
   - **Exit `1`:** Validation failed—open and fix the flagged queue `.md` files directly using the reported line numbers and `fix:` hints, then re-run until clean.
   - **Exit `2`:** CLI usage or path error—run `python3 scripts/validate.py --help` and fix your invocation.
2. **Manual validation fallback** (when Python 3.9+ / PyYAML cannot run):
   - `<bundle_root>/index.md` starts with `---` frontmatter declaring quoted `oqf_version: "0.1"`.
   - Every file starting with `---` closes with `---`, parses as a YAML mapping with no duplicate keys, and quotes timestamp/numeric/boolean strings.
   - `triage.md`, `log.md`, and subdirectory `index.md` files have no `---` frontmatter, and every `## ` heading in `log.md` outside code blocks is a valid `YYYY-MM-DD` date ordered newest first.
   - Effective item `id`s match `^[a-z0-9][a-z0-9._-]{0,63}$`, align with `<id>.md` or `<id>-*.md` filenames, and are unique across active items and `archive/`.
   - `blocked_by` has no cycles and no dangling/blank/`dropped` targets on active non-terminal items; timestamps use RFC 3339 with explicit `Z`/offset; actors match `<producer>/<version>` or `<scheme>:<id>`; active `done` items have existing local `deliver_to` files and no leftover `claim`; no local path escapes `<workspace_root>`; and `handoff.md`/`triage.md` stay under 8 KiB.
