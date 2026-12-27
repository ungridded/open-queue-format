#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Zero-LLM single- and multi-repository scanner for Open Queue Format (OQF) v0.1.

Discovers OQF bundles across one or more directory trees, reads only YAML
frontmatter headers (and lazy-loads archive/ frontmatter only when active items
declare unresolved blocked_by prerequisites or --include-archive is set),
computes SPEC.md §§5-6 operational properties at --now, and ranks matching work
items deterministically per SPEC.md §5.5.

Targets Python 3.9+ with optional PyYAML acceleration and a built-in pure-stdlib
YAML 1.2 Core Schema parser fallback.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any

try:
    import yaml  # type: ignore[import-not-found]
except ImportError:
    yaml = None  # type: ignore[assignment]


VALID_STATUSES = frozenset({"triage", "open", "blocked", "needs-human", "done", "dropped"})
TERMINAL_STATUSES = frozenset({"done", "dropped"})
PRIORITY_RANK: dict[str, int] = {"p0": 0, "p1": 1, "p2": 2, "p3": 3, "p4": 4}
EFFORT_RANK: dict[str, int] = {"xs": 0, "s": 1, "m": 2, "l": 3, "xl": 4}
RESERVED_FILENAMES = frozenset({"index.md", "handoff.md", "triage.md", "log.md"})
PRUNE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "vendor",
        "target",
        "dist",
        "build",
        "__pycache__",
    }
)
DOT_BUNDLE_DIRS = frozenset({".queue", ".oqf"})

DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|([+-])(\d{2}):(\d{2}))$"
)
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
HUMAN_ACTOR_RE = re.compile(r"^human:\S+$")
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
ATX_H1_RE = re.compile(r"^ {0,3}#(?:[ \t]+(.*))?$")
THEMATIC_BREAK_RE = re.compile(
    r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$"
)
BLOCK_SCALAR_RE = re.compile(r"^([|>])([+-]?[1-9]?|[1-9]?[+-]?)(?:[ \t]+#.*|[ \t]*)$")

# YAML 1.2 Core Schema implicit scalar patterns
_CORE_NULL_RE = re.compile(r"^(?:null|Null|NULL|~)$")
_CORE_TRUE_RE = re.compile(r"^(?:true|True|TRUE)$")
_CORE_FALSE_RE = re.compile(r"^(?:false|False|FALSE)$")
_CORE_INT_DEC_RE = re.compile(r"^[-+]?[0-9]+$")
_CORE_INT_OCT_RE = re.compile(r"^0o[0-7]+$")
_CORE_INT_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_CORE_FLOAT_RE = re.compile(r"^[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?$")
_CORE_INF_RE = re.compile(r"^([-+]?)(?:\.inf|\.Inf|\.INF)$")
_CORE_NAN_RE = re.compile(r"^(?:\.nan|\.NaN|\.NAN)$")

MAX_UTC_DATETIME = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# YAML 1.2 Core Schema Parsing (PyYAML + Pure-Stdlib Fallback)
# ---------------------------------------------------------------------------

