# アーキテクチャ

質問は、入力ガード → 資料の検索 → LLM → 出力ガードの順に処理されます（既定の `direct`。`agent` では、検索は LLM が必要なときだけ呼びます）。API の仕様は [api.md](api.md)、環境変数は [configuration.md](configuration.md) にあります。

## 質問はどう処理されるか

`app/agents/graph.py` の LangGraph は、次の順に進みます。

```mermaid
flowchart LR
    start([START]) --> guard_input
    guard_input -->|拒否| finish([END])
    guard_input -->|通過・direct| retrieve
    guard_input -->|通過・agent| agent
    retrieve --> agent
    agent -->|ツール呼び出しあり| tools
    tools -->|検索結果| agent
    agent -->|ツール呼び出しなし| guard_output
    guard_output --> finish
```

- `guard_input` が入力を拒否したときは、LLM もツールも呼ばずに END へ進みます。
- 検索の進め方は `CHAT_RETRIEVAL_MODE` で決まります（[configuration.md](configuration.md) の「検索の進め方（1 回の LLM 呼び出し）」）。
  既定の `direct`（本番の Cloud Run は未設定で、この既定が効く。2026-12-26、gcloud の読み取り、A）では、質問ごとに `retrieve` ノードが先に検索し、回答を作る LLM は 1 回だけ呼びます（上の図の `retrieve`。`CHAT_SMALLTALK_SKIP=on` のときの挨拶・お礼だけの発言は、`retrieve` を飛ばして `agent` へ進みます）。
  ただし、追質問で前の話題に頼るとき（会話の 2 回目以降で、挨拶・お礼でなく、質問が短い〔12 文字未満〕か「それ」「その」などの指示語を含むとき）だけは、`retrieve` の中で検索語を補う短い LLM 呼び出しが、別にもう 1 回入ります（`LLM_QUERY_REWRITE_TIMEOUT_SECONDS`〔既定 3 秒〕まで待ち、失敗・遅延のときは直前の質問を足した検索語にする。`app/agents/graph.py` の `search_query_for`、`app/agents/followup.py`）。
  `agent` は従来の経路で、LLM が検索の要否を決め、必要なら `tools` を呼んで、LLM を 2 回呼びます。`retrieve` ノードは `direct` のときだけグラフに入ります。モック LLM（キーが無いとき）は、資料を検索しないので `agent` です。
- `agent` は Gemini（キーが無ければモック）を呼びます。ツール呼び出しがあれば `tools`（資料の検索）へ進み、結果を持って `agent` に戻ります（`direct` では、`retrieve` の結果を受けた最初の呼び出しで回答し、結果で足りないときだけ `search_documents` を呼び直します）。
- `guard_output` が最終回答を検査して終了します。
- `POST /chat/stream` だけは、`agent` が LLM の応答をチャンクごとに受け（`stream_tokens` が真のとき）、逐次ガードを通した本文をカスタム
  ストリームへ流します。`/chat`（`ainvoke`）の経路は変わりません。ヘッジは「最初のチャンクが届いた試行」を採ります（`hedged_stream`）。

## どこに何があるか

