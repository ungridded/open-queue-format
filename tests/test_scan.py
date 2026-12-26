# SPDX-License-Identifier: MIT
"""Comprehensive tests for scan.py: Appendix A matrix, §§5-6 evaluation, CLI filters, ranking, and speed."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile
import time
from typing import Any
import unittest
from unittest import mock

from tests import (
    REPO_ROOT,
    SCAN_SCRIPT,
    VALIDATE_SCRIPT,
    load_script_module,
    load_script_without_pyyaml,
    run_cli_main,
    write_files,
)

scan = load_script_module("oqf_scan", SCAN_SCRIPT)
validate = load_script_module("oqf_validate", VALIDATE_SCRIPT)

APPENDIX_NOW_STR = "2026-10-15T15:00:00Z"
APPENDIX_NOW = datetime(2026, 10, 15, 15, 0, 0, tzinfo=timezone.utc)
MINIMAL_INDEX = '---\noqf_version: "0.1"\ntitle: Test Queue\n---\n\n# Test Queue\n'


def _extract_appendix_a_files() -> dict[str, str]:
    """Parse the exact 10 Markdown files directly from SPEC.md Appendix A."""
    spec_text = (REPO_ROOT / "SPEC.md").read_text(encoding="utf-8")
    appendix = spec_text.split("## Appendix A: Worked example", 1)[1]
    pattern = re.compile(
        r"^`(queue/[^`]+\.md)` \u2014 [^\n]+:\n\n```markdown\n(.*?)\n```",
        re.MULTILINE | re.DOTALL,
    )
    extracted = {rel: body + "\n" for rel, body in pattern.findall(appendix)}
    if len(extracted) != 10:
        raise AssertionError(f"Expected 10 files in SPEC.md Appendix A, extracted {len(extracted)}: {list(extracted)}")
    return extracted


def _materialize_appendix_a(root: Path) -> Path:
    """Materialize the complete acme-api workspace and 10-file queue/ bundle from SPEC.md Appendix A."""
    ws = root / "acme-api"
    (ws / ".git").mkdir(parents=True)
    (ws / "docs" / "adr").mkdir(parents=True)
    workspace_stubs = {
        "src/auth/config.ts": "export const MAX_REFRESH_TTL_DAYS = 14;\n",
        "src/auth/errors.ts": "export class RefreshTokenError extends Error {}\n",
        "src/auth/refresh.ts": "export function rotateSession() {}\n",
        "src/http/client.ts": "export function request() {}\n",
        "tests/test_auth.py": "def test_placeholder(): pass\n",
    }
    write_files(ws, workspace_stubs)
    write_files(ws, _extract_appendix_a_files())
    return ws / "queue"


class TestScanAppendixAMatrix(unittest.TestCase):
    """Assert cell-for-cell conformance with the SPEC.md Appendix A Consumer Outcome Matrix."""

    def test_appendix_a_consumer_outcome_matrix_cell_for_cell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = _materialize_appendix_a(Path(tmp))

            # Verify Appendix A bundle itself is 100% conformant (0 errors; only W107 expired lease on q-8c1d)
            v = validate.Validator(bundle, now=APPENDIX_NOW)
            v.run()
            self.assertEqual([f for f in v.findings if f.level == "error"], [])
            self.assertEqual([f.code for f in v.findings if f.level == "warning"], ["W107"])

            # Evaluate all 6 items (5 active + 1 archived) for Worker {local-code} and Worker {external-research}
            canon_bundle = bundle.resolve()
            index_meta = scan.probe_bundle_root(canon_bundle)
            self.assertIsNotNone(index_meta)
            assert index_meta is not None

            b_meta_lc, entries_lc = scan.scan_bundle(
                canon_bundle,
                index_meta,
                now=APPENDIX_NOW,
                c_worker={"local-code"},
                include_archive=True,
            )
            by_lc = {entry[0]["id"]: entry[0] for entry in entries_lc}

            _, entries_er = scan.scan_bundle(
                canon_bundle,
                index_meta,
                now=APPENDIX_NOW,
                c_worker={"external-research"},
                include_archive=True,
            )
            by_er = {entry[0]["id"]: entry[0] for entry in entries_er}

            # Expected matrix rows:
            # id -> (status, lease_state, blockers_satisfied, lc_run, lc_burn, er_run, er_burn, human, ver_tier, overdue)
            expected_matrix: dict[str, tuple[Any, ...]] = {
                "q-19b0": ("done", "none", True, False, False, False, False, False, "human-verified", False),
                "q-a7f3": ("open", "unclaimed", True, True, True, False, False, False, "unverified", False),
                "q-4f8a": ("open", "active", True, False, False, False, False, False, "unverified", False),
                "q-8c1d": ("open", "expired", True, False, False, True, True, False, "unverified", False),
                "q-9d2e": ("open", "unclaimed", False, False, False, False, False, False, "unverified", False),
                "q-5e0c": ("needs-human", "unclaimed", True, False, False, False, False, True, "unverified", True),
            }

            self.assertEqual(set(by_lc.keys()), set(expected_matrix.keys()))
            self.assertEqual(set(by_er.keys()), set(expected_matrix.keys()))

            for item_id, exp in expected_matrix.items():
                (
                    exp_status,
                    exp_lease,
                    exp_bsat,
                    exp_lc_run,
                    exp_lc_burn,
                    exp_er_run,
                    exp_er_burn,
                    exp_human,
                    exp_vtier,
                    exp_overdue,
                ) = exp
                lc_item = by_lc[item_id]
                er_item = by_er[item_id]
                with self.subTest(item_id=item_id):
                    self.assertEqual(lc_item["status"], exp_status)
                    self.assertEqual(lc_item["lease_state"], exp_lease)
                    self.assertEqual(lc_item["blockers_satisfied"], exp_bsat)
                    self.assertEqual(lc_item["runnable"], exp_lc_run)
                    self.assertEqual(lc_item["burn_eligible"], exp_lc_burn)
                    self.assertEqual(er_item["runnable"], exp_er_run)
                    self.assertEqual(er_item["burn_eligible"], exp_er_burn)
                    self.assertEqual(lc_item["human_actionable"], exp_human)
                    self.assertEqual(er_item["human_actionable"], exp_human)
                    self.assertEqual(lc_item["verification_tier"], exp_vtier)
                    self.assertEqual(lc_item["overdue"], exp_overdue)

            # Verify bundle metadata (handoff + triage counts) and CLI capability views
            self.assertTrue(b_meta_lc["handoff_present"])
            self.assertEqual(b_meta_lc["handoff_updated_by"], "agent/coder-v2")
            self.assertEqual(b_meta_lc["handoff_focus"], ["q-5e0c", "q-a7f3", "q-8c1d"])
            self.assertTrue(b_meta_lc["triage_present"])
            self.assertEqual(b_meta_lc["triage_open_bullets"], 2)

            code_cli_lc, out_cli_lc, _ = run_cli_main(
                scan.main, [str(bundle), "--burn", "--can", "local-code", "--json", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_cli_lc, 0)
            self.assertEqual([it["id"] for it in json.loads(out_cli_lc)["items"]], ["q-a7f3"])

            code_cli_er, out_cli_er, _ = run_cli_main(
                scan.main, [str(bundle), "--burn", "--can", "external-research", "--json", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_cli_er, 0)
            self.assertEqual([it["id"] for it in json.loads(out_cli_er)["items"]], ["q-8c1d"])


class TestScanOperationalSemantics(unittest.TestCase):
    """Cover leases, fail-closed fields, blank normalization, x-* preservation, lazy archive/, and cycles."""

    def test_leases_timing_blank_normalization_and_fail_closed_verdicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    # Exact expiration boundary (now == expires_at) -> expired -> runnable
                    "q-boundary-exp.md": (
                        "---\n"
                        "id: q-boundary-exp\n"
                        "status: open\n"
                        "claim:\n"
                        "  by: agent/v1\n"
                        '  expires_at: "2026-10-15T15:00:00Z"\n'
                        "---\n"
                    ),
                    # Active lease -> blocked
                    "q-active-lease.md": (
                        "---\n"
                        "id: q-active-lease\n"
                        "status: open\n"
                        "claim:\n"
                        "  by: agent/v1\n"
                        '  expires_at: "2026-10-15T15:00:01Z"\n'
                        "---\n"
                    ),
                    # Malformed claims (missing by, unparseable expires_at, scalar claim) -> fail-closed
                    "q-mal-1.md": '---\nid: q-mal-1\nstatus: open\nclaim: { expires_at: "2026-10-16T00:00:00Z" }\n---\n',
                    "q-mal-2.md": '---\nid: q-mal-2\nstatus: open\nclaim: { by: "agent/v1", expires_at: "naive" }\n---\n',
                    "q-mal-3.md": '---\nid: q-mal-3\nstatus: needs-human\nclaim: "corrupt"\n---\n',
                    # Blank claim normalizations (null, [], {}, "") -> unclaimed & runnable
                    "q-blank-list.md": "---\nid: q-blank-list\nstatus: open\nclaim: []\n---\n",
                    "q-blank-null.md": "---\nid: q-blank-null\nstatus: open\nclaim: null\n---\n",
                    "q-blank-dict.md": "---\nid: q-blank-dict\nstatus: open\nclaim: {}\n---\n",
                    # Malformed and future not_before -> fail-closed deferred = True
                    "q-bad-nb.md": '---\nid: q-bad-nb\nstatus: open\nnot_before: "not-a-date"\n---\n',
                    "q-future-nb.md": '---\nid: q-future-nb\nstatus: open\nnot_before: "2026-10-15T15:01:00Z"\n---\n',
                    # Unknown status & unknown mode fail-closed behavior + human capability routing
                    "q-unk-status.md": '---\nid: q-unk-status\nstatus: claimed\nmode: autonomous\ndone_when: ["ok"]\n---\n',
                    "q-num-status.md": "---\nid: q-num-status\nstatus: 404\n---\n",
                    "q-unk-mode.md": '---\nid: q-unk-mode\nstatus: open\nmode: semi-auto\ndone_when: ["ok"]\n---\n',
                    "q-human-cap.md": "---\nid: q-human-cap\nstatus: open\ncapabilities: [human]\n---\n",
                },
            )
            _, out, err = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(err, "")
            by_id = {it["id"]: it for it in json.loads(out)["items"]}

            self.assertEqual(by_id["q-boundary-exp"]["lease_state"], "expired")
            self.assertTrue(by_id["q-boundary-exp"]["runnable"])

            self.assertEqual(by_id["q-active-lease"]["lease_state"], "active")
            self.assertFalse(by_id["q-active-lease"]["runnable"])

            for mal_id in ("q-mal-1", "q-mal-2", "q-mal-3"):
                self.assertEqual(by_id[mal_id]["lease_state"], "malformed")
                self.assertFalse(by_id[mal_id]["runnable"])
                self.assertFalse(by_id[mal_id]["human_actionable"])
                self.assertFalse(by_id[mal_id]["burn_eligible"])

            for blank_id in ("q-blank-list", "q-blank-null", "q-blank-dict"):
                self.assertEqual(by_id[blank_id]["lease_state"], "unclaimed")
                self.assertTrue(by_id[blank_id]["runnable"])

            for nb_id in ("q-bad-nb", "q-future-nb"):
                self.assertTrue(by_id[nb_id]["deferred"])
                self.assertFalse(by_id[nb_id]["runnable"])

            for unk_s in ("q-unk-status", "q-num-status"):
                self.assertFalse(by_id[unk_s]["runnable"])
                self.assertFalse(by_id[unk_s]["human_actionable"])
                self.assertFalse(by_id[unk_s]["burn_eligible"])

            self.assertEqual(by_id["q-unk-status"]["status"], "claimed")
            self.assertTrue(by_id["q-unk-mode"]["runnable"])
            self.assertFalse(by_id["q-unk-mode"]["burn_eligible"])

            self.assertFalse(by_id["q-human-cap"]["runnable"])
            self.assertTrue(by_id["q-human-cap"]["human_actionable"])

    def test_verification_tiers_title_fallback_and_x_extension_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            item_text = (
                "---\n"
                "id: q-ext\n"
                "status: open\n"
                "mode: autonomous\n"
                'done_when: "Single check, with comma not split"\n'
                'created: { by: "agent/v1", at: "2026-10-15T10:00:00Z", x-trace: "tr-1" }\n'
                "x-okf-concept: architecture/rate-limiting\n"
                "x-okf-signal: stale\n"
                "x-nested:\n"
                "  attempt: 2\n"
                "  flags: [alpha, beta]\n"
                "---\n\n"
                "```markdown\n"
                "# Heading Inside Code Fence Ignored\n"
                "```\n\n"
                "# Derived `Inline` **Heading** Title ##\n"
            )
            write_files(
                bundle,
                {
                    "index.md": '---\noqf_version: "0.1"\nx-bundle-owner: platform\n---\n',
                    "handoff.md": '---\nupdated_by: agent/v1\nx-session-id: s-99\n---\n',
                    "work/q-ext-slug.md": item_text,
                    "work/q-stem-title.md": "---\nid: q-stem\nstatus: open\n---\n\nNo H1 heading here.\n",
                    "work/q-machine-ver.md": (
                        "---\n"
                        "id: q-machine-ver\n"
                        "status: done\n"
                        'resolved: { by: "agent/v1", at: "2026-10-15T14:00:00Z" }\n'
                        'verified: { by: "team:security", at: "2026-10-15T14:00:00Z" }\n'
                        "---\n"
                    ),
                    "work/q-stale-ver.md": (
                        "---\n"
                        "id: q-stale-ver\n"
                        "status: done\n"
                        'resolved: { by: "agent/v1", at: "2026-10-15T14:30:00Z" }\n'
                        'verified: [{ by: "human:alex", at: "2026-10-15T14:00:00Z" }]\n'
                        "---\n"
                    ),
                    "work/q-bad-resolved-ver.md": (
                        "---\n"
                        "id: q-bad-resolved-ver\n"
                        "status: done\n"
                        'resolved: { by: "agent/v1", at: "corrupt-ts" }\n'
                        'verified: [{ by: "human:alex", at: "2026-10-15T14:00:00Z" }]\n'
                        "---\n"
                    ),
                },
            )

            # Assert x-* extension keys are preserved intact by both PyYAML and stdlib parsers
            for stdlib_flag in (False, True):
                meta, h1, err = scan.read_frontmatter(
                    bundle / "work" / "q-ext-slug.md",
                    extract_h1_if_untitled=True,
                    force_stdlib=stdlib_flag,
                )
                self.assertIsNone(err)
                assert meta is not None
                self.assertEqual(meta["x-okf-concept"], "architecture/rate-limiting")
                self.assertEqual(meta["x-okf-signal"], "stale")
                self.assertEqual(meta["x-nested"], {"attempt": 2, "flags": ["alpha", "beta"]})
                self.assertEqual(meta["created"]["x-trace"], "tr-1")
                self.assertEqual(h1, "Derived Inline Heading Title")

            code, out, _ = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0)
            by_id = {it["id"]: it for it in json.loads(out)["items"]}

            self.assertEqual(by_id["q-ext"]["title"], "Derived Inline Heading Title")
            self.assertEqual(by_id["q-ext"]["done_when"], ["Single check, with comma not split"])
            self.assertTrue(by_id["q-ext"]["burn_eligible"])
            self.assertEqual(by_id["q-stem"]["title"], "title")
            self.assertEqual(by_id["q-machine-ver"]["verification_tier"], "machine-verified")
            self.assertEqual(by_id["q-stale-ver"]["verification_tier"], "unverified")
            self.assertEqual(by_id["q-bad-resolved-ver"]["verification_tier"], "unverified")

    def test_h1_inline_code_underscores_asterisks_and_edge_case_parity(self) -> None:
        """Wave 2 E2-E6: H1 inline code preservation, triage bullets/breaks, whitespace status/workspace_root,
        and padded human actor / :60 timestamp rejection."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repo"
            (ws / ".git").mkdir(parents=True)
            bundle = ws / "queue"
            write_files(
                bundle,
                {
                    "index.md": '---\noqf_version: "0.1"\nworkspace_root: 123\n---\n',
                    "triage.md": (
                        "# Triage\n\n"
                        "- [ ] Real open 1\n"
                        "  * [ ] Nested sub-bullet under open 1 (not top-level)\n"
                        "-  [x] Multi-space checked\n"
                        "- - -\n"
                        "## Second Section\n\n"
                        "  * [ ] Indented top-level open 2\n"
                        "  *   [X] Indented multi-space checked\n"
                        "* * *\n"
                    ),
                    "ws-status.md": '---\nid: q-ignored\nstatus: "   "\n---\n',
                    "work/q-h1.md": (
                        "---\n"
                        "id: q-h1\n"
                        "status: open\n"
                        'verified: [{ by: "  human:alex  ", at: "2026-10-15T14:00:00Z" }]\n'
                        'not_before: "2026-10-15T14:00:60Z"\n'
                        "---\n\n"
                        "# Fix `__init__` and `*args` in **router**\n"
                    ),
                },
            )
            code, out, err = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            b_info = payload["bundles"][0]
            # E4: non-string workspace_root falls back to <bundle_root>, not enclosing .git
            self.assertEqual(b_info["workspace_root"], bundle.resolve().as_posix())
            # E2: only 2 open bullets counted (-  [x] and - - - / * * * excluded)
            self.assertEqual(b_info["triage_open_bullets"], 2)
            # E3: whitespace-only status: "   " is skipped as non-item
            self.assertEqual(b_info["counts"]["active_items"], 1)

            item = payload["items"][0]
            # E5: inline code underscores & asterisks preserved in H1 fallback title
            self.assertEqual(item["title"], "Fix __init__ and *args in router")
            # E6: padded "  human:alex  " does NOT grant human-verified; :60 seconds rejected -> fail-closed deferred
            self.assertEqual(item["verification_tier"], "machine-verified")
            self.assertTrue(item["deferred"])
            self.assertFalse(item["runnable"])

    def test_lazy_archive_lookup_1_hop_eviction_and_cycle_safety(self) -> None:
        # 1. Verify archive/ is NOT read at all when active items have no unresolved blocked_by
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-1.md": "---\nid: q-1\nstatus: open\n---\n",
                    "archive/2026-10/q-old.md": "---\nid: q-old\nstatus: done\n---\n",
                },
            )
            read_paths: list[Path] = []
            orig_read = scan.read_frontmatter

            def _tracking_read(path: Path, **kwargs: Any) -> Any:
                read_paths.append(path)
                return orig_read(path, **kwargs)

            with mock.patch.object(scan, "read_frontmatter", side_effect=_tracking_read):
                code, _, _ = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0)
            self.assertFalse(
                any("archive" in p.parts for p in read_paths),
                f"archive/ should be skipped lazily when unneeded, but read: {read_paths}",
            )

        # 2. Verify archived done unblocks (including 1-hop when archived item had evicted blocker),
        #    while archived dropped, dangling, blank, and cyclic blockers fail closed without hanging.
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "archive/2026-10/q-arch-done.md": (
                        "---\nid: q-arch-done\nstatus: done\nblocked_by: [q-evicted-ancient]\n---\n"
                    ),
                    "archive/2026-10/q-arch-drop.md": "---\nid: q-arch-drop\nstatus: dropped\n---\n",
                    "work/q-unblocked.md": "---\nid: q-unblocked\nstatus: open\nblocked_by: [q-arch-done]\n---\n",
                    "work/q-on-dropped.md": "---\nid: q-on-dropped\nstatus: open\nblocked_by: [q-arch-drop]\n---\n",
                    "work/q-dangling.md": "---\nid: q-dangling\nstatus: open\nblocked_by: [q-missing]\n---\n",
                    "work/q-blank-dep.md": '---\nid: q-blank-dep\nstatus: open\nblocked_by: [""]\n---\n',
                    # Cycle A <-> B and upstream dependent X -> A
                    "work/q-cyc-a.md": "---\nid: q-cyc-a\nstatus: done\nblocked_by: [q-cyc-b]\n---\n",
                    "work/q-cyc-b.md": "---\nid: q-cyc-b\nstatus: done\nblocked_by: [q-cyc-a]\n---\n",
                    "work/q-depends-on-cycle.md": "---\nid: q-depends-on-cycle\nstatus: open\nblocked_by: [q-cyc-a]\n---\n",
                },
            )
            code, out, _ = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0)
            by_id = {it["id"]: it for it in json.loads(out)["items"]}

            self.assertTrue(by_id["q-unblocked"]["blockers_satisfied"])
            self.assertTrue(by_id["q-unblocked"]["runnable"])

            for blocked_id in ("q-on-dropped", "q-dangling", "q-blank-dep", "q-depends-on-cycle"):
                self.assertFalse(by_id[blocked_id]["blockers_satisfied"], blocked_id)
                self.assertFalse(by_id[blocked_id]["runnable"], blocked_id)

        # 3. Wave 2 B5: duplicate-ID cycle (q-dup -> q-done -> q-dup) must fail closed to blockers_satisfied = False
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/dup-1.md": "---\nid: q-dup\nstatus: open\nblocked_by: [q-done]\n---\n",
                    "work/dup-2.md": "---\nid: q-dup\nstatus: done\n---\n",
                    "work/q-done.md": "---\nid: q-done\nstatus: done\nblocked_by: [q-dup]\n---\n",
                },
            )
            code, out, err = run_cli_main(scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0, err)
            items = json.loads(out)["items"]
            open_dups = [it for it in items if it["id"] == "q-dup" and it["status"] == "open"]
            self.assertEqual(len(open_dups), 1)
            self.assertFalse(open_dups[0]["blockers_satisfied"])
            self.assertFalse(open_dups[0]["runnable"])