if yaml is not None:
    _YAML_MAPPING_NODE = yaml.MappingNode
    _YAML_CONSTRUCTOR_ERROR = yaml.constructor.ConstructorError

    class _OQFLoader(yaml.SafeLoader):  # type: ignore[misc]
        """YAML 1.2 Core Schema SafeLoader keeping timestamps as strings and rejecting duplicate keys."""

    # Replace YAML 1.1 implicit resolvers (such as timestamp, yes/no booleans, sexagesimals)
    # with YAML 1.2 Core Schema resolvers so PyYAML and stdlib produce identical values.
    _OQFLoader.yaml_implicit_resolvers = {}
    _OQFLoader.add_implicit_resolver(
        "tag:yaml.org,2002:null",
        re.compile(r"^(?:null|Null|NULL|~|)$"),
        list("nN~") + [""],
    )
    _OQFLoader.add_implicit_resolver(
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
        list("tTfF"),
    )
    _OQFLoader.add_implicit_resolver(
        "tag:yaml.org,2002:int",
        re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"),
        list("-+0123456789"),
    )
    _OQFLoader.add_implicit_resolver(
        "tag:yaml.org,2002:float",
        re.compile(
            r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?(?:\.inf|\.Inf|\.INF)|(?:\.nan|\.NaN|\.NAN))$"
        ),
        list("-+.0123456789"),
    )

    def _construct_octal_or_int(loader: Any, node: Any) -> int:
        val = str(loader.construct_scalar(node))
        if val.startswith(("0o", "0O")):
            return int(val[2:], 8)
        if val.startswith(("0x", "0X")):
            return int(val[2:], 16)
        return int(val, 10)

    def _construct_mapping_no_dups(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
        if not isinstance(node, _YAML_MAPPING_NODE):
            raise _YAML_CONSTRUCTOR_ERROR(
                None, None, f"expected a mapping node, but found {node.id}", node.start_mark
            )
        mapping: dict[Any, Any] = {}
        seen: set[tuple[type, Any]] = set()
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            try:
                sig = (type(key), key)
                is_dup = sig in seen
            except TypeError as exc:
                raise _YAML_CONSTRUCTOR_ERROR(
                    "while constructing a mapping",
                    node.start_mark,
                    "found unhashable key",
                    key_node.start_mark,
                ) from exc
            if is_dup:
                raise _YAML_CONSTRUCTOR_ERROR(
                    "while constructing a mapping",
                    node.start_mark,
                    f"duplicate YAML key: {key!r}",
                    key_node.start_mark,
                )
            seen.add(sig)
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    _OQFLoader.add_constructor("tag:yaml.org,2002:int", _construct_octal_or_int)
    _OQFLoader.add_constructor("tag:yaml.org,2002:map", _construct_mapping_no_dups)


def _resolve_core_scalar(token: str) -> Any:
    """Resolve an unquoted plain scalar under the YAML 1.2 Core Schema."""
    if token == "" or _CORE_NULL_RE.match(token):
        return None
    if _CORE_TRUE_RE.match(token):
        return True
    if _CORE_FALSE_RE.match(token):
        return False
    if _CORE_INT_DEC_RE.match(token):
        return int(token, 10)
    if _CORE_INT_OCT_RE.match(token):
        return int(token[2:], 8)
    if _CORE_INT_HEX_RE.match(token):
        return int(token[2:], 16)
    m_inf = _CORE_INF_RE.match(token)
    if m_inf:
        return -math.inf if m_inf.group(1) == "-" else math.inf
    if _CORE_NAN_RE.match(token):
        return math.nan
    if _CORE_FLOAT_RE.match(token):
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


def _parse_double_quoted(src: str, pos: int) -> tuple[str, int]:
    """Parse a YAML double-quoted scalar starting at src[pos] == '\"'."""
    n = len(src)
    pos += 1
    out: list[str] = []
    while pos < n:
        ch = src[pos]
        if ch == '"':
            return "".join(out), pos + 1
        if ch == "\\":
            pos += 1
            if pos >= n:
                raise ValueError("unterminated escape in double-quoted YAML string")
            esc = src[pos]
            if esc == "\n":
                pos += 1
                while pos < n and src[pos] in (" ", "\t"):
                    pos += 1
                continue
            if esc == "\r":
                pos += 1
                if pos < n and src[pos] == "\n":
                    pos += 1
                while pos < n and src[pos] in (" ", "\t"):
                    pos += 1
                continue
            if esc in _DOUBLE_QUOTE_ESCAPES:
                out.append(_DOUBLE_QUOTE_ESCAPES[esc])
                pos += 1
                continue
            if esc in ("x", "u", "U"):
                width = 2 if esc == "x" else (4 if esc == "u" else 8)
                hex_part = src[pos + 1 : pos + 1 + width]
                if len(hex_part) != width or not all(c in "0123456789abcdefABCDEF" for c in hex_part):
                    raise ValueError(f"invalid \\{esc} escape in YAML string")
                out.append(chr(int(hex_part, 16)))
                pos += 1 + width
                continue
            raise ValueError(f"unsupported escape \\{esc} in YAML string")
        if ch in ("\r", "\n"):
            # YAML folded newline inside double-quoted scalar
            while out and out[-1] in (" ", "\t"):
                out.pop()
            nl_count = 0
            while pos < n and src[pos] in (" ", "\t", "\r", "\n"):
                if src[pos] == "\r":
                    if pos + 1 < n and src[pos + 1] == "\n":
                        pos += 1
                    nl_count += 1
                elif src[pos] == "\n":
                    nl_count += 1
                pos += 1
            out.append(" " if nl_count == 1 else "\n" * (nl_count - 1))
            continue
        out.append(ch)
        pos += 1
    raise ValueError("unclosed double-quoted YAML string")


def _parse_single_quoted(src: str, pos: int) -> tuple[str, int]:
    """Parse a YAML single-quoted scalar starting at src[pos] == \"'\"."""
    n = len(src)
    pos += 1
    out: list[str] = []
    while pos < n:
        ch = src[pos]
        if ch == "'":
            if pos + 1 < n and src[pos + 1] == "'":
                out.append("'")
                pos += 2
                continue
            return "".join(out), pos + 1
        if ch in ("\r", "\n"):
            while out and out[-1] in (" ", "\t"):
                out.pop()
            nl_count = 0
            while pos < n and src[pos] in (" ", "\t", "\r", "\n"):
                if src[pos] == "\r":
                    if pos + 1 < n and src[pos + 1] == "\n":
                        pos += 1
                    nl_count += 1
                elif src[pos] == "\n":
                    nl_count += 1
                pos += 1
            out.append(" " if nl_count == 1 else "\n" * (nl_count - 1))
            continue
        out.append(ch)
        pos += 1
    raise ValueError("unclosed single-quoted YAML string")


def _strip_inline_comment(text: str) -> str:
    """Strip a YAML comment (# preceded by start-of-string or whitespace) outside quotes."""
    in_single = False
    in_double = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (i == 0 or text[i - 1] in (" ", "\t")):
                return text[:i].rstrip(" \t")
        i += 1
    return text.rstrip(" \t")


def _validate_plain_scalar_syntax(token: str, *, is_first_line: bool = True) -> None:
    """Reject illegal YAML 1.2 plain scalar constructs (anchors/tags or unquoted ': ')."""
    if not token:
        return
    if is_first_line and token[0] in ("&", "*", "!", "%", "@", "`"):
        raise ValueError(f"unsupported YAML indicator in plain scalar: {token!r}")
    if token.endswith(":"):
        raise ValueError(f"unquoted colon at end of plain scalar: {token!r}")
    for idx in range(len(token) - 1):
        if token[idx] == ":" and token[idx + 1] in (" ", "\t"):
            raise ValueError(f"unquoted ': ' inside plain scalar: {token!r}")


class _FlowParser:
    """Recursive-descent parser for YAML 1.2 flow sequences and flow mappings."""

    def __init__(self, src: str) -> None:
        self.src = src
        self.n = len(src)
        self.pos = 0

    def skip_ws_and_comments(self) -> None:
        while self.pos < self.n:
            ch = self.src[self.pos]
            if ch in (" ", "\t", "\r", "\n"):
                self.pos += 1
                continue
            if ch == "#" and (self.pos == 0 or self.src[self.pos - 1] in (" ", "\t", "\r", "\n")):
                while self.pos < self.n and self.src[self.pos] != "\n":
                    self.pos += 1
                continue
            break

    def parse(self) -> Any:
        self.skip_ws_and_comments()
        val = self.parse_node()
        self.skip_ws_and_comments()
        if self.pos != self.n:
            raise ValueError(f"unexpected trailing content in flow value: {self.src[self.pos:]!r}")
        return val

    def parse_node(self) -> Any:
        self.skip_ws_and_comments()
        if self.pos >= self.n:
            return None
        ch = self.src[self.pos]
        if ch == "[":
            return self.parse_seq()
        if ch == "{":
            return self.parse_map()
        if ch == '"':
            val, self.pos = _parse_double_quoted(self.src, self.pos)
            return val
        if ch == "'":
            val, self.pos = _parse_single_quoted(self.src, self.pos)
            return val
        return self.parse_plain_value()

    def parse_seq(self) -> list[Any]:
        self.pos += 1  # '['
        items: list[Any] = []
        while True:
            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise ValueError("unclosed flow sequence '['")
            if self.src[self.pos] == "]":
                self.pos += 1
                return items
            if self.src[self.pos] == ",":
                raise ValueError("unexpected ',' in flow sequence")
            # Check for accidental flow mapping pair inside sequence (e.g. [a: 1])
            item = self.parse_node()
            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise ValueError("unclosed flow sequence '['")
            if self.src[self.pos] == ":":
                raise ValueError("flow mapping pair inside flow sequence requires '{...}'")
            items.append(item)
            if self.src[self.pos] == ",":
                self.pos += 1
                continue
            if self.src[self.pos] == "]":
                self.pos += 1
                return items
            raise ValueError(f"expected ',' or ']' in flow sequence at {self.src[self.pos:]!r}")

    def parse_map(self) -> dict[Any, Any]:
        self.pos += 1  # '{'
        mapping: dict[Any, Any] = {}
        seen: set[tuple[type, Any]] = set()
        while True:
            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise ValueError("unclosed flow mapping '{'")
            if self.src[self.pos] == "}":
                self.pos += 1
                return mapping
            ch = self.src[self.pos]
            if ch == '"':
                key: Any
                key, self.pos = _parse_double_quoted(self.src, self.pos)
                was_quoted = True
            elif ch == "'":
                key, self.pos = _parse_single_quoted(self.src, self.pos)
                was_quoted = True
            else:
                raw_key = self.scan_plain_token(for_key=True)
                if not raw_key:
                    raise ValueError("empty key in flow mapping")
                _validate_plain_scalar_syntax(raw_key)
                key = _resolve_core_scalar(raw_key)
                was_quoted = False

            self.skip_ws_and_comments()
            if self.pos >= self.n or self.src[self.pos] != ":":
                raise ValueError(f"expected ':' after key {key!r} in flow mapping")
            self.pos += 1  # ':'
            if not was_quoted and self.pos < self.n and self.src[self.pos] not in (
                " ",
                "\t",
                "\r",
                "\n",
                ",",
                "}",
            ):
                raise ValueError(f"missing whitespace after ':' in flow mapping for key {key!r}")

            sig = (type(key), key)
            if sig in seen:
                raise ValueError(f"duplicate YAML key: {key!r}")
            seen.add(sig)

            self.skip_ws_and_comments()
            if self.pos < self.n and self.src[self.pos] in (",", "}"):
                val = None
            else:
                val = self.parse_node()
            mapping[key] = val

            self.skip_ws_and_comments()
            if self.pos >= self.n:
                raise ValueError("unclosed flow mapping '{'")
            if self.src[self.pos] == ",":
                self.pos += 1
                continue
            if self.src[self.pos] == "}":
                self.pos += 1
                return mapping
            raise ValueError(f"expected ',' or '}}' in flow mapping at {self.src[self.pos:]!r}")

    def scan_plain_token(self, for_key: bool) -> str:
        start = self.pos
        buf: list[str] = []
        while self.pos < self.n:
            ch = self.src[self.pos]
            if ch in (",", "]", "}", "[", "{"):
                break
            if ch == "#" and self.pos > start and self.src[self.pos - 1] in (" ", "\t", "\r", "\n"):
                break
            if ch == ":":
                nxt = self.src[self.pos + 1] if self.pos + 1 < self.n else ""
                if nxt == "" or nxt in (" ", "\t", "\r", "\n", ",", "]", "}"):
                    if for_key:
                        break
                    raise ValueError("unexpected ': ' in flow plain scalar")
            buf.append(ch)
            self.pos += 1
        raw = "".join(buf).strip(" \t\r\n")
        # Fold internal newlines to spaces
        if "\n" in raw or "\r" in raw:
            parts = [ln.strip(" \t") for ln in raw.splitlines()]
            raw = " ".join(p for p in parts if p)
        return raw

    def parse_plain_value(self) -> Any:
        raw = self.scan_plain_token(for_key=False)
        _validate_plain_scalar_syntax(raw)
        return _resolve_core_scalar(raw)


def _collect_multiline_flow(lines: list[str], start_line: int, start_text: str) -> tuple[str, int]:
    """Collect a flow collection ('[...]' or '{...}') across lines until balanced."""
    stack: list[str] = []
    in_single = False
    in_double = False
    chunks: list[str] = []
    idx = start_line
    n_lines = len(lines)

    while idx < n_lines:
        segment = start_text if idx == start_line else lines[idx]
        i = 0
        seg_len = len(segment)
        end_pos: int | None = None
        while i < seg_len:
            ch = segment[i]
            if in_double:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_double = False
            elif in_single:
                if ch == "'":
                    if i + 1 < seg_len and segment[i + 1] == "'":
                        i += 2
                        continue
                    in_single = False
            else:
                if ch == '"':
                    in_double = True
                elif ch == "'":
                    in_single = True
                elif ch == "#" and (i == 0 or segment[i - 1] in (" ", "\t")):
                    segment = segment[:i]
                    break
                elif ch in ("[", "{"):
                    stack.append("]" if ch == "[" else "}")
                elif ch in ("]", "}"):
                    if not stack or stack[-1] != ch:
                        raise ValueError(f"mismatched {ch!r} in YAML flow collection")
                    stack.pop()
                    if not stack:
                        end_pos = i + 1
                        break
            i += 1

        if end_pos is not None:
            chunks.append(segment[:end_pos])
            trailing = _strip_inline_comment(segment[end_pos:].lstrip(" \t"))
            if trailing:
                raise ValueError(f"unexpected trailing text after YAML flow collection: {trailing!r}")
            return "\n".join(chunks), idx + 1

        chunks.append(segment)
        idx += 1

    raise ValueError("unclosed YAML flow collection")


def _collect_multiline_quoted(lines: list[str], start_line: int, start_text: str) -> tuple[str, int]:
    """Collect and parse a single- or double-quoted scalar starting at start_text[0]."""
    quote = start_text[0]
    combined = start_text
    idx = start_line
    n_lines = len(lines)
    while True:
        try:
            if quote == '"':
                val, end_pos = _parse_double_quoted(combined, 0)
            else:
                val, end_pos = _parse_single_quoted(combined, 0)
            trailing = _strip_inline_comment(combined[end_pos:].lstrip(" \t"))
            if trailing:
                raise ValueError(f"unexpected trailing text after quoted YAML scalar: {trailing!r}")
            return val, idx + 1
        except ValueError as exc:
            msg = str(exc)
            if ("unclosed" in msg or "unterminated escape" in msg) and idx + 1 < n_lines:
                idx += 1
                combined = combined + "\n" + lines[idx]
                continue
            raise


def _parse_block_scalar(
    lines: list[str], start_line: int, parent_indent: int, header: str
) -> tuple[str, int]:
    """Parse a YAML literal ('|') or folded ('>') block scalar."""
    m = BLOCK_SCALAR_RE.match(header)
    if not m:
        raise ValueError(f"invalid YAML block scalar header: {header!r}")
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

    idx = start_line
    n_lines = len(lines)
    raw_entries: list[tuple[int, str]] = []
    block_indent: int | None = (parent_indent + explicit_indent) if explicit_indent is not None else None
    max_leading_blank_spaces = 0

    while idx < n_lines:
        line = lines[idx]
        spaces = len(line) - len(line.lstrip(" "))
        stripped = line[spaces:]
        if stripped == "":
            # Pure spaces blank line
            if block_indent is None:
                if spaces > max_leading_blank_spaces:
                    max_leading_blank_spaces = spaces
            raw_entries.append((spaces, ""))
            idx += 1
            continue
        if block_indent is None:
            if spaces <= parent_indent:
                break
            if spaces < max_leading_blank_spaces:
                raise ValueError("leading blank line indented deeper than block scalar content")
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

    # Split trailing empty lines for chomping
    trailing_empty = 0
    while content_lines and content_lines[-1] == "":
        content_lines.pop()
        trailing_empty += 1

    if not content_lines:
        return ("\n" * trailing_empty) if chomp == "keep" else "", idx

    if style == "|":
        body = "\n".join(content_lines)
    else:
        # Folded '>' style: single newlines between non-more-indented lines fold to ' '
        folded: list[str] = []
        i = 0
        while i < len(content_lines):
            ln = content_lines[i]
            if ln == "":
                empty_run = 0
                while i < len(content_lines) and content_lines[i] == "":
                    empty_run += 1
                    i += 1
                folded.append("\n" * empty_run)
                continue
            is_more_indented = ln.startswith((" ", "\t"))
            if folded and not folded[-1].endswith("\n"):
                prev_more = content_lines[i - 1].startswith((" ", "\t"))
                folded.append("\n" if (is_more_indented or prev_more) else " ")
            folded.append(ln)
            i += 1
        body = "".join(folded)

    if chomp == "strip":
        return body, idx
    if chomp == "keep":
        return body + "\n" + ("\n" * trailing_empty), idx
    return body + "\n", idx


def _split_block_key_value(content: str) -> tuple[Any, str] | None:
    """If content starts a block mapping 'key: value', return (parsed_key, raw_rest_stripped)."""
    if not content or content.startswith(("[", "{")):
        return None
    if content[0] in ('"', "'"):
        try:
            if content[0] == '"':
                key_str, end_pos = _parse_double_quoted(content, 0)
            else:
                key_str, end_pos = _parse_single_quoted(content, 0)
        except ValueError:
            return None
        pos = end_pos
        while pos < len(content) and content[pos] in (" ", "\t"):
            pos += 1
        if pos < len(content) and content[pos] == ":" and (
            pos + 1 == len(content) or content[pos + 1] in (" ", "\t")
        ):
            return key_str, content[pos + 1 :].lstrip(" \t")
        return None

    # Plain key: look for first ':' followed by whitespace or end-of-line (outside quotes)
    n = len(content)
    for i, ch in enumerate(content):
        if ch == ":" and (i + 1 == n or content[i + 1] in (" ", "\t")):
            raw_key = content[:i].rstrip(" \t")
            if not raw_key:
                return None
            _validate_plain_scalar_syntax(raw_key)
            return _resolve_core_scalar(raw_key), content[i + 1 :].lstrip(" \t")
    return None


def _next_content_line(lines: list[str], idx: int) -> tuple[int, int, str] | None:
    """Find next non-blank, non-comment line -> (line_idx, indent, content)."""
    n = len(lines)
    while idx < n:
        raw = lines[idx]
        spaces = len(raw) - len(raw.lstrip(" "))
        rest = raw[spaces:]
        if rest == "" or rest.lstrip(" \t") == "" or rest.lstrip(" \t").startswith("#"):
            idx += 1
            continue
        if rest.startswith("\t"):
            raise ValueError(f"tab character used for YAML block indentation on line {idx + 1}")
        return idx, spaces, rest
    return None


def _is_doc_end_marker(content: str) -> bool:
    if content == "...":
        return True
    if content.startswith(("... ", "...\t")):
        rem = content[3:].lstrip(" \t")
        return rem == "" or rem.startswith("#")
    return False


def _is_seq_indicator(content: str) -> bool:
    return content == "-" or content.startswith(("- ", "-\t"))


def _parse_plain_scalar_lines(
    lines: list[str],
    line_idx: int,
    raw_first: str,
    min_cont_indent: int,
) -> tuple[Any, int]:
    """Parse a single-line or multiline folded YAML 1.2 plain scalar."""
    cleaned_first = _strip_inline_comment(raw_first)
    _validate_plain_scalar_syntax(cleaned_first, is_first_line=True)
    had_comment = cleaned_first != raw_first.rstrip(" \t")

    parts: list[str] = [cleaned_first]
    pending_blanks = 0
    end_idx = line_idx + 1
    k = line_idx + 1
    n_lines = len(lines)

    while k < n_lines:
        raw_ln = lines[k]
        spaces = len(raw_ln) - len(raw_ln.lstrip(" "))
        rest = raw_ln[spaces:]
        stripped = rest.lstrip(" \t")
        if stripped == "":
            pending_blanks += 1
            k += 1
            continue
        if stripped.startswith("#"):
            had_comment = True
            k += 1
            continue
        if rest.startswith("\t"):
            raise ValueError(f"tab character used for YAML block indentation on line {k + 1}")
        if spaces == 0 and _is_doc_end_marker(rest):
            break
        if spaces < min_cont_indent:
            break
        if had_comment:
            raise ValueError(f"unexpected indented continuation after comment on line {k + 1}")

        cont_clean = _strip_inline_comment(rest)
        _validate_plain_scalar_syntax(cont_clean, is_first_line=False)
        if cont_clean != rest.rstrip(" \t"):
            had_comment = True

        if pending_blanks == 0:
            parts.append(" " + cont_clean)
        else:
            parts.append(("\n" * pending_blanks) + cont_clean)
        pending_blanks = 0
        k += 1
        end_idx = k

    return _resolve_core_scalar("".join(parts)), end_idx


def _parse_inline_or_nested_value(
    lines: list[str],
    line_idx: int,
    parent_indent: int,
    raw_val: str,
    allow_indentless_seq: bool,
) -> tuple[Any, int]:
    """Parse the value portion of a mapping entry or sequence entry."""
    if raw_val.startswith(("[", "{")):
        flow_src, next_idx = _collect_multiline_flow(lines, line_idx, raw_val)
        return _FlowParser(flow_src).parse(), next_idx

    if raw_val.startswith(('"', "'")):
        return _collect_multiline_quoted(lines, line_idx, raw_val)

    cleaned = _strip_inline_comment(raw_val)
    if cleaned and BLOCK_SCALAR_RE.match(cleaned):
        return _parse_block_scalar(lines, line_idx + 1, parent_indent, cleaned)

    if cleaned != "":
        return _parse_plain_scalar_lines(lines, line_idx, raw_val, parent_indent + 1)

    # Empty inline value: inspect next content line
    nxt = _next_content_line(lines, line_idx + 1)
    if nxt is None:
        return None, len(lines)
    nxt_idx, nxt_indent, nxt_content = nxt
    if nxt_indent == 0 and _is_doc_end_marker(nxt_content):
        return None, nxt_idx
    if nxt_indent > parent_indent:
        return _parse_block_node(lines, nxt_idx, nxt_indent)
    if allow_indentless_seq and nxt_indent == parent_indent and _is_seq_indicator(nxt_content):
        return _parse_block_sequence(lines, nxt_idx, nxt_indent)
    return None, nxt_idx


def _parse_block_node(lines: list[str], start_idx: int, expected_indent: int) -> tuple[Any, int]:
    nxt = _next_content_line(lines, start_idx)
    if nxt is None:
        return None, len(lines)
    line_idx, indent, content = nxt
    if indent != expected_indent:
        raise ValueError(f"inconsistent YAML indentation on line {line_idx + 1}")
    if _is_seq_indicator(content):
        return _parse_block_sequence(lines, line_idx, expected_indent)
    if content.startswith(("[", "{")):
        flow_src, next_idx = _collect_multiline_flow(lines, line_idx, content)
        return _FlowParser(flow_src).parse(), next_idx
    if _split_block_key_value(content) is not None:
        return _parse_block_mapping(lines, line_idx, expected_indent)
    if content.startswith(('"', "'")):
        return _collect_multiline_quoted(lines, line_idx, content)
    cleaned = _strip_inline_comment(content)
    if cleaned and BLOCK_SCALAR_RE.match(cleaned):
        return _parse_block_scalar(lines, line_idx + 1, max(0, expected_indent - 1), cleaned)
    return _parse_plain_scalar_lines(lines, line_idx, content, expected_indent)


def _parse_block_mapping(
    lines: list[str],
    start_idx: int,
    expected_indent: int,
    initial_entry: tuple[Any, str, int] | None = None,
) -> tuple[dict[Any, Any], int]:
    mapping: dict[Any, Any] = {}
    seen: set[tuple[type, Any]] = set()
    idx = start_idx

    if initial_entry is not None:
        key, raw_rest, entry_line = initial_entry
        sig = (type(key), key)
        seen.add(sig)
        val, idx = _parse_inline_or_nested_value(
            lines, entry_line, expected_indent, raw_rest, allow_indentless_seq=True
        )
        mapping[key] = val

    while True:
        nxt = _next_content_line(lines, idx)
        if nxt is None:
            return mapping, len(lines)
        line_idx, indent, content = nxt
        if indent == 0 and _is_doc_end_marker(content):
            return mapping, line_idx
        if indent < expected_indent:
            return mapping, line_idx
        if indent > expected_indent:
            raise ValueError(f"unexpected YAML indentation on line {line_idx + 1}")
        kv = _split_block_key_value(content)
        if kv is None:
            raise ValueError(f"expected YAML mapping entry on line {line_idx + 1}: {content!r}")
        key, raw_rest = kv
        sig = (type(key), key)
        if sig in seen:
            raise ValueError(f"duplicate YAML key: {key!r}")
        seen.add(sig)
        val, idx = _parse_inline_or_nested_value(
            lines, line_idx, expected_indent, raw_rest, allow_indentless_seq=True
        )
        mapping[key] = val


def _parse_seq_entry(
    lines: list[str],
    line_idx: int,
    expected_indent: int,
    content: str,
) -> tuple[Any, int]:
    if content == "-":
        after_dash = ""
        item_col = expected_indent + 1
    else:
        raw_after = content[1:]
        pad = len(raw_after) - len(raw_after.lstrip(" \t"))
        if "\t" in raw_after[:pad]:
            after_dash = raw_after.lstrip(" \t")
            item_col = expected_indent + 2
        else:
            after_dash = raw_after[pad:]
            item_col = expected_indent + 1 + pad

    if after_dash and _is_seq_indicator(after_dash):
        return _parse_block_sequence(
            lines,
            line_idx + 1,
            item_col,
            initial_item=(after_dash, line_idx),
        )

    kv = _split_block_key_value(after_dash) if after_dash else None
    if kv is not None:
        key, raw_rest = kv
        return _parse_block_mapping(
            lines,
            line_idx + 1,
            item_col,
            initial_entry=(key, raw_rest, line_idx),
        )

    return _parse_inline_or_nested_value(
        lines, line_idx, expected_indent, after_dash, allow_indentless_seq=False
    )


def _parse_block_sequence(
    lines: list[str],
    start_idx: int,
    expected_indent: int,
    initial_item: tuple[str, int] | None = None,
) -> tuple[list[Any], int]:
    items: list[Any] = []
    idx = start_idx

    if initial_item is not None:
        init_content, init_line = initial_item
        val, idx = _parse_seq_entry(lines, init_line, expected_indent, init_content)
        items.append(val)

    while True:
        nxt = _next_content_line(lines, idx)
        if nxt is None:
            return items, len(lines)
        line_idx, indent, content = nxt
        if indent == 0 and _is_doc_end_marker(content):
            return items, line_idx
        if indent < expected_indent:
            return items, line_idx
        if indent > expected_indent:
            raise ValueError(f"unexpected YAML indentation in sequence on line {line_idx + 1}")
        if not _is_seq_indicator(content):
            return items, line_idx

        val, idx = _parse_seq_entry(lines, line_idx, expected_indent, content)
        items.append(val)


def _parse_yaml_stdlib(text: str) -> dict[str, Any]:
    lines = text.splitlines()
    nxt = _next_content_line(lines, 0)
    if nxt is None or (nxt[1] == 0 and _is_doc_end_marker(nxt[2])):
        raise ValueError("empty frontmatter is not a YAML mapping")
    line_idx, indent, _ = nxt
    node, end_idx = _parse_block_node(lines, line_idx, indent)
    rem = _next_content_line(lines, end_idx)
    if rem is not None:
        if rem[1] == 0 and _is_doc_end_marker(rem[2]):
            after_doc = _next_content_line(lines, rem[0] + 1)
            if after_doc is not None:
                raise ValueError(
                    f"unexpected YAML content after document-end '...' on line {after_doc[0] + 1}"
                )
        else:
            raise ValueError(f"unexpected trailing YAML content on line {rem[0] + 1}")
    if not isinstance(node, dict):
        raise ValueError("frontmatter must parse as a YAML mapping")
    return node


def parse_yaml_mapping(text: str, force_stdlib: bool = False) -> dict[str, Any]:
    """Parse YAML 1.2 Core Schema frontmatter into a dict, rejecting non-mappings and duplicate keys."""
    if not force_stdlib and yaml is not None:
        try:
            loaded = yaml.load(text, Loader=_OQFLoader)
        except Exception as exc:
            raise ValueError(f"YAML parse error: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError("frontmatter must parse as a YAML mapping")
        return loaded
    return _parse_yaml_stdlib(text)


# ---------------------------------------------------------------------------
# Fast Frontmatter Header & H1 Reader
# ---------------------------------------------------------------------------

def _strip_inline_markdown(text: str) -> str:
    """Strip CommonMark ATX trailing '#', inline code backticks, links, and emphasis."""
    s = text.strip()
    # Strip optional closing ATX '#' sequence when preceded by whitespace (or entire line of '#')
    if s and all(ch == "#" for ch in s):
        return ""
    s = re.sub(r"[ \t]+#+[ \t]*$", "", s)

    # Protect inline code spans first so literal '*' / '_' inside backticks are preserved
    code_spans: list[str] = []

    def _stash_code(m: re.Match[str]) -> str:
        inner = m.group(2)
        if len(inner) >= 2 and inner[0] == " " and inner[-1] == " " and inner.strip(" ") != "":
            inner = inner[1:-1]
        idx = len(code_spans)
        code_spans.append(inner)
        return f"\x00CODE{idx}\x00"

    s = re.sub(r"(`+)(.+?)\1", _stash_code, s)

    # Protect backslash-escaped ASCII punctuation before emphasis stripping
    escaped_chars: list[str] = []

    def _stash_esc(m: re.Match[str]) -> str:
        idx = len(escaped_chars)
        escaped_chars.append(m.group(1))
        return f"\x00ESC{idx}\x00"

    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!~|])", _stash_esc, s)

    # Images ![alt](url) -> alt, links [label](url) or [label][ref] -> label
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", s)
    # Bold, italic, strikethrough
    s = re.sub(r"(\*\*|__|~~)(.+?)\1", r"\2", s)
    s = re.sub(r"(?<!\w)(\*|_)(.+?)\1(?!\w)", r"\2", s)
    s = re.sub(r"\*(.+?)\*", r"\1", s)

    for idx, ch in enumerate(escaped_chars):
        s = s.replace(f"\x00ESC{idx}\x00", ch)
    for idx, span in enumerate(code_spans):
        s = s.replace(f"\x00CODE{idx}\x00", span)
    return s.strip()


