#!/usr/bin/env python3
"""Repair paste/format damage in a markdown handoff document.

Fixes applied (in order):
  1. Strip a paste preamble that sits before a bare ``markdown`` line.
  2. Strip a paste trailer beginning with ``## One thing I did NOT change``.
  3. Close an unterminated ```text fence opened by an ``.env`` block.
  4. Unindent 4-space-indented ``Label: value`` bullets to ``- **Label:** value``.
  5. Add ``##`` / ``###`` prefixes to numbered section headers.
  6. Convert consecutive tab-separated lines into pipe-delimited tables.

Idempotent: running twice produces no further changes.

Usage:
  python ops/scripts/fix_md_formatting.py docs/23_handoff.md
  python ops/scripts/fix_md_formatting.py --dry-run docs/23_handoff.md
  python ops/scripts/fix_md_formatting.py --keep-preamble --keep-trailer docs/23_handoff.md
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# 1. Strip paste preamble
# ---------------------------------------------------------------------------

def strip_preamble(text: str) -> tuple[str, bool]:
    """If the file has prose -> ``markdown`` -> ``# Header``, strip the prose.

    Recognises the shape: non-``#`` content, a bare ``markdown`` line, a
    blank line, then a ``#``-prefixed header. Common when a document is
    pasted inside a fenced ``markdown`` block that lost its opening fence.
    """
    if text.lstrip().startswith("#"):
        return text, False
    head = text[:5000]
    m = re.search(r"^markdown\s*\n\s*\n(?=#)", head, re.MULTILINE)
    if not m:
        return text, False
    return text[m.end():], True


# ---------------------------------------------------------------------------
# 2. Strip paste trailer
# ---------------------------------------------------------------------------

def strip_trailer(text: str) -> tuple[str, bool]:
    """If the file ends with ``## One thing I did NOT change``, strip it."""
    marker = "## One thing I did NOT change"
    idx = text.rfind(marker)
    if idx < 0:
        return text, False
    # Only strip if it's in the last 20% of the file (avoids false positives)
    if idx < len(text) * 0.8:
        return text, False
    return text[:idx].rstrip() + "\n", True


# ---------------------------------------------------------------------------
# 3. Close unterminated .env code fence
# ---------------------------------------------------------------------------

def close_env_fence(text: str) -> tuple[str, bool]:
    """If ```text is opened for an .env block and never closed, close it
    after ``BASE_DOMAIN=localhost``."""
    opener = "```text\nFLASK_ENV=dev"
    closer_marker = "BASE_DOMAIN=localhost"
    start = text.find(opener)
    if start < 0:
        return text, False
    end = text.find(closer_marker, start)
    if end < 0:
        return text, False
    insert_at = end + len(closer_marker)
    # Is there already a closing fence within 50 chars?
    if "```" in text[insert_at:insert_at + 50]:
        return text, False
    return text[:insert_at] + "\n```" + text[insert_at:], True


# ---------------------------------------------------------------------------
# 4. Unindent 4-space-indented "Label: value" bullets
# ---------------------------------------------------------------------------

def unindent_labeled_bullets(text: str) -> tuple[str, int]:
    """Turn ``    Demo tenant: slug demo...`` into ``- **Demo tenant:** slug demo...``.

    Only matches lines where the label is a sequence of Capitalised words
    followed by a colon and space, indented exactly four spaces.
    """
    pattern = re.compile(r"^    ([A-Z][a-zA-Z ]{2,}): (.+)$", re.MULTILINE)
    count = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"- **{m.group(1)}:** {m.group(2)}"

    return pattern.sub(repl, text), count


# ---------------------------------------------------------------------------
# 5. Add ## / ### to numbered section headers
# ---------------------------------------------------------------------------

def add_headers(text: str) -> tuple[str, int]:
    """Prefix numbered section headers with ``##`` or ``###``.

    Rule: line starts at column 0, matches ``N. Title`` (capitalised title,
    under 100 chars) -> ``##``. Line matches ``N.M Title`` -> ``###``.
    Lines already prefixed with ``#`` are skipped. Lines inside ``` fences
    are skipped.
    """
    lines = text.split("\n")
    in_code = False
    count = 0
    for i, line in enumerate(lines):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if re.match(r"^\d+\. [A-Z]", line) and len(line) < 100:
            lines[i] = "## " + line
            count += 1
        elif re.match(r"^\d+\.\d+ [A-Z]", line) and len(line) < 100:
            lines[i] = "### " + line
            count += 1
    return "\n".join(lines), count


# ---------------------------------------------------------------------------
# 6. Convert tab-separated runs to pipe tables
# ---------------------------------------------------------------------------

def convert_tables(text: str) -> tuple[str, int]:
    """Turn runs of consecutive tab-separated lines into pipe tables."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    count = 0
    in_code = False
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
            out.append(line)
            i += 1
            continue
        if in_code:
            out.append(line)
            i += 1
            continue
        if "\t" in line and line.strip():
            j = i
            rows: list[str] = []
            while j < len(lines) and "\t" in lines[j] and lines[j].strip():
                rows.append(lines[j])
                j += 1
            if len(rows) >= 2:
                cells = [[c.strip() for c in r.split("\t")] for r in rows]
                width = max(len(r) for r in cells)
                for r in cells:
                    while len(r) < width:
                        r.append("")
                out.append("| " + " | ".join(cells[0]) + " |")
                out.append("|" + "|".join(["---"] * width) + "|")
                for r in cells[1:]:
                    out.append("| " + " | ".join(r) + " |")
                count += 1
                i = j
                continue
        out.append(line)
        i += 1
    return "\n".join(out), count


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Repair paste/format damage in a markdown file.",
    )
    ap.add_argument("path", type=Path, help="markdown file to repair")
    ap.add_argument("--dry-run", action="store_true",
                    help="report changes without writing")
    ap.add_argument("--keep-preamble", action="store_true",
                    help="do not strip paste preamble")
    ap.add_argument("--keep-trailer", action="store_true",
                    help="do not strip paste trailer")
    args = ap.parse_args()

    if not args.path.is_file():
        print(f"error: {args.path} not found", file=sys.stderr)
        return 1

    original = args.path.read_text(encoding="utf-8")
    text = original
    report: list[str] = []

    if not args.keep_preamble:
        text, changed = strip_preamble(text)
        if changed:
            report.append("stripped paste preamble (before 'markdown' line)")

    if not args.keep_trailer:
        text, changed = strip_trailer(text)
        if changed:
            report.append("stripped paste trailer ('## One thing I did NOT change')")

    text, changed = close_env_fence(text)
    if changed:
        report.append("closed unterminated ```text fence after BASE_DOMAIN=localhost")

    text, n = unindent_labeled_bullets(text)
    if n:
        report.append(f"unindented {n} 'Label: value' bullet(s)")

    text, n = add_headers(text)
    if n:
        report.append(f"added ##/### to {n} numbered header(s)")

    text, n = convert_tables(text)
    if n:
        report.append(f"converted {n} tab-separated block(s) to pipe tables")

    if text == original:
        print("No changes needed.")
        return 0

    if args.dry_run:
        print(f"[dry-run] {args.path} — {len(report)} change(s) would be applied:")
        for r in report:
            print(f"  - {r}")
        return 0

    args.path.write_text(text, encoding="utf-8")
    print(f"Updated {args.path} — {len(report)} change(s):")
    for r in report:
        print(f"  - {r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())