r"""Read-only inspector for an existing project. Changes nothing.
Usage:  python tools/inspect_project.py "C:\path\to\old_project"
Prints structure, Python imports/routes per file, requirements, and SQLite schema + row counts.
Secrets in .env files are never printed."""
import ast
import sqlite3
import sys
from pathlib import Path

SKIP = {".pytest_cache", ".git", "venv", ".venv", "__pycache__", "node_modules", ".idea", ".vscode"}


def walk(root: Path):
    for p in sorted(root.rglob("*")):
        if any(part in SKIP for part in p.relative_to(root).parts):
            continue
        if p.is_file():
            yield p


def describe_py(p: Path) -> str:
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError as e:
        return f"    SYNTAX ERROR line {e.lineno}: {e.msg}"
    imports, defs, routes = set(), [], []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            imports.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            imports.add(n.module.split(".")[0])
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs.append(n.name)
            for d in getattr(n, "decorator_list", []):
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args \
                        and isinstance(d.args[0], ast.Constant):
                    routes.append(f"{d.func.attr} {d.args[0].value}")
    lines = [f"    imports: {', '.join(sorted(imports)) or '-'}",
             f"    defs: {', '.join(defs[:25]) or '-'}"]
    if routes:
        lines.append(f"    routes: {', '.join(routes)}")
    return "\n".join(lines)


def describe_db(p: Path) -> str:
    out = []
    try:
        c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        for name, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"):
            n = c.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            out.append(f"    table {name}: {n} rows\n      {sql}")
        c.close()
    except sqlite3.Error as e:
        out.append(f"    cannot read: {e}")
    return "\n".join(out)


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    print(f"PROJECT: {root}\n")
    for p in walk(root):
        rel = p.relative_to(root)
        print(f"{rel}  ({p.stat().st_size} bytes)")
        if p.suffix == ".py":
            print(describe_py(p))
        elif p.suffix in {".db", ".sqlite", ".sqlite3"}:
            print(describe_db(p))
        elif p.name == "requirements.txt":
            print("    " + p.read_text(errors="replace").replace("\n", "\n    "))
        elif p.name.startswith(".env"):
            print("    (contents hidden; keys: " + ", ".join(
                l.split("=")[0] for l in p.read_text(errors="replace").splitlines()
                if "=" in l and not l.startswith("#")) + ")")


if __name__ == "__main__":
    main()