def _extract_first_h1_from_stream(fh: Any) -> str | None:
    """Read lines from body stream until first CommonMark ATX H1 outside code blocks."""
    in_fence = False
    fence_char = ""
    fence_len = 0

    for raw_line in fh:
        line = raw_line.rstrip("\r\n")
        if in_fence:
            stripped = line.lstrip(" ")
            lead = len(line) - len(stripped)
            if lead <= 3 and stripped.startswith(fence_char * fence_len):
                tail = stripped[fence_len:]
                if all(c == fence_char for c in tail.rstrip(" \t")) and fence_char not in tail.lstrip(fence_char):
                    in_fence = False
            continue

        m_fence = FENCE_OPEN_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            info = m_fence.group(2)
            # Backtick info strings cannot contain backticks per CommonMark
            if marker[0] != "`" or "`" not in info:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        # ATX_H1_RE already excludes 4-space and tab indented code lines
        m_h1 = ATX_H1_RE.match(line)
        if m_h1:
            raw_heading = m_h1.group(1) or ""
            cleaned = _strip_inline_markdown(raw_heading)
            if cleaned:
                return cleaned
    return None


def read_frontmatter(
    path: Path,
    *,
    extract_h1_if_untitled: bool = False,
    force_stdlib: bool = False,
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Read only the opening YAML frontmatter block (and optional H1 fallback).

    Returns (meta, body_h1, error_reason).
    - If line 1 is not '---' (with no UTF-8 BOM per SPEC.md §4 rule 1), stops after
      line 1 and returns (None, None, "no_frontmatter").
    - If frontmatter is unclosed or invalid YAML, returns (None, None, "<reason>").
    """
    try:
        with path.open("r", encoding="utf-8") as fh:
            first = fh.readline()
            if first not in ("---\n", "---\r\n", "---"):
                return None, None, "no_frontmatter"
            if first == "---":
                return None, None, "unclosed_frontmatter"

            fm_lines: list[str] = []
            closed = False
            for line in fh:
                if line in ("---\n", "---\r\n", "---"):
                    closed = True
                    break
                fm_lines.append(line.rstrip("\r\n"))

            if not closed:
                return None, None, "unclosed_frontmatter"

            try:
                meta = parse_yaml_mapping("\n".join(fm_lines), force_stdlib=force_stdlib)
            except ValueError as exc:
                return None, None, str(exc)

            body_h1: str | None = None
            if extract_h1_if_untitled:
                raw_title = coerce_optional_str(meta.get("title"))
                if raw_title is None or not raw_title.strip():
                    body_h1 = _extract_first_h1_from_stream(fh)

            return meta, body_h1, None
    except (OSError, UnicodeDecodeError) as exc:
        return None, None, str(exc)


def count_triage_open_bullets(path: Path) -> int:
    """Count open top-level list bullets in triage.md outside code blocks (SPEC.md §9.3)."""
    try:
        with path.open("r", encoding="utf-8") as fh:
            in_fence = False
            fence_char = ""
            fence_len = 0
            count = 0
            top_indent: int | None = None

            for raw_line in fh:
                line = raw_line.rstrip("\r\n")
                if in_fence:
                    stripped = line.lstrip(" ")
                    lead = len(line) - len(stripped)
                    if lead <= 3 and stripped.startswith(fence_char * fence_len):
                        tail = stripped[fence_len:]
                        if all(c == fence_char for c in tail.rstrip(" \t")):
                            in_fence = False
                    continue

                m_fence = FENCE_OPEN_RE.match(line)
                if m_fence:
                    marker = m_fence.group(1)
                    info = m_fence.group(2)
                    if marker[0] != "`" or "`" not in info:
                        in_fence = True
                        fence_char = marker[0]
                        fence_len = len(marker)
                        continue

                if line.startswith("\t"):
                    continue
                indent = len(line) - len(line.lstrip(" "))
                if indent > 3:
                    continue
                stripped = line[indent:]
                if stripped.startswith("#") or THEMATIC_BREAK_RE.match(line):
                    top_indent = None
                    continue
                if len(stripped) >= 2 and stripped[0] in ("-", "*", "+") and stripped[1] in (" ", "\t"):
                    if top_indent is None or indent <= top_indent:
                        top_indent = indent
                        bullet_body = stripped[2:].lstrip(" \t")
                        if re.match(r"^\[[xX]\](?:[ \t]|$)", bullet_body):
                            continue
                        count += 1
            return count
    except (OSError, UnicodeDecodeError):
        return 0


# ---------------------------------------------------------------------------
# SPEC.md §5 & §10.2 Value-Shape Normalization & Timestamp Parsing
# ---------------------------------------------------------------------------

def is_blank(value: Any) -> bool:
    """SPEC.md §10.2 rule 1: null, '', [], and {} are treated identically to absent."""
    return value is None or value == "" or value == [] or value == {}


def coerce_optional_str(value: Any) -> str | None:
    """SPEC.md §10.2 rule 3: coerce bool/int/float lookalikes on optional string fields."""
    if is_blank(value):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return str(value)
    return None


def as_string_list(value: Any) -> list[str]:
    """SPEC.md §10.2 rule 2: promote scalar to 1-element list (no comma splitting), drop blanks/non-scalars."""
    if is_blank(value):
        return []
    raw_items = value if isinstance(value, list) else [value]
    result: list[str] = []
    for elem in raw_items:
        coerced = coerce_optional_str(elem)
        if coerced is not None and coerced.strip() != "":
            result.append(coerced)
    return result


def parse_blocked_by(value: Any) -> tuple[list[str], bool]:
    """SPEC.md §5.3 & §10.2 rule 2: retain blank/non-scalar elements in blocked_by as unresolvable."""
    if is_blank(value):
        return [], False
    raw_items = value if isinstance(value, list) else [value]
    valid_ids: list[str] = []
    has_invalid = False
    for elem in raw_items:
        coerced = coerce_optional_str(elem)
        if coerced is None or coerced.strip() == "":
            has_invalid = True
        else:
            valid_ids.append(coerced)
    return valid_ids, has_invalid


def as_verified_list(value: Any) -> list[dict[str, Any]]:
    """SPEC.md §6.4 & §10.2 rule 2: promote a bare { by, at } mapping to a 1-element list."""
    if is_blank(value):
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [e for e in value if isinstance(e, dict)]
    return []


def parse_timestamp(value: Any) -> datetime | None:
    """Parse RFC 3339 date-time (with mandatory offset) or full-date into UTC datetime (Python 3.9+ safe)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return None
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, 0, 0, 0, tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None

    m_date = DATE_RE.match(value)
    if m_date:
        year, month, day = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        try:
            return datetime(year, month, day, 0, 0, 0, tzinfo=timezone.utc)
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
    frac = m_dt.group(7)
    tz_raw = m_dt.group(8)
    tz_sign = m_dt.group(9)
    tz_hour = m_dt.group(10)
    tz_min = m_dt.group(11)

    microsecond = int(frac[:6].ljust(6, "0")) if frac else 0

    if tz_raw in ("Z", "z"):
        tz = timezone.utc
    else:
        oh = int(tz_hour)
        om = int(tz_min)
        if oh > 23 or om > 59:
            return None
        delta = timedelta(hours=oh, minutes=om)
        if tz_sign == "-":
            delta = -delta
        tz = timezone(delta)

    try:
        dt = datetime(year, month, day, hour, minute, second, microsecond, tzinfo=tz)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc)


