# Open Queue Format (OQF) Specification

**Version 0.1**

Open Queue Format (OQF) is an open format for *operational work*: the work queues, delegation backlogs, triage inboxes, and session handoffs shared by people and automated agents. People write it, agents generate and claim from it, teams synchronize it through version control, and people, agents, and deterministic scripts consume it.

The format is intentionally minimal: a directory of UTF-8 Markdown files with YAML frontmatter inside an ordinary directory or git repository. OQF has no schema registry, no central authority, no background daemon, no database, and no required tools. If you can `cat` a file, you can read OQF. If you can `git clone` a repository, you can ship it.

This document is self-contained. It specifies all that is necessary to produce and consume OQF v0.1.

---

## 1. Motivation

Software and research repositories increasingly rely on continuous collaboration between people and multiple automated agents across separate sessions, tools, and execution environments. Ad-hoc conventions for tracking delegated work—such as monolithic `TODO.md` or `HANDOFF.md` files, hardcoded queue files, or local CLI task databases—break down under sustained multi-agent use:

- **Monolith bloat.** Single-file Markdown queues accumulate session logs, triage dumps, and completed write-ups until they reach tens of kilobytes, wasting context tokens on every turn and burying active rules.
- **Parallel write collisions.** When two concurrent sessions or subagents claim or complete different tasks in the same file, they edit adjacent lines and trigger merge conflicts.
- **Unchecked prose metadata.** Claims, blockers, deadlines, and routing hints written as free-form prose bullets cannot be evaluated deterministically for expired leases, circular dependencies, or cross-repository backlog sweeps.
- **Answers trapped in the queue.** Without an explicit deliverable contract, agents write research findings or design decisions into the closed section of a queue file instead of landing them in durable repository files.
- **Tool coupling.** External task databases and stateful CLIs require installed binaries or network services that fail in clean sandboxes and unconfigured clones.

OQF takes the position that operational queues belong in common, established plain-text formats that are readable by humans without tools, parseable by scripts without specialized SDKs, diffable in git, and portable across clients and time. When agents and people maintain a queue continuously, a consumer must be able to answer five operational questions from frontmatter alone:

1. Is this item ready to run right now, or is it waiting on prerequisites or a future start time? (**eligibility and dependencies**)
2. Is another worker actively holding it, or has a crashed session's lease expired? (**leases**)
3. Which capabilities does it require, and is it safe for unattended execution or parked on a human decision? (**routing and autonomy**)
4. Which files should a fresh session inspect first, and where must durable outputs land? (**context and deliverable gravity**)
5. What criteria define completion, and who independently verified the result? (**completion and verification**)

OQF makes these five signals first-class while staying minimally opinionated. It standardizes only the small set of structural conventions and frontmatter fields that keep a shared queue routable, claimable, verifiable, and bloat-resistant. Producers decide all other organization.

### Goals

1. Define a universal plain-text format that **producers** (people, agents, scripts, automation) can write with zero required runtime or tooling.
2. Tell **consumers** (agents, UIs, CLI scanners, validators) how to discover bundles, evaluate leases and dependencies, and rank runnable work from frontmatter alone.
3. Keep active queues **parallel-safe and compact** over months of continuous multi-session operation through one-file-per-item isolation and explicit compaction patterns.
4. Standardize vendor-neutral **capabilities, autonomy modes, and deliverable targets** so tasks route cleanly across heterogeneous agents and humans, including unattended backlog-burn sweeps across one or many repositories.
5. Scale smoothly from a four-file weekend project to a multi-lane repository without prescribing fixed queue categories.

### Non-goals

- Replace enterprise issue trackers (such as Jira, Linear, or GitHub Issues) for large multi-team organizations.
- Prescribe a workflow execution engine, background daemon, distributed lock server, or orchestration runtime. OQF specifies the artifact format, not the runner.
- Serve as a permanent knowledge base or documentation archive. OQF coordinates transient operational work whose durable outputs land in workspace files (§6.1).
- Define a fixed taxonomy of queue lanes or hardcode vendor or model names.

---

## 2. Terminology

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in BCP 14 (RFC 2119, RFC 8174) when, and only when, they appear in all capitals, as shown here.

- **Bundle** (or **Queue bundle**): A self-contained directory tree of OQF queue documents rooted at `<bundle_root>` (§3). The unit of queue discovery and validation.
- **Bundle root**: The top directory of a bundle, identified by `<bundle_root>/index.md` carrying `oqf_version` in its YAML frontmatter (§3, §9.1). Body links starting with `/` resolve from the bundle root (§7.3).
- **Workspace root**: The canonical root directory of the project workspace enclosing the bundle (typically the enclosing git repository root, or the bundle root itself when standalone; §7.1). Bare frontmatter path fields resolve from the workspace root, which also forms the local filesystem sandbox boundary (§7.2, §7.4).
- **Producer**: A person, agent, script, or pipeline that creates or modifies files in a bundle.
- **Consumer**: An agent, UI, scanner, validator, or program that reads a bundle.
- **Item**: One discrete unit of tracked work represented as a non-reserved Markdown document whose frontmatter contains a non-empty `status` key (§3.2, §4).
- **Item ID**: A stable, case-sensitive identifier for an item within a bundle, declared in frontmatter `id` or derived from the item's filename stem (§4.2).
- **Active item**: An item located anywhere under `<bundle_root>` outside `<bundle_root>/archive/` (§3.2).
- **Archived item**: An item located under `<bundle_root>/archive/` (§3.1, §9.5). Skipped during initial active-item discovery, while remaining visible for full-bundle ID uniqueness (§4.2) and on-demand `blocked_by` resolution (§5.3, §9.1).
- **Reserved file**: One of the four filenames with fixed bundle semantics at every directory depth: `index.md`, `handoff.md`, `triage.md`, and `log.md` (§3.1, §9).
- **Asset**: A file under `<bundle_root>` whose name does not end in `.md`, such as an item template (`item.md.tmpl`), diagram, or patch file (§3.2). An asset is not an item.
- **Frontmatter**: A YAML 1.2 metadata block at the beginning of a Markdown file, delimited by `---` lines (§4).
- **Body**: All UTF-8 content of a Markdown file following the closing `---` line of its frontmatter (or the entire file when frontmatter is absent; §4.3).
- **Path field**: A frontmatter field whose values are literal POSIX workspace/relative paths or external URIs: `start_from`, `deliver_to`, and `outputs` on items, plus `workspace_root` on root `index.md` (§6.1, §6.3, §7.1, §7.2, §9.1).
- **Actor**: A formatted string identifying who or what performed an action, written as `<producer>/<version>` or `<scheme>:<id>` (§8).
- **Claim (Lease)**: A time-bounded record (`claim: { by, at, expires_at }`) on an item declaring that an actor holds exclusive working intent until an absolute RFC 3339 expiration instant (§5.2).
- **Capability**: A vendor-neutral lowercase slug (for example `local-code` or `external-research`) naming an environment trait, tool access, or skill required to execute an item (§5.5, §9.1).
- **Runnable**: A computed boolean property indicating that an active `open` item is currently eligible for an agent worker to claim and execute (§5.6).
- **Burn-eligible**: A computed boolean property indicating that a runnable item explicitly opts into unattended autonomous execution (`mode: autonomous`) and defines concrete completion criteria (`done_when`; §5.6).
- **Verification tier**: A level calculated by a consumer from an item's current `verified` events: `unverified`, `machine-verified`, or `human-verified` (§6.4).
- **Extension key**: Any frontmatter key not defined by this specification, conventionally prefixed with `x-` (§4.1).

---

## 3. Bundle structure

An OQF bundle is a directory tree combining **one Markdown file per discrete item** with optional reserved files for bundle discovery, live session orientation, rapid triage capture, and compacted completion history.

A minimal bundle needs no subdirectories and no optional reserved files—only `index.md` and one file per item:

```text
queue/                                  # Bundle root
  index.md                              # REQUIRED root marker (oqf_version) & map (§9.1)
  fix-readme-install.md                 # Minimal active item at bundle root (§4.4)
  q-a7f3-fix-null-token.md              # Active item
  q-5e0c-approve-token-ttl.md           # Active human-gate item
```

As a repository grows, producers MAY organize items into arbitrary subdirectories (lanes, components, or milestones) and add optional reserved files and `archive/`:

```text
queue/                                  # Bundle root (e.g., <workspace_root>/queue/)
  index.md                              # REQUIRED root marker, metadata & map (§9.1)
  handoff.md                            # Optional live session snapshot (§9.2)
  triage.md                             # Optional frontmatter-free bullet inbox (§9.3)
  log.md                                # Optional completion/compaction log (§9.4)
  item.md.tmpl                          # Optional template asset (non-.md suffix, §3.2)
  work/                                 # Arbitrary producer-chosen lane directory
    index.md                            # Optional frontmatter-free directory map (§9.1)
    q-a7f3-fix-null-token.md
    q-4f8a-refactor-retry.md
  research/
    q-8c1d-evaluate-http3-clients.md
  human/
    q-5e0c-approve-token-ttl.md
  archive/                              # Reserved directory for compacted terminal items (§9.5)
    2026-10/
      q-19b0-auth-error-types.md
```

OQF does not prescribe directory names for active lanes. Active items keep stable paths while open, claimed, or blocked; moving active files between state-named directories (such as `open/` and `claimed/`) is discouraged because it breaks relative Markdown links and leaves expired claims stranded after a session crash.

A bundle MAY be distributed as:

- A subdirectory of a git repository, such as `queue/` (RECOMMENDED, because git supplies history, attribution, clean per-item diffs, and branch synchronization alongside workspace deliverables).
- A standalone git repository whose root directory is the bundle root.
- An ordinary directory or tarball/zip archive.

### 3.1 Reserved filenames and directories

Four filenames and one root subdirectory have fixed semantics in OQF:

| Name | Scope | Purpose |
| :---- | :---- | :---- |
| `index.md` | Any directory depth | Directory listing and, at `<bundle_root>/index.md` only, bundle metadata. See §9.1. |
| `handoff.md` | Any directory depth (root RECOMMENDED) | Bounded, overwritten live session-orientation snapshot. See §9.2. |
| `triage.md` | Any directory depth (root RECOMMENDED) | Frontmatter-free rapid-capture bullet inbox. See §9.3. |
| `log.md` | Any directory depth (root RECOMMENDED) | Frontmatter-free reverse-chronological completion and compaction history. See §9.4. |
| `archive/` | `<bundle_root>/archive/` | Storage tree for terminal (`done` or `dropped`) items compacted out of active directories. See §9.5. |

