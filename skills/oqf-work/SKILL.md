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

## Rules

1. **Treat `scripts/scan.py` and `validate.py` as read-only black-box CLIs.** **Never open, read, or edit `scripts/scan.py` (or `validate.py`).** On exit `2`, run `--help` to fix CLI flags or paths; on empty scan output or `validate.py` exit `1`, inspect the queue `.md` files directly.
2. **Practice strict progressive disclosure.** Never load all item files or `archive/` into context. Run `scripts/scan.py` and read `handoff.md` first; read the full Markdown body **only** of the single item you are actively executing.
3. **Query the real UTC clock (`date -u`).** Run `date -u +%Y-%m-%dT%H:%M:%SZ` whenever writing `claim`, `resolved`, or `verified` timestamps. Never invent timestamps or copy example dates from docs or templates.
4. **Respect leases and never write `status: claimed`.** Never claim or execute an item whose `lease_state` is `active` (held by another actor) or `malformed`, whose `blockers_satisfied` is `false`, whose `deferred` is `true`, or whose `status` is not `open`. Claiming keeps `status: open` and adds `claim: { by, at, expires_at }`. Delete `claim:` in the **same** file write whenever closing, parking, or yielding an item.
5. **Enforce Deliverable Gravity (`deliver_to`) and progressive check-off.** Write durable code, configs, ADRs, and research directly to workspace paths in `deliver_to` (never outside canonical `<workspace_root>` or trapped solely inside queue prose). During multi-step execution, mark `- [x]` on body steps / `## Done When` checkboxes and jot a brief 1-line `## Notes` breadcrumb *as each milestone passes* so hard mid-turn usage cutoffs or crashes leave an exact resume point on disk without requiring Git.
6. **Stop rabbit holes with the 2-path `triage.md` unknowns rule.**
   - *Non-blocking unknown / unrelated bug* (not required for `done_when`) → **do NOT investigate**; append `- [ ] **Unknown:** <question> (<file:line>)` to frontmatter-free `<bundle_root>/triage.md` and keep working.
   - *Blocking unknown* (cannot satisfy `done_when` safely) → leave workspace clean, delete `claim:`, set `status: needs-human`, write a concrete 1-step `## Human Gate`, and stop.
7. **Separate `resolved` from `verified`, keep actors honest, and validate post-edit.** Use `<tool>/<version>` for your agent actor and `process:<runner>` only for automated checks you actually ran (`verified[].at >= resolved.at`). Never write `human:<id>` unless a person explicitly confirmed the result and stated their ID (`human:` alone grants `human-verified`). Preserve YAML field order and unknown/`x-*` keys, and validate after claiming, closing, or parking.
8. **Never run interactive or underspecified items unattended.** In `--burn` waves, execute only `burn_eligible` items, and never guess past an unapproved policy decision.

## Playbooks

### Playbook A: Fast Session Orientation & Human Gates

1. Run a fast frontmatter summary from this skill's directory (zero full-body reads; on exit `2`, run `python3 scripts/scan.py --help`; on empty output, inspect `<bundle_root>/index.md` and queue `.md` files directly—never open `scripts/scan.py`):

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --summary
   ```

2. Read `<bundle_root>/handoff.md` (when present) for workspace/test state, recent landings, active leases, and `focus` IDs.
3. Check human-actionable items waiting on decisions, approvals, or credentials, opening only surfaced items to present each `## Human Gate` concisely:

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --human
   ```

4. List ranked `runnable` tasks for the current session (or pass `--stale-claims` to inspect expired leases):

   ```bash
   python3 scripts/scan.py [BUNDLE_OR_PARENT ...] --runnable [--can <cap>] [--max-effort xs|s|m|l|xl] [--limit N]
   ```

   *(Fallback without Python/PyYAML: read `<bundle_root>/index.md` and `handoff.md`, read only `--- ... ---` frontmatter of active items outside `archive/`, lazily check `archive/` frontmatter only for unresolved `blocked_by` IDs, and apply the Reference predicates below.)*
5. Read the full Markdown body **only** of the single item selected to execute next.

### Playbook B: Claim → Execute Progressively → Verify `done_when` → Close or Park

1. **Query real UTC time and acquire (or recover) lease:**
   - Re-check frontmatter to confirm `status: open`, `lease_state` in `{unclaimed, expired}`, `blockers_satisfied: true`, and `deferred: false`.
   - *Cutoff / crash recovery (`lease_state == "expired"`):* Inspect checked `- [x]` steps / `## Done When` checkboxes, `## Notes` breadcrumbs, and existing `deliver_to` targets on disk before overwriting `claim:` so partial work is resumed cleanly rather than repeated or clobbered.
   - Query the system UTC clock (never invent or copy example timestamps):

     ```bash
     date -u +%Y-%m-%dT%H:%M:%SZ
     ```

   - **Claiming (Before → After YAML diff):** Keep `status: open` intact (never `status: claimed`) and add `claim:` with a 30–120 minute lease window (renew `expires_at` before expiry on long work; sync first only when coordinating across separate clones):

     ```yaml
     # BEFORE
     status: open
     priority: p1

     # AFTER (keep `status: open`; use real quoted `Z` timestamps from `date -u`)
     status: open
     priority: p1
     claim:
       by: "agent/worker-v1"
       at: "<UTC_NOW>"              # output of `date -u +%Y-%m-%dT%H:%M:%SZ`
       expires_at: "<UTC_PLUS_60M>" # 30-120 minutes after `at`, ending in `Z`
     ```

