# Pairing Open Queue Format (OQF) with Open Knowledge Format (OKF)

> **Layered, optional companion guide.**
> [Open Queue Format (OQF) v0.1](../../SPEC.md) requires **zero** OKF knowledge bundle, and [Open Knowledge Format (OKF) v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) requires **zero** OQF work queue. Any repository using `queue/` alone is 100% conformant OQF; any repository using `kb/` alone is 100% conformant OKF.

When a repository adopts **both** standards side by side, each format solves the half of agent collaboration that the other intentionally excludes as a non-goal:

- **OQF (`queue/`)** coordinates *transient operational work*: what needs to happen next, who holds an active lease, what blocks execution, which capabilities a task requires, and where deliverables must land.
- **OKF (`kb/` + immutable raw material in `sources/`)** curates *durable verified knowledge*: long-lived domain concepts, architectural decisions, schemas, source citations, trust tiers, and review freshness (`stale_after`).

This guide defines the boundary between the two bundles, shows how OQF's deliverable gravity lands research directly into verified OKF concepts, shows how OKF's staleness and trust signals feed deterministic OQF credit-burn backlogs via `x-okf-*` extensions, and provides a complete worked example you can copy.

---

## 1. Boundary of Responsibility

Keeping operational queues and durable knowledge in separate bundles prevents two common failure modes: **split-brain documentation** (where crucial findings stay buried in closed queue files) and **knowledge pollution** (where transient checklists and lease edits churn verified concept files).

| Dimension | Operational Work (`queue/` — OQF v0.1) | Durable Knowledge (`kb/` + `sources/` — OKF v0.3) |
| :--- | :--- | :--- |
| **Core question answered** | *"What work is runnable right now, who is doing it, and when is it done?"* | *"What is true about this system or domain, where did that fact come from, and how far can I trust it?"* |
| **Primary unit** | Item `.md` (`status` required) + `index.md`, `handoff.md`, `triage.md`, `log.md` | Concept `.md` (`type` required) + `index.md`, `log.md`, and raw evidence in `sources/` |
| **Lifespan** | **Transient.** Created, claimed, resolved, and compacted into `archive/` or `log.md`. | **Long-lived.** Maintained continuously; retired in place via `status: deprecated` and `superseded_by`. |
| **Time & freshness signals** | Execution windows: `claim.expires_at`, `not_before`, `due`, `resolved.at` | Content freshness: `generated.at`, `verified[].at`, `stale_after`, `sources[].last_modified` |
| **Verification meaning** | *Task execution check* (`unverified`, `machine-verified`, `human-verified` relative to `resolved.at`) | *Definition trust tier* (`unverified`, `machine-confirmed`, `human-reviewed` relative to `generated.at`) + `[^id]` per-claim footnotes |
| **Concurrency model** | Time-bounded file leases (`claim`) + one-file-per-item isolation | Provenance-tracked updates (`generated`) + independent verification sign-off (`verified`) |

### Two invariants

1. **Never store durable truth only in `queue/`.** Queue items are temporary execution envelopes. Once an item reaches `status: done` and compacts into `queue/archive/` or `queue/log.md`, consumers stop scanning it. Every lasting architecture decision, benchmark synthesis, runbook, or domain rule discovered during a task belongs in `kb/` (citing immutable raw material in `sources/`), not solely inside a queue item's prose body.
2. **Never pollute `kb/` with transient TODOs, active leases, or session handoffs.** In OKF v0.3, a concept's trust tier drops back to `unverified` whenever `generated.at` advances past its latest `verified[].at` timestamp. Tracking open action items, temporary blockers, or worker claims inside `kb/` concepts churns `kb/` files unnecessarily, invalidates human reviews, and surfaces unfinished tasks as domain facts. Put pending follow-ups in `queue/triage.md` or standalone `queue/` items instead.

---

## 2. Pattern A — Deliverable Gravity into `kb/`

