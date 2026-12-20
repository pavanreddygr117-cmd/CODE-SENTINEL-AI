import base64
import hashlib
import hmac
import json

import httpx
import pytest

from backend.config import load_settings
from backend.database import models
from backend.database.db import init_db
from backend.input import github_webhook as gw

SECRET = "s3cret"


def sig(body: bytes, secret=SECRET):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_signature_verification():
    body = b'{"a":1}'
    assert gw.verify_signature(SECRET, body, sig(body))
    assert not gw.verify_signature(SECRET, body, sig(body, "other"))
    assert not gw.verify_signature(SECRET, b'{"a":2}', sig(body))
    assert not gw.verify_signature("", body, sig(body, ""))        # empty secret never verifies
    assert not gw.verify_signature(SECRET, body, None)
    assert not gw.verify_signature(SECRET, body, "sha1=abc")


def payload(action="opened", sha="a" * 40, repo="o/r", draft=False):
    return {"action": action, "repository": {"full_name": repo},
            "pull_request": {"number": 7, "draft": draft, "head": {"sha": sha}}}


def test_event_parsing():
    e = gw.parse_pull_request_event(payload())
    assert (e.repo, e.number, e.head_sha) == ("o/r", 7, "a" * 40)
    assert gw.parse_pull_request_event(payload(action="closed")) is None
    assert gw.parse_pull_request_event({"zen": "x"}) is None
    assert gw.parse_pull_request_event(payload(draft=True)) is None
    for bad in (payload(repo="../../etc"), payload(sha="zzz; rm -rf"), {"action": "opened", "pull_request": {}}):
        with pytest.raises(ValueError):
            gw.parse_pull_request_event(bad)


PATCH = "@@ -1,3 +1,5 @@\n import subprocess\n \n def run(cmd):\n+    subprocess.call(cmd, shell=True)\n+    return 1\n"
SRC = "import subprocess\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)\n    return 1\n"


def fake_github(posted: list):
    def handler(req: httpx.Request):
        assert req.headers["authorization"] == "Bearer tok"
        p = req.url.path
        if p.endswith("/pulls/7/files"):
            return httpx.Response(200, json=[
                {"filename": "src/app.py", "status": "modified", "patch": PATCH},
                {"filename": "README.md", "status": "modified", "patch": "@@ -1 +1 @@\n+x"},
                {"filename": "old.py", "status": "removed", "patch": "@@ -1 +0,0 @@\n-x"}])
        if p.endswith("/contents/src/app.py"):
            return httpx.Response(200, json={"encoding": "base64", "size": len(SRC), "content": base64.b64encode(SRC.encode()).decode()})
        if p.endswith("/pulls/7/reviews"):
            posted.append(json.loads(req.content))
            return httpx.Response(200, json={"id": 1})
        return httpx.Response(404)
    return gw.GitHubClient("tok", transport=httpx.MockTransport(handler))


def test_review_pull_request_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'g.db').as_posix()}")
    s = load_settings(); init_db(s.database_path)
    posted = []
    event = gw.parse_pull_request_event(payload())
    out = gw.review_pull_request(s, event, fake_github(posted), llm_client=None)
    assert out["reviewed"] == ["src/app.py"] and set(out["skipped"]) == {"README.md", "old.py"}
    assert len(posted) == 1 and posted[0]["commit_id"] == "a" * 40 and posted[0]["event"] == "COMMENT"
    assert posted[0]["comments"] and posted[0]["comments"][0]["path"] == "src/app.py"
    assert posted[0]["comments"][0]["line"] in (4, 5)
    stored = models.list_reviews(s.database_path)
    assert stored[0]["repository"] == "o/r" and stored[0]["pr_number"] == 7


def test_github_errors_do_not_leak_token():
    c = gw.GitHubClient("tok", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(gw.GitHubError) as e:
        c.get_repo("o/r")
    assert "tok" not in str(e.value)
    with pytest.raises(gw.GitHubError):
        gw.GitHubClient("")