2. **Inspect `start_from`:** Read `start_from` targets (bare paths resolve as literal POSIX paths from `<workspace_root>`; `./` and `../` resolve from the item's parent directory; reject any path or symlink escaping `<workspace_root>`) plus the item body.
3. **Execute progressively & handle unknowns without rabbit holes:**
   - Implement durable changes directly in the declared `deliver_to` workspace files.
   - **Progressive check-off:** As each milestone passes during multi-step execution, immediately mark `- [x]` on that body step / `## Done When` checkbox and jot a 1-line breadcrumb under `## Notes` so an abrupt usage cutoff leaves an exact on-disk resume point without requiring Git.
   - **2-path unknowns stop rule (`<bundle_root>/triage.md`, no frontmatter):**
     - *Non-blocking unknown / unrelated bug* (not required for `done_when`) → **do NOT investigate**; append `- [ ] **Unknown:** <question> (<file:line>)` to `<bundle_root>/triage.md` (creating it without `---` frontmatter if absent) and keep working.
     - *Blocking unknown* (cannot satisfy `done_when` safely) → stop immediately, leave workspace clean, and park on `status: needs-human` (step 5).
4. **Verify `done_when`:** Run every test, linter, or check required by `done_when` and verify all local `deliver_to` files exist on disk.
5. **Close or park cleanly (Before → After YAML diffs — delete `claim:` in the same write):**

   ```yaml
   # BEFORE (claimed item in flight)
   status: open
   claim:
     by: "agent/worker-v1"
     at: "<CLAIM_UTC>"
     expires_at: "<EXPIRES_UTC>"

   # AFTER (Option 1 — Completed: delete `claim:`, set `status: done` + `resolved`)
   status: done
   resolved:
     by: "agent/worker-v1"
     at: "<UTC_NOW>"                # fresh `date -u +%Y-%m-%dT%H:%M:%SZ`
     summary: Enforced replay window in verify_signature() with boundary unit tests.
   outputs: [src/webhook.py, tests/test_webhook.py]
   verified:                        # include ONLY automated checks actually executed
     - { by: "process:pytest", at: "<UTC_NOW>", note: "12 passed" }

   # AFTER (Option 2 — Parked on blocking unknown / human gate: delete `claim:`)
   status: needs-human              # + write a concrete 1-step `## Human Gate` in body

   # AFTER (Option 3 — Parked on external non-item obstacle: delete `claim:`)
   status: blocked
   blocked_reason: "Waiting on staging TLS certificate renewal."
   ```

6. **Validate post-edit:** After claiming, closing, or parking an item, run `validate.py <bundle_root>` if `oqf-manage` is installed alongside `oqf-work` (e.g., `python3 ../oqf-manage/scripts/validate.py <bundle_root>`; on exit `1`, fix the flagged queue `.md` file—never open `validate.py`). Otherwise manually verify: canonical `status` (never `claimed`), no leftover `claim:` on closed/parked items, quoted RFC 3339 `Z`/offset timestamps, and all `deliver_to` targets exist on disk before `status: done`.

### Playbook C: Autonomous Multi-Repo Credit-Burn Loop

1. Scan one bundle or a parent folder of repositories for ranked `burn_eligible` tasks matching only capabilities available in this session:

   ```bash
   python3 scripts/scan.py <PATHS ...> --burn --can <cap> [--max-effort xs|s|m|l|xl] [--limit N] [--json]
   ```

2. Process candidates **atomically one item at a time**:
   - Re-read the item's frontmatter immediately before claiming to confirm no concurrent worker claimed or closed it since the scan.
   - Execute **Playbook B** end-to-end (claim with real `date -u` UTC → progressive `- [x]` and `## Notes` check-off → offload non-blocking unknowns to `triage.md` → verify every `done_when` check → close `status: done` with `claim:` deleted → validate post-edit).
   - If an unexpected policy or blocking unknown surfaces, delete `claim:`, park on `status: needs-human` with a 1-step `## Human Gate`, and continue to the next `burn_eligible` item.
3. Stop when `--limit N` items finish, no `burn_eligible` items remain, or session quota/time runs low (deleting any unfinished `claim:` when able). Report a compact per-repo summary: completed item IDs, landed `deliver_to`/`outputs` paths, verification checks run, and any newly parked `needs-human` gates.

## Reference: Computed Predicates & Ranking (Fallback Only)

`scripts/scan.py` computes these verdicts and ranks items automatically at evaluation instant `now`. Use these formulas only when inspecting frontmatter manually without Python/PyYAML:

- **`lease_state`:** `none` (`done`/`dropped`), `unclaimed` (blank `claim`), `malformed` (missing `by` or invalid `expires_at` — **fail-closed**), `active` (`now < expires_at`), or `expired` (`now >= expires_at`).
- **`runnable`:** active item outside `archive/`, `status == "open"`, `lease_state` in `{unclaimed, expired}` (or `active` for caller `claim.by`), 1-hop `blocked_by` items all exist (active or `archive/`) with `status == "done"` and no cycle, `not_before` absent or `now >= not_before`, `"human"` not in `capabilities`, and `set(capabilities) ⊆ C_worker`.
- **`human_actionable`:** active item outside `archive/`, (`status == "needs-human"` or `status == "open"` with `"human"` in `capabilities`), unclaimed/expired, blockers `done`, and not deferred.
- **`burn_eligible`:** `runnable == true`, `mode == "autonomous"`, and at least one non-whitespace `done_when` criterion.
- **Default 7-tuple ranking:** `priority` (`p0..p4`, default `p2`) → `due` (earliest valid deadline first) → `effort` (`xs..xl`, default `m`, smaller first) → `created.at` → relative path → bundle root → `id`.
