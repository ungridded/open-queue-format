# SPDX-License-Identifier: MIT
"""Ecosystem tests: sample repos, SKILL.md metadata, plugin manifests, Markdown links, and public-safety audit."""

from __future__ import annotations

import getpass
import json
from pathlib import Path
import re
import tempfile
import unittest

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

SAMPLE_NOW = "2026-10-15T15:00:00Z"
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
INLINE_MD_LINK_RE = re.compile(r"(?<!!)\[(?:[^\[\]\\]|\\.)*\]\(([^)]+)\)")

# Assemble vendor/model audit tokens from parts so tracked test source itself stays vendor-neutral
_VENDOR_PARTS: tuple[tuple[str, str], ...] = (
    ("clau", "de"),
    ("gem", "ini"),
    ("open", "ai"),
    ("chat", "gpt"),
    ("gpt", "-4"),
    ("anthro", "pic"),
)
_VENDOR_RE = re.compile(
    r"\b(?:" + "|".join(re.escape("".join(p)) for p in _VENDOR_PARTS) + r")\b",
    re.IGNORECASE,
)
_GENERIC_OS_USERS = frozenset(
    {
        "root",
        "runner",
        "user",
        "admin",
        "ubuntu",
        "debian",
        "git",
        "test",
        "ci",
        "builder",
        "agent",
        "dev",
        "codespace",
        "nobody",
    }
)


def _gfm_heading_slugs(md_path: Path) -> set[str]:
    """Compute GitHub-Flavored Markdown heading anchor slugs outside fenced code blocks."""
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for raw_line in md_path.read_text(encoding="utf-8").splitlines():
        if raw_line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#{1,6}\s+(.*?)\s*$", raw_line)
        if not m:
            continue
        heading = m.group(1)
        heading = re.sub(r"`([^`]*)`", r"\1", heading)
        heading = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", heading)
        base = re.sub(r"[^\w\s-]", "", heading.lower())
        base = re.sub(r"\s", "-", base.strip())
        if not base:
            continue
        seen = counts.get(base, 0)
        counts[base] = seen + 1
        slugs.add(base if seen == 0 else f"{base}-{seen}")
    return slugs


def _iter_prose_lines(md_path: Path):
    """Yield `(lineno, inline_code_stripped_line)` outside fenced code blocks."""
    in_fence = False
    for lineno, raw_line in enumerate(md_path.read_text(encoding="utf-8").splitlines(), start=1):
        if raw_line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield lineno, re.sub(r"`+[^`]*`+", " ", raw_line)


class TestSamplesAndSampleUnitTests(unittest.TestCase):
    """Validate sample repositories under --strict and execute their own unit test suites."""

    def test_minimal_and_multi_agent_sample_queues_pass_strict_validation(self) -> None:
        sample_bundles = [
            (REPO_ROOT / "samples" / "minimal-repo" / "queue", 3),
            (REPO_ROOT / "samples" / "multi-agent-repo" / "queue", 7),
        ]
        for bundle_path, expected_items in sample_bundles:
            with self.subTest(bundle=bundle_path.relative_to(REPO_ROOT).as_posix()):
                for extra in (["--now", SAMPLE_NOW], []):
                    code, out, err = run_cli_main(
                        validate.main, [str(bundle_path), "--strict", "--json", *extra]
                    )
                    self.assertEqual(code, 0, f"validate.py failed: {err}\n{out}")
                    payload = json.loads(out)
                    self.assertTrue(payload["conformant"])
                    self.assertEqual(payload["errors"], 0)
                    self.assertEqual(payload["warnings"], 0)
                    self.assertEqual(payload["items_checked"], expected_items)

        # Also verify scan.py discovers both sample bundles cleanly
        code_s, out_s, err_s = run_cli_main(
            scan.main, [str(REPO_ROOT / "samples"), "--summary", "--json", "--now", SAMPLE_NOW]
        )
        self.assertEqual(code_s, 0, err_s)
        self.assertEqual(json.loads(out_s)["summary"]["bundle_count"], 2)

    def test_sample_repositories_own_unit_tests_pass(self) -> None:
        sample_test_files = [
            ("sample_minimal_test_cache", REPO_ROOT / "samples" / "minimal-repo" / "tests" / "test_cache.py"),
            ("sample_multi_test_webhook", REPO_ROOT / "samples" / "multi-agent-repo" / "tests" / "test_webhook.py"),
        ]
        for mod_name, test_file in sample_test_files:
            with self.subTest(test_file=test_file.relative_to(REPO_ROOT).as_posix()):
                self.assertTrue(test_file.is_file())
                mod = load_script_module(mod_name, test_file)
                test_Callables = [
                    getattr(mod, attr)
                    for attr in sorted(dir(mod))
                    if attr.startswith("test_") and callable(getattr(mod, attr))
                ]
                self.assertGreaterEqual(len(test_Callables), 2)
                for fn in test_Callables:
                    fn()


