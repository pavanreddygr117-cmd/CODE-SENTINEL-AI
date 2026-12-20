import pytest

from backend.input.file_upload import (UploadError, safe_join, sanitize_filename,
                                       validate_paste, validate_upload)
from backend.preprocessing.chunker import changed_lines_from_patch, chunk_code, diff_visible_lines
from backend.preprocessing.language_detector import detect_language
from backend.preprocessing.parser import _parse_regex, parse_source

MAX = 1024 * 1024


def test_valid_upload():
    v = validate_upload("a.py", b"print(1)\n", MAX)
    assert v.name == "a.py" and v.extension == ".py"


@pytest.mark.parametrize("name,data", [
    ("evil.exe", b"MZ"), ("a.py", b""), ("a.py", b"   \n"), ("a.py", b"\x00\x01binary"),
    ("noext", b"x=1"), ("a.py", b"\xff\xfe\xfa\xfb\x80"),
])
def test_invalid_uploads_rejected(name, data):
    with pytest.raises(UploadError):
        validate_upload(name, data, MAX)


def test_too_large():
    with pytest.raises(UploadError):
        validate_upload("a.py", b"x" * 100, 50)


def test_sanitize_and_traversal(tmp_path):
    assert sanitize_filename("../../etc/passwd.py") == "passwd.py"
    assert sanitize_filename("C:\\x\\y\\z.js") == "z.js"
    with pytest.raises(UploadError):
        sanitize_filename("..")
    assert safe_join(tmp_path, "../../x.py").parent == tmp_path.resolve()


def test_paste_defaults_and_empty():
    assert validate_paste("x=1", None, MAX).name == "pasted_code.py"
    assert validate_paste("x=1", "t.js", MAX).extension == ".js"
    with pytest.raises(UploadError):
        validate_paste("  ", None, MAX)


def test_language_detection():
    assert detect_language("a.cpp", "") == "cpp"
    assert detect_language("x.txt", "def f():\n  pass\nimport os") == "python"
    assert detect_language("x.txt", "System.out.println(1); public class A{}") == "java"
    assert detect_language("x.txt", "hello") == "unknown"


PY = "import os\nfrom a import b\n\ndef f(x):\n    return x\n\nclass A:\n    def m(self):\n        pass\n"


def test_python_parse():
    r = parse_source("python", PY)
    names = {(s.kind, s.name) for s in r.symbols}
    assert {("function", "f"), ("class", "A"), ("method", "m")} <= names
    assert r.imports == ["os", "a"] and not r.syntax_errors


def test_python_syntax_error():
    r = parse_source("python", "def f(:\n  pass\n")
    assert r.syntax_errors and r.syntax_errors[0].line == 1


JS = "import x from 'y';\nfunction a(p) {\n  return p;\n}\nconst b = (q) => q + 1;\nclass K { m() {} }\n"


def test_javascript_tree_sitter():
    r = parse_source("javascript", JS)
    assert r.parser == "tree-sitter"
    assert {s.name for s in r.symbols} >= {"a", "b", "K"} and not r.syntax_errors


@pytest.mark.parametrize("lang,code", [
    ("java", "class A { void m() { int x = ; } }"),
    ("c", "int main( { return 0; }"),
    ("cpp", "int main() { return 0;"),
    ("javascript", "function a( {"),
])
def test_syntax_errors_other_languages(lang, code):
    assert parse_source(lang, code).syntax_errors


def test_c_and_java_symbols():
    c = parse_source("c", "#include <stdio.h>\nint add(int a, int b) {\n  return a+b;\n}\n")
    assert [s.name for s in c.symbols] == ["add"] and c.imports
    j = parse_source("java", "public class Main {\n  public static void main(String[] a) {}\n}\n")
    assert {s.name for s in j.symbols} == {"Main", "main"}


def test_regex_fallback_works_without_tree_sitter():
    r = _parse_regex("javascript", JS)
    assert r.parser == "regex" and {"a", "b", "K"} <= {s.name for s in r.symbols}
    assert _parse_regex("c", "int main() {\n if (x) {\n}\n").syntax_errors


def test_chunking_covers_code():
    r = parse_source("python", PY)
    chunks = chunk_code(PY, r.symbols, max_lines=50)
    assert chunks[0].start_line == 1
    assert any("function f" in c.label for c in chunks)
    big = "\n".join(f"x{i}=1" for i in range(300))
    parts = chunk_code(big, [], max_lines=100)
    assert len(parts) == 3 and parts[-1].end_line == 300


PATCH = "@@ -1,3 +1,4 @@\n a\n-b\n+B\n+C\n c\n@@ -10,2 +11,3 @@\n x\n+y\n z"


def test_diff_lines():
    assert changed_lines_from_patch(PATCH) == {2, 3, 12}
    assert diff_visible_lines(PATCH) == {1, 2, 3, 4, 11, 12, 13}
    assert changed_lines_from_patch(None) == set()
