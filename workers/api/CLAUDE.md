# workers/api/ (auth service `docunavi-auth`)

Project-wide rules: root [CLAUDE.md](../../CLAUDE.md). Background: [docs/architecture.md](../../docs/architecture.md). Deployment: [docs/deploy.md](../../docs/deploy.md).

Better Auth (login, JWT issuance). Production runs the Node build (`src/node.ts`, `Dockerfile.node`) on Cloud Run as `docunavi-auth`. The Worker entry (`src/index.ts`, `docunavi-api`) served production until 2026-12-31 and is not deleted yet. It holds production auth: keep changes small and check them before release.

- Layout: `src/index.ts` (Worker entry), `src/auth.ts` (Better Auth config), `src/authConfig.ts` (validates settings: if `BETTER_AUTH_SECRET` etc. are missing or are public defaults, `/api/auth/*` returns 500 and does not run; tests: `authConfig.test.ts`), `src/displayName.ts`, `src/node.ts` (Node startup; `Dockerfile.node`, `npm run build:node`).
- Config: `wrangler.jsonc` (name `docunavi-api`, the `HYPERDRIVE` binding, public-safe `vars` only).

## Rules

- **No secrets in files.** Never put `BETTER_AUTH_SECRET`, `GOOGLE_CLIENT_ID` or `GOOGLE_CLIENT_SECRET` in `wrangler.jsonc`, code, docs or commits (`vars` holds public-safe values only). `.dev.vars` and `.secrets/` are untracked. Never hand-write `.dev.vars`: generate it with `scripts/dev.sh start|vars` (from Infisical `docunavi-local`; values are not displayed). **Never read these files** (denied by `Read` rules in `.claude/settings.json`).
- **Never deploy or register secrets.** The user runs `wrangler deploy`, `wrangler secret put` and `deploy.sh` on the host (`deploy.sh` is the host-side deploy script; the dev container has no Cloudflare credentials). Production is updated with `cloudbuild-auth.yaml` and `gcloud run services replace` ([docs/deploy.md](../../docs/deploy.md)), after the user's explicit approval. The hook `.claude/hooks/guard-deploy-cli.py` sends wrangler, infisical and prisma writes to confirmation; if blocked, do not work around it.
- **Never change the JWT issuer, audience or key shape (`/api/auth/jwks`).** The API (FastAPI) verifies tokens with them. To change them, show the impact on the API and on the UI relay (`frontend/app/api/auth/[...all]/route.ts`) and get approval.
- **Local shares the production Google secrets.** Update both stores (Infisical `docunavi-local` and `docunavi-prod`) and the runtime together (root CLAUDE.md "Security").

## Checks (run after changes)

```bash
cd workers/api
npm run typecheck        # tsc --noEmit (main and Node builds)
npm test                 # node --test (settings validation; add no dependency)
```

- Local run: `npm run dev` (`wrangler dev --local --port 8787`; normally `scripts/dev.sh start` starts it).
- All checks: `scripts/verify.sh worker`.
