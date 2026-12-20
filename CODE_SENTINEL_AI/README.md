# CODE SENTINEL AI
**DETECT. EXPLAIN. FIX. SECURE.** Developer: Pavan Reddy G R

AI-assisted code review: static analysis (Pylint, Bandit, Semgrep, ESLint) plus an LLM that explains each problem in plain English and suggests a fix. Reviews GitHub pull requests, stores history, and exports PDF/JSON reports.
Suggested fixes are **never applied automatically**.

```
INPUT -> PARSER -> ANALYZER -> CONTEXT BUILDER -> LLM ENGINE -> POST-PROCESSING -> OUTPUT
```

## 1. Your existing project (read this first)
This zip is a **new, separate folder**. It does not touch your old `app.py`, `automated_webhook.py`, `webhook_receiver.py` or `reviews.db`.

1. Make a backup: `Copy-Item "C:\path\to\old_project" "C:\path\to\old_project_backup" -Recurse`
2. Inspect it (read-only): `python tools\inspect_project.py "C:\path\to\old_project"`
3. To keep your old data, set `DATABASE_URL=sqlite:///C:/path/to/old_project/reviews.db` in `.env`.
   On start the app copies that file to `backups\` and then only **adds** tables prefixed `sentinel_`. Your existing tables are never changed.
   Old review rows are not shown in the new dashboard until they are migrated (their columns are unknown to me), but they are preserved.

## 2. Install (Windows PowerShell, Python 3.10+)
```powershell
Expand-Archive CODE_SENTINEL_AI.zip .
cd CODE_SENTINEL_AI
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
npm install            # installs ESLint locally (needs Node.js 18+); skip if you do not review JavaScript
copy .env.example .env
notepad .env           # add LLM_API_KEY, optionally GitHub values
python app.py
```
Open http://127.0.0.1:8000 . API docs: http://127.0.0.1:8000/docs
If PowerShell blocks activation: `Set-ExecutionPolicy -Scope Process Bypass`.
Semgrep is not officially supported on native Windows; if `pip install semgrep` fails, remove that line (the app shows "semgrep missing" and continues) or run the app with Docker/WSL.

## 3. Configure `.env`
| Variable | Meaning |
|---|---|
| `LLM_PROVIDER` | `anthropic` or `openai` (any OpenAI-compatible server, set `LLM_BASE_URL`) |
| `LLM_API_KEY`, `LLM_MODEL` | Required for AI explanations. Without them static analysis still works |
| `GITHUB_TOKEN` | Fine-grained token: Pull requests (write), Contents (read) |
| `GITHUB_WEBHOOK_SECRET` | Long random string; the same value goes in the GitHub webhook |
| `DATABASE_URL` | `sqlite:///data/code_sentinel.db` (default) |
| `MAX_UPLOAD_MB`, `RATE_LIMIT_PER_MINUTE` | Safety limits |
| `SEMGREP_CONFIG` | `auto` (needs internet) or a local rules path/`p/python` |
| `SANDBOX_ENABLED` | Reserved switch for Docker-sandbox checks (see Technical doc) |

Generate a webhook secret: `python -c "import secrets;print(secrets.token_hex(32))"`
Never commit `.env` (it is in `.gitignore`). Keys are never sent to the browser.

## 4. Using it
- **Upload Code**: file or pasted text, then Run review. **AI Code Review** shows findings with explanation and fix.
- **Bug Reports**: search/filter all issues; "I fixed this" only records status (it does not edit your code).
- **Review History**: reopen reviews, download PDF/JSON, delete.
- **Settings**: shows which tools/LLM/GitHub pieces are configured.

## 5. GitHub pull request review
See `docs/GITHUB_INTEGRATION.md`.

## 6. Tests
```powershell
python -m pytest -q                       # 98 tests
npm install jsdom                         # optional UI smoke test
python app.py                             # in another window, with a few reviews stored
$env:BASE="http://127.0.0.1:8000"; node tests\ui_smoke.mjs
```
Tests that need ESLint are skipped automatically if it is not installed.

## 7. Docker deployment
```powershell
copy .env.example .env      # fill it in
docker compose -f deployment\docker-compose.yml up --build
```
Open http://localhost:8000. Data is kept in Docker volumes. Put it behind HTTPS (e.g. Caddy/nginx) before exposing it to the internet; the dashboard itself has no login (see limitations in `docs/TECHNICAL.md`).

## 8. Folder map
`app.py` runner | `backend/` (input, preprocessing, analyzers, ai_engine, processing, output, database, pipeline.py, main.py) | `frontend/dashboard/` | `tests/` | `deployment/` | `tools/inspect_project.py` | `docs/`
