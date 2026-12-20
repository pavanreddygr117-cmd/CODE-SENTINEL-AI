# Technical documentation

## Pipeline (`backend/pipeline.py`)
1. **Input** (`input/file_upload.py`): extension allow-list, size cap, NUL/UTF-8/printable checks, filename sanitising, `safe_join` path-traversal guard.
2. **Preprocess**: language detection (extension, then heuristics); Python `ast`; Tree-sitter for JS/Java/C/C++ with a regex + bracket-balance fallback; function/class/import extraction; chunking along symbol boundaries; unified-diff parsing for changed lines.
3. **Static analysis** (`analyzers/`): Pylint, Bandit, Semgrep, ESLint run via argument lists (no shell) on a temp copy. A missing/failed tool becomes a diagnostic, never a crash.
4. **Context builder**: line-numbered code, imports, deduplicated tool findings; chunks containing findings are included first; capped at about 24k characters.
5. **AI engine**: prompts for bug, security, performance, quality, explain, fix (default runs the first four). Strict JSON array expected; fences tolerated; each item validated. Invented line numbers become `null`; invalid severities/items dropped; missing confidence stays `null`. Retries with back-off and `Retry-After` for 429/5xx/network errors; 401/403 stop immediately.
6. **Post-processing**: merge duplicates (same line + similar text or same rule), rank by severity, clamp confidence when no line evidence exists, syntax-check suggested fixes (Python `ast`, JavaScript `node --check`, bracket balance for others). Fixes are labelled "syntax checked / failed / not verified". They are never applied.
7. **Storage and output**: SQLite; dashboard; PDF/JSON reports; GitHub review comments.

## Database (SQLite, additive)
`sentinel_reviews(id, repository, file_name, language, status, created_at, pr_number, head_sha, summary)`,
`sentinel_findings(id, review_id, severity, line, issue, explanation, suggested_fix, confidence, source, rule_id, fixed, fix_validated, validation_note)`,
`sentinel_repos(id, full_name, created_at)`.
`init_db` backs up an existing file, creates missing tables and adds missing columns with `ALTER TABLE ADD COLUMN`. It never drops or rewrites. Source code is **not** stored, only findings. SQL is parameterised. Switching to PostgreSQL needs a new `db.py` implementation; `models.py` uses plain SQL with SQLite-style placeholders and will need small changes.

## HTTP API
`GET /health` | `GET /api/stats` | `POST /api/upload` | `POST /api/review/paste` | `GET /api/reviews[/{id}]` | `DELETE /api/reviews/{id}` | `GET /api/findings?severity&q&fixed` | `POST /api/findings/{id}/fixed` | `GET /api/reviews/{id}/report?format=json|pdf` | `GET /api/report` | `GET|POST /api/github/repos`, `DELETE /api/github/repos/{owner}/{repo}` | `POST /api/github/webhook` | `GET /api/settings`. Interactive docs at `/docs`.

## Security measures implemented
Env-based secrets (never returned by the API or logged) | HMAC webhook verification | upload validation and size cap | path-traversal protection | rate limiting (in-memory, per IP, `/api/*`) | security headers and CSP | parameterised SQL | frontend renders all data with `textContent` | the LLM prompt marks code as untrusted data | the app never executes uploaded code | no endpoint applies fixes.

## Docker sandbox (`processing/sandbox.py`)
Builds a locked-down `docker run` (no network, read-only root, all capabilities dropped, `no-new-privileges`, 128 MB RAM, 0.5 CPU, 64 PIDs, non-root user, hard timeout, forced container removal). Functions: `check_fix_in_sandbox` (compile/syntax only) and `run_tests_in_sandbox` (unittest / `node --test`). Docker was **not available** in the build environment, so only command construction, unavailability and timeout handling are tested, not a real container run. The pipeline currently uses the host-side syntax check only (no execution); wire the sandbox in explicitly if you want to run tests.

## Known limitations
- No login on the dashboard or API: run it on localhost or behind an authenticating reverse proxy. Do not expose it publicly as is.
- The rate limiter is per-process memory; use a proxy or Redis for multiple workers.
- Background PR processing uses FastAPI background tasks. Redis/Celery is not implemented; a server restart loses queued PR jobs.
- Semgrep `auto` needs internet and was **not run** in the build environment (only its output parser is tested). On native Windows use WSL/Docker.
- AI findings are model opinions: they can be wrong or miss bugs. Line numbers are checked against the file but the claims are not proven. The LLM was tested only with simulated responses, never a live API.
- Suggested-fix validation checks syntax only, not behaviour.
- Tree-sitter is used where the grammar packages install; otherwise the regex fallback is less precise.
- Source is sent to your LLM provider when AI analysis is on.
- PDF reports use built-in fonts; non-Latin characters may not render.
- Stats count only the new `sentinel_` tables.