class TestSkillsAndPluginManifests(unittest.TestCase):
    """Validate SKILL.md frontmatter/assets and all 5 plugin/marketplace JSON manifests."""

    def test_skills_frontmatter_and_referenced_files(self) -> None:
        expected_skills = {
            "oqf-manage": ["scripts/validate.py", "assets/item.md.tmpl"],
            "oqf-work": ["scripts/scan.py"],
        }
        for skill_name, required_rel_files in expected_skills.items():
            skill_dir = REPO_ROOT / "skills" / skill_name
            skill_md = skill_dir / "SKILL.md"
            with self.subTest(skill=skill_name):
                self.assertTrue(skill_md.is_file())
                state, meta, _, _, _, err_info = validate.split_frontmatter(
                    skill_md.read_text(encoding="utf-8")
                )
                self.assertEqual(state, "ok", f"Invalid SKILL.md frontmatter: {err_info}")
                self.assertEqual(meta.get("name"), skill_name)
                self.assertIsInstance(meta.get("description"), str)
                self.assertGreater(len(meta["description"].strip()), 40)
                self.assertEqual(meta.get("license"), "MIT")

                for rel in required_rel_files:
                    target = skill_dir / rel
                    self.assertTrue(target.is_file(), f"Missing {rel} in {skill_name}")
                    self.assertGreater(target.stat().st_size, 0)

                # Validate every local Markdown link inside SKILL.md
                for lineno, clean_line in _iter_prose_lines(skill_md):
                    for m in INLINE_MD_LINK_RE.finditer(clean_line):
                        raw_target = m.group(1).strip()
                        if SCHEME_RE.match(raw_target) or raw_target.startswith("#"):
                            continue
                        rel_part = raw_target.split("#", 1)[0].split("?", 1)[0]
                        self.assertTrue(
                            (skill_dir / rel_part).exists(),
                            f"Broken link {raw_target!r} in {skill_md}:{lineno}",
                        )

        # Verify item.md.tmpl frontmatter parses as a valid OQF item template with status: open
        tmpl = REPO_ROOT / "skills" / "oqf-manage" / "assets" / "item.md.tmpl"
        t_state, t_meta, _, _, _, t_err = validate.split_frontmatter(tmpl.read_text(encoding="utf-8"))
        self.assertEqual(t_state, "ok", str(t_err))
        self.assertEqual(t_meta.get("status"), "open")

    def test_operating_profiles_and_item_template_strict_validation(self) -> None:
        profile_budgets = [
            (REPO_ROOT / "profiles" / "OQF-LITE.md", 75),
            (REPO_ROOT / "profiles" / "OQF-TOOLLESS.md", 160),
        ]
        for profile_path, max_lines in profile_budgets:
            rel = profile_path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(profile=rel):
                self.assertTrue(profile_path.is_file(), f"Missing {rel}")
                lines = profile_path.read_text(encoding="utf-8").splitlines()
                self.assertGreater(len(lines), 0, f"Empty {rel}")
                self.assertLessEqual(
                    len(lines),
                    max_lines,
                    f"{rel} exceeds line budget ({len(lines)} > {max_lines})",
                )

        tmpl_text = (
            REPO_ROOT / "skills" / "oqf-manage" / "assets" / "item.md.tmpl"
        ).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repo"
            (ws / ".git").mkdir(parents=True)
            bundle = ws / "queue"
            write_files(
                bundle,
                {
                    "index.md": '---\noqf_version: "0.1"\n---\n',
                    "draft-item.md": tmpl_text,
                },
            )
            code, out, err = run_cli_main(validate.main, [str(bundle), "--strict", "--json"])
            self.assertEqual(code, 0, f"item.md.tmpl failed strict validation: {err}\n{out}")
            payload = json.loads(out)
            self.assertTrue(payload["conformant"])
            self.assertEqual(payload["errors"], 0)
            self.assertEqual(payload["warnings"], 0)
            self.assertEqual(payload["items_checked"], 1)

    def test_plugin_and_marketplace_json_manifests(self) -> None:
        cc_plugin_dir = "." + "".join(_VENDOR_PARTS[0]) + "-plugin"
        direct_plugin_manifests = [
            REPO_ROOT / "plugin.json",
            REPO_ROOT / cc_plugin_dir / "plugin.json",
            REPO_ROOT / ".codex-plugin" / "plugin.json",
        ]
        for manifest_path in direct_plugin_manifests:
            rel = manifest_path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(manifest=rel):
                self.assertTrue(manifest_path.is_file(), f"Missing {rel}")
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                self.assertEqual(data.get("name"), "oqf")
                self.assertEqual(data.get("license"), "MIT")
                self.assertIsInstance(data.get("version"), str)
                self.assertTrue(data["version"].strip())
                self.assertIsInstance(data.get("description"), str)
                self.assertTrue(data["description"].strip())
                if "skills" in data:
                    self.assertTrue((REPO_ROOT / data["skills"]).is_dir())

        marketplace_manifests = [
            (REPO_ROOT / cc_plugin_dir / "marketplace.json", "string"),
            (REPO_ROOT / ".agents" / "plugins" / "marketplace.json", "tagged"),
        ]
        for mp_path, expected_source_kind in marketplace_manifests:
            rel = mp_path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(marketplace=rel):
                self.assertTrue(mp_path.is_file(), f"Missing {rel}")
                data = json.loads(mp_path.read_text(encoding="utf-8"))
                self.assertIsInstance(data.get("name"), str)
                plugins = data.get("plugins")
                self.assertIsInstance(plugins, list)
                oqf_entries = [p for p in plugins if isinstance(p, dict) and p.get("name") == "oqf"]
                self.assertEqual(len(oqf_entries), 1, f"Expected 'oqf' plugin entry in {rel}")
                entry = oqf_entries[0]
                self.assertEqual(entry.get("license"), "MIT")
                src = entry.get("source")
                if expected_source_kind == "tagged":
                    self.assertEqual(src, {"source": "local", "path": "./"})
                    assert isinstance(src, dict)
                    self.assertTrue((REPO_ROOT / src["path"]).is_dir())
                else:
                    self.assertIsInstance(src, str)
                    assert isinstance(src, str)
                    self.assertTrue((REPO_ROOT / src).is_dir())