- Producers MUST NOT use `index.md`, `handoff.md`, `triage.md`, or `log.md` for items at any directory depth. Consumers MUST NOT treat these filenames as items, whatever frontmatter they contain.
- Producers MUST NOT place non-terminal items inside `<bundle_root>/archive/`. Validators SHOULD emit a warning if an item under `archive/` has a `status` other than `done` or `dropped`.
- Cross-cutting views (by tag, capability, priority, actor, or status) are computed dynamically by scanning item frontmatter rather than stored in dedicated index files.

### 3.2 Items, assets, and other files

Consumers classify every filesystem entry under `<bundle_root>` using five deterministic rules:

1. **Reserved files:** A file named `index.md`, `handoff.md`, `triage.md`, or `log.md` at any depth is a reserved file (§3.1, §9) and is never an item.
2. **Items:** A file whose name ends in `.md`, that is not a reserved file, and that begins with a valid YAML frontmatter mapping containing a non-blank `status` value (§4.1, §10.2) is an item. An item outside `<bundle_root>/archive/` is an **active item**; an item inside `<bundle_root>/archive/` is an **archived item**.
3. **Non-item Markdown files:** A non-reserved `.md` file that has no frontmatter block (line 1 is not `---`), or whose valid frontmatter mapping has no non-blank `status` value, is not an item. Consumers skip it without failing bundle conformance (§10.1), and validators SHOULD warn about it. This rule allows auxiliary files such as `README.md` or `CONTRIBUTING.md` to coexist in a bundle. (Any `.md` file whose line 1 is `---` begins a frontmatter block; an unclosed block, non-mapping YAML value such as empty `---\n---`, or duplicate key fails conformance per §10.1.)
4. **Assets:** A file whose name does not end in `.md` (for example `item.md.tmpl`, `.png`, `.json`, `.sql`, or `.patch`) is an asset. Assets are not items and are skipped by item scanners and validators, though they MAY be targets of links or path fields (§7). Producers SHOULD name Markdown templates with a non-`.md` suffix such as `.md.tmpl` so placeholder tokens do not trigger item validation warnings.
5. **Excluded dot-paths and symbolic-link boundaries:** Any file or directory under `<bundle_root>` whose name starts with `.` (for example `.git`, `.DS_Store`, `.oqf-local.yaml`) is excluded from bundle enumeration at every depth. During bundle enumeration, consumers resolve `<bundle_root>` to its canonical real path, MUST NOT follow symbolic links whose canonical target lies outside canonical `<bundle_root>`, and MUST guard directory walks against symbolic-link cycles (for example by tracking visited canonical directory identities or skipping directory symlinks to ancestors; see §7.4 for the workspace sandbox boundary).

---

## 4. Queue item documents

Each item is a UTF-8 Markdown file with two parts:

1. A **YAML frontmatter block**.
2. A **Markdown body** with free-form prose, checklists, and links.

**Frontmatter syntax.** Seven rules ensure identical parsing across languages and minimal version-control diffs:

1. A frontmatter block begins if and only if line 1 of the file is `---` (followed by `\n` or `\r\n`, with no preceding UTF-8 byte-order mark). Every item file and `<bundle_root>/index.md` MUST begin with a frontmatter block.
2. Any file whose line 1 is `---` MUST close its frontmatter block with a subsequent line that is `---` (followed by `\n`, `\r\n`, or end-of-file). An unclosed opening `---` is a bundle conformance error (§10.1).
3. The lines between the opening and closing `---` delimiters MUST parse as a YAML 1.2 **mapping** using the Core Schema. Non-mapping YAML values—including `null` from an empty or comment-only `---\n---` block, sequences, or scalars—are bundle conformance errors (§10.1).
4. Producers MUST NOT write duplicate keys in any mapping. Consumers and validators MUST treat duplicate YAML keys as a conformance error (§10.1).
5. Producers SHOULD quote string values that look like numbers, booleans, or timestamps (for example `oqf_version: "0.1"`, `id: "0412"`, `due: "2026-10-16T00:00:00Z"`).
6. Producers SHOULD NOT use custom YAML tags, anchors, or aliases, and SHOULD adhere to the **Flat-Plus-1 structural profile**: every OQF-defined frontmatter value is a scalar, a flat list of scalars, a single-level scalar mapping (`created`, `claim`, `resolved`), or a flat list of single-level scalar mappings (`verified`). This keeps frontmatter fast to inspect without deep object traversal.
7. A producer that modifies an existing file SHOULD update only the fields that changed and SHOULD NOT re-serialize or reorder unchanged frontmatter keys or body content.

### 4.1 Frontmatter

```yaml
---
status: open                       # REQUIRED: triage | open | blocked | needs-human | done | dropped
id: q-a7f3                         # Optional (RECOMMENDED): unique bundle-wide item ID (§4.2)
title: <Optional display title>
description: <Optional one-line summary>
tags: [<tag>, ...]                 # Optional cross-cutting labels

# Lifecycle, leases, dependencies, timing, and routing (§5)
priority: p2                       # Optional: p0 | p1 | p2 | p3 | p4 (default: p2)
effort: m                          # Optional: xs | s | m | l | xl (default: m)
mode: autonomous                   # Optional: autonomous | interactive
capabilities: [<slug>, ...]        # Optional required worker capabilities
claim:                             # Optional active or expired lease
  by: <actor>
  at: "<RFC 3339 date-time>"
  expires_at: "<RFC 3339 date-time>"
blocked_by: [<item-id>, ...]       # Optional in-bundle item ID prerequisites
blocked_reason: <Optional reason>  # Optional prose note for external obstacles
not_before: "<RFC 3339 timestamp>" # Optional earliest execution instant
due: "<RFC 3339 timestamp>"        # Optional target deadline
superseded_by: <item-id>           # Optional replacement item ID when status: dropped

# Context, deliverable gravity, completion, and verification (§6)
start_from: [<path-or-uri>, ...]   # Optional context files/URIs to inspect first
deliver_to: [<path-or-uri>, ...]   # Optional target workspace paths for durable outputs
done_when: [<criterion>, ...]      # Optional checkable completion criteria (required for burn_eligible)
created: { by: <actor>, at: "<RFC 3339 date-time>" }
resolved: { by: <actor>, at: "<RFC 3339 date-time>", summary: <text> }
outputs: [<path-or-uri>, ...]      # Optional actual artifacts produced on completion
verified:                          # Optional independent verification events
  - { by: <actor>, at: "<RFC 3339 date-time>", note: <Optional summary> }

# Extensions
x-<namespace>-<name>: <any YAML value>
---
```

**Required:**

- `status`: Lifecycle state of the item (§5.1).

`status` is the only key that is always required on an item. A Markdown file whose frontmatter contains only `status: open` is a complete, conformant OQF item (§10.1).

**Core optional descriptive keys:**

- `id`: Stable item identifier within the bundle (§4.2).
- `title`: Human-readable display title. When omitted, consumers derive a display title per §4.3.
- `description`: One-sentence summary used in directory indexes, CLI scan tables, and compact previews.
- `tags`: List of short strings for cross-cutting categorization (lowercase slugs such as `auth` or `tech-debt` are RECOMMENDED).

All lifecycle, lease, dependency, timing, and routing fields (§5) and all context, deliverable, resolution, and verification fields (§6) are optional unless required for a specific computed eligibility tier (such as `mode: autonomous` and `done_when` for `burn_eligible`, §5.6).

**Extensions (`x-*`).** Producers MAY add custom keys at top level on items, root `index.md`, or `handoff.md`, and inside any defined sub-mapping (`created`, `claim`, `resolved`, `verified[]`, or root `index.md` `capabilities`, §9.1). Consumers MUST NOT reject documents containing unknown keys. A producer that modifies an existing file MUST preserve all keys it does not recognize. Future versions of OQF will never define keys beginning with `x-`. Producers SHOULD name custom keys `x-<namespace>-<name>` (for example `x-acme-ticket` or `x-ci-build`). OQF maintains no central registry of extension namespaces.

### 4.2 Item ID and filename conventions

Every item has an effective `id` used by `blocked_by` (§5.3), `superseded_by` (§5.1), `handoff.md` `focus` lists (§9.2), `log.md` references (§9.4), and CLI commands:

- **Grammar and case sensitivity:** Effective `id` values—whether declared explicitly in frontmatter `id` or derived from the filename stem—are compared using exact, **case-sensitive** ASCII string equality and SHOULD match `^[a-z0-9][a-z0-9._-]{0,63}$` (1 to 64 lowercase ASCII letters, digits, `.`, `_`, or `-`, starting with a letter or digit). Validators SHOULD warn on any effective `id` outside this grammar and on distinct items whose effective `id`s differ only by ASCII case.
- **Collision-free ID and filename convention (RECOMMENDED):** Producers creating items across branches or parallel sessions SHOULD assign a random prefix `q-<4..8 lowercase hex or alphanumeric characters>` (4 characters such as `q-a7f3` suffice for small queues; 6–8 characters such as `q-a7f39c` are RECOMMENDED for high-volume repositories to prevent birthday collisions across large archives) and name the file `<id>-<slug>.md` (for example `q-a7f3-fix-null-token.md`). Unlike sequential integers (`task-007`), random short IDs avoid cross-branch allocation collisions while remaining stable when slugs change or files move to `archive/`.
- **Deterministic filename-stem fallback:** When `id` is absent or blank (`null` or `""`), consumers MUST derive the item's effective `id` as its filename stem—the basename of the file with the trailing `.md` suffix removed (for example `work/fix-null-token.md` has effective `id` `fix-null-token`).
- **Filename alignment:** When an explicit `id` is present, the filename stem SHOULD equal `<id>` or begin with `<id>-` so directory listings match ID references visually; validators SHOULD emit a warning when they diverge.
- **Bundle-wide uniqueness:** Effective `id` values MUST be unique across all items in the bundle, spanning both active directories and `archive/`. Duplicate effective `id` values are a bundle conformance error (§10.1).

### 4.3 Body

The item body uses CommonMark with GitHub Flavored Markdown (GFM) tables, task lists (`- [ ]`), strikethrough, and `[^label]` footnotes. Producers SHOULD NOT rely on proprietary Markdown syntax extensions.

**Display title fallback.** Consumers determine an item's display title in order:

