"""Code chunking and GitHub diff line extraction."""
import re
from dataclasses import dataclass

from backend.preprocessing.parser import Symbol


@dataclass
class Chunk:
    start_line: int
    end_line: int
    label: str
    text: str


def chunk_code(text: str, symbols: list[Symbol], max_lines: int = 120) -> list[Chunk]:
    """Split source into chunks along top-level function/class boundaries.
    Gaps between symbols become 'module' chunks; anything over max_lines is split."""
    lines = text.splitlines()
    total = len(lines)
    if total == 0:
        return []
    # top-level = symbols not contained in an earlier symbol
    top: list[Symbol] = []
    for s in sorted(symbols, key=lambda s: (s.start_line, -s.end_line)):
        if not top or s.start_line > top[-1].end_line:
            top.append(s)
    spans: list[tuple[int, int, str]] = []
    cur = 1
    for s in top:
        if s.start_line > cur:
            spans.append((cur, s.start_line - 1, "module"))
        spans.append((s.start_line, min(s.end_line, total), f"{s.kind} {s.name}"))
        cur = s.end_line + 1
    if cur <= total:
        spans.append((cur, total, "module"))
    chunks: list[Chunk] = []
    for a, b, label in spans:
        body = lines[a - 1:b]
        if not any(x.strip() for x in body):
            continue
        for off in range(0, b - a + 1, max_lines):
            s_, e_ = a + off, min(a + off + max_lines - 1, b)
            part = label if (b - a + 1) <= max_lines else f"{label} (part {off // max_lines + 1})"
            chunks.append(Chunk(s_, e_, part, "\n".join(lines[s_ - 1:e_])))
    return chunks


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def changed_lines_from_patch(patch: str | None) -> set[int]:
    """Line numbers (in the NEW file) of added lines in a unified diff / GitHub 'patch' field."""
    out: set[int] = set()
    if not patch:
        return out
    new_line = 0
    for raw in patch.splitlines():
        m = _HUNK.match(raw)
        if m:
            new_line = int(m.group(1))
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            out.add(new_line); new_line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            continue
        elif raw.startswith("\\"):
            continue
        else:
            new_line += 1
    return out


def diff_visible_lines(patch: str | None) -> set[int]:
    """All new-file line numbers visible in the diff (added + context); GitHub only accepts inline comments there."""
    out: set[int] = set()
    if not patch:
        return out
    new_line = 0
    for raw in patch.splitlines():
        m = _HUNK.match(raw)
        if m:
            new_line = int(m.group(1)); continue
        if raw.startswith("-") or raw.startswith("\\"):
            continue
        out.add(new_line); new_line += 1
    return out