def format_utc_datetime(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc)
    if utc_dt.microsecond:
        return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def raw_timestamp_str(value: Any) -> str | None:
    if is_blank(value):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.isoformat()
        return format_utc_datetime(value)
    if isinstance(value, date):
        return value.isoformat()
    return coerce_optional_str(value)


# ---------------------------------------------------------------------------
# Path Safety, Bundle Root Discovery, and Workspace Root Resolution
# ---------------------------------------------------------------------------

def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def probe_bundle_root(candidate_dir: Path, *, force_stdlib: bool = False) -> dict[str, Any] | None:
    """Return root index.md frontmatter if candidate_dir is a valid OQF bundle root, else None."""
    index_path = candidate_dir / "index.md"
    try:
        if not os.path.isfile(index_path):
            return None
        canonical_dir = candidate_dir.resolve()
        canonical_index = index_path.resolve()
        if not _is_within(canonical_index, canonical_dir):
            return None
    except OSError:
        return None

    meta, _, err = read_frontmatter(
        index_path, extract_h1_if_untitled=False, force_stdlib=force_stdlib
    )
    if err is not None or meta is None:
        return None
    version = meta.get("oqf_version")
    if isinstance(version, str) and version.strip() != "":
        return meta
    return None


def discover_bundle_roots(
    cli_paths: list[Path], *, force_stdlib: bool = False
) -> list[tuple[Path, dict[str, Any]]]:
    """Discover OQF bundle roots across one or more paths without descending into bundles."""
    discovered: dict[Path, dict[str, Any]] = {}

    for start_path in cli_paths:
        try:
            canonical_start = start_path.resolve()
        except OSError:
            continue

        if canonical_start in discovered:
            continue

        # 1. Direct bundle root check
        direct_meta = probe_bundle_root(canonical_start, force_stdlib=force_stdlib)
        if direct_meta is not None:
            discovered[canonical_start] = direct_meta
            continue

        # 2. Check ./queue/index.md explicitly (while still walking siblings for multi-repo roots)
        queue_subdir = canonical_start / "queue"
        if os.path.isdir(queue_subdir):
            try:
                canon_queue = queue_subdir.resolve()
                if canon_queue not in discovered:
                    q_meta = probe_bundle_root(canon_queue, force_stdlib=force_stdlib)
                    if q_meta is not None:
                        discovered[canon_queue] = q_meta
            except OSError:
                pass

        # 3. Fast pruned directory walk guarding symlink loops via (st_dev, st_ino)
        visited_inodes: set[tuple[int, int]] = set()
        stack: list[Path] = [canonical_start]

        while stack:
            current = stack.pop()
            try:
                st = os.stat(current)
            except OSError:
                continue
            dev_ino = (st.st_dev, st.st_ino)
            if dev_ino in visited_inodes:
                continue
            visited_inodes.add(dev_ino)

            try:
                canon_cur = current.resolve()
            except OSError:
                continue

            if canon_cur in discovered:
                continue

            if canon_cur != canonical_start:
                cur_meta = probe_bundle_root(canon_cur, force_stdlib=force_stdlib)
                if cur_meta is not None:
                    discovered[canon_cur] = cur_meta
                    continue

            try:
                with os.scandir(current) as it:
                    subdirs = sorted(
                        (entry for entry in it if entry.is_dir(follow_symlinks=True)),
                        key=lambda e: e.name,
                        reverse=True,
                    )
            except OSError:
                continue

            for entry in subdirs:
                name = entry.name
                if name in PRUNE_DIRS:
                    continue
                if name.startswith("."):
                    if name in DOT_BUNDLE_DIRS:
                        try:
                            dot_dir = Path(entry.path).resolve()
                            if dot_dir not in discovered:
                                dot_meta = probe_bundle_root(dot_dir, force_stdlib=force_stdlib)
                                if dot_meta is not None:
                                    discovered[dot_dir] = dot_meta
                        except OSError:
                            pass
                    continue
                stack.append(Path(entry.path))

    return sorted(discovered.items(), key=lambda pair: pair[0].as_posix())


