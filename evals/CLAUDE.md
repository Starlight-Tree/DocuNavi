# evals/ (search and answer evaluation)

Project-wide rules: root [CLAUDE.md](../CLAUDE.md). Tools, metrics and measurement history: [README.md](README.md). This file covers only what is easy to confuse.

## corpora vs fixtures

| Location | In the app's search? | In evaluation |
|---|---|---|
| `corpora/<name>/` (`cafe` `guides`) | Yes. The same PDFs also sit in `storage/pdf/<same name>/` (a test checks they match) | `--app` reads every `corpora/*/questions.yaml` |
| `fixtures/<name>/` (`exact` `menu` `gym` `two_column`, ...) | **No.** Never put in `storage/pdf/` or the production DB | Measured one at a time with `--corpus evals/fixtures/<name>` |

- When adding or rebuilding PDFs or questions in `corpora/`, make the copy in `storage/pdf/` identical. `--app` stops when a PDF is missing from `storage/pdf/`.
- Material not meant for the app's search goes in `fixtures/`, not `corpora/`.
- `storage/pdf/zahard/` is built by `make_pdf.py` in `fixtures/zahard_pdf/`. Its questions: `evals/questions.yaml`.
- `cache/` is untracked (embeddings made with the real API). Never commit it.

## synth/ (bulk generation of fictional test documents)

- Not in the app's search by default. But a production read on 2026-11-09 showed `synthetic-test` assigned to the `default` role ([decisions/0002](../docs/decisions/0002-role-based-collection-access.md)); the current assignment is unverified.
- Output goes to `synth/out/` (untracked), never to `corpora/` or `fixtures/`. Copy to `storage/pdf/synthetic-test/` (untracked) only to open PDFs in the local UI (`synth/README.md`).
- GPU and paid steps need approval (`synth/README.md`, `synth/gpu/README.md`).

## PDF assumptions

- Each question's `evidence` was written from how the PDF looks. If it is missing from the extracted text, the run stops with exit code 2 unless `--allow-missing-evidence` is given (never silently disabled).
- Never change the expected values (`expected_doc_ids`, `evidence`) of approved questions. If PDF generation or extraction drifts, report the drift; do not edit the questions.
- Build PDFs so the same input gives the same bytes (`source/make_pdf*.py`). After rebuilding, check the PDF-to-question mapping with `pytest tests/test_eval_retrieval.py`.

## Question ID prefixes

`--app` reads every evaluation set and **stops when IDs collide**, since results could no longer be matched (`tests/test_eval_retrieval.py::test_app_mode_rejects_ids_shared_between_question_sets`). A new set takes a prefix not listed here and adds a row.

| Prefix | Evaluation set |
|---|---|
| `q` | `questions.yaml` (ザーハード) |
| `c` | `corpora/cafe` |
| `a` `t` | `corpora/guides` |
| `e` | `fixtures/exact` (`e001`-`e050`) |
| `m` `p` `x` | `fixtures/menu` |
| `xc` `xs` `xg` | `fixtures/cross_collection` `cross_collection_short` `gym` |
| `h` | `fixtures/two_column` |
| `gr` | `fixtures/graph_rules` (`gr001`-`gr022`; GraphRAG evaluation only; `python -m scripts.eval_graph`) |
| `gx` | `fixtures/graph_rules_ext` (`gx001`-`gx062`; GraphRAG evaluation only, with more distant and three-article references; `python -m scripts.eval_graph --set graph_rules_ext`). Never change the questions, plan or results of the first set `graph_rules` |
| `n` | `answers/questions_research.yaml` |
| `gc` | `golden/chat_golden.yaml` (golden set for the whole graph, `gc01`-`gc15`; not a search set, `--app` does not read it; `evals/golden/README.md`) |
| `pf` | `promptfoo/promptfooconfig.yaml` (Promptfoo trial conversations, `pf01`-`pf17`; `--app` does not read it; `evals/promptfoo/README.md`) |

Use no new ID starting with `x`: `fixtures/menu` has `x001`-`x004`.

## Real API and result files

- Two kinds of run call the real API (any new LLM-calling evaluation is treated the same). Before starting, show the question text, number of calls and estimated cost, and get approval. Procedure: `.claude/skills/search-eval/SKILL.md`.
  - Embedding questions and documents: `scripts/eval_vector.py embed-queries`, `scripts/eval_pipeline.py embed`, `scripts/eval_graph.py embed` (each only with `--apply`; no LLM call).
  - Whole-graph evaluation: `evals/golden/runner.py` and `evals/promptfoo/`, which uses it. Calls the LLM and embeddings; needs `GOLDEN_REAL=1` and Vertex AI (conditions at the top of `evals/golden/README.md`).
- Never overwrite existing measurement files in `results/`; rerun with `--out` under another name. Exceptions: `baseline_bm25_*_current*.json` and `baseline_bm25_menu*.json`, which regression detection reads (README 「更新のしかた」). Some files are kept as records (README 「ザーハードが .txt だった時代の実測」).
- Report evaluation numbers with the number of questions, top-k and configuration. Never call numbers from an unverified configuration "measured" (実測).
