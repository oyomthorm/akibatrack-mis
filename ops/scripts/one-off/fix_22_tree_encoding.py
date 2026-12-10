#!/usr/bin/env python3
"""Reverse CP1251-as-UTF-8 mojibake in docs/22_expanded_repository_tree.md.

Per-line encoding reversal, not whole-file: a single line with a
legitimate Unicode character that CP1251 cannot encode would fail the
whole-file operation. Line-by-line, only the affected lines skip.

Idempotent: already-fixed lines raise on the .encode('cp1251') step
because their codepoints are outside CP1251's range, so they pass
through unchanged.

Backs up to *.bak on first write.

Usage:
    python fix_22_tree_encoding.py --check
    python fix_22_tree_encoding.py
"""
from __future__ import annotations

import sys
from pathlib import Path

PATH = Path("docs/22_expanded_repository_tree.md")


def repair_line(line: str) -> tuple[str, bool]:
    """Return (repaired_line, changed). Idempotent."""
    try:
        repaired = line.encode("cp1251").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return line, False
    return repaired, repaired != line


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    if not PATH.exists():
        print(f"ERROR: not found: {PATH}", file=sys.stderr)
        return 1

    original = PATH.read_text(encoding="utf-8")
    out_lines: list[str] = []
    changed = 0

    for line in original.split("\n"):
        repaired, was_changed = repair_line(line)
        if was_changed:
            changed += 1
        out_lines.append(repaired)

    fixed = "\n".join(out_lines)

    # Sanity: after repair, no common mojibake patterns should survive
    survivors = [
        p for p in ("вњ", "рџ", "в”", "В§", "вЂ", "в†") if p in fixed
    ]
    if survivors:
        print(
            f"WARNING: {len(survivors)} mojibake pattern(s) survived: {survivors!r}",
            file=sys.stderr,
        )
        # Do not exit early — some files legitimately contain these
        # substrings (unlikely in this doc, but possible after edits).

    if check_only:
        print(f"{PATH}: {changed} line(s) would change")
        return 0

    if changed == 0:
        print(f"{PATH}: already clean (no changes)")
        return 0

    backup = PATH.with_suffix(PATH.suffix + ".bak")
    if not backup.exists():
        backup.write_bytes(PATH.read_bytes())
        print(f"Backup: {backup}")

    PATH.write_bytes(fixed.encode("utf-8"))
    print(f"Wrote:  {PATH} ({changed} line(s) repaired)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))