def determine_workspace_root(canonical_bundle_root: Path, index_meta: dict[str, Any]) -> Path:
    """Determine canonical workspace_root per SPEC.md §7.1."""
    raw_ws = index_meta.get("workspace_root")
    if not is_blank(raw_ws):
        if isinstance(raw_ws, str) and raw_ws.strip() != "":
            try:
                candidate = (canonical_bundle_root / raw_ws).resolve()
                if candidate.is_dir() and (
                    candidate == canonical_bundle_root or _is_within(canonical_bundle_root, candidate)
                ):
                    return candidate
            except OSError:
                pass
        # Step 1 failure falls back directly to step 3 (<canonical_bundle_root>) per §7.1
        return canonical_bundle_root

    for candidate in (canonical_bundle_root, *canonical_bundle_root.parents):
        if (candidate / ".git").exists():
            return candidate
    return canonical_bundle_root


# ---------------------------------------------------------------------------
# Item Enumeration & SPEC.md §§5-6 Property Evaluation
# ---------------------------------------------------------------------------

def _derive_display_title(
    meta: dict[str, Any], body_h1: str | None, stem: str, explicit_id: str | None
) -> str:
    """SPEC.md §4.3 display title fallback: frontmatter title -> first body H1 -> filename stem."""
    fm_title = coerce_optional_str(meta.get("title"))
    if fm_title is not None and fm_title.strip() != "":
        return fm_title
    if body_h1 is not None and body_h1.strip() != "":
        return body_h1
    if explicit_id and stem.startswith(f"{explicit_id}-"):
        remainder = stem[len(explicit_id) + 1 :]
        if remainder:
            return remainder
    return stem


