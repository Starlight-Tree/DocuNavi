# ops/sse-relay/ (Go SSE relay)

Project-wide rules: root [CLAUDE.md](../../CLAUDE.md). Status, production measurements and redeploy prerequisites: [README.md](README.md). Why Go, and under what conditions: `docs/target-architecture.md` 「Go の SSE 中継」 and `docs/go-architecture-plan.md`.

A small service that only relays `POST /chat/stream` from the UI (Cloud Run `docunavi-web`) to FastAPI. Standard library only. **Deployed to Cloud Run as `docunavi-sse-relay`; the production UI goes through it.** Add no new path, auth or business logic.

## Layout (a single `main.go`; do not split)

The `Dockerfile` `COPY`s only `go.mod` and `main.go`. Adding files changes the deployed artifact: get approval before splitting, and fix the Dockerfile `COPY` in the same change. Keep these boundaries inside `main.go`:

| Part | Where | Responsibility |
|---|---|---|
| Config | Constants, `maxStreamsFromEnv` `corsOriginsFromEnv` `maxBodyFromEnv` `rateFromEnv`, flags in `main` | Read and validate flags and env vars (`MAX_CONCURRENT_STREAMS` `CORS_ORIGINS` `SSE_MAX_BODY_BYTES` `SSE_RATE_LIMIT_PER_MIN` `SSE_RATE_LIMIT_BURST` `SSE_RATE_LIMIT_TRUST_XFF` `SSE_RATE_LIMIT_TRUSTED_PROXIES`). **Take `get func(string) string`; never call `os.Getenv` directly** (tests swap it) |
| Concurrency limit | `streamLimiter` (`tryAcquire` `release` `reject`) | Enforce the limit with atomic adds. Body, `Retry-After` and CORS of the rejecting 503. Always return the slot |
| Rate limit | `rateLimiter` (`admit` `take`), `clientIP` | Count only new connection starts (pings and open connections are exempt). The key is the client IP only: by default the peer `RemoteAddr`; only with `SSE_RATE_LIMIT_TRUST_XFF=true`, the `X-Forwarded-For` entry `SSE_RATE_LIMIT_TRUSTED_PROXIES` from the right (default 1 = Cloud Run direct; 2 behind an LB), ignoring everything further left. Authorization is not inspected. Over the limit: 429 (fixed Japanese text, `Retry-After`). The key count is capped and swept |
| Handler | `newRelayWith` (`newRelay` is a thin wrapper with no limits) | Routing (`POST`/`OPTIONS /chat/stream` only), `ReverseProxy`, disconnect propagation, `EnableFullDuplex`. POST order: rate limit (429) → `Content-Length` over the cap (413) → concurrency (503) → read the whole body under the cap (over: 413, nothing sent upstream) |
| Writes | `heartbeatWriter` | `: ping` while the body is idle. **Never inside an event.** Every write and Flush gets a deadline (constant `defaultWriteStall` = 30 s; no flag or env var); if the downstream stalls without reading, cut the connection (the upstream is cancelled too; the relay's buffer never grows) |
| Startup | `main` | Listen (HTTP/1.1 and h2c), `ReadHeaderTimeout`. No `WriteTimeout` |
| Logging | `log.New(os.Stderr, "relay: ", …)` and `streamLimiter.logf` | **Never log request bodies, Authorization or question text.** Counts and cause kinds only. Client disconnects (`context.Canceled`) are not logged |
| Tests | `main_test.go` (36 tests) | A fake upstream (`httptest`) checks streaming, disconnects, ping, the concurrency limit, CORS, config, the body cap, the rate limit, immediate forwarding and a stalled downstream |

## Rules

- **Relay only `POST /chat/stream` and its `OPTIONS`.** Other paths: 404. Other methods: 405.
- **No auth here.** Pass `Authorization` through; the upstream (FastAPI) verifies it. Never branch on headers (the rate limit reads `X-Forwarded-For` only to get the peer IP, and not by default).
- **Forward body bytes as they arrive** (`FlushInterval = -1`); never buffer. Set no `Server.WriteTimeout` (the per-write deadline `defaultWriteStall` replaces it).
- **Request bodies are capped at 1 MiB** (`SSE_MAX_BODY_BYTES`; 0 = unlimited). **The rate limit counts only new connection starts** (default 60/min, burst 10; `SSE_RATE_LIMIT_PER_MIN=0` disables it). The `detail` of the rejecting 413 and 429 is fixed Japanese text (the UI shows it).
- **When the client disconnects, cancel the upstream too.** Keep this propagation (`TestRelayPropagatesClientDisconnect`, `TestRelayAcceptsH2CAndPropagatesCancel`).
- **CORS allows only exact matches in `CORS_ORIGINS`.** Never `*` (validation rejects it). Never send `Allow-Credentials`.
- **The `detail` of the limit 503 is fixed Japanese text**, shown as is by the UI (`SERVER_DETAIL_STATUSES` in `frontend/src/api/chat.ts`). When changing the text or status, check the UI too.
- **Never deploy**, even after changing code. Deployment needs approval and is run by the user. Production version, env vars and rollback: README 「本番の状態」.
- `bench/bench.py` and `bench/sse_upstream.py` measured the relay before it was narrowed (`GET /stream`) and do not work as is against the current one. `bench/trial_load.py` targets the current `POST /chat/stream`.
- **Go versions disagree (recorded only; checked 2026-12-26, not fixed).** The dev container (`.devcontainer/Dockerfile`, `install-go.sh`) and the three `go.mod` (relay, fake upstream, `ops/read-api`) use 1.26.10; CI reads `go.mod`, so 1.26.10. The `Dockerfile`s use `golang:1.27.4` (relay, fake upstream) and `golang:1.27.3` (`ops/read-api`); Dependabot bumps them. The production relay image on 2026-12-26 (`6184c12`) is 1.27.4 per that commit's `Dockerfile`. To align them, get approval and change all at once (the dev container hash and rebuild are host work).

## Fake upstream (`ops/sse-fake-upstream/`)

A load-test upstream with no LLM, DB or auth: only `POST /chat/stream` (scenario chosen by query), `/stats` and `/health`. Never in the product path. Usage: the comment at the top of its `main.go`. 11 tests.

## Running tests

CI (the `go` job in `.github/workflows/ci.yml`) runs `go vet` and `go test -race` in both. After a change, run them in each directory too. No real API or external network (`httptest` and loopback only).

```bash
cd ops/sse-relay && go vet ./... && go test -race -count=1 ./...
cd ../sse-fake-upstream && go vet ./... && go test -race -count=1 ./...
```

Status: both passed on 2026-11-01 (Go 1.26.10).
