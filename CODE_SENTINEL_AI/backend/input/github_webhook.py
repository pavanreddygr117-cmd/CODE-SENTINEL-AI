"""GitHub integration: webhook signature verification, PR event parsing, REST client, PR review flow.
The token is only ever sent in the Authorization header to api.github.com; it is never logged or returned."""
import base64
import hashlib
import hmac
import re
from dataclasses import dataclass

import httpx

from backend.input.file_upload import ALLOWED_EXTENSIONS
from backend.output.github_comments import build_review_payload
from backend.preprocessing.chunker import changed_lines_from_patch, diff_visible_lines

API = "https://api.github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
HANDLED_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}
MAX_FILES = 40
MAX_FILE_BYTES = 300_000


class GitHubError(RuntimeError):
    pass


def verify_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """Constant-time check of the X-Hub-Signature-256 header. An empty secret never verifies."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


@dataclass
class PullRequestEvent:
    repo: str
    number: int
    head_sha: str
    action: str


def parse_pull_request_event(payload: dict) -> PullRequestEvent | None:
    """Return the event if it is a PR action we review; None otherwise. Raises ValueError on malformed data."""
    if "pull_request" not in payload:
        return None
    action = payload.get("action", "")
    if action not in HANDLED_ACTIONS:
        return None
    try:
        repo = payload["repository"]["full_name"]
        number = int(payload["pull_request"]["number"])
        sha = payload["pull_request"]["head"]["sha"]
    except (KeyError, TypeError, ValueError):
        raise ValueError("Malformed pull_request payload")
    if not REPO_RE.match(repo) or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
        raise ValueError("Invalid repository name or commit SHA")
    if payload["pull_request"].get("draft") and action != "ready_for_review":
        return None
    return PullRequestEvent(repo, number, sha, action)


class GitHubClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None):
        if not token:
            raise GitHubError("GITHUB_TOKEN is not set.")
        self._http = httpx.Client(base_url=API, timeout=30, transport=transport, headers={
            "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28",
            "Accept": "application/vnd.github+json", "User-Agent": "code-sentinel-ai"})

    def _check(self, r: httpx.Response):
        if r.status_code >= 400:
            raise GitHubError(f"GitHub API error {r.status_code} for {r.request.method} {r.request.url.path}")

    def list_pr_files(self, repo: str, number: int) -> list[dict]:
        files, page = [], 1
        while len(files) < MAX_FILES and page <= 5:
            r = self._http.get(f"/repos/{repo}/pulls/{number}/files", params={"per_page": 100, "page": page})
            self._check(r)
            batch = r.json()
            files += batch
            if len(batch) < 100:
                break
            page += 1
        return files[:MAX_FILES]

    def get_file(self, repo: str, path: str, ref: str) -> str | None:
        r = self._http.get(f"/repos/{repo}/contents/{path}", params={"ref": ref})
        if r.status_code == 404:
            return None
        self._check(r)
        data = r.json()
        if not isinstance(data, dict) or data.get("encoding") != "base64" or data.get("size", 0) > MAX_FILE_BYTES:
            return None
        return base64.b64decode(data["content"]).decode("utf-8", errors="replace")

    def create_review(self, repo: str, number: int, payload: dict) -> None:
        self._check(self._http.post(f"/repos/{repo}/pulls/{number}/reviews", json=payload))

    def get_repo(self, repo: str) -> dict:
        r = self._http.get(f"/repos/{repo}")
        self._check(r)
        return r.json()


def review_pull_request(settings, event: PullRequestEvent, gh: GitHubClient, llm_client=None) -> dict:
    """Review only the changed lines of supported files, store results, post inline comments."""
    from backend.pipeline import review_code   # local import avoids a circular import at startup
    from pathlib import PurePosixPath

    findings_by_file, visible, reviewed, skipped = {}, {}, [], []
    for f in gh.list_pr_files(event.repo, event.number):
        path, status, patch = f.get("filename", ""), f.get("status"), f.get("patch")
        ext = PurePosixPath(path).suffix.lower()
        if status == "removed" or ext not in ALLOWED_EXTENSIONS or not patch or ".." in PurePosixPath(path).parts:
            skipped.append(path); continue
        text = gh.get_file(event.repo, path, event.head_sha)
        if text is None or not text.strip():
            skipped.append(path); continue
        changed = changed_lines_from_patch(patch)
        res = review_code(settings, path, text, llm_client=llm_client, use_ai=llm_client is not None,
                          repository=event.repo, pr_number=event.number, head_sha=event.head_sha, only_lines=changed)
        findings_by_file[path] = res.findings
        visible[path] = diff_visible_lines(patch)
        reviewed.append(path)
    payload = build_review_payload(findings_by_file, visible, event.head_sha)
    gh.create_review(event.repo, event.number, payload)
    return {"repo": event.repo, "pr": event.number, "reviewed": reviewed, "skipped": skipped,
            "comments": len(payload["comments"])}