def _parse_raw_item(
    item_file: Path,
    rel_posix: str,
    meta: dict[str, Any],
    body_h1: str | None,
    archived: bool,
) -> dict[str, Any] | None:
    """Validate item status presence (§3.2 rule 2) and extract normalized item facts."""
    raw_status = meta.get("status")
    if is_blank(raw_status) or (isinstance(raw_status, str) and raw_status.strip() == ""):
        return None

    known_status = isinstance(raw_status, str) and raw_status in VALID_STATUSES
    if isinstance(raw_status, str):
        status = raw_status
    else:
        coerced_status = coerce_optional_str(raw_status)
        status = coerced_status if coerced_status is not None else str(raw_status)

    raw_id = coerce_optional_str(meta.get("id"))
    explicit_id = raw_id if (raw_id is not None and raw_id.strip() != "") else None
    effective_id = explicit_id if explicit_id is not None else item_file.stem
    title = _derive_display_title(meta, body_h1, item_file.stem, explicit_id)

    valid_blocker_ids, has_invalid_blocker = parse_blocked_by(meta.get("blocked_by"))

    return {
        "file": item_file,
        "rel_posix": rel_posix,
        "meta": meta,
        "archived": archived,
        "id": effective_id,
        "title": title,
        "status": status,
        "known_status": known_status,
        "is_terminal": known_status and status in TERMINAL_STATUSES,
        "valid_blocker_ids": valid_blocker_ids,
        "has_invalid_blocker": has_invalid_blocker,
    }


def _enumerate_items_in_tree(
    canonical_bundle_root: Path,
    start_dir: Path,
    *,
    archived: bool,
    force_stdlib: bool,
) -> list[dict[str, Any]]:
    """Walk active tree (excluding archive/) or archive/ tree safely within canonical_bundle_root."""
    raw_items: list[dict[str, Any]] = []
    visited_inodes: set[tuple[int, int]] = set()
    stack: list[Path] = [start_dir]

    while stack:
        current = stack.pop()
        try:
            canon_cur = current.resolve()
            if not _is_within(canon_cur, canonical_bundle_root):
                continue
            st = os.stat(canon_cur)
        except OSError:
            continue

        dev_ino = (st.st_dev, st.st_ino)
        if dev_ino in visited_inodes:
            continue
        visited_inodes.add(dev_ino)

        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue

        subdirs: list[Path] = []
        for entry in entries:
            name = entry.name
            if name.startswith("."):
                continue
            entry_path = current / name

            try:
                if entry.is_dir(follow_symlinks=True):
                    if not archived and current == canonical_bundle_root and name == "archive":
                        continue
                    canon_sub = entry_path.resolve()
                    if not _is_within(canon_sub, canonical_bundle_root):
                        continue
                    subdirs.append(entry_path)
                    continue

                if not entry.is_file(follow_symlinks=True):
                    continue
                if not name.endswith(".md") or name in RESERVED_FILENAMES:
                    continue
                canon_file = entry_path.resolve()
                if not _is_within(canon_file, canonical_bundle_root):
                    continue
            except OSError:
                continue

            meta, body_h1, err = read_frontmatter(
                entry_path,
                extract_h1_if_untitled=True,
                force_stdlib=force_stdlib,
            )
            if err is not None or meta is None:
                continue

            rel_posix = entry_path.relative_to(canonical_bundle_root).as_posix()
            parsed = _parse_raw_item(entry_path, rel_posix, meta, body_h1, archived=archived)
            if parsed is not None:
                raw_items.append(parsed)

        for sd in reversed(subdirs):
            stack.append(sd)

    return raw_items


def _compute_verification_tier(meta: dict[str, Any]) -> str:
    """Compute verification_tier per SPEC.md §6.4."""
    raw_resolved = meta.get("resolved")
    resolved_at_dt: datetime | None = None
    if not is_blank(raw_resolved) and isinstance(raw_resolved, dict):
        raw_res_at = raw_resolved.get("at")
        if not is_blank(raw_res_at):
            resolved_at_dt = parse_timestamp(raw_res_at)
            if resolved_at_dt is None:
                # SPEC.md §6.4: fail closed when resolved.at is present but unparseable
                return "unverified"

    current_actors: list[str] = []
    for ev in as_verified_list(meta.get("verified")):
        ev_by = ev.get("by")
        if not isinstance(ev_by, str) or ev_by.strip() == "":
            continue
        ev_at = parse_timestamp(ev.get("at"))
        if ev_at is None:
            continue
        if resolved_at_dt is None or ev_at >= resolved_at_dt:
            current_actors.append(ev_by)

    if not current_actors:
        return "unverified"
    if any(HUMAN_ACTOR_RE.match(actor) for actor in current_actors):
        return "human-verified"
    return "machine-verified"


def _evaluate_item(
    raw: dict[str, Any],
    *,
    blockers_satisfied: bool,
    now: datetime,
    c_worker: set[str] | None,
    bundle_root_posix: str,
    bundle_title: str | None,
) -> tuple[dict[str, Any], tuple[Any, ...]]:
    """Compute full SPEC.md §§5-6 operational properties and §5.5 sort key for one item."""
    meta = raw["meta"]
    archived = raw["archived"]
    status = raw["status"]
    known_status = raw["known_status"]
    is_terminal = raw["is_terminal"]

    # Priority (default p2) & rank
    raw_priority = meta.get("priority")
    if is_blank(raw_priority):
        priority = "p2"
    else:
        coerced_p = coerce_optional_str(raw_priority)
        priority = coerced_p if coerced_p is not None else "p2"
    priority_rank = PRIORITY_RANK.get(priority, 2) if isinstance(raw_priority, str) or is_blank(raw_priority) else 2

    # Effort (raw or None, rank default m = 2)
    raw_effort = meta.get("effort")
    effort = coerce_optional_str(raw_effort)
    effort_rank = EFFORT_RANK.get(effort, 2) if (effort is not None and isinstance(raw_effort, str)) else 2

    # Mode
    raw_mode = meta.get("mode")
    mode = coerce_optional_str(raw_mode)
    is_autonomous = isinstance(raw_mode, str) and raw_mode == "autonomous"

    capabilities = as_string_list(meta.get("capabilities"))
    tags = as_string_list(meta.get("tags"))
    start_from = as_string_list(meta.get("start_from"))
    deliver_to = as_string_list(meta.get("deliver_to"))
    done_when = as_string_list(meta.get("done_when"))

    # Lease state (SPEC.md §5.2)
    raw_claim = meta.get("claim")
    claimed_by: str | None = None
    claim_expires_at: str | None = None

    if is_terminal:
        lease_state = "none"
    elif is_blank(raw_claim):
        lease_state = "unclaimed"
    elif not isinstance(raw_claim, dict):
        lease_state = "malformed"
    else:
        c_by = raw_claim.get("by")
        c_exp_raw = raw_claim.get("expires_at")
        valid_by = isinstance(c_by, str) and c_by.strip() != ""
        if valid_by:
            claimed_by = c_by
        c_exp_dt = parse_timestamp(c_exp_raw) if not is_blank(c_exp_raw) else None
        if not is_blank(c_exp_raw):
            claim_expires_at = raw_timestamp_str(c_exp_raw)
        if not valid_by or c_exp_dt is None:
            lease_state = "malformed"
        elif now < c_exp_dt:
            lease_state = "active"
        else:
            lease_state = "expired"

    # Timing: not_before -> deferred, due -> overdue (SPEC.md §5.4)
    raw_not_before = meta.get("not_before")
    not_before_str = raw_timestamp_str(raw_not_before)
    if is_blank(raw_not_before):
        deferred = False
    else:
        nb_dt = parse_timestamp(raw_not_before)
        deferred = True if nb_dt is None else (now < nb_dt)

    raw_due = meta.get("due")
    due_str = raw_timestamp_str(raw_due)
    due_dt = parse_timestamp(raw_due) if not is_blank(raw_due) else None
    overdue = bool(not is_terminal and due_dt is not None and now >= due_dt)

    # Created timestamp for §5.5 tie-breaking (ignore incomplete created lacking required 'by' per §10.2)
    raw_created = meta.get("created")
    created_dt: datetime | None = None
    if (
        isinstance(raw_created, dict)
        and isinstance(raw_created.get("by"), str)
        and raw_created["by"].strip() != ""
        and not is_blank(raw_created.get("at"))
    ):
        created_dt = parse_timestamp(raw_created.get("at"))

    # Eligibility predicates (SPEC.md §5.6)
    caps_set = set(capabilities)
    caps_match = True if c_worker is None else (caps_set <= c_worker)

    runnable = bool(
        not archived
        and known_status
        and status == "open"
        and lease_state in ("unclaimed", "expired")
        and blockers_satisfied
        and not deferred
        and "human" not in caps_set
        and caps_match
    )

    human_actionable = bool(
        not archived
        and known_status
        and (status == "needs-human" or (status == "open" and "human" in caps_set))
        and lease_state in ("unclaimed", "expired")
        and blockers_satisfied
        and not deferred
    )

    burn_eligible = bool(runnable and is_autonomous and len(done_when) >= 1)

    verification_tier = _compute_verification_tier(meta)
    item_path = f"{bundle_root_posix}/{raw['rel_posix']}"

    item_dict: dict[str, Any] = {
        "id": raw["id"],
        "title": raw["title"],
        "status": status,
        "priority": priority,
        "effort": effort,
        "mode": mode,
        "capabilities": capabilities,
        "tags": tags,
        "lease_state": lease_state,
        "claimed_by": claimed_by,
        "claim_expires_at": claim_expires_at,
        "blockers_satisfied": blockers_satisfied,
        "deferred": deferred,
        "overdue": overdue,
        "runnable": runnable,
        "human_actionable": human_actionable,
        "burn_eligible": burn_eligible,
        "verification_tier": verification_tier,
        "due": due_str,
        "not_before": not_before_str,
        "start_from": start_from,
        "deliver_to": deliver_to,
        "done_when": done_when,
        "bundle_root": bundle_root_posix,
        "bundle_title": bundle_title,
        "item_path": item_path,
    }

    sort_key = (
        priority_rank,
        0 if due_dt is not None else 1,
        due_dt if due_dt is not None else MAX_UTC_DATETIME,
        effort_rank,
        0 if created_dt is not None else 1,
        created_dt if created_dt is not None else MAX_UTC_DATETIME,
        raw["rel_posix"],
        bundle_root_posix,
        raw["id"],
    )
    return item_dict, sort_key