| パス | 役割 |
|---|---|
| `app/main.py` | FastAPI アプリ（CORS、例外ハンドラ） |
| `app/api/routes.py` | `/health`、`/chat`、`/chat/stream`、入力検証、LLM・履歴の保存先のエラーの分類、切断時の取り消し |
| `app/api/ui_stream.py` | `/chat/stream` の応答（AI SDK の UI message stream）の組み立て |
| `app/api/`（そのほか） | `documents.py`（資料の一覧・本文・PDF・ヒーロー画像）、`collections.py`・`classifications.py`（資料グループ・対象・資料種別の一覧）、`threads.py`（会話の一覧・発言・削除）、`graph.py`（入寮規程の関係図。`app/relations/` が規則ベースで計算する実験）。いずれも読み取りが中心で、仕様は [api.md](api.md) |
| `app/history.py` | 会話履歴の保存先（`DB_BACKEND=pg` なら Postgres〔`app/pg.py`・`app/pg_saver.py`〕、空ならメモリ）と、接続の開閉。退役した D1 経路の `app/d1.py`・`app/d1_saver.py` は、pg の経路も使うので消さない（理由は `app/d1.py` の先頭のコメントと、[configuration.md](configuration.md) の「会話履歴の保存先」） |
| `app/agents/graph.py` | LangGraph のグラフ（`build_graph`） |
| `app/agents/llm.py` | LLM のクライアントの生成（`create_llm` ほか）、環境変数で決まる LLM の設定の読み取り、モック LLM |
| `app/agents/prompts.py` | システムプロンプト（`SYSTEM_PROMPT` ほか） |
| `app/agents/guardrails.py` | 入出力ガードレール（[guardrails.md](guardrails.md)） |
| `app/agents/resilience.py` | LLM 呼び出しのヘッジ付き再試行（完了を待つ `hedged_call` と、最初のチャンクを待つ `hedged_stream`） |
| `app/agents/tools.py` | 資料の検索ツール（`search_documents`）。実体は `app/search/vector.py`（Postgres + pgvector の検索。失敗しても別の経路に戻らない） |
| `app/auth.py`・`app/metrics.py`・`app/serve.py`・`app/startup_checks.py` | ログイン（Better Auth の JWT の検証）、チャット 1 回ごとの構造化ログ、本番の起動（`python -m app.serve`。hypercorn・h2c）、起動時の DB の検査 |
| `app/pdf_originals.py`・`app/r2_store.py` | 資料の PDF 原本を探して返す（`PDF_STORE=local` は `storage/pdf/`、`r2` は Cloudflare R2。名前とハッシュが DB と合うものだけ） |
| `app/access.py`・`app/scope.py` | ロール別の資料グループ制御（`ACCESS_MODE`。[configuration.md](configuration.md) の「資料グループのアクセス制御」）。`Scope` は検索できるグループの範囲で、検索は渡し忘れを許さない |
| `app/search/` | 資料の検索。`pipeline.py`（入口。フラグでハイブリッド・リランカー・GraphRAG を重ねる）、`vector.py`（質問の埋め込みと pgvector のコサイン類似度検索、起動時の DB の検査。設計: [search-design.md](search-design.md)）、`keyword.py`（BM25）、`rerank.py`、`graph.py`、`types.py`（`Hit` と `VectorSearchError`） |
| `app/ingestion/` | PDF の取り込み（`python -m app.ingestion`）、埋め込み（`python -m app.ingestion.embed`）、続けて聞く質問の生成（`python -m app.ingestion.suggest`。下の「続けて聞く質問の生成」）、資料の版の読み取り（`revisions.py`。下の「資料の版」）。`corpus.py` は評価の BM25 基準線用。ページは通し番号（`page`）と PDF のページラベル（`page_label`）を分けて持つ（下の「ページの番号とラベル」） |
| `db/` | `migrations/`（SQL を番号順に。`migrate.py` が適用する。`0002` は `chunks.page_label` `page_end_label`）、`seeds/` |
| `frontend/` | チャット画面（Next.js + React + TypeScript）。Cloudflare の Worker `docunavi`（OpenNext）が配信する（FastAPI は配信しない）。E2E もここ |
| `workers/api/` | 認証用の Worker `docunavi-api`（Better Auth。`/api/auth/*`）。検証環境の `docunavi-gcp-auth` も、同じコードを Node で動かす（`src/node.ts`・`Dockerfile.node`） |
| `storage/pdf/<名前>/` | PDF の資料（取り込みの元。検索は Postgres を読む。ディレクトリ名は整理用。Git に入れているのは zahard・cafe・guides。`synthetic-test/` は Git 管理外〔`.gitignore`〕のローカル用の合成資料） |
| `scripts/` | 開発と検査（`dev.sh`・`verify.sh`・`check_docs.py` など）、配備と本番の確認（`preview.sh`・`release.sh`・`prod_*.sh` など）、権限と Job の準備（`setup-*.sh`）、評価の道具（`eval_*.py` など）。`bm25_baseline.py` は、以前アプリが使った BM25（評価の基準線。アプリは使わない） |
| `tests/` | pytest（モックモード固定） |
| `ops/` | 運用・補助のサービス。`read-api/`（Go の読み取り API。未配備。状態は [ops/read-api/README.md](../ops/read-api/README.md)）、`sse-relay/`（Go の SSE 中継）と `sse-fake-upstream/`（その負荷試験用の疑似の上流）、`mcp_search/`（MCP の検索。読み取り専用）と `mcp_probe/`（MCP のつなぎ方の検証用）、`budget_guard/`（予算が上限に届いたら課金を止める）と `budget_guard_disarm/`（その承認トークンの発行）、`r2_key_issuer/`（R2 のキーの発行・取り消し Job）と `r2_wire/`（R2 参照への切り替え Job）、`pg_backup/`（本番 Postgres の `pg_dump` を R2 へ保存する Job。[pg-backup.md](pg-backup.md)）と `monitoring/`（ログベース指標のアラートの定義）、`artifact-registry/`（イメージのクリーンアップポリシー）、`django-saas/`（Django の学習用の試作。製品には入っていない） |
| `docs/` `.claude/` | 文書（`docs/CLAUDE.md` に正本の表。決定の記録は `docs/decisions/`）と、Claude Code 用の規約（`CLAUDE.md` は領域ごと、`.claude/rules/` は領域別の規則、`.claude/skills/` は手順） |

