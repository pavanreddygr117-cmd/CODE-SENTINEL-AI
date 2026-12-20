"""Stage 4: builds the compact, line-numbered context sent to the LLM."""
from dataclasses import dataclass, field

from backend.preprocessing.chunker import Chunk
from backend.preprocessing.parser import ParseResult
from backend.schemas import SEVERITY_RANK, Finding


@dataclass
class ReviewContext:
    filename: str
    language: str
    total_lines: int
    imports: list[str]
    static_findings: list[Finding]
    chunks: list[Chunk]
    omitted_chunks: int = 0
    notes: list[str] = field(default_factory=list)

    def render(self) -> str:
        out = [f"FILE: {self.filename}", f"LANGUAGE: {self.language}", f"TOTAL_LINES: {self.total_lines}"]
        if self.imports:
            out.append("IMPORTS:\n" + "\n".join(f"  {i}" for i in self.imports[:40]))
        if self.static_findings:
            out.append("STATIC ANALYSIS FINDINGS (from tools; verify them, do not simply repeat them):")
            for f in self.static_findings[:40]:
                out.append(f"  line {f.line}: [{f.source}{':' + f.rule_id if f.rule_id else ''}] {f.issue}")
        out.append("CODE (each line prefixed with its real line number):")
        for c in self.chunks:
            out.append(f"--- {c.label} (lines {c.start_line}-{c.end_line}) ---")
            for n, line in enumerate(c.text.splitlines(), c.start_line):
                out.append(f"{n:>5}| {line}")
        if self.omitted_chunks:
            out.append(f"[{self.omitted_chunks} lower-priority chunk(s) omitted to fit the context limit]")
        return "\n".join(out)


def build_context(filename: str, language: str, text: str, parsed: ParseResult, chunks: list[Chunk],
                  static_findings: list[Finding], max_chars: int = 24000) -> ReviewContext:
    """Chunks that contain static findings or syntax errors come first; the rest fill remaining space."""
    flagged = {f.line for f in static_findings if f.line} | {e.line for e in parsed.syntax_errors}

    def priority(c: Chunk) -> tuple[int, int]:
        hits = sum(1 for ln in flagged if c.start_line <= ln <= c.end_line)
        return (0 if hits else 1, c.start_line)

    # dedupe identical static findings (same line + message)
    seen, unique = set(), []
    for f in sorted(static_findings, key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.line or 0)):
        key = (f.line, f.issue)
        if key not in seen:
            seen.add(key); unique.append(f)

    chosen: list[Chunk] = []
    budget = max_chars - 2000  # reserve room for header, imports and findings
    used = 0
    for c in sorted(chunks, key=priority):
        cost = len(c.text) + 10 * (c.end_line - c.start_line + 1)  # + line-number prefixes
        if used + cost > budget and chosen:
            continue
        chosen.append(c); used += cost
    chosen.sort(key=lambda c: c.start_line)
    ctx = ReviewContext(filename, language, len(text.splitlines()), parsed.imports, unique, chosen,
                        omitted_chunks=len(chunks) - len(chosen))
    if ctx.omitted_chunks:
        ctx.notes.append(f"{ctx.omitted_chunks} chunk(s) omitted to fit the model context limit")
    return ctx
