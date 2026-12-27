# SPDX-License-Identifier: MIT
"""Tests for OQF operating profiles (OQF-Lite, OQF-Toolless), remediation hints, I206, and CLI crash guards."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
from typing import Any
import unittest
from unittest import mock

from tests import (
    REPO_ROOT,
    SCAN_SCRIPT,
    VALIDATE_SCRIPT,
    load_script_module,
    run_cli_main,
    write_files,
)

validate = load_script_module("oqf_validate", VALIDATE_SCRIPT)
scan = load_script_module("oqf_scan", SCAN_SCRIPT)

FIXED_NOW_STR = "2026-10-15T15:00:00Z"
FIXED_NOW = datetime(2026, 10, 15, 15, 0, 0, tzinfo=timezone.utc)
THREE_LINE_INDEX = '---\noqf_version: "0.1"\n---\n'

_FENCED_BLOCK_RE = re.compile(r"^```([a-zA-Z0-9_-]*)\n(.*?)\n```", re.MULTILINE | re.DOTALL)


def _extract_fenced_blocks(md_path: Path) -> list[tuple[str, str]]:
    """Return `(info_string, content_with_trailing_newline)` for every fenced code block in `md_path`."""
    text = md_path.read_text(encoding="utf-8")
    return [(lang.strip().lower(), body + "\n") for lang, body in _FENCED_BLOCK_RE.findall(text)]


def _run_validator_findings(
    bundle_dir: Path,
    *,
    now: datetime = FIXED_NOW,
) -> list[Any]:
    v = validate.Validator(bundle_dir, now=now)
    v.run()
    return list(v.findings)


class TestOperatingProfilesConformanceAndInteroperability(unittest.TestCase):
    """Verify OQF-Lite (Tier 1) and OQF-Toolless (Tier 2) examples and lifecycles pass strict validation and scan.py."""

    def test_oqf_lite_worked_examples_pass_strict_validation(self) -> None:
        lite_path = REPO_ROOT / "profiles" / "OQF-LITE.md"
        blocks = _extract_fenced_blocks(lite_path)
        yaml_blocks = [body for lang, body in blocks if lang == "yaml"]
        md_blocks = [body for lang, body in blocks if lang == "markdown"]
        self.assertGreaterEqual(len(yaml_blocks), 1, "Expected bootstrap index.md YAML block in OQF-LITE.md")
        self.assertGreaterEqual(len(md_blocks), 1, "Expected worked item Markdown block in OQF-LITE.md")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "lite-repo"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "src/cache.py": "class TTLCache:\n    pass\n",
                    "tests/test_cache.py": "def test_ttl_zero():\n    pass\n",
                    "queue/index.md": yaml_blocks[0],
                    "queue/fix-cache-ttl-zero.md": md_blocks[0],
                },
            )
            code, out, err = run_cli_main(
                validate.main, [str(ws / "queue"), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code, 0, f"OQF-LITE.md worked example failed --strict: {err}\n{out}")
            payload = json.loads(out)
            self.assertTrue(payload["conformant"])
            self.assertEqual(payload["errors"], 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["info"], 0)
            self.assertEqual(payload["items_checked"], 1)

    def test_oqf_toolless_worked_examples_pass_strict_validation(self) -> None:
        toolless_path = REPO_ROOT / "profiles" / "OQF-TOOLLESS.md"
        blocks = _extract_fenced_blocks(toolless_path)
        yaml_blocks = [body for lang, body in blocks if lang == "yaml"]
        md_blocks = [body for lang, body in blocks if lang == "markdown"]
        self.assertGreaterEqual(len(yaml_blocks), 1, "Expected bootstrap index.md YAML block in OQF-TOOLLESS.md")
        self.assertEqual(
            len(md_blocks),
            3,
            "Expected handoff.md, worked item, and triage.md Markdown blocks in OQF-TOOLLESS.md",
        )
        handoff_example, item_example, triage_example = md_blocks

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "toolless-repo"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "docs/adr/001-signing.md": "# ADR 001: Webhook Signing\n",
                    "src/webhook.py": "def verify_signature():\n    return True\n",
                    "tests/test_webhook.py": "def test_verify_signature():\n    pass\n",
                    "queue/index.md": yaml_blocks[0],
                    "queue/handoff.md": handoff_example,
                    "queue/enforce-webhook-timestamp.md": item_example,
                    "queue/triage.md": triage_example,
                    "queue/archive/2026-10/write-webhook-signing-adr.md": (
                        "---\n"
                        "status: done\n"
                        "priority: p1\n"
                        "deliver_to: [docs/adr/001-signing.md]\n"
                        'resolved: { by: "agent/worker-1", at: "2026-10-15T14:00:00Z", summary: "Published ADR 001." }\n'
                        "outputs: [docs/adr/001-signing.md]\n"
                        "---\n\n"
                        "## Context\nDocument webhook replay window.\n"
                    ),
                },
            )
            code, out, err = run_cli_main(
                validate.main, [str(ws / "queue"), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code, 0, f"OQF-TOOLLESS.md worked examples failed --strict: {err}\n{out}")
            payload = json.loads(out)
            self.assertTrue(payload["conformant"])
            self.assertEqual(payload["errors"], 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["info"], 0)
            self.assertEqual(payload["items_checked"], 2)

    def test_tier1_oqf_lite_full_lifecycle_strict_and_scan_interop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "tier1-lifecycle"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "src/cache.py": "class TTLCache:\n    pass\n",
                    "tests/test_cache.py": "def test_cache():\n    pass\n",
                    "queue/index.md": THREE_LINE_INDEX,
                    "queue/triage.md": (
                        "- [ ] **Unknown:** Eviction counter overflows on negative capacity (`src/cache.py:42`)\n"
                    ),
                    "queue/fix-cache-ttl-zero.md": (
                        "---\n"
                        "status: open\n"
                        "priority: p1\n"
                        "start_from: [src/cache.py, tests/test_cache.py]\n"
                        "deliver_to: [src/cache.py, tests/test_cache.py]\n"
                        "---\n\n"
                        "## Context\n"
                        "Zero TTL entries never expire.\n\n"
                        "## Done When\n"
                        "- [x] Expire `ttl <= 0` immediately in `src/cache.py`\n"
                        "- [ ] Add regression test in `tests/test_cache.py`\n\n"
                        "## Notes\n"
                        "- Updated `src/cache.py` guard; writing regression test next.\n"
                    ),
                    "queue/add-cache-hit-metrics.md": (
                        "---\n"
                        "status: open\n"
                        "priority: p2\n"
                        "start_from: [src/cache.py]\n"
                        "deliver_to: [src/cache.py]\n"
                        "---\n\n"
                        "## Context\n"
                        "Expose hit/miss counters.\n\n"
                        "## Done When\n"
                        "- [ ] Track hits and misses on `TTLCache`\n\n"
                        "## Notes\n"
                    ),
                    "queue/choose-cache-eviction-policy.md": (
                        "---\n"
                        "status: needs-human\n"
                        "priority: p1\n"
                        "start_from: [src/cache.py]\n"
                        "deliver_to: [src/cache.py]\n"
                        "---\n\n"
                        "## Context\n"
                        "Max-size eviction behavior is unspecified.\n\n"
                        "## Human Gate\n"
                        "- [ ] Choose LRU vs. FIFO eviction when `max_entries` is reached, then set `status: open`.\n\n"
                        "## Notes\n"
                    ),
                    "queue/archive/normalize-cache-keys.md": (
                        "---\n"
                        "status: done\n"
                        "priority: p2\n"
                        "start_from: [src/cache.py]\n"
                        "deliver_to: [src/cache.py]\n"
                        "---\n\n"
                        "## Context\n"
                        "Strip whitespace around string keys.\n\n"
                        "## Done When\n"
                        "- [x] Normalize keys on `get` and `set`\n\n"
                        "## Notes\n"
                        "- Landed key normalization in `src/cache.py`.\n"
                    ),
                },
            )

            code_v, out_v, err_v = run_cli_main(
                validate.main, [str(ws / "queue"), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_v, 0, f"Tier 1 lifecycle failed --strict: {err_v}\n{out_v}")
            report = json.loads(out_v)
            self.assertTrue(report["conformant"])
            self.assertEqual(report["errors"], 0)
            self.assertEqual(report["warnings"], 0)
            self.assertEqual(report["info"], 0)
            self.assertEqual(report["items_checked"], 4)

            # Verify scan.py discovers the bundle, counts triage bullets, and ranks open stem-ID items
            code_s, out_s, err_s = run_cli_main(
                scan.main, [str(ws), "--runnable", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_s, 0, err_s)
            scan_payload = json.loads(out_s)
            self.assertEqual(len(scan_payload["bundles"]), 1)
            self.assertEqual(scan_payload["bundles"][0]["triage_open_bullets"], 1)
            self.assertEqual(
                [item["id"] for item in scan_payload["items"]],
                ["fix-cache-ttl-zero", "add-cache-hit-metrics"],
            )

            # Verify scan.py --human surfaces the needs-human gate item
            code_h, out_h, err_h = run_cli_main(
                scan.main, [str(ws), "--human", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_h, 0, err_h)
            self.assertEqual(
                [item["id"] for item in json.loads(out_h)["items"]],
                ["choose-cache-eviction-policy"],
            )

    def test_tier2_oqf_toolless_full_lifecycle_strict_and_lazy_archive_blocker_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "tier2-lifecycle"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "src/retry.py": "DEFAULT_BACKOFF_MS = 100\n",
                    "tests/test_retry.py": "def test_retry():\n    pass\n",
                    "queue/index.md": THREE_LINE_INDEX,
                    "queue/work/index.md": "# Work Lane\n\nActive engineering queue items.\n",
                    "queue/handoff.md": (
                        "---\n"
                        'updated_at: "2026-10-15T14:40:00Z"\n'
                        'updated_by: "agent/worker-1"\n'
                        "focus: [add-retry-jitter, benchmark-retry-throughput]\n"
                        "---\n\n"
                        "# Session Handoff\n"
                        "- Archived `seed-item` under `archive/2026-10/`, unblocking downstream retry work.\n"
                    ),
                    "queue/triage.md": (
                        "# Triage\n\n"
                        "## Unknowns to Assess\n"
                        "- [ ] **Unknown:** Legacy caller passes float timeout in milliseconds (`src/retry.py:12`)\n\n"
                        "## Follow-Ups\n"
                        "- [ ] Document jitter distribution in developer guide (`src/retry.py`)\n"
                    ),
                    "queue/log.md": (
                        "# Queue Log\n\n"
                        "## 2026-10-15\n"
                        "- Completed and archived `seed-item` (`archive/2026-10/seed-item.md`).\n"
                    ),
                    "queue/archive/2026-10/seed-item.md": (
                        "---\n"
                        "status: done\n"
                        "priority: p1\n"
                        "effort: xs\n"
                        "start_from: [src/retry.py]\n"
                        "deliver_to: [src/retry.py]\n"
                        'resolved: { by: "agent/worker-1", at: "2026-10-15T14:15:00Z", summary: "Added retry base config." }\n'
                        "outputs: [src/retry.py]\n"
                        "---\n\n"
                        "## Context\nSeed base retry module.\n"
                    ),
                    "queue/work/add-retry-jitter.md": (
                        "---\n"
                        "status: open\n"
                        "priority: p1\n"
                        "effort: s\n"
                        "mode: autonomous\n"
                        "blocked_by: [seed-item]\n"
                        "claim:\n"
                        '  by: "agent/worker-1"\n'
                        '  at: "2026-10-15T14:35:00Z"\n'
                        '  expires_at: "2026-10-15T15:20:00Z"\n'
                        "start_from: [src/retry.py]\n"
                        "deliver_to: [src/retry.py, tests/test_retry.py]\n"
                        "done_when:\n"
                        '  - "python3 -m unittest tests/test_retry.py"\n'
                        "---\n\n"
                        "## Context\nAdd full-jitter backoff.\n\n"
                        "## Done When\n"
                        "- [x] Implement full-jitter helper in `src/retry.py`\n"
                        "- [ ] Add deterministic seed test in `tests/test_retry.py`\n\n"
                        "## Notes\n"
                        "- Jitter helper implemented; adding unit test.\n"
                    ),
                    "queue/benchmark-retry-throughput.md": (
                        "---\n"
                        "status: open\n"
                        "priority: p2\n"
                        "effort: m\n"
                        "mode: autonomous\n"
                        "blocked_by: [seed-item]\n"
                        "start_from: [src/retry.py]\n"
                        "deliver_to: [tests/test_retry.py]\n"
                        "done_when:\n"
                        '  - "python3 -m unittest tests/test_retry.py"\n'
                        "---\n\n"
                        "## Context\nVerify retry overhead stays negligible.\n"
                    ),
                },
            )

            code_v, out_v, err_v = run_cli_main(
                validate.main, [str(ws / "queue"), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_v, 0, f"Tier 2 lifecycle failed --strict: {err_v}\n{out_v}")
            report = json.loads(out_v)
            self.assertTrue(report["conformant"])
            self.assertEqual(report["errors"], 0)
            self.assertEqual(report["warnings"], 0)
            self.assertEqual(report["info"], 0)
            self.assertEqual(report["items_checked"], 3)

            # Verify scan.py lazily resolves blocked_by: [seed-item] from queue/archive/2026-10/seed-item.md
            code_s, out_s, err_s = run_cli_main(
                scan.main, [str(ws), "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_s, 0, err_s)
            scan_payload = json.loads(out_s)
            self.assertEqual(scan_payload["bundles"][0]["triage_open_bullets"], 2)
            by_id = {item["id"]: item for item in scan_payload["items"]}
            self.assertEqual(set(by_id), {"add-retry-jitter", "benchmark-retry-throughput"})

            claimed_item = by_id["add-retry-jitter"]
            self.assertTrue(claimed_item["blockers_satisfied"])
            self.assertEqual(claimed_item["lease_state"], "active")
            self.assertFalse(claimed_item["runnable"])

            unclaimed_item = by_id["benchmark-retry-throughput"]
            self.assertTrue(unclaimed_item["blockers_satisfied"])
            self.assertEqual(unclaimed_item["lease_state"], "unclaimed")
            self.assertTrue(unclaimed_item["runnable"])
            self.assertTrue(unclaimed_item["burn_eligible"])


class TestValidatorRemediationHintsAndI206(unittest.TestCase):
    """Verify plain-English 'fix:' remediation guidance and I206 residual parked-claim diagnostics."""

    def test_w105_claimed_synonym_and_arbitrary_invalid_status_include_fix_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": THREE_LINE_INDEX,
                    "claimed-item.md": "---\nstatus: claimed\n---\n",
                    "unknown-status.md": "---\nstatus: banana\n---\n",
                },
            )
            findings = _run_validator_findings(bundle)
            by_path = {f.path: f for f in findings if f.code == "W105"}

            self.assertIn("claimed-item.md", by_path)
            claimed_msg = by_path["claimed-item.md"].message
            self.assertIn("fix:", claimed_msg)
            self.assertIn("status: open", claimed_msg)
            self.assertIn("claim:", claimed_msg)

            self.assertIn("unknown-status.md", by_path)
            unknown_msg = by_path["unknown-status.md"].message
            self.assertIn("fix:", unknown_msg)
            self.assertIn("'open'", unknown_msg)

    def test_w107_residual_done_claim_expired_claim_and_open_resolved_include_fix_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": THREE_LINE_INDEX,
                    "done-with-claim.md": (
                        "---\n"
                        "status: done\n"
                        'claim: { by: "agent/worker-1", at: "2026-10-15T14:00:00Z", expires_at: "2026-10-15T16:00:00Z" }\n'
                        "---\n"
                    ),
                    "expired-claim.md": (
                        "---\n"
                        "status: open\n"
                        'claim: { by: "agent/worker-1", at: "2026-10-15T13:00:00Z", expires_at: "2026-10-15T14:00:00Z" }\n'
                        "---\n"
                    ),
                    "open-with-resolved.md": (
                        "---\n"
                        "status: open\n"
                        'resolved: { by: "agent/worker-1", at: "2026-10-15T14:00:00Z" }\n'
                        "---\n"
                    ),
                },
            )
            findings = _run_validator_findings(bundle)
            w107_by_path = {f.path: f.message for f in findings if f.code == "W107"}

            self.assertIn("done-with-claim.md", w107_by_path)
            self.assertIn("fix:", w107_by_path["done-with-claim.md"])
            self.assertIn("claim:", w107_by_path["done-with-claim.md"])

            self.assertIn("expired-claim.md", w107_by_path)
            self.assertIn("fix:", w107_by_path["expired-claim.md"])
            self.assertIn("claim.expires_at", w107_by_path["expired-claim.md"])

            self.assertIn("open-with-resolved.md", w107_by_path)
            self.assertIn("fix:", w107_by_path["open-with-resolved.md"])
            self.assertIn("resolved:", w107_by_path["open-with-resolved.md"])

    def test_i206_agent_claim_on_parked_statuses_vs_human_lease_on_needs_human(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": THREE_LINE_INDEX,
                    "parked-needs-human-agent.md": (
                        "---\n"
                        "status: needs-human\n"
                        'claim: { by: "agent/worker-1", at: "2026-10-15T14:30:00Z", expires_at: "2026-10-15T16:00:00Z" }\n'
                        "---\n"
                    ),
                    "parked-blocked-agent.md": (
                        "---\n"
                        "status: blocked\n"
                        'blocked_reason: "Waiting on upstream maintenance window"\n'
                        'claim: { by: "agent/worker-1", at: "2026-10-15T14:30:00Z", expires_at: "2026-10-15T16:00:00Z" }\n'
                        "---\n"
                    ),
                    "needs-human-slash-producer.md": (
                        "---\n"
                        "status: needs-human\n"
                        'claim: { by: "human/v1", at: "2026-10-15T14:30:00Z", expires_at: "2026-10-15T16:00:00Z" }\n'
                        "---\n"
                    ),
                    "needs-human-reviewer-lease.md": (
                        "---\n"
                        "status: needs-human\n"
                        'claim: { by: "human:reviewer", at: "2026-10-15T14:30:00Z", expires_at: "2026-10-15T16:00:00Z" }\n'
                        "---\n"
                    ),
                },
            )

            # Verify --strict still exits 0 because I206 is info-tier (0 errors, 0 warnings)
            code, out, err = run_cli_main(
                validate.main, [str(bundle), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code, 0, f"I206 info diagnostic should not fail --strict: {err}\n{out}")
            payload = json.loads(out)
            self.assertEqual(payload["errors"], 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["info"], 3)

            i206_by_path = {
                f["path"]: f["message"] for f in payload["findings"] if f["code"] == "I206"
            }
            self.assertEqual(
                set(i206_by_path),
                {
                    "parked-needs-human-agent.md",
                    "parked-blocked-agent.md",
                    "needs-human-slash-producer.md",
                },
            )
            for msg in i206_by_path.values():
                self.assertIn("fix:", msg)
                self.assertIn("claim:", msg)
            # Human lease on needs-human must NOT emit I206
            self.assertNotIn("needs-human-reviewer-lease.md", i206_by_path)

    def test_w101_naive_timestamp_mentions_fix_and_date_u(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": THREE_LINE_INDEX,
                    "naive-ts.md": (
                        "---\n"
                        "status: open\n"
                        'not_before: "2026-10-15T14:30:00"\n'
                        "---\n"
                    ),
                },
            )
            findings = [f for f in _run_validator_findings(bundle) if f.code == "W101"]
            self.assertEqual(len(findings), 1)
            self.assertIn("fix:", findings[0].message)
            fix_part = findings[0].message.split("fix:", 1)[1]
            self.assertIn("date -u", fix_part)
            self.assertIn("YYYY-MM-DDTHH:MM:SSZ", fix_part)
            self.assertNotIn("2026-10-15", fix_part)

    def test_e001_missing_root_index_and_unquoted_oqf_version_include_fix_hints(self) -> None:
        # 1. Missing root index.md
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(bundle, {"only-item.md": "---\nstatus: open\n---\n"})
            e001 = [f for f in _run_validator_findings(bundle) if f.code == "E001"]
            self.assertEqual(len(e001), 1)
            self.assertIn("fix:", e001[0].message)
            self.assertIn('oqf_version: "0.1"', e001[0].message)

        # 2. Unquoted float oqf_version: 0.1
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(bundle, {"index.md": "---\noqf_version: 0.1\n---\n"})
            e001 = [f for f in _run_validator_findings(bundle) if f.code == "E001"]
            self.assertEqual(len(e001), 1)
            self.assertIn("fix:", e001[0].message)
            self.assertIn('oqf_version: "0.1"', e001[0].message)

    def test_e006_and_e004_frontmatter_in_triage_log_and_subdir_index_include_fix_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": THREE_LINE_INDEX,
                    "triage.md": "---\ntitle: Bad Triage Frontmatter\n---\n- [ ] Item\n",
                    "log.md": "---\ntitle: Bad Log Frontmatter\n---\n\n## 2026-10-15\n- Closed item.\n",
                    "lane/index.md": '---\noqf_version: "0.1"\n---\n# Lane\n',
                },
            )
            findings = _run_validator_findings(bundle)
            e006_by_path = {f.path: f.message for f in findings if f.code == "E006"}
            self.assertIn("triage.md", e006_by_path)
            self.assertIn("fix:", e006_by_path["triage.md"])
            self.assertIn("log.md", e006_by_path)
            self.assertIn("fix:", e006_by_path["log.md"])

            e004 = [f for f in findings if f.code == "E004"]
            self.assertEqual(len(e004), 1)
            self.assertEqual(e004[0].path, "lane/index.md")
            self.assertIn("fix:", e004[0].message)

    def test_w109_w110_and_w115_include_fix_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repo"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "src/existing.py": "x = 1\n",
                    "queue/index.md": THREE_LINE_INDEX,
                    "queue/autonomous-no-criteria.md": (
                        "---\n"
                        "status: open\n"
                        "mode: autonomous\n"
                        "done_when: []\n"
                        "---\n"
                    ),
                    "queue/done-missing-deliverable.md": (
                        "---\n"
                        "status: done\n"
                        "deliver_to: [src/not_created_yet.py]\n"
                        "---\n"
                    ),
                    "queue/scalar-start-from.md": (
                        "---\n"
                        "status: open\n"
                        "start_from: src/existing.py\n"
                        "---\n"
                    ),
                },
            )
            findings = _run_validator_findings(ws / "queue")

            w109 = [f for f in findings if f.code == "W109"]
            self.assertEqual(len(w109), 1)
            self.assertIn("fix:", w109[0].message)
            self.assertIn("done_when", w109[0].message)

            w110 = [f for f in findings if f.code == "W110"]
            self.assertEqual(len(w110), 1)
            self.assertIn("fix:", w110[0].message)
            self.assertIn("status: done", w110[0].message)

            w115 = [f for f in findings if f.code == "W115" and f.path == "scalar-start-from.md"]
            self.assertEqual(len(w115), 1)
            self.assertIn("fix:", w115[0].message)
            self.assertIn("[value]", w115[0].message)


class TestTracebackFreeCliErrorHandling(unittest.TestCase):
    """Ensure unexpected exceptions in validate.py and scan.py emit 1-line guardrails with zero traceback bait."""

    def test_validate_main_catches_unexpected_exception_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(bundle, {"index.md": THREE_LINE_INDEX})
            with mock.patch.object(
                validate.Validator,
                "run",
                side_effect=RuntimeError("synthetic crash"),
            ):
                code, out, err = run_cli_main(validate.main, [str(bundle)])

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("RuntimeError: synthetic crash", err)
        self.assertIn("do NOT open or edit validate.py", err)
        self.assertNotIn("Traceback (most recent call last)", err)
        self.assertNotIn('File "', err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_scan_main_catches_unexpected_exception_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_files(ws / "queue", {"index.md": THREE_LINE_INDEX})
            with mock.patch.object(
                scan,
                "discover_bundle_roots",
                side_effect=RuntimeError("synthetic crash"),
            ):
                code, out, err = run_cli_main(scan.main, [str(ws)])

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("RuntimeError: synthetic crash", err)
        self.assertIn("do NOT open or edit scan.py", err)
        self.assertNotIn("Traceback (most recent call last)", err)
        self.assertNotIn('File "', err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_keyboard_interrupt_returns_130_and_invalid_flag_returns_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(bundle, {"index.md": THREE_LINE_INDEX})

            with mock.patch.object(validate.Validator, "run", side_effect=KeyboardInterrupt):
                code_vk, _, err_vk = run_cli_main(validate.main, [str(bundle)])
            self.assertEqual(code_vk, 130)
            self.assertNotIn("Traceback (most recent call last)", err_vk)
            self.assertNotIn('File "', err_vk)

            with mock.patch.object(scan, "discover_bundle_roots", side_effect=KeyboardInterrupt):
                code_sk, _, err_sk = run_cli_main(scan.main, [str(tmp)])
            self.assertEqual(code_sk, 130)
            self.assertNotIn("Traceback (most recent call last)", err_sk)
            self.assertNotIn('File "', err_sk)

        # Invalid CLI flags must still exit 2 via argparse SystemExit passthrough
        code_vf, _, err_vf = run_cli_main(validate.main, ["--definitely-not-a-flag"])
        self.assertEqual(code_vf, 2)
        self.assertNotIn("do NOT open or edit validate.py", err_vf)

        code_sf, _, err_sf = run_cli_main(scan.main, ["--definitely-not-a-flag"])
        self.assertEqual(code_sf, 2)
        self.assertNotIn("do NOT open or edit scan.py", err_sf)


if __name__ == "__main__":
    unittest.main()