会話履歴は `thread_id` ごとに保持します。DB を設定しない（`DATABASE_URL` が空）ときはプロセス内メモリ（`MemorySaver`）で、再起動で消え、複数ワーカー間では
共有されません。`DB_BACKEND=pg` と `DATABASE_URL` を設定すると Postgres に保存します（`app/history.py`、`app/pg_saver.py`。起動時に接続を開き、終了時に閉じる。
開けないときは、メモリへ切り替えず起動を失敗させる。[configuration.md](configuration.md) の「会話履歴の保存先」）。

### 続けて聞く質問の生成（`suggest`）

- `python -m app.ingestion.suggest` は、既定では確認だけです。`--apply` で実 API を 1 資料 1 回呼び、`documents.suggested_questions` に保存します。PDF が変わった資料だけ作り直します。
- 取り込みの後（`sync`・`queue_worker`）にも、`--if-enabled` つきで呼ばれます。環境変数 `SUGGEST_ENABLED=true` のときだけ動き、1 回の上限は 10 資料・10 回・300 秒、24 時間で 30 資料です。
- 失敗は `documents.suggestions_failure` に残します（列は `db/migrations/0005_suggestion_failures.sql`）。資料の側の失敗は 1 時間・6 時間待って 3 回で諦め、API 全体の障害は実行を止めます。
- PDF が入れ替わって再生成を待つ質問は、検索の SQL が隠します（`SUGGESTED_QUESTIONS_SQL`）。
- **本番:** 2026-11-17 に、全 80 資料の質問を作成済みです。取り込み Job 2 本（`docunavi-ingest-sync`・`docunavi-ingest-queue`）は `SUGGEST_ENABLED=true` です（2026-11-18・2026-11-20・2026-12-26、gcloud の読み取り、A）。`docunavi-ingest-sync` の定期実行は、2026-12-06・12-13・12-20 に成功しています（2026-12-26 に読み取りで確認、A）。**未確認:** Job 経由で質問が作られたか。

### 資料の版（`revisions.csv`）

- 資料の版（`documents.revision`）は、資料群のディレクトリ（R2 なら `<資料群>/`）に並べた `revisions.csv`（`source,revision` の 2 列）から、取り込みが入れます（`revisions.py`）。
- 一覧があれば一覧が正で、載っていない資料は版なしに戻します。一覧が無ければ版に触れません。形が悪い一覧は、何も保存せず終了コード 2 です。版だけの変更は UPDATE 1 本です。
- 列は `db/migrations/0006_document_revision.sql` です。API の資料一覧・資料の詳細と、取り込み（`sync`・`queue_worker`）の SQL が `revision` 列を読み書きするので、**API と取り込み Job の配備より先に適用します**。検証環境（下の「検証環境（AlloyDB Express）」）には 2026-11-19 に、本番には `0008` までを適用済みです（本番は 2026-12-25 の作業の記録）。
- **本番の取り込み Job 2 本は、まだ版を読みません。** イメージが `sha256:ac66b077…` のまま（2026-12-26 に読み取りで確認、A）で、これは `7e5919d` のビルド（2026-11-20、ホストの報告。[deploy.md](deploy.md)）です。版の実装 `147848f` は、その後のコミットです。