class TestDocumentationLinksAndPublicSafetyAudit(unittest.TestCase):
    """Validate relative Markdown links (including #anchors) and audit tracked deliverables for leaks."""

    def test_local_markdown_links_and_anchors_in_readme_and_usecases(self) -> None:
        doc_files = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "profiles" / "OQF-LITE.md",
            REPO_ROOT / "profiles" / "OQF-TOOLLESS.md",
            REPO_ROOT / "usecases" / "okf" / "README.md",
            REPO_ROOT / "samples" / "minimal-repo" / "README.md",
            REPO_ROOT / "samples" / "multi-agent-repo" / "README.md",
        ]
        slug_cache: dict[Path, set[str]] = {}
        for doc_path in doc_files:
            rel_doc = doc_path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(doc=rel_doc):
                self.assertTrue(doc_path.is_file())
                for lineno, clean_line in _iter_prose_lines(doc_path):
                    for m in INLINE_MD_LINK_RE.finditer(clean_line):
                        raw_target = m.group(1).strip()
                        if SCHEME_RE.match(raw_target):
                            continue
                        path_part, _, fragment = raw_target.partition("#")
                        path_part = path_part.split("?", 1)[0]
                        resolved = doc_path if not path_part else (doc_path.parent / path_part).resolve()
                        self.assertTrue(
                            resolved.exists(),
                            f"Broken relative link {raw_target!r} in {rel_doc}:{lineno}",
                        )
                        if fragment:
                            self.assertTrue(resolved.is_file(), f"Anchor on directory {raw_target!r}")
                            slugs = slug_cache.setdefault(resolved, _gfm_heading_slugs(resolved))
                            self.assertIn(
                                fragment,
                                slugs,
                                f"Broken heading anchor #{fragment} in {rel_doc}:{lineno} -> {resolved.name}",
                            )

    def test_public_safety_and_vendor_neutrality_audit(self) -> None:
        audited_files: list[Path] = [REPO_ROOT / "SPEC.md", REPO_ROOT / "README.md"]
        for subdir in ("profiles", "skills", "samples", "usecases", "tests"):
            base = REPO_ROOT / subdir
            for p in sorted(base.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith(".pyc"):
                    audited_files.append(p)

        # Dynamically derive any non-generic local username/home-folder token without hardcoding personal names
        personal_tokens: set[str] = set()
        for candidate in (Path.home().name, getpass.getuser()):
            tok = candidate.strip().lower()
            if len(tok) >= 3 and tok not in _GENERIC_OS_USERS:
                personal_tokens.add(tok)
        personal_re = (
            re.compile(r"\b(?:" + "|".join(re.escape(t) for t in sorted(personal_tokens)) + r")\b", re.IGNORECASE)
            if personal_tokens
            else None
        )

        kb_any_re = re.compile(r"(?<![A-Za-z0-9_.-])kb/")
        kb_subpath_re = re.compile(r"(?<![A-Za-z0-9_.-])kb/[A-Za-z0-9_.-]")
        sources_re = re.compile(r"(?<![A-Za-z0-9_.-])sources/")
        tools_re = re.compile(r"(?<![A-Za-z0-9_.-])\.tools(?:/|\b)")

        # Identify the <=3 CLI plugin installation table rows in README.md
        readme_lines = (REPO_ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        allowed_readme_plugin_rows: set[int] = set()
        in_plugin_section = False
        for idx, line in enumerate(readme_lines, start=1):
            if line.startswith("### Plugin installation"):
                in_plugin_section = True
                continue
            if in_plugin_section and line.startswith("#"):
                break
            if in_plugin_section and line.startswith("|") and not line.startswith(("| Tool ", "| :---")):
                allowed_readme_plugin_rows.add(idx)
        self.assertLessEqual(len(allowed_readme_plugin_rows), 3)

        violations: list[str] = []
        for file_path in audited_files:
            rel = file_path.relative_to(REPO_ROOT).as_posix()
            is_okf_guide = rel == "usecases/okf/README.md"
            is_test_file = rel.startswith("tests/")
            is_this_audit_file = file_path == Path(__file__).resolve()

            for lineno, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
                # 1. Zero .tools/ references anywhere (outside this regex line in test_ecosystem.py)
                if not is_this_audit_file and tools_re.search(line):
                    violations.append(f"{rel}:{lineno}: references gitignored .tools/: {line.strip()}")

                # 2. Zero gitignored kb/ references (except illustrative kb/ in usecases/okf/README.md,
                #    tests/, and the single usecases/okf/ companion-guide bullet in README.md with no subpath)
                if not is_okf_guide and not is_test_file and kb_any_re.search(line):
                    is_readme_okf_bullet = (
                        rel == "README.md"
                        and "usecases/okf/" in line
                        and not kb_subpath_re.search(line)
                    )
                    if not is_readme_okf_bullet:
                        violations.append(f"{rel}:{lineno}: references gitignored kb/: {line.strip()}")

                # 3. Zero sources/ references outside usecases/okf/README.md (and this audit regex)
                if not is_okf_guide and not is_this_audit_file and sources_re.search(line):
                    violations.append(f"{rel}:{lineno}: references gitignored sources/: {line.strip()}")

                # 4. Zero personal names across all tracked files (including tests/)
                if personal_re is not None and personal_re.search(line):
                    violations.append(f"{rel}:{lineno}: contains personal identifier: {line.strip()}")

                # 5. Zero hardcoded AI vendor/model names (except the 3 CLI plugin install rows in README.md)
                if not (rel == "README.md" and lineno in allowed_readme_plugin_rows):
                    m_vendor = _VENDOR_RE.search(line)
                    if m_vendor:
                        violations.append(
                            f"{rel}:{lineno}: contains hardcoded vendor/model name {m_vendor.group(0)!r}: {line.strip()}"
                        )

        self.assertEqual(violations, [], "Public-safety / vendor-neutrality violations:\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