def scan_bundle(
    canonical_bundle_root: Path,
    index_meta: dict[str, Any],
    *,
    now: datetime,
    c_worker: set[str] | None,
    include_archive: bool = False,
    force_stdlib: bool = False,
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], tuple[Any, ...], bool, int]]]:
    """Scan a single OQF bundle with lazy archive/ resolution."""
    workspace_root = determine_workspace_root(canonical_bundle_root, index_meta)
    bundle_root_posix = canonical_bundle_root.as_posix()
    bundle_title = coerce_optional_str(index_meta.get("title"))
    bundle_description = coerce_optional_str(index_meta.get("description"))
    oqf_version = str(index_meta.get("oqf_version"))

    active_raw = _enumerate_items_in_tree(
        canonical_bundle_root,
        canonical_bundle_root,
        archived=False,
        force_stdlib=force_stdlib,
    )

    active_ids = {it["id"] for it in active_raw}
    needs_archive_lookup = include_archive or any(
        dep_id not in active_ids
        for it in active_raw
        for dep_id in it["valid_blocker_ids"]
    )

    archived_raw: list[dict[str, Any]] = []
    if needs_archive_lookup:
        archive_dir = canonical_bundle_root / "archive"
        try:
            if os.path.isdir(archive_dir) and _is_within(archive_dir.resolve(), canonical_bundle_root):
                archived_raw = _enumerate_items_in_tree(
                    canonical_bundle_root,
                    archive_dir,
                    archived=True,
                    force_stdlib=force_stdlib,
                )
        except OSError:
            archived_raw = []

    all_loaded = active_raw + archived_raw
    items_by_id: dict[str, list[dict[str, Any]]] = {}
    for it in all_loaded:
        items_by_id.setdefault(it["id"], []).append(it)
    duplicate_ids = {iid for iid, group in items_by_id.items() if len(group) > 1}

    # Cycle-safe dependency traversal across all items, including duplicate IDs (SPEC.md §5.3)
    visit_state: dict[str, int] = {}
    reaches_cycle: dict[str, bool] = {}

    def _has_cycle(node_id: str) -> bool:
        st = visit_state.get(node_id, 0)
        if st == 1:
            return True
        if st == 2:
            return reaches_cycle[node_id]
        visit_state[node_id] = 1
        cyclic = False
        for target in items_by_id.get(node_id, ()):
            for dep in target["valid_blocker_ids"]:
                if _has_cycle(dep):
                    cyclic = True
        visit_state[node_id] = 2
        reaches_cycle[node_id] = cyclic
        return cyclic

    def _compute_blockers_satisfied(raw_item: dict[str, Any]) -> bool:
        if raw_item["has_invalid_blocker"]:
            return False
        own_id = raw_item["id"]
        deps = raw_item["valid_blocker_ids"]
        if not deps:
            return True
        for dep_id in deps:
            if dep_id == own_id or dep_id in duplicate_ids:
                return False
            if _has_cycle(dep_id):
                return False
            targets = items_by_id.get(dep_id)
            if not targets or len(targets) != 1:
                return False
            target = targets[0]
            if not target["known_status"] or target["status"] != "done":
                return False
        return True

    active_evaluated: list[tuple[dict[str, Any], tuple[Any, ...], bool, int]] = []
    for raw in active_raw:
        bsat = _compute_blockers_satisfied(raw)
        item_dict, sort_key = _evaluate_item(
            raw,
            blockers_satisfied=bsat,
            now=now,
            c_worker=c_worker,
            bundle_root_posix=bundle_root_posix,
            bundle_title=bundle_title,
        )
        eff_rank = sort_key[3]
        active_evaluated.append((item_dict, sort_key, False, eff_rank))

    output_candidates = list(active_evaluated)
    if include_archive:
        for raw in archived_raw:
            bsat = _compute_blockers_satisfied(raw)
            item_dict, sort_key = _evaluate_item(
                raw,
                blockers_satisfied=bsat,
                now=now,
                c_worker=c_worker,
                bundle_root_posix=bundle_root_posix,
                bundle_title=bundle_title,
            )
            eff_rank = sort_key[3]
            output_candidates.append((item_dict, sort_key, True, eff_rank))

    # Reserved handoff.md & triage.md inspection
    handoff_path = canonical_bundle_root / "handoff.md"
    handoff_present = False
    handoff_updated_at: str | None = None
    handoff_updated_by: str | None = None
    handoff_focus: list[str] = []
    try:
        if os.path.isfile(handoff_path) and _is_within(handoff_path.resolve(), canonical_bundle_root):
            handoff_present = True
            h_meta, _, h_err = read_frontmatter(
                handoff_path, extract_h1_if_untitled=False, force_stdlib=force_stdlib
            )
            if h_err is None and h_meta is not None:
                handoff_updated_at = raw_timestamp_str(h_meta.get("updated_at"))
                raw_uby = h_meta.get("updated_by")
                if isinstance(raw_uby, str) and raw_uby.strip():
                    handoff_updated_by = raw_uby
                handoff_focus = as_string_list(h_meta.get("focus"))
    except OSError:
        pass

    triage_path = canonical_bundle_root / "triage.md"
    triage_present = False
    triage_open_bullets = 0
    try:
        if os.path.isfile(triage_path) and _is_within(triage_path.resolve(), canonical_bundle_root):
            triage_present = True
            triage_open_bullets = count_triage_open_bullets(triage_path)
    except OSError:
        pass

    active_dicts = [entry[0] for entry in active_evaluated]
    status_counts = {s: sum(1 for it in active_dicts if it["status"] == s) for s in sorted(VALID_STATUSES)}
    counts = {
        "active_items": len(active_dicts),
        "runnable": sum(1 for it in active_dicts if it["runnable"]),
        "burn_eligible": sum(1 for it in active_dicts if it["burn_eligible"]),
        "human_actionable": sum(1 for it in active_dicts if it["human_actionable"]),
        "active_claims": sum(1 for it in active_dicts if it["lease_state"] == "active"),
        "expired_claims": sum(1 for it in active_dicts if it["lease_state"] == "expired"),
        "malformed_claims": sum(1 for it in active_dicts if it["lease_state"] == "malformed"),
        "blocked": sum(
            1
            for it, raw in zip(active_dicts, active_raw)
            if (raw["known_status"] and it["status"] == "blocked")
            or (not raw["is_terminal"] and not it["blockers_satisfied"])
        ),
        "triage": sum(1 for it, raw in zip(active_dicts, active_raw) if raw["known_status"] and it["status"] == "triage"),
        "done": sum(1 for it, raw in zip(active_dicts, active_raw) if raw["known_status"] and it["status"] == "done"),
        "dropped": sum(1 for it, raw in zip(active_dicts, active_raw) if raw["known_status"] and it["status"] == "dropped"),
    }

    bundle_info: dict[str, Any] = {
        "bundle_root": bundle_root_posix,
        "workspace_root": workspace_root.as_posix(),
        "oqf_version": oqf_version,
        "title": bundle_title,
        "description": bundle_description,
        "handoff_present": handoff_present,
        "handoff_updated_at": handoff_updated_at,
        "handoff_updated_by": handoff_updated_by,
        "handoff_focus": handoff_focus,
        "triage_present": triage_present,
        "triage_open_bullets": triage_open_bullets,
        "counts": counts,
        "status_counts": status_counts,
    }
    return bundle_info, output_candidates


# ---------------------------------------------------------------------------
# CLI Argument Parsing, Filtering, and Output Formatting
# ---------------------------------------------------------------------------