## ページの番号とラベル

表紙・目次のある PDF では、何枚目か（通し番号）と、紙面の番号（ラベル）が違うので、チャンクは両方を持ちます（決定: [decisions/0010](decisions/0010-physical-page-number-and-display-label.md)）。

| | 列・項目 | 使い道 |
|---|---|---|
| 通し番号 | `chunks.page`・`page_end`（1 始まり） | PDF を開くリンク（`#page=N`）、評価の根拠ページの照合 |
| 表示ラベル | `chunks.page_label`・`page_end_label`（PDF の `/PageLabels`。「表紙」「i」「1」「A-1」など） | 画面の出典・チャンクの表示だけ |

- 取り込み（`pdf_parser._page_labels`）がラベルを読み、`chunker` がチャンクに付けます。ラベルが無い・壊れた PDF は `NULL`（表示は通し番号）で、取り込みは止まりません。
- 内容のハッシュにラベルは含めません。再取り込みすると、同じハッシュのチャンクも `UPDATE` でラベルが入ります（再埋め込みはしません）。
- 列は `NULL` 可の追加です。**配備は、マイグレーション（`db/migrate.py --apply`）を先に、Cloud Run と取り込みを後に。** 逆だと検索の SQL が列を名指しして 503 になります。本番の DB には、2026-11-15 に 0002 を適用済みです（記録は `9e81776`）。配信中の API と取り込み Job のコードは、ラベルの実装（取り込みの `158e64b`、API の `af7c43d`）を含みます（どちらも、それぞれのビルドのコミット `6184c12` と `7e5919d` の祖先。`git merge-base --is-ancestor`、2026-12-26）。ラベル入りで再取り込みしたかは未確認です。
- 関係図（`app/relations/`）は、ラベルが数字でないページ（表紙・目次）を読みません。

## どこで動くか

本番環境（Cloud Run + Cloudflare Workers〔画面・認証〕+ Cloudflare R2 + Prisma Postgres + Gemini）およびローカル開発環境の構成と通信経路です。いま本番で動いている版は、[deploy.md](deploy.md) の「本番のいま」にあります。
**2026-11-08 から、本番のデータ（資料・チャンク・埋め込み・会話履歴・認証）は、Prisma Postgres（Free・東京。pgvector で検索）に置く。** FastAPI・MCP・取り込み／履歴削除の Job は `DATABASE_URL` で直接つなぐ。認証は、Worker `docunavi-api`（Better Auth）が Hyperdrive 経由で同じ Postgres を使う。
バックアップは、R2 への週 1 回の `pg_dump` です（[pg-backup.md](pg-backup.md)）。
本番の Cloud Run には `GOOGLE_GENAI_USE_VERTEXAI` の設定が無く（2026-12-26、gcloud の読み取り、A。2026-10-31 と 2026-11-20 の確認でも同じ）、回答を作る LLM は API キーの経路です。
一方、埋め込みは、API と取り込み Job 2 本の環境変数に `EMBEDDING_USE_VERTEXAI=true` があり（2026-12-26、gcloud の読み取り、A）、Vertex AI（ADC）を呼ぶ設定です。実際に Vertex AI で動いているか（Cloud Run のサービスアカウントの権限）は未確認です（[configuration.md](configuration.md) の「埋め込みを Vertex AI で呼ぶ」）。
ローカルの実 API の確認は、無料の Gemini Developer キーだけで行います（2026-11-15 の決定。[.claude/rules/dev-environment.md](../.claude/rules/dev-environment.md)）。LiteLLM などの LLM ゲートウェイは通っていません
（LiteLLM gateway is removed and no longer used.）。Gemini CLI is not part of the docunavi runtime。

