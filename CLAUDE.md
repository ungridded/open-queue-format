# Open Queue Format (OQF): Agent Operating Manual

**This is the only instruction file in the repo.** Claude Code reads it directly; Codex and Antigravity read it through the `AGENTS.md` symlink; Gemini CLI reads it through `.gemini/settings.json`. Every rule applies to every client and subagent.

- Change rules here. Never create a `GEMINI.md`, `AGENTS.override.md`, or a second copy for one client.
- Keep this file concise (well under 32 KiB). Operating rules live here; research notes and design rationale live in `kb/`.

---

## 1. This project

This repository defines **Open Queue Format (OQF)**—a standalone, vendor-neutral, file-based open standard for agent- and human-shared work queues, delegation backlogs, triage inboxes, and session handoffs in git repositories.

**Hard rules**

- **Standalone from OKF:** OQF must never require an Open Knowledge Format (`kb/`) bundle in adopting repos. Optional OKF interoperability belongs strictly in `usecases/okf/`.
- **Public-safe and vendor-neutral:** Never commit personal names, private project details, credentials, or hardcoded model/vendor names into tracked files (`SPEC.md`, `README.md`, `skills/`, `samples/`, `usecases/`, `tests/`).
- **Never leak gitignored paths into tracked deliverables:** `kb/`, `sources/`, and `.tools/` are local-only and gitignored. Never reference paths inside `kb/` or `sources/` from tracked public files (`SPEC.md`, `README.md`, `skills/`, `samples/`, `usecases/`).
- **License:** Everything tracked in this repository (spec, scripts, skills, samples) is licensed under the **MIT License** (`LICENSE`, SPDX `MIT`). Use `MIT` consistently in skill frontmatter, packaging metadata, and docs; do not spend time debating or changing the license.
- **No model locks:** Run on whichever model the user selected for the session. Never refuse to work because of model name.

**At the start of a session,** check `kb/index.md` (note: `kb/` is gitignored, so open it directly rather than relying on git-aware search). Load only the pages relevant to your task—never dump all of `kb/` or read `kb/log.md` top to bottom.

---

## 2. Subagents: delegate by default

**Standing authorization:** spawn subagents aggressively so the main thread stays focused on **talking with the user, high-level architectural reasoning, making decisions, and orchestrating**. Treat the main thread's context window as a scarce resource.

1. **Delegate these by default:**
   - Reading large reference docs, specs, or logs (>10 KB), such as `sources/okf-reference/SPEC.md` and skill files.
   - Searching across more than ~3 files (especially across gitignored `kb/` and `sources/`).
   - External prior-art research (comparing existing queue/task/agent formats, standards, or specs).
   - Filing: archiving raw research in `sources/`, distilling design decisions and findings into `kb/`, updating `kb/**/index.md` and `kb/log.md`, and running `.tools/okf_validate.py`.
   - Noisy work: test runs, linter/validator loops, and long command output.
   - Self-contained implementation pieces (validator modules, scanner scripts, sample bundles, test suites).
2. **Keep these in the main thread:**
   - Every reply to the user, and the core spec/design judgment behind it.
   - Quick work: roughly 1–3 small tool calls with short output.
   - Saving anything the user pastes directly in chat (write verbatim to `sources/` first, then delegate by path).
   - Outward-facing or hard-to-reverse actions (subagents never push, publish, or delete tracked work).
3. **Brief each subagent fully:** goal, exact input paths, exact files it may edit, settled decisions so far, and a pointer to this file. Pass user words by file path rather than paraphrasing.
4. **Require compact returns (under ~300 words):** the answer, key facts with file/line citations, files changed, validation result, and anything uncertain or unchecked. Longer findings go to a file, with only the path returned.
5. **Run independent work in parallel with disjoint file ownership:** never let two concurrent subagents edit the same file. One owner updates shared files (`kb/**/index.md`, `kb/log.md`, root docs) after parallel workers finish.
6. **Use fresh-context reviewers on important artifacts:** after drafting `SPEC.md`, a skill, or a validator, spawn a fresh subagent that did not write it (give it the goal/spec and the artifact, not your opinion) to hunt for ambiguities, edge cases, and contradictions. Cap fix loops at 2 rounds, then report anything still weak.
7. **For big jobs, work in waves:** parallel explore → single-thread architecture/plan → parallel build on disjoint files → fresh-context review → single-owner polish and filing.

