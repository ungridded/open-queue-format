# SPDX-License-Identifier: MIT
"""Comprehensive conformance, diagnostic-tier, path-sandbox, and YAML parser tests for validate.py."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests import (
    VALIDATE_SCRIPT,
    load_script_module,
    load_script_without_pyyaml,
    run_cli_main,
    write_files,
)

validate = load_script_module("oqf_validate", VALIDATE_SCRIPT)

FIXED_NOW_STR = "2026-10-15T15:00:00Z"
FIXED_NOW = datetime(2026, 10, 15, 15, 0, 0, tzinfo=timezone.utc)
MINIMAL_INDEX = '---\noqf_version: "0.1"\ntitle: Test Queue\n---\n\n# Test Queue\n'


def _run_validator(
    bundle_dir: Path,
    *,
    now: datetime = FIXED_NOW,
    force_stdlib: bool = False,
) -> tuple[Any, list[str]]:
    v = validate.Validator(bundle_dir, now=now, force_stdlib_yaml=force_stdlib)
    v.run()
    return v, [f.code for f in v.findings]


class TestValidateErrorCodes(unittest.TestCase):
    """Cover every conformance Error code (E001-E006, E008, E009) in SPEC.md §10.1 & §10.3."""

    def test_e001_missing_or_invalid_root_index(self) -> None:
        # 1. Missing root index.md
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            bundle.mkdir()
            write_files(bundle, {"item.md": "---\nstatus: open\n---\n"})
            _, codes = _run_validator(bundle)
            self.assertIn("E001", codes)

        # 2. Root index.md without frontmatter and with leading UTF-8 BOM
        for raw_index in (
            "# Plain index without frontmatter\n",
            b"\xef\xbb\xbf---\noqf_version: \"0.1\"\n---\n",
        ):
            with tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp) / "queue"
                write_files(bundle, {"index.md": raw_index})
                _, codes = _run_validator(bundle)
                self.assertIn("E001", codes)

        # 3. Missing, blank, or unquoted non-string oqf_version
        for bad_fm in (
            "---\ntitle: Missing version\n---\n",
            '---\noqf_version: ""\n---\n',
            "---\noqf_version: null\n---\n",
            "---\noqf_version: 0.1\n---\n",
        ):
            with tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp) / "queue"
                write_files(bundle, {"index.md": bad_fm})
                _, codes = _run_validator(bundle)
                self.assertIn("E001", codes)

    def test_e002_unclosed_non_mapping_invalid_yaml_and_invalid_utf8(self) -> None:
        bad_items: list[tuple[str, str | bytes]] = [
            ("unclosed", "---\nstatus: open\n# missing closing delimiter\n"),
            ("empty_null", "---\n---\n"),
            ("comment_only", "---\n# only comment\n---\n"),
            ("sequence_root", "---\n- status\n- open\n---\n"),
            ("scalar_root", "---\njust a string\n---\n"),
            ("tab_indent", "---\nclaim:\n\tby: agent/v1\n---\n"),
            ("bad_utf8", b"---\nstatus: open\ntitle: \xff\xfe\n---\n"),
        ]
        for label, content in bad_items:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp) / "queue"
                write_files(bundle, {"index.md": MINIMAL_INDEX, "bad.md": content})
                for stdlib_mode in (False, True):
                    _, codes = _run_validator(bundle, force_stdlib=stdlib_mode)
                    self.assertIn("E002", codes)

    def test_e003_duplicate_yaml_keys_top_level_and_nested(self) -> None:
        dup_cases = [
            "---\nstatus: open\npriority: p1\npriority: p2\n---\n",
            '---\nstatus: open\nclaim:\n  by: agent/v1\n  expires_at: "2026-10-15T16:00:00Z"\n  by: agent/v2\n---\n',
            '---\nstatus: open\ncreated: { by: "human:alex", by: "human:sam" }\n---\n',
        ]
        for idx, content in enumerate(dup_cases):
            with self.subTest(case=idx), tempfile.TemporaryDirectory() as tmp:
                bundle = Path(tmp) / "queue"
                write_files(bundle, {"index.md": MINIMAL_INDEX, "dup.md": content})
                for stdlib_mode in (False, True):
                    _, codes = _run_validator(bundle, force_stdlib=stdlib_mode)
                    self.assertIn("E003", codes)

    def test_e004_subdirectory_index_frontmatter_forbidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/index.md": "---\ntitle: Subdir Index\n---\n\n# Work\n",
                    "research/index.md": "# Clean Frontmatter-Free Subdir Index\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("E004", codes)
            e004_paths = [f.path for f in v.findings if f.code == "E004"]
            self.assertEqual(e004_paths, ["work/index.md"])

    def test_e005_log_headings_require_valid_iso_dates_outside_code_fences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "log.md": (
                        "# Completion Log\n\n"
                        "## 2026-10-15\n\n"
                        "- **Done** `q-1`: ok\n\n"
                        "```markdown\n"
                        "## Not A Date Inside Fence\n"
                        "```\n\n"
                        "## 2026-02-30\n\n"
                        "## October 2026\n"
                    ),
                },
            )
            v, codes = _run_validator(bundle)
            self.assertEqual(codes.count("E005"), 2)
            lines = [f.line for f in v.findings if f.code == "E005"]
            self.assertEqual(lines, [11, 13])

    def test_e006_triage_and_log_forbid_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "triage.md": "---\ntitle: Triage\n---\n\n- [ ] Note\n",
                    "log.md": "---\ntitle: Log\n---\n\n## 2026-10-15\n\n- Entry\n",
                },
            )
            v, _ = _run_validator(bundle)
            e006_paths = sorted(f.path for f in v.findings if f.code == "E006")
            self.assertEqual(e006_paths, ["log.md", "triage.md"])

    def test_e008_duplicate_effective_id_across_active_and_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-a7f3-first.md": "---\nid: q-a7f3\nstatus: open\n---\n",
                    "archive/2026-10/q-a7f3.md": "---\nstatus: done\n---\n",
                },
            )
            _, codes = _run_validator(bundle)
            self.assertIn("E008", codes)

    def test_e009_blocked_by_cycles_self_loop_2_node_and_3_node(self) -> None:
        # Self-loop
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-self.md": "---\nid: q-self\nstatus: open\nblocked_by: [q-self]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("E009", codes)
            self.assertTrue(any("q-self -> q-self" in f.message for f in v.findings if f.code == "E009"))

        # 2-node cycle
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-a.md": "---\nid: q-a\nstatus: open\nblocked_by: [q-b]\n---\n",
                    "q-b.md": "---\nid: q-b\nstatus: open\nblocked_by: [q-a]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("E009", codes)
            self.assertEqual(codes.count("E009"), 1)
            self.assertTrue(any("q-a -> q-b -> q-a" in f.message for f in v.findings if f.code == "E009"))

        # 3-node cycle (including an archived participant)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-1.md": "---\nid: q-1\nstatus: open\nblocked_by: [q-2]\n---\n",
                    "work/q-2.md": "---\nid: q-2\nstatus: open\nblocked_by: [q-3]\n---\n",
                    "archive/2026-10/q-3.md": "---\nid: q-3\nstatus: done\nblocked_by: [q-1]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("E009", codes)
            self.assertEqual(codes.count("E009"), 1)
            self.assertTrue(
                any("q-1 -> q-2 -> q-3 -> q-1" in f.message for f in v.findings if f.code == "E009")
            )

    def test_e009_numeric_coerced_blocked_by_cycles_and_resolution(self) -> None:
        """Wave 2 B4: unquoted numeric/boolean IDs in blocked_by coerce per §10.2 and trigger E009 on cycles."""
        # Self-loop through unquoted int id: 1920 and blocked_by: [1920]
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "1920.md": "---\nid: 1920\nstatus: open\nblocked_by: [1920]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("E009", codes)
            self.assertIn("W115", codes)
            self.assertNotIn("W108", codes)
            self.assertTrue(any("1920 -> 1920" in f.message for f in v.findings if f.code == "E009"))

        # Non-cyclic coerced numeric prerequisite id: 1920 (done) satisfies blocked_by: [1920] -> W111 on missing start_from
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "1920.md": "---\nid: 1920\nstatus: done\n---\n",
                    "q-dep.md": "---\nid: q-dep\nstatus: open\nblocked_by: [1920]\nstart_from: [missing.py]\n---\n",
                },
            )
            _, codes = _run_validator(bundle)
            self.assertNotIn("E009", codes)
            self.assertIn("W115", codes)
            self.assertIn("W111", codes)


class TestValidateWarningAndInfoCodes(unittest.TestCase):
    """Cover every Warning (W101-W117) and Info (I201-I205) diagnostic code."""

    def test_w101_w102_timestamps_and_date_only_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    # full-date on handoff updated_at -> W102
                    "handoff.md": '---\nupdated_at: "2026-10-15"\n---\n\n# Handoff\n',
                    # naive timestamp -> W101; expires_at <= at -> W101
                    "q-bad-ts.md": (
                        "---\n"
                        "id: q-bad-ts\n"
                        "status: open\n"
                        'not_before: "2026-10-15T14:00:00"\n'
                        "claim:\n"
                        "  by: agent/coder-v1\n"
                        '  at: "2026-10-15T16:00:00Z"\n'
                        '  expires_at: "2026-10-15T15:30:00Z"\n'
                        "---\n"
                    ),
                    # full-date on event/lease timestamps -> W102, while due/not_before allow full-date cleanly
                    "q-date-only.md": (
                        "---\n"
                        "id: q-date-only\n"
                        "status: done\n"
                        'not_before: "2026-10-14"\n'
                        'due: "2026-10-20"\n'
                        'created: { by: "human:alex", at: "2026-10-14" }\n'
                        'resolved: { by: "agent/v1", at: "2026-10-15" }\n'
                        "verified:\n"
                        '  - { by: "process:ci", at: "2026-10-15" }\n'
                        "---\n"
                    ),
                },
            )
            v, codes = _run_validator(bundle)
            self.assertGreaterEqual(codes.count("W101"), 2)
            # handoff.updated_at, created.at, resolved.at, verified[0].at -> 4 W102 warnings (none for due/not_before)
            w102_msgs = [f.message for f in v.findings if f.code == "W102"]
            self.assertEqual(len(w102_msgs), 4)
            self.assertFalse(any("not_before" in m or "due" in m for m in w102_msgs))

    def test_w103_actor_grammar_and_w104_submapping_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": '---\noqf_version: "0.1"\ncapabilities: [not-a-dict]\n---\n',
                    "handoff.md": '---\nupdated_by: "not an actor"\n---\n',
                    "q-actors.md": (
                        "---\n"
                        "id: q-actors\n"
                        "status: done\n"
                        'created: { by: "PlainName", at: "2026-10-15T10:00:00Z" }\n'
                        'resolved: { by: "HUMAN:bad", at: "2026-10-15T12:00:00Z" }\n'
                        "verified:\n"
                        '  - { by: "human:has space", at: "2026-10-15T13:00:00Z" }\n'
                        "---\n"
                    ),
                    "q-shapes.md": (
                        "---\n"
                        "id: q-shapes\n"
                        "status: open\n"
                        "claim:\n"
                        '  by: "invalid_actor"\n'
                        "created: {}\n"
                        "resolved: not-a-dict\n"
                        "verified:\n"
                        "  - not-a-mapping\n"
                        '  - { by: "process:pytest" }\n'
                        "---\n"
                    ),
                },
            )
            _, codes = _run_validator(bundle)
            self.assertGreaterEqual(codes.count("W103"), 5)
            self.assertGreaterEqual(codes.count("W104"), 5)

    def test_w105_unknown_enums_and_capability_slugs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": '---\noqf_version: "0.1"\ncapabilities:\n  Bad_Slug: Invalid uppercase\n---\n',
                    "q-enums.md": (
                        "---\n"
                        "id: q-enums\n"
                        "status: in-progress\n"
                        "priority: urgent\n"
                        "effort: huge\n"
                        "mode: semi-auto\n"
                        "capabilities: [Bad/Cap]\n"
                        "---\n"
                    ),
                },
            )
            _, codes = _run_validator(bundle)
            self.assertEqual(codes.count("W105"), 6)

    def test_w106_id_grammar_filename_divergence_and_case_near_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-1111-mismatch.md": "---\nid: q-2222\nstatus: open\n---\n",
                    "work/q-case.md": "---\nid: q-case\nstatus: open\n---\n",
                    "research/q-CASE.md": "---\nid: q-CASE\nstatus: open\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("W106", codes)
            msgs = "\n".join(f.message for f in v.findings if f.code == "W106")
            self.assertIn("does not match filename", msgs)
            self.assertIn("does not match ^[a-z0-9]", msgs)
            self.assertIn("differs only by ASCII case", msgs)

    def test_w107_expired_claim_residual_terminal_claim_and_non_terminal_resolved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-expired.md": (
                        "---\n"
                        "id: q-expired\n"
                        "status: open\n"
                        "claim:\n"
                        "  by: agent/v1\n"
                        '  at: "2026-10-15T12:00:00Z"\n'
                        '  expires_at: "2026-10-15T14:00:00Z"\n'
                        'resolved: { by: "agent/v1", at: "2026-10-15T13:00:00Z" }\n'
                        "---\n"
                    ),
                    "q-done-claim.md": (
                        "---\n"
                        "id: q-done-claim\n"
                        "status: done\n"
                        "claim:\n"
                        "  by: agent/v1\n"
                        '  expires_at: "2026-10-15T16:00:00Z"\n'
                        "---\n"
                    ),
                },
            )
            _, codes = _run_validator(bundle)
            self.assertEqual(codes.count("W107"), 3)

    def test_w108_and_i202_dependencies_and_superseded_by_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-drop.md": "---\nid: q-drop\nstatus: dropped\n---\n",
                    # Active open item with dangling + dropped + non-string blocked_by & invalid superseded_by
                    "q-active.md": (
                        "---\n"
                        "id: q-active\n"
                        "status: open\n"
                        "blocked_by:\n"
                        "  - q-missing\n"
                        "  - q-drop\n"
                        "  - [nested]\n"
                        "superseded_by: q-drop\n"
                        "---\n"
                    ),
                    # status: blocked with blocked_by but no blocked_reason -> W108
                    "q-blk.md": "---\nid: q-blk\nstatus: blocked\nblocked_by: [q-drop]\n---\n",
                    # Archived done item with dangling blocked_by -> I202 (NOT W108)
                    "archive/q-arch.md": "---\nid: q-arch\nstatus: done\nblocked_by: [q-evicted]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("W108", codes)
            self.assertIn("I202", codes)
            arch_findings = [f.code for f in v.findings if f.path == "archive/q-arch.md"]
            self.assertEqual(arch_findings, ["I202"])

    def test_spec_5_1_terminal_dropped_dangling_superseded_by_must_not_warn(self) -> None:
        """SPEC.md §5.1: Validators MUST NOT emit a dangling-ID warning on terminal (done or dropped)
        or archived items when superseded_by names an id no longer present on disk (at most Info)."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-old.md": "---\nid: q-old\nstatus: dropped\nsuperseded_by: q-evicted-replacement\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            warnings = [f for f in v.findings if f.level == "warning"]
            self.assertEqual(warnings, [], f"Expected zero warnings per SPEC.md §5.1, got {warnings}")
            self.assertIn("I202", codes)

    def test_w109_w110_w111_w112_deliverables_context_and_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repo"
            (ws / ".git").mkdir(parents=True)
            bundle = ws / "queue"
            write_files(
                ws,
                {
                    "queue/index.md": MINIMAL_INDEX,
                    # W109: mode: autonomous without done_when; W111: missing start_from; W112: broken links
                    "queue/q-auto.md": (
                        "---\n"
                        "id: q-auto\n"
                        "status: open\n"
                        "mode: autonomous\n"
                        "start_from: [src/missing_input.py]\n"
                        "---\n\n"
                        "Broken [inline](missing_doc.md) and [ref link][broken-ref].\n\n"
                        "[broken-ref]: also_missing.md\n"
                        "[unused-ref]: unused_missing.md\n"
                    ),
                    # W110: active status: done missing local deliver_to & outputs
                    "queue/q-done.md": (
                        "---\n"
                        "id: q-done\n"
                        "status: done\n"
                        "deliver_to: [src/missing_out.py]\n"
                        "outputs: [tests/missing_test.py]\n"
                        "---\n"
                    ),
                    # I202 (not W111/W110): triage item missing start_from & archived done missing deliver_to
                    "queue/q-triage.md": "---\nid: q-triage\nstatus: triage\nstart_from: [src/future.py]\n---\n",
                    "queue/archive/q-old.md": "---\nid: q-old\nstatus: done\ndeliver_to: [src/refactored.py]\n---\n",
                },
            )
            v, codes = _run_validator(bundle)
            self.assertIn("W109", codes)
            self.assertEqual(codes.count("W110"), 2)
            self.assertEqual(codes.count("W111"), 1)
            self.assertEqual(codes.count("W112"), 3)
            i202_paths = sorted(f.path for f in v.findings if f.code == "I202")
            self.assertEqual(i202_paths, ["archive/q-old.md", "q-triage.md"])

    def test_w114_w115_w116_w117_and_i201_i203_i204_i205(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            # Generate 21 active terminal items for W117, oversized handoff & triage, etc.
            files: dict[str, str] = {
                "index.md": (
                    "---\n"
                    'oqf_version: "0.1"\n'
                    'license: "MIT OR"\n'
                    "capabilities:\n"
                    "  local-code: 123\n"
                    "x-custom-bundle: allowed\n"
                    "unprefixed_bundle_key: info-only\n"
                    "---\n"
                ),
                # W117 (>150 lines) + W116 (focus nonexistent and terminal)
                "handoff.md": (
                    "---\n"
                    'updated_at: "2026-10-15T14:00:00Z"\n'
                    "updated_by: agent/v1\n"
                    "focus: [q-nonexistent, q-done-01]\n"
                    "---\n"
                    + "\n".join(f"- line {i}" for i in range(155))
                    + "\n"
                ),
                # W117 (>50 open bullets; checked [x] and fenced bullets ignored)
                "triage.md": (
                    "# Triage\n\n"
                    "- [x] Already checked\n"
                    "- [X] Also checked\n"
                    "```\n"
                    + "\n".join(f"- [ ] fenced {i}" for i in range(20))
                    + "\n```\n"
                    + "\n".join(f"- [ ] open bullet {i}" for i in range(51))
                    + "\n"
                ),
                # W116 duplicate and out-of-order log dates
                "log.md": "# Log\n\n## 2026-10-14\n\n- a\n\n## 2026-10-14\n\n- b\n\n## 2026-10-15\n\n- c\n",
                # W114: subdir handoff.md, subdir triage.md, non-item .md files, open item in archive/
                "work/handoff.md": "# Subdir handoff\n",
                "work/triage.md": "- [ ] Subdir triage\n",
                "NOTES.md": "# Auxiliary doc without frontmatter\n",
                "blank-status.md": "---\ntitle: Blank status\nstatus: \"\"\n---\n",
                "archive/q-not-closed.md": "---\nid: q-not-closed\nstatus: open\n---\n",
                # W115 lookalikes/promotions + I201 overdue + I203 unknown key + I204 stale verified + I205 undeclared cap
                "work/412.md": (
                    "---\n"
                    "id: 412\n"
                    "title: true\n"
                    "status: open\n"
                    'due: "2026-10-15T12:00:00Z"\n'
                    "tags: single-tag\n"
                    "capabilities: [undeclared-cap, \"\"]\n"
                    'resolved: { by: "agent/v1", at: "2026-10-15T14:00:00Z", summary: 99 }\n'
                    "verified:\n"
                    '  by: "process:ci"\n'
                    '  at: "2026-10-15T13:00:00Z"\n'
                    "  note: 42\n"
                    "custom_key: triggers-i203\n"
                    "x-ext-key: silent\n"
                    "---\n"
                ),
            }
            for idx in range(1, 22):
                iid = f"q-done-{idx:02d}"
                files[f"done/{iid}.md"] = f"---\nid: {iid}\nstatus: done\n---\n"
            write_files(bundle, files)

            v, codes = _run_validator(bundle)
            for expected in ("W114", "W115", "W116", "W117", "I201", "I203", "I204", "I205"):
                self.assertIn(expected, codes, f"Expected diagnostic {expected} in {codes}")
            # x-* extension keys must NEVER emit I203
            i203_msgs = "\n".join(f.message for f in v.findings if f.code == "I203")
            self.assertNotIn("x-custom-bundle", i203_msgs)
            self.assertNotIn("x-ext-key", i203_msgs)
            # W117 emitted for handoff.md, triage.md, and >20 active terminal items
            self.assertEqual(codes.count("W117"), 3)

    def test_triage_checked_multi_space_bullets_and_thematic_breaks_not_counted(self) -> None:
        """Wave 2 E2: `-  [x]` checked bullets and `- - -` / `* * *` thematic breaks must not count as open bullets."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            triage_lines = ["# Triage Inbox", ""]
            # 50 open top-level bullets (at exact ceiling 50 -> no W117), plus nested sub-bullets
            for idx in range(50):
                triage_lines.append(f"- [ ] Open item {idx}")
                if idx == 0:
                    triage_lines.append("  - [ ] Nested sub-bullet not counted as top-level")
            # Add multi-space checked items and thematic breaks that MUST NOT push count over 50
            triage_lines.extend(
                [
                    "-  [x] Checked with two spaces",
                    "-   [X] Checked with three spaces",
                    "+ \t[x] Checked with tab",
                    "- - -",
                    "* * *",
                    "---",
                ]
            )
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "triage.md": "\n".join(triage_lines) + "\n",
                },
            )
            _, codes = _run_validator(bundle)
            self.assertNotIn("W117", codes)

            # Adding a 51st top-level open bullet triggers W117
            triage_lines.append("- [ ] Open item 50")
            write_files(bundle, {"triage.md": "\n".join(triage_lines) + "\n"})
            _, codes_over = _run_validator(bundle)
            self.assertIn("W117", codes_over)


class TestValidateWorkspacePathsAndSandbox(unittest.TestCase):
    """Cover SPEC.md §7 workspace_root precedence, literal POSIX frontmatter paths, body links, and symlinks."""

    def test_workspace_root_precedence_git_dir_worktree_file_explicit_and_invalid_fallback(self) -> None:
        # 1. Nearest .git directory
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            bundle = repo / "queue"
            write_files(bundle, {"index.md": MINIMAL_INDEX})
            v, _ = _run_validator(bundle)
            self.assertEqual(v.workspace_root, repo.resolve())

        # 2. Nearest .git worktree file (not a directory)
        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp) / "worktree"
            bundle = wt / "queue"
            write_files(
                wt,
                {
                    ".git": "gitdir: /tmp/fake-gitdir\n",
                    "queue/index.md": MINIMAL_INDEX,
                },
            )
            v, _ = _run_validator(bundle)
            self.assertEqual(v.workspace_root, wt.resolve())

        # 3. Explicit workspace_root in index.md overrides enclosing .git root
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp) / "outer"
            (outer / ".git").mkdir(parents=True)
            sub_ws = outer / "packages" / "svc"
            bundle = sub_ws / "queue"
            write_files(
                bundle,
                {"index.md": '---\noqf_version: "0.1"\nworkspace_root: ".."\n---\n'},
            )
            v, codes = _run_validator(bundle)
            self.assertEqual(v.workspace_root, sub_ws.resolve())
            self.assertNotIn("W113", codes)

        # 4. Invalid workspace_root warns W113 and falls back directly to <bundle_root> (ignoring .git!)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / ".git").mkdir(parents=True)
            (Path(tmp) / "sibling").mkdir(parents=True)
            bundle = repo / "queue"
            write_files(
                bundle,
                {"index.md": '---\noqf_version: "0.1"\nworkspace_root: "../../sibling"\n---\n'},
            )
            v, codes = _run_validator(bundle)
            self.assertIn("W113", codes)
            self.assertEqual(v.workspace_root, bundle.resolve())

        # 5. Standalone bundle with no .git ancestor falls back to <bundle_root>
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "standalone-queue"
            write_files(bundle, {"index.md": MINIMAL_INDEX})
            v, _ = _run_validator(bundle)
            self.assertEqual(v.workspace_root, bundle.resolve())

    def test_literal_posix_frontmatter_paths_vs_commonmark_links_and_code_fences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repo"
            (ws / ".git").mkdir(parents=True)
            write_files(
                ws,
                {
                    "src/app/[slug]/page.tsx": "export default function Page() {}\n",
                    ".github/workflows/ci.yml": "name: ci\n",
                    "docs/my report.md": "# Report\n",
                    "queue/index.md": MINIMAL_INDEX,
                    "queue/item.md.tmpl": "---\nstatus: {{STATUS}}\n---\n",
                    "queue/.oqf-local.yaml": "capabilities: [local-code]\n",
                    "queue/.hidden/ignored.md": "---\n# unclosed dot-path must be ignored\n",
                    "queue/shared.txt": "asset\n",
                    "queue/work/q-paths.md": (
                        "---\n"
                        "id: q-paths\n"
                        "status: done\n"
                        "start_from:\n"
                        "  - src/app/[slug]/page.tsx\n"
                        "  - /src/app/[slug]/page.tsx\n"
                        "  - ../shared.txt\n"
                        "  - .github/workflows/ci.yml\n"
                        "  - https://example.com/spec#sec-1\n"
                        "deliver_to:\n"
                        "  - src/app/[slug]/page.tsx\n"
                        "outputs:\n"
                        "  - ./q-paths.md\n"
                        "---\n\n"
                        "# Valid Links & Ignored Code Spans\n\n"
                        "- Decoded space + query + fragment: [report](../../docs/my%20report.md?raw=1#top)\n"
                        "- Root-relative bundle link: [self](/work/q-paths.md#section)\n"
                        "- Pure fragment: [top](#valid-links--ignored-code-spans)\n"
                        "- Non-CommonMark wikilink ignored: [[does/not/exist]]\n"
                        "- Inline code span ignored: `[bad](missing_inline.md)`\n\n"
                        "```markdown\n"
                        "[fenced bad](missing_fenced.md)\n"
                        "```\n\n"
                        "~~~markdown\n"
                        "[tilde bad](missing_tilde.md)\n"
                        "~~~\n\n"
                        "    [indented bad](missing_indented.md)\n"
                    ),
                },
            )
            v, _ = _run_validator(ws / "queue")
            self.assertEqual(v.findings, [])

    def test_path_traversal_symlink_escape_and_directory_symlink_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside_secret.txt"
            outside.write_text("secret\n", encoding="utf-8")

            ws = root / "repo"
            (ws / ".git").mkdir(parents=True)
            bundle = ws / "queue"
            write_files(
                ws,
                {
                    "queue/index.md": MINIMAL_INDEX,
                    "queue/work/q-escape.md": (
                        "---\n"
                        "id: q-escape\n"
                        "status: open\n"
                        "start_from: [../../../outside_secret.txt, escape_link.txt]\n"
                        "deliver_to: [../../../escape_out.txt]\n"
                        "---\n\n"
                        "Body traversal [leak](../../../outside_secret.txt) and [sym](../../escape_link.txt).\n"
                    ),
                },
            )
            # Symlink inside workspace escaping workspace_root
            os.symlink(outside, ws / "escape_link.txt")
            # Symlink inside bundle escaping bundle_root
            os.symlink(outside, bundle / "escaped_item.md")
            # Directory symlink cycle inside bundle_root (queue/work/loop -> queue)
            os.symlink(bundle, bundle / "work" / "loop")

            v, codes = _run_validator(bundle)
            # Must not hang on work/loop and must emit W113 for every escape!
            self.assertGreaterEqual(codes.count("W113"), 6)
            self.assertEqual([f for f in v.findings if f.level == "error"], [])

    def test_asset_symlinks_inside_workspace_root_allowed_vs_outside_workspace_root_warned(self) -> None:
        """Wave 2 E7: non-.md asset symlinks resolving inside <workspace_root> pass --strict without W113,
        while non-.md asset symlinks escaping <workspace_root> emit W113."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_tmpl = root / "outside.tmpl"
            outside_tmpl.write_text("---\nstatus: open\n---\n", encoding="utf-8")

            ws = root / "repo"
            (ws / ".git").mkdir(parents=True)
            bundle = ws / "queue"
            write_files(
                ws,
                {
                    "shared/item.md.tmpl": "---\nstatus: {{PLACEHOLDER}}\n---\n",
                    "queue/index.md": MINIMAL_INDEX,
                    "queue/q-1.md": "---\nid: q-1\nstatus: open\n---\n",
                },
            )
            # Non-.md asset symlink pointing outside <bundle_root> but inside <workspace_root> -> valid (0 warnings)
            os.symlink(ws / "shared" / "item.md.tmpl", bundle / "item.md.tmpl")
            v_ok, codes_ok = _run_validator(bundle)
            self.assertEqual(v_ok.findings, [], f"Expected 0 findings for in-workspace asset symlink, got {codes_ok}")

            # Non-.md asset symlink escaping <workspace_root> -> emits W113
            os.symlink(outside_tmpl, bundle / "escaped.tmpl")
            _, codes_esc = _run_validator(bundle)
            self.assertIn("W113", codes_esc)


class TestValidateCLIAndYAMLBackends(unittest.TestCase):
    """Cover CLI exit codes (0, 1, 2), default ./queue discovery, --json output, and PyYAML/stdlib parity."""

    def test_cli_exit_codes_default_queue_and_json_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            bundle = ws / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "q-ok.md": '---\nid: q-ok\nstatus: open\ndue: "2026-10-15T10:00:00Z"\n---\n',
                },
            )

            # Default ./queue discovery (with Info finding I201 overdue) -> exit 0 even with --strict!
            old_cwd = Path.cwd()
            try:
                os.chdir(ws)
                code, out, err = run_cli_main(validate.main, ["--strict", "--json", "--now", FIXED_NOW_STR])
            finally:
                os.chdir(old_cwd)

            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(
                set(payload.keys()),
                {
                    "bundle",
                    "workspace_root",
                    "oqf_version",
                    "conformant",
                    "files_checked",
                    "items_checked",
                    "errors",
                    "warnings",
                    "info",
                    "findings",
                },
            )
            self.assertTrue(payload["conformant"])
            self.assertEqual(payload["oqf_version"], "0.1")
            self.assertEqual(payload["errors"], 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["info"], 1)

            # Add a warning (NOTES.md non-item file): exit 0 without --strict, exit 1 with --strict
            write_files(bundle, {"NOTES.md": "# Plain note\n"})
            code_relaxed, _, _ = run_cli_main(validate.main, [str(bundle), "--now", FIXED_NOW_STR])
            code_strict, _, _ = run_cli_main(validate.main, [str(bundle), "--strict", "--now", FIXED_NOW_STR])
            self.assertEqual(code_relaxed, 0)
            self.assertEqual(code_strict, 1)

            # Add a conformance error (triage.md with frontmatter): exit 1 even without --strict
            write_files(bundle, {"triage.md": "---\nbad: true\n---\n"})
            code_err, out_err, _ = run_cli_main(validate.main, [str(bundle), "--json", "--now", FIXED_NOW_STR])
            self.assertEqual(code_err, 1)
            self.assertFalse(json.loads(out_err)["conformant"])

            # CLI exit 2: bad path, file path, bad --now, missing default ./queue
            code_missing, _, _ = run_cli_main(validate.main, [str(ws / "does-not-exist")])
            code_file, _, _ = run_cli_main(validate.main, [str(bundle / "index.md")])
            code_bad_now, _, _ = run_cli_main(validate.main, [str(bundle), "--now", "not-a-timestamp"])
            self.assertEqual(code_missing, 2)
            self.assertEqual(code_file, 2)
            self.assertEqual(code_bad_now, 2)

            empty_dir = ws / "empty"
            empty_dir.mkdir()
            old_cwd = Path.cwd()
            try:
                os.chdir(empty_dir)
                code_no_default, _, _ = run_cli_main(validate.main, [])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code_no_default, 2)

    def test_pyyaml_and_stdlib_yaml_parser_parity_and_fallback(self) -> None:
        complex_yaml = (
            'oqf_version: "0.1"\n'
            "unquoted_yes: yes\n"
            "bool_true: TRUE\n"
            "octal_val: 0o17\n"
            "hex_val: 0x1a\n"
            "float_inf: .inf\n"
            "neg_inf: -.Inf\n"
            "nan_val: .NaN\n"
            'escaped: "line1\\nline2\\t\\u0041"\n'
            "single_q: 'it''s fine'\n"
            "literal_block: |-\n"
            "  alpha\n"
            "  beta\n"
            "folded_block: >\n"
            "  first\n"
            "  second\n"
            "flow_map: { by: agent/v1, tags: [a, b] }\n"
            "events:\n"
            '  - by: "human:alex"\n'
            '    at: "2026-10-15T15:00:00Z"\n'
        )
        parsed_py = validate.parse_yaml_mapping(complex_yaml, force_stdlib=False)
        parsed_st = validate.parse_yaml_mapping(complex_yaml, force_stdlib=True)

        self.assertTrue(math.isnan(parsed_py.pop("nan_val")))
        self.assertTrue(math.isnan(parsed_st.pop("nan_val")))
        self.assertEqual(parsed_py, parsed_st)
        self.assertEqual(parsed_st["unquoted_yes"], "yes")
        self.assertIs(parsed_st["bool_true"], True)
        self.assertEqual(parsed_st["octal_val"], 15)
        self.assertEqual(parsed_st["hex_val"], 26)
        self.assertEqual(parsed_st["escaped"], "line1\nline2\tA")
        self.assertEqual(parsed_st["single_q"], "it's fine")
        self.assertEqual(parsed_st["literal_block"], "alpha\nbeta")

        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-19b0.md": (
                        "---\n"
                        "id: q-19b0\n"
                        "status: open\n"
                        "mode: autonomous\n"
                        "capabilities: [local-code]\n"
                        "done_when:\n"
                        '  - "Tests pass"\n'
                        "---\n"
                    ),
                },
            )
            # Reloaded module when `import yaml` is unavailable in sys.modules
            no_yaml_mod = load_script_without_pyyaml("oqf_validate_no_yaml", VALIDATE_SCRIPT)
            code_reload, out_reload, _ = run_cli_main(
                no_yaml_mod.main, [str(bundle), "--strict", "--json", "--now", FIXED_NOW_STR]
            )
            self.assertEqual(code_reload, 0)
            self.assertTrue(json.loads(out_reload)["conformant"])

    def test_runtime_validate_yaml_none_fallback(self) -> None:
        """Monkeypatching `validate.yaml = None` must trigger pure-stdlib YAML parsing."""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "queue"
            write_files(
                bundle,
                {
                    "index.md": MINIMAL_INDEX,
                    "work/q-19b0.md": '---\nid: q-19b0\nstatus: open\nmode: autonomous\ndone_when: ["Tests pass"]\n---\n',
                },
            )
            self.assertTrue(
                hasattr(validate, "yaml"),
                "validate.py should expose `yaml` module attribute so `validate.yaml = None` forces stdlib fallback",
            )
            with mock.patch.object(validate, "yaml", None), mock.patch.object(
                validate,
                "_StdlibYAMLBlockParser",
                wraps=validate._StdlibYAMLBlockParser,
            ) as spy_stdlib:
                code_patch, out_patch, _ = run_cli_main(
                    validate.main, [str(bundle), "--strict", "--json", "--now", FIXED_NOW_STR]
                )
                self.assertEqual(code_patch, 0)
                self.assertTrue(json.loads(out_patch)["conformant"])
                self.assertGreater(spy_stdlib.call_count, 0)

    def test_wave2_multiline_yaml_constructs_and_doc_end_rejection(self) -> None:
        """Wave 2 B3: multiline flow collections, multiline quotes, sequence block scalars, |2 indentation,
        multiline plain scalars, and `...` trailing-content rejection match between PyYAML and force_stdlib=True."""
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
            "    lit line 1\n"
            "    lit line 2\n"
            "  - >-\n"
            "    fold 1\n"
            "    fold 2\n"
            "explicit_indent: |2\n"
            "    indented two extra\n"
            "\n"
            "  base\n"
            "folded_more_indented: >\n"
            "  intro\n"
            "    code_line\n"
            "  outro\n"
            "nested_seq:\n"
            "  - - cell1\n"
            "    - cell2\n"
        )
        parsed_py = validate.parse_yaml_mapping(multiline_yaml, force_stdlib=False)
        parsed_st = validate.parse_yaml_mapping(multiline_yaml, force_stdlib=True)
        self.assertEqual(parsed_py, parsed_st)
        self.assertEqual(parsed_st["flow_seq"], ["alpha", "beta"])
        self.assertEqual(parsed_st["dq_multi"], "first second")
        self.assertEqual(parsed_st["dq_escaped_nl"], "joined cleanly")
        self.assertEqual(parsed_st["sq_multi"], "one two's")
        self.assertEqual(parsed_st["plain_multi"], "wrapped first wrapped second")
        self.assertEqual(parsed_st["seq_blocks"], ["lit line 1\nlit line 2\n", "fold 1 fold 2"])
        self.assertEqual(parsed_st["explicit_indent"], "  indented two extra\n\nbase\n")
        self.assertEqual(parsed_st["folded_more_indented"], "intro\n  code_line\noutro\n")
        self.assertEqual(parsed_st["nested_seq"], [["cell1", "cell2"]])

        # Trailing content or duplicate keys after `...` before closing `---` must be rejected in both modes
        trailing_after_dots = "status: open\n...\nstatus: done\ninvalid: [unclosed\n"
        for stdlib_mode in (False, True):
            with self.subTest(stdlib=stdlib_mode):
                with self.assertRaises(validate.YAMLParseError):
                    validate.parse_yaml_mapping(trailing_after_dots, force_stdlib=stdlib_mode)
                with tempfile.TemporaryDirectory() as tmp:
                    bundle = Path(tmp) / "queue"
                    write_files(
                        bundle,
                        {
                            "index.md": MINIMAL_INDEX,
                            "bad-dots.md": f"---\n{trailing_after_dots}---\n",
                        },
                    )
                    _, codes = _run_validator(bundle, force_stdlib=stdlib_mode)
                    self.assertIn("E002", codes)


if __name__ == "__main__":
    unittest.main()
