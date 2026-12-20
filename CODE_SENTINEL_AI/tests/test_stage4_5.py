import json

import httpx
import pytest

from backend.ai_engine import bug_explainer
from backend.ai_engine.llm_client import (AnthropicClient, LLMError, LLMNotConfigured,
                                          OpenAICompatibleClient, create_client)
from backend.ai_engine.prompts import KINDS, build_user_prompt
from backend.context_builder import build_context
from backend.preprocessing.chunker import chunk_code
from backend.preprocessing.parser import parse_source
from backend.schemas import Finding

CODE = "import os\n\ndef a(x):\n    return x / 0\n\ndef b(y):\n    return os.system(y)\n"


def make_ctx(**kw):
    parsed = parse_source("python", CODE)
    chunks = chunk_code(CODE, parsed.symbols)
    return build_context("t.py", "python", CODE, parsed, chunks, kw.pop("static", []), **kw)


def test_context_contains_numbered_code_and_findings():
    st = [Finding("HIGH", "div by zero", "t.py", 4, source="pylint", rule_id="E1")] * 2
    ctx = make_ctx(static=st)
    r = ctx.render()
    assert "    4|     return x / 0" in r and "line 4: [pylint:E1] div by zero" in r
    assert r.count("div by zero") == 1          # duplicates collapsed
    assert ctx.total_lines == 7 and "os" in ctx.imports


def test_context_respects_limit_and_prioritises_flagged_chunks():
    big = "\n".join(f"def f{i}():\n    return {i}\n" for i in range(400))
    parsed = parse_source("python", big)
    chunks = chunk_code(big, parsed.symbols, 5)
    st = [Finding("HIGH", "x", "t.py", 790, source="pylint")]
    ctx = build_context("t.py", "python", big, parsed, chunks, st, max_chars=6000)
    assert ctx.omitted_chunks > 0 and len(ctx.render()) < 9000
    assert any(c.start_line <= 790 <= c.end_line for c in ctx.chunks)


def test_prompts_cover_all_kinds_and_reject_unknown():
    assert set(KINDS) == {"bug", "security", "performance", "quality", "explain", "fix"}
    assert "<code_under_review>" in build_user_prompt("bug", "ctx")
    with pytest.raises(ValueError):
        build_user_prompt("nope", "x")


class Fake:
    def __init__(self, replies): self.replies, self.calls = list(replies), 0
    def complete(self, system, user):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception): raise r
        return r


GOOD = json.dumps([{"severity": "high", "line": 4, "issue": "Division by zero", "explanation": "x/0 crashes",
                    "suggested_fix": "return x", "confidence": 0.95}])


def test_ai_happy_path_and_json_fences():
    f, e = bug_explainer.run_ai_analysis(Fake(["```json\n" + GOOD + "\n```"]), make_ctx(), kinds=("bug",))
    assert not e and f[0].severity == "HIGH" and f[0].line == 4 and f[0].source == "ai:bug" and f[0].file == "t.py"


def test_invented_line_numbers_and_bad_items_dropped():
    bad = json.dumps([{"severity": "LOW", "line": 999, "issue": "ghost"}, {"severity": "WOW", "issue": "x"},
                      {"severity": "LOW", "issue": ""}, "junk", {"severity": "INFO", "issue": "ok", "confidence": 7}])
    f, e = bug_explainer.run_ai_analysis(Fake([bad]), make_ctx(), kinds=("bug",))
    assert [x.issue for x in f] == ["ghost", "ok"]
    assert f[0].line is None and f[1].confidence is None and "malformed" in e[0]


@pytest.mark.parametrize("reply", ["I think the code is fine", "{bad json", "42"])
def test_invalid_json_is_reported_not_raised(reply):
    f, e = bug_explainer.run_ai_analysis(Fake([reply]), make_ctx(), kinds=("bug",))
    assert f == [] and "invalid JSON" in e[0]


def test_api_failure_does_not_crash_and_continues():
    f, e = bug_explainer.run_ai_analysis(Fake([LLMError("down"), GOOD]), make_ctx(), kinds=("bug", "security"))
    assert len(f) == 1 and "bug analysis failed" in e[0]


def test_rejected_key_stops_early():
    fake = Fake([LLMError("LLM request rejected (HTTP 401)")])
    f, e = bug_explainer.run_ai_analysis(fake, make_ctx(), kinds=("bug", "security", "quality"))
    assert fake.calls == 1 and len(e) == 1


def test_object_wrapper_accepted():
    assert bug_explainer.extract_json_array('{"findings": []}') == []


# ---- HTTP client behaviour with mock transports ----
def anthropic(handler, **kw):
    sleeps = []
    c = AnthropicClient("sk-test", "m", transport=httpx.MockTransport(handler), sleep=sleeps.append, **kw)
    return c, sleeps


def test_anthropic_success_and_request_shape():
    seen = {}
    def h(req):
        seen["h"], seen["b"] = req.headers, json.loads(req.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "[]"}]})
    c, _ = anthropic(h)
    assert c.complete("sys", "usr") == "[]"
    assert seen["h"]["x-api-key"] == "sk-test" and seen["b"]["system"] == "sys" and seen["b"]["model"] == "m"


def test_rate_limit_retried_with_retry_after():
    n = {"i": 0}
    def h(req):
        n["i"] += 1
        return httpx.Response(429, headers={"retry-after": "3"}) if n["i"] < 3 else httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}]})
    c, sleeps = anthropic(h)
    assert c.complete("s", "u") == "ok" and sleeps == [3.0, 3.0]


def test_persistent_failure_raises_without_leaking_key():
    c, sleeps = anthropic(lambda req: httpx.Response(503), max_retries=2)
    with pytest.raises(LLMError) as ei:
        c.complete("s", "u")
    assert "sk-test" not in str(ei.value) and len(sleeps) == 2


def test_auth_error_not_retried():
    c, sleeps = anthropic(lambda req: httpx.Response(401))
    with pytest.raises(LLMError, match="rejected"):
        c.complete("s", "u")
    assert sleeps == []


def test_network_error_retried_then_raises():
    def h(req): raise httpx.ConnectError("boom")
    c, sleeps = anthropic(h, max_retries=1)
    with pytest.raises(LLMError, match="network"):
        c.complete("s", "u")
    assert len(sleeps) == 1


def test_malformed_success_body():
    c, _ = anthropic(lambda req: httpx.Response(200, json={"nope": 1}))
    with pytest.raises(LLMError, match="unexpected"):
        c.complete("s", "u")


def test_openai_compatible_client():
    def h(req):
        assert req.headers["authorization"] == "Bearer k" and str(req.url).endswith("/chat/completions")
        return httpx.Response(200, json={"choices": [{"message": {"content": "[]"}}]})
    c = OpenAICompatibleClient("k", "m", "http://llm.local/v1", transport=httpx.MockTransport(h))
    assert c.complete("s", "u") == "[]"


def test_factory_and_missing_config():
    class S: llm_provider, llm_api_key, llm_model, llm_base_url = "anthropic", "", "m", ""
    with pytest.raises(LLMNotConfigured):
        create_client(S)
    S.llm_provider = "weird"
    with pytest.raises(LLMNotConfigured):
        create_client(S)
    S.llm_provider, S.llm_api_key = "openai", "k"
    assert isinstance(create_client(S), OpenAICompatibleClient)
