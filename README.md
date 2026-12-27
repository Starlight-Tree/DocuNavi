# DocuNavi

[![CI](https://github.com/Starlight-Tree/DocuNavi/actions/workflows/ci.yml/badge.svg)](https://github.com/Starlight-Tree/DocuNavi/actions/workflows/ci.yml)

English | [日本語](README.ja.md)

DocuNavi is a RAG chatbot that answers questions from PDF documents and cites its sources (FastAPI, LangGraph, Gemini, Postgres + pgvector, Next.js on Cloudflare Workers).
The sample documents (`storage/pdf/`) are fictional.

| Chat with cited sources | Document list and filters |
|---|---|
| <a href="docs/images/chat.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png"><img alt="Chat screen: an answer with a button that opens its cited sources" src="docs/images/chat.png"></picture></a> | <a href="docs/images/documents.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/documents-dark.png"><img alt="Document list with search, filters, sorting and a pager" src="docs/images/documents.png"></picture></a> |

## Features

- **Answers with citations.** The "N sources" button under each answer opens the source document and page. You choose which documents an answer may use.
- **Measured search.** Layout-aware chunking, hybrid search (BM25 + pgvector), reranking and GraphRAG; each configuration is evaluated in `evals/` ([docs/search-design.md](docs/search-design.md)).
- **Guardrails.** Input and answers are checked, including prompt leaks while streaming. Rule-based, so not a full defense against prompt injection ([docs/guardrails.md](docs/guardrails.md)).
- **Resilient LLM calls.** Hedged requests, model fallback, and a paid-key switch when the free tier runs out ([docs/configuration.md](docs/configuration.md)).
- **Role-based access and login.** Document groups depend on the user's role, decided by the server. Better Auth (Google) JWTs are verified.

## Development approach

**AI-assisted development under written rules, with ADRs, tests and measured evaluations.**

- **Rules for the AI:** [CLAUDE.md](CLAUDE.md) says what needs approval (pushes, deploys, cloud writes), and the hooks in `.claude/hooks/` reject risky commands.
- **Design decisions:** important decisions and their reasons are recorded as ADRs ([docs/decisions/](docs/decisions/README.md)).
- **Verification:** tests that run without keys in a mock mode ([docs/testing.md](docs/testing.md)), and search configurations measured in `evals/` ([evals/README.md](evals/README.md)).

## Quick start

The app searches the ingested documents in Postgres (pgvector) and answers with Gemini. It reads `DB_BACKEND=pg`, `DATABASE_URL` and `GEMINI_API_KEY` from the environment. Setup details: [docs/development.md](docs/development.md), [docs/configuration.md](docs/configuration.md).

```bash
# API (http://localhost:8000)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# UI (another terminal, http://localhost:3000)
cd frontend && npm ci
cp .env.example .env.local   # first time only
npm run dev
```

## How it works

```mermaid
flowchart LR
    Q["Question"] --> I["Input guard"]
    I --> AG["Agent<br/>(tool-call loop)"]
    AG -->|"searches"| S["Documents<br/>(BM25 + pgvector,<br/>reranking)"]
    S -->|"passages"| AG
    AG --> O["Output guard"]
    O --> R["Answer with<br/>cited sources"]
```

A question goes through LangGraph: input guard → agent (tool-call loop that searches the documents) → output guard. Each answer comes with a button that opens its source document and page. How the search was designed and measured: [docs/search-design.md](docs/search-design.md) (in Japanese).

## Architecture

### Production (Prisma Postgres)

```mermaid
flowchart LR
    B[Browser] --> W["Cloudflare Worker<br/>docunavi (Next.js)"]
    B -->|"/chat/stream (SSE)"| R["Go SSE relay<br/>Cloud Run"]
    B -->|"/chat etc."| A
    R --> A["FastAPI + LangGraph<br/>Cloud Run"]
    B -->|login| AU["Cloudflare Worker<br/>docunavi-api (Better Auth)"]
    A --> G[Gemini]
    A --> DB[("Postgres + pgvector<br/>Prisma Postgres")]
    AU --> DB
    R2[("Cloudflare R2<br/>PDFs and backups")] -.ingest.-> DB
```

See [docs/architecture.md](docs/architecture.md). Why things are built this way (including the Go relay, which is there for learning): [docs/decisions/](docs/decisions/README.md).

### Test environment (AlloyDB Express)

`docunavi-gcp-*` is a separate stack for testing and evaluation. It checks that the app works on PostgreSQL-compatible AlloyDB Express, with a different auth service and connection setup (Private Service Connect, no SSE relay). It is independent of the production stack (Prisma Postgres) and uses dummy data only. There is no continuous data sync and no automatic failover. Whether to adopt this setup in production is not decided. Details and limits: [docs/architecture.md](docs/architecture.md#検証環境alloydb-express)

```mermaid
flowchart LR
    B[Browser] --> W["Cloudflare Worker<br/>docunavi-gcp-web"]
    W -->|"/api/auth/*"| AU["Cloud Run<br/>docunavi-gcp-auth"]
    B -->|"/chat, /chat/stream"| A["Cloud Run<br/>docunavi-gcp<br/>FastAPI + LangGraph"]
    A --> G[Gemini]
    A -->|PSC| DB[("AlloyDB Express")]
    AU -->|PSC| DB
```

Chat requests, including SSE, go from the browser straight to the API (no Go relay).

## Documentation

The documents are in Japanese.

### Start here

| Document | Contents |
|---|---|
| [docs/README.md](docs/README.md) | Index of all documents |
| [docs/features.md](docs/features.md) | Feature list with conditions and limits |

### Design

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Request flow and directory layout |
| [docs/configuration.md](docs/configuration.md) | Environment variables; handling of LLM latency and failures |
| [docs/api.md](docs/api.md) | API reference |
| [docs/decisions/](docs/decisions/README.md) | Important decisions and their reasons |
| [CLAUDE.md](CLAUDE.md) | Rules for AI coding agents |

### Verification and records

| Document | Contents |
|---|---|
| [docs/testing.md](docs/testing.md) | How to run the tests, main scenarios, what is unverified |
| [evals/README.md](evals/README.md) | Evaluation procedures and results |

## About this repository

A personal project published as a portfolio, built to explore production concerns: guardrails, LLM failure handling, role-based document access, and measured search quality. It contains no secrets and no production credentials; configuration files and operation records (`docs/deploy.md`) are included to show how deployment works. Pattern-based secret checks are not a complete guarantee.

## License

[MIT](LICENSE)
