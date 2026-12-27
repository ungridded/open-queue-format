# Open Queue Format (OQF)

Open Queue Format (OQF) is a standalone, vendor-neutral, plain-text open standard for agent- and human-shared work queues, delegation backlogs, triage inboxes, and session handoffs in git repositories.

### 📖 [Read the Open Queue Format v0.1 specification → SPEC.md](SPEC.md)

> **This repository is primarily about the [Open Queue Format (OQF)](SPEC.md).**
>
> OQF is a **universal plain-text format** for representing operational work as ordinary UTF-8 Markdown files with YAML frontmatter inside a directory tree. It is **100% standalone** and **not tied to any agent, model provider, database, background daemon, or orchestration runtime**:
>
> - **Zero required software** — If you can `cat` a file, you can read an OQF queue. If you can edit text and `git commit`, you can produce, claim, and ship work items anywhere, including clean sandboxes and offline clones.
> - **Anyone can produce and consume OQF** — Humans in an editor or git web UI, coding and research agents across separate sessions, CI pipelines, or lightweight deterministic scripts.
>
> **The format itself is the core contribution.** The standalone zero-install [Operating Profiles](#operating-profiles-which-tier-should-i-use) (`OQF-Lite` and `OQF-Toolless`), portable [Agent Skills](#agent-skills--reference-scripts) paired with dependency-minimal validator and cross-repository scanner scripts (`validate.py` and `scan.py`), [sample repositories](samples/), and [companion guides](usecases/) shipped in this repository make OQF immediately actionable across solo local models, locked-down environments, and multi-agent fleets.
>
> **See OQF in practice:**
> - [`profiles/`](profiles/) — Copy-pasteable zero-install operating profiles ([`OQF-LITE.md`](profiles/OQF-LITE.md) and [`OQF-TOOLLESS.md`](profiles/OQF-TOOLLESS.md))
> - [`samples/minimal-repo/`](samples/minimal-repo/) — Minimal standalone queue in a small software repository
> - [`samples/multi-agent-repo/`](samples/multi-agent-repo/) — Multi-lane repository with leases, capability routing, human gates, and compacted history
> - [`usecases/okf/`](usecases/okf/) — Optional companion guide for pairing OQF operational queues with an Open Knowledge Format (OKF) bundle

## Why OQF?

Before standardization, shared agent work queues typically devolve into ad-hoc `TODO.md`, `HANDOFF.md`, and `WORK_QUEUE.md` files or fragile local CLI databases. OQF eliminates the structural failure modes of ad-hoc queues through file layout and queryable frontmatter:

- **Zero runtime, portable plain text.** Queues live in git as Markdown plus YAML frontmatter—no daemon, lock server, SaaS tracker, or installed task binary required. Diffs, blame, branch reviews, and sandboxed clones work out of the box.
- **Parallel-safe, collision-free topology.** Representing each discrete task as its own `.md` file lets concurrent sessions and parallel subagents create, claim, and resolve different items without triggering the adjacent-line git merge conflicts of monolithic queue files.
- **Structural bloat immunity and progressive disclosure.** Monolithic Markdown queues routinely balloon past 90 KB as logs, handoffs, and findings accumulate inline, burning context tokens on every turn. OQF isolates a root `index.md` map, an overwritten `handoff.md` snapshot, and `archive/` + `log.md` compaction so active context stays tiny over months of heavy use.
- **Deterministic leases and dependency graphs.** Instead of unchecked prose bullets (`Claimed by...`, `Blocked by...`), OQF records absolute RFC 3339 lease expirations (`claim.expires_at`), acyclic `blocked_by` item IDs, and `not_before` / `due` timestamps—allowing any consumer to detect crashed sessions and unblocked tasks from frontmatter alone.
- **Deliverable gravity, not trapped answers.** Without an output contract, agents paste research results and design decisions into the closed section of a queue file where future sessions never look. OQF's `deliver_to` and `outputs` fields require durable artifacts to land in real workspace files (`src/`, `docs/`, `tests/`), where validators verify their existence.
- **Arbitrary lanes instead of hardcoded queue files.** Repositories never outgrow rigid two-file templates (`WORK_QUEUE.md` + `RESEARCH_QUEUE.md`). A bundle scales smoothly from a flat four-file directory to arbitrary producer-chosen lane folders (`work/`, `research/`, `security/`, `human/`) under one uniform item schema.
- **Vendor-neutral capability routing and unattended backlog burn.** Items declare abstract `capabilities` (such as `local-code` or `external-research`), `mode: autonomous`, `priority`, `effort`, and checkable `done_when` criteria—enabling sub-second cross-repository sweeps to burn spare usage quota safely without hardcoding vendor or model names.
- **Zero-ceremony tangent offloading.** While collaborating live, dropping a one-line `- [ ]` bullet into frontmatter-free `triage.md` captures newly discovered bugs, tangents, or follow-ups in seconds without derailing the active conversation.
- **Low-friction human gates.** Items parked on human judgment or external actions (`status: needs-human` with a single-step `## Human Gate` ask) separate cleanly from autonomous agent queues so human attention is never buried inside machine task lists.

## Quickstart

### 1. Minimal 4-file queue

Adopting OQF takes one `queue/index.md` root marker declaring `oqf_version: "0.1"` and one Markdown file per item. `status` is the **only** required frontmatter key on an item:

```text
queue/
  index.md
  fix-readme-install.md
  add-healthcheck-timeout.md
  approve-release-window.md
```

`queue/index.md`:

```markdown
---
oqf_version: "0.1"
title: Service Work Queue
description: Operational tasks and release checks for the HTTP service.
---

# Service Work Queue

* [Fix outdated install flag in README](fix-readme-install.md)
* [Add timeout to upstream healthcheck](add-healthcheck-timeout.md)
* [Approve v1.4 release window](approve-release-window.md)
```

`queue/fix-readme-install.md`:

```markdown
---
status: open
---

# Fix outdated install flag in README

Update the quickstart command in `README.md` from `--legacy` to `--frozen-lockfile`.
```

From that single key (`status: open`), any OQF consumer derives item ID `fix-readme-install`, the display title from `# Fix outdated install flag in README`, default `priority: p2`, default `effort: m`, `lease_state: unclaimed`, and `runnable: true`.

### 2. Self-contained autonomous credit-burn item

When queuing delegated work for unattended execution—or for another session with different tool capabilities and zero shared chat history—add routing, context, deliverable, and completion fields:

`queue/work/q-a7f3-fix-null-token.md`:

```markdown
---
id: q-a7f3
title: Handle null refresh token during session rotation
description: Guard missing refresh_token payloads with typed RefreshTokenError.
status: open
priority: p1
effort: s
mode: autonomous
capabilities: [local-code]
start_from:
  - src/auth/refresh.ts
  - src/auth/errors.ts
deliver_to:
  - src/auth/refresh.ts
  - tests/test_auth.py
done_when:
  - "rotateSession() throws RefreshTokenError('missing_token') when refresh_token is null or empty"
  - "Unit tests in tests/test_auth.py cover null and empty refresh tokens and pass"
---

## Context

`rotateSession()` calls `payload.refresh_token.trim()` unconditionally, raising an unhandled `TypeError` for single-use guest sessions.

## Steps

1. Guard `payload.refresh_token` in `src/auth/refresh.ts` using `RefreshTokenError`.
2. Add regression tests in `tests/test_auth.py`.
```

Because this item is `status: open`, unblocked, unclaimed, explicitly marked `mode: autonomous`, and defines concrete `done_when` criteria, scanners immediately surface it as `burn_eligible: true` for any worker advertising `local-code`.

## How OQF Works

### Bundle anatomy

An OQF bundle is rooted at `<bundle_root>` (conventionally `queue/` inside a git repository) and combines one-file-per-item active tasks with four reserved filenames and one reserved archive directory ([SPEC.md §3](SPEC.md#3-bundle-structure), [§9](SPEC.md#9-reserved-bundle-files-and-compaction)):

| Path | Required? | Frontmatter | Role |
| :--- | :--- | :--- | :--- |
| `index.md` | **Required** at root (optional in subfolders) | Root only (`oqf_version: "0.1"`) | Marks `<bundle_root>`, declares optional capability descriptions, and provides a progressive-disclosure map. |
| `<lane>/<item>.md` | 0 or more | Required (`status`) | One discrete work item at `<bundle_root>` or inside any producer-chosen folder (`work/`, `research/`, `human/`, …). |
| `handoff.md` | Optional | Optional (`updated_at`, `updated_by`, `focus`) | Bounded snapshot **overwritten in place** (≤150 lines / 8 KiB) to orient the next session in seconds. |
| `triage.md` | Optional | Forbidden | Zero-ceremony `- [ ]` rapid-capture bullet inbox (≤50 open bullets / 8 KiB) for mid-task tangent offloading. |
| `log.md` | Optional | Forbidden | Reverse-chronological completion history grouped under `## YYYY-MM-DD` headings (newest first). |
| `archive/` | Optional | Item frontmatter | Storage tree for compacted terminal (`done` / `dropped`) items; skipped during active scans. |

### Stored facts vs. computed properties

Producers never store brittle boolean flags such as `is_claimed: true` or `is_runnable: true` that drift out of date when a session crashes or a prerequisite finishes. Instead, items store objective facts (`status`, `claim.expires_at`, `blocked_by`, `not_before`, `due`, `mode`, `capabilities`, `done_when`, `resolved`, `verified`), and consumers compute operational verdicts deterministically against evaluation instant `now` ([SPEC.md §5](SPEC.md#5-lifecycle-leases-dependencies-and-routing), [§6.4](SPEC.md#64-verification-and-computed-verification_tier-verified)):

- **`lease_state`** — Evaluates to `none` (terminal item), `unclaimed`, `active` (`now < claim.expires_at`), `expired` (`now >= claim.expires_at`, safely reclaimable after a crash), or `malformed` (fails closed so workers never collide on corrupt lease data).
- **`runnable`** — `true` when an active `open` item has an `unclaimed` or `expired` lease (or is held by the caller), all 1-hop `blocked_by` items are `done` (across active folders or `archive/`), `not_before` is not in the future, `"human"` is not in `capabilities`, and `capabilities` is a subset of the worker's capabilities.
- **`human_actionable`** — `true` for active, unblocked, undeferred, unclaimed/expired items with `status: needs-human` (or `status: open` requiring capability `"human"`).
- **`burn_eligible`** — `true` when `runnable` holds, `mode` is `"autonomous"`, and `done_when` lists at least one non-empty completion criterion.
- **`verification_tier`** — Computed strictly from `verified` events whose timestamp `at >= resolved.at`: `unverified`, `machine-verified` (`process:*`, `team:*`, `<producer>/<version>`), or `human-verified` (exclusively granted by `human:<id>` actors).

### Compaction

To keep active queues fast indefinitely, completed (`done`) and cancelled (`dropped`) items are periodically compacted out of active folders ([SPEC.md §9.5](SPEC.md#95-compaction-and-bloat-thresholds)) via either:

1. **Archive Move** — Move closed item files into `queue/archive/YYYY-MM/` (and optionally log a one-line summary in `queue/log.md`). Active scanners skip `archive/`, while ID uniqueness and `blocked_by` dependency checks still resolve archived `done` items lazily on demand.
2. **Log-and-Evict** — Prepend a dated outcome bullet with landed `outputs` paths under `## YYYY-MM-DD` in `queue/log.md`, prune the closed ID from active `blocked_by` lists, and delete the file (relying on git history for full prose).

Validators emit hygiene warnings whenever `handoff.md` exceeds 150 lines or 8 KiB, `triage.md` exceeds 50 open bullets or 8 KiB, or more than 20 terminal items sit uncompacted outside `archive/`.

## Operating Profiles: Which Tier Should I Use?

All three operating tiers target **the exact same OQF v0.1 specification ([SPEC.md](SPEC.md))** and pass `validate.py --strict` without format forks. Select **one** profile per machine or agent client so smaller context windows never pay the token tax of multi-agent or CLI rules they do not use:

| Tier & Profile | Best Fit | Setup | Prompt Budget | Capabilities |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1: [`OQF-Lite`](profiles/OQF-LITE.md)** | Small local models (~3B–8B) or solo backlogs (1 worker at a time, `<20` active items) | Zero-install: paste [`profiles/OQF-LITE.md`](profiles/OQF-LITE.md) into `AGENTS.md` or your system prompt | ~50 lines (~600 tokens) | 4 flat keys (`status`, `priority`, `start_from`, `deliver_to`), descriptive stem IDs, progressive `- [x]` check-off, `triage.md` 2-path unknowns stop rule, self-cleaning archive-on-close (`mv` to `queue/archive/`) |
| **Tier 2: [`OQF-Toolless`](profiles/OQF-TOOLLESS.md)** | Capable local (~14B–32B) or frontier models on locked-down / zero-install systems | Zero-install: paste [`profiles/OQF-TOOLLESS.md`](profiles/OQF-TOOLLESS.md) into `AGENTS.md` or your system prompt | ~130 lines (~1.5k tokens) | Full single-repo OQF v0.1 with zero custom scripts: `handoff.md` progressive disclosure, all 6 statuses, `blocked_by`, optional `claim:` leases (`date -u`), `triage.md` unknowns workflow, archive-on-close, 6-point manual self-check |
| **Tier 3: `OQF-Plugin` ([`oqf-work`](skills/oqf-work/SKILL.md) + [`oqf-manage`](skills/oqf-manage/SKILL.md))** | Multi-agent teams, large queues, cross-repository `--burn` sweeps, and CI conformance gates | Install plugin or copy [`skills/`](skills/) (Python 3.9+ stdlib) | On-demand Agent Skills + zero-LLM CLIs | Sub-second multi-repo `scan.py` (`--burn`, `--can`, `--human`, `--stale-claims`), collision-free `q-<hex>` IDs, batch compaction, and `validate.py --strict` conformance & `fix:` diagnostics |

- **Seamless upgrades and mixed-tier safety:** Because Tiers 1 and 2 produce standard OQF v0.1 bundles, repositories can adopt `OQF-Lite` in seconds and upgrade to `OQF-Toolless` or `OQF-Plugin` later with zero file migration. When pairing a local Tier 1 worker with a Tier 3 multi-agent coordinator, isolate Lite tasks in a dedicated lane folder (such as `queue/local/`)—`OQF-Lite` workers automatically skip any item carrying `claim:` or `blocked_by:`.
- **Cutoff resilience without mandatory version-control steps:** All three tiers check off completed `- [x]` milestones in place during execution and offload non-blocking mysteries to `queue/triage.md` in one line, preserving on-disk resume state across sudden usage cutoffs even in non-git workspaces.

## Samples & Companion Use Cases

- **[`samples/minimal-repo/`](samples/minimal-repo/)** — A small standalone software repository showing low-ceremony OQF adoption with flat items and zero optional machinery.
- **[`samples/multi-agent-repo/`](samples/multi-agent-repo/)** — A full multi-lane repository demonstrating `work/`, `research/`, and `human/` lanes, active and expired leases, `blocked_by` chains spanning `archive/`, `handoff.md`, `triage.md`, and `log.md`.
- **[`usecases/okf/`](usecases/okf/)** — An **optional, layered companion guide** ([`usecases/okf/README.md`](usecases/okf/README.md)) showing how to pair an OQF operational queue (`queue/`) with an Open Knowledge Format v0.3 knowledge base (`kb/`). OQF core has **zero dependency** on OKF: repositories without a knowledge base ignore `usecases/okf/` completely.

## Agent Skills & Reference Scripts

The [`skills/`](skills/) directory provides two portable [Agent Skills](https://agentskills.io) paired with fast, zero-LLM Python CLI scripts that run on the **Python 3.9+ standard library out of the box** (using `PyYAML` automatically when installed, with a built-in pure-stdlib YAML 1.2 fallback when absent):

- **[`skills/oqf-manage`](skills/oqf-manage/SKILL.md)** — Bootstraps, grooms, promotes triage notes, compacts closed items, and validates OQF v0.1 bundles using [`scripts/validate.py`](skills/oqf-manage/scripts/validate.py):
  ```text
  validate.py [BUNDLE_ROOT] [--strict] [--json] [--now DATETIME]
  ```
- **[`skills/oqf-work`](skills/oqf-work/SKILL.md)** — Discovers runnable tasks, claims and renews time-bounded leases, executes autonomous backlog-burn waves, surfaces human gates, and writes clean session handoffs using [`scripts/scan.py`](skills/oqf-work/scripts/scan.py):
  ```text
  scan.py [PATHS ...] [--burn] [--runnable] [--human] [--stale-claims]
          [--can CAP] [--status STATUS] [--priority PRIORITY]
          [--max-effort EFFORT] [--tag TAG] [--include-archive]
          [--limit N] [--summary] [--json] [--now DATETIME]
  ```

### CLI examples

```bash
# Validate a repository's queue bundle (fail on both conformance errors and hygiene warnings)
python3 skills/oqf-manage/scripts/validate.py queue --strict

# List runnable items in the current repository matching a worker's capabilities
python3 skills/oqf-work/scripts/scan.py queue --runnable --can local-code --can review

# Surface single-step human decisions and crashed/expired agent leases
python3 skills/oqf-work/scripts/scan.py queue --human
python3 skills/oqf-work/scripts/scan.py queue --stale-claims

# Cross-repository credit-burn sweep across all git repos under ~/git:
# return top 5 unblocked, autonomous s/m items matching local-code, ranked by priority/due/effort
python3 skills/oqf-work/scripts/scan.py ~/git --burn --can local-code --max-effort m --limit 5
```

### Plugin installation

| Tool | Install |
| :--- | :--- |
| Claude Code | `/plugin marketplace add ungridded/open-queue-format`, then `/plugin install oqf@open-queue-format` |
| Codex CLI | `codex plugin marketplace add ungridded/open-queue-format`, then `codex plugin add oqf@open-queue-format` |
| Antigravity CLI | `agy plugin install https://github.com/ungridded/open-queue-format` |

For environments without plugin commands, copy [`skills/oqf-manage`](skills/oqf-manage/) and [`skills/oqf-work`](skills/oqf-work/) directly into your agent client's local skills directory (for example `~/.agents/skills/`).

## Tests

Run the automated test suite covering specification conformance, tolerance rules, lease/dependency evaluation, multi-repository scanning, samples, and skill scripts:

```bash
python3 -m unittest discover -s tests -v
```

Or with `pytest`:

```bash
pytest
```

## License

Everything in this repository—specification, reference scripts, Agent Skills, samples, and companion guides—is released under the **MIT License** (`MIT`). See [LICENSE](LICENSE).
