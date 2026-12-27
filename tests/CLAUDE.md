# tests/ (backend tests)

Project-wide rules: root [CLAUDE.md](../CLAUDE.md). How to run, and CI: [docs/testing.md](../docs/testing.md). Notes on `app/` tests: [app/CLAUDE.md](../app/CLAUDE.md) "Tests".

- `pytest` (`pyproject.toml`: `testpaths = ["tests"]`, `pythonpath = ["."]`). **Never call the real API, a real DB or an external auth server.**
- UI tests live in `frontend/` (Vitest, Playwright). The Django prototype's tests live in `ops/django-saas/saas/tests/` (separate venv; not part of the product `pytest`).

## Layout (flat; do not move files)

About 80 files, but create no per-area subdirectories: some tests import from `tests.` (e.g. `from tests.fakes import …`), and moving files breaks imports, `monkeypatch` targets and CI. **The file-name prefix marks the area.**

| Area | File names | Example |
|---|---|---|
| API (HTTP, SSE, disconnects, errors) | `test_chat_*` `test_api_errors` `test_health` `test_http_smoke` `test_threads*` `test_documents*` `test_document_*` `test_graph_api` `test_collections*` `test_collection_scope` | `test_chat_stream.py` |
| LLM, graph, guards | `test_llm_*` `test_real_api_faults` (checks `real_api_faults.py`) `test_hedged_stream` `test_key_switch` `test_guardrails` `test_streaming_guard` `test_dangling_tool_calls` `test_checkpointer_injection` | `test_llm_fallback.py` |
| Search | `test_search_*` `test_embedding` `test_fake_search` | `test_search_pipeline.py` |
| Auth, access control | `test_auth` `test_access*` | `test_access.py` |
| History | `test_history_*` | `test_history_store.py` |
| Ingestion, R2, PDF | `test_ingestion*` `test_r2_*` `test_zahard_pdf` | `test_ingestion_sync.py` |
| Operations (ops/) | `test_budget_guard*` `test_mcp_search` `test_cloudbuild*` | `test_budget_guard.py` |
| Evaluation tools (scripts/, evals/) | `test_eval_*` `test_bm25_*` `test_relations` | `test_eval_graph.py` |
| Dev-environment guards and hooks | `test_guard_*` `test_hook_event_log` `test_session_rules_hook` `test_check_sensitive_terms` `test_preview_script` | `test_guard_cloud_cli.py` |

## Fixtures and helper modules

| Kind | Location | Naming |
|---|---|---|
| pytest fixtures applied to every test (`autouse`) | `conftest.py` | `fake_search` (fakes search), `vector_only_search` (turns the search layers off). **Add no more unasked** |
| Shared pytest fixtures (`client` `searching_llm`) | `conftest.py` | Nouns. Must restore via `monkeypatch` |
| Fakes and test-data parts imported from outside pytest | `tests/<topic>.py`. Existing: `fakes.py` (fake search and LLM), `pdf_fixtures.py` `bm25_fixtures.py` (PDFs, corpora), `zahard_corpus.py` `rag_eval_cases.py` (evaluation documents and questions), `real_api_faults.py` | Never start with `test_` (pytest would collect it). New parts go in `<topic>_fixtures.py` or `fakes.py` |
| Servers for manual use and E2E | `tests/*_server.py` (`e2e_server.py`: Playwright; `real_api_server.py`: real-API verification) | Never start with `test_`. Started outside the tests |
| Fixture used by one file only | In that test file | Move to `conftest.py` or a helper module once another file needs it |

Do not rename or move existing files. The table applies **to new files**.

## Rules

- **Never rename what the search patches target.** `conftest.py` monkeypatches `tools.search_chunks_async`; `test_search_pipeline*.py` monkeypatches `search_vector.search` and others. When moving a module or function, fix the patches in the same change (otherwise they miss and the real one gets called).
- **Tests of the real search use `@pytest.mark.real_search`** (removes the patch). Such a test fakes the DB and embeddings itself.
- **Mock mode is pinned.** `conftest.py` empties `GEMINI_API_KEY` and `DATABASE_URL` before importing, so tests run even with real keys in `.env`. Do not change that preamble.
- **Assert in tests that API responses carry no error body or server path** (fixed messages).
- Real-API verification (`tests/real_api_*`, `npm run test:e2e:real-api`) costs money. Never run it without confirmation.
- Relation-graph edges (`/documents/{id}/graph`, `/impact`) carry a creation time (`updated_at`, to the second). A test comparing two responses must freeze `app.relations.extract.datetime`; unfrozen, `test_access.py::test_the_default_role_behaves_exactly_like_access_mode_off` failed about 15% of runs.

## Running tests

```bash
.venv/bin/python -m pytest -q                 # use `python -m`: the shebang of .venv/bin/pytest can point at a stale path
.venv/bin/python -m pytest tests/test_search_pipeline.py
```
