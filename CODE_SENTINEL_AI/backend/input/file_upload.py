"""Upload and paste validation: size, extension, content, filename sanitising, path safety."""
import re
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = {
    ".py": "python", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp",
    ".hpp": "cpp", ".java": "java", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
}


class UploadError(ValueError):
    """Raised for any rejected upload. The message is safe to show to the user."""


@dataclass
class ValidatedFile:
    name: str
    extension: str
    text: str
    size: int


def sanitize_filename(name: str) -> str:
    """Strip directories and unsafe characters. Never returns an empty name or '..'."""
    base = re.split(r"[\\/]", name or "")[-1].strip()
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    if not base or set(base) <= {"."}:
        raise UploadError("Invalid file name.")
    return base[:120]


def safe_join(base_dir: Path, name: str) -> Path:
    """Join a user-influenced name onto base_dir, refusing anything that escapes it."""
    base = base_dir.resolve()
    target = (base / sanitize_filename(name)).resolve()
    if base != target.parent:
        raise UploadError("Path traversal detected.")
    return target


def _decode(data: bytes) -> str:
    if b"\x00" in data:
        raise UploadError("File looks binary (contains NUL bytes); only text source files are accepted.")
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        raise UploadError("File is not valid UTF-8 text.")
    printable = sum(ch.isprintable() or ch in "\n\r\t\f" for ch in text)
    if text and printable / len(text) < 0.95:
        raise UploadError("File contains too many non-printable characters to be source code.")
    return text


def validate_upload(filename: str, data: bytes, max_bytes: int) -> ValidatedFile:
    name = sanitize_filename(filename)
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    if not data or not data.strip():
        raise UploadError("File is empty.")
    if len(data) > max_bytes:
        raise UploadError(f"File is too large ({len(data)} bytes). Limit is {max_bytes} bytes.")
    return ValidatedFile(name=name, extension=ext, text=_decode(data), size=len(data))


def validate_paste(code: str, filename: str | None, max_bytes: int) -> ValidatedFile:
    """Pasted code; the filename (with a supported extension) is optional but gives the language."""
    if not isinstance(code, str) or not code.strip():
        raise UploadError("No code provided.")
    data = code.encode("utf-8")
    return validate_upload(filename or "pasted_code.py", data, max_bytes)
