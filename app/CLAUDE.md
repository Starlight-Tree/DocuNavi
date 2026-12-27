# app/ (backend)

Project-wide rules: root [CLAUDE.md](../CLAUDE.md). Design: `docs/search-design.md`, `docs/api.md`.

## Search

- Entry point: `search/pipeline.py`, which layers hybrid, reranker and GraphRAG (by env var) over `search` in `search/vector.py`. Add no other caller of `vector.search` (MCP is the operator-only exception).
- Flags and defaults (`SEARCH_HYBRID`, `SEARCH_RERANK`, `SEARCH_GRAPH`: all on): the docstring at the top of `search/pipeline.py` is canonical.
- **With all three flags off, `search_vector.search` is called as is** (same results, same path). Keep this property.
- `search` requires `scope` (`Scope` in `app/scope.py`); omitting it raises `TypeError`. The caller passes `Scope.ALL` explicitly. Filter the scope in SQL and also check the returned rows.
- Never fall back to another path on failure. DB, config and key failures raise `VectorSearchError` (the API returns a fixed 503 message). Never silently replace an invalid flag value with the default.
- Results are `search_vector.Hit`. Log `origin` (`vector` / `keyword` / `vector+keyword` / `graph`) and the scores at INFO, one line per search. Never log the question text.
- Scoring constants (`RRF_K`, `RERANK_RRF_SHARE`, identifier weights, `MIN_SIMILARITY`) were fixed before the real-API comparison. Do not change them without an evaluation (`plan` in `scripts/eval_pipeline.py` assumes the same values).
- Search code lives in `app/search/` (`pipeline` `vector` `keyword` `rerank` `graph` `types`). Moving or splitting it follows the personal skill `/refactor` and `.claude/rules/search.md` (needs approval).
- Logger names stay `app.search_pipeline` and `app.search_vector` (docs and tests use them; do not revert to `__name__`).

## API (`app/api/`)

- Never include exception strings or server paths in responses. LLM and search failures become fixed messages.
- Serve no UI. Add no catch-all route such as `/{path}`.
- A disconnect is not a failure (499, INFO log): `.claude/rules/app-api.md` 「切断は失敗ではない」.
- Build history keys and user IDs only from the authenticated `sub` (`app/auth.py`).

## Types and data

- `app/` has no `models/`. Search results: `Hit` (NamedTuple, `search/types.py`). Document scope: `Scope`. LangGraph state: `AgentState` in `app/agents/state.py`.
- Change DB tables only in `db/migrations/` (Postgres; apply with `db/migrate.py`). Never run DDL from app code. The D1 `workers/api/migrations/` is removed.
- `DB_BACKEND` (default `d1`) selects the DB. Production sets `DB_BACKEND=pg` (Postgres); whether the Cloud Run env var sets it explicitly is unverified from the repo. `d1` is retired and remains only for the tests' fake Worker (`tests/d1_fakes.py`).
- App SQL stays in SQLite syntax; `translate()` in `app/pg.py` converts it to Postgres. When adding SQL, add an execution to `tests/test_history_pg_backend.py` (needs `PG_TEST_URL`; CI uses Postgres with pgvector).

## Tests

- `tests/conftest.py` pins mock mode and fakes search. Tests never call the real API or DB.
- Some tests patch search: `tests/conftest.py` patches `tools.search_chunks_async`; `tests/test_search_pipeline*.py` and `scripts/eval_pipeline.py` patch `search_vector.search` and others. Renaming these makes the patch miss, and the real one gets called.
