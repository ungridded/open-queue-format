---
name: oqf-work
description: Orient a fresh session, inspect human gates, claim and execute work items, or run opportunistic single- and multi-repository credit-burn sweeps against Open Queue Format (OQF) v0.1 queues. Use this skill when the user asks what is next in a queue, starts a session from handoff.md and scripts/scan.py --summary, checks human-actionable decisions (--human), claims or recovers file leases (claim.expires_at), executes a queued item against start_from, deliver_to, and done_when, or burns down autonomous backlog items across one or many repositories (--burn --can ...). Use this skill, not oqf-manage, to orient, claim, execute, or run credit-burn waves.
license: MIT
metadata:
  version: "0.1.0"
---

# Work from an OQF queue

If the user wants to initialize or adopt a `queue/` bundle, offload new tasks or tangents,
groom `triage.md`, compact finished items, or validate bundle conformance, stop and use
the `oqf-manage` skill instead.

This skill orients sessions and executes items from Open Queue Format (OQF) v0.1 bundles
(`SPEC.md`). OQF separates **stored objective facts** (`status`, `claim.expires_at`,
`blocked_by`, `not_before`, `due`, `mode`, `capabilities`, `done_when`) from **computed
operational verdicts** evaluated deterministically at instant `now`:

- **`lease_state`:** `none` (`done`/`dropped`), `unclaimed` (blank `claim`), `malformed`
  (missing `by` or invalid `expires_at` — **fail-closed**), `active` (`now < expires_at`),
  or `expired` (`now >= expires_at`).
- **`runnable`:** active item outside `archive/`, `status == "open"`, `lease_state` in
  `{unclaimed, expired}` (or `active` for caller `claim.by`), 1-hop `blocked_by` items all
  exist (active or `archive/`) with `status == "done"` and no cycle, `not_before` absent
  or `now >= not_before`, `"human"` not in `capabilities`, and
  `set(capabilities) ⊆ C_worker`.
- **`human_actionable`:** active item outside `archive/`, (`status == "needs-human"` or
  `status == "open"` with `"human"` in `capabilities`), unclaimed/expired, blockers
  `done`, and not deferred.
- **`burn_eligible`:** `runnable == true`, `mode == "autonomous"`, and at least one
  non-whitespace `done_when` criterion.
- **Default ranking:** `priority` (`p0..p4`, default `p2`) → `due` (earliest valid
  deadline first) → `effort` (`xs..xl`, default `m`, smaller wins first) → `created.at` →
  relative path → bundle root → `id`.

## Rules

1. **Practice strict progressive disclosure.** Never load all item files or `archive/` into context. Run `scripts/scan.py` and read `handoff.md` first; read the full Markdown body **only** of the item you are actively executing.
2. **Respect leases and fail-closed gates.** Never claim or execute an item whose `lease_state` is `active` (held by another actor) or `malformed`, whose `blockers_satisfied` is `false`, whose `deferred` is `true`, or whose `status` is not `open`.
3. **Never write `status: claimed`.** Claiming leaves `status: open` and writes `claim: { by, at, expires_at }` using quoted RFC 3339 UTC `date-time` strings. Delete `claim` in the same edit whenever closing, parking, or yielding an item.
4. **Enforce Deliverable Gravity (`deliver_to`).** Write durable code, configs, ADRs, and research directly to workspace paths in `deliver_to` (never outside canonical `<workspace_root>`), never trapping deliverables solely inside the item body.
5. **Separate `resolved` from `verified` and keep actors honest.** Use `<tool>/<version>` for your agent actor and `process:<runner>` only for automated checks you actually ran. Never write `human:<id>` unless a person explicitly confirmed the result and stated their ID (`human:` alone grants `human-verified`). Preserve YAML field order and unknown/`x-*` keys.
6. **Never run interactive or underspecified items unattended.** In credit-burn waves, execute only `burn_eligible` items, and never guess past an unapproved policy decision.

## Playbooks

### Playbook A: Fast Session Orientation & Human Gates

1. Run a fast frontmatter summary from this skill's directory (zero full-body reads):

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --summary
   ```

2. Read `<bundle_root>/handoff.md` (when present) for branch/test state, recent landings,
   active leases, and `focus` IDs.
3. Check human-actionable items waiting on decisions, approvals, or credentials:

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --human
   ```

   When surfacing human gates, open only those items and present each `## Human Gate`
   concisely.
