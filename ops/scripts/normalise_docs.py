#!/usr/bin/env python3
"""normalise_docs.py — repair corrupted ADR markdown.

Handles:
  - Leaked leading language label ('markdown' at line 1)
  - Unclosed code fences (close at the first prose/section line)
  - Bare H2 section headers (Context, Decision, ...)
  - Bare H3 subsection headers (D1 —, A —, Positive, ...)
  - Bare language labels (python, sql at column 0)
  - Tab-separated tables (convert to pipe tables)
  - 4-space-indented bullets (restore "- " prefix, "  " continuation)
  - Heading spacing (blank lines around ## / ###)

Usage:
  python ops/scripts/normalise_docs.py docs/adr/0043-manual-journal-entries.md

Writes <stem>.repaired.md. Original untouched. Review the diff before
accepting.
"""

from __future__ import annotations
import re
import sys
from pathlib import Path


KNOWN_H2 = {
    'Context', 'Decision', 'Consequences', 'Alternatives rejected',
    'Migration numbering', 'Implementation snapshot',
    'Revisit criteria', 'References',
}

KNOWN_H3 = {
    'The stub this ADR fills in',
    'What this ADR does not decide',
    'Positive', 'Negative', 'Neutral',
    'The service, in outline',
    'The exit-criterion test, in outline',
    'Startup validation, in outline',
}

HEADER_H3_RE = re.compile(r'^(D\d+|[A-H])\s+[—–-]\s+\S')

LANG_LABELS = {
    'python', 'sql', 'text', 'csv', 'powershell', 'bash', 'sh',
    'markdown', 'md', 'plain', 'json', 'yaml', 'html', 'xml',
}

PROSE_STARTERS = {
    'The', 'A', 'An', 'This', 'That', 'These', 'Those', 'It', 'Its',
    'They', 'Their', 'We', 'Our', 'You', 'Your', 'I',
    'Every', 'Each', 'All', 'Some', 'No', 'None', 'Both',
    'If', 'When', 'Where', 'Why', 'What', 'How', 'Which',
    'Not', 'Also', 'And', 'Or', 'But', 'So',
    'Verified', 'Considered', 'Rejected', 'Created', 'Stored',
    'Hitting', 'Provides', 'Splits', 'Introduces', 'Adds', 'An',
}

ENGLISH_WORDS = {
    'is', 'the', 'a', 'an', 'of', 'and', 'or', 'in', 'to',
    'that', 'this', 'it', 'for', 'with', 'by', 'on', 'at',
    'as', 'was', 'are', 'be', 'has', 'have', 'not', 'but',
    'from', 'into', 'which', 'can', 'will', 'should', 'must',
    'this', 'these', 'those', 'when', 'where', 'why', 'how',
}


def is_fence(line):
    return line.lstrip().startswith('```')


def is_prose_line(stripped):
    """Does this line look like prose that would end a code block?"""
    if not stripped:
        return False
    if stripped[0] in '#|>-*+`\t':
        return False
    if not stripped[0].isupper():
        return False
    first_word = stripped.split()[0].rstrip('.,;:!?')
    if first_word in PROSE_STARTERS:
        return True
    if len(stripped) < 40:
        return False
    # All-caps prefixes are usually code keywords, not prose
    if re.match(r'^[A-Z_]{2,}[=\s(]', stripped):
        return False
    return bool(re.search(r'[.:;!?]\s', stripped[:120])) or stripped[-1] in '.:;!?'


def is_prose_not_code(stripped):
    """Even lowercase-start lines can be prose if enough English words."""
    words = [re.sub(r'[^\w]', '', w) for w in stripped.lower().split()]
    words = [w for w in words if w]
    if len(words) < 4:
        return False
    english = sum(1 for w in words if w in ENGLISH_WORDS)
    return (english / len(words)) > 0.15