```mermaid
flowchart TB
    browser["ブラウザー"]

    subgraph cfweb["Cloudflare Workers（本番フロントエンド）"]
        frontend["Next.js（frontend/）<br/>https://docunavi.starlight-tree.workers.dev"]
    end

    subgraph gcp["GCP Cloud Run（本番バックエンド）"]
        sserelay["docunavi-sse-relay<br/>Go SSE 中継（:8080）"]
        api_prod["docunavi<br/>FastAPI + LangGraph（h2c）"]
        mcp["docunavi-mcp<br/>MCP 検索ツール"]
        jobs["Cloud Run Jobs<br/>history-cleanup / ingest-sync / ingest-queue / pg-backup"]
    end

    subgraph host["ローカル開発環境"]
        subgraph compose["docker compose（ホストで起動する補助の経路）"]
            c_front["frontend :3010<br/>（Next.js dev）"]
            c_api["docunavi-api<br/>（FastAPI。DB につながず、モックモード）"]
        end
        subgraph devc["開発コンテナ（devcontainer）"]
            dev_app["scripts/dev.sh<br/>画面 :3000 / API :8000 / 認証の Worker :8787"]
            venv[".venv（uvicorn :8000 / pytest）"]
            dev_tools["Claude Code<br/>Playwright"]
        end
        c_db["docunavi-db<br/>（開発用の Postgres + pgvector。開発コンテナと一緒に起動）"]
    end

    subgraph cfauth["Cloudflare（認証用 Worker）"]
        authworker["Worker docunavi-api<br/>Better Auth（/api/auth/*）<br/>Hyperdrive 経由で Postgres へ"]
    end

    subgraph data["データ（Prisma Postgres）"]
        pg["Postgres + pgvector<br/>documents / chunks / 履歴 / 認証"]
    end

    subgraph cloudflare["Cloudflare R2（原本ストレージ）"]
        r2["docunavi-documents<br/>PDF 原本"]
    end

    subgraph llm["LLM（モデル生成・埋め込み）"]
        gemini["Gemini API（キー）<br/>主: gemini-3.1-flash-lite（コード既定）<br/>副: gemini-3.5-flash-lite<br/>埋め込み: gemini-embedding-2（ローカル開発と docunavi-mcp）"]
        vertex["Vertex AI（ADC）<br/>docunavi の質問の埋め込み: gemini-embedding-2<br/>（EMBEDDING_USE_VERTEXAI=true の設定。実動作は未確認）"]
    end

    %% 本番の通信経路
    browser -->|画面表示| frontend
    browser -->|POST /chat/stream| sserelay
    sserelay -->|h2c 中継| api_prod
    browser -->|GET /documents, POST /chat 等| api_prod
    browser -.->|Google ログイン<br/>（画面の Worker が /api/auth/* を中継）| authworker

    api_prod -->|DATABASE_URL| pg
    api_prod -->|JWKS 取得| authworker
    api_prod -->|原本取得| r2
    api_prod -->|推論| gemini
    api_prod -->|質問の埋め込み| vertex

    authworker --> pg
    mcp -->|検索クエリ| pg
    mcp -->|質問の埋め込み| gemini
    jobs -->|定期バッチ| pg
    jobs -->|取り込み| r2

    %% 開発時の通信経路
    browser -.->|開発時| dev_app
    dev_app -.->|履歴・認証・検索| c_db
    browser -.->|開発時（補助）| c_front
    c_front -.->|rewrites| c_api
    devc -.-> gemini
```