class TestScanCLIFiltersAndRanking(unittest.TestCase):
    """Cover every scan.py CLI filter, exit code, and SPEC.md §5.5 canonical ranking order."""

    def test_all_cli_filters_and_error_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = _materialize_appendix_a(Path(tmp))
            # Add an item with empty capabilities, tags, and default omitted effort (m)
            write_files(
                bundle,
                {
                    "work/q-nocap.md": (
                        "---\n"
                        "id: q-nocap\n"
                        "title: Zero capability task\n"
                        "status: open\n"
                        "priority: p3\n"
                        "tags: [Docs, QuickWin]\n"
                        "---\n"
                    ),
                },
            )

            def _scan_ids(*extra_args: str) -> list[str]:
                code, out, err = run_cli_main(
                    scan.main, [str(bundle), "--json", "--now", APPENDIX_NOW_STR, *extra_args]
                )
                self.assertEqual(code, 0, err)
                return [it["id"] for it in json.loads(out)["items"]]

            # --burn vs --runnable with repeatable and CSV --can
            self.assertEqual(_scan_ids("--burn", "--can", "local-code"), ["q-a7f3"])
            self.assertEqual(
                _scan_ids("--burn", "--can", "local-code,external-research"),
                ["q-a7f3", "q-8c1d"],
            )
            self.assertEqual(
                _scan_ids("--runnable", "--can", "local-code", "--can", "external-research"),
                ["q-a7f3", "q-8c1d", "q-nocap"],
            )
            # --can none matches ONLY items with empty capabilities
            self.assertEqual(_scan_ids("--runnable", "--can", "none"), ["q-nocap"])
            # --human and --stale-claims
            self.assertEqual(_scan_ids("--human"), ["q-5e0c"])
            self.assertEqual(_scan_ids("--stale-claims"), ["q-8c1d"])
            # --status and --priority (CSV + repeatable)
            self.assertEqual(_scan_ids("--status", "needs-human"), ["q-5e0c"])
            self.assertEqual(_scan_ids("--priority", "p0,p3"), ["q-5e0c", "q-nocap"])
            # --max-effort (xs -> q-5e0c; s -> q-5e0c, q-a7f3; m includes omitted-effort q-nocap)
            self.assertEqual(_scan_ids("--max-effort", "s"), ["q-5e0c", "q-a7f3"])
            self.assertIn("q-nocap", _scan_ids("--max-effort", "m"))
            self.assertNotIn("q-9d2e", _scan_ids("--max-effort", "m"))  # effort: l
            # --tag (case-insensitive, conjunctive)
            self.assertEqual(_scan_ids("--tag", "docs", "--tag", "quickwin"), ["q-nocap"])
            # --include-archive & --limit
            self.assertIn("q-19b0", _scan_ids("--include-archive", "--status", "done"))
            self.assertEqual(len(_scan_ids("--limit", "2")), 2)
            self.assertEqual(_scan_ids("--limit", "0"), [])

            # --summary (both JSON and text) and human-readable items output
            code_sum_j, out_sum_j, _ = run_cli_main(
                scan.main, [str(bundle), "--summary", "--json", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_sum_j, 0)
            sum_payload = json.loads(out_sum_j)
            self.assertEqual(sum_payload["summary"]["bundle_count"], 1)
            self.assertEqual(sum_payload["summary"]["active_items"], 6)

            code_sum_t, out_sum_t, _ = run_cli_main(
                scan.main, [str(bundle), "--summary", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_sum_t, 0)
            self.assertIn("Acme API Work Queue", out_sum_t)

            code_txt, out_txt, _ = run_cli_main(
                scan.main, [str(bundle), "--human", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_txt, 0)
            self.assertIn("[OVERDUE]", out_txt)

            # Invalid CLI flag combinations -> exit code 2
            for bad_argv in (
                [str(bundle / "nonexistent")],
                [str(bundle / "index.md")],
                [str(bundle), "--now", "invalid"],
                [str(bundle), "--limit", "-1"],
                [str(bundle), "--max-effort", "xxl"],
                [str(bundle), "--status", "unknown"],
                [str(bundle), "--priority", "p9"],
                [str(bundle), "--can", " , "],
                [str(bundle), "--tag", "  "],
            ):
                with self.subTest(bad_argv=bad_argv):
                    c, _, _ = run_cli_main(scan.main, bad_argv)
                    self.assertEqual(c, 2)

    def test_spec_5_5_canonical_ranking_total_order(self) -> None:
        """Verify SPEC.md §5.5 7-tuple total ordering:
        1. priority_rank -> 2. due_rank -> 3. effort_rank -> 4. created_rank ->
        5. bundle_relpath -> 6. bundle_root -> 7. id."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_a = root / "repo-a" / "queue"
            repo_b = root / "repo-b" / "queue"

            write_files(
                repo_a,
                {
                    "index.md": MINIMAL_INDEX,
                    # 1. p0 wins first
                    "work/01-p0.md": "---\nid: q-p0\nstatus: open\npriority: p0\neffort: xl\n---\n",
                    # 2. Within p1: earlier valid due wins before later due before absent due
                    "work/02-due-early.md": '---\nid: q-due-1\nstatus: open\npriority: p1\ndue: "2026-10-16T00:00:00Z"\neffort: l\n---\n',
                    "work/03-due-late.md": '---\nid: q-due-2\nstatus: open\npriority: p1\ndue: "2026-10-17T00:00:00Z"\neffort: xs\n---\n',
                    # 3. Within p1 and no due: smaller effort wins (xs < m default)
                    "work/04-eff-xs.md": "---\nid: q-eff-xs\nstatus: open\npriority: p1\neffort: xs\n---\n",
                    # 4. Within p1, no due, effort m: earlier valid created.at wins before absent created
                    "work/05-created-early.md": (
                        '---\nid: q-cr-1\nstatus: open\npriority: p1\neffort: m\ncreated: { by: "agent/v1", at: "2026-10-14T08:00:00Z" }\n---\n'
                    ),
                    "work/06-created-late.md": (
                        '---\nid: q-cr-2\nstatus: open\npriority: p1\neffort: m\ncreated: { by: "agent/v1", at: "2026-10-14T09:00:00Z" }\n---\n'
                    ),
                    # 5 & 6. Tie on priority (default p2), due (none), effort (default m), created (none):
                    # SPEC.md §5.5 requires (5) bundle_relpath ASC, then (6) bundle_root ASC, then (7) id ASC.
                    # a-lane/item.md (in repo-a vs repo-b) must sort BEFORE z-lane/item.md (even though q-aaa < q-zzz)!
                    "a-lane/tied.md": "---\nid: q-repo-a-alane\nstatus: open\n---\n",
                    "z-lane/q-aaa.md": "---\nid: q-aaa\nstatus: open\n---\n",
                },
            )
            write_files(
                repo_b,
                {
                    "index.md": MINIMAL_INDEX,
                    "a-lane/tied.md": "---\nid: q-repo-b-alane\nstatus: open\n---\n",
                    "b-lane/q-zzz.md": "---\nid: q-zzz\nstatus: open\n---\n",
                },
            )

            code, out, err = run_cli_main(scan.main, [str(root), "--runnable", "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0, err)
            ranked_ids = [it["id"] for it in json.loads(out)["items"]]

            expected_order = [
                "q-p0",
                "q-due-1",
                "q-due-2",
                "q-eff-xs",
                "q-cr-1",
                "q-cr-2",
                "q-repo-a-alane",  # relpath "a-lane/tied.md", bundle_root ".../repo-a/queue"
                "q-repo-b-alane",  # relpath "a-lane/tied.md", bundle_root ".../repo-b/queue"
                "q-zzz",           # relpath "b-lane/q-zzz.md" < "z-lane/q-aaa.md"
                "q-aaa",           # relpath "z-lane/q-aaa.md"
            ]
            self.assertEqual(ranked_ids, expected_order)


class TestScanMultiRepoDiscoveryAndStdlibFallback(unittest.TestCase):
    """Cover 20+ repo discovery with distractions in <1.0s and pure-stdlib YAML fallback."""

    def test_multi_repo_discovery_ignores_distractions_under_one_second_and_stdlib_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "workspace-farm"
            for idx in range(25):
                repo = parent / f"service-{idx:02d}"
                (repo / ".git").mkdir(parents=True)
                bundle_dir_name = ".queue" if idx == 24 else "queue"
                write_files(
                    repo,
                    {
                        # Distraction docs/index.md (frontmatter without oqf_version)
                        "docs/index.md": "---\ntitle: Developer Docs\n---\n\n# Docs\n",
                        # Distraction OKF v0.3 kb/index.md (must NEVER be matched as OQF!)
                        "kb/index.md": '---\nokf_version: "0.3"\ntitle: Domain KB\n---\n\n# KB\n',
                        "kb/concept.md": "---\ntype: Concept\nstatus: stable\n---\n",
                        # Distraction inside pruned node_modules/
                        "node_modules/fake-pkg/index.md": '---\noqf_version: "0.1"\n---\n',
                        # Real OQF bundle
                        f"{bundle_dir_name}/index.md": f'---\noqf_version: "0.1"\ntitle: Service {idx:02d}\n---\n',
                        f"{bundle_dir_name}/work/q-{idx:02d}a.md": (
                            "---\n"
                            f"id: q-{idx:02d}a\n"
                            f"title: Burn item {idx:02d}\n"
                            "status: open\n"
                            "priority: p2\n"
                            "effort: s\n"
                            "mode: autonomous\n"
                            "capabilities: [local-code]\n"
                            'done_when: ["Unit tests pass"]\n'
                            "---\n"
                        ),
                        f"{bundle_dir_name}/archive/2026-09/q-{idx:02d}-old.md": (
                            f"---\nid: q-{idx:02d}-old\nstatus: done\n---\n"
                        ),
                    },
                )

            t0 = time.perf_counter()
            code, out, err = run_cli_main(
                scan.main,
                [str(parent), "--burn", "--can", "local-code", "--json", "--now", APPENDIX_NOW_STR],
            )
            elapsed = time.perf_counter() - t0

            self.assertEqual(code, 0, err)
            self.assertLess(elapsed, 1.0, f"25-repo scan took {elapsed:.3f}s (expected < 1.0s)")
            payload = json.loads(out)
            self.assertEqual(len(payload["bundles"]), 25)
            self.assertEqual(len(payload["items"]), 25)
            for b in payload["bundles"]:
                self.assertFalse(b["bundle_root"].endswith("/kb"))
                self.assertFalse(b["bundle_root"].endswith("/docs"))
                self.assertNotIn("node_modules", b["bundle_root"])

            # Reloaded scan module without PyYAML in sys.modules
            no_yaml_scan = load_script_without_pyyaml("oqf_scan_no_yaml", SCAN_SCRIPT)
            t1 = time.perf_counter()
            code_ny, out_ny, err_ny = run_cli_main(
                no_yaml_scan.main,
                [str(parent), "--burn", "--can", "local-code", "--json", "--now", APPENDIX_NOW_STR],
            )
            elapsed_no_yaml = time.perf_counter() - t1
            self.assertEqual(code_ny, 0, err_ny)
            self.assertLess(elapsed_no_yaml, 1.0)
            self.assertEqual(json.loads(out_ny), payload)

    def test_runtime_scan_yaml_none_fallback(self) -> None:
        """Monkeypatching `scan.yaml = None` must fall back cleanly to pure-stdlib YAML parsing."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = _materialize_appendix_a(Path(tmp))
            code_ref, out_ref, _ = run_cli_main(
                scan.main, [str(bundle), "--burn", "--can", "local-code", "--json", "--now", APPENDIX_NOW_STR]
            )
            self.assertEqual(code_ref, 0)
            with mock.patch.object(scan, "yaml", None):
                code_patch, out_patch, err_patch = run_cli_main(
                    scan.main,
                    [str(bundle), "--burn", "--can", "local-code", "--json", "--now", APPENDIX_NOW_STR],
                )
                self.assertEqual(code_patch, 0, err_patch)
                self.assertEqual(json.loads(out_patch), json.loads(out_ref))

    def test_wave2_multiline_yaml_and_unpruned_parent_folder_discovery(self) -> None:
        """Wave 2 B3 & E1: multiline YAML parity + `...` rejection in scan.py, and discovery inside parent folders
        named `archive` or `sources`."""
        multiline_yaml = (
            'oqf_version: "0.1"\n'
            "flow_seq: [\n"
            '  "alpha",\n'
            '  "beta"\n'
            "]\n"
            "flow_map: {\n"
            '  by: "human:alex",\n'
            '  at: "2026-10-14T10:15:00Z"\n'
            "}\n"
            'dq_multi: "first\n'
            '  second"\n'
            'dq_escaped_nl: "joined \\\n'
            '  cleanly"\n'
            "sq_multi: 'one\n"
            "  two''s'\n"
            "plain_multi: wrapped first\n"
            "  wrapped second\n"
            "seq_blocks:\n"
            "  - |\n"
            "    lit 1\n"
            "    lit 2\n"
            "explicit_indent: |2\n"
            "    two spaces\n"
            "  zero spaces\n"
        )
        parsed_py = scan.parse_yaml_mapping(multiline_yaml, force_stdlib=False)
        parsed_st = scan.parse_yaml_mapping(multiline_yaml, force_stdlib=True)
        self.assertEqual(parsed_py, parsed_st)
        self.assertEqual(parsed_st["dq_escaped_nl"], "joined cleanly")
        self.assertEqual(parsed_st["plain_multi"], "wrapped first wrapped second")
        self.assertEqual(parsed_st["seq_blocks"], ["lit 1\nlit 2\n"])
        self.assertEqual(parsed_st["explicit_indent"], "  two spaces\nzero spaces\n")

        for stdlib_mode in (False, True):
            with self.subTest(stdlib=stdlib_mode):
                with self.assertRaises(ValueError):
                    scan.parse_yaml_mapping("status: open\n...\ntrailing: bad\n", force_stdlib=stdlib_mode)

        # E1: parent directories named "archive" or "src" + "s" outside bundles must NOT be pruned
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            src_folder_name = "sour" + "ces"
            for group in ("archive", src_folder_name):
                bdir = parent / group / f"svc-{group}" / "queue"
                write_files(
                    bdir,
                    {
                        "index.md": MINIMAL_INDEX,
                        "q-1.md": "---\nid: q-1\nstatus: open\n---\n",
                        "archive/q-closed.md": "---\nid: q-closed\nstatus: done\n---\n",
                    },
                )
            code, out, err = run_cli_main(scan.main, [str(parent), "--json", "--now", APPENDIX_NOW_STR])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(len(payload["bundles"]), 2)
            self.assertEqual(len(payload["items"]), 2)


if __name__ == "__main__":
    unittest.main()
