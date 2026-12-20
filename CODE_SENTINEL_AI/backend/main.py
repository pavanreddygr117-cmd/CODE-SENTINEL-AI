"""CODE SENTINEL AI: FastAPI application."""
import json
import logging

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.ai_engine.llm_client import LLMError, create_client
from backend.analyzers.runner import tool_status
from backend.config import BASE_DIR, load_settings
from backend.database import models
from backend.database.db import init_db
from backend.input.file_upload import UploadError, validate_paste, validate_upload
from backend.input.github_webhook import (REPO_RE, GitHubClient, GitHubError, parse_pull_request_event,
                                          review_pull_request, verify_signature)
from backend.output import report_generator
from backend.pipeline import review_code
from backend.processing.sandbox import docker_available
from backend.security import RateLimitMiddleware

log = logging.getLogger("code_sentinel")
settings = load_settings()
init_db(settings.database_path, BASE_DIR / "backups")

app = FastAPI(title="CODE SENTINEL AI", description="Detect. Explain. Fix. Secure.")
app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute)
DB = settings.database_path


def get_llm():
    """Returns a configured LLM client, or None when the LLM is not configured."""
    try:
        return create_client(settings)
    except LLMError:
        return None


def get_github():
    try:
        return GitHubClient(settings.github_token)
    except GitHubError:
        return None


# ---------------- core ----------------
@app.get("/health")
def health():
    return {"status": "ok", "env": settings.app_env}


@app.get("/api/stats")
def stats():
    return models.get_stats(DB)


def _result(res) -> dict:
    return {"review_id": res.review_id, "file": res.filename, "language": res.language, "summary": res.summary,
            "diagnostics": res.diagnostics, "findings": [f.to_dict() for f in res.findings]}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), use_ai: bool = Form(True)):
    data = await file.read(settings.max_upload_bytes + 1)   # never read more than the limit + 1
    try:
        v = validate_upload(file.filename or "", data, settings.max_upload_bytes)
    except UploadError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _result(review_code(settings, v.name, v.text, get_llm() if use_ai else None, use_ai))


class PasteBody(BaseModel):
    code: str
    filename: str | None = None
    use_ai: bool = True


@app.post("/api/review/paste")
def paste(body: PasteBody):
    try:
        v = validate_paste(body.code, body.filename, settings.max_upload_bytes)
    except UploadError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _result(review_code(settings, v.name, v.text, get_llm() if body.use_ai else None, body.use_ai))


# ---------------- history / findings / reports ----------------
@app.get("/api/reviews")
def reviews(limit: int = Query(100, ge=1, le=500)):
    return models.list_reviews(DB, limit)


@app.get("/api/reviews/{review_id}")
def review(review_id: int):
    r = models.get_review(DB, review_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Review not found")
    return r


@app.delete("/api/reviews/{review_id}")
def delete_review(review_id: int):
    if not models.delete_review(DB, review_id):
        raise HTTPException(status_code=404, detail="Review not found")
    return {"deleted": True}


@app.get("/api/findings")
def findings(severity: str | None = None, q: str | None = Query(None, max_length=100), fixed: bool | None = None):
    if severity and severity.upper() not in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"):
        raise HTTPException(status_code=400, detail="Invalid severity")
    return models.search_findings(DB, severity, q, fixed)


class FixedBody(BaseModel):
    fixed: bool


@app.post("/api/findings/{finding_id}/fixed")
def set_fixed(finding_id: int, body: FixedBody):
    """Records that a person has fixed the issue. The app never edits source code itself."""
    if not models.mark_fixed(DB, finding_id, body.fixed):
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"id": finding_id, "fixed": body.fixed}