Research and architecture tasks fail most often at handoff: an agent investigates a question, writes five paragraphs into a queue item, marks it done, and leaves the repository's actual knowledge base untouched.

OQF's **Deliverable Gravity** ([SPEC.md §6.1](../../SPEC.md#61-context-and-deliverable-gravity-start_from-and-deliver_to)) closes this gap structurally. When queuing a research, discovery, or documentation item in a repository that also has an OKF `kb/` bundle:

1. **Point `start_from` at existing `kb/` entry points** (such as `kb/index.md` or related concepts) so a fresh session checks verified prior knowledge before researching from scratch.
2. **Target `deliver_to` directly at the OKF concept path(s)** relative to `<workspace_root>` (for example `kb/architecture/rate-limiting.md`). OQF resolves bare frontmatter paths from `<workspace_root>`, so `deliver_to` stays valid even after the closed queue item moves to `queue/archive/YYYY-MM/`.
3. **Require strict OKF validation and provenance in `done_when`:**
   - Raw evidence (benchmarks, upstream specs, transcripts) saved under `sources/YYYY-MM-DD-<topic>/`.
   - Distilled concept written at `kb/<topic>/<concept>.md` with `sources` entries linked to claims via `[^id]` footnotes, plus updated `kb/<topic>/index.md` and `kb/log.md`.
   - `validate.py kb --strict` (from the `okf-generate` skill) passes with zero errors and zero warnings.

```yaml
start_from:
  - kb/index.md
  - src/gateway/middleware.py
deliver_to:
  - kb/architecture/rate-limiting.md
done_when:
  - "Raw benchmark notes archived under sources/2026-10-15-rate-limiters/"
  - "kb/architecture/rate-limiting.md documents token-bucket vs. sliding-window trade-offs with [^id] source footnotes"
  - "kb/architecture/index.md and kb/log.md updated, and okf-generate validate.py kb --strict exits 0"
```

### Why this enforces itself