- 本番環境では、Cloud Run 上で複数のサービス（FastAPI 本体、Go SSE 中継、MCP 検索、各種バッチ Job）と Cloudflare の Worker `docunavi` 上の Next.js 画面が稼働し、Cloudflare の認証用 Worker（Better Auth）、Prisma Postgres（資料・チャンク・履歴・認証）、Cloudflare R2（PDF 原本・バックアップ）、Gemini API（回答の生成。キーの経路。主: gemini-3.1-flash-lite〔コード既定〕、副: gemini-3.5-flash-lite）、Vertex AI（docunavi の質問の埋め込み: gemini-embedding-2。`EMBEDDING_USE_VERTEXAI=true`、ADC。上の説明のとおり実動作は未確認）と連携しています（デプロイ実績と運用手順は [deploy.md](deploy.md)）。
- ローカル開発でのアプリ実行は 3 通りです。ふだん使うのは、ローカルの Postgres と認証までそろえる標準構成（`scripts/dev.sh`。Worker・API・画面を、開発コンテナの中のプロセスとして起動する。画面は 3000 番。本番の DB には接続しない。
  [development.md](development.md) の「ローカルの標準構成」）です。ほかに、開発コンテナの `.venv` での `uvicorn`（8000 番）と、ホストでの `docker compose up`（`docunavi-api`。DB につながず、モックモードで動く。ポートは公開せず、`docunavi-frontend`（next dev）のホストの 3010 番経由で使う。
  API を直接見るのは `docker-compose.api-port.yml` を重ねたときだけで、ホストの 8010 番）があります。開発コンテナには Docker が無いので、compose はホスト側で実行します。
  開発コンテナ自体も Compose ベースで（`.devcontainer/docker-compose.yml`）、開くと、開発用の DB（`db`。`docker-compose.pg.yml`）だけが一緒に起動します（2026-12-29 から。`api` `frontend` は起動しません。
  [.devcontainer/README.md](../.devcontainer/README.md) の「開発コンテナの構成（Compose）」）。
- 検索（`chunks`）と会話履歴は、同じ Postgres（`DB_BACKEND=pg` と `DATABASE_URL`）です。本物の LLM では `DATABASE_URL` と `GEMINI_API_KEY` が必須で、
  無いとモックモード（キー未設定）か、起動の失敗になります（[search-design.md](search-design.md)）。
- 秘密情報の置き場所は、実行時の環境変数だけです。値は文書にも画像にも書きません。
  - `GEMINI_API_KEY`、`DATABASE_URL`: ホストのリポジトリ直下の `.env`（Git 管理外。雛形は `.env.example`）。compose が `env_file` で渡します。本番では Secret Manager を利用します。
  - `NEXT_PUBLIC_AUTH_ENABLED`、`NEXT_PUBLIC_AUTH_BASE_URL`: 画面（Worker `docunavi`）のビルド時に渡す公開用の値で、秘密ではありません。Cloud Run のイメージには入りません。
  - gh の読み取り専用トークン: 開発コンテナの名前付きボリューム（`~/.gh-config`）。gcloud のログイン情報も、2026-10-21 から名前付きボリュームに残り、再ビルドでは消えません（[.devcontainer/README.md](../.devcontainer/README.md)）。

## 検証環境（AlloyDB Express）

**テストと検証のための別スタック `docunavi-gcp-*` です。** PostgreSQL 互換の AlloyDB Express と、本番とは異なる認証サービス・接続構成（Private Service Connect、SSE の中継なし）で、アプリが動くことを確かめます。本番（上の「どこで動くか」。Prisma Postgres）とは独立していて、本番は変わりません。

- **位置づけ:** この構成を本番に採用するかは未決定です。本番データの継続的な同期も、自動のフェイルオーバーも作っていません（データはダミーで、ローカルを正本に、同じマイグレーションと投入手順で反映します）。待機系（パッシブ）ではなく、検証環境として読んでください。
- **構成:** 画面の Worker `docunavi-gcp-web`、認証の Cloud Run `docunavi-gcp-auth`（Better Auth。画面の Worker が `/api/auth/*` を中継）、API の Cloud Run `docunavi-gcp`（FastAPI + LangGraph）、DB は AlloyDB Express（東京、Private Service Connect のみ。マイグレーション 0001〜0006。0006 は 2026-11-19 に適用。0007 以降を適用した記録は無く、未確認）。接続は TLS（`verify-ca`）で、ユーザーは用途ごとに分けています。
- **SSE:** Go の中継を通さず、ブラウザーが API に直接つなぎます。Cloud Run を HTTP/2（h2c）にしたうえで、次を確認しました（2026-11-17）。
  - 逐次配信: 1.6 秒の応答が、7 個のチャンクに分かれて届く。
  - 切断: クライアントを切ると、LLM 呼び出しが取り消される（HTTP/1.1 のままだと、最後まで走る。本番 `docunavi` と同じ設定が要る）。
