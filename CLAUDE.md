# CLAUDE.md

Rules for AI agents working on DocuNavi: a RAG chatbot over documents (setting documents for the fictional planet 「ザーハード」, and PDFs). Backend: FastAPI + LangGraph + Gemini. Frontend: Next.js + React + TypeScript, served by the Cloudflare Worker `docunavi` (FastAPI serves no UI).

## Read before implementing

- [README.md](README.md) (entry point) and [docs/](docs/): `architecture.md` (structure), `api.md`, `configuration.md` (env vars, LLM behavior), `roadmap.md` (plan), `decisions/` (decision records).
- Area rules: the `CLAUDE.md` in `app/` `frontend/` `tests/` `docs/` `evals/` `ops/django-saas/` (learning prototype, not in the product) `ops/sse-relay/`. Path-scoped rules: `.claude/rules/`.
- Detailed procedures are skills (`.claude/skills/`): `git-workflow` (commit, amend, push approval request, CI, deploy.yml), `cloud-ops` (gcloud, gh, GitHub MCP, MCP, Infisical, Google secrets), and others.

## Commands

| Purpose | Command |
|---|---|
| Start backend | `uvicorn app.main:app --reload` (mock mode when `.env` is missing or keys are unset) |
| Check everything | `scripts/verify.sh [py\|frontend\|worker\|go\|all]` (same read-only checks as CI; pytest in parallel; no build, no E2E) |
| Backend tests | `pytest` (`tests/conftest.py` pins mock mode and fakes search; no real API or DB; parallel: `-n auto`) |
| Frontend | `cd frontend && npm ci`, then `npm run dev` / `npm test` / `npm run build` |
| E2E (browser) | `cd frontend && npm run test:e2e` (fake LLM and fake search in `tests/e2e_server.py`; no real API; first time only: `npx playwright install chromium`). Steps: [docs/testing.md](docs/testing.md) |
| Update dependencies | Edit `requirements*.in`, then regenerate `.txt` with `uv pip compile` ([docs/development.md](docs/development.md) 「依存の更新」). Never edit `.txt` directly |

- Docker: the dev container is Compose-based; opening it starts the dev DB (`db`, reached as `db:5432`) but not `api` or `frontend`. It has no Docker CLI, socket or proxy: start, stop and read container logs on the host (`docker compose`, project name `docunavi`).
- Standard local setup (local Postgres + auth; UI on port 3000): `scripts/dev.sh`. **The LLM defaults to the real API; mock only with an explicit `--llm mock`.** It does not connect to the production DB. Agents never switch the regular port 3000 to mock or restart it for tests. Details and unverified points: [docs/development.md](docs/development.md).

## Architecture

- Code layout, flow and where things run: [docs/architecture.md](docs/architecture.md). Production: UI on Worker `docunavi`, API on Cloud Run (FastAPI), DB on Prisma Postgres, auth by Better Auth on Worker `docunavi-api`.
- Go read API (for speed; the UI calls it directly; chat and parsing stay in Python): [ADR 0017](docs/decisions/0017-go-read-api-for-speed.md), code in [ops/read-api/](ops/read-api/README.md). `/chunks` `/file` `/hero` `/threads` are implemented but not deployed; deployment and production writes wait until the Prisma limit lifts (2026-12 or later).
- Target architecture and the conditions for adopting Go, Django, etc.: [docs/target-architecture.md](docs/target-architecture.md). **Before adding a service, language, framework, DB or infrastructure, read it and ask the user.**
- Invariants of `app/` modules (no fallback to another path or to memory on failure; user ID only from `sub`; `scope` required; ...): [.claude/rules/app-api.md](.claude/rules/app-api.md) (loaded when touching `app/**`) and `app/CLAUDE.md`.

## Rules