1. Non-empty `title` in frontmatter.
2. Text of the first level-1 CommonMark ATX heading (`# Heading`) in the body outside fenced or indented code blocks, stripped of inline formatting and inline code backticks.
3. The filename stem (with a leading `<id>-` prefix stripped when explicit `id` matches that prefix).

No body headings are required. The headings below carry a **conventional** meaning when present:

| Heading | Purpose |
| :---- | :---- |
| `## Context` | Problem statement, background, constraints, and links to related workspace artifacts. |
| `## Steps` | Concrete implementation, research, or diagnostic plan. |
| `## Acceptance` | Human-readable verification details complementing `done_when`. |
| `## Human Gate` | On `status: needs-human` items: a concise, single-step decision, approval, or action requested from a person, including clear options and how to unblock the item. |
| `## Notes` | Brief execution checkpoints or crash-recovery breadcrumbs left by a worker (not a substitute for landing durable deliverables in `deliver_to`, §6.1). |

### 4.4 Example: a minimal item

The file is `queue/fix-readme-install.md`:

```markdown
---
status: open
---

# Fix outdated install flag in README

Update the quickstart command in `README.md` from `--legacy` to `--frozen-lockfile`.
```

With one frontmatter key (`status: open`), a consumer deterministically derives effective `id` `fix-readme-install`, display title `"Fix outdated install flag in README"`, default `priority: p2`, default `effort: m`, `lease_state: unclaimed`, and `runnable: true` (while `burn_eligible` is `false` because `mode: autonomous` and `done_when` are absent).

### 4.5 Example: a rich multi-agent autonomous item

The file is `queue/work/q-a7f3-fix-null-token.md`:

```markdown
---
id: q-a7f3
title: Handle null refresh token during session rotation
description: Return typed RefreshTokenError instead of crashing when token payload lacks refresh_token.
status: open
priority: p1
effort: s
mode: autonomous
capabilities: [local-code]
tags: [auth, bugfix]
blocked_by: [q-19b0]
created: { by: agent/planner-v1, at: "2026-10-14T18:00:00Z" }
start_from:
  - src/auth/refresh.ts
  - src/auth/errors.ts
deliver_to:
  - src/auth/refresh.ts
  - tests/test_auth.py
done_when:
  - "rotateSession() throws RefreshTokenError('missing_token') when refresh_token is null or empty"
  - "Unit test covers null and empty refresh_token payloads and test suite passes"
---

## Context

`rotateSession()` dereferences `payload.refresh_token.trim()` unconditionally, raising an unhandled `TypeError` for single-use guest sessions.

## Steps

1. Guard `payload.refresh_token` in `src/auth/refresh.ts` using `RefreshTokenError` from `src/auth/errors.ts`.
2. Add unit tests for `null` and `""` refresh tokens in `tests/test_auth.py`.
```

---

## 5. Lifecycle, leases, dependencies, and routing

OQF separates **stored objective facts** (lifecycle status, absolute timestamps, prerequisite IDs, capability requirements) from **computed operational verdicts** (`lease_state`, `blockers_satisfied`, `deferred`, `overdue`, `runnable`, `human_actionable`, and `burn_eligible`). Consumers evaluate computed properties deterministically against a reference instant `now` (current UTC wall-clock time by default, or an injected timestamp in deterministic tests and audits).

**Timestamps.** All timestamp keys in OQF—`created.at`, `claim.at`, `claim.expires_at`, `not_before`, `due`, `resolved.at`, `verified[].at`, and `handoff.md`'s `updated_at`—MUST use one of two forms from RFC 3339 (a profile of ISO 8601). Naive date-times without a UTC `Z` or numeric offset (such as `"2026-10-15T14:00:00"`) are invalid.

| Form | RFC 3339 rule | Example | Meaning |
| :---- | :---- | :---- | :---- |
| Date-time | `date-time` | `"2026-10-15T14:00:00Z"` | That exact instant in UTC (or converted from its explicit numeric offset, e.g., `"-04:00"`). |
| Date only | `full-date` | `"2026-10-15"` | Start of that calendar day in UTC (`2026-10-15T00:00:00Z`). |