@app.get("/api/reviews/{review_id}/report")
def report(review_id: int, format: str = Query("json", pattern="^(json|pdf)$")):
    r = models.get_review(DB, review_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Review not found")
    rep = report_generator.build_report([r], project=r.get("repository") or r["file_name"])
    if format == "pdf":
        return Response(report_generator.report_to_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="sentinel_report_{review_id}.pdf"'})
    return Response(report_generator.report_to_json(rep), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="sentinel_report_{review_id}.json"'})


@app.get("/api/report")
def full_report(format: str = Query("json", pattern="^(json|pdf)$")):
    items = [models.get_review(DB, r["id"]) for r in models.list_reviews(DB, 200)]
    rep = report_generator.build_report([i for i in items if i], project="All reviews")
    if format == "pdf":
        return Response(report_generator.report_to_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="sentinel_report_all.pdf"'})
    return Response(report_generator.report_to_json(rep), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="sentinel_report_all.json"'})


# ---------------- GitHub ----------------
class RepoBody(BaseModel):
    full_name: str


@app.get("/api/github/repos")
def github_repos():
    return {"repos": models.list_repos(DB), "token_configured": bool(settings.github_token),
            "webhook_secret_configured": bool(settings.github_webhook_secret), "webhook_path": "/api/github/webhook"}


@app.post("/api/github/repos")
def github_add_repo(body: RepoBody):
    name = body.full_name.strip()
    if not REPO_RE.match(name):
        raise HTTPException(status_code=400, detail="Use the format owner/repository.")
    gh = get_github()
    if gh is not None:   # verify access when a token is configured
        try:
            gh.get_repo(name)
        except GitHubError as e:
            raise HTTPException(status_code=400, detail=f"Could not access this repository: {e}")
    models.add_repo(DB, name)
    return {"full_name": name, "verified": gh is not None}


@app.delete("/api/github/repos/{owner}/{repo}")
def github_remove_repo(owner: str, repo: str):
    if not models.remove_repo(DB, f"{owner}/{repo}"):
        raise HTTPException(status_code=404, detail="Repository not connected")
    return {"removed": True}


def _process_pr(event):
    try:
        gh = get_github()
        if gh is None:
            log.error("Pull request received but GITHUB_TOKEN is not set")
            return
        out = review_pull_request(settings, event, gh, get_llm())
        log.info("PR review done: %s", out)
    except Exception as e:   # background task: never crash the worker, never log secrets
        log.error("PR review failed for %s#%s: %s", event.repo, event.number, type(e).__name__)


@app.post("/api/github/webhook")
async def github_webhook(request: Request, background: BackgroundTasks):
    body = await request.body()
    if len(body) > 5_000_000:
        raise HTTPException(status_code=413, detail="Payload too large")
    if not settings.github_webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured")
    if not verify_signature(settings.github_webhook_secret, body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Invalid signature")
    event_type = request.headers.get("X-GitHub-Event", "")
    if event_type == "ping":
        return {"ok": True, "message": "pong"}
    if event_type != "pull_request":
        return {"ok": True, "ignored": event_type}
    try:
        payload = json.loads(body)
        event = parse_pull_request_event(payload)
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload")
    if event is None:
        return {"ok": True, "ignored": "action"}
    if models.list_repos(DB) and event.repo not in {r["full_name"] for r in models.list_repos(DB)}:
        return {"ok": True, "ignored": "repository not connected"}
    background.add_task(_process_pr, event)
    return {"ok": True, "queued": f"{event.repo}#{event.number}"}


# ---------------- settings ----------------
@app.get("/api/settings")
def app_settings():
    """Status only. Secrets are never returned."""
    return {"llm_provider": settings.llm_provider, "llm_model": settings.llm_model or None,
            "llm_configured": get_llm() is not None, "github_token_configured": bool(settings.github_token),
            "webhook_secret_configured": bool(settings.github_webhook_secret),
            "max_upload_mb": settings.max_upload_bytes / 1024 / 1024, "rate_limit_per_minute": settings.rate_limit_per_minute,
            "sandbox_enabled": settings.sandbox_enabled, "docker_available": docker_available(),
            "tools": [{"tool": t.tool, "ok": t.ok, "message": t.message} for t in tool_status()]}


# ---------------- dashboard (static) ----------------
DASH = BASE_DIR / "frontend" / "dashboard"
if DASH.exists():
    app.mount("/", StaticFiles(directory=DASH, html=True), name="dashboard")
