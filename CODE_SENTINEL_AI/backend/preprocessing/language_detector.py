"""Language detection: file extension first, content heuristics as a fallback."""
import re
from pathlib import Path

from backend.input.file_upload import ALLOWED_EXTENSIONS

SUPPORTED_LANGUAGES = ("python", "javascript", "java", "c", "cpp")

_HEURISTICS = [
    ("python", re.compile(r"^\s*(def |class \w+.*:|import \w+|from \w+ import |#!.*python)", re.M)),
    ("java", re.compile(r"\b(public|private)\s+(static\s+)?(class|void|int|String)\b|System\.out\.print")),
    ("cpp", re.compile(r"#include\s*<(iostream|vector|string|map)>|\bstd::|\bnamespace\b|\bcout\b")),
    ("c", re.compile(r"#include\s*<(stdio|stdlib|string)\.h>|\bprintf\s*\(|\bint\s+main\s*\(")),
    ("javascript", re.compile(r"\b(const|let|var)\s+\w+\s*=|=>|console\.log|function\s+\w+\s*\(|require\(")),
]


def detect_language(filename: str, text: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in ALLOWED_EXTENSIONS:
        return ALLOWED_EXTENSIONS[ext]
    best, best_hits = "unknown", 0
    for lang, rx in _HEURISTICS:
        hits = len(rx.findall(text))
        if hits > best_hits:
            best, best_hits = lang, hits
    return best