---

## 3. Local Knowledge Base (OKF v0.3 — Gitignored)

`kb/` is a local [OKF v0.3](sources/okf-reference/SPEC.md) bundle for this repo's research, prior-art comparisons, architectural trade-offs, and rejected alternatives. `kb/`, `sources/`, and `.tools/` are **intentionally listed in `.gitignore`** so you can capture research aggressively without cluttering git history or risking accidental leaks when publishing OQF.

> **Important search note:** Because `kb/` and `sources/` are gitignored, tools like `rg`, `fd`, and `git grep` skip them by default. Open `kb/index.md` directly or pass `--no-ignore` when searching `kb/` or `sources/`.

**Save what you learn without asking.** Whenever you finish prior-art research, settle a spec trade-off, reject an alternative design, or uncover an edge case, archive it automatically so later sessions never relitigate settled decisions:

1. **Raw material goes in `sources/YYYY-MM-DD-<topic>/` and never changes:** full web research outputs, transcripts, or external reference dumps. (`sources/okf-reference/` holds a read-only local copy of OKF v0.3 for design-ethos reference.)
2. **Distilled knowledge goes in `kb/`,** one idea/decision per file, starting from `kb/concept.md.tmpl`. Put spec design decisions and trade-off analyses under `kb/design/` and external prior-art findings under `kb/research/` (add new subfolders with an `index.md` as needed).
3. **Cite sources:** every `sources` entry has a unique `id`, linked to claims in the body via `[^id]` footnotes.
4. **Keep trust honest:** after a meaningful edit, set `generated.by` (`agent/<exact-model-id>`) and `generated.at` (RFC 3339 UTC). Only add `verified` by `human:ungridded` when the user directly confirms a decision; never backdate or fabricate verifications.
5. **Retire, don't delete:** set `status: deprecated` and `superseded_by` on obsolete design notes so links keep working.
6. **Custom keys:** prefix any custom frontmatter keys with `x-oqf-` and preserve unknown keys when editing.
7. **Keep maps current:** every subfolder in `kb/` has a frontmatter-free `index.md` linking all its files/subfolders (only `kb/index.md` has frontmatter). Prepend a short dated entry under `## YYYY-MM-DD` (newest first) in `kb/log.md`.

**Validate `kb/` after changing it and fix every error/warning:**

```bash
python3 .tools/okf_validate.py kb --strict
```

---

## 4. Layout

```text
CLAUDE.md             This file (tracked)
AGENTS.md             Symlink to CLAUDE.md (tracked)
.gemini/settings.json Points Gemini CLI at AGENTS.md (tracked)
SPEC.md               Self-contained Open Queue Format (OQF) v0.1 specification (tracked)
README.md             Overview, quickstart, 3-tier operating profiles, samples, and Agent Skills guide (tracked)
profiles/             Standalone zero-install operating profiles (OQF-LITE.md, OQF-TOOLLESS.md) (tracked)
skills/               Portable Agent Skills (oqf-manage + validate.py, oqf-work + scan.py) (tracked)
samples/              Worked sample workspaces (minimal-repo/, multi-agent-repo/) (tracked)
usecases/okf/         Optional companion guide for pairing OQF with OKF v0.3 (tracked)
tests/                Automated unittest / pytest suite (tracked)
kb/                   Gitignored OKF v0.3 design & research memory; start at kb/index.md
sources/              Gitignored immutable raw research + okf-reference/ read-only copies
.tools/               Gitignored local helpers (okf_validate.py)
```
