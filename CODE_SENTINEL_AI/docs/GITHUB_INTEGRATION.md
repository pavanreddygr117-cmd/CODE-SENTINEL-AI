# GitHub pull request integration

## What happens
1. A PR is opened/updated -> GitHub POSTs to `/api/github/webhook`.
2. The signature (`X-Hub-Signature-256`, HMAC-SHA256 with your secret) is verified in constant time. Anything unsigned or wrongly signed gets 401; if no secret is configured the endpoint returns 503.
3. The review runs in the background. For each changed `.py/.js/.java/.c/.cpp` file the app fetches the file at the PR head commit, runs the pipeline, and keeps **only findings on lines added in the PR**.
4. One GitHub review (type COMMENT) is posted with inline comments on changed lines (max 30) and a summary. Findings that cannot be attached to a diff line are listed in the summary.
5. Results are stored and appear in Review History.

## Setup
1. Create a fine-grained personal access token limited to the repos you want: **Pull requests: Read and write**, **Contents: Read**. Put it in `.env` as `GITHUB_TOKEN`.
2. Create `GITHUB_WEBHOOK_SECRET` (see README) and put it in `.env`. Restart the app.
3. Make the server reachable by GitHub. For testing: `ngrok http 8000` and use the https URL.
4. Repo -> Settings -> Webhooks -> Add webhook:
   - Payload URL: `https://YOUR-HOST/api/github/webhook`
   - Content type: `application/json`; Secret: your secret
   - Events: **Let me select** -> **Pull requests** only.
5. GitHub sends a `ping`; the Recent Deliveries tab should show 200 `pong`.
6. Optional: connect `owner/repo` on the GitHub Integration page. When at least one repo is connected, PRs from other repos are ignored.

## Troubleshooting
- 401 in Recent Deliveries: secret mismatch.
- 503: `GITHUB_WEBHOOK_SECRET` is empty.
- No comments: check server logs; the token needs the permissions above. Draft PRs are skipped until "ready for review".
- Large PRs: at most 40 files and 300 KB per file are reviewed.

## Not tested against real GitHub
The flow is tested with a simulated GitHub API (signature checks, diff-line mapping, review payload). It has not been run against github.com. Test with a throwaway repository first.