def _split_csv_flags(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []
    tokens: list[str] = []
    for raw in raw_values:
        for piece in raw.split(","):
            tok = piece.strip()
            if tok:
                tokens.append(tok)
    return tokens


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scan.py",
        description="Zero-LLM single- and multi-repository scanner for Open Queue Format (OQF) v0.1.",
    )
    parser.add_argument(
        "paths",
        metavar="PATHS",
        nargs="*",
        default=["."],
        help="directories to scan for OQF bundles (default: '.')",
    )
    parser.add_argument("--burn", action="store_true", help="only burn-eligible items")
    parser.add_argument("--runnable", action="store_true", help="only runnable items")
    parser.add_argument("--human", action="store_true", help="only human-actionable items")
    parser.add_argument(
        "--stale-claims",
        action="store_true",
        help="only active items whose claim lease has expired",
    )
    parser.add_argument(
        "--can",
        metavar="CAP",
        action="append",
        help="worker capability slug (repeatable or comma-separated; 'none' for empty capability set)",
    )
    parser.add_argument(
        "--status",
        metavar="STATUS",
        action="append",
        help="filter by item status (repeatable or comma-separated)",
    )
    parser.add_argument(
        "--priority",
        metavar="PRIORITY",
        action="append",
        help="filter by priority p0..p4 (repeatable or comma-separated)",
    )
    parser.add_argument(
        "--max-effort",
        metavar="EFFORT",
        help="keep items whose effective effort rank <= EFFORT (xs|s|m|l|xl; omitted effort counts as m)",
    )
    parser.add_argument(
        "--tag",
        metavar="TAG",
        action="append",
        help="only items carrying TAG (repeatable; case-insensitive)",
    )
    parser.add_argument(
        "--include-archive",
        action="store_true",
        help="include archived items under archive/ in item views",
    )
    parser.add_argument(
        "--limit",
        metavar="N",
        type=int,
        help="return at most N items after canonical ranking",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="print per-bundle overview instead of individual items",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON output")
    parser.add_argument(
        "--now",
        metavar="DATETIME",
        help="evaluation instant as an RFC 3339 timestamp (default: current UTC)",
    )
    return parser


def _print_summary_text(now_str: str, bundles: list[dict[str, Any]]) -> None:
    if not bundles:
        print(f"No OQF bundles found. (now: {now_str})")
        return

    for idx, b in enumerate(bundles):
        if idx > 0:
            print()
        label = b["title"] or Path(b["bundle_root"]).name
        print(f"[{label}] {b['bundle_root']} (oqf {b['oqf_version']})")
        if b["description"]:
            print(f"  Scope: {b['description']}")
        if b["handoff_present"]:
            h_detail = f"present (updated {b['handoff_updated_at']})" if b["handoff_updated_at"] else "present"
        else:
            h_detail = "absent"
        t_detail = (
            f"{b['triage_open_bullets']} open bullets" if b["triage_present"] else "absent (0 open bullets)"
        )
        print(f"  Handoff: {h_detail} | Triage inbox: {t_detail}")
        c = b["counts"]
        print(
            "  Counts: "
            f"runnable={c['runnable']}, burn_eligible={c['burn_eligible']}, "
            f"human_actionable={c['human_actionable']}, active_claims={c['active_claims']}, "
            f"expired_claims={c['expired_claims']}, blocked={c['blocked']}, "
            f"triage={c['triage']}, done={c['done']}"
        )


def _print_items_text(
    now_str: str, bundles: list[dict[str, Any]], items: list[dict[str, Any]]
) -> None:
    if not bundles:
        print(f"No OQF bundles found. (now: {now_str})")
        return
    if not items:
        print(f"0 matching items across {len(bundles)} bundle(s). (now: {now_str})")
        return

    print(f"{len(items)} matching item(s) across {len(bundles)} bundle(s) (now: {now_str}):")
    for rank, item in enumerate(items, start=1):
        eff = item["effort"] or "m*"
        overdue_tag = " [OVERDUE]" if item["overdue"] else ""
        print(f"{rank}. [{item['priority']}/{eff}] {item['id']}  {item['title']}{overdue_tag}")

        flags = [
            f"status={item['status']}",
            f"lease={item['lease_state']}",
            f"runnable={'yes' if item['runnable'] else 'no'}",
            f"burn={'yes' if item['burn_eligible'] else 'no'}",
        ]
        if item["human_actionable"]:
            flags.append("human=yes")
        if item["capabilities"]:
            flags.append("caps=[" + ",".join(item["capabilities"]) + "]")
        if item["due"]:
            flags.append(f"due={item['due']}")
        if item["claimed_by"]:
            exp = f" until {item['claim_expires_at']}" if item["claim_expires_at"] else ""
            flags.append(f"claim={item['claimed_by']}{exp}")
        print("   " + "  ".join(flags))
        print(f"   file: {item['item_path']}")
        if item["start_from"]:
            print("   start_from: " + ", ".join(item["start_from"]))
        if item["deliver_to"]:
            print("   deliver_to: " + ", ".join(item["deliver_to"]))


def _main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    # Validate PATHS
    cli_paths: list[Path] = []
    for raw_p in args.paths:
        p = Path(raw_p)
        if not os.path.exists(p):
            print(f"scan.py: path does not exist: {raw_p}", file=sys.stderr)
            return 2
        if not os.path.isdir(p):
            print(f"scan.py: path is not a directory: {raw_p}", file=sys.stderr)
            return 2
        cli_paths.append(p)

    # Validate --now
    now = datetime.now(timezone.utc)
    if args.now is not None:
        parsed_now = parse_timestamp(args.now)
        if parsed_now is None:
            print(
                f"scan.py: invalid --now timestamp {args.now!r} (expected RFC 3339 date-time with offset or YYYY-MM-DD)",
                file=sys.stderr,
            )
            return 2
        now = parsed_now
    now_str = format_utc_datetime(now)

    # Validate --limit
    if args.limit is not None and args.limit < 0:
        print(f"scan.py: --limit must be >= 0 (got {args.limit})", file=sys.stderr)
        return 2

    # Validate --max-effort
    max_effort_rank: int | None = None
    if args.max_effort is not None:
        norm_eff = args.max_effort.strip().lower()
        if norm_eff not in EFFORT_RANK:
            print(
                f"scan.py: invalid --max-effort {args.max_effort!r} (expected xs|s|m|l|xl)",
                file=sys.stderr,
            )
            return 2
        max_effort_rank = EFFORT_RANK[norm_eff]

    # Validate --status
    status_filter: set[str] | None = None
    if args.status is not None:
        s_tokens = [tok.lower() for tok in _split_csv_flags(args.status)]
        if not s_tokens:
            print("scan.py: --status requires at least one status value", file=sys.stderr)
            return 2
        bad_s = [s for s in s_tokens if s not in VALID_STATUSES]
        if bad_s:
            print(
                f"scan.py: invalid --status {bad_s[0]!r} (expected triage|open|blocked|needs-human|done|dropped)",
                file=sys.stderr,
            )
            return 2
        status_filter = set(s_tokens)

    # Validate --priority
    priority_filter: set[str] | None = None
    if args.priority is not None:
        p_tokens = [tok.lower() for tok in _split_csv_flags(args.priority)]
        if not p_tokens:
            print("scan.py: --priority requires at least one priority value", file=sys.stderr)
            return 2
        bad_p = [p for p in p_tokens if p not in PRIORITY_RANK]
        if bad_p:
            print(
                f"scan.py: invalid --priority {bad_p[0]!r} (expected p0|p1|p2|p3|p4)",
                file=sys.stderr,
            )
            return 2
        priority_filter = set(p_tokens)

    # Parse --can capability set (--can none -> empty set())
    c_worker: set[str] | None = None
    if args.can is not None:
        cap_tokens = _split_csv_flags(args.can)
        if not cap_tokens:
            print("scan.py: --can requires a capability slug or 'none'", file=sys.stderr)
            return 2
        c_worker = set()
        for tok in cap_tokens:
            if tok.lower() != "none":
                c_worker.add(tok)

    # Parse --tag filter
    tag_filter: list[str] | None = None
    if args.tag is not None:
        t_tokens = [t.strip().casefold() for t in _split_csv_flags(args.tag)]
        if not t_tokens:
            print("scan.py: --tag requires a non-empty tag value", file=sys.stderr)
            return 2
        tag_filter = t_tokens

    # Discover and scan bundles
    bundle_roots = discover_bundle_roots(cli_paths)
    bundles_out: list[dict[str, Any]] = []
    candidate_entries: list[tuple[dict[str, Any], tuple[Any, ...], bool, int]] = []

    for canon_root, index_meta in bundle_roots:
        b_info, b_items = scan_bundle(
            canon_root,
            index_meta,
            now=now,
            c_worker=c_worker,
            include_archive=args.include_archive,
        )
        bundles_out.append(b_info)
        candidate_entries.extend(b_items)

    if args.summary:
        if args.json:
            agg = {
                "bundle_count": len(bundles_out),
                "active_items": sum(b["counts"]["active_items"] for b in bundles_out),
                "runnable": sum(b["counts"]["runnable"] for b in bundles_out),
                "burn_eligible": sum(b["counts"]["burn_eligible"] for b in bundles_out),
                "human_actionable": sum(b["counts"]["human_actionable"] for b in bundles_out),
                "active_claims": sum(b["counts"]["active_claims"] for b in bundles_out),
                "expired_claims": sum(b["counts"]["expired_claims"] for b in bundles_out),
                "blocked": sum(b["counts"]["blocked"] for b in bundles_out),
                "triage": sum(b["counts"]["triage"] for b in bundles_out),
                "done": sum(b["counts"]["done"] for b in bundles_out),
                "triage_open_bullets": sum(b["triage_open_bullets"] for b in bundles_out),
            }
            print(json.dumps({"now": now_str, "bundles": bundles_out, "summary": agg}, indent=2))
        else:
            _print_summary_text(now_str, bundles_out)
        return 0

    # Filter items
    matched: list[tuple[dict[str, Any], tuple[Any, ...]]] = []
    for item, sort_key, archived, eff_rank in candidate_entries:
        if args.burn and not item["burn_eligible"]:
            continue
        if args.runnable and not item["runnable"]:
            continue
        if args.human and not item["human_actionable"]:
            continue
        if args.stale_claims and (archived or item["lease_state"] != "expired"):
            continue
        if c_worker is not None and not (set(item["capabilities"]) <= c_worker):
            continue
        if status_filter is not None and item["status"] not in status_filter:
            continue
        if priority_filter is not None and item["priority"] not in priority_filter:
            continue
        if max_effort_rank is not None and eff_rank > max_effort_rank:
            continue
        if tag_filter is not None:
            item_tags_cf = {t.casefold() for t in item["tags"]}
            if not all(req in item_tags_cf for req in tag_filter):
                continue
        matched.append((item, sort_key))

    # Canonical SPEC.md §5.5 total-order sort
    matched.sort(key=lambda pair: pair[1])
    sorted_items = [pair[0] for pair in matched]

    if args.limit is not None:
        sorted_items = sorted_items[: args.limit]

    if args.json:
        print(json.dumps({"now": now_str, "bundles": bundles_out, "items": sorted_items}, indent=2))
    else:
        _print_items_text(now_str, bundles_out, sorted_items)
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
            f"error: unexpected scanner failure ({type(exc).__name__}: {detail}); "
            "do NOT open or edit scan.py — inspect queue/*.md frontmatter directly or run validate.py.\n"
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