def repair(lines):
    fixes = []

    # 1. Strip leaked leading language label
    for i in range(min(5, len(lines))):
        s = lines[i].strip().lower()
        if s in LANG_LABELS:
            del lines[i]
            fixes.append(f"removed leaked leading label '{s}'")
            break
        if lines[i].strip() and not lines[i].startswith('#'):
            break

    # 2. Main walk
    result = []
    in_code = False
    fence_open = -1
    prev_blank = True

    for line in lines:
        # Fence toggle
        if is_fence(line):
            in_code = not in_code
            if in_code:
                fence_open = len(result) + 1
            result.append(line)
            prev_blank = False
            continue

        # Inside code — check for close
        if in_code:
            stripped = line.strip()
            close_now = False
            if stripped and stripped[0].isupper():
                if stripped in KNOWN_H2 or stripped in KNOWN_H3:
                    close_now = True
                elif HEADER_H3_RE.match(stripped):
                    close_now = True
                elif is_prose_line(stripped):
                    close_now = True
            elif stripped and prev_blank and stripped[0] not in '#-*+|> \t':
                if is_prose_not_code(stripped):
                    close_now = True

            if close_now:
                result.append('```')
                in_code = False
                fixes.append(f"closed fence (opened line {fence_open})")
                # fall through to process this line as markdown
            else:
                result.append(line)
                prev_blank = not stripped
                continue

        # Markdown context
        stripped = line.strip()

        if stripped in KNOWN_H2 and not stripped.startswith('#'):
            result.append(f"## {stripped}")
            fixes.append(f"→ ##  {stripped}")
            prev_blank = False
            continue

        if stripped in KNOWN_H3 and not stripped.startswith('#'):
            result.append(f"### {stripped}")
            fixes.append(f"→ ### {stripped}")
            prev_blank = False
            continue

        if HEADER_H3_RE.match(stripped) and not stripped.startswith('#'):
            result.append(f"### {stripped}")
            fixes.append(f"→ ### {stripped[:60]}")
            prev_blank = False
            continue

        if line == stripped and stripped in LANG_LABELS:
            result.append(f"```{stripped}")
            in_code = True
            fence_open = len(result)
            fixes.append(f"opened fence: {stripped}")
            prev_blank = False
            continue

        # 4-space-indented bullet (or continuation)
        m = re.match(r'^    (\S.*)$', line)
        if m:
            content = m.group(1)
            prev_result = result[-1] if result else ''
            prev_is_bullet = (
                prev_result.startswith('- ') or
                prev_result.startswith('  ')
            )
            if prev_is_bullet and not prev_blank:
                result.append(f"  {content}")
            else:
                result.append(f"- {content}")
                fixes.append(f"→ bullet: {content[:60]}")
            prev_blank = False
            continue

        result.append(line)
        prev_blank = not stripped

    if in_code:
        result.append('```')
        fixes.append("closed fence at EOF")

    # 3. Tab tables
    result, tf = convert_tab_tables(result)
    fixes.extend(tf)

    # 4. Heading spacing
    result = add_heading_spacing(result)

    # 5. Blank run collapse
    result = collapse_blanks(result)

    return result, fixes


def convert_tab_tables(lines):
    result, fixes = [], []
    in_code = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if is_fence(line):
            in_code = not in_code
            result.append(line)
            i += 1
            continue
        if not in_code and '\t' in line:
            j = i
            block = []
            while (j < len(lines) and not is_fence(lines[j])
                   and lines[j].strip() and '\t' in lines[j]):
                block.append(lines[j])
                j += 1
            if len(block) >= 2:
                counts = [b.count('\t') for b in block]
                if len(set(counts)) == 1:
                    cols = counts[0] + 1
                    header = [c.strip() for c in block[0].split('\t')]
                    result.append('| ' + ' | '.join(header) + ' |')
                    result.append('|' + '|'.join(['---'] * cols) + '|')
                    for row in block[1:]:
                        cells = [c.strip() for c in row.split('\t')]
                        result.append('| ' + ' | '.join(cells) + ' |')
                    fixes.append(f"tab → pipe: {cols} cols, {len(block)} rows")
                    i = j
                    continue
        result.append(line)
        i += 1
    return result, fixes


def add_heading_spacing(lines):
    result = []
    for i, line in enumerate(lines):
        if line.startswith('## ') or line.startswith('### '):
            if result and result[-1].strip():
                result.append('')
            result.append(line)
            if i + 1 < len(lines) and lines[i + 1].strip():
                result.append('')
        else:
            result.append(line)
    return result


def collapse_blanks(lines):
    result, prev_blank = [], False
    for line in lines:
        blank = not line.strip()
        if blank and prev_blank:
            continue
        result.append(line)
        prev_blank = blank
    return result


def main(argv):
    if len(argv) < 2:
        print("usage: normalise_docs.py FILE.md", file=sys.stderr)
        return 2

    path = Path(argv[1])
    if not path.is_file():
        print(f"error: {path} not found", file=sys.stderr)
        return 2

    text = path.read_text(encoding="utf-8")
    repaired, fixes = repair(text.splitlines())

    for f in fixes:
        print(f"  {f}")
    print(f"\nApplied {len(fixes)} fixes.")

    out = path.with_suffix(".repaired.md")
    out.write_text("\n".join(repaired) + "\n", encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))