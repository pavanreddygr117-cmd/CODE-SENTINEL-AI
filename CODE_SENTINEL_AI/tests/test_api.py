import hashlib
import hmac
import importlib
import json

import pytest
from fastapi.testclient import TestClient

CODE = "import subprocess\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)\n    return 1 / 0\n"
AI = json.dumps([{"severity": "CRITICAL", "line": 4, "issue": "Command injection via shell=True",
                  "explanation": "Attacker text can run commands.", "suggested_fix": "subprocess.call(cmd.split())", "confidence": 0.9}])


class FakeLLM:
    def complete(self, system, user): return AI


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "whsec")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.001")      # ~1 KB for the size test
    monkeypatch.setenv("LLM_API_KEY", "")
    from backend import main
    importlib.reload(main)
    return main


@pytest.fixture
def client(env):
    env.get_llm = lambda: FakeLLM()
    return TestClient(env.app)


def test_upload_reviews_and_dashboard_numbers_come_from_db(client):
    assert client.get("/api/stats").json()["total_bugs"] == 0
    r = client.post("/api/upload", files={"file": ("bad.py", CODE.encode())}, data={"use_ai": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["findings"][0]["severity"] == "CRITICAL" and body["review_id"]
    s = client.get("/api/stats").json()
    assert s["files_reviewed"] == 1 and s["critical"] == 1 and s["total_bugs"] == len(body["findings"])
    assert s["unresolved"] == s["total_bugs"]


@pytest.mark.parametrize("name,data", [("evil.exe", b"MZ"), ("a.py", b""), ("a.py", b"\x00\x00"), ("a.py", b"x" * 5000)])
def test_invalid_uploads_return_400(client, name, data):
    r = client.post("/api/upload", files={"file": (name, data)})
    assert r.status_code == 400 and "detail" in r.json()


def test_paste_and_languages(client):
    r = client.post("/api/review/paste", json={"code": "function a( {", "filename": "x.js", "use_ai": False})
    assert r.status_code == 200 and r.json()["language"] == "javascript"
    assert any(f["source"] and "syntax" in f["source"] for f in r.json()["findings"])
    assert client.post("/api/review/paste", json={"code": "   "}).status_code == 400
    assert client.post("/api/review/paste", json={"code": "int main(){return 0;}", "filename": "m.c", "use_ai": False}).json()["language"] == "c"


def test_works_without_llm(env):
    env.get_llm = lambda: None
    c = TestClient(env.app)
    r = c.post("/api/review/paste", json={"code": CODE, "filename": "a.py"})
    assert r.status_code == 200 and any("not configured" in d for d in r.json()["diagnostics"])


def test_history_filter_mark_fixed_report_delete(client):
    rid = client.post("/api/review/paste", json={"code": CODE, "filename": "a.py"}).json()["review_id"]
    assert client.get("/api/reviews").json()[0]["id"] == rid
    crit = client.get("/api/findings", params={"severity": "critical"}).json()
    assert crit and all(f["severity"] == "CRITICAL" for f in crit)
    assert client.get("/api/findings", params={"q": "injection"}).json()
    assert client.get("/api/findings", params={"severity": "nope"}).status_code == 400
    fid = crit[0]["id"]
    assert client.post(f"/api/findings/{fid}/fixed", json={"fixed": True}).status_code == 200
    assert client.get("/api/stats").json()["fixed"] == 1
    assert client.post("/api/findings/99999/fixed", json={"fixed": True}).status_code == 404
    j = client.get(f"/api/reviews/{rid}/report?format=json")
    assert j.json()["summary"]["total_issues"] >= 1 and "attachment" in j.headers["content-disposition"]
    p = client.get(f"/api/reviews/{rid}/report?format=pdf")
    assert p.content.startswith(b"%PDF") and p.headers["content-type"] == "application/pdf"
    assert client.get("/api/report?format=pdf").content.startswith(b"%PDF")
    assert client.get(f"/api/reviews/{rid}/report?format=exe").status_code == 422
    assert client.delete(f"/api/reviews/{rid}").status_code == 200
    assert client.get(f"/api/reviews/{rid}").status_code == 404


def sign(body, secret="whsec"):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_webhook_security_and_queueing(env, monkeypatch):
    queued = []
    monkeypatch.setattr(env, "_process_pr", lambda event: queued.append(event))
    c = TestClient(env.app)
    pr = json.dumps({"action": "opened", "repository": {"full_name": "o/r"},
                     "pull_request": {"number": 3, "head": {"sha": "b" * 40}}}).encode()
    h = {"X-GitHub-Event": "pull_request", "Content-Type": "application/json"}
    assert c.post("/api/github/webhook", content=pr, headers=h).status_code == 401                     # no signature
    assert c.post("/api/github/webhook", content=pr, headers={**h, "X-Hub-Signature-256": sign(pr, "bad")}).status_code == 401
    ok = c.post("/api/github/webhook", content=pr, headers={**h, "X-Hub-Signature-256": sign(pr)})
    assert ok.status_code == 200 and queued and queued[0].number == 3
    ping = c.post("/api/github/webhook", content=b"{}", headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": sign(b"{}")})
    assert ping.json()["message"] == "pong"
    bad = b'{"action":"opened","pull_request":{}}'
    assert c.post("/api/github/webhook", content=bad, headers={**h, "X-Hub-Signature-256": sign(bad)}).status_code == 400
    c.post("/api/github/repos", json={"full_name": "x/y"})
    queued.clear()
    other = c.post("/api/github/webhook", content=pr, headers={**h, "X-Hub-Signature-256": sign(pr)})
    assert other.json()["ignored"] == "repository not connected" and not queued


def test_webhook_rejected_when_secret_missing(env, monkeypatch):
    object.__setattr__(env.settings, "github_webhook_secret", "")
    r = TestClient(env.app).post("/api/github/webhook", content=b"{}", headers={"X-Hub-Signature-256": sign(b"{}", "")})
    assert r.status_code == 503


def test_repo_management_validation(client):
    assert client.post("/api/github/repos", json={"full_name": "../../etc/passwd"}).status_code == 400
    assert client.post("/api/github/repos", json={"full_name": "octo/cat"}).json()["verified"] is False
    info = client.get("/api/github/repos").json()
    assert info["repos"][0]["full_name"] == "octo/cat" and info["webhook_secret_configured"] is True
    assert client.delete("/api/github/repos/octo/cat").status_code == 200
    assert client.delete("/api/github/repos/octo/cat").status_code == 404


def test_settings_never_expose_secrets(env, monkeypatch):
    object.__setattr__(env.settings, "github_token", "ghp_SUPERSECRET")
    object.__setattr__(env.settings, "llm_api_key", "sk-SUPERSECRET")
    text = TestClient(env.app).get("/api/settings").text
    assert "SUPERSECRET" not in text and "whsec" not in text
    assert {t["tool"] for t in json.loads(text)["tools"]} == {"pylint", "bandit", "semgrep", "eslint"}


def test_rate_limit_and_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'r.db').as_posix()}")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    from backend import main
    importlib.reload(main)
    c = TestClient(main.app)
    codes = [c.get("/api/stats").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    r = c.get("/health")
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def test_path_traversal_filename_is_sanitised(client):
    r = client.post("/api/upload", files={"file": ("../../etc/evil.py", b"x = 1\n")}, data={"use_ai": "false"})
    assert r.status_code == 200 and r.json()["file"] == "evil.py"