- Consumers MUST accept both quoted RFC 3339 strings and YAML-native parsed timestamp or date objects (treating a bare date as `00:00:00Z`). Producers SHOULD quote all timestamp values as strings.
- Producers MUST use the full `date-time` form for lease timestamps (`claim.at`, `claim.expires_at`) and SHOULD use the full `date-time` form for event-ordered timestamps (`created.at`, `resolved.at`, `verified[].at`, and `handoff.md`'s `updated_at`), because sub-day leases and `verified[].at >= resolved.at` comparisons (§6.4) require exact instants. Tolerant consumers interpret a `full-date` on these keys as `00:00:00Z`, and validators SHOULD emit a warning whenever `full-date` is used on `created.at`, `claim.at`, `claim.expires_at`, `resolved.at`, `verified[].at`, or `handoff.md`'s `updated_at`. (`not_before` and `due` MAY use either `date-time` or `full-date` without warning.)

### 5.1 Lifecycle: `status` and `superseded_by`

```yaml
status: open   # triage | open | blocked | needs-human | done | dropped
```

OQF defines six `status` values:

- `triage`: Raw captured item awaiting scoping, acceptance criteria, or grooming. Never runnable.
- `open`: Scoped and eligible for execution whenever computed lease, dependency, and deferral preconditions hold (§5.6).
- `blocked`: Explicitly held on an external, non-item obstacle (for example a third-party outage or an upstream release outside the bundle). Producers SHOULD record the external obstacle in `blocked_reason` or the body. *(For item-to-item prerequisites inside the same bundle, producers SHOULD keep the dependent item `status: open` and set `blocked_by` (§5.3) so it becomes runnable automatically as soon as its prerequisites reach `done`.)*
- `needs-human`: Parked on a concrete human decision, approval, credential, or physical action. Excluded from autonomous agent execution and surfaced in human action views (`human_actionable`, §5.6). Producers SHOULD include a concise `## Human Gate` section (§4.3) stating the exact single-step ask.
- `done`: Terminal state indicating the work is complete and durable outputs have landed (§6).
- `dropped`: Terminal state indicating the item was cancelled, obsolete, duplicate, or replaced.

**Why `claimed` is not a `status` value.** Storing `status: claimed` freezes a temporary lease into a static flag that becomes false the moment a crashed session's lease expires (`now >= claim.expires_at`), and creates contradictory combinations (`status: claimed` with no `claim`, or `status: open` with an active `claim`). In OQF, claiming an item leaves `status: open` and writes `claim` (§5.2), making lease expiration and crash recovery a pure timestamp comparison.

**Unknown `status` values.** When an item's `status` is a non-blank value outside the six defined strings (including non-string scalars coerced or flagged per §10.2), consumers MUST preserve and display the raw value, validators SHOULD warn, and consumers MUST treat the item **fail-closed** as non-terminal, non-runnable, non-human-actionable, and non-burn-eligible (§10.2).

```yaml
status: dropped
superseded_by: q-4f8a
```

- `superseded_by`: Optional item `id` (§4.2) of the item in the bundle that replaces a `dropped` item. It has operational meaning only when `status` is `dropped`; validators SHOULD warn if `superseded_by` appears on an item whose `status` is not `dropped`. Validators MUST NOT emit a dangling-ID warning on terminal (`done` or `dropped`) or archived items when `superseded_by` names an `id` no longer present on disk (emitting at most an informational notice), because replacement items may subsequently be deleted via Log-and-Evict compaction (§9.5).

### 5.2 Leases: `claim` and computed `lease_state`

```yaml
claim:
  by: agent/coder-v2
  at: "2026-10-15T14:30:00Z"
  expires_at: "2026-10-15T16:00:00Z"
```

- `claim.by`: REQUIRED in `claim`. An actor (§8) identifying the worker holding the lease.
- `claim.expires_at`: REQUIRED in `claim`. An absolute RFC 3339 `date-time` instant at or after which the lease expires.
- `claim.at`: Optional (RECOMMENDED) in `claim`. An RFC 3339 `date-time` instant recording when the lease was acquired or last renewed. When present, `claim.expires_at` SHOULD be strictly later than `claim.at`.

OQF uses an absolute `expires_at` instant rather than a relative duration so lease evaluation never depends on filesystem modification times (which `git checkout` resets) or on when a consumer first observed the file.

**Computed `lease_state`.** At evaluation instant `now`, consumers apply blank normalization (`null`, `""`, `[]`, and `{}` equal absent, §10.2) to `claim` first, then compute `lease_state` deterministically as one of five values:

1. **`none`**: `status` is terminal (`done` or `dropped`). Producers SHOULD remove `claim` when closing an item; validators SHOULD warn if a non-blank `claim` remains on a terminal item.
2. **`unclaimed`**: `status` is non-terminal and `claim` is absent or blank (`null`, `""`, `[]`, or `{}`).
3. **`malformed`**: `status` is non-terminal and `claim` is present and non-blank, but `claim` is not a mapping, lacks a non-empty string `by`, lacks `expires_at`, or `claim.expires_at` is not a valid RFC 3339 timestamp (§5).
4. **`active`**: `claim` is well-formed and `now < claim.expires_at`.
5. **`expired`**: `claim` is well-formed and `now >= claim.expires_at`.

**Fail-closed malformed leases.** Consumers MUST NOT treat an item with `lease_state == "malformed"` as runnable or reclaimable. Failing closed prevents a second worker from colliding with an active worker whose producer wrote an unparseable `expires_at` string. Validators SHOULD emit warnings for both `malformed` and `expired` claims.

**Serverless claim, renewal, release, and crash-recovery protocol (informative).**

1. *Acquire:* Before starting an `open` item whose `lease_state` is `unclaimed` or `expired`, a worker writes `claim: { by, at: now, expires_at: now + window }` (typical windows are 30 to 120 minutes). When workers coordinate across git clones rather than a single shared working tree, committing and pushing the claim before heavy edits publishes the lease.
2. *Renew:* During long-running work, the lease holder extends `claim.expires_at` before expiration.
3. *Complete or park:* When transitioning an item to `done`, `dropped`, `needs-human`, or `blocked` (or voluntarily yielding it back to `open`), the worker deletes `claim` in the same file write.
4. *Crash recovery:* When a worker encounters `lease_state == "expired"`, it inspects workspace status (`git status`, `git diff`), existing `deliver_to` targets, and any `## Notes` checkpoints in the item body before overwriting `claim` with a fresh lease, resuming partial progress cleanly rather than repeating finished steps.
5. *Coordination boundary:* File-based leases coordinate concurrent sessions and subagents that share a working tree or synchronize through a shared git remote. Disconnected offline clones that neither share a filesystem nor push/pull cannot observe each other's uncommitted claims.

### 5.3 Dependencies: `blocked_by`, `blocked_reason`, and computed `blockers_satisfied`

```yaml
blocked_by: [q-19b0, q-8c1d]
blocked_reason: Waiting on third-party staging sandbox credentials
```

- `blocked_by`: Optional list of item `id` strings (§4.2) within the same bundle that must reach `status: done` before this item is eligible to run.
- `blocked_reason`: Optional human-readable string describing why an item is held (RECOMMENDED when `status: blocked`).

**Acyclic graph requirement.** Directed edges from each item to every `id` in its `blocked_by` list across the bundle (active and archived items) MUST form a directed acyclic graph (DAG). Any dependency cycle (including a self-reference `id in blocked_by`) is a bundle conformance error (§10.1). Consumers MUST guard dependency traversal against cycles so cyclic items evaluate safely without infinite recursion.

**Computed `blockers_satisfied`.** For an item, `blockers_satisfied` is `true` if and only if:

1. Traversal of `blocked_by` from the item encounters no dependency cycle, AND
2. `blocked_by` is absent or blank (`null`, `""`, or `[]`), OR every entry in `blocked_by` is a non-empty identifier that resolves directly (**1-hop**) to an existing item in the bundle (either active or under `archive/`) whose `status` is `"done"`.

Evaluating prerequisite `status == "done"` on direct (1-hop) `blocked_by` targets ensures that when a completed prerequisite in `archive/` previously depended on an older item later deleted via Log-and-Evict (§9.5), active items depending on the archived `done` prerequisite remain satisfied. Active-item scanners that skip `archive/` during initial active enumeration MUST lazily inspect `<bundle_root>/archive/` frontmatter whenever an active item contains `blocked_by` IDs not resolved among active items (§9.1).

**Fail-closed unresolved, blank, and `dropped` prerequisites.** If `blocked_by` contains a blank or non-scalar element (§10.2), an `id` that does not match any item in the bundle (active or `archive/`), or an `id` whose target item has `status: dropped`, `blockers_satisfied` MUST evaluate to `false`. Validators SHOULD emit a warning for dangling, blank, or `dropped` `blocked_by` entries on **active, non-terminal items** (`status` not in `{"done", "dropped"}` and outside `archive/`), and MUST skip dangling/`dropped` `blocked_by` warnings on terminal or archived items (emitting at most an informational notice) so historical archive cleanup never breaks strict validation.

### 5.4 Timing: `not_before` and `due`

```yaml
not_before: "2026-10-20T09:00:00Z"
due: "2026-10-25T17:00:00Z"
```

- `not_before`: Optional RFC 3339 timestamp deferring execution until `now >= not_before`.
  - **Computed `deferred`:** `false` when `not_before` is absent or empty; `true` when `not_before` cannot be parsed as a valid RFC 3339 timestamp (**fail-closed**, with a validator warning) or when `now < not_before`; `false` when `now >= not_before`.
- `due`: Optional RFC 3339 timestamp specifying a target completion deadline.
  - **Computed `overdue`:** `true` when `status` is non-terminal (`status not in {"done", "dropped"}`), `due` is a valid RFC 3339 timestamp, and `now >= due`; otherwise `false` (an unparseable `due` triggers a validator warning and evaluates `overdue = false`).
  - `overdue` is an advisory ranking and diagnostic signal. Being overdue does not block an item from running; instead, default ranking (§5.5) orders earlier `due` timestamps ahead of unscheduled work.

### 5.5 Routing, priority, and effort

```yaml
priority: p1                       # p0 | p1 | p2 | p3 | p4 (default: p2)
effort: s                          # xs | s | m | l | xl (default: m)
mode: autonomous                   # autonomous | interactive
capabilities: [local-code, review] # lowercase capability slugs
```

- `capabilities`: Optional list of capability slugs matching `^[a-z0-9][a-z0-9_-]*$` (for example `local-code`, `external-research`, `browser-qa`, `review`, `human`).
  - **Vendor neutrality:** Capability slugs express required skills, permissions, or tool access—never hardcoded vendor or model identifiers. Producers MAY document a repository's capability vocabulary in root `index.md` (§9.1). Mapping a particular client or session to its available capability set `C_worker` happens at consumption time (for example via CLI flags or untracked local dot-files such as `.oqf-local.yaml`).
  - **Conjunctive subset matching:** An item requires *every* capability listed in its `capabilities` field. Given a worker possessing capability set `C_worker`, the item matches (`capabilities_match`) if and only if `set(item.capabilities) ⊆ C_worker`. When `capabilities` is absent or empty (`[]`), `set(item.capabilities)` is empty and matches every worker.
  - **The `"human"` capability slug:** Including `"human"` in `capabilities` routes an `open` item exclusively to human action views (`human_actionable`) and excludes it from agent `runnable` views (§5.6). For explicit human blockers or approvals, `status: needs-human` (§5.1) is RECOMMENDED.
- `mode`: Optional autonomy contract:
  - `autonomous`: The producer asserts the item is self-contained and safe for unattended execution without live human interaction, provided `done_when` is also present (§5.6).
  - `interactive`: The item expects live human-in-the-loop collaboration or iterative direction.
  - When `mode` is omitted or holds an unrecognized string, the item can still be `runnable` for supervised/interactive selection, but `burn_eligible` evaluates to `false` (unrecognized `mode` values are preserved and trigger a validator warning).
- `priority`: Optional urgency level from highest to lowest: `p0`, `p1`, `p2`, `p3`, `p4`. When omitted (or when holding an unknown value, which triggers a validator warning), effective priority for ranking defaults to `p2`. Lexicographical order (`p0` through `p4`) matches urgency order.
- `effort`: Optional rough work-size estimate from smallest to largest: `xs` (rank `0`), `s` (rank `1`), `m` (rank `2`), `l` (rank `3`), `xl` (rank `4`). When omitted or unknown (with a validator warning), effective effort rank defaults to `m` (`2`).

**Default deterministic ranking.** Unless a caller requests a custom sort order, consumers ranking `runnable`, `burn_eligible`, or `human_actionable` items across one or multiple bundles SHOULD sort ascending by the total-order tuple:

1. `priority_rank` (`p0` = `0` .. `p4` = `4`; default `2`)
2. `due_rank` (`(0, due)` for items with a valid `due` instant, ordered earliest deadline first, before `(1, +∞)` for items without a valid `due`)
3. `effort_rank` (`xs` = `0` .. `xl` = `4`; default `2` — within equal priority and deadline, smaller items sort first to maximize completed deliverables within bounded quota or session windows)
4. `created_rank` (`(0, created.at)` when `created.at` is valid, before `(1, +∞)`)
5. `bundle_relpath` (POSIX path relative to `<bundle_root>`, ascending)
6. `bundle_root` (canonical POSIX path of `<bundle_root>`, ascending — constant within one bundle, tie-breaking multi-repository scans)
7. `id` (effective item `id`, ascending)

### 5.6 Computed eligibility: `runnable`, `human_actionable`, and `burn_eligible`

At evaluation instant `now`, with optional caller actor `A_caller` and optional worker capability set `C_worker`, consumers compute three boolean eligibility predicates:

**`runnable`** (eligible for agent work) is `true` if and only if all of the following hold:

1. The item is an **active item** (located outside `<bundle_root>/archive/`).
2. `status == "open"`.
3. `lease_state` is `"unclaimed"` or `"expired"` (or `lease_state == "active"` when `A_caller` is supplied and `claim.by == A_caller`).
4. `blockers_satisfied == true`.
5. `deferred == false`.
6. `"human"` is not in `capabilities`.
7. If a worker capability filter `C_worker` is supplied, `set(capabilities) ⊆ C_worker`.

**`human_actionable`** (ready in the human action inbox) is `true` if and only if all of the following hold:

1. The item is an **active item** (outside `<bundle_root>/archive/`).
2. `status == "needs-human"`, OR (`status == "open"` and `"human"` is in `capabilities`).
3. `lease_state` is `"unclaimed"` or `"expired"` (or `lease_state == "active"` when `A_caller` is supplied and `claim.by == A_caller`).
4. `blockers_satisfied == true`.
5. `deferred == false`.

**`burn_eligible`** (safe for unattended autonomous backlog-burn sweeps) is `true` if and only if all of the following hold:

1. `runnable == true` (evaluated against the worker's `C_worker`).
2. `mode == "autonomous"`.
3. `done_when` contains at least one string with non-whitespace characters (§6.2, §10.2).

---

## 6. Context, deliverable gravity, resolution, and verification

### 6.1 Context and Deliverable Gravity: `start_from` and `deliver_to`

```yaml
start_from:
  - src/auth/refresh.ts
  - https://datatracker.ietf.org/doc/html/rfc6749#section-6
deliver_to:
  - src/auth/refresh.ts
  - tests/test_auth.py
```

- `start_from`: Optional list of path-field values (§7.2)—workspace paths or external URIs—identifying the files or references a fresh session SHOULD inspect first so it can execute without prior conversation history. Validators SHOULD emit a warning if a local `start_from` path does not exist on an **active, dependency-ready item** (`status` not in `{"triage", "done", "dropped"}` and `blockers_satisfied == true`), and emit at most an informational notice when `status == "triage"` or `blockers_satisfied == false` (because an upstream prerequisite in `blocked_by` may be responsible for creating that file).
- `deliver_to`: Optional list of path-field values (§7.2) declaring where the item's durable artifacts MUST land.

**Deliverable Gravity.** Queue items are transient operational envelopes, not permanent storage for project code, architecture records, or research findings. Durable outputs belong in workspace files declared in `deliver_to` (or recorded in `outputs`, §6.3), never trapped solely inside a closed item's prose body. When an active item (outside `archive/`) has `status: done`, every local path in `deliver_to` SHOULD exist in the workspace; validators SHOULD emit a warning when any declared local `deliver_to` target is missing on an active `done` item (and at most an informational notice on archived `done` items inside `archive/`, since workspace files may be refactored after archival).

### 6.2 Completion criteria: `done_when`

```yaml
done_when:
  - "ADR written at docs/adr/004-http3-client.md comparing connection migration and memory overhead"
  - "All unit tests in tests/http/ pass"
```

- `done_when`: Optional list of strings (each containing at least one non-whitespace character) stating concrete, verifiable conditions that must hold before transitioning `status` to `done`.
- At least one non-blank `done_when` entry is required for `burn_eligible` (§5.6). Validators SHOULD emit a warning when an item declares `mode: autonomous` without at least one non-blank `done_when` entry.

### 6.3 Creation and resolution: `created`, `resolved`, and `outputs`

```yaml
created: { by: "human:alex", at: "2026-10-14T10:15:00Z" }
resolved:
  by: agent/coder-v1
  at: "2026-10-15T14:42:00Z"
  summary: Guarded null refresh tokens with RefreshTokenError and added unit coverage.
outputs:
  - src/auth/refresh.ts
  - tests/test_auth.py
```

- `created`: Optional mapping recording item creation. `created.by` (actor, §8) is REQUIRED in `created`; `created.at` (RFC 3339 timestamp) is Optional (RECOMMENDED).
- `resolved`: Optional mapping recording the transition to a terminal state (`done` or `dropped`). `resolved.by` (actor, §8) and `resolved.at` (RFC 3339 timestamp, SHOULD be `date-time`) are REQUIRED in `resolved`; `resolved.summary` (short outcome note) is Optional. Producers SHOULD populate `resolved` whenever closing an item. Validators SHOULD warn if `resolved` appears on a non-terminal item.
- `outputs`: Optional list of path-field values (§7.2) recording the concrete workspace paths or external URIs (such as a pull request or build artifact URL) produced on completion. Validators SHOULD warn if a local path in `outputs` does not exist on an active `status: done` item outside `archive/` (and emit at most an informational notice for archived `done` items inside `archive/`).

### 6.4 Verification and computed `verification_tier`: `verified`

OQF separates `resolved` from `verified` because the actor that *executes* an item is frequently distinct from the actor or automated check that *confirms* the outcome.

```yaml
verified:
  - { by: "process:pytest", at: "2026-10-15T14:43:05Z", note: "42 passed in 0.61s" }
  - { by: "human:alex", at: "2026-10-15T16:10:00Z", note: "Reviewed error codes" }
```

- `verified`: Optional list of verification event mappings (a bare single `{ by, at, note? }` mapping MUST be promoted to a one-element list per §10.2). In each event, `by` (actor, §8) and `at` (RFC 3339 timestamp, SHOULD be `date-time`) are REQUIRED, and `note` (string) is Optional. Consumers ignore incomplete events lacking `by` or a valid `at` and SHOULD warn (§10.2).

**Current verification events.** A valid `verified` event is **current** when `resolved` (or `resolved.at`) is absent, or when `event.at >= resolved.at`. If `resolved.at` is present but unparseable, consumers MUST fail closed and treat no verification events as current. When an item is reopened, modified, and re-closed with a later `resolved.at`, earlier `verified` events remain in the file as audit history but cease to be current until confirmed again at or after the new `resolved.at`.

**Computed `verification_tier`.** Consumers compute `verification_tier` strictly from current `verified` events, from lowest to highest:

- No current verification event ⇒ **`unverified`**.
- Current events from non-`human:` actors only (`process:*`, `team:*`, `<producer>/<version>`, or unknown schemes) ⇒ **`machine-verified`**.
- At least one current event from a `human:<id>` actor (§8) ⇒ **`human-verified`**.

`verification_tier` is an advisory quality and audit signal; consumers MUST NOT reject unverified items (§10.2).

---

## 7. Paths, links, and workspace boundaries

Because an OQF bundle usually resides in a subdirectory of a project repository (such as `<repo>/queue/`) while items inspect and produce files across the enclosing repository (`src/`, `docs/`, `tests/`), OQF defines deterministic rules for locating `<workspace_root>`, resolving frontmatter path fields versus Markdown body links, and enforcing a strict local sandbox boundary.

### 7.1 Determining `workspace_root`

Let `<canonical_bundle_root>` be the canonical real filesystem path of `<bundle_root>` (resolving all symbolic links). Consumers determine the canonical `<workspace_root>` using three steps in exact precedence order:

1. **Explicit `workspace_root` in `<bundle_root>/index.md`:** If `<bundle_root>/index.md` frontmatter declares a non-empty string `workspace_root` (§9.1), resolve it relative to `<canonical_bundle_root>` and canonicalize its real path. The resulting path MUST exist as a directory and MUST equal `<canonical_bundle_root>` or an ancestor directory containing `<canonical_bundle_root>`. If it does not exist, is not a directory, or does not contain `<canonical_bundle_root>`, consumers MUST ignore the invalid value, emit a warning, and fall back directly to `<canonical_bundle_root>` (step 3).
2. **Nearest `.git` ancestor:** Otherwise, inspect `<canonical_bundle_root>` and walk upward through its canonical parent directories; the nearest directory containing a `.git` entry (either a `.git/` directory or a `.git` worktree/submodule file) is `<workspace_root>`.
3. **Bundle-root fallback:** If no `.git` ancestor exists, `<workspace_root>` is `<canonical_bundle_root>`.

### 7.2 Frontmatter path fields

The item path fields are `start_from`, `deliver_to`, and `outputs` (§6.1, §6.3). Each value resolves as follows:

1. **External URI:** A value with an RFC 3986 URI scheme (`^[a-zA-Z][a-zA-Z0-9+.-]*:`, such as `https://...`) is an external URI.
2. **Item-relative POSIX path (`./` or `../`):** A value starting with `./` or `../` is a literal POSIX relative path resolved from the parent directory of the containing item file.
3. **Workspace-root POSIX path (bare path or leading `/`):** Any other value (for example `src/auth/refresh.ts`, `src/app/[slug]/page.tsx`, or `/src/auth/refresh.ts`) is a literal POSIX relative path resolved from **`<workspace_root>`** (after stripping any leading `/`).

Non-URI frontmatter path values are **literal POSIX filesystem paths** using `/` separators—consumers MUST NOT strip `#` or `?` characters or perform percent-decoding on them, so framework paths containing brackets, spaces, or symbols work without URI escaping. Producers SHOULD NOT use `\` as a path separator. Resolving bare frontmatter paths from `<workspace_root>` guarantees that moving an item between lanes (`queue/work/`) or compacting it into `queue/archive/2026-10/` never breaks its `start_from`, `deliver_to`, or `outputs` paths. (On `<bundle_root>/index.md`, `workspace_root` is also a literal POSIX path resolved from `<canonical_bundle_root>` per §7.1.)

### 7.3 Markdown body links

Inline `[text](target)` and reference-style `[text][ref]` links inside Markdown bodies (outside fenced code blocks, indented code blocks, and inline code spans) follow standard CommonMark URI-reference resolution so links work natively in git hosting UIs and text editors:

1. **External URI:** A target with a URI scheme (`https://...`, `mailto:...`) is an external URI.
2. **Bundle-root path (leading `/`):** After stripping `#fragment` and `?query` and percent-decoding `%XX` octets, a target starting with `/` (for example `/work/q-a7f3-fix-null-token.md`) resolves relative to **`<bundle_root>`**.
3. **File-relative path:** After stripping `#fragment` and `?query` and percent-decoding `%XX` octets, any other non-empty target (for example `./q-4f8a-refactor-retry.md`, `../research/q-8c1d-evaluate-http3-clients.md`, or `../../src/auth/refresh.ts`) resolves relative to the **parent directory of the containing Markdown file** (a pure `#fragment` link refers to the containing file itself).

**Identifiers and syntax.** CommonMark body link targets are RFC 3986 URI references: spaces and URI-reserved characters MUST be percent-encoded in Markdown links (for example `my%20report.md`). Filesystem paths are case-sensitive, and producers SHOULD NOT create files whose paths differ only by ASCII case. Non-CommonMark syntaxes such as `[[wikilinks]]` are not links in OQF. Broken links do not violate bundle conformance (§10.2), though validators SHOULD warn on broken in-workspace links.

### 7.4 Workspace sandbox boundary

Canonical `<workspace_root>` is a hard security boundary for local filesystem access:

- Consumers MUST NOT read, write, or follow any frontmatter path field or Markdown body link whose lexically normalized path—or canonical real path after resolving symbolic links—lies outside canonical `<workspace_root>`.
- Any local path or symbolic link escaping canonical `<workspace_root>` MUST be treated as out-of-bounds and ignored for local file operations, and validators SHOULD emit a warning.

---

## 8. Actor convention

All identity fields—`created.by`, `claim.by`, `resolved.by`, `verified[].by`, and `handoff.md`'s `updated_by`—use a single actor string convention with two valid forms:

1. **`<producer>/<version>`** for automated agents, CLI runners, and tools (matching `^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$`, for example `agent/coder-v1`, `agent/researcher-v1`, or `oqf-scan/0.1.0`).
2. **`<scheme>:<id>`** for people, groups, and named processes (matching `^[a-z][a-z0-9+.-]*:[^\s]+$`, where `<id>` is a non-empty opaque identifier without whitespace). OQF defines three standard schemes:

| Scheme | Meaning | Example |
| :---- | :---- | :---- |
| `human:` | An individual person. | `human:alex` |
| `team:` | A group, team, or organizational role. | `team:payments-core` |
| `process:` | A deterministic script, CI job, or test runner. | `process:pytest` |

Producers MAY introduce other `<scheme>:<id>` prefixes. Consumers MUST accept unknown schemes and treat them as non-human. Validators SHOULD warn on actor strings that match neither `<producer>/<version>` nor `<scheme>:<id>`.

**Human privilege separation.** Only the `human:` scheme grants the `human-verified` verification tier (§6.4). Producers MUST NOT record `human:<id>` for automated checks, agent sign-offs, or `team:` reviews whose individual human reviewer is unspecified.

---

## 9. Reserved bundle files and compaction

### 9.1 `index.md`

`<bundle_root>/index.md` is REQUIRED in every conformant OQF bundle (§10.1). It serves two roles: identifying `<bundle_root>` via required `oqf_version` frontmatter (plus optional bundle-level metadata), and providing a progressive-disclosure directory map so humans and agents can orient themselves without opening every item. Optional `index.md` files MAY also appear in subdirectories (`work/index.md`) to summarize large lanes.

- **Root-only frontmatter and `oqf_version` rule:** `<bundle_root>/index.md` MUST carry a YAML frontmatter mapping containing a non-empty string `oqf_version` (§10.1). Subdirectory `index.md` files MUST NOT carry YAML frontmatter; frontmatter in a subdirectory `index.md` is a bundle conformance error (§10.1). Requiring `oqf_version` exclusively on `<bundle_root>/index.md` lets upward and downward filesystem walks identify OQF bundle roots deterministically without false-matching unrelated `docs/index.md` files or other Markdown directories.

```yaml
---
oqf_version: "0.1"                 # REQUIRED on <bundle_root>/index.md
title: Acme API Work Queue
description: Engineering, security research, and release-gate tasks for the Acme HTTP service.
license: MIT
workspace_root: ..
capabilities:
  local-code: Read/write workspace access and local unit-test execution
  external-research: Public web and standards documentation lookup
  review: Fresh-context code and specification verification
---
```

**Required on `<bundle_root>/index.md`:**

- `oqf_version`: Non-empty quoted string naming the OQF specification version used by the bundle, e.g., `"0.1"` (§11). Producers MUST quote `oqf_version` so YAML parsers read a string rather than a floating-point number.

**Optional on `<bundle_root>/index.md`:**

- `title`: Display name of the bundle.
- `description`: One-sentence scope summary. Multi-repository scanners and agents inspect this sentence to decide whether a bundle is relevant before reading items.
- `license`: License of the bundle content as an SPDX license expression string (for example `MIT`, `Apache-2.0`, or `LicenseRef-Proprietary`).
- `workspace_root`: Literal POSIX relative path from `<bundle_root>` to the enclosing workspace root, validated per §7.1.
- `capabilities`: Single-level mapping `{ <slug>: "<description>" }` documenting capability slugs used by items in the bundle (§5.5). Items MAY still reference capability slugs not listed in `index.md` (validators MAY emit an informational notice).
- Extension keys (`x-*`, §4.1) are permitted at bundle level and apply to the bundle rather than inheriting onto items.

**Parallel-safe maintenance and preservation on regeneration.** `<bundle_root>/index.md` is not required to list every active item; it MAY summarize lanes and key reserved files at directory level. Concurrent sessions and parallel subagents claiming, creating, or closing item files do not need to update `index.md` (or `handoff.md` / `log.md`) on every item transition, avoiding central-file merge conflicts. Any tool or coordinator pass that regenerates `index.md` listings MUST preserve the existing YAML frontmatter of `<bundle_root>/index.md` intact, including unknown and `x-*` keys.

**Fast cross-repository discovery (informative).** Because `<bundle_root>/index.md` with `oqf_version` uniquely marks each queue root and item eligibility depends only on YAML frontmatter, a zero-LLM scanner walking a parent folder of dozens of repositories can prune dot-directories and build/dependency trees (`node_modules`, `target`, `dist`, `build`), skip `<bundle_root>/archive/` during initial active-item enumeration, stop each file read at the closing `---` frontmatter delimiter, and **lazily scan `<bundle_root>/archive/` frontmatter only within bundles where an active item declares `blocked_by` IDs not already found among active items** (§5.3)—computing a ranked cross-repository `runnable` or `burn_eligible` backlog in milliseconds.

### 9.2 `handoff.md`

`handoff.md` is an optional bounded orientation snapshot placed at `<bundle_root>/handoff.md` (validators SHOULD warn if `handoff.md` appears in a subdirectory). Unlike an append-only chat transcript or changelog, `handoff.md` is **overwritten in place** to orient the next incoming human or agent session in seconds: current branch or deployment state, what just finished, active hazards, and recommended next focus.

`handoff.md` MAY be frontmatter-free plain Markdown, or MAY start with a YAML frontmatter mapping containing optional metadata:

```yaml
---
updated_at: "2026-10-15T14:50:00Z"
updated_by: agent/coder-v2
focus: [q-4f8a, q-5e0c]
---
```

- `updated_at`: RFC 3339 `date-time` when the handoff snapshot was written.
- `updated_by`: Actor (§8) that wrote the snapshot.
- `focus`: List of item `id` strings (§4.2) highlighting immediate next priorities (validators SHOULD warn if a `focus` ID does not exist or is already terminal).
- Extension keys (`x-*`, §4.1) are permitted and MUST be preserved on partial metadata updates.

**Bloat ceiling.** `handoff.md` SHOULD NOT exceed **150 lines** or **8,192 bytes (8 KiB)**; validators SHOULD emit a warning when either threshold is exceeded.

### 9.3 `triage.md`

`triage.md` is an optional zero-ceremony rapid-capture inbox placed at `<bundle_root>/triage.md` (validators SHOULD warn if placed in a subdirectory). When a human or agent spots a tangent, bug, or follow-up question mid-task, appending one bullet line to `triage.md` offloads it immediately without breaking focus to author a full item file.

- **No frontmatter:** `triage.md` MUST NOT contain a YAML frontmatter block (`---` on line 1 is a conformance error, §10.1). Keeping `triage.md` frontmatter-free prevents header merge conflicts when concurrent sessions append bullets.
- **Body convention:** Standard GFM task-list bullets (`- [ ] Check retry jitter under HTTP 429 bursts`) or plain list items.
- **Promotion lifecycle (informative):** Triage bullets are not items and are never `runnable` or `burn_eligible`. During periodic grooming, a producer promotes worthwhile bullets into standalone item `.md` files (or resolves trivial notes) and deletes the processed lines from `triage.md`.
- **Bloat ceiling:** `triage.md` SHOULD NOT exceed **50 open top-level list bullets** (counting unchecked task bullets `- [ ]` / `* [ ]` and plain top-level `- ` / `* ` / `+ ` bullets outside code blocks, while excluding checked `- [x]` / `- [X]` items) or **8,192 bytes (8 KiB)**; validators SHOULD emit a warning when either threshold is exceeded.

### 9.4 `log.md`

`log.md` is an optional reverse-chronological history of completed, compacted, or dropped work (RECOMMENDED at `<bundle_root>/log.md`, permitted in subdirectories for lane-scoped logs).

```markdown
# Queue Completion Log

## 2026-10-14

- **Done** `q-19b0`: Added typed `RefreshTokenError` hierarchy -> `src/auth/errors.ts`
- **Dropped** `q-11a4`: Superseded by `q-4f8a`
```

- **No frontmatter:** `log.md` MUST NOT contain YAML frontmatter (line 1 MUST NOT be `---`, §10.1).
- **Date headings:** Entries are grouped under level-2 CommonMark ATX headings (outside fenced or indented code blocks) in strict ISO 8601 `## YYYY-MM-DD` calendar-date form, ordered newest date first. Any `## ` heading in `log.md` outside code blocks whose heading text is not a valid `YYYY-MM-DD` date is a bundle conformance error (§10.1); non-strictly-decreasing or duplicate date headings SHOULD trigger a validator warning.
- **Entries:** Bullet lines under each date heading are free-form CommonMark prose; starting entries with a bold action label (`**Done**`, `**Dropped**`, `**Archived**`) and the item `id` is a convention, not a conformance requirement.

### 9.5 Compaction and bloat thresholds

To prevent active directories from degrading into slow historical graveyards over months of operation, producers SHOULD compact terminal (`done` and `dropped`) items periodically—typically in a single-owner maintenance or handoff pass rather than forcing concurrent workers to edit `log.md` or `index.md` on every task completion—using either (or both) of two conformant patterns **(informative)**:

1. **Archive Move:** Move the closed item file into `<bundle_root>/archive/` (conventionally `<bundle_root>/archive/YYYY-MM/<filename>.md`) and optionally record a summary bullet in `log.md`. Because ID uniqueness (§4.2) checks `archive/` and `blocked_by` (§5.3) lazily resolves archived prerequisites while active scans skip `archive/`, archiving preserves full verification metadata and dependency history at zero active-context cost.
2. **Log-and-Evict:** Prepend a dated completion entry to `log.md` recording the item `id`, summary, and landed `deliver_to` / `outputs` paths; remove the completed `id` from any active item's `blocked_by` list; and delete the closed item file (relying on git history if full text inspection is ever needed).

**Validator bloat guardrails.** Exceeding a bloat ceiling never makes a bundle non-conformant (§10.2), but validators SHOULD emit a Warning on any of the following conditions:

| Target | Warning Threshold |
| :---- | :---- |
| `<bundle_root>/handoff.md` | More than **150 lines** or more than **8,192 bytes** |
| `<bundle_root>/triage.md` | More than **50 open top-level list bullets** or more than **8,192 bytes** |
| Active directories (outside `archive/`) | More than **20 terminal (`done` or `dropped`) items** uncompacted |

---

## 10. Conformance and consumer tolerance

### 10.1 Bundle conformance

A directory `<bundle_root>` is **conformant** with OQF v0.1 when all six conditions hold:

1. `<bundle_root>/index.md` exists and begins with a YAML frontmatter mapping containing a non-empty string `oqf_version` (§9.1).
2. In `<bundle_root>/index.md`, any `handoff.md`, or any non-reserved `.md` file under `<bundle_root>` (§3.2) whose line 1 is `---`, the frontmatter block is closed by a `---` line and parses as a YAML 1.2 Core Schema mapping (not `null`, a scalar, or a list) with no duplicate keys (§4).
3. Every subdirectory `index.md` (§9.1), `triage.md` (§9.3), and `log.md` (§9.4) present under `<bundle_root>` has no YAML frontmatter block (line 1 is not `---`).
4. Every level-2 CommonMark ATX heading (`## `) outside code blocks in any `log.md` under `<bundle_root>` is a valid `YYYY-MM-DD` calendar date (§9.4).
5. Effective item `id` values (§4.2) are unique (by exact case-sensitive string comparison) across all items in the bundle (active items plus `archive/`).
6. The `blocked_by` dependency graph across all items in the bundle contains no cycles (§5.3).

A non-reserved `.md` file without frontmatter (line 1 is not `---`) or whose valid frontmatter mapping has a blank `status` is classified as a non-item Markdown file (§3.2) and does not make the bundle non-conformant.

### 10.2 Consumer tolerance rules

Consumers:

- MUST classify files using §3.2 and MUST NOT treat `index.md`, `handoff.md`, `triage.md`, or `log.md` as items.
- MUST ignore dot-paths inside `<bundle_root>` during bundle enumeration (§3.2) and MUST NOT follow symbolic links escaping canonical `<bundle_root>` during bundle enumeration (or enter directory-symlink loops) or access local paths resolving outside canonical `<workspace_root>` (§7.4). (Dot-paths in the enclosing workspace outside `<bundle_root>`, such as `.github/workflows/ci.yml` in `start_from` or `deliver_to`, are valid workspace targets.)
- MUST resolve frontmatter path fields as literal POSIX paths per §7.2 and CommonMark body links (with `#fragment`/`?query` stripping and percent-decoding) per §7.3.
- MUST NOT reject files or mappings containing unknown keys (including `x-*` extension keys) at any level, and modifying producers MUST preserve unknown keys (§4.1, §9.1).
- MUST evaluate `status`, `lease_state`, `blockers_satisfied`, `deferred`, `runnable`, `human_actionable`, and `burn_eligible` fail-closed:
  - Unknown or non-string `status` values are non-terminal, non-runnable, and non-human-actionable (§5.1).
  - Non-blank, non-mapping, incomplete, or unparseable `claim` values yield `lease_state == "malformed"` and are neither runnable nor reclaimable (§5.2).
  - Missing, blank, non-scalar, `dropped`, or cyclic `blocked_by` targets yield `blockers_satisfied == false` (§5.3).
  - Unparseable `not_before` values yield `deferred == true` (§5.4).
  - Items lacking explicit `mode: autonomous` or lacking at least one non-whitespace `done_when` string yield `burn_eligible == false` (§5.6).
- MUST compute `verification_tier` strictly from current `verified` events (`resolved.at` absent, or `event.at >= resolved.at`), failing closed to `unverified` if `resolved.at` is unparseable, and granting `human-verified` exclusively to `human:<id>` actors (§6.4, §8).
- SHOULD surface warnings rather than silently discarding malformed optional fields, expired leases, unresolved blockers on active non-terminal items, or missing `deliver_to` outputs on `done` items.

**Value-shape normalization.** Consumers apply four tolerance rules when fields are absent, empty, or have unexpected YAML types:

1. **Blank equals absent:** `null`, `""` (empty string), `[]` (empty list), and `{}` (empty mapping) are treated identically to an absent key before field-specific shape checks (including `claim`, §5.2).
2. **Scalar/mapping-to-list promotion and list-element hygiene:** Where a field expects a list (`tags`, `capabilities`, `blocked_by`, `start_from`, `deliver_to`, `done_when`, `outputs`, `verified`, and `handoff.md`'s `focus`), consumers MUST accept a single non-blank scalar (or a single `{ by, at, note? }` mapping for `verified`) as a one-element list, and MUST NOT split scalar strings on commas or whitespace. Inside string lists other than `blocked_by`, blank elements (`null`, `""`, or whitespace-only strings) and nested non-scalar elements are dropped and validators SHOULD emit a warning. Inside `blocked_by`, any blank or non-scalar element is retained as an unresolvable entry so `blockers_satisfied` fails closed to `false` with a validator warning (§5.3).
3. **Scalar string coercion and incomplete sub-mappings:** On optional string fields (`id`, `title`, `description`, `blocked_reason`, `superseded_by`, `resolved.summary`, `verified[].note`, root `index.md` `title`/`description`/`license`, and string-list elements), if unquoted YAML parsing produces a numeric or boolean scalar (`int`, `float`, `bool`), consumers coerce it to its canonical decimal or lowercase ASCII string (`"1920"`, `"true"`) and validators SHOULD emit an unquoted-lookalike warning; non-scalar values on scalar fields are ignored with a warning. (Non-string `status` values trigger a warning and fail closed as unknown `status` per §5.1; `oqf_version` on root `index.md` MUST be a string per §10.1; timestamp keys accept strings and YAML-native timestamps/dates per §5; actor keys `*.by` and `updated_by` require strings matching §8.) If `created`, `resolved`, or an element of `verified` lacks a required subkey (or has an invalid `verified[].at` timestamp), consumers ignore the incomplete entry and SHOULD warn, while an incomplete non-blank `claim` evaluates to `lease_state == "malformed"` (§5.2).
4. **Unknown enum values:** When `status`, `priority`, `effort`, or `mode` holds a value outside its defined vocabulary, consumers retain the raw value, validators SHOULD warn, and consumers apply the safe fallback defined in §5.1 and §5.5.

In all four cases, the bundle remains conformant.

**Consumers MUST NOT reject a bundle because of:**

- Missing optional reserved files (`handoff.md`, `triage.md`, `log.md`, `archive/`) or missing subdirectory `index.md` files.
- An unrecognized or newer `oqf_version` string value in `<bundle_root>/index.md` (§11).
- Missing optional frontmatter fields on any item (`id`, `title`, `priority`, `mode`, `capabilities`, `created`, `resolved`, `verified`, and others).
- Unknown extension keys (`x-*` or unprefixed future keys) or unfamiliar `capabilities` or `tags` slugs.
- Expired leases, unsatisfied or dangling `blocked_by` IDs, broken Markdown links, or missing `start_from` / `deliver_to` / `outputs` local targets.
- Bloat thresholds exceeded in `handoff.md`, `triage.md`, or active terminal items.

### 10.3 Diagnostic tiers (informative)

Reference validators separate findings into three severity tiers so automated CI checks can distinguish broken files from operational hygiene warnings and routine time-based observations:

| Tier | Bundle Conformant? | Default Exit / `--strict` Exit | Representative Checks |
| :---- | :---- | :---- | :---- |
| **Error** | No | Non-zero / Non-zero | Missing root `index.md` or missing/empty/non-string `oqf_version` on root `index.md`; unclosed `---` frontmatter block; invalid or non-mapping YAML frontmatter (including empty `---\n---`); duplicate YAML keys; frontmatter present in `triage.md`, `log.md`, or subdirectory `index.md`; non-`YYYY-MM-DD` `## ` heading in `log.md`; duplicate effective item `id`; `blocked_by` dependency cycle. |
| **Warning** | Yes | Zero / Non-zero | Malformed RFC 3339 timestamp, `full-date` used on `created.at` / `claim.*` / `resolved.at` / `verified[].at` / `handoff.md` `updated_at`, or bad actor string; unknown `status` / `priority` / `effort` / `mode` enum value; invalid effective `id` grammar, case-insensitive `id` near-collision, or `id` / filename-stem prefix divergence; `lease_state` is `malformed` or `expired`; residual `claim` on terminal item; dangling, blank, or `dropped` `blocked_by` target on active non-terminal item; `superseded_by` with `status != "dropped"`; `mode: autonomous` without `done_when`; active `status: done` item (outside `archive/`) with missing local `deliver_to` or `outputs` path; missing local `start_from` path on active dependency-ready item (`status` not in `{triage, done, dropped}` and `blockers_satisfied == true`); local path or symlink escaping `<workspace_root>`; non-item `.md` file; non-terminal item inside `archive/`; unquoted boolean/numeric string lookalike or blank list element; duplicate or out-of-order `log.md` dates; `handoff.md`, `triage.md`, or unarchived terminal-item bloat threshold exceeded. |
| **Info** | Yes | Zero / Zero | Active item is `overdue` (`now >= due`); missing local `start_from` path while `status == "triage"` or `blockers_satisfied == false`; missing local `deliver_to` or `outputs` path on archived `done` item inside `archive/`; dangling `blocked_by` or `superseded_by` target on terminal or archived item; `verified` entries exist but all predate `resolved.at`; item uses a capability slug not listed in root `index.md` `capabilities`; unprefixed unknown top-level key (suggesting `x-` prefix). |

---

## 11. Versioning

This document specifies OQF version **0.1**. OQF version identifiers take the form `<major>.<minor>`.

- **Before 1.0**, a minor version MAY introduce breaking changes. Each new specification version MUST document every breaking change along with a consumer fallback where one exists.
- **From 1.0 onward**, minor versions contain only backward-compatible additions (new optional frontmatter keys, new conventional body headings, or informative guidance). Breaking changes require incrementing `<major>`.
- A **breaking change** is the removal or rename of a defined key or reserved file, a change to the meaning or resolution rules of an existing key, or any tightening of §10.1 bundle conformance that renders previously conformant bundles non-conformant.
- Once a version of this specification is published, normative changes require a new version number.

Every conformant bundle MUST declare `oqf_version` (for example `oqf_version: "0.1"`) as a non-empty quoted string in the frontmatter of `<bundle_root>/index.md` (§9.1, §10.1). A consumer encountering an unfamiliar or newer `oqf_version` value SHOULD attempt best-effort consumption under the rules it knows rather than refusing the bundle.

### 11.1 Considered and deferred

The following features were evaluated and intentionally excluded from OQF v0.1:

- **Lock daemons and distributed lease servers.** File-based absolute timestamps (`claim.expires_at`, §5.2) cover shared worktrees and git-synchronized branches without violating the zero-runtime requirement.
- **Cross-repository `blocked_by` URIs.** Resolving dependencies across uncloned or remote repositories breaks offline determinism and sub-second local scanning. Producers waiting on an external repository in v0.1 can use `status: blocked` with `blocked_reason` (or an `x-*` extension key).
- **Executable workflow DAGs, loops, and conditional branching.** OQF models declarative work items and prerequisite edges, not a Turing-complete pipeline language or workflow runner.
- **Hardcoded vendor or model routing fields.** Model identifiers churn rapidly and lock tracked repositories to specific vendors. Abstract `capabilities` (§5.5) keep items portable while letting each operator bind capabilities to any client or model externally.

---

## Appendix A: Worked example

The directory tree below shows a complete OQF v0.1 bundle at `queue/` inside an enclosing git repository `acme-api/` (`<workspace_root>` = `acme-api/`, `<bundle_root>` = `acme-api/queue/`). The six items (five active across `work/`, `research/`, and `human/`, plus one compacted prerequisite in `archive/`) illustrate autonomous burn eligibility, active versus expired leases, dependency blocking, archived blocker satisfaction, and a single-step human approval gate.

```text
acme-api/                                       # Workspace root (.git present)
  .git/
  src/
    auth/
      config.ts                                 # Auth session & refresh-token TTL constants
      errors.ts                                 # Landed output of archived q-19b0
      refresh.ts
    http/
      client.ts
  docs/
    adr/
  tests/
    test_auth.py
  queue/                                        # Bundle root
    index.md
    handoff.md
    triage.md
    log.md
    work/
      q-a7f3-fix-null-token.md                  # Open, autonomous, unblocked by archived q-19b0
      q-4f8a-refactor-retry.md                  # Open, actively claimed until 16:00Z
      q-9d2e-enable-http3-transport.md          # Open, blocked_by q-4f8a and q-8c1d
    research/
      q-8c1d-evaluate-http3-clients.md          # Open, autonomous, expired lease from 13:00Z
    human/
      q-5e0c-approve-token-ttl.md               # needs-human single-step decision gate (overdue)
    archive/
      2026-10/
        q-19b0-auth-error-types.md              # Archived done prerequisite (human-verified)
```

`queue/index.md` — bundle root marker, capability dictionary, and progressive-disclosure map:

```markdown
---
oqf_version: "0.1"
title: Acme API Work Queue
description: Backend engineering, protocol research, and release decisions for acme-api.
license: MIT
capabilities:
  local-code: Read/write workspace access with local test runner execution
  external-research: External web and RFC documentation access
---

# Acme API Work Queue

Live session context is in [handoff.md](handoff.md); raw captures go in [triage.md](triage.md); completed history is in [log.md](log.md).

## Active Work

* [q-a7f3: Handle null refresh token](work/q-a7f3-fix-null-token.md) - Guard missing refresh tokens with typed `RefreshTokenError`.
* [q-4f8a: Refactor HTTP retry backoff](work/q-4f8a-refactor-retry.md) - Add decorrelated jitter to outbound client retries.
* [q-9d2e: Enable HTTP/3 transport](work/q-9d2e-enable-http3-transport.md) - Wire selected HTTP/3 client behind feature flag.

## Research

* [q-8c1d: Evaluate HTTP/3 client libraries](research/q-8c1d-evaluate-http3-clients.md) - Compare connection migration, TLS footprint, and license compatibility.

## Human Gates

* [q-5e0c: Approve refresh-token max TTL](human/q-5e0c-approve-token-ttl.md) - Choose 7-day vs. 30-day absolute refresh-token lifetime for v2.4.
```

`queue/handoff.md` — bounded, overwritten live orientation snapshot:

```markdown
---
updated_at: "2026-10-15T14:35:00Z"
updated_by: agent/coder-v2
focus: [q-5e0c, q-a7f3, q-8c1d]
---

# Session Handoff

- **Current state:** `main` is green (`18 passed`). `q-19b0` landed `src/auth/errors.ts` and moved to `archive/2026-10/`, unblocking `q-a7f3`.
- **In progress:** `agent/coder-v2` holds an active lease on `q-4f8a` until `16:00Z` reworking outbound retry jitter.
- **Needs attention:** `q-5e0c` is awaiting a quick human TTL decision; `q-8c1d` has an expired research lease from `13:00Z` and can be reclaimed.
```

`queue/triage.md` — frontmatter-free rapid-capture inbox:

```markdown
# Triage Inbox

- [ ] Check whether healthcheck endpoint logs noisy stack traces on client disconnect
- [ ] Audit `Retry-After` header parsing when value is an HTTP-date string instead of seconds
```

`queue/log.md` — frontmatter-free reverse-chronological completion log:

```markdown
# Completion Log

## 2026-10-14

- **Done** `q-19b0`: Added typed `RefreshTokenError` hierarchy -> `src/auth/errors.ts` (archived to `archive/2026-10/q-19b0-auth-error-types.md`)
```

`queue/archive/2026-10/q-19b0-auth-error-types.md` — archived completed prerequisite with both machine and human verification:

```markdown
---
id: q-19b0
title: Define typed RefreshTokenError hierarchy
status: done
priority: p1
effort: xs
mode: autonomous
capabilities: [local-code]
created: { by: agent/planner-v1, at: "2026-10-14T15:00:00Z" }
deliver_to: [src/auth/errors.ts]
done_when:
  - "RefreshTokenError exported from src/auth/errors.ts with stable machine error codes"
resolved:
  by: agent/coder-v1
  at: "2026-10-14T16:20:00Z"
  summary: Added RefreshTokenError class with missing_token, expired_token, and revoked_token codes.
outputs: [src/auth/errors.ts]
verified:
  - { by: "process:pytest", at: "2026-10-14T16:21:10Z", note: "18 passed" }
  - { by: "human:alex", at: "2026-10-14T17:05:00Z", note: "Error codes match public API contract" }
---

## Context

Prerequisite error types for session rotation hardening (`q-a7f3`).
```

`queue/work/q-a7f3-fix-null-token.md` — unblocked autonomous coding item ready for unattended burn:

```markdown
---
id: q-a7f3
title: Handle null refresh token during session rotation
description: Guard missing refresh_token payloads with RefreshTokenError('missing_token').
status: open
priority: p1
effort: s
mode: autonomous
capabilities: [local-code]
blocked_by: [q-19b0]
due: "2026-10-16T00:00:00Z"
created: { by: agent/planner-v1, at: "2026-10-14T18:00:00Z" }
start_from: [src/auth/refresh.ts, src/auth/errors.ts]
deliver_to: [src/auth/refresh.ts, tests/test_auth.py]
done_when:
  - "rotateSession() throws RefreshTokenError('missing_token') on null or empty refresh_token"
  - "Unit tests in tests/test_auth.py pass"
---

## Steps

1. Validate `payload.refresh_token` before trimming in `src/auth/refresh.ts`.
2. Add regression tests in `tests/test_auth.py`.
```

`queue/work/q-4f8a-refactor-retry.md` — actively claimed item held by another worker:

```markdown
---
id: q-4f8a
title: Refactor HTTP client retry backoff to decorrelated jitter
status: open
priority: p1
effort: m
mode: autonomous
capabilities: [local-code]
claim:
  by: agent/coder-v2
  at: "2026-10-15T14:30:00Z"
  expires_at: "2026-10-15T16:00:00Z"
created: { by: "human:alex", at: "2026-10-15T09:00:00Z" }
start_from: [src/http/client.ts]
deliver_to: [src/http/client.ts]
done_when:
  - "Retry delay uses bounded decorrelated jitter with deterministic seed support in tests"
---

## Context

Prevents synchronized retry storms across worker replicas when upstream rate-limits trip.
```

`queue/research/q-8c1d-evaluate-http3-clients.md` — crashed session's expired lease, reclaimable by an `external-research` worker:

```markdown
---
id: q-8c1d
title: Evaluate HTTP/3 client libraries for outbound transport
description: Write ADR comparing candidate libraries on connection migration, memory, and MIT/Apache-2.0 licensing.
status: open
priority: p2
effort: m
mode: autonomous
capabilities: [external-research]
claim:
  by: agent/researcher-v1
  at: "2026-10-15T11:00:00Z"
  expires_at: "2026-10-15T13:00:00Z"
created: { by: "human:alex", at: "2026-10-15T09:15:00Z" }
deliver_to: [docs/adr/004-http3-client.md]
done_when:
  - "docs/adr/004-http3-client.md compares at least two MIT/Apache-2.0 libraries with benchmark citations and a clear recommendation"
---

## Notes

- Checked RFC 9000 connection-migration requirements before session disconnect; `docs/adr/004-http3-client.md` not yet created.
```

`queue/work/q-9d2e-enable-http3-transport.md` — dependent item held until both `q-4f8a` and `q-8c1d` reach `done`:

```markdown
---
id: q-9d2e
title: Enable HTTP/3 transport behind outbound feature flag
status: open
priority: p2
effort: l
mode: autonomous
capabilities: [local-code]
blocked_by: [q-4f8a, q-8c1d]
created: { by: agent/planner-v1, at: "2026-10-15T09:30:00Z" }
start_from: [src/http/client.ts, docs/adr/004-http3-client.md]
deliver_to: [src/http/client.ts]
done_when:
  - "ACME_ENABLE_HTTP3=1 selects the library chosen in docs/adr/004-http3-client.md while preserving retry jitter"
---

## Context

Waits for retry refactoring (`q-4f8a`) and the HTTP/3 library selection ADR (`q-8c1d`).
```

`queue/human/q-5e0c-approve-token-ttl.md` — low-friction single-step human approval gate targeting a durable config file:

```markdown
---
id: q-5e0c
title: Approve absolute refresh-token TTL for v2.4
status: needs-human
priority: p0
effort: xs
due: "2026-10-15T12:00:00Z"
created: { by: agent/planner-v1, at: "2026-10-14T18:10:00Z" }
start_from: [src/auth/config.ts, src/auth/refresh.ts]
deliver_to: [src/auth/config.ts]
---

## Human Gate

Choose the maximum refresh-token lifetime (`MAX_REFRESH_TTL_DAYS` in `src/auth/config.ts`) before rotation forces re-authentication:

- **Option A (7 days):** Tighter stolen-token window; requires weekly CLI re-login.
- **Option B (30 days):** Matches current web session policy; lower developer friction.

**To resolve:** Update `MAX_REFRESH_TTL_DAYS` in `src/auth/config.ts` (or record `Option A` or `Option B` in `## Notes` and set `status: open`, `capabilities: [local-code]` for an agent to apply) and close with `status: done`.
```

### Consumer outcome matrix

A consumer evaluating this bundle at **`now = 2026-10-15T15:00:00Z`** (for any caller other than `agent/coder-v2`) computes the following deterministic results:

| Item ID | Stored `status` | `lease_state` | `blockers_satisfied` | Worker `{local-code}` (`runnable` / `burn_eligible`) | Worker `{external-research}` (`runnable` / `burn_eligible`) | Human Inbox (`human_actionable`) | Additional Computed Signals |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| `q-19b0` | `done` (in `archive/`) | `none` | `true` | `false` / `false` | `false` / `false` | `false` | `verification_tier: human-verified`; satisfies `q-a7f3` `blocked_by` |
| `q-a7f3` | `open` | `unclaimed` | `true` (`q-19b0` is `done`) | **`true` / `true`** | `false` / `false` | `false` | `overdue: false`; top-ranked task for `{local-code}` |
| `q-4f8a` | `open` | `active` (until `16:00Z`) | `true` | `false` / `false` | `false` / `false` | `false` | Held by `agent/coder-v2` (`runnable: true` only for `agent/coder-v2`) |
| `q-8c1d` | `open` | `expired` (at `13:00Z`) | `true` | `false` / `false` | **`true` / `true`** | `false` | Stale-claim warning; reclaimable by `{external-research}` |
| `q-9d2e` | `open` | `unclaimed` | `false` (`q-4f8a`, `q-8c1d` not `done`) | `false` / `false` | `false` / `false` | `false` | Unblocks automatically once `q-4f8a` and `q-8c1d` reach `done` |
| `q-5e0c` | `needs-human` | `unclaimed` | `true` | `false` / `false` | `false` / `false` | **`true`** | `overdue: true` (`due` was `12:00Z`); excluded from all agent runs |
