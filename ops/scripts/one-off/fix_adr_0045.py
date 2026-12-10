#!/usr/bin/env python3
"""Normalise ADR-0045 to strict markdown. Idempotent.

Fixes CP1252-as-UTF-8 mojibake, then repairs two structural block rules
that a naive "blank around everything" formatter breaks:

  - Fenced code blocks: blank belongs BEFORE the opening fence and AFTER
    the closing fence, never immediately inside either.

  - Tables: blank belongs before the header row and after the last data
    row. Never between rows.

Idempotent. Backs up to *.bak on first write.

Usage:
    python fix_adr_0045.py              # default path
    python fix_adr_0045.py --check      # preview
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

MOJIBAKE = {
    "‚Äî": "—", "â€”": "—", "â€“": "–",
    "¬ß": "§", "Â§": "§",
    "â€™": "’", "â€œ": "“", "â€\x9c": "“", "â€\x9d": "”",
    "â€¢": "•", "‚Üí": "→", "‚Üê": "←",
    "\u00a0": " ",
}


def fix_encoding(text: str) -> tuple[str, list[str]]:
    for bad, good in MOJIBAKE.items():
        text = text.replace(bad, good)
    return text, [p for p in MOJIBAKE if p in text]


def _classify(text: str) -> list[tuple[str, str]]:
    """Kinds: blank, heading, fence_open, fence_close, code, hr,
    table, list, text."""
    lines = text.split("\n")
    out: list[tuple[str, str]] = []
    in_fence = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        prev_was_blank = (i == 0) or (not lines[i - 1].strip())
        if stripped.startswith("```"):
            if not in_fence:
                out.append(("fence_open", line)); in_fence = True
            else:
                out.append(("fence_close", line)); in_fence = False
            continue
        if in_fence:
            out.append(("code", line)); continue
        if not stripped:
            out.append(("blank", "")); continue
        if re.match(r"^#{1,6} ", stripped):
            out.append(("heading", line)); continue
        if re.match(r"^-{3,}\s*$", stripped) and prev_was_blank:
            out.append(("hr", line)); continue
        if stripped.startswith("|"):
            out.append(("table", line)); continue
        if re.match(r"^\s*[-*+] ", line) or re.match(r"^\s*\d+\. ", line):
            out.append(("list", line)); continue
        out.append(("text", line))
    return out


def fix_markdown(text: str) -> str:
    classified = _classify(text)

    # Step 1: drop blanks that are structurally inside a table or a fence
    cleaned: list[tuple[str, str]] = []
    for i, (kind, line) in enumerate(classified):
        if kind == "blank":
            prev_k = classified[i - 1][0] if i > 0 else None
            next_k = classified[i + 1][0] if i + 1 < len(classified) else None
            if prev_k == "table" and next_k == "table":
                continue                    # blank between table rows
            if prev_k == "fence_open":
                continue                    # blank immediately after ```lang
            if next_k == "fence_close":
                continue                    # blank immediately before ```
        cleaned.append((kind, line))

    # Step 2: insert blanks at block boundaries, never inside blocks
    result: list[str] = []
    for i, (kind, line) in enumerate(cleaned):
        if kind == "blank":
            result.append(""); continue

        prev_k = cleaned[i - 1][0] if i > 0 else None
        next_k = cleaned[i + 1][0] if i + 1 < len(cleaned) else None

        insert_before = False
        if kind in ("heading", "fence_open", "hr"):
            insert_before = True
        elif kind == "table":
            insert_before = prev_k != "table" and prev_k is not None
        elif kind == "list":
            insert_before = prev_k != "list" and prev_k is not None
        # fence_close, code, text: no blank before

        if insert_before and result and result[-1] != "":
            result.append("")

        result.append(line.rstrip())

        insert_after = False
        if kind in ("heading", "fence_close", "hr"):
            insert_after = True
        elif kind == "table":
            insert_after = next_k != "table" and next_k is not None
        elif kind == "list":
            insert_after = next_k != "list" and next_k is not None
        # fence_open, code, text: no blank after

        if insert_after and i + 1 < len(cleaned) and cleaned[i + 1][0] != "blank":
            result.append("")

    text = "\n".join(result)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n") + "\n"


DEFAULT_PATH = "docs/adr/0045-bank-account-gl-codes.md"


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    pos = [a for a in argv if not a.startswith("--")]
    path = Path(pos[0]) if pos else Path(DEFAULT_PATH)
    if not path.exists():
        print(f"ERROR: not found: {path}", file=sys.stderr); return 1

    original = path.read_text(encoding="utf-8")
    fixed, remaining = fix_encoding(original)
    if remaining:
        print(f"ERROR: unmapped mojibake: {remaining!r}", file=sys.stderr)
        return 2

    normalised = fix_markdown(fixed)

    if check_only:
        if original == normalised:
            print(f"{path}: already clean"); return 0
        print(f"{path}: would change "
              f"({len(original.splitlines())} → {len(normalised.splitlines())} lines)")
        a, b = original.splitlines(), normalised.splitlines()
        shown = 0
        for i in range(min(len(a), len(b))):
            if a[i] != b[i] and shown < 3:
                print(f"  line {i+1}:\n    - {a[i]!r}\n    + {b[i]!r}")
                shown += 1
        return 0

    backup = path.with_suffix(path.suffix + ".bak")
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
        print(f"Backup: {backup}")
    path.write_bytes(normalised.encode("utf-8"))
    print(f"Wrote:  {path} ({len(normalised.encode())} bytes)")

    _, still = fix_encoding(path.read_text(encoding="utf-8"))
    if still:
        print(f"WARNING: still mojibake'd after write: {still!r}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))