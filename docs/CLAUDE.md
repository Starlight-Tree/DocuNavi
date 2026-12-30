# docs/ (documents)

Project-wide rules: root [CLAUDE.md](../CLAUDE.md). Entry points: the "Documentation" table in [README.md](../README.md), and the index of all documents with their status, [README.md](README.md). When adding a document or changing its status, update the index too.

## Canonical documents

| To learn | Document |
|---|---|
| Current architecture, flow, environments | [architecture.md](architecture.md) |
| Features, conditions and limits per user operation | [features.md](features.md) (production verification status is canonical in [roadmap.md](roadmap.md) and each document's 「未確認」) |
| Future direction and adoption conditions | [target-architecture.md](target-architecture.md) (not an implementation contract) |
| Order and status (done, waiting) | [roadmap.md](roadmap.md) (**no design detail**) |
| Key decisions and their reasons | [decisions/](decisions/README.md) (one file each) |
| API spec | [api.md](api.md). Env vars and LLM behavior: [configuration.md](configuration.md) |
| Search design | [search-design.md](search-design.md). Guardrails: [guardrails.md](guardrails.md) |
| Development and environments | [development.md](development.md). Tests and CI: [testing.md](testing.md). Deployment and production operations: [deploy.md](deploy.md) |
| Production Postgres backup and restore check; notes from the removed AlloyDB Express test environment | [pg-backup.md](pg-backup.md), [alloydb-test-env.md](alloydb-test-env.md) (deleted 2026-12-31; kept as reference for moving production to AlloyDB Express) |
| Per-project separation of permissions and credentials (GCP, Infisical, MCP) | [access-separation.md](access-separation.md) (secret storage and expiry policy: [.claude/rules/secrets.md](../.claude/rules/secrets.md)) |
| Per-area design and procedures | `access-control-plan.md` `ingestion-stage4-design.md` `r2-*.md` `go-architecture-plan.md` `mcp-tool-design.md` |
| Hero image generation design; Git history rewrite and old-hash mapping | [image-generation-design.md](image-generation-design.md) (the image-generation Job lives in the JobNavi, formerly 星庭ジョブ, repository: [.claude/rules/dev-environment.md](../.claude/rules/dev-environment.md)), [history-rewrite.md](history-rewrite.md) |
| UI backlog, UX research | [backlog.md](backlog.md), [ux-research.md](ux-research.md) |

Area rules: each area's `CLAUDE.md` (`app/` `frontend/` `evals/` `tests/` `workers/api/` `ops/django-saas/` `ops/sse-relay/`). Path-scoped rules: `.claude/rules/` ([docs.md](../.claude/rules/docs.md) loads when touching `docs/**`). The code-layout table is in architecture.md.

## Writing rules

- **Separate fact from unverified.** Never write "verified" (確認済み) for what was not verified. A measurement carries its date, number of questions, number of runs and evidence grade (A: real device or measured / B: official docs / C: third-party article / 不明).
- **Date it.** Status and numbers change; write e.g. 「2026-11-01 に確認」.
- **Keep current-state documents (`roadmap.md`, `architecture.md`, `deploy.md`, ...) current.** Fix or delete stale text. Detailed history of finished work and duplicate records may be deleted (the history is in Git). Create no new document just to keep history.
- **Before deleting, look for references.** `grep` other documents, code comments and `.claude/rules/` for the section or item number (①–⑧ and 段階 0–5 in `roadmap.md`). Numbers are referenced, so keep the number even when the item goes. Measurement results that other documents rely on: move them or leave a summary before deleting.
- **No design detail in the roadmap.** Put design and measurement records in another document and link from the roadmap row.
- **Record key design decisions in decisions/.** Before deleting a decision and its reasons, keep them as one file per decision. To change a decision, never rewrite the old file's decision, reasons or numbers: supersede it with a new file (only in `decisions/` is the history canonical). Tidying the writing (shorten, reorder) is fine.
- **When moving or renaming a document, fix every link.** Find references in documents, code paths and comments with `grep -rn "<file name>" . --include='*.md' --include='*.py' --include='*.ts*' --include='*.yml'`.
- **No secrets.** Never write real keys, tokens, connection URLs or `.env` contents (not even the `AIza…` form). Check registered terms with `scripts/check-sensitive-terms.sh`.
- State whether an image or diagram shows real data. Never write "verified" for a competitor screen not checked on the real thing (`.claude/rules/ui-review.md`).
- Docs-only changes need no tests. Do check for broken links.
