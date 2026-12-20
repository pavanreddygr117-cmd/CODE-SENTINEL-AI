"""Source parsing: Python `ast` for Python; Tree-sitter for JS/Java/C/C++ with a regex fallback.
Produces symbols (functions/classes), imports and syntax errors."""
import ast
import re
from dataclasses import dataclass, field


@dataclass
class Symbol:
    kind: str       # "function" | "class" | "method"
    name: str
    start_line: int
    end_line: int


@dataclass
class SyntaxIssue:
    line: int
    message: str


@dataclass
class ParseResult:
    language: str
    parser: str                      # "ast" | "tree-sitter" | "regex"
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    syntax_errors: list[SyntaxIssue] = field(default_factory=list)


# ---------- Python ----------
def _parse_python(text: str) -> ParseResult:
    res = ParseResult("python", "ast")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        res.syntax_errors.append(SyntaxIssue(e.lineno or 1, e.msg))
        return res
    except (ValueError, RecursionError) as e:  # null bytes, absurd nesting
        res.syntax_errors.append(SyntaxIssue(1, str(e)))
        return res

    def visit(node, in_class=False):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                res.symbols.append(Symbol("method" if in_class else "function", child.name,
                                          child.lineno, child.end_lineno or child.lineno))
                visit(child, False)
            elif isinstance(child, ast.ClassDef):
                res.symbols.append(Symbol("class", child.name, child.lineno, child.end_lineno or child.lineno))
                visit(child, True)
            else:
                visit(child, in_class)

    visit(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            res.imports += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            res.imports.append(("." * n.level) + (n.module or ""))
    res.symbols.sort(key=lambda s: s.start_line)
    return res


# ---------- Tree-sitter ----------
_TS_MODULES = {"javascript": "tree_sitter_javascript", "java": "tree_sitter_java",
               "c": "tree_sitter_c", "cpp": "tree_sitter_cpp"}
_TS_FUNC = {"function_declaration", "method_definition", "function_definition", "method_declaration",
            "constructor_declaration", "generator_function_declaration"}
_TS_CLASS = {"class_declaration", "class_specifier", "struct_specifier", "interface_declaration"}
_TS_IMPORT = {"import_statement", "import_declaration", "preproc_include"}
_ts_cache: dict = {}


def _ts_parser(language: str):
    if language in _ts_cache:
        return _ts_cache[language]
    parser = None
    try:
        import importlib
        from tree_sitter import Language, Parser
        mod = importlib.import_module(_TS_MODULES[language])
        parser = Parser(Language(mod.language()))
    except Exception:  # package missing or incompatible: fall back to regex
        parser = None
    _ts_cache[language] = parser
    return parser


def _ts_name(node, src: bytes) -> str:
    n = node.child_by_field_name("name")
    if n is None:  # C/C++: name lives inside the declarator
        d = node.child_by_field_name("declarator")
        while d is not None and d.child_by_field_name("declarator") is not None:
            d = d.child_by_field_name("declarator")
        n = d.child_by_field_name("declarator") if d is not None and d.type != "identifier" else d
        if n is None:
            n = d
    return src[n.start_byte:n.end_byte].decode("utf-8", "replace") if n is not None else "<anonymous>"


def _parse_tree_sitter(language: str, text: str) -> ParseResult | None:
    parser = _ts_parser(language)
    if parser is None:
        return None
    src = text.encode("utf-8")
    tree = parser.parse(src)
    res = ParseResult(language, "tree-sitter")

    def walk(node):
        if node.type in _TS_FUNC:
            res.symbols.append(Symbol("function", _ts_name(node, src), node.start_point[0] + 1, node.end_point[0] + 1))
        elif node.type in _TS_CLASS:
            res.symbols.append(Symbol("class", _ts_name(node, src), node.start_point[0] + 1, node.end_point[0] + 1))
        elif node.type == "variable_declarator" and language == "javascript":
            v = node.child_by_field_name("value")
            if v is not None and v.type in ("arrow_function", "function_expression", "function"):
                res.symbols.append(Symbol("function", _ts_name(node, src), node.start_point[0] + 1, node.end_point[0] + 1))
        elif node.type in _TS_IMPORT:
            res.imports.append(src[node.start_byte:node.end_byte].decode("utf-8", "replace").strip().splitlines()[0])
        if node.type == "ERROR" and len(res.syntax_errors) < 20:
            res.syntax_errors.append(SyntaxIssue(node.start_point[0] + 1, "Syntax error near this line"))
        elif node.is_missing and len(res.syntax_errors) < 20:
            res.syntax_errors.append(SyntaxIssue(node.start_point[0] + 1, f"Missing '{node.type}'"))
        for ch in node.children:
            walk(ch)

    walk(tree.root_node)
    if tree.root_node.has_error and not res.syntax_errors:
        res.syntax_errors.append(SyntaxIssue(1, "Syntax error"))
    res.symbols.sort(key=lambda s: s.start_line)
    return res


# ---------- Regex fallback ----------
_RX_CLASS = re.compile(r"^\s*(?:export\s+)?(?:public\s+|private\s+|abstract\s+|final\s+)*(?:class|interface|struct)\s+(\w+)")
_RX_FUNC = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*(\w+)\s*\(|"
    r"^\s*(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>|"
    r"^\s*(?:(?:public|private|protected|static|final|inline|virtual|extern)\s+)*"
    r"[\w:<>,\[\]\*&]+\s+\**(\w+)\s*\([^;{}]*\)\s*(?:const\s*)?(?:throws\s+[\w, ]+)?\s*\{?\s*$")
_RX_IMPORT = re.compile(r"^\s*(?:import\s+.+|#include\s*[<\"].+[>\"]|(?:const|let|var)\s+\w+\s*=\s*require\(.+\))")
_KEYWORDS = {"if", "for", "while", "switch", "return", "catch", "else", "sizeof"}


def _scan_brackets(text: str) -> list[SyntaxIssue]:
    """Detect unbalanced (), [], {} ignoring strings and comments. Heuristic, not a full parser."""
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int]] = []
    issues: list[SyntaxIssue] = []
    i, line, n = 0, 1, len(text)
    while i < n:
        ch = text[i]
        two = text[i:i + 2]
        if ch == "\n":
            line += 1
        elif two == "//":
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif two == "/*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            line += text.count("\n", i, end)
            i = end
            continue
        elif ch in "\"'`":
            q = ch
            i += 1
            while i < n and text[i] != q and not (text[i] == "\n" and q != "`"):
                i += 2 if text[i] == "\\" else 1
            if i < n and text[i] == "\n":
                continue
        elif ch in "([{":
            stack.append((ch, line))
        elif ch in pairs:
            if stack and stack[-1][0] == pairs[ch]:
                stack.pop()
            else:
                issues.append(SyntaxIssue(line, f"Unmatched '{ch}'"))
        i += 1
    for ch, ln in stack:
        issues.append(SyntaxIssue(ln, f"Unclosed '{ch}'"))
    return issues[:20]


def _parse_regex(language: str, text: str) -> ParseResult:
    res = ParseResult(language, "regex")
    lines = text.splitlines()
    for idx, line in enumerate(lines, 1):
        if _RX_IMPORT.match(line):
            res.imports.append(line.strip())
        m = _RX_CLASS.match(line)
        kind = "class" if m else None
        if not m:
            m = _RX_FUNC.match(line)
            kind = "function"
        if not m:
            continue
        name = next(g for g in m.groups() if g)
        if name in _KEYWORDS:
            continue
        depth, end, started = 0, idx, False
        for j in range(idx - 1, len(lines)):
            depth += lines[j].count("{") - lines[j].count("}")
            started = started or "{" in lines[j]
            if started and depth <= 0:
                end = j + 1
                break
            end = j + 1
        res.symbols.append(Symbol(kind, name, idx, end))
    res.syntax_errors = _scan_brackets(text)
    return res


def parse_source(language: str, text: str) -> ParseResult:
    if language == "python":
        return _parse_python(text)
    if language in _TS_MODULES:
        r = _parse_tree_sitter(language, text)
        if r is not None:
            return r
    return _parse_regex(language, text)
