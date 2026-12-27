#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate an Open Queue Format (OQF) v0.1 bundle for conformance and hygiene.

Checks bundle structure, YAML 1.2 Core Schema frontmatter, item identity,
dependency DAGs, RFC 3339 timestamps, actor syntax, workspace path boundaries,
CommonMark body links, and compaction bloat guardrails under SPEC.md §§3-10.

Usage:
    python3 validate.py [BUNDLE_ROOT] [--strict] [--json] [--now DATETIME]

Exit status:
    0  conformant (and zero warnings when --strict is set)
    1  non-conformant (or one or more warnings when --strict is set)
    2  CLI usage or directory setup error
"""

from __future__ import annotations

import argparse
from collections import deque
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any
import urllib.parse

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]

_PYYAML_MOD = yaml

RESERVED_FILES = frozenset({"index.md", "handoff.md", "triage.md", "log.md"})
STATUSES = frozenset({"triage", "open", "blocked", "needs-human", "done", "dropped"})
TERMINAL_STATUSES = frozenset({"done", "dropped"})
_PARKED_STATUSES = frozenset({"triage", "blocked", "needs-human"})
_CLAIM_SYNONYM_STATUSES = frozenset({"claimed", "in-progress", "in_progress", "working", "active"})
PRIORITIES = frozenset({"p0", "p1", "p2", "p3", "p4"})
EFFORTS = frozenset({"xs", "s", "m", "l", "xl"})
MODES = frozenset({"autonomous", "interactive"})

ITEM_KNOWN_KEYS = frozenset({
    "status", "id", "title", "description", "tags",
    "priority", "effort", "mode", "capabilities",
    "claim", "blocked_by", "blocked_reason", "not_before", "due", "superseded_by",
    "start_from", "deliver_to", "done_when",
    "created", "resolved", "outputs", "verified",
})
INDEX_KNOWN_KEYS = frozenset({
    "oqf_version", "title", "description", "license", "workspace_root", "capabilities",
})
HANDOFF_KNOWN_KEYS = frozenset({
    "updated_at", "updated_by", "focus",
})

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
CAPABILITY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|([+-])(\d{2}):(\d{2}))$"
)
ACTOR_PRODUCER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
ACTOR_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:[^\s]+$")
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

ATX_H2_RE = re.compile(r"^[ ]{0,3}##(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
THEMATIC_BREAK_RE = re.compile(
    r"^[ ]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$"
)
LIST_BULLET_RE = re.compile(r"^([ ]{0,3})[-*+][ \t]+")
TOP_OPEN_BULLET_RE = re.compile(r"^[ ]{0,3}[-*+][ \t]+(?![ \t]*\[[xX]\](?:[ \t]|$))")
BLOCK_SCALAR_RE = re.compile(r"^([|>])([+-]?[1-9]?|[1-9]?[+-]?)(?:[ \t]+#.*|[ \t]*)$")
REF_DEF_RE = re.compile(
    r"^[ ]{0,3}\[([^\^\]][^\]]*)\]:[ \t]*(?:<([^>\r\n]+)>|([^\s\r\n]+))"
    r"(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*$"
)
INLINE_LINK_RE = re.compile(
    r"(?<!!)\[(?:[^\[\]\\]|\\.)*\]\(\s*(?:<([^>\r\n]*)>|([^\s)\r\n]+))"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
REF_LINK_RE = re.compile(r"(?<!!)(?<!\[)\[([^\^\[\]]+)\]\[\s*([^\[\]]*)\s*\](?!\[)")

HANDOFF_MAX_LINES = 150
HANDOFF_MAX_BYTES = 8192
TRIAGE_MAX_BULLETS = 50
TRIAGE_MAX_BYTES = 8192
ACTIVE_TERMINAL_MAX = 20

LEVEL_ORDER = {"error": 0, "warning": 1, "info": 2}

# YAML 1.2 Core Schema scalar patterns
_YAML_NULL_RE = re.compile(r"^(?:~|null|Null|NULL|)$")
_YAML_BOOL_TRUE_RE = re.compile(r"^(?:true|True|TRUE)$")
_YAML_BOOL_FALSE_RE = re.compile(r"^(?:false|False|FALSE)$")
_YAML_INT_DEC_RE = re.compile(r"^[-+]?[0-9]+$")
_YAML_INT_OCT_RE = re.compile(r"^0o[0-7]+$")
_YAML_INT_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_YAML_FLOAT_RE = re.compile(r"^[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?$")
_YAML_INF_RE = re.compile(r"^([-+]?)\.(?:inf|Inf|INF)$")
_YAML_NAN_RE = re.compile(r"^\.(?:nan|NaN|NAN)$")


# ---------------------------------------------------------------------------
# YAML Parsing (PyYAML + Pure-Stdlib YAML 1.2 Core Schema Fallback)
# ---------------------------------------------------------------------------


class YAMLParseError(ValueError):
    """Raised when YAML syntax is invalid or top-level result is not a mapping."""

    def __init__(self, message: str, line: int = 1) -> None:
        super().__init__(message)
        self.message = message
        self.line = line


class DuplicateKeyError(YAMLParseError):
    """Raised when any YAML mapping contains a duplicate key."""

    def __init__(self, key: Any, line: int = 1) -> None:
        super().__init__(f"duplicate key {key!r}", line=line)
        self.key = key


def _resolve_core_scalar(token: str) -> Any:
    """Resolve an unquoted scalar token according to YAML 1.2 Core Schema."""
    if _YAML_NULL_RE.match(token):
        return None
    if _YAML_BOOL_TRUE_RE.match(token):
        return True
    if _YAML_BOOL_FALSE_RE.match(token):
        return False
    if _YAML_INT_DEC_RE.match(token):
        return int(token, 10)
    if _YAML_INT_OCT_RE.match(token):
        return int(token[2:], 8)
    if _YAML_INT_HEX_RE.match(token):
        return int(token[2:], 16)
    inf_match = _YAML_INF_RE.match(token)
    if inf_match:
        return float("-inf") if inf_match.group(1) == "-" else float("inf")
    if _YAML_NAN_RE.match(token):
        return float("nan")
    if _YAML_FLOAT_RE.match(token):
        return float(token)
    return token


_DOUBLE_QUOTE_ESCAPES: dict[str, str] = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}


class _IncompleteQuotedScalarError(YAMLParseError):
    """Internal signal that a quoted scalar continues onto the next line."""


def _is_seq_indicator(content: str) -> bool:
    return content == "-" or content.startswith(("- ", "-\t"))


def _parse_double_quoted(src: str, start: int, line: int) -> tuple[str, int, int]:
    """Parse a double-quoted YAML string starting at `start`, returning `(value, end_pos, end_line)`."""
    out: list[str] = []
    escaped_floor = 0
    idx = start + 1
    length = len(src)
    curr_line = line
    while idx < length:
        ch = src[idx]
        if ch == '"':
            return "".join(out), idx + 1, curr_line
        if ch == "\\":
            idx += 1
            if idx >= length:
                raise _IncompleteQuotedScalarError(
                    "unterminated escape sequence in double-quoted string", curr_line
                )
            esc = src[idx]
            if esc == "\n":
                curr_line += 1
                idx += 1
                while idx < length and src[idx] in (" ", "\t"):
                    idx += 1
                escaped_floor = len(out)
            elif esc == "\r":
                curr_line += 1
                idx += 1
                if idx < length and src[idx] == "\n":
                    idx += 1
                while idx < length and src[idx] in (" ", "\t"):
                    idx += 1
                escaped_floor = len(out)
            elif esc in _DOUBLE_QUOTE_ESCAPES:
                out.append(_DOUBLE_QUOTE_ESCAPES[esc])
                idx += 1
                escaped_floor = len(out)
            elif esc in ("x", "u", "U"):
                width = 2 if esc == "x" else (4 if esc == "u" else 8)
                hex_part = src[idx + 1 : idx + 1 + width]
                if len(hex_part) != width or not all(c in "0123456789abcdefABCDEF" for c in hex_part):
                    raise YAMLParseError(f"invalid \\{esc} Unicode escape in double-quoted string", curr_line)
                out.append(chr(int(hex_part, 16)))
                idx += 1 + width
                escaped_floor = len(out)
            else:
                raise YAMLParseError(f"unknown escape sequence \\{esc} in double-quoted string", curr_line)
        elif ch in ("\r", "\n"):
            while len(out) > escaped_floor and out[-1] in (" ", "\t"):
                out.pop()
            nl_count = 0
            while idx < length and src[idx] in (" ", "\t", "\r", "\n"):
                if src[idx] == "\r":
                    if idx + 1 < length and src[idx + 1] == "\n":
                        idx += 1
                    nl_count += 1
                elif src[idx] == "\n":
                    nl_count += 1
                idx += 1
            curr_line += nl_count
            out.append(" " if nl_count == 1 else "\n" * (nl_count - 1))
            escaped_floor = len(out)
        else:
            out.append(ch)
            idx += 1
    raise _IncompleteQuotedScalarError("unclosed double-quoted string", line)


def _parse_single_quoted(src: str, start: int, line: int) -> tuple[str, int, int]:
    """Parse a single-quoted YAML string starting at `start`, returning `(value, end_pos, end_line)`."""
    out: list[str] = []
    line_floor = 0
    idx = start + 1
    length = len(src)
    curr_line = line
    while idx < length:
        ch = src[idx]
        if ch == "'":
            if idx + 1 < length and src[idx + 1] == "'":
                out.append("'")
                idx += 2
            else:
                return "".join(out), idx + 1, curr_line
        elif ch in ("\r", "\n"):
            while len(out) > line_floor and out[-1] in (" ", "\t"):
                out.pop()
            nl_count = 0
            while idx < length and src[idx] in (" ", "\t", "\r", "\n"):
                if src[idx] == "\r":
                    if idx + 1 < length and src[idx + 1] == "\n":
                        idx += 1
                    nl_count += 1
                elif src[idx] == "\n":
                    nl_count += 1
                idx += 1
            curr_line += nl_count
            out.append(" " if nl_count == 1 else "\n" * (nl_count - 1))
            line_floor = len(out)
        else:
            out.append(ch)
            idx += 1
    raise _IncompleteQuotedScalarError("unclosed single-quoted string", line)


def _strip_yaml_comment_info(src: str, line: int) -> tuple[str, bool]:
    """Strip a trailing `# ...` comment outside quotes, returning `(stripped, had_comment)`."""
    in_single = False
    in_double = False
    idx = 0
    length = len(src)
    while idx < length:
        ch = src[idx]
        if in_double:
            if ch == "\\":
                idx += 2
                continue
            if ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                if idx + 1 < length and src[idx + 1] == "'":
                    idx += 2
                    continue
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (idx == 0 or src[idx - 1] in (" ", "\t")):
                return src[:idx].rstrip(" \t"), True
        idx += 1
    return src.rstrip(" \t"), False


def _strip_yaml_comment(src: str, line: int) -> str:
    """Strip a trailing `# ...` comment outside single and double quotes."""
    cleaned, _ = _strip_yaml_comment_info(src, line)
    return cleaned


def _validate_plain_continuation(token: str, line: int) -> None:
    """Validate a continuation line of a multiline plain scalar (only `: ` / trailing `:` forbidden)."""
    for idx, ch in enumerate(token):
        if ch == ":" and (idx + 1 == len(token) or token[idx + 1] in (" ", "\t")):
            raise YAMLParseError("mapping colon ': ' is not allowed inside an unquoted scalar", line)


def _validate_plain_scalar(token: str, line: int, in_flow: bool = False) -> None:
    """Validate that an unquoted plain scalar has no disallowed YAML indicators."""
    if not token:
        return
    if token[0] in ("!", "&", "*", "@", "`", "|", ">", "%"):
        raise YAMLParseError(f"unsupported or invalid plain scalar indicator {token[0]!r}", line)
    if token[0] in ("?", "-", ":") and (len(token) == 1 or token[1] in (" ", "\t")):
        raise YAMLParseError(f"invalid plain scalar starting with {token[:2]!r}", line)
    for idx, ch in enumerate(token):
        if ch == ":" and (idx + 1 == len(token) or token[idx + 1] in (" ", "\t")):
            raise YAMLParseError("mapping colon ': ' is not allowed inside an unquoted scalar", line)
        if in_flow and ch in ("[", "]", "{", "}", ","):
            raise YAMLParseError(f"flow indicator {ch!r} is not allowed inside an unquoted flow scalar", line)


class _FlowParser:
    """Recursive-descent parser for YAML flow collections (`[...]` and `{...}`)."""

    def __init__(
        self,
        src: str,
        line: int,
        line_map: dict[tuple[Any, ...], int],
        path_prefix: tuple[Any, ...],
    ) -> None:
        self.src = src
        self.line = line
        self.pos = 0
        self.length = len(src)
        self.line_map = line_map
        self.path_prefix = path_prefix

    def skip_ws_and_comments(self) -> None:
        while self.pos < self.length:
            ch = self.src[self.pos]
            if ch in (" ", "\t", "\r", "\n"):
                if ch == "\n":
                    self.line += 1
                self.pos += 1
            elif ch == "#" and (self.pos == 0 or self.src[self.pos - 1] in (" ", "\t", "\r", "\n")):
                while self.pos < self.length and self.src[self.pos] != "\n":
                    self.pos += 1
            else:
                break

    def parse_complete(self) -> Any:
        self.skip_ws_and_comments()
        value = self.parse_value(self.path_prefix)
        self.skip_ws_and_comments()
        if self.pos != self.length:
            raise YAMLParseError(f"unexpected trailing token {self.src[self.pos:]!r}", self.line)
        return value

    def parse_value(self, prefix: tuple[Any, ...]) -> Any:
        self.skip_ws_and_comments()
        if self.pos >= self.length:
            return None
        ch = self.src[self.pos]
        if ch == "[":
            return self.parse_sequence(prefix)
        if ch == "{":
            return self.parse_mapping(prefix)
        if ch == '"':
            val, self.pos, self.line = _parse_double_quoted(self.src, self.pos, self.line)
            return val
        if ch == "'":
            val, self.pos, self.line = _parse_single_quoted(self.src, self.pos, self.line)
            return val
        return self.parse_plain_value()

    def _scan_flow_plain(self, for_key: bool) -> str:
        start = self.pos
        start_line = self.line
        buf: list[str] = []
        while self.pos < self.length:
            ch = self.src[self.pos]
            if ch in (",", "]", "}", "[", "{"):
                break
            if ch == "#" and self.pos > start and self.src[self.pos - 1] in (" ", "\t", "\r", "\n"):
                break
            if ch == ":":
                nxt = self.src[self.pos + 1] if self.pos + 1 < self.length else ""
                if nxt == "" or nxt in (" ", "\t", "\r", "\n", ",", "]", "}"):
                    if for_key:
                        break
                    raise YAMLParseError("unexpected ':' inside flow scalar value", self.line)
            if ch == "\n":
                self.line += 1
            buf.append(ch)
            self.pos += 1
        raw = "".join(buf).strip(" \t\r\n")
        if "\n" in raw or "\r" in raw:
            parts = [seg.strip(" \t") for seg in raw.splitlines()]
            raw = " ".join(p for p in parts if p)
        if raw:
            _validate_plain_scalar(raw, start_line, in_flow=True)
        return raw

    def parse_plain_value(self) -> Any:
        token = self._scan_flow_plain(for_key=False)
        if not token:
            return None
        return _resolve_core_scalar(token)

    def parse_sequence(self, prefix: tuple[Any, ...]) -> list[Any]:
        self.pos += 1  # consume '['
        items: list[Any] = []
        idx = 0
        while True:
            self.skip_ws_and_comments()
            if self.pos >= self.length:
                raise YAMLParseError("unclosed flow sequence '['", self.line)
            if self.src[self.pos] == "]":
                self.pos += 1
                return items
            if self.src[self.pos] == ",":
                raise YAMLParseError("empty entry before ',' in flow sequence", self.line)
            elem_line = self.line
            item = self.parse_value(prefix + (idx,))
            self.skip_ws_and_comments()
            if self.pos >= self.length:
                raise YAMLParseError("unclosed flow sequence '['", self.line)
            if self.src[self.pos] == ":":
                raise YAMLParseError("flow mapping entry inside flow sequence requires '{...}'", self.line)
            self.line_map.setdefault(prefix + (idx,), elem_line)
            items.append(item)
            idx += 1
            if self.src[self.pos] == ",":
                self.pos += 1
                continue
            if self.src[self.pos] == "]":
                self.pos += 1
                return items
            raise YAMLParseError("expected ',' or ']' in flow sequence", self.line)

    def parse_mapping(self, prefix: tuple[Any, ...]) -> dict[Any, Any]:
        self.pos += 1  # consume '{'
        result: dict[Any, Any] = {}
        seen: set[tuple[type, Any]] = set()
        while True:
            self.skip_ws_and_comments()
            if self.pos >= self.length:
                raise YAMLParseError("unclosed flow mapping '{'", self.line)
            if self.src[self.pos] == "}":
                self.pos += 1
                return result
            key_line = self.line
            key = self.parse_mapping_key()
            try:
                hash(key)
            except TypeError as exc:
                raise YAMLParseError("unhashable YAML mapping key", key_line) from exc
            sig = (type(key), key)
            if sig in seen:
                raise DuplicateKeyError(key, key_line)
            seen.add(sig)
            self.line_map[prefix + (key,)] = key_line
            self.skip_ws_and_comments()
            if self.pos < self.length and self.src[self.pos] in (",", "}"):
                val = None
            else:
                val = self.parse_value(prefix + (key,))
            result[key] = val
            self.skip_ws_and_comments()
            if self.pos >= self.length:
                raise YAMLParseError("unclosed flow mapping '{'", self.line)
            if self.src[self.pos] == ",":
                self.pos += 1
                continue
            if self.src[self.pos] == "}":
                self.pos += 1
                return result
            raise YAMLParseError("expected ',' or '}' in flow mapping", self.line)

    def parse_mapping_key(self) -> Any:
        ch = self.src[self.pos]
        if ch in ('"', "'"):
            if ch == '"':
                key, self.pos, self.line = _parse_double_quoted(self.src, self.pos, self.line)
            else:
                key, self.pos, self.line = _parse_single_quoted(self.src, self.pos, self.line)
            self.skip_ws_and_comments()
            if self.pos >= self.length or self.src[self.pos] != ":":
                raise YAMLParseError("expected ':' after quoted key in flow mapping", self.line)
            self.pos += 1
            return key
        raw_key = self._scan_flow_plain(for_key=True)
        if not raw_key:
            raise YAMLParseError("empty mapping key in flow mapping", self.line)
        self.skip_ws_and_comments()
        if self.pos >= self.length or self.src[self.pos] != ":":
            raise YAMLParseError("expected ':' in flow mapping entry", self.line)
        self.pos += 1
        return _resolve_core_scalar(raw_key)


def _split_mapping_line(content: str, line: int) -> tuple[bool, Any, str]:
    """Check if `content` (indentation stripped, comments intact) starts a `key: rhs` entry."""
    if not content or content[0] in ("[", "{"):
        return False, None, ""
    if content[0] in ('"', "'"):
        try:
            if content[0] == '"':
                key, end, _ = _parse_double_quoted(content, 0, line)
            else:
                key, end, _ = _parse_single_quoted(content, 0, line)
        except _IncompleteQuotedScalarError:
            return False, None, ""
        rest = content[end:]
        idx = 0
        while idx < len(rest) and rest[idx] in (" ", "\t"):
            idx += 1
        if idx < len(rest) and rest[idx] == ":" and (idx + 1 == len(rest) or rest[idx + 1] in (" ", "\t")):
            return True, key, rest[idx + 1 :].lstrip(" \t")
        return False, None, ""

    n = len(content)
    for idx, ch in enumerate(content):
        if ch == "#" and (idx == 0 or content[idx - 1] in (" ", "\t")):
            break
        if ch == ":" and (idx + 1 == n or content[idx + 1] in (" ", "\t")):
            raw_key = content[:idx].rstrip(" \t")
            if not raw_key:
                raise YAMLParseError("empty key before ':'", line)
            _validate_plain_scalar(raw_key, line, in_flow=False)
            key = _resolve_core_scalar(raw_key)
            return True, key, content[idx + 1 :].lstrip(" \t")
    return False, None, ""


class _StdlibYAMLBlockParser:
    """Pure-stdlib YAML 1.2 Core Schema block + flow parser."""

    def __init__(self, text: str, line_offset: int = 0) -> None:
        self.raw_lines = [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")]
        if self.raw_lines and self.raw_lines[-1] == "" and text.endswith("\n"):
            self.raw_lines.pop()
        self.line_offset = line_offset
        self.line_map: dict[tuple[Any, ...], int] = {}
        self._started_doc = False
        self._doc_ended_at: int | None = None

    def _lineno(self, raw_idx: int) -> int:
        return raw_idx + 1 + self.line_offset

    def _next_content_line(self, start_idx: int) -> tuple[int, int, str] | None:
        idx = start_idx
        n = len(self.raw_lines)
        while idx < n:
            if self._doc_ended_at is not None and idx >= self._doc_ended_at:
                return None
            raw = self.raw_lines[idx]
            lineno = self._lineno(idx)
            spaces = len(raw) - len(raw.lstrip(" "))
            rest = raw[spaces:]
            if rest == "" or rest.lstrip(" \t") == "" or rest.lstrip(" \t").startswith("#"):
                idx += 1
                continue
            if rest.startswith("\t"):
                raise YAMLParseError("tabs are not allowed for YAML block indentation", lineno)
            if spaces == 0:
                if not self._started_doc and (rest == "---" or rest.startswith(("--- ", "---\t"))):
                    after_start = _strip_yaml_comment(rest[3:], lineno).lstrip(" \t")
                    self._started_doc = True
                    if not after_start:
                        idx += 1
                        continue
                    return idx, 0, after_start
                if rest == "..." or rest.startswith(("... ", "...\t")):
                    if _strip_yaml_comment(rest[3:], lineno).strip(" \t") == "":
                        self._doc_ended_at = idx
                        return None
            self._started_doc = True
            return idx, spaces, rest
        return None

    def _verify_no_content_after_doc_end(self) -> None:
        if self._doc_ended_at is None:
            return
        for idx in range(self._doc_ended_at + 1, len(self.raw_lines)):
            stripped = self.raw_lines[idx].strip(" \t")
            if stripped and not stripped.startswith("#"):
                raise YAMLParseError(
                    "unexpected YAML content after '...' document-end marker",
                    self._lineno(idx),
                )

    def parse_root_mapping(self) -> dict[Any, Any]:
        first = self._next_content_line(0)
        self._verify_no_content_after_doc_end()
        if first is None:
            raise YAMLParseError("frontmatter is empty (expected a YAML mapping)", 1 + self.line_offset)
        idx, indent, content = first
        lineno = self._lineno(idx)
        if content.startswith("{"):
            flow_src, end_idx = self._collect_multiline_flow(idx, content)
            val = _FlowParser(flow_src, lineno, self.line_map, ()).parse_complete()
        elif content.startswith("[") or _is_seq_indicator(content):
            raise YAMLParseError("frontmatter is not a YAML mapping", lineno)
        else:
            is_map, _, _ = _split_mapping_line(content, lineno)
            if not is_map:
                raise YAMLParseError("frontmatter is not a YAML mapping", lineno)
            val, end_idx = self._parse_block_mapping(idx, indent, ())

        rem = self._next_content_line(end_idx)
        self._verify_no_content_after_doc_end()
        if rem is not None:
            raise YAMLParseError("unexpected indentation or trailing YAML content", self._lineno(rem[0]))
        if not isinstance(val, dict):
            raise YAMLParseError("frontmatter is not a YAML mapping", lineno)
        return val

    def _collect_multiline_flow(self, start_idx: int, start_text: str) -> tuple[str, int]:
        """Collect a flow `[...]` or `{...}` expression across lines until balanced."""
        stack: list[str] = []
        in_single = False
        in_double = False
        chunks: list[str] = []
        idx = start_idx
        n_lines = len(self.raw_lines)
        start_lineno = self._lineno(start_idx)

        while idx < n_lines:
            curr_lineno = self._lineno(idx)
            segment = start_text if idx == start_idx else self.raw_lines[idx]
            if (
                idx > start_idx
                and not in_single
                and not in_double
                and segment[:3] in ("---", "...")
                and (len(segment) == 3 or segment[3] in (" ", "\t"))
            ):
                raise YAMLParseError("unclosed flow collection before document marker", start_lineno)

            pos = 0
            seg_len = len(segment)
            end_pos: int | None = None
            while pos < seg_len:
                ch = segment[pos]
                if in_double:
                    if ch == "\\":
                        pos += 2
                        continue
                    if ch == '"':
                        in_double = False
                elif in_single:
                    if ch == "'":
                        if pos + 1 < seg_len and segment[pos + 1] == "'":
                            pos += 2
                            continue
                        in_single = False
                else:
                    if ch == '"':
                        in_double = True
                    elif ch == "'":
                        in_single = True
                    elif ch == "#" and (pos == 0 or segment[pos - 1] in (" ", "\t")):
                        segment = segment[:pos]
                        break
                    elif ch in ("[", "{"):
                        stack.append("]" if ch == "[" else "}")
                    elif ch in ("]", "}"):
                        if not stack or stack[-1] != ch:
                            raise YAMLParseError(f"unmatched closing {ch!r} in flow collection", curr_lineno)
                        stack.pop()
                        if not stack:
                            end_pos = pos + 1
                            break
                pos += 1

            if end_pos is not None:
                chunks.append(segment[:end_pos])
                trailing = _strip_yaml_comment(segment[end_pos:], curr_lineno).strip(" \t")
                if trailing:
                    raise YAMLParseError(
                        f"unexpected trailing content after flow collection: {trailing!r}", curr_lineno
                    )
                return "\n".join(chunks), idx + 1

            chunks.append(segment)
            idx += 1

        raise YAMLParseError("unclosed flow collection", start_lineno)

    def _collect_multiline_quoted(self, start_idx: int, start_text: str) -> tuple[str, int]:
        """Collect and parse a single- or double-quoted scalar across one or more lines."""
        quote = start_text[0]
        start_lineno = self._lineno(start_idx)
        combined = start_text
        idx = start_idx
        n_lines = len(self.raw_lines)
        while True:
            try:
                if quote == '"':
                    val, end_pos, end_line = _parse_double_quoted(combined, 0, start_lineno)
                else:
                    val, end_pos, end_line = _parse_single_quoted(combined, 0, start_lineno)
                trailing = _strip_yaml_comment(combined[end_pos:], end_line).strip(" \t")
                if trailing:
                    raise YAMLParseError(
                        f"unexpected trailing content after quoted scalar: {trailing!r}", end_line
                    )
                return val, idx + 1
            except _IncompleteQuotedScalarError as exc:
                if idx + 1 >= n_lines:
                    kind = "double" if quote == '"' else "single"
                    raise YAMLParseError(f"unclosed {kind}-quoted string", start_lineno) from exc
                nxt_raw = self.raw_lines[idx + 1]
                if nxt_raw[:3] in ("---", "...") and (len(nxt_raw) == 3 or nxt_raw[3] in (" ", "\t")):
                    kind = "double" if quote == '"' else "single"
                    raise YAMLParseError(
                        f"unclosed {kind}-quoted string before document marker", start_lineno
                    ) from exc
                idx += 1
                combined = combined + "\n" + nxt_raw

    def _parse_block_scalar(self, start_idx: int, parent_indent: int, header: str, header_line: int) -> tuple[str, int]:
        """Parse a YAML 1.2 literal (`|`) or folded (`>`) block scalar."""
        m = BLOCK_SCALAR_RE.match(header)
        if not m:
            raise YAMLParseError(f"invalid YAML block scalar header {header!r}", header_line)
        style = m.group(1)
        mods = m.group(2)
        chomp = "clip"
        explicit_indent: int | None = None
        for ch in mods:
            if ch == "-":
                chomp = "strip"
            elif ch == "+":
                chomp = "keep"
            elif ch.isdigit():
                explicit_indent = int(ch)

        idx = start_idx
        n_lines = len(self.raw_lines)
        raw_entries: list[tuple[int, str]] = []
        block_indent: int | None = (parent_indent + explicit_indent) if explicit_indent is not None else None
        max_leading_blank_spaces = 0

        while idx < n_lines:
            line = self.raw_lines[idx]
            spaces = len(line) - len(line.lstrip(" "))
            stripped = line[spaces:]
            if stripped == "":
                if block_indent is None and spaces > max_leading_blank_spaces:
                    max_leading_blank_spaces = spaces
                raw_entries.append((spaces, ""))
                idx += 1
                continue
            if spaces == 0 and stripped[:3] in ("---", "...") and (
                len(stripped) == 3 or stripped[3] in (" ", "\t")
            ):
                break
            if block_indent is None:
                if spaces <= parent_indent:
                    break
                if spaces < max_leading_blank_spaces:
                    raise YAMLParseError(
                        "leading blank line indented deeper than block scalar content",
                        self._lineno(idx),
                    )
                block_indent = spaces
            if spaces < block_indent:
                break
            raw_entries.append((spaces, line[block_indent:]))
            idx += 1

        if block_indent is None:
            content_lines: list[str] = ["" for _ in raw_entries]
        else:
            content_lines = [
                (" " * (sp - block_indent) if text == "" and sp > block_indent else text)
                for sp, text in raw_entries
            ]

        trailing_empty = 0
        while content_lines and content_lines[-1] == "":
            content_lines.pop()
            trailing_empty += 1

        if not content_lines:
            return ("\n" * trailing_empty) if chomp == "keep" else "", idx

        if style == "|":
            body = "\n".join(content_lines)
        else:
            folded: list[str] = []
            prev_line: str | None = None
            pos = 0
            while pos < len(content_lines):
                ln = content_lines[pos]
                if ln == "":
                    empty_run = 0
                    while pos < len(content_lines) and content_lines[pos] == "":
                        empty_run += 1
                        pos += 1
                    next_line = content_lines[pos] if pos < len(content_lines) else None
                    if prev_line is None:
                        folded.append("\n" * empty_run)
                    else:
                        prev_more = prev_line.startswith((" ", "\t"))
                        next_more = next_line is not None and next_line.startswith((" ", "\t"))
                        folded.append("\n" * (empty_run + 1 if (prev_more or next_more) else empty_run))
                    continue
                if prev_line is not None and (not folded or not folded[-1].endswith("\n")):
                    prev_more = prev_line.startswith((" ", "\t"))
                    curr_more = ln.startswith((" ", "\t"))
                    folded.append("\n" if (prev_more or curr_more) else " ")
                folded.append(ln)
                prev_line = ln
                pos += 1
            body = "".join(folded)

        if chomp == "strip":
            return body, idx
        if chomp == "keep":
            return body + "\n" * (1 + trailing_empty), idx
        return body + "\n", idx

    def _parse_multiline_plain(self, start_idx: int, parent_indent: int, raw_first: str) -> tuple[Any, int]:
        """Parse a single- or multi-line plain scalar under `parent_indent`."""
        start_lineno = self._lineno(start_idx)
        first_clean, first_had_comment = _strip_yaml_comment_info(raw_first, start_lineno)
        _validate_plain_scalar(first_clean, start_lineno, in_flow=False)
        next_idx = start_idx + 1
        if first_had_comment:
            return _resolve_core_scalar(first_clean), next_idx

        parts: list[str] = [first_clean]
        blank_run = 0
        scan_idx = start_idx + 1
        n_lines = len(self.raw_lines)
        while scan_idx < n_lines:
            raw = self.raw_lines[scan_idx]
            lineno = self._lineno(scan_idx)
            spaces = len(raw) - len(raw.lstrip(" "))
            rest = raw[spaces:]
            if rest == "" or rest.lstrip(" \t") == "":
                blank_run += 1
                scan_idx += 1
                continue
            if rest.lstrip(" \t").startswith("#"):
                break
            if spaces == 0 and rest[:3] in ("---", "...") and (len(rest) == 3 or rest[3] in (" ", "\t")):
                break
            if spaces <= parent_indent:
                break
            if rest.startswith("\t"):
                raise YAMLParseError("tabs are not allowed for YAML block indentation", lineno)
            cont_clean, cont_had_comment = _strip_yaml_comment_info(rest, lineno)
            _validate_plain_continuation(cont_clean, lineno)
            sep = " " if blank_run == 0 else ("\n" * blank_run)
            parts.append(sep + cont_clean)
            blank_run = 0
            next_idx = scan_idx + 1
            scan_idx += 1
            if cont_had_comment:
                break

        return _resolve_core_scalar("".join(parts)), next_idx

    def _parse_value_rhs(
        self,
        line_idx: int,
        parent_indent: int,
        raw_rhs: str,
        prefix: tuple[Any, ...],
        allow_indentless_seq: bool,
    ) -> tuple[Any, int]:
        """Parse the value portion of a mapping or sequence entry."""
        lineno = self._lineno(line_idx)
        if not raw_rhs or raw_rhs.startswith("#"):
            nxt = self._next_content_line(line_idx + 1)
            if nxt is None:
                return None, len(self.raw_lines)
            nxt_idx, nxt_indent, nxt_content = nxt
            if nxt_indent > parent_indent:
                return self._parse_block_node(nxt_idx, nxt_indent, prefix)
            if allow_indentless_seq and nxt_indent == parent_indent and _is_seq_indicator(nxt_content):
                return self._parse_block_sequence(nxt_idx, nxt_indent, prefix)
            return None, nxt_idx

        if raw_rhs[0] in ("[", "{"):
            flow_src, next_idx = self._collect_multiline_flow(line_idx, raw_rhs)
            return _FlowParser(flow_src, lineno, self.line_map, prefix).parse_complete(), next_idx

        if raw_rhs[0] in ('"', "'"):
            return self._collect_multiline_quoted(line_idx, raw_rhs)

        if raw_rhs[0] in ("|", ">"):
            return self._parse_block_scalar(line_idx + 1, parent_indent, raw_rhs, lineno)

        return self._parse_multiline_plain(line_idx, parent_indent, raw_rhs)

    def _parse_block_node(
        self,
        start_idx: int,
        expected_indent: int,
        prefix: tuple[Any, ...],
    ) -> tuple[Any, int]:
        nxt = self._next_content_line(start_idx)
        if nxt is None:
            return None, len(self.raw_lines)
        line_idx, indent, content = nxt
        lineno = self._lineno(line_idx)
        if indent != expected_indent:
            raise YAMLParseError("inconsistent YAML indentation", lineno)
        if _is_seq_indicator(content):
            return self._parse_block_sequence(line_idx, expected_indent, prefix)
        if content[0] in ("[", "{"):
            flow_src, next_idx = self._collect_multiline_flow(line_idx, content)
            return _FlowParser(flow_src, lineno, self.line_map, prefix).parse_complete(), next_idx
        is_map, _, _ = _split_mapping_line(content, lineno)
        if is_map:
            return self._parse_block_mapping(line_idx, expected_indent, prefix)
        if content[0] in ('"', "'"):
            return self._collect_multiline_quoted(line_idx, content)
        if content[0] in ("|", ">"):
            return self._parse_block_scalar(line_idx + 1, expected_indent, content, lineno)
        return self._parse_multiline_plain(line_idx, expected_indent - 1, content)

    def _parse_block_mapping(
        self,
        start_idx: int,
        expected_indent: int,
        prefix: tuple[Any, ...],
        initial_entry: tuple[int, Any, str, int] | None = None,
    ) -> tuple[dict[Any, Any], int]:
        result: dict[Any, Any] = {}
        seen: set[tuple[type, Any]] = set()
        idx = start_idx

        if initial_entry is not None:
            key_line, key, raw_rhs, entry_line_idx = initial_entry
            idx = self._insert_mapping_entry(
                result, seen, expected_indent, prefix, key_line, key, raw_rhs, entry_line_idx
            )

        while True:
            nxt = self._next_content_line(idx)
            if nxt is None:
                return result, len(self.raw_lines)
            line_idx, indent, content = nxt
            lineno = self._lineno(line_idx)
            if indent < expected_indent:
                return result, line_idx
            if indent > expected_indent:
                raise YAMLParseError("unexpected indentation in YAML mapping", lineno)
            if _is_seq_indicator(content):
                return result, line_idx
            is_map, key, raw_rhs = _split_mapping_line(content, lineno)
            if not is_map:
                raise YAMLParseError("expected mapping key: value entry", lineno)
            idx = self._insert_mapping_entry(
                result, seen, expected_indent, prefix, lineno, key, raw_rhs, line_idx
            )

    def _insert_mapping_entry(
        self,
        result: dict[Any, Any],
        seen: set[tuple[type, Any]],
        map_indent: int,
        prefix: tuple[Any, ...],
        key_line: int,
        key: Any,
        raw_rhs: str,
        entry_line_idx: int,
    ) -> int:
        try:
            hash(key)
        except TypeError as exc:
            raise YAMLParseError("unhashable YAML mapping key", key_line) from exc
        sig = (type(key), key)
        if sig in seen:
            raise DuplicateKeyError(key, key_line)
        seen.add(sig)
        key_path = prefix + (key,)
        self.line_map[key_path] = key_line

        val, next_idx = self._parse_value_rhs(
            entry_line_idx, map_indent, raw_rhs, key_path, allow_indentless_seq=True
        )
        result[key] = val
        return next_idx

    def _parse_block_sequence(
        self,
        start_idx: int,
        seq_indent: int,
        prefix: tuple[Any, ...],
        initial_dash: tuple[int, str] | None = None,
    ) -> tuple[list[Any], int]:
        items: list[Any] = []
        item_idx = 0
        idx = start_idx
        pending_initial = initial_dash

        while True:
            if pending_initial is not None:
                line_idx, content = pending_initial
                indent = seq_indent
                pending_initial = None
            else:
                nxt = self._next_content_line(idx)
                if nxt is None:
                    return items, len(self.raw_lines)
                line_idx, indent, content = nxt
                if indent < seq_indent:
                    return items, line_idx
                if indent > seq_indent:
                    raise YAMLParseError("unexpected indentation inside YAML sequence", self._lineno(line_idx))
                if not _is_seq_indicator(content):
                    return items, line_idx

            lineno = self._lineno(line_idx)
            item_path = prefix + (item_idx,)
            self.line_map[item_path] = lineno

            if content == "-":
                after_dash = ""
                elem_indent = seq_indent + 1
            else:
                raw_after = content[1:]
                if raw_after.startswith("\t"):
                    raise YAMLParseError("tab indentation after '-' is not allowed", lineno)
                lead_spaces = len(raw_after) - len(raw_after.lstrip(" "))
                after_dash = raw_after[lead_spaces:]
                elem_indent = seq_indent + 1 + lead_spaces

            if not after_dash or after_dash.startswith("#"):
                val, idx = self._parse_value_rhs(
                    line_idx, seq_indent, "", item_path, allow_indentless_seq=False
                )
                items.append(val)
            elif _is_seq_indicator(after_dash):
                sub_seq, idx = self._parse_block_sequence(
                    line_idx, elem_indent, item_path, initial_dash=(line_idx, after_dash)
                )
                items.append(sub_seq)
            else:
                is_map, sub_key, sub_rhs = _split_mapping_line(after_dash, lineno)
                if is_map:
                    sub_map, idx = self._parse_block_mapping(
                        line_idx + 1,
                        elem_indent,
                        item_path,
                        initial_entry=(lineno, sub_key, sub_rhs, line_idx),
                    )
                    items.append(sub_map)
                else:
                    val, idx = self._parse_value_rhs(
                        line_idx, seq_indent, after_dash, item_path, allow_indentless_seq=False
                    )
                    items.append(val)
            item_idx += 1


if _PYYAML_MOD is not None:

    class _CoreSafeLoader(_PYYAML_MOD.SafeLoader):
        """PyYAML SafeLoader configured for YAML 1.2 Core Schema + duplicate-key detection."""

        def __init__(self, stream: Any) -> None:
            super().__init__(stream)
            self.line_map: dict[tuple[Any, ...], int] = {}
            self.line_offset: int = 0

        def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
            seen: set[tuple[type, Any]] = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=True)
                try:
                    hash(key)
                except TypeError as exc:
                    raise YAMLParseError(
                        "unhashable YAML mapping key", key_node.start_mark.line + 1 + self.line_offset
                    ) from exc
                sig = (type(key), key)
                if sig in seen:
                    raise DuplicateKeyError(key, key_node.start_mark.line + 1 + self.line_offset)
                seen.add(sig)
            return super().construct_mapping(node, deep=deep)

        def record_lines(self, node: Any, prefix: tuple[Any, ...] = ()) -> None:
            if isinstance(node, _PYYAML_MOD.MappingNode):
                for key_node, val_node in node.value:
                    try:
                        key = self.construct_object(key_node, deep=True)
                        hash(key)
                    except Exception:  # noqa: BLE001
                        continue
                    key_path = prefix + (key,)
                    self.line_map.setdefault(key_path, key_node.start_mark.line + 1 + self.line_offset)
                    self.record_lines(val_node, key_path)
            elif isinstance(node, _PYYAML_MOD.SequenceNode):
                for idx, item_node in enumerate(node.value):
                    item_path = prefix + (idx,)
                    self.line_map.setdefault(item_path, item_node.start_mark.line + 1 + self.line_offset)
                    self.record_lines(item_node, item_path)

    def _construct_core_bool(loader: Any, node: Any) -> bool:
        val = loader.construct_scalar(node)
        return val in ("true", "True", "TRUE")

    def _construct_core_int(loader: Any, node: Any) -> int:
        val = loader.construct_scalar(node)
        if val.startswith(("0o", "0O")):
            return int(val[2:], 8)
        if val.startswith(("0x", "0X")):
            return int(val[2:], 16)
        return int(val, 10)

    def _construct_core_float(loader: Any, node: Any) -> float:
        val = loader.construct_scalar(node)
        low = val.lower()
        if low in (".inf", "+.inf"):
            return float("inf")
        if low == "-.inf":
            return float("-inf")
        if low == ".nan":
            return float("nan")
        return float(val)

    _CoreSafeLoader.yaml_implicit_resolvers = {}
    _CoreSafeLoader.add_implicit_resolver("tag:yaml.org,2002:null", _YAML_NULL_RE, ["~", "n", "N", ""])
    _CoreSafeLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
        ["t", "T", "f", "F"],
    )
    _CoreSafeLoader.add_implicit_resolver(
        "tag:yaml.org,2002:int",
        re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"),
        list("-+0123456789"),
    )
    _CoreSafeLoader.add_implicit_resolver(
        "tag:yaml.org,2002:float",
        re.compile(
            r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$"
        ),
        list("-+.0123456789"),
    )
    _CoreSafeLoader.add_constructor("tag:yaml.org,2002:bool", _construct_core_bool)
    _CoreSafeLoader.add_constructor("tag:yaml.org,2002:int", _construct_core_int)
    _CoreSafeLoader.add_constructor("tag:yaml.org,2002:float", _construct_core_float)


def _parse_yaml_mapping_with_lines(
    text: str,
    force_stdlib: bool = False,
    line_offset: int = 0,
) -> tuple[dict[Any, Any], dict[tuple[Any, ...], int]]:
    """Parse YAML text as a mapping, returning `(mapping, key_path_line_map)`."""
    if force_stdlib or yaml is None or _PYYAML_MOD is None:
        parser = _StdlibYAMLBlockParser(text, line_offset=line_offset)
        mapping = parser.parse_root_mapping()
        return mapping, parser.line_map

    loader = _CoreSafeLoader(text)
    loader.line_offset = line_offset
    try:
        node = loader.get_single_node()
        if node is None:
            raise YAMLParseError("frontmatter is empty (expected a YAML mapping)", 1 + line_offset)
        data = loader.construct_document(node)
        loader.record_lines(node)
    except DuplicateKeyError:
        raise
    except YAMLParseError:
        raise
    except _PYYAML_MOD.YAMLError as exc:
        err_line = 1 + line_offset
        mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
        if mark is not None:
            err_line = mark.line + 1 + line_offset
        msg = str(exc).splitlines()[0] if str(exc) else "invalid YAML syntax"
        raise YAMLParseError(msg, err_line) from exc
    finally:
        loader.dispose()

    if not isinstance(data, dict):
        raise YAMLParseError("frontmatter is not a YAML mapping", 1 + line_offset)
    return data, loader.line_map


def parse_yaml_mapping(text: str, force_stdlib: bool = False) -> dict[Any, Any]:
    """Parse a YAML 1.2 Core Schema mapping using PyYAML or the pure-stdlib parser."""
    mapping, _ = _parse_yaml_mapping_with_lines(text, force_stdlib=force_stdlib, line_offset=0)
    return mapping


# ---------------------------------------------------------------------------
# Scalar, Timestamp, Actor, SPDX, and Markdown Helpers
# ---------------------------------------------------------------------------


def is_blank(value: Any) -> bool:
    """SPEC.md §10.2: null, empty string, empty list, and empty mapping equal absent."""
    return value is None or value == "" or value == [] or value == {}


def coerce_lookalike_scalar(value: bool | int | float) -> str:
    """Coerce an unquoted boolean/int/float scalar to its canonical ASCII string (§10.2)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return str(value).lower()
    return str(value)