- **起動:** 20 分あけたあとの最初のアクセスでも、DB の応答は 0.3 秒ほどで、再開の遅れは見られませんでした。
- **未検証・制限:** PSC と AlloyDB の課金は Console での確認待ちです。クレジットの期限後に費用が変わるため、この構成を続けるかは別に判断します。アクセス制御は、`ACCESS_MODE` が `off`、`MEMBERSHIP_MODE` が `enforce`（`app_members` にいる人だけが使える）です（2026-11-18 に `docunavi-gcp-00004-dtp` で確認。いまの版では未確認）。
- **データ:** ダミー資料に、埋め込みと、74 資料分のおすすめ質問（`gemini-3.1-flash-lite`）を付けてあります（2026-11-18、Cloud Run Job `docunavi-gcp-ingest`、A）。経路は Vertex AI（`EMBEDDING_USE_VERTEXAI=true`、`global`、ADC）です。Job の `--args` は、投入後も `suggest --apply` のままです。
- **認証の Node 版:** `Dockerfile.node` の実起動と、`/api/auth/jwks` が鍵を返すこと（DB に届く）を、2026-11-21 の配備で確かめました。
- **配備の手順:** [alloydb-test-env.md](alloydb-test-env.md) の「作り直す順序」。

いまの版:

| 部品 | いまの版 | 戻し先 | 確かめた日 |
|---|---|---|---|
| API `docunavi-gcp` | `docunavi-gcp-00009-mxt`（イメージ `docunavi:edc80aa-synth`） | 記録なし。記録にある前の版は `docunavi-gcp-00007-mzw`（`402f3ed`、2026-11-19）で、`00007` から `00009` へ替えた記録は無い | 2026-12-26（gcloud の読み取り、A） |
| 認証 `docunavi-gcp-auth` | `docunavi-gcp-auth-00002-sad`（イメージ `docunavi-gcp-auth:c60c509`、2026-11-21 に配備） | `docunavi-gcp-auth-00001-rvj`（`8f16111`） | 2026-12-26（gcloud の読み取り、A） |
| 画面 `docunavi-gcp-web` | `edc80aa` の `frontend/`（Version ID `fa495a69-82bb-46a2-9e32-bba5a5fc3375`、2026-11-20 に配備） | Version ID `88af04d6-a4cc-4202-b499-6c1697b5e158`（`2da7f13`） | 2026-11-21（ホストの報告） |

未確認:

- いまの画面のログイン後の表示と、PDF ビューア（連続スクロール）の見た目。ログイン後の画面を利用者が見たのは、2026-11-18 の版だけ（会話の時刻表示、A）。
- 認証を更新したあとの、ログインの操作。
- `db/seeds/classification.sql`（手で流す種）が、検証 DB に適用済みか。

```mermaid
flowchart LR
    B["ブラウザー"] --> W["Cloudflare Worker<br/>docunavi-gcp-web"]
    W -->|"/api/auth/*"| AU["Cloud Run<br/>docunavi-gcp-auth"]
    B -->|"/chat ほか（SSE も直接）"| A["Cloud Run<br/>docunavi-gcp（h2c）"]
    A --> G["Gemini"]
    A -->|PSC| DB[("AlloyDB Express")]
    AU -->|PSC| DB
```

## ログインの流れ

2026-11-08 から、認証は Better Auth（認証用 Worker `docunavi-api` の `/api/auth/*`。Google ログイン、15 分の JWT、JWKS）です。それ以前の認証の流れは Git の履歴にあります。