- **OQF validator check:** On an active `status: done` item, `oqf-manage/scripts/validate.py queue --strict` emits a warning if any local path listed in `deliver_to` or `outputs` is missing on disk. An agent cannot mark the research item `done` while leaving the answer trapped in the queue item body.
- **OKF validator check:** Running `okf-generate/scripts/validate.py kb --strict` verifies OKF v0.3 frontmatter, `sources` structure, `[^id]` footnote bindings, frontmatter-free subfolder `index.md` maps, and `kb/log.md` date headings.
- **Honest trust separation:** When an autonomous agent authors `kb/architecture/rate-limiting.md`, it sets `generated: { by: agent/researcher-v1, at: ... }` and records **no** `human:<id>` verification on the OKF concept (preserving OKF's `unverified` trust tier until a human actually reviews the concept), while recording `{ by: "process:okf-validate", at: ... }` in the OQF item's `verified` list (`machine-verified` task completion). If human review of the new concept is critical, the agent can queue a lightweight `status: needs-human` item pointing `start_from` at `kb/architecture/rate-limiting.md`.

---

## 3. Pattern B — Turning OKF Staleness & Verification Signals into OQF Credit-Burn Items

OKF v0.3 stores two objective maintenance signals in concept frontmatter:

- **Freshness (`stale_after`):** A concept becomes stale as soon as `now >= stale_after` (meaning *"re-check against upstream sources"*, not *"false"*).
- **Trust tier (`generated` vs. `verified`):** A current (`stable` or `draft`) concept with no `verified` event at or after `generated.at` computes `trust: "unverified"` (with `verified_before_change: true` when an older review was invalidated by a subsequent edit).

The zero-LLM scanner shipped with `okf-consume` surfaces both signals across `kb/` in milliseconds without opening full concept bodies:

```bash
# Find stale concepts whose stale_after instant has passed
python3 ~/.agents/skills/okf-consume/scripts/scan.py kb --current --stale --json

# Find current concepts lacking a current verification event
python3 ~/.agents/skills/okf-consume/scripts/scan.py kb --current --unverified --json
```

Instead of leaving stale or unverified concepts waiting until someone notices during a live question, an agent hygiene pass—or a small cron/CI script—can convert those deterministic JSON records into OQF backlog items using collision-free `x-okf-*` extension keys ([OQF SPEC.md §4.1](../../SPEC.md#41-frontmatter)).

### Extension field summary (`x-okf-*`)

| Key | Where | Type | Meaning |
| :--- | :--- | :--- | :--- |
| `x-okf-concept` | OQF item frontmatter | String | Target OKF concept ID relative to the OKF bundle root (without `.md`, matching `okf-consume` `scan.py`'s `id`, e.g. `"architecture/rate-limiting"`). |
| `x-okf-signal` | OQF item frontmatter | String | OKF condition that triggered the item: `"stale"`, `"unverified"`, or `"verified-before-change"`. |
| `x-okf-bundle` | OQF item frontmatter | String *(optional)* | Workspace-relative path to the OKF bundle root when a workspace hosts multiple bundles (defaults to `"kb"`). |

All three keys use OQF's reserved `x-*` namespace. Generic OQF scanners and validators preserve them untouched without special plugins.

### Routing by signal and deduplicating

1. **`x-okf-signal: "stale"` → Autonomous credit-burn item (`mode: autonomous`, `status: open`).** Re-fetching upstream docs or re-running benchmarks against a stale concept, archiving dated raw notes in `sources/`, updating `kb/<concept>.md` (`generated` and a new `stale_after` when known), and running `validate.py kb --strict` is self-contained work ideal for spare-quota burn sweeps (`oqf-work/scripts/scan.py --burn`).
2. **`x-okf-signal: "unverified"` or `"verified-before-change"` → Either autonomous machine fact-check or human review gate.**
   - Use `status: open`, `mode: autonomous` when asking an independent fact-checking agent or deterministic verifier script (`process:*`) to audit claims against `sources` and record `machine-confirmed` verification (or flag discrepancies).
   - Use `status: needs-human` when requesting `human:<id>` sign-off to promote an important policy or architecture concept to `human-reviewed`.
3. **Idempotent deduplication.** Before creating an item for `(x-okf-bundle, x-okf-concept, x-okf-signal)`, inspect active (non-terminal) items in `queue/`. If an active item already carries the same `(x-okf-concept, x-okf-signal)` pair, skip creation so repeated scans never flood the backlog.

### Example: generated credit-burn item for a stale OKF concept

`queue/research/q-91e4-refresh-tls-cipher-policy.md`:

```markdown
---
id: q-91e4
title: Refresh stale OKF concept security/tls-cipher-policy
description: Re-verify upstream RFC and runtime defaults for security/tls-cipher-policy after stale_after elapsed.
status: open
priority: p3
effort: s
mode: autonomous
capabilities: [external-research]
tags: [kb-hygiene, security]
start_from:
  - kb/security/tls-cipher-policy.md
deliver_to:
  - kb/security/tls-cipher-policy.md
done_when:
  - "Upstream references in kb/security/tls-cipher-policy.md re-checked and raw notes saved under sources/"
  - "Concept updated (or confirmed unchanged with refreshed stale_after) and okf-generate validate.py kb --strict exits 0"
x-okf-bundle: kb
x-okf-concept: security/tls-cipher-policy
x-okf-signal: stale
---

## Steps

1. Read `kb/security/tls-cipher-policy.md` and inspect each entry in its `sources` list.
2. Archive fresh upstream findings in `sources/YYYY-MM-DD-tls-cipher-refresh/`.
3. Update `kb/security/tls-cipher-policy.md` (`generated`, `sources[].last_modified`, and `stale_after`), prepend an entry to `kb/log.md`, and run strict OKF validation.
```

---

## 4. Agent Workflow & End-to-End Worked Example

### End-to-end agent lifecycle

When an agent works a knowledge-producing item in a dual OQF + OKF repository, it follows four deterministic steps:

1. **Discover & claim (`queue/`):** Run `oqf-work/scripts/scan.py queue --burn --can external-research`, select the top-ranked item, and write a time-bounded `claim` (`by`, `at`, `expires_at`) to the item file.
2. **Orient & capture raw evidence (`kb/` → `sources/`):** Read the item's `start_from` paths (checking `kb/index.md` for existing conventions and concepts), perform the research or benchmark analysis, and save immutable raw findings under `sources/YYYY-MM-DD-<topic>/`.
3. **Distill & validate knowledge (`kb/`):** Write or update the target concept at `deliver_to` (`kb/<topic>/<concept>.md`) with honest `generated` metadata, `sources` entries, and `[^id]` footnotes; update `kb/<topic>/index.md`, `kb/index.md` (if adding a new folder), and `kb/log.md`; then run `okf-generate/scripts/validate.py kb --strict`.
4. **Resolve, compact, & validate queue (`queue/`):** Transition the item to `status: done`, remove `claim`, populate `resolved`, `outputs`, and `verified` (recording the passing `process:okf-validate` check), compact closed items to `queue/archive/YYYY-MM/` + `queue/log.md` while pruning their old active-lane links from `queue/index.md` during maintenance, and run `oqf-manage/scripts/validate.py queue --strict`.

### Complete worked example

The self-contained project layout below (`gateway-service/`) shows both bundles together before and after an autonomous research worker executes `q-7c3a`:

```text
gateway-service/                                    # Workspace root (.git present)
  .git/
  src/
    gateway/
      middleware.py
  sources/                                          # Immutable raw evidence for kb/
    2026-10-15-rate-limiters/
      benchmarks.md
  kb/                                               # OKF v0.3 bundle root
    index.md
    log.md
    architecture/
      index.md
      rate-limiting.md                              # Durable deliverable produced by q-7c3a
  queue/                                            # OQF v0.1 bundle root
    index.md
    log.md
    research/
      q-7c3a-evaluate-rate-limiters.md              # Active while open/claimed -> moved to archive/ on compaction
    archive/
      2026-10/
        q-7c3a-evaluate-rate-limiters.md            # Compacted closed item after completion
```

#### 1. `queue/index.md` — OQF bundle root

```markdown
---
oqf_version: "0.1"
title: Gateway Service Work Queue
description: Engineering tasks, architecture evaluations, and knowledge-refresh backlogs for gateway-service.
license: MIT
capabilities:
  local-code: Local workspace read/write access and unit-test execution
  external-research: External standards, documentation, and benchmark lookup
---

# Gateway Service Work Queue

Completed history is recorded in [log.md](log.md).

## Research

* [q-7c3a: Evaluate distributed rate-limiting algorithms](research/q-7c3a-evaluate-rate-limiters.md) - Compare token-bucket Lua scripts vs. sliding-window counters for gateway middleware.
```

#### 2. `queue/research/q-7c3a-evaluate-rate-limiters.md` — Open OQF item (before execution)

```markdown
---
id: q-7c3a
title: Evaluate distributed rate-limiting algorithms for gateway middleware
description: Compare Redis token-bucket vs. sliding-window counters and land decision in kb/architecture/rate-limiting.md.
status: open
priority: p1
effort: m
mode: autonomous
capabilities: [external-research]
tags: [architecture, rate-limiting]
created: { by: "human:maintainer", at: "2026-10-15T10:00:00Z" }
start_from:
  - kb/index.md
  - src/gateway/middleware.py
deliver_to:
  - kb/architecture/rate-limiting.md
done_when:
  - "Raw latency and memory notes saved under sources/2026-10-15-rate-limiters/benchmarks.md"
  - "kb/architecture/rate-limiting.md compares atomic token-bucket and sliding-window approaches with [^id] footnotes"
  - "kb/architecture/index.md and kb/log.md updated, and okf-generate validate.py kb --strict exits 0"
---

## Context

`src/gateway/middleware.py` currently uses per-process in-memory counters, allowing burst amplification across 12 replicas. Evaluate distributed options before implementing shared enforcement.

## Steps

1. Compare Redis atomic token-bucket scripts and sliding-window counter trade-offs (round trips, memory per key, boundary burst behavior).
2. Archive raw findings in `sources/2026-10-15-rate-limiters/benchmarks.md`.
3. Write `kb/architecture/rate-limiting.md` and validate `kb/` with `--strict`.
```

#### 3. Landed OKF v0.3 deliverables in `kb/`

`kb/index.md`:

```markdown
---
okf_version: "0.3"
title: Gateway Service Knowledge Base
description: Verified architecture decisions, protocol constraints, and operational runbooks for gateway-service.
license: MIT
---

# Gateway Service Knowledge Base

Changes are recorded in [log.md](log.md).

## Sections

* [Architecture](architecture/index.md) - Distributed systems trade-offs and design decisions.
```

`kb/architecture/index.md` (frontmatter-free per OKF v0.3):

```markdown
# Architecture

* [Distributed Rate Limiting](rate-limiting.md) - Token-bucket Redis Lua enforcement and per-tenant key sizing for gateway middleware.
```

`kb/architecture/rate-limiting.md` — Durable OKF v0.3 concept produced at `deliver_to`:

```markdown
---
type: Architecture Decision
title: Distributed Rate Limiting
description: Token-bucket Redis Lua enforcement and per-tenant key sizing for gateway middleware.
tags: [architecture, rate-limiting, redis]
status: stable
stale_after: "2027-04-15T00:00:00Z"
generated:
  by: agent/researcher-v1
  at: "2026-10-15T16:12:00Z"
sources:
  - id: limiter-bench
    resource: ../../sources/2026-10-15-rate-limiters/benchmarks.md
    title: "Gateway rate-limiter Redis round-trip and key-footprint benchmarks"
    last_modified: "2026-10-15T15:55:00Z"
  - id: rfc6585
    resource: https://datatracker.ietf.org/doc/html/rfc6585#section-4
    title: "RFC 6585 §4: 429 Too Many Requests"
---

# Distributed Rate Limiting

Gateway replicas enforce tenant quotas through a single-round-trip atomic token-bucket `EVALSHA` script in Redis rather than two-bucket sliding-window approximations.[^limiter-bench] Rejected requests return HTTP `429 Too Many Requests` with a `Retry-After` delta-seconds header.[^rfc6585]

## Trade-off Summary

| Algorithm | Redis ops / request | State per active tenant | Boundary burst error |
| :--- | :--- | :--- | :--- |
| **Atomic token bucket (chosen)** | 1 (`EVALSHA`) | 1 hash key (~96 B with `PX` TTL) | Exact burst cap `B` and refill rate `r`[^limiter-bench] |
| **Fixed-window counter** | 2 (`INCR` + `PEXPIRE`) | 1 integer key (~64 B) | Up to `2x` allowed burst across window boundaries[^limiter-bench] |
| **Sorted-set sliding log** | 3 (`ZREMRANGEBYSCORE`, `ZADD`, `ZCARD`) | `O(B)` members per tenant | Exact, but memory scales linearly with burst limit[^limiter-bench] |

## Failure Mode

If Redis latency exceeds `15 ms` or connections fail, `src/gateway/middleware.py` falls back to local per-replica token buckets sized at `ceil(B / replica_count)` so an upstream cache blip never causes a full gateway outage.[^limiter-bench]

[^limiter-bench]: Raw benchmark measurements and Lua script trace in `sources/2026-10-15-rate-limiters/benchmarks.md`.
[^rfc6585]: IETF RFC 6585 Section 4 (`429 Too Many Requests` and `Retry-After`).
```

`kb/log.md` (frontmatter-free per OKF v0.3):

```markdown
# Knowledge Base Log

## 2026-10-15

- Added [Distributed Rate Limiting](architecture/rate-limiting.md) comparing atomic token-bucket, fixed-window, and sliding-log enforcement (`q-7c3a`).
```

#### 4. Item closure and compaction in `queue/`

Once `validate.py kb --strict` succeeds, the worker removes its `claim` and marks `q-7c3a` `done` with `outputs` and `process:okf-validate` verification. During compaction, the closed item moves from `queue/research/` into `queue/archive/2026-10/q-7c3a-evaluate-rate-limiters.md`, its active-lane link in `queue/index.md` is pruned (preventing broken-link warnings when validating `queue/` with `--strict`), and a dated line is prepended to `queue/log.md`.

`queue/archive/2026-10/q-7c3a-evaluate-rate-limiters.md`:

```markdown
---
id: q-7c3a
title: Evaluate distributed rate-limiting algorithms for gateway middleware
description: Compare Redis token-bucket vs. sliding-window counters and land decision in kb/architecture/rate-limiting.md.
status: done
priority: p1
effort: m
mode: autonomous
capabilities: [external-research]
tags: [architecture, rate-limiting]
created: { by: "human:maintainer", at: "2026-10-15T10:00:00Z" }
start_from:
  - kb/index.md
  - src/gateway/middleware.py
deliver_to:
  - kb/architecture/rate-limiting.md
done_when:
  - "Raw latency and memory notes saved under sources/2026-10-15-rate-limiters/benchmarks.md"
  - "kb/architecture/rate-limiting.md compares atomic token-bucket and sliding-window approaches with [^id] footnotes"
  - "kb/architecture/index.md and kb/log.md updated, and okf-generate validate.py kb --strict exits 0"
resolved:
  by: agent/researcher-v1
  at: "2026-10-15T16:15:00Z"
  summary: Selected atomic Redis Lua token bucket with local fallback; documented trade-offs and citations in kb/architecture/rate-limiting.md.
outputs:
  - kb/architecture/rate-limiting.md
  - sources/2026-10-15-rate-limiters/benchmarks.md
verified:
  - { by: "process:okf-validate", at: "2026-10-15T16:15:10Z", note: "validate.py kb --strict passed (0 errors, 0 warnings)" }
---

## Context

`src/gateway/middleware.py` currently uses per-process in-memory counters, allowing burst amplification across 12 replicas. Evaluate distributed options before implementing shared enforcement.
```

`queue/log.md` (frontmatter-free per OQF v0.1):

```markdown
# Queue Completion Log

## 2026-10-15

- **Done** `q-7c3a`: Evaluated distributed rate limiters and landed OKF concept -> `kb/architecture/rate-limiting.md` (archived to `archive/2026-10/q-7c3a-evaluate-rate-limiters.md`)
```

`queue/index.md` (after pruning the archived `research/q-7c3a-evaluate-rate-limiters.md` link):

```markdown
---
oqf_version: "0.1"
title: Gateway Service Work Queue
description: Engineering tasks, architecture evaluations, and knowledge-refresh backlogs for gateway-service.
license: MIT
capabilities:
  local-code: Local workspace read/write access and unit-test execution
  external-research: External standards, documentation, and benchmark lookup
---

# Gateway Service Work Queue

Completed history is recorded in [log.md](log.md).

## Research

*(No active research items.)*
```

Notice the state of both bundles after closure:

- **`queue/` stays lean:** Active scans skip `queue/archive/2026-10/`, while downstream implementation items declaring `blocked_by: [q-7c3a]` and `start_from: [kb/architecture/rate-limiting.md]` automatically become `runnable: true`.
- **`kb/` holds the durable answer:** Future sessions querying `kb/` discover `architecture/rate-limiting` immediately, see that its trust tier is currently `unverified` (`generated` by `agent/researcher-v1`, fresh until `2027-04-15`), and can either consume its cited benchmarks directly or trigger Pattern B human sign-off to elevate it to `human-reviewed`.