def parse_timestamp_detail(value: Any) -> tuple[datetime, bool] | None:
    """Parse RFC 3339 `date-time` or `full-date`, returning `(utc_dt, is_date_only)` or `None`."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return None
        return value.astimezone(timezone.utc), False
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc), True
    if not isinstance(value, str):
        return None

    m_date = DATE_RE.match(value)
    if m_date:
        year, month, day = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        try:
            return datetime(year, month, day, 0, 0, 0, tzinfo=timezone.utc), True
        except ValueError:
            return None

    m_dt = DATETIME_RE.match(value)
    if not m_dt:
        return None

    year = int(m_dt.group(1))
    month = int(m_dt.group(2))
    day = int(m_dt.group(3))
    hour = int(m_dt.group(4))
    minute = int(m_dt.group(5))
    second = int(m_dt.group(6))
    frac = m_dt.group(7) or ""
    tz_raw = m_dt.group(8)
    micro = int(frac[:6].ljust(6, "0")) if frac else 0

    if tz_raw in ("Z", "z"):
        tz = timezone.utc
    else:
        sign = -1 if m_dt.group(9) == "-" else 1
        tz_h = int(m_dt.group(10))
        tz_m = int(m_dt.group(11))
        if tz_h > 23 or tz_m > 59:
            return None
        tz = timezone(sign * timedelta(hours=tz_h, minutes=tz_m))

    try:
        dt = datetime(year, month, day, hour, minute, second, micro, tzinfo=tz)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc), False


def parse_timestamp(value: Any) -> datetime | None:
    """Parse RFC 3339 `date-time` or `full-date` to UTC `datetime`, or return `None`."""
    res = parse_timestamp_detail(value)
    return res[0] if res is not None else None


def is_valid_calendar_date(value: str) -> bool:
    """Return True if `value` is a valid ISO 8601 `YYYY-MM-DD` calendar date."""
    res = parse_timestamp_detail(value)
    return res is not None and res[1]


def is_valid_actor(value: Any) -> bool:
    """Check actor string syntax per SPEC.md §8."""
    if not isinstance(value, str):
        return False
    return bool(ACTOR_PRODUCER_RE.match(value) or ACTOR_SCHEME_RE.match(value))


_SPDX_ID_RE = re.compile(r"^(?:DocumentRef-[A-Za-z0-9.-]+:)?[A-Za-z0-9.-]+\+?$")
_SPDX_EXC_RE = re.compile(r"^[A-Za-z0-9.-]+$")
_SPDX_TOKEN_RE = re.compile(r"\s*(\(|\)|[^\s()]+)\s*")


def is_valid_spdx(expr: str) -> bool:
    """Validate an SPDX license expression string (simple IDs, WITH, AND, OR, parentheses)."""
    if not expr or not expr.strip():
        return False
    tokens: list[str] = []
    pos = 0
    while pos < len(expr):
        m = _SPDX_TOKEN_RE.match(expr, pos)
        if not m:
            return False
        tokens.append(m.group(1))
        pos = m.end()
    if not tokens:
        return False

    idx = 0

    def parse_or() -> bool:
        nonlocal idx
        if not parse_and():
            return False
        while idx < len(tokens) and tokens[idx] == "OR":
            idx += 1
            if not parse_and():
                return False
        return True

    def parse_and() -> bool:
        nonlocal idx
        if not parse_term():
            return False
        while idx < len(tokens) and tokens[idx] == "AND":
            idx += 1
            if not parse_term():
                return False
        return True

    def parse_term() -> bool:
        nonlocal idx
        if idx >= len(tokens):
            return False
        tok = tokens[idx]
        if tok == "(":
            idx += 1
            if not parse_or():
                return False
            if idx >= len(tokens) or tokens[idx] != ")":
                return False
            idx += 1
            return True
        if tok in ("(", ")", "AND", "OR", "WITH") or not _SPDX_ID_RE.match(tok):
            return False
        if tok.startswith("DocumentRef-") and ":LicenseRef-" not in tok:
            return False
        idx += 1
        if idx < len(tokens) and tokens[idx] == "WITH":
            idx += 1
            if idx >= len(tokens):
                return False
            exc_tok = tokens[idx]
            if exc_tok in ("(", ")", "AND", "OR", "WITH") or not _SPDX_EXC_RE.match(exc_tok):
                return False
            idx += 1
        return True

    return parse_or() and idx == len(tokens)


def _split_lines(text: str) -> list[str]:
    """Split text on `\\n` / `\\r\\n` without splitting on exotic Unicode separators."""
    if not text:
        return []
    raw = text.split("\n")
    if raw[-1] == "":
        raw.pop()
    return [ln[:-1] if ln.endswith("\r") else ln for ln in raw]


def _strip_inline_code(line: str) -> str:
    """Remove CommonMark inline backtick code spans in O(N) time."""
    if "`" not in line:
        return line
    out: list[str] = []
    idx = 0
    length = len(line)
    while idx < length:
        if line[idx] != "`":
            out.append(line[idx])
            idx += 1
            continue
        run_end = idx
        while run_end < length and line[run_end] == "`":
            run_end += 1
        ticks = line[idx:run_end]
        tick_len = len(ticks)
        # Find matching closing backtick run of identical length
        search = run_end
        closed_at = -1
        while search < length:
            pos = line.find(ticks, search)
            if pos == -1:
                break
            after = pos + tick_len
            before_ok = pos == 0 or line[pos - 1] != "`"
            after_ok = after == length or line[after] != "`"
            if before_ok and after_ok:
                closed_at = after
                break
            search = pos + 1
            while search < length and line[search] == "`":
                search += 1
        if closed_at != -1:
            out.append(" ")
            idx = closed_at
        else:
            out.append(ticks)
            idx = run_end
    return "".join(out)


def _iter_markdown_prose_lines(lines: list[str], start_lineno: int = 1):
    """Yield `(lineno, raw_line, code_stripped_line)` outside fenced and indented code blocks."""
    fence_char: str | None = None
    fence_len = 0
    for offset, line in enumerate(lines):
        lineno = start_lineno + offset
        if fence_char is None:
            m_open = FENCE_OPEN_RE.match(line)
            if m_open:
                marker = m_open.group(1)
                info = m_open.group(2)
                if marker[0] != "`" or "`" not in info:
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue
            if line.startswith(("    ", "\t")):
                continue
            yield lineno, line, _strip_inline_code(line)
        else:
            stripped = line.lstrip(" ")
            leading = len(line) - len(stripped)
            if leading <= 3 and stripped.startswith(fence_char * fence_len):
                idx = 0
                while idx < len(stripped) and stripped[idx] == fence_char:
                    idx += 1
                if stripped[idx:].strip(" \t") == "":
                    fence_char = None
                    fence_len = 0
            continue


def _is_within(child: Path, parent: Path) -> bool:
    """Return True if `child` equals `parent` or resides inside `parent`."""
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def split_frontmatter(
    text: str,
    force_stdlib: bool = False,
) -> tuple[str, dict[Any, Any], dict[tuple[Any, ...], int], list[str], int, tuple[Any, ...]]:
    """Split frontmatter and body lines per SPEC.md §4.

    Returns `(state, meta, line_map, body_lines, body_start_line, err_info)`.
    `state` is `"ok"`, `"absent"`, `"duplicate"`, or `"error"`.
    """
    lines = _split_lines(text)
    if not lines or lines[0] != "---":
        return "absent", {}, {}, lines, 1, ()

    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            yaml_block = "\n".join(lines[1:idx])
            body_lines = lines[idx + 1 :]
            body_start = idx + 2
            try:
                meta, line_map = _parse_yaml_mapping_with_lines(
                    yaml_block, force_stdlib=force_stdlib, line_offset=1
                )
            except DuplicateKeyError as exc:
                return "duplicate", {}, {}, body_lines, body_start, (exc.line, exc.key)
            except YAMLParseError as exc:
                return "error", {}, {}, body_lines, body_start, (exc.line, exc.message)
            return "ok", meta, line_map, body_lines, body_start, ()

    return "error", {}, {}, [], len(lines) + 1, (1, "opening --- frontmatter delimiter has no closing --- line")


# ---------------------------------------------------------------------------
# Validator Data Models & Core Engine
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    path: str
    line: int | None
    level: str  # "error" | "warning" | "info"
    code: str
    message: str


@dataclass
class PathEntry:
    value: str
    line: int


@dataclass
class BlockerEntry:
    raw: Any
    line: int


@dataclass
class ItemRecord:
    path: Path
    rel_path: str
    is_archived: bool
    meta: dict[Any, Any]
    line_map: dict[tuple[Any, ...], int]
    status: Any
    effective_id: str
    id_line: int
    capabilities: list[tuple[str, int]] = field(default_factory=list)
    blockers: list[BlockerEntry] = field(default_factory=list)
    has_invalid_blocker: bool = False
    superseded_by: str | None = None
    superseded_line: int = 1
    start_from: list[PathEntry] = field(default_factory=list)
    deliver_to: list[PathEntry] = field(default_factory=list)
    outputs: list[PathEntry] = field(default_factory=list)
    blockers_satisfied: bool = True


class Validator:
    """Reference validator for Open Queue Format (OQF) v0.1 bundles."""

    def __init__(self, bundle: Path, now: datetime, force_stdlib_yaml: bool = False) -> None:
        self.bundle = Path(os.path.realpath(str(bundle)))
        self.now = now
        self.force_stdlib_yaml = force_stdlib_yaml
        self.findings: list[Finding] = []
        self.files_checked = 0
        self.items_checked = 0
        self.oqf_version: str | None = None
        self.workspace_root: Path = self.bundle
        self.declared_capabilities: set[str] = set()
        self.items: list[ItemRecord] = []
        self.handoff_focus_refs: list[tuple[Path, str, int]] = []
        self.markdown_bodies: list[tuple[Path, list[str], int]] = []
        self._asset_symlinks: list[tuple[Path, Path]] = []

    # ---- finding helpers ----------------------------------------------------

    def _rel(self, path: Path | str) -> str:
        if isinstance(path, str):
            return path
        if path == self.bundle:
            return "."
        return path.relative_to(self.bundle).as_posix()

    def add(self, path: Path | str, line: int | None, level: str, code: str, message: str) -> None:
        self.findings.append(Finding(self._rel(path), line, level, code, message))

    def error(self, path: Path | str, line: int | None, code: str, message: str) -> None:
        self.add(path, line, "error", code, message)

    def warn(self, path: Path | str, line: int | None, code: str, message: str) -> None:
        self.add(path, line, "warning", code, message)

    def info(self, path: Path | str, line: int | None, code: str, message: str) -> None:
        self.add(path, line, "info", code, message)

    @staticmethod
    def _line_of(line_map: dict[tuple[Any, ...], int], *key_path: Any, default: int = 1) -> int:
        for depth in range(len(key_path), 0, -1):
            ln = line_map.get(key_path[:depth])
            if ln is not None:
                return ln
        return default

    # ---- workspace_root & bundle enumeration --------------------------------

    def _determine_initial_workspace_root(self) -> Path:
        """Resolve `<workspace_root>` via §7.1 Steps 2 and 3 (Step 1 overrides if root index.md sets it)."""
        for candidate in (self.bundle, *self.bundle.parents):
            if os.path.lexists(str(candidate / ".git")):
                return Path(os.path.realpath(str(candidate)))
        return self.bundle

    def _enumerate_bundle_files(self) -> list[Path]:
        """Walk `<bundle_root>` deterministically, skipping dot-paths and guarding symlinks (§3.2)."""
        md_files: list[Path] = []
        visited_dirs: set[tuple[int, int]] = set()
        try:
            root_stat = os.stat(str(self.bundle))
            visited_dirs.add((root_stat.st_dev, root_stat.st_ino))
        except OSError:
            return md_files

        def walk_dir(current: Path) -> None:
            try:
                entries = sorted(os.scandir(str(current)), key=lambda e: e.name)
            except OSError:
                return
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                entry_path = current / entry.name
                if entry.is_symlink():
                    real_target = Path(os.path.realpath(entry.path))
                    is_target_dir = os.path.isdir(entry.path)
                    if is_target_dir or entry.name.endswith(".md"):
                        if not _is_within(real_target, self.bundle):
                            self.warn(
                                entry_path,
                                None,
                                "W113",
                                f"symbolic link escapes bundle root ({real_target})",
                            )
                            continue
                        if not os.path.exists(entry.path):
                            continue
                    else:
                        self._asset_symlinks.append((entry_path, real_target))
                        continue

                try:
                    is_dir = entry.is_dir(follow_symlinks=True)
                    is_file = entry.is_file(follow_symlinks=True)
                except OSError:
                    continue

                if is_dir:
                    try:
                        st = os.stat(entry.path)
                    except OSError:
                        continue
                    dev_ino = (st.st_dev, st.st_ino)
                    if dev_ino in visited_dirs:
                        continue
                    visited_dirs.add(dev_ino)
                    walk_dir(entry_path)
                elif is_file and entry.name.endswith(".md"):
                    md_files.append(entry_path)

        walk_dir(self.bundle)
        return md_files

    # ---- main execution -----------------------------------------------------

    def run(self) -> None:
        self.workspace_root = self._determine_initial_workspace_root()
        md_files = self._enumerate_bundle_files()
        root_index = self.bundle / "index.md"
        has_root_index = root_index in md_files

        if not has_root_index:
            self.error(
                "index.md",
                None,
                "E001",
                'missing required bundle-root index.md; fix: create index.md with ---\\noqf_version: "0.1"\\n---',
            )

        # Process root index.md first so workspace_root & declared capabilities are settled
        if has_root_index:
            self._process_file(root_index)
        for asset_path, real_target in self._asset_symlinks:
            if not _is_within(real_target, self.workspace_root):
                self.warn(
                    asset_path,
                    None,
                    "W113",
                    f"asset symbolic link escapes workspace_root ({real_target})",
                )
        for md_path in md_files:
            if md_path == root_index:
                continue
            self._process_file(md_path)

        self._check_cross_bundle_rules()
        self._check_all_markdown_bodies()
        self.findings.sort(
            key=lambda f: (
                f.path,
                f.line if f.line is not None else 0,
                LEVEL_ORDER.get(f.level, 9),
                f.code,
                f.message,
            )
        )

    def _process_file(self, path: Path) -> None:
        self.files_checked += 1
        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            self.error(path, 1, "E002", f"cannot read file: {exc}")
            return
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            self.error(path, 1, "E002", f"file is not valid UTF-8: {exc}")
            return

        name = path.name
        if name == "index.md":
            self._check_index(path, text)
        elif name == "handoff.md":
            self._check_handoff(path, text, len(raw_bytes))
        elif name == "triage.md":
            self._check_triage(path, text, len(raw_bytes))
        elif name == "log.md":
            self._check_log(path, text)
        else:
            self._check_candidate_item(path, text)

    def _parse_frontmatter(
        self, path: Path, text: str
    ) -> tuple[str, dict[Any, Any], dict[tuple[Any, ...], int], list[str], int]:
        state, meta, line_map, body_lines, body_start, err_info = split_frontmatter(
            text, force_stdlib=self.force_stdlib_yaml
        )
        if state == "duplicate":
            dup_line, dup_key = err_info
            self.error(path, dup_line, "E003", f"duplicate YAML key {dup_key!r} in frontmatter mapping")
        elif state == "error":
            err_line, err_msg = err_info
            self.error(path, err_line, "E002", f"invalid frontmatter block: {err_msg}")
        return state, meta, line_map, body_lines, body_start

    # ---- reserved file checks (§9) ------------------------------------------

    def _check_index(self, path: Path, text: str) -> None:
        lines = _split_lines(text)
        if path.parent != self.bundle:
            if lines and lines[0] == "---":
                self.error(
                    path,
                    1,
                    "E004",
                    "subdirectory index.md must not contain YAML frontmatter (only the bundle root index.md declares oqf_version); fix: remove the leading '---' YAML block",
                )
                # Skip past frontmatter block if closed so body links can still be scanned cleanly
                _, _, _, body_lines, body_start, _ = split_frontmatter(
                    text, force_stdlib=self.force_stdlib_yaml
                )
                self.markdown_bodies.append((path, body_lines, body_start))
            else:
                self.markdown_bodies.append((path, lines, 1))
            return

        state, meta, line_map, body_lines, body_start = self._parse_frontmatter(path, text)
        self.markdown_bodies.append((path, body_lines, body_start))
        if state == "absent":
            self.error(
                path,
                1,
                "E001",
                'root index.md must begin with YAML frontmatter declaring oqf_version (e.g. "0.1"); fix: add leading ---\\noqf_version: "0.1"\\n--- frontmatter to index.md',
            )
            return
        if state != "ok":
            return

        # Required oqf_version
        ver_line = self._line_of(line_map, "oqf_version")
        raw_ver = meta.get("oqf_version")
        if is_blank(raw_ver) or (isinstance(raw_ver, str) and not raw_ver.strip()):
            self.error(
                path,
                ver_line,
                "E001",
                'root index.md must declare a non-empty string oqf_version (e.g. "0.1"); fix: add oqf_version: "0.1" to index.md frontmatter',
            )
        elif not isinstance(raw_ver, str):
            self.error(
                path,
                ver_line,
                "E001",
                f'oqf_version must be a quoted string (e.g. "0.1"), not {type(raw_ver).__name__} {raw_ver!r}; fix: quote the version string as oqf_version: "0.1"',
            )
        else:
            self.oqf_version = raw_ver

        # Optional workspace_root (§7.1 Step 1)
        if "workspace_root" in meta and not is_blank(meta.get("workspace_root")):
            ws_val = meta.get("workspace_root")
            ws_line = self._line_of(line_map, "workspace_root")
            if not isinstance(ws_val, str) or not ws_val.strip():
                self.warn(
                    path,
                    ws_line,
                    "W113",
                    f"invalid workspace_root {ws_val!r} in root index.md; falling back to bundle root",
                )
                self.workspace_root = self.bundle
            else:
                candidate = self.bundle / ws_val
                real_ws = Path(os.path.realpath(str(candidate)))
                if not os.path.isdir(str(candidate)) or not _is_within(self.bundle, real_ws):
                    self.warn(
                        path,
                        ws_line,
                        "W113",
                        f"workspace_root {ws_val!r} must exist as a directory containing bundle root; "
                        "falling back to bundle root",
                    )
                    self.workspace_root = self.bundle
                else:
                    self.workspace_root = real_ws

        # Optional string fields: title, description, license
        self._check_optional_string(path, meta, line_map, "title")
        self._check_optional_string(path, meta, line_map, "description")
        lic_val = self._check_optional_string(path, meta, line_map, "license")
        if lic_val is not None and not is_valid_spdx(lic_val):
            self.warn(
                path,
                self._line_of(line_map, "license"),
                "W116",
                f"license {lic_val!r} is not a valid SPDX license expression",
            )

        # Optional capabilities dictionary
        raw_caps = meta.get("capabilities")
        if not is_blank(raw_caps):
            caps_line = self._line_of(line_map, "capabilities")
            if not isinstance(raw_caps, dict):
                self.warn(
                    path,
                    caps_line,
                    "W104",
                    "root index.md capabilities must be a mapping of capability slugs to descriptions",
                )
            else:
                for slug_key, desc_val in raw_caps.items():
                    k_line = self._line_of(line_map, "capabilities", slug_key, default=caps_line)
                    if not isinstance(slug_key, str) or not CAPABILITY_RE.match(slug_key):
                        self.warn(
                            path,
                            k_line,
                            "W105",
                            f"capability slug {slug_key!r} does not match ^[a-z0-9][a-z0-9_-]*$",
                        )
                    else:
                        self.declared_capabilities.add(slug_key)
                    if not is_blank(desc_val) and not isinstance(desc_val, str):
                        self.warn(
                            path,
                            k_line,
                            "W115",
                            f"capabilities.{slug_key} description should be a string, found {type(desc_val).__name__}",
                        )

        self._check_unknown_keys(path, meta, line_map, INDEX_KNOWN_KEYS)

    def _check_handoff(self, path: Path, text: str, byte_len: int) -> None:
        if path.parent != self.bundle:
            self.warn(path, 1, "W114", "handoff.md should only be placed at the bundle root")

        lines = _split_lines(text)
        if len(lines) > HANDOFF_MAX_LINES or byte_len > HANDOFF_MAX_BYTES:
            self.warn(
                path,
                1,
                "W117",
                f"handoff.md exceeds bloat ceiling ({len(lines)}/{HANDOFF_MAX_LINES} lines, "
                f"{byte_len}/{HANDOFF_MAX_BYTES} bytes)",
            )

        state, meta, line_map, body_lines, body_start = self._parse_frontmatter(path, text)
        self.markdown_bodies.append((path, body_lines, body_start))
        if state != "ok":
            return

        if not is_blank(meta.get("updated_at")):
            self._check_timestamp_field(
                path,
                "updated_at",
                meta.get("updated_at"),
                self._line_of(line_map, "updated_at"),
                require_datetime=True,
            )
        if not is_blank(meta.get("updated_by")):
            by_val = meta.get("updated_by")
            by_line = self._line_of(line_map, "updated_by")
            if not is_valid_actor(by_val):
                self.warn(
                    path,
                    by_line,
                    "W103",
                    f"updated_by {by_val!r} is not a valid actor (<producer>/<version> or <scheme>:<id>)",
                )

        for focus_id, focus_line in self._normalize_string_list(path, meta, line_map, "focus"):
            self.handoff_focus_refs.append((path, focus_id, focus_line))

        self._check_unknown_keys(path, meta, line_map, HANDOFF_KNOWN_KEYS)

    def _check_triage(self, path: Path, text: str, byte_len: int) -> None:
        if path.parent != self.bundle:
            self.warn(path, 1, "W114", "triage.md should only be placed at the bundle root")

        lines = _split_lines(text)
        if lines and lines[0] == "---":
            self.error(
                path,
                1,
                "E006",
                "triage.md must not contain YAML frontmatter; fix: remove the leading '---' YAML block and start directly with Markdown headings or '- [ ]' bullets",
            )

        open_bullets = 0
        top_indent: int | None = None
        for _, raw_line, _ in _iter_markdown_prose_lines(lines, start_lineno=1):
            if THEMATIC_BREAK_RE.match(raw_line):
                top_indent = None
                continue
            if raw_line.lstrip(" ").startswith("#"):
                top_indent = None
                continue
            m_bul = LIST_BULLET_RE.match(raw_line)
            if m_bul:
                indent = len(m_bul.group(1))
                if top_indent is None or indent <= top_indent:
                    top_indent = indent
                    if TOP_OPEN_BULLET_RE.match(raw_line):
                        open_bullets += 1

        if open_bullets > TRIAGE_MAX_BULLETS or byte_len > TRIAGE_MAX_BYTES:
            self.warn(
                path,
                1,
                "W117",
                f"triage.md exceeds bloat ceiling ({open_bullets}/{TRIAGE_MAX_BULLETS} open bullets, "
                f"{byte_len}/{TRIAGE_MAX_BYTES} bytes)",
            )
        self.markdown_bodies.append((path, lines, 1))

    def _check_log(self, path: Path, text: str) -> None:
        lines = _split_lines(text)
        scan_lines = lines
        scan_start = 1
        if lines and lines[0] == "---":
            self.error(
                path,
                1,
                "E006",
                "log.md must not contain YAML frontmatter; fix: remove the leading '---' YAML block and start directly with '# ...' or '## YYYY-MM-DD' headings",
            )
            for idx in range(1, len(lines)):
                if lines[idx] == "---":
                    scan_lines = lines[idx + 1 :]
                    scan_start = idx + 2
                    break

        dates: list[tuple[int, str]] = []
        for lineno, raw_line, _ in _iter_markdown_prose_lines(scan_lines, start_lineno=scan_start):
            m_h2 = ATX_H2_RE.match(raw_line)
            if m_h2:
                heading = (m_h2.group(1) or "").strip()
                if is_valid_calendar_date(heading):
                    dates.append((lineno, heading))
                else:
                    self.error(
                        path,
                        lineno,
                        "E005",
                        f"log.md level-2 heading must be a valid YYYY-MM-DD date; found {heading!r}",
                    )

        for (_, prev_date), (lineno, curr_date) in zip(dates, dates[1:]):
            if curr_date == prev_date:
                self.warn(
                    path,
                    lineno,
                    "W116",
                    f"duplicate date heading {curr_date} in log.md",
                )
            elif curr_date > prev_date:
                self.warn(
                    path,
                    lineno,
                    "W116",
                    f"out-of-order date heading {curr_date} follows {prev_date} in log.md; newest date must come first",
                )

        self.markdown_bodies.append((path, scan_lines, scan_start))

    # ---- item classification and field checks (§§4-6, §10) ------------------

    def _check_candidate_item(self, path: Path, text: str) -> None:
        state, meta, line_map, body_lines, body_start = self._parse_frontmatter(path, text)
        if state == "absent":
            self.warn(path, 1, "W114", "non-item Markdown file has no YAML frontmatter")
            return
        if state != "ok":
            return

        raw_status = meta.get("status")
        if is_blank(raw_status) or (isinstance(raw_status, str) and not raw_status.strip()):
            self.warn(
                path,
                self._line_of(line_map, "status"),
                "W114",
                "non-item Markdown file has missing or blank status in frontmatter",
            )
            return

        # Classified as an OQF item (§3.2 rule 2)
        self.items_checked += 1
        self.markdown_bodies.append((path, body_lines, body_start))
        rel_parts = path.relative_to(self.bundle).parts
        is_archived = len(rel_parts) >= 2 and rel_parts[0] == "archive"
        rel_posix = path.relative_to(self.bundle).as_posix()

        # Validate status
        status_line = self._line_of(line_map, "status")
        status_val: Any = raw_status
        if not isinstance(raw_status, str):
            self.warn(
                path,
                status_line,
                "W115",
                f"status should be a string, found {type(raw_status).__name__} {raw_status!r}",
            )
        if not isinstance(status_val, str) or status_val not in STATUSES:
            if str(status_val).strip().lower() in _CLAIM_SYNONYM_STATUSES:
                status_msg = (
                    f"unknown status value {status_val!r}; expected one of {sorted(STATUSES)} "
                    f"(OQF has no {status_val!r} status; fix: keep 'status: open' and add a 'claim: {{by, at, expires_at}}' mapping)"
                )
            else:
                status_msg = (
                    f"unknown status value {status_val!r}; expected one of {sorted(STATUSES)}; "
                    "fix: set 'status' to one of 'triage', 'open', 'blocked', 'needs-human', 'done', or 'dropped'"
                )
            self.warn(
                path,
                status_line,
                "W105",
                status_msg,
            )

        is_terminal = isinstance(status_val, str) and status_val in TERMINAL_STATUSES
        if is_archived and not is_terminal:
            self.warn(
                path,
                status_line,
                "W114",
                f"non-terminal item inside archive/ has status {status_val!r}; only 'done' or 'dropped' items belong in archive/",
            )

        # Effective id & filename alignment (§4.2)
        stem = path.name[:-3]
        id_line = self._line_of(line_map, "id")
        explicit_id = self._check_optional_string(path, meta, line_map, "id")
        if explicit_id is not None:
            effective_id = explicit_id
            if not (stem == effective_id or stem.startswith(effective_id + "-")):
                self.warn(
                    path,
                    id_line,
                    "W106",
                    f"explicit id {effective_id!r} does not match filename {path.name!r} (expected {effective_id}.md or {effective_id}-*.md)",
                )
        else:
            effective_id = stem
            id_line = 1

        if not ID_RE.match(effective_id):
            self.warn(
                path,
                id_line,
                "W106",
                f"effective id {effective_id!r} does not match ^[a-z0-9][a-z0-9._-]{{0,63}}$",
            )

        # Descriptive & enum fields
        self._check_optional_string(path, meta, line_map, "title")
        self._check_optional_string(path, meta, line_map, "description")
        self._normalize_string_list(path, meta, line_map, "tags")
        self._check_enum_field(path, meta, line_map, "priority", PRIORITIES)
        self._check_enum_field(path, meta, line_map, "effort", EFFORTS)
        mode_val = self._check_enum_field(path, meta, line_map, "mode", MODES)

        # Capabilities
        cap_entries: list[tuple[str, int]] = []
        for slug, cap_line in self._normalize_string_list(path, meta, line_map, "capabilities"):
            if not CAPABILITY_RE.match(slug):
                self.warn(
                    path,
                    cap_line,
                    "W105",
                    f"capability slug {slug!r} does not match ^[a-z0-9][a-z0-9_-]*$",
                )
            else:
                cap_entries.append((slug, cap_line))

        # Timestamps: not_before & due (§5.4)
        if not is_blank(meta.get("not_before")):
            self._check_timestamp_field(
                path,
                "not_before",
                meta.get("not_before"),
                self._line_of(line_map, "not_before"),
                require_datetime=False,
            )

        due_dt: datetime | None = None
        if not is_blank(meta.get("due")):
            due_dt = self._check_timestamp_field(
                path,
                "due",
                meta.get("due"),
                self._line_of(line_map, "due"),
                require_datetime=False,
            )
        if not is_terminal and due_dt is not None and self.now >= due_dt:
            self.info(
                path,
                self._line_of(line_map, "due"),
                "I201",
                f"item is overdue (due {meta.get('due')!r} <= now)",
            )

        # Lease / claim (§5.2)
        self._check_claim(path, meta, line_map, is_terminal, status_val)

        # Dependencies & superseded_by (§5.1, §5.3)
        blockers, has_invalid_blocker = self._extract_blocked_by(path, meta, line_map)
        blocked_reason = self._check_optional_string(path, meta, line_map, "blocked_reason")
        if (
            status_val == "blocked"
            and not is_blank(meta.get("blocked_by"))
            and (blocked_reason is None or not blocked_reason.strip())
        ):
            self.warn(
                path,
                self._line_of(line_map, "blocked_by"),
                "W108",
                "status: blocked item declares blocked_by without blocked_reason; use status: open for in-bundle prerequisites or set blocked_reason",
            )

        superseded_by = self._check_optional_string(path, meta, line_map, "superseded_by")
        superseded_line = self._line_of(line_map, "superseded_by")
        if not is_blank(meta.get("superseded_by")) and status_val != "dropped":
            self.warn(
                path,
                superseded_line,
                "W108",
                f"superseded_by is only valid when status is 'dropped' (found status {status_val!r})",
            )

        # Context, deliverables, completion criteria (§6.1-§6.3)
        start_from = [
            PathEntry(val, ln) for val, ln in self._normalize_string_list(path, meta, line_map, "start_from")
        ]
        deliver_to = [
            PathEntry(val, ln) for val, ln in self._normalize_string_list(path, meta, line_map, "deliver_to")
        ]
        outputs = [
            PathEntry(val, ln) for val, ln in self._normalize_string_list(path, meta, line_map, "outputs")
        ]
        done_when = self._normalize_string_list(path, meta, line_map, "done_when")
        if mode_val == "autonomous" and not any(entry.strip() for entry, _ in done_when):
            self.warn(
                path,
                self._line_of(line_map, "mode"),
                "W109",
                "mode: autonomous requires at least one non-blank done_when completion criterion; fix: add at least one concrete check to 'done_when: [...]' or use 'mode: interactive'",
            )

        # created, resolved, verified (§6.3, §6.4)
        self._check_created(path, meta, line_map)
        resolved_at = self._check_resolved(path, meta, line_map, is_terminal, status_val)
        self._check_verified(path, meta, line_map, resolved_at)

        # Unknown top-level keys
        self._check_unknown_keys(path, meta, line_map, ITEM_KNOWN_KEYS)

        self.items.append(
            ItemRecord(
                path=path,
                rel_path=rel_posix,
                is_archived=is_archived,
                meta=meta,
                line_map=line_map,
                status=status_val,
                effective_id=effective_id,
                id_line=id_line,
                capabilities=cap_entries,
                blockers=blockers,
                has_invalid_blocker=has_invalid_blocker,
                superseded_by=superseded_by,
                superseded_line=superseded_line,
                start_from=start_from,
                deliver_to=deliver_to,
                outputs=outputs,
            )
        )

    # ---- item field helpers -------------------------------------------------

    def _check_optional_string(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        key: str,
    ) -> str | None:
        raw = meta.get(key)
        if is_blank(raw):
            return None
        ln = self._line_of(line_map, key)
        if isinstance(raw, str):
            return raw
        if isinstance(raw, (bool, int, float)):
            coerced = coerce_lookalike_scalar(raw)
            self.warn(
                path,
                ln,
                "W115",
                f"{key} should be a quoted string; YAML parsed unquoted {type(raw).__name__} {raw!r} (coerced to {coerced!r})",
            )
            return coerced
        self.warn(
            path,
            ln,
            "W115",
            f"{key} expects a string scalar, found {type(raw).__name__}",
        )
        return None

    def _check_enum_field(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        key: str,
        allowed: frozenset[str],
    ) -> str | None:
        raw = meta.get(key)
        if is_blank(raw):
            return None
        ln = self._line_of(line_map, key)
        if not isinstance(raw, str):
            self.warn(
                path,
                ln,
                "W115",
                f"{key} should be a string, found {type(raw).__name__} {raw!r}",
            )
            self.warn(
                path,
                ln,
                "W105",
                f"unknown {key} value {raw!r}; expected one of {sorted(allowed)}",
            )
            return None
        if raw not in allowed:
            self.warn(
                path,
                ln,
                "W105",
                f"unknown {key} value {raw!r}; expected one of {sorted(allowed)}",
            )
            return None
        return raw

    def _normalize_string_list(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        key: str,
    ) -> list[tuple[str, int]]:
        raw = meta.get(key)
        if is_blank(raw):
            return []
        key_line = self._line_of(line_map, key)
        if isinstance(raw, list):
            seq = raw
            promoted = False
        elif isinstance(raw, dict):
            self.warn(
                path,
                key_line,
                "W115",
                f"{key} expects a YAML list of strings, found mapping (ignored); fix: wrap the value in a YAML list (e.g. [value])",
            )
            return []
        else:
            self.warn(
                path,
                key_line,
                "W115",
                f"{key} expects a YAML list; {type(raw).__name__} was promoted to a 1-item list; fix: wrap the value in a YAML list (e.g. [value])",
            )
            seq = [raw]
            promoted = True

        out: list[tuple[str, int]] = []
        for idx, elem in enumerate(seq):
            elem_line = key_line if promoted else self._line_of(line_map, key, idx, default=key_line)
            if elem is None or elem == "" or elem == [] or elem == {} or (isinstance(elem, str) and not elem.strip()):
                self.warn(
                    path,
                    elem_line,
                    "W115",
                    f"{key}[{idx}] is blank and will be ignored",
                )
            elif isinstance(elem, str):
                out.append((elem, elem_line))
            elif isinstance(elem, (bool, int, float)):
                coerced = coerce_lookalike_scalar(elem)
                self.warn(
                    path,
                    elem_line,
                    "W115",
                    f"{key}[{idx}] should be a quoted string; YAML parsed {type(elem).__name__} {elem!r}",
                )
                out.append((coerced, elem_line))
            else:
                self.warn(
                    path,
                    elem_line,
                    "W115",
                    f"{key}[{idx}] expects a string scalar, found {type(elem).__name__}",
                )
        return out

    def _extract_blocked_by(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
    ) -> tuple[list[BlockerEntry], bool]:
        raw = meta.get("blocked_by")
        if is_blank(raw):
            return [], False
        key_line = self._line_of(line_map, "blocked_by")
        if isinstance(raw, list):
            seq = raw
            promoted = False
        elif isinstance(raw, dict):
            self.warn(
                path,
                key_line,
                "W115",
                "blocked_by expects a YAML list of item IDs, found mapping; fix: wrap the value in a YAML list (e.g. [value])",
            )
            return [BlockerEntry(raw=raw, line=key_line)], True
        else:
            self.warn(
                path,
                key_line,
                "W115",
                f"blocked_by expects a YAML list; {type(raw).__name__} was promoted to a 1-item list; fix: wrap the value in a YAML list (e.g. [value])",
            )
            seq = [raw]
            promoted = True

        entries: list[BlockerEntry] = []
        has_invalid = False
        for idx, elem in enumerate(seq):
            elem_line = key_line if promoted else self._line_of(line_map, "blocked_by", idx, default=key_line)
            if elem is None or elem == "" or (isinstance(elem, str) and not elem.strip()):
                self.warn(
                    path,
                    elem_line,
                    "W115",
                    f"blocked_by[{idx}] is blank; blockers_satisfied fails closed to false",
                )
                has_invalid = True
            elif isinstance(elem, str):
                entries.append(BlockerEntry(raw=elem, line=elem_line))
            elif isinstance(elem, (bool, int, float)):
                coerced = coerce_lookalike_scalar(elem)
                self.warn(
                    path,
                    elem_line,
                    "W115",
                    f"blocked_by[{idx}] should be a quoted string; YAML parsed {type(elem).__name__} {elem!r} (coerced to {coerced!r})",
                )
                entries.append(BlockerEntry(raw=coerced, line=elem_line))
            else:
                has_invalid = True
                entries.append(BlockerEntry(raw=elem, line=elem_line))
        return entries, has_invalid

    def _check_timestamp_field(
        self,
        path: Path,
        field_name: str,
        value: Any,
        line: int,
        require_datetime: bool,
    ) -> datetime | None:
        parsed = parse_timestamp_detail(value)
        if parsed is None:
            self.warn(
                path,
                line,
                "W101",
                f'{field_name} {value!r} is not a valid RFC 3339 timestamp with UTC \'Z\' or numeric offset; fix: use a quoted RFC 3339 UTC timestamp formatted as "YYYY-MM-DDTHH:MM:SSZ" (run: date -u +%Y-%m-%dT%H:%M:%SZ)',
            )
            return None
        dt, is_date_only = parsed
        if require_datetime and is_date_only:
            self.warn(
                path,
                line,
                "W102",
                f"{field_name} {value!r} uses date-only full-date; write a full RFC 3339 date-time",
            )
        return dt

    def _check_claim(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        is_terminal: bool,
        status_val: Any = None,
    ) -> None:
        raw_claim = meta.get("claim")
        if is_blank(raw_claim):
            return
        claim_line = self._line_of(line_map, "claim")
        if is_terminal:
            self.warn(
                path,
                claim_line,
                "W107",
                "residual claim present on terminal (done/dropped) item; fix: delete the 'claim:' block from frontmatter when closing an item",
            )

        by_raw = raw_claim.get("by") if isinstance(raw_claim, dict) else None
        if not is_terminal and status_val in _PARKED_STATUSES:
            is_human_lease = (
                status_val == "needs-human"
                and isinstance(by_raw, str)
                and by_raw.strip().startswith("human:")
            )
            if not is_human_lease:
                self.info(
                    path,
                    claim_line,
                    "I206",
                    f"claim present on parked (status: {status_val}) item (active agent claims hide needs-human items from the human inbox); fix: delete the 'claim:' block when parking an item to blocked, needs-human, or triage",
                )

        if not isinstance(raw_claim, dict):
            self.warn(
                path,
                claim_line,
                "W104",
                f"claim must be a mapping with 'by' and 'expires_at', found {type(raw_claim).__name__}",
            )
            return

        exp_raw = raw_claim.get("expires_at")
        at_raw = raw_claim.get("at")

        missing: list[str] = []
        if is_blank(by_raw) or (isinstance(by_raw, str) and not by_raw.strip()):
            missing.append("by")
        if is_blank(exp_raw):
            missing.append("expires_at")
        if missing:
            self.warn(
                path,
                claim_line,
                "W104",
                f"claim is missing required field(s): {', '.join(missing)}",
            )

        has_string_by = isinstance(by_raw, str) and bool(by_raw.strip())
        if not is_blank(by_raw) and not is_valid_actor(by_raw):
            self.warn(
                path,
                self._line_of(line_map, "claim", "by", default=claim_line),
                "W103",
                f"claim.by {by_raw!r} is not a valid actor (<producer>/<version> or <scheme>:<id>)",
            )

        at_dt: datetime | None = None
        if not is_blank(at_raw):
            at_dt = self._check_timestamp_field(
                path,
                "claim.at",
                at_raw,
                self._line_of(line_map, "claim", "at", default=claim_line),
                require_datetime=True,
            )

        exp_dt: datetime | None = None
        if not is_blank(exp_raw):
            exp_dt = self._check_timestamp_field(
                path,
                "claim.expires_at",
                exp_raw,
                self._line_of(line_map, "claim", "expires_at", default=claim_line),
                require_datetime=True,
            )

        if at_dt is not None and exp_dt is not None and exp_dt <= at_dt:
            self.warn(
                path,
                self._line_of(line_map, "claim", "expires_at", default=claim_line),
                "W101",
                f"claim.expires_at ({exp_raw!r}) must be strictly later than claim.at ({at_raw!r}); fix: set 'claim.expires_at' to a UTC timestamp strictly after 'claim.at'",
            )

        if not is_terminal and has_string_by and exp_dt is not None and self.now >= exp_dt:
            self.warn(
                path,
                self._line_of(line_map, "claim", "expires_at", default=claim_line),
                "W107",
                f"claim held by {by_raw!r} expired at {exp_raw!r}; fix: renew 'claim.expires_at' with a future UTC timestamp (date -u +%Y-%m-%dT%H:%M:%SZ) or delete 'claim:' if idle",
            )

    def _check_created(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
    ) -> None:
        raw = meta.get("created")
        if is_blank(raw):
            return
        ln = self._line_of(line_map, "created")
        if not isinstance(raw, dict):
            self.warn(path, ln, "W104", f"created must be a mapping with 'by', found {type(raw).__name__}")
            return
        by_raw = raw.get("by")
        if is_blank(by_raw) or (isinstance(by_raw, str) and not by_raw.strip()):
            self.warn(path, ln, "W104", "created mapping is missing required field 'by'")
        elif not is_valid_actor(by_raw):
            self.warn(
                path,
                self._line_of(line_map, "created", "by", default=ln),
                "W103",
                f"created.by {by_raw!r} is not a valid actor (<producer>/<version> or <scheme>:<id>)",
            )
        if not is_blank(raw.get("at")):
            self._check_timestamp_field(
                path,
                "created.at",
                raw.get("at"),
                self._line_of(line_map, "created", "at", default=ln),
                require_datetime=True,
            )

    def _check_resolved(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        is_terminal: bool,
        status_val: Any,
    ) -> datetime | None:
        raw = meta.get("resolved")
        if is_blank(raw):
            return None
        ln = self._line_of(line_map, "resolved")
        if not is_terminal:
            self.warn(
                path,
                ln,
                "W107",
                f"resolved metadata present on non-terminal item (status {status_val!r}); fix: remove 'resolved:' while active, or set 'status' to 'done' or 'dropped'",
            )
        if not isinstance(raw, dict):
            self.warn(
                path,
                ln,
                "W104",
                f"resolved must be a mapping with 'by' and 'at', found {type(raw).__name__}",
            )
            return None

        by_raw = raw.get("by")
        at_raw = raw.get("at")
        missing: list[str] = []
        if is_blank(by_raw) or (isinstance(by_raw, str) and not by_raw.strip()):
            missing.append("by")
        if is_blank(at_raw):
            missing.append("at")
        if missing:
            self.warn(path, ln, "W104", f"resolved mapping is missing required field(s): {', '.join(missing)}")

        if not is_blank(by_raw) and not is_valid_actor(by_raw):
            self.warn(
                path,
                self._line_of(line_map, "resolved", "by", default=ln),
                "W103",
                f"resolved.by {by_raw!r} is not a valid actor (<producer>/<version> or <scheme>:<id>)",
            )

        resolved_dt: datetime | None = None
        if not is_blank(at_raw):
            resolved_dt = self._check_timestamp_field(
                path,
                "resolved.at",
                at_raw,
                self._line_of(line_map, "resolved", "at", default=ln),
                require_datetime=True,
            )

        summary_raw = raw.get("summary")
        if not is_blank(summary_raw) and not isinstance(summary_raw, str):
            self.warn(
                path,
                self._line_of(line_map, "resolved", "summary", default=ln),
                "W115",
                f"resolved.summary should be a string, found {type(summary_raw).__name__}",
            )
        return resolved_dt

    def _check_verified(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        resolved_at: datetime | None,
    ) -> None:
        raw = meta.get("verified")
        if is_blank(raw):
            return
        ver_line = self._line_of(line_map, "verified")
        if isinstance(raw, list):
            events = raw
            promoted = False
        elif isinstance(raw, dict):
            self.warn(
                path,
                ver_line,
                "W115",
                "verified expects a YAML list of mappings; single mapping was promoted to a 1-item list",
            )
            events = [raw]
            promoted = True
        else:
            self.warn(
                path,
                ver_line,
                "W104",
                f"verified must be a list of {{by, at}} mappings, found {type(raw).__name__}",
            )
            return

        valid_times: list[datetime] = []
        for idx, ev in enumerate(events):
            ev_line = ver_line if promoted else self._line_of(line_map, "verified", idx, default=ver_line)
            if ev is None or ev == "" or ev == []:
                self.warn(path, ev_line, "W115", f"verified[{idx}] is blank and will be ignored")
                continue
            if not isinstance(ev, dict):
                self.warn(
                    path,
                    ev_line,
                    "W104",
                    f"verified[{idx}] must be a mapping with 'by' and 'at', found {type(ev).__name__}",
                )
                continue
            by_raw = ev.get("by")
            at_raw = ev.get("at")
            has_by = not is_blank(by_raw) and not (isinstance(by_raw, str) and not by_raw.strip())
            has_at = not is_blank(at_raw)
            if not has_by or not has_at:
                self.warn(path, ev_line, "W104", f"verified[{idx}] requires both 'by' and 'at'")

            if has_by and not is_valid_actor(by_raw):
                by_ln = ver_line if promoted else self._line_of(line_map, "verified", idx, "by", default=ev_line)
                self.warn(
                    path,
                    by_ln,
                    "W103",
                    f"verified[{idx}].by {by_raw!r} is not a valid actor (<producer>/<version> or <scheme>:<id>)",
                )
            ev_dt: datetime | None = None
            if has_at:
                at_ln = ver_line if promoted else self._line_of(line_map, "verified", idx, "at", default=ev_line)
                ev_dt = self._check_timestamp_field(
                    path, f"verified[{idx}].at", at_raw, at_ln, require_datetime=True
                )
            note_raw = ev.get("note")
            if not is_blank(note_raw) and not isinstance(note_raw, str):
                note_ln = ver_line if promoted else self._line_of(line_map, "verified", idx, "note", default=ev_line)
                self.warn(
                    path,
                    note_ln,
                    "W115",
                    f"verified[{idx}].note should be a string, found {type(note_raw).__name__}",
                )
            if has_by and ev_dt is not None:
                valid_times.append(ev_dt)

        if valid_times and resolved_at is not None and all(t < resolved_at for t in valid_times):
            self.info(
                path,
                ver_line,
                "I204",
                "all valid verified entries predate resolved.at; verification_tier evaluates to unverified",
            )

    def _check_unknown_keys(
        self,
        path: Path,
        meta: dict[Any, Any],
        line_map: dict[tuple[Any, ...], int],
        known: frozenset[str],
    ) -> None:
        for key in meta:
            key_str = str(key)
            if key_str not in known and not key_str.startswith("x-"):
                self.info(
                    path,
                    self._line_of(line_map, key),
                    "I203",
                    f"unknown frontmatter key {key_str!r} without 'x-' extension prefix",
                )

    # ---- cross-bundle & graph checks ----------------------------------------

    def _check_cross_bundle_rules(self) -> None:
        # 1. Exact ID uniqueness (E008) and case-insensitive near-collisions (W106)
        by_id: dict[str, list[ItemRecord]] = {}
        by_lower: dict[str, list[ItemRecord]] = {}
        for item in self.items:
            by_id.setdefault(item.effective_id, []).append(item)
            by_lower.setdefault(item.effective_id.lower(), []).append(item)

        for eff_id, records in by_id.items():
            if len(records) > 1:
                first = records[0]
                for dup in records[1:]:
                    self.error(
                        dup.path,
                        dup.id_line,
                        "E008",
                        f"duplicate effective item id {eff_id!r} (already defined in {first.rel_path})",
                    )

        for _, records in by_lower.items():
            distinct_ids: list[str] = []
            first_by_exact: dict[str, ItemRecord] = {}
            for rec in records:
                if rec.effective_id not in first_by_exact:
                    distinct_ids.append(rec.effective_id)
                    first_by_exact[rec.effective_id] = rec
            if len(distinct_ids) > 1:
                primary_id = distinct_ids[0]
                primary_rec = first_by_exact[primary_id]
                for other_id in distinct_ids[1:]:
                    other_rec = first_by_exact[other_id]
                    self.warn(
                        other_rec.path,
                        other_rec.id_line,
                        "W106",
                        f"effective id {other_id!r} differs only by ASCII case from {primary_id!r} in {primary_rec.rel_path}",
                    )

        # 2. Dependency cycle detection via iterative 3-color DFS (E009)
        adj: dict[str, list[str]] = {eff_id: [] for eff_id in sorted(by_id)}
        rev_adj: dict[str, list[str]] = {eff_id: [] for eff_id in adj}
        for eff_id, records in by_id.items():
            seen_targets: set[str] = set()
            for rec in records:
                for blk in rec.blockers:
                    if isinstance(blk.raw, str) and blk.raw in by_id and blk.raw not in seen_targets:
                        seen_targets.add(blk.raw)
                        adj[eff_id].append(blk.raw)
                        rev_adj[blk.raw].append(eff_id)

        color: dict[str, int] = {node: 0 for node in adj}  # 0=WHITE, 1=GRAY, 2=BLACK
        cyclic_nodes: set[str] = set()
        reported_cycles: set[tuple[str, ...]] = set()

        for start in sorted(adj):
            if color[start] != 0:
                continue
            color[start] = 1
            path_nodes: list[str] = [start]
            path_pos: dict[str, int] = {start: 0}
            stack: list[tuple[str, int]] = [(start, 0)]

            while stack:
                node, edge_idx = stack[-1]
                neighbors = adj[node]
                if edge_idx < len(neighbors):
                    stack[-1] = (node, edge_idx + 1)
                    nxt = neighbors[edge_idx]
                    nxt_color = color[nxt]
                    if nxt_color == 0:
                        color[nxt] = 1
                        path_pos[nxt] = len(path_nodes)
                        path_nodes.append(nxt)
                        stack.append((nxt, 0))
                    elif nxt_color == 1:
                        start_pos = path_pos[nxt]
                        ring = path_nodes[start_pos:]
                        cyclic_nodes.update(ring)
                        min_idx = min(range(len(ring)), key=lambda i: ring[i])
                        canonical_ring = tuple(ring[min_idx:] + ring[:min_idx])
                        if canonical_ring not in reported_cycles:
                            reported_cycles.add(canonical_ring)
                            anchor_rec = by_id[canonical_ring[0]][0]
                            anchor_line = self._line_of(anchor_rec.line_map, "blocked_by")
                            chain_str = " -> ".join([*canonical_ring, canonical_ring[0]])
                            self.error(
                                anchor_rec.path,
                                anchor_line,
                                "E009",
                                f"dependency cycle in blocked_by graph: {chain_str}",
                            )
                else:
                    color[node] = 2
                    stack.pop()
                    popped = path_nodes.pop()
                    del path_pos[popped]

        # Compute all nodes that can reach a dependency cycle
        reaches_cycle = set(cyclic_nodes)
        queue: deque[str] = deque(cyclic_nodes)
        while queue:
            curr = queue.popleft()
            for pred in rev_adj.get(curr, ()):
                if pred not in reaches_cycle:
                    reaches_cycle.add(pred)
                    queue.append(pred)

        # 3. Evaluate blockers_satisfied, W108/I202 references, I205 capabilities, and workspace path fields
        active_terminal_count = 0
        for item in self.items:
            is_terminal = isinstance(item.status, str) and item.status in TERMINAL_STATUSES
            if not item.is_archived and is_terminal:
                active_terminal_count += 1

            # Check capabilities against root index.md dictionary (I205)
            if self.declared_capabilities:
                for slug, cap_line in item.capabilities:
                    if slug not in self.declared_capabilities:
                        self.info(
                            item.path,
                            cap_line,
                            "I205",
                            f"capability {slug!r} is not declared in root index.md capabilities",
                        )

            # Evaluate blocked_by entries and blockers_satisfied (§5.3)
            all_direct_done = not item.has_invalid_blocker
            for blk in item.blockers:
                if not isinstance(blk.raw, str):
                    all_direct_done = False
                    if not item.is_archived and not is_terminal:
                        self.warn(
                            item.path,
                            blk.line,
                            "W108",
                            f"non-string blocked_by target {blk.raw!r} ({type(blk.raw).__name__})",
                        )
                    elif isinstance(blk.raw, (bool, int, float)):
                        self.warn(
                            item.path,
                            blk.line,
                            "W115",
                            f"blocked_by target should be a quoted string, found {type(blk.raw).__name__} {blk.raw!r}",
                        )
                    continue

                targets = by_id.get(blk.raw)
                if not targets:
                    all_direct_done = False
                    if not item.is_archived and not is_terminal:
                        self.warn(
                            item.path,
                            blk.line,
                            "W108",
                            f"blocked_by target {blk.raw!r} does not match any item in the bundle",
                        )
                    else:
                        self.info(
                            item.path,
                            blk.line,
                            "I202",
                            f"dangling blocked_by reference {blk.raw!r} on terminal or archived item",
                        )
                else:
                    target_statuses = {t.status for t in targets}
                    if target_statuses != {"done"}:
                        all_direct_done = False
                    if "dropped" in target_statuses and not item.is_archived and not is_terminal:
                        self.warn(
                            item.path,
                            blk.line,
                            "W108",
                            f"blocked_by target {blk.raw!r} has status: dropped and cannot be satisfied",
                        )

            item.blockers_satisfied = (item.effective_id not in reaches_cycle) and all_direct_done

            # Check superseded_by target existence (I202 on terminal/archived items per §5.1)
            if item.superseded_by is not None and item.superseded_by not in by_id:
                if item.is_archived or is_terminal:
                    self.info(
                        item.path,
                        item.superseded_line,
                        "I202",
                        f"dangling superseded_by reference {item.superseded_by!r} on terminal or archived item",
                    )

            # Check frontmatter path fields (§6.1, §6.3, §7.2, §7.4)
            self._check_item_paths(item, is_terminal)

        # 4. Bloat ceiling for uncompacted active terminal items (W117)
        if active_terminal_count > ACTIVE_TERMINAL_MAX:
            self.warn(
                ".",
                None,
                "W117",
                f"bundle has {active_terminal_count} active terminal (done/dropped) items outside archive/ "
                f"(ceiling is {ACTIVE_TERMINAL_MAX}); archive or compact completed items",
            )

        # 5. handoff.md focus references (W116)
        for handoff_path, focus_id, focus_line in self.handoff_focus_refs:
            targets = by_id.get(focus_id)
            if not targets:
                self.warn(
                    handoff_path,
                    focus_line,
                    "W116",
                    f"handoff.md focus item id {focus_id!r} does not exist in the bundle",
                )
            elif all(
                t.is_archived or (isinstance(t.status, str) and t.status in TERMINAL_STATUSES)
                for t in targets
            ):
                self.warn(
                    handoff_path,
                    focus_line,
                    "W116",
                    f"handoff.md focus item id {focus_id!r} refers to a terminal or archived item",
                )

    # ---- path & link resolution (§7.2-§7.4) ---------------------------------

    def _resolve_frontmatter_path(self, item_path: Path, raw_target: str) -> str:
        """Resolve a frontmatter path field per §7.2 and §7.4.

        Returns `"external"`, `"escaped"`, `"found"`, or `"missing"`.
        """
        if SCHEME_RE.match(raw_target):
            return "external"
        if raw_target in (".", "..") or raw_target.startswith(("./", "../")):
            base = item_path.parent
            rel_part = raw_target
        else:
            base = self.workspace_root
            rel_part = raw_target.lstrip("/")

        lexical = Path(os.path.normpath(os.path.join(str(base), rel_part)))
        if not _is_within(lexical, self.workspace_root):
            return "escaped"
        real = Path(os.path.realpath(str(lexical)))
        if not _is_within(real, self.workspace_root):
            return "escaped"
        return "found" if os.path.exists(str(lexical)) else "missing"

    def _check_item_paths(self, item: ItemRecord, is_terminal: bool) -> None:
        # start_from
        for entry in item.start_from:
            verdict = self._resolve_frontmatter_path(item.path, entry.value)
            if verdict == "escaped":
                self.warn(
                    item.path,
                    entry.line,
                    "W113",
                    f"start_from path {entry.value!r} resolves outside workspace_root",
                )
            elif verdict == "missing" and not item.is_archived and not is_terminal:
                if item.status != "triage" and item.blockers_satisfied:
                    self.warn(
                        item.path,
                        entry.line,
                        "W111",
                        f"missing start_from path {entry.value!r} on active dependency-ready item",
                    )
                else:
                    self.info(
                        item.path,
                        entry.line,
                        "I202",
                        f"start_from path {entry.value!r} does not exist yet (item is triage or blocked)",
                    )

        # deliver_to and outputs
        for field_name, entries in (("deliver_to", item.deliver_to), ("outputs", item.outputs)):
            for entry in entries:
                verdict = self._resolve_frontmatter_path(item.path, entry.value)
                if verdict == "escaped":
                    self.warn(
                        item.path,
                        entry.line,
                        "W113",
                        f"{field_name} path {entry.value!r} resolves outside workspace_root",
                    )
                elif verdict == "missing" and item.status == "done":
                    if not item.is_archived:
                        self.warn(
                            item.path,
                            entry.line,
                            "W110",
                            f"active done item is missing declared {field_name} target {entry.value!r}; fix: create/verify the declared file path before setting 'status: done', or update the path list",
                        )
                    else:
                        self.info(
                            item.path,
                            entry.line,
                            "I202",
                            f"archived done item is missing historical {field_name} target {entry.value!r}",
                        )

    def _resolve_markdown_link(self, source_path: Path, raw_target: str) -> str:
        """Resolve a CommonMark body link target per §7.3 and §7.4.

        Returns `"external"`, `"escaped"`, `"found"`, or `"missing"`.
        """
        if SCHEME_RE.match(raw_target) or raw_target.startswith("//"):
            return "external"
        stripped = raw_target.split("#", 1)[0].split("?", 1)[0]
        decoded = urllib.parse.unquote(stripped)
        if not decoded:
            return "found"
        if decoded.startswith("/"):
            base = self.bundle
            rel_part = decoded.lstrip("/")
        else:
            base = source_path.parent
            rel_part = decoded

        lexical = Path(os.path.normpath(os.path.join(str(base), rel_part)))
        if not _is_within(lexical, self.workspace_root):
            return "escaped"
        real = Path(os.path.realpath(str(lexical)))
        if not _is_within(real, self.workspace_root):
            return "escaped"
        return "found" if os.path.exists(str(lexical)) else "missing"

    def _check_all_markdown_bodies(self) -> None:
        for md_path, body_lines, start_lineno in self.markdown_bodies:
            self._check_markdown_body(md_path, body_lines, start_lineno)

    def _check_markdown_body(self, md_path: Path, body_lines: list[str], start_lineno: int) -> None:
        prose: list[tuple[int, str]] = []
        ref_defs: dict[str, tuple[str, int]] = {}

        for lineno, _, clean_line in _iter_markdown_prose_lines(body_lines, start_lineno=start_lineno):
            m_def = REF_DEF_RE.match(clean_line)
            if m_def:
                label = " ".join(m_def.group(1).strip().lower().split())
                target = m_def.group(2) if m_def.group(2) is not None else m_def.group(3)
                if label and target and label not in ref_defs:
                    ref_defs[label] = (target, lineno)
                continue
            prose.append((lineno, clean_line))

        checked_ref_labels: set[str] = set()
        for lineno, clean_line in prose:
            for m_in in INLINE_LINK_RE.finditer(clean_line):
                target = m_in.group(1) if m_in.group(1) is not None else m_in.group(2)
                if not target:
                    continue
                self._report_link_verdict(md_path, lineno, target)

            for m_ref in REF_LINK_RE.finditer(clean_line):
                text_label, explicit_ref = m_ref.group(1), m_ref.group(2)
                raw_label = explicit_ref if explicit_ref.strip() else text_label
                norm_label = " ".join(raw_label.strip().lower().split())
                if norm_label in ref_defs:
                    checked_ref_labels.add(norm_label)
                    target, _ = ref_defs[norm_label]
                    self._report_link_verdict(md_path, lineno, target)

        # Check any unused reference link definitions as well
        for label, (target, def_line) in ref_defs.items():
            if label not in checked_ref_labels:
                self._report_link_verdict(md_path, def_line, target)

    def _report_link_verdict(self, md_path: Path, lineno: int, target: str) -> None:
        verdict = self._resolve_markdown_link(md_path, target)
        if verdict == "escaped":
            self.warn(
                md_path,
                lineno,
                "W113",
                f"Markdown link target {target!r} resolves outside workspace_root",
            )
        elif verdict == "missing":
            self.warn(
                md_path,
                lineno,
                "W112",
                f"broken Markdown link target {target!r} does not exist",
            )


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate.py",
        description="Validate an Open Queue Format (OQF) v0.1 bundle.",
    )
    parser.add_argument(
        "bundle_root",
        nargs="?",
        metavar="BUNDLE_ROOT",
        help="path to OQF bundle directory (defaults to ./queue when present)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat warnings (W1xx) as non-zero exit failures",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit structured JSON validation report",
    )
    parser.add_argument(
        "--now",
        metavar="DATETIME",
        help="override evaluation clock with an RFC 3339 date-time or full-date",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.bundle_root is None:
        default_dir = Path("./queue")
        if not default_dir.exists() or not default_dir.is_dir():
            print(
                "validate.py: BUNDLE_ROOT not specified and ./queue directory does not exist",
                file=sys.stderr,
            )
            return 2
        bundle_arg = default_dir
    else:
        bundle_arg = Path(args.bundle_root)
        if not bundle_arg.exists() or not bundle_arg.is_dir():
            print(
                f"validate.py: {args.bundle_root} does not exist or is not a directory",
                file=sys.stderr,
            )
            return 2

    now = datetime.now(timezone.utc)
    if args.now is not None:
        parsed_now = parse_timestamp(args.now)
        if parsed_now is None:
            print(
                f"validate.py: invalid --now value {args.now!r}; expected RFC 3339 date-time or YYYY-MM-DD",
                file=sys.stderr,
            )
            return 2
        now = parsed_now

    validator = Validator(bundle_arg, now=now)
    validator.run()

    errors = sum(1 for f in validator.findings if f.level == "error")
    warnings = sum(1 for f in validator.findings if f.level == "warning")
    infos = sum(1 for f in validator.findings if f.level == "info")
    conformant = errors == 0

    if args.json:
        payload = {
            "bundle": str(validator.bundle),
            "workspace_root": str(validator.workspace_root),
            "oqf_version": validator.oqf_version,
            "conformant": conformant,
            "files_checked": validator.files_checked,
            "items_checked": validator.items_checked,
            "errors": errors,
            "warnings": warnings,
            "info": infos,
            "findings": [asdict(f) for f in validator.findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        for finding in validator.findings:
            loc = f"{finding.path}:{finding.line}" if finding.line is not None else finding.path
            print(f"{loc}: {finding.level} {finding.code} {finding.message}")
        verdict = "conformant" if conformant else "not conformant"
        print(
            f"{validator.files_checked} files checked ({validator.items_checked} items): "
            f"{errors} errors, {warnings} warnings, {infos} info. The bundle is {verdict}."
        )

    if errors > 0 or (args.strict and warnings > 0):
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001
        detail = " ".join(str(exc).splitlines())
        sys.stderr.write(
            f"error: unexpected validator failure ({type(exc).__name__}: {detail}); "
            "do NOT open or edit validate.py — inspect queue/*.md YAML frontmatter directly.\n"
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