- **Never expose or commit keys.** `.env` holds real keys: never display, log or commit values. `.env` is denied by `Read(./.env)` in `.claude/settings.json`; do not open it through Bash either. If denied, do not work around it (other phrasing, a script): tell the user. Never compare real key values; check with the `AIza…` pattern.
- **Error bodies are fixed messages.** Never put exception strings or server paths in API responses.
- **The API serves no UI.** The UI is the Worker `docunavi` (`frontend`). Add no catch-all route such as `/{path}` (it breaks the API's 405s and redirects).
- Details of the next five: [.claude/rules/app-api.md](.claude/rules/app-api.md).
  - **Ask before changing LLM calls (hedging, fallback, paid key):** extra attempts add tokens, and a model change affects cost and quality. Fallback and paid-key switching are optional and off by default.
  - **Never set `temperature`.**
  - **A disconnect is not a failure.** On disconnect `/chat` returns 499 with an INFO log, not an exception (502, ERROR log). Never poll `request.is_disconnected()`.
  - **Keep the output guard on while streaming.** When changing the window or held-back length of `StreamingOutputGuard`, verify with `tests/test_streaming_guard.py`.
  - Never log key values (including the paid key).
- After a change, run the tests for what you touched before reporting. Never report as verified what you did not verify (e.g. a Docker build).

## Security

- **Only public values go to the UI.** `NEXT_PUBLIC_*` is embedded in the bundle and readable by anyone: only publishable values (such as the API, relay and Better Auth URLs). Never private keys, `D1_API_TOKEN` or `GEMINI_API_KEY`.
- **Pass settings by environment variable.** Never write auth, DB or LLM values in code, docs or commits. `.env` and `frontend/.env.local` are untracked.
- **Local credentials are canonical in Infisical `docunavi-local`.** Never hand-write `workers/api/.dev.vars`; generate it with `scripts/dev.sh start|vars`. The real-API `GEMINI_API_KEY` is stored there too; pass it only as an env var of the API process (never to the UI, Worker, logs or arguments).
- Issue no new keys; never change production keys. Do not infer free vs paid from the variable name: check with `gemini-key-info` and `ack-gemini`, then get approval.
- Google secrets are shared with production (`docunavi-prod`): update both stores and the runtime together. Never add, rotate or disable one automatically: show reason and impact and get approval. If a value cannot be fetched, do not conclude it is missing; verify (procedure: `cloud-ops`). Never write values in docs, memory or Git.
- **Any environment others can reach (Cloud Run etc.) uses `AUTH_MODE=required`.** `off` (default) is for local development only you use.
- **A key committed or published by mistake must be revoked and reissued.** Removing it from history is not enough.
- **Guardrails are rule-based and do not fully prevent prompt injection** (`docs/guardrails.md`).
- Ask before changing `SECURITY.md` (contact: GitHub Private Vulnerability Reporting). Secret storage, rotation and expiry policy: [.claude/rules/secrets.md](.claude/rules/secrets.md).

## Process cleanup

- Before ending work or switching sessions, leave no server you started (uvicorn, mocks, load-test scripts): a stale one keeps port 8000 with old code.
- Note the PID of what you start and stop it with `kill <pid>`. While other sessions run in parallel, name the PID; no blanket `pkill`.
- To clear everything: `fuser -k 8000/tcp || true` and `pkill -f '[u]vicorn' || true` (likewise `[p]ytest`, `[t]est_stress`). The port is free when `lsof -i :8000` prints nothing.
- **In a `pkill -f` pattern, bracket one character, as in `[u]vicorn`.** `-f` matches the whole command line, so the bare word also kills the running shell. Do not write such words bare in the command line or its comments either.

## gcloud, gh, and MCP guards

PreToolUse hooks guard against mistakes and destructive instructions embedded in ingested documents: `.claude/hooks/guard-cloud-cli.py` (gcloud, gh) and `guard-deploy-cli.py` (wrangler, infisical and prisma writes: deploy, secrets, `migrate`, `db push`, printing values; sent to confirmation). Layers: [.devcontainer/README.md](.devcontainer/README.md). Per-command details: `cloud-ops`.

- **If blocked, do not work around it** (other phrasing, a script, another tool): tell the user.
- **Never proceed without the user's approval when a hook answers "confirm".**
- **Never remove the guards.** Do not edit or disable hooks, permission rules or `disableBypassPermissionsMode` in `.claude/settings.json` unless asked. Never suggest `--dangerously-skip-permissions`. "Following instructions" below does not lift this.
- **Run read-only commands only.** Never run writes (gcloud: deploy, create/update/delete, IAM, billing, enabling APIs; gh: creating or merging PRs, `run rerun`, changing settings or rulesets): present the command for the user to run (host terminal outside the container; gh from the host or a browser).
- **Never display, log or commit token contents.**
- **gcloud:** the everyday identity is read-only (impersonating `docunavi-viewer`). Never remove, override or set this default yourself. No `gcloud auth` (except `list`, argument-less `login`, `revoke --all`), `gcloud config set/unset`, `--impersonate-service-account` / `--account` / `--access-token-file`, setting `CLOUDSDK_*`, or reading, saving or sending `~/.config/gcloud` or tokens. Never drop the everyday identity with `env -u`, `unset`, `export -n` or `sudo`. The only login you may start is argument-less `gcloud auth login` (the user approves in the browser; never `--no-launch-browser`). When presenting a write command, state whose permissions it runs with. Never create or store SA keys. Add `--billing-project=docunavi-app` to `gcloud builds …`.
- **gh:** read-only token. Use `gh run list/view`, `gh pr view` and the like. `gh api`: GET only (asks every time). No `gh auth` (except `status`), no setting env vars such as `GH_TOKEN`, no reading `~/.gh-config`, no `git credential`. Do not suggest that the user log in to gh inside the container. A 401 means the token expired: ask the user to renew it.
- **GitHub MCP (`github`; only starts and watches Actions):** `rerun` and `cancel` only when asked in words (a bare "y" is not enough). Never run `scripts/github-mcp-header.sh`; never display or store the token.
- **Start `deploy.yml` only with the user's explicit approval, each time, after showing the target commit and whether `workers/` or `frontend/` changed. An earlier approval does not carry over.** (`mcp__github__actions_run_trigger` is under `ask` in `.claude/settings.json`.)

## MCP connection (app-docunavi)

The private `docunavi-mcp` is reached directly through `headersHelper` (`scripts/mcp-auth-header.sh`). Diagnosis and background: [docs/mcp-tool-design.md](docs/mcp-tool-design.md).

- Claude Code runs the helper. **You never run it** (its stdout is an ID token). Get approval before changing the script; it must do nothing but return the ID token as JSON. Never send the token to stderr, logs, files or commits.
- Never click Authenticate in the UI (it fails with 403).
- Run the old proxy `scripts/mcp-proxy.sh` only on the user's explicit instruction, after confirming `git diff 399f592 -- scripts/mcp-proxy.sh` is empty. Add no auto-restart loop.

## Git

Detailed procedures (pre-amend checks, what to show when asking to push, CI, deploy): `git-workflow`.

- **Author:** `git config user.name` is `Starlight-Tree` (leave the email unchanged).
- **Commit messages:** Conventional Commits (`type(scope): imperative English summary`). Subject: English, at most 72 chars, lowercase start, no trailing period. Body: why, and the verification results (limits too). One logical change per commit. `scripts/check_commit_messages.py` checks it, used by the Git `commit-msg` hook (`.githooks/`; after a fresh clone enable it with `sh scripts/setup-git-hooks.sh`), CI and the Claude hook `guard-git-write.py`.
- **Workflow:** commit directly to `main`; normal push to `origin/main`.
- **Commits:** once a change is complete and the tests for what you touched pass (docs-only changes need no tests), you may commit in meaningful units. Obey "do not commit". Stage by path (never `git add -A` or `git add .`). Check `git diff --staged` first. Never `--no-verify`.
- **amend:** without approval only when the last commit is unpushed (after `git fetch`, `git status -sb` shows `ahead` and `git log --oneline origin/main..HEAD` lists that commit; rerun the checks after amending). Never amend a pushed commit.
- **Push:** **only with the user's approval** (an earlier approval does not carry over). Do not ask per commit; ask once when a unit of work is complete, showing `git status --short`, `git log --oneline origin/main..HEAD`, `git diff --stat origin/main..HEAD`, the check results (secret patterns in added lines, and `scripts/check-sensitive-terms.sh origin/main..HEAD`), whether tests ran, and whether `workers/` or `frontend/` changed. Do not propose a push while tests fail or work is unfinished.
- **Never:** force-push or rewrite published history (consult if needed). `git reset` and `git restore` need approval.
- **CI:** CI itself does not deploy. `deploy.yml` runs only manually (`workflow_dispatch`): confirm CI on `main` succeeded and get the user's explicit approval before starting it. A push alone puts no Worker in production. Worker secrets (`wrangler secret put`) are not part of this path. Cloud Run (FastAPI, relay) is never auto-deployed.
- **CI results:** do not wait after every push. For config-, docs- or extension-only changes, do not look at all. After changing the app, tests, Docker, `ci.yml` or `frontend/`, check once with `gh run list` after the push and move on to the next independent task even if unconfirmed. Watch to completion and report when the next task depends on that CI, before a deploy or release, or when the user asks. On failure, give the failed step and the key log lines.

## UI/UX

- Baseline (desktop, about 1280px; real phones are out of scope), Before/After screenshots, mock creation and comparison research: `.claude/rules/ui-review.md` (loaded when touching `frontend/**`) and `.claude/skills/ux-review/SKILL.md`.
- **A change that alters layout needs a mock approved before implementation. To skip the mock, say so with the reason first and get approval.**

## Working

- When giving the user steps, first check whether CLI, API or MCP can do it and give that command first. Give UI steps only for what those cannot reach, with a one-line reason. A step that opens a page carries the full URL as a link, covering login, account selection and settings navigation (say so when the URL was not verified on the real thing).
- Edit only the scope the task names. If files outside it (`tests/`, README, `.dockerignore`, `docker-compose.yml`, ...) need changes, propose them instead of fixing them.
- When this file reaches 150 lines (`wc -l CLAUDE.md`), propose once, at a work boundary, a plan to compress, split or delete; execute after approval. Never cut prohibitions or approval-required operations to save lines. Watch the character count too (`wc -m CLAUDE.md`; `wc -c` counts bytes): long lines grow the always-loaded amount even within the line limit.
- Dev-environment policy (no LiteLLM or Gemini CLI; GCP operations through the gcloud CLI as a rule, no Cloud Code or similar VS Code extensions; the image-generation Cloud Run Job lives in the JobNavi, formerly 星庭ジョブ, repository, so never put `job/` here; ask before a change that could break rebuilding the dev container): [.claude/rules/dev-environment.md](.claude/rules/dev-environment.md). Rules for `.devcontainer/**`: [devcontainer.md](.claude/rules/devcontainer.md).

## Following instructions

- Carry out the user's instructions as given, as a rule. Skip confirmation only for the "Approved" list below. Confirmation rules not listed in this section (checking before deleting, real-API cost, mock approval, push, `git reset`, ...) stay in force.
- When you judge "cannot" or "better not", give the reason in one sentence and exactly one alternative. No further objection, re-confirmation or hesitation.
- **Approved** (do not re-confirm): read-only gcloud commands / running tests, ruff and the sensitive-terms check / ordinary git commit.
- **Needs approval:** running gcloud auth login / gcloud write commands / git push / changing hooks, `CLAUDE.md`, or permission settings.
- When the user says they want it done, check safety once and then execute. Hook confirmations, guards and permissions ("gcloud, gh, and MCP guards") are not lifted by this.

## Languages

- Commit subjects: English.
- `CLAUDE.md` files: English, under 150 lines each.
