# frontend/ (Next.js UI)

Project-wide rules: root [CLAUDE.md](../CLAUDE.md). Usage, env vars, E2E and spec notes: [README.md](README.md). UI/UX changes: root CLAUDE.md "UI/UX" and `.claude/rules/ui-review.md` (mock approval first).

- Served by Cloud Run `docunavi-web` (Next.js standalone). A push to `main` does not reach production ([docs/deploy.md](../docs/deploy.md) 「画面を配備する」; each deploy needs the user's approval).
- The API is another origin: FastAPI on Cloud Run; only `/chat/stream` goes through the Go SSE relay `ops/sse-relay/`.
- **The UI is an SPA rendered only in the browser** (`app/client-app.tsx` loads `src/Root.tsx` with `ssr: false`). Add no server-side processing (Server Component fetching, Route Handlers, Server Actions). The only two exceptions ([ADR 0013](../docs/decisions/0013-pdf-via-same-origin-relay.md)):
  - `app/api/auth/[...all]/route.ts`: only relays `/api/auth/*` to the auth service.
  - `app/api/documents/[id]/file/route.ts`: only fetches the PDF from the API, with the JWT from the cookie as Bearer, and returns the body unchanged. The API decides permissions.

## Layers

Dependencies point one way, top to bottom.

| Layer | Location | Responsibility | Must not hold |
|---|---|---|---|
| Pages | `app/` | App Router entry only (`page.tsx` → `client-app.tsx`) | Screen content |
| Shell | `src/Root.tsx` `src/App.tsx` | Assemble providers; switch screens by tab and URL | API calls |
| Components | `src/components/` | Display and input; state comes in as props | `fetch`, env vars, the auth SDK |
| Hooks | `src/hooks/` | Fetching, state, side effects; combine `api/` and `lib/` | JSX |
| Shared hook parts | `src/hooks/useLoaded.ts` | `Loaded<T>` (loading / error / ready), `useLoaded`, `useAuthedJsonFetch`; shared by the documents, threads, collections, and targets / doc-types hooks | Knowledge of one API |
| API client | `src/api/` | `fetch`, response validation, fixed error text, types (`chat` `collections` `classifications` `documents` `graph` `threads`). `pdfjs.ts` is the PDF.js boundary: the only file that may import `pdfjs-dist` (tests swap in `src/test/fakePdf.ts`) | React, state |
| Auth | `src/auth/` | Better Auth (only `betterAuth.ts` holds the SDK), token-attaching `fetch` (`authFetch.ts`), login state (`AuthContext.tsx`) | Chat knowledge |
| Pure functions | `src/lib/` | Source extraction, relation-graph computation, URL and storage helpers, formatting. No React dependency (except `markdown.tsx`) | Network calls |
| Tests | `src/**/*.test.ts(x)`, `src/test/`, `e2e/` | Unit and UI: Vitest (patches `fetch`). E2E: Playwright (fake LLM, fake search) | Real API |

- `components` and `lib` may import **types and constants only** from `api` (input limits, validation patterns, ...). `fetch` stays inside `api/` and `auth/` (except the relay Route Handlers).
- Put anything hooks share in `useLoaded.ts`.
- Tests sit next to their target (`foo.ts` and `foo.test.ts`). Cross-screen integration tests: `src/*.test.tsx` (`App` `AuthApp` `DocumentsApp` `Scope` `Threads` `RelationGraph` `ChatSources`). Shared test parts: `src/test/`.

## Rules

- **`NEXT_PUBLIC_*` is embedded in the bundle and readable by anyone.** Allowed: API, relay and auth (Better Auth) URLs and the login on/off value. Never private keys, `D1_API_TOKEN` or `GEMINI_API_KEY`. Only `api/chat.ts` (API and relay URLs) and `auth/betterAuth.ts` (`NEXT_PUBLIC_AUTH_ENABLED`, `NEXT_PUBLIC_AUTH_BASE_URL`) read them. The relay Route Handlers read only the build-time, non-public relay targets (`AUTH_PROXY_TARGET` and the new `FILE_PROXY_TARGET`; `env` in `next.config.ts`), never `NEXT_PUBLIC_*`.
- **Never show server error bodies in the UI.** Use fixed messages (`ChatApiError` in `api/`). Exception: for 401 / 403 / 413 / 429 / 500 / 502 / 503 / 504, where the server returns a fixed Japanese `detail`, show that text as is (`SERVER_DETAIL_STATUSES` in `api/chat.ts`; 413, 429 and 503 pair with the fixed texts of `ops/sse-relay/`). The PDF Route Handler also returns fixed Japanese HTML on failure, never the API body.
- **Never interpret replies as HTML.** No `dangerouslySetInnerHTML`.
- **The server decides permissions for history and collections.** Hiding in the UI is not enough. The permission unit stays the collection (資料グループ, `collection`). The chat question scope is the target (対象, `target`; `GET /targets`); search covers "visible documents ∩ target".
- Display names and counts of targets and doc types (`GET /doc-types`) come from the server, never hard-coded. A conversation on an old `collection` continues with its saved scope; it cannot be newly selected and is never auto-converted to a target.
- The `useChat` scope is `{all | target | collection}`. Never send target and `collection` together (the server returns 422). An old `?collection=` URL is announced in the document list as 「旧フィルター」 and can be cleared (AND when combined with a target).
- **Prevent double submission** (`pendingRef` in `useChat.ts`). **Stop means disconnect** (the server cancels the LLM call). Keep both.
- **Add or upgrade no dependency** (`package.json`, `package-lock.json`) without approval. `pdfjs-dist` is pinned ([ADR 0014](../docs/decisions/0014-pdfjs-viewer.md)); when upgrading it, rebuild `public/pdfjs/` (bundled CMap, font and wasm copies) at the same version (procedure in ADR 0014; `src/pdfjsAssets.test.ts` detects a mismatch).
- **Never deploy.** Production is updated by the manual `deploy.yml` (`workflow_dispatch` only, run on `main`). The Environment "production" has no required reviewers (allowed branch: `main` only), so **there is no technical approval gate**: before starting it, show the target commit and whether `frontend/` or `workers/` changed, and get the user's explicit approval, each time; an earlier approval does not carry over (root [CLAUDE.md](../CLAUDE.md), "CI" under "Git"). Never run write commands such as `wrangler deploy` yourself.

## Checks (run after changes)

```bash
cd frontend
npm run typecheck
npm test                                        # Vitest, 719 tests (2026-11-20)
NEXT_DIST_DIR=.next-verify npm run build        # separate output dir, so the container's `next dev` .next is not broken
```

- `next build` with another output dir adds `<output dir>/types/**` to `include` in `tsconfig.json`. **Never commit that diff** (only the original `.next` / `.next-e2e*` lines are correct).
- `.next*/` is untracked, but a name missing from `.gitignore`, such as `.next-verify`, is not. After using it, delete it with approval, or use a `.next-e2e*` name.
- E2E (`npm run test:e2e`) needs Chromium and the backend venv. Run it when you changed UI behavior. `test:e2e:real-api` **costs money**: never run it without confirmation.