`AUTH_MODE=required` のときの流れです（仕様は [configuration.md](configuration.md) の「ログイン（認証）」）。ブラウザーが Better Auth でログインして
アクセストークン（JWT）を受け取り、API にはそのトークンだけを送ります。バックエンドは、Better Auth が公開する鍵（`{AUTH_BASE_URL}/api/auth/jwks`）で署名を検証します。
`/api/auth/*` は、画面の Worker `docunavi` が認証用 Worker へ中継するので、Cookie は画面と同じオリジンに置かれます。PDF も、画面の Worker の `/api/documents/{id}/file` が、その Cookie から取った JWT で Cloud Run の API を呼んで中継します（PDF を取る側（以前は iframe、2026-11-19 から PDF.js）は Authorization を送れないため。保存名を資料名にできる。[ADR 0013](decisions/0013-pdf-via-same-origin-relay.md)）。画面は PDF を PDF.js（`pdfjs-dist`）で描き、日本語の CMap などは同じオリジンの `/pdfjs/` から読みます（[ADR 0014](decisions/0014-pdfjs-viewer.md)）。どちらも本番に配備済みです（画面の Worker の `deploy.yml` の実行が成功。2026-12-26 に読み取りで確認、A。版は [deploy.md](deploy.md) の「本番のいま」）。本番の画面で PDF が動くことは、`6184c12` の前の版で確かめました（2026-12-25 の作業の記録）。**未確認:** 本番での Cookie・保存名・`#page=N` の動作。

```mermaid
sequenceDiagram
    participant B as ブラウザー（frontend）
    participant W as 認証用 Worker（Better Auth）
    participant G as Google
    participant A as バックエンド（FastAPI）

    B->>W: Google でログイン（画面の Worker が中継）
    W->>G: 認証
    G-->>W: 本人確認の結果
    W-->>B: セッション → アクセストークン（JWT）
    B->>A: POST /chat/stream<br/>Authorization: Bearer トークン
    A->>W: JWKS の公開鍵（起動時に取得。10 分ごとに更新）
    A->>A: 署名・exp・iss・aud・sub を検証
    A-->>B: 回答（履歴のキーは「sub:thread_id」）
```

- **信頼の境界。** バックエンドが信じるのは、検証に通ったトークンの `sub` だけです。クライアントが送る `thread_id` や、画面の状態は信じません。
- **秘密と公開の区別。** 画面に渡すのは認証の有効化フラグと認証のオリジンだけです（公開してよい値）。Gemini のキーと DB の接続文字列は、バックエンドの環境変数にだけあります。
- **401 のとき。** 画面は、トークンの更新を 1 回試し、だめならログインを促す固定の文を出します。ログイン前の画面（`?tab=documents` など）は、ログイン後に元へ戻ります。
- **確認の状況。** Better Auth での確認は、2026-11-08 の本番の移行時のもので、この文書では独立に確かめていません。2026-12-25 の作業の記録でも、本番の画面でログインが動きました（`6184c12` の前の版。[deploy.md](deploy.md) の「本番のいま」）。

## 画面はどう配信されるか

画面（`frontend/`、Next.js）は Cloudflare の Worker `docunavi`（OpenNext）が配信します。FastAPI は画面を配信せず、API だけを持ちます（2026-10-24 に、Vite の画面の配信を外した）。
ブラウザーは、Worker の画面から API を呼ぶ別オリジンの構成なので、API は `CORS_ORIGINS` に画面のオリジンを持ちます。
Cloud Run の `/` は 404 です。ローカルの開発では、Next.js の開発サーバーが `next.config.ts` の rewrites で API を同じオリジンに見せます。構成の決定は [target-architecture.md](target-architecture.md) です。
本番への画面（と、認証用の Worker `docunavi-api`）のデプロイは、`main` へのプッシュでは行われません。ユーザーが GitHub の Actions で手動の `.github/workflows/deploy.yml`（`workflow_dispatch` だけ）を実行して出ます。
Environment「production」の必須レビュアーは 2026-11-15 に外してあり（`cb0480b`。許可するブランチは `main` だけ。`deploy.yml` 冒頭のコメントで確認、2026-11-20）、**GitHub 側に技術的な承認の関門は無い**ので、起動の前に、対象のコミットと `frontend/` `workers/` の変更の有無を示して、利用者の明示の承認を得る運用です（[deploy.md](deploy.md)、ルートの CLAUDE.md の「Git」の「CI」）。

## ガードレールはどう働くか

ルールベース（LLM を使わない）で、入力は拒否と伏せ字、出力は `SYSTEM_PROMPT` の漏洩の検査（ストリーミング中は逐次）を行います。
典型的な手口を安く弾くためのもので、プロンプトインジェクションを完全に防ぐものではありません。詳細は [guardrails.md](guardrails.md) です。