4. List ranked `runnable` tasks for the current session (or pass `--stale-claims` to inspect expired leases):

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --runnable [--can <cap>] [--max-effort xs|s|m|l|xl] [--limit N]
   ```

   *(Fallback without Python/PyYAML: read `<bundle_root>/index.md` and `handoff.md`, then
   read only the `--- ... ---` frontmatter of active items outside `archive/`, lazily
   checking `archive/` frontmatter only for unresolved `blocked_by` IDs.)*
5. Read the full Markdown body **only** of the single item selected to execute next.

### Playbook B: Claim → Execute → Land `deliver_to` → Verify `done_when` → Close or Park

1. **Acquire or recover lease:** Re-check frontmatter to confirm `status: open`,
   `lease_state` in `{unclaimed, expired}`, `blockers_satisfied: true`, and
   `deferred: false`.
   - *Crash recovery (`lease_state == "expired"`):* Inspect `git status`, `git diff`,
     existing `deliver_to` targets, and `## Notes` breadcrumbs before overwriting `claim`
     so partial work is resumed cleanly rather than repeated or clobbered.
   - Write `claim` while keeping `status: open` (30–120 minute window; commit/push first
     when coordinating across git clones; renew `expires_at` before expiry on long work):

     ```yaml
     claim:
       by: "agent/coder-v1"
       at: "2026-10-15T14:30:00Z"
       expires_at: "2026-10-15T15:30:00Z"
     ```

2. **Inspect `start_from`:** Read `start_from` targets (bare paths resolve as literal
   POSIX paths from `<workspace_root>`; `./` and `../` resolve from the item's parent
   directory; reject any path or symlink escaping `<workspace_root>`) plus the item body.
3. **Execute & land `deliver_to`:** Implement changes directly in the declared
   `deliver_to` workspace files. Offload out-of-scope tangents as a 1-line `- [ ]` bullet
   in `<bundle_root>/triage.md` instead of expanding scope.
4. **Verify `done_when`:** Run every test, linter, or check required by `done_when` and
   verify all local `deliver_to` files exist on disk.
5. **Close or park cleanly (single diff-preserving edit):**
   - *Completed:* Set `status: done`, **delete `claim`**, and record resolution plus
     machine verification (only for checks actually executed, with
     `verified[].at >= resolved.at`):

     ```yaml
     status: done
     resolved:
       by: "agent/coder-v1"
       at: "2026-10-15T14:52:00Z"
       summary: Enforced replay window in verify_signature() with boundary unit tests.
     outputs: [src/webhook.py, tests/test_webhook.py]
     verified:
       - { by: "process:pytest", at: "2026-10-15T14:52:10Z", note: "12 passed in 0.18s" }
     ```

   - *Blocked on human judgment/credentials mid-task:* Leave workspace clean, **delete
     `claim`**, set `status: needs-human`, and add a single-step `## Human Gate` listing
     concrete options and unblock steps.
   - *Blocked on external non-item obstacle:* **Delete `claim`**, set `status: blocked`,
     and set `blocked_reason`.

### Playbook C: Autonomous Multi-Repo Credit-Burn Loop

1. Scan one bundle or a parent folder of repositories for ranked `burn_eligible` tasks
   matching only capabilities available in this session:

   ```bash
   python3 scripts/scan.py <PATHS ...> --burn --can <cap> [--max-effort xs|s|m|l|xl] [--limit N] [--json]
   ```

2. Process candidates **atomically one item at a time**:
   - Re-read the item's frontmatter immediately before claiming to confirm no concurrent
     worker claimed or closed it since the scan.
   - Execute **Playbook B** end-to-end (claim → inspect `start_from` → land `deliver_to`
     → verify every `done_when` check → close `status: done` and delete `claim`).
   - Never run interactive or underspecified items unattended; if an unexpected policy
     decision surfaces, park on `status: needs-human` with `## Human Gate` and continue to
     the next `burn_eligible` item.
3. Stop when `--limit N` items finish, no `burn_eligible` items remain, or session
   quota/time runs low (deleting any unfinished `claim` and recording brief `## Notes`
   checkpoints). Report a compact per-repo summary: completed item IDs, landed
   `deliver_to`/`outputs` paths, verification checks run, and any newly parked
   `needs-human` gates.
