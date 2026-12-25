# 設定と LLM 呼び出しの挙動

環境変数の一覧と、LLM の遅延・失敗・クライアントの切断への対処をまとめています。雛形は [`.env.example`](../.env.example) です。

## 環境変数

| 環境変数 | 既定値 | 説明 |
|---|---|---|
| `GEMINI_API_KEY` | （空） | 空または `your_api_key_here` のときはモックモード（資料を検索せず、固定の返答）。本物の LLM では、質問の埋め込み（資料の検索）にも使う。Vertex AI で LLM を使う場合も、埋め込みのために要る |
| `GOOGLE_GENAI_USE_VERTEXAI` | （空） | `true` で、回答を作る LLM を Vertex AI で呼ぶ。キー不要で ADC（Cloud Run ならサービスアカウント）で認証し、キーの有無にかかわらずモックにならない。**ローカルの実 API の確認・測定では使わない**（無料の Gemini Developer キーだけ。2026-11-15 の決定。[dev-environment.md](../.claude/rules/dev-environment.md)・[development.md](development.md) の「LLM のモードと Gemini キー」）。**本番の Cloud Run には設定が無い**（配信中のリビジョンの環境変数、2026-11-20、gcloud の読み取り、A） |
| `GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_LOCATION` | （空） | Vertex AI 利用時のプロジェクトとロケーション。未設定なら SDK が ADC やメタデータサーバーから解決する |
| `EMBEDDING_USE_VERTEXAI` | （空） | `true` で、埋め込み（取り込みと質問の両方。`gemini-embedding-2`・768 次元のまま）を Vertex AI で呼ぶ。ADC 認証でキーは使わず、有料キーへの切り替えも無い。`GOOGLE_GENAI_USE_VERTEXAI` とは独立。**コードの既定は空 = API キー**。**本番の Cloud Run（配信中のリビジョン）と取り込み Job 2 本は `true`**（2026-11-20、gcloud の読み取り、A）。ローカルでは使わない（無料の Gemini Developer キーだけ。2026-11-15 の決定。[dev-environment.md](../.claude/rules/dev-environment.md)。例外は、2026-11-20 に利用者が明示して承認した埋め込みの 1 回だけの実行で、リポジトリに記録は無い。下の「埋め込みを Vertex AI で呼ぶ」） |
| `EMBEDDING_VERTEX_LOCATION` | `global` | 上の Vertex AI のロケーション。`gemini-embedding-2` は global・us・eu で提供 |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | モデル名の上書き（Vertex AI はリージョンごとに提供モデルが違う） |
| `GEMINI_FALLBACK_MODEL` | （空） | 主モデルの試行が一時的な失敗で尽きたときだけ、このモデルで 1 回試す（下の「主モデルが落ちたとき」）。空なら使わない。**本番では 2026-10-21 から `gemini-3.5-flash-lite` で有効** |
| `GEMINI_FALLBACK_HOLD_SECONDS` | `60` | フォールバックに切り替えたあとの何秒間、主モデルを飛ばして最初からフォールバックを呼ぶか。`0` で無効。不正値・負数は既定値に戻る |
| `GEMINI_API_KEY_PAID` | （空） | 有料キー（予算ガード付きのプロジェクトのキー）。空なら使わない。無料キーが 429 で尽きたときだけ、同じモデルを有料キーで 1 回試す（下の「無料キーが 429 のとき」）。LLM と質問の埋め込みの両方に効く。Vertex AI では使わない |
| `GEMINI_KEY_SWITCH_HOLD_SECONDS` | `60` | 有料キーへ切り替えたあとの何秒間、最初から有料キーで呼ぶか。`0` で無効。不正値・負数は既定値に戻る |
| `CORS_ORIGINS` | `*` | 許可するオリジン（カンマ区切り） |
| `LLM_TIMEOUT_SECONDS` | `60` | 1 回の `/chat`・`/chat/stream` で LLM を待つ上限秒数（ヘッジ・再試行を含む全体。切断したらその時点で取り消す）。不正値は既定値に戻る |
| `LLM_HEDGE_DELAY_SECONDS` | `8` | LLM がこの秒数たっても応答しなければ、追加の試行を投げる（下の「LLM の遅延・失敗への対処」）。`0` でヘッジを無効にする。小さくしすぎると、毎回 `LLM_MAX_ATTEMPTS` 本をほぼ同時に投げる |
| `LLM_ATTEMPT_TIMEOUT_SECONDS` | `30`（ヘッジなしは `15`） | LLM への 1 回の試行を待つ上限秒数（接続・送信・受信の段階ごと） |
| `LLM_MAX_ATTEMPTS` | `3` | 1 回の LLM 呼び出しで投げる試行の最大数（最初の 1 回を含む）。`1` で追加・再試行なし |
| `CHAT_RETRIEVAL_MODE` | `direct` | 検索の進め方（下の「検索の進め方」）。`direct` は、質問ごとにアプリが先に検索し、LLM を 1 回呼んで回答させる。`agent` は従来の、LLM が検索を決める 2 回呼び出し（再ビルドなしで戻せる）。本物の Gemini にだけ効く。知らない値は既定に戻る |
| `CHAT_SMALLTALK_SKIP` | （空 = off） | `on` で、挨拶・お礼だけの発言（`app/agents/smalltalk.py` の閉じた一覧に全体が一致したものだけ）のとき、検索を飛ばして専用のプロンプトで答える（`direct` のみ）。**既定は off。回答の質を実 API で確かめてから on にする（2026-11-08 時点で未確認）** |
| `LLM_FIRST_CHUNK_DEADLINE_SECONDS` | `20` | LLM の 1 回の呼び出しで、最初のチャンクを待つ総時間の上限（ヘッジ・再試行・フォールバックを含む）。超えたら全ての試行を取り消して 504。`0` で上限なし。**20 秒は実測した値ではなく暫定値** |
| `LLM_MAX_SEARCHES` | `2` | 1 回の質問で検索できる最大回数（`direct` の最初の検索を含む。再検索は 1 回まで）。超えて求められたら、ツール呼び出しを外し、本文があればそれを、無ければ固定の回答にする。これが無いと、ツールを呼び続けるモデルは `LLM_TIMEOUT_SECONDS` まで検索を繰り返す（2026-11-05 にローカルの偽 LLM で確認） |
| `LLM_EARLY_FALLBACK` | 有効 | `GEMINI_FALLBACK_MODEL` があるとき、主モデルの試行が一時的な失敗（5xx・接続）で終わったら、主モデルを投げ直さず、すぐフォールバックを投げる。`0`・`off`・`false` で、従来の「主モデルを `LLM_MAX_ATTEMPTS` 本まで再試行してから」に戻る。429 には効かない |
| `LLM_QUERY_REWRITE_TIMEOUT_SECONDS` | `3` | 追質問の検索語の補完（LLM の短い 1 回）を待つ上限。超えたら前の質問を足した検索語にする（2026-11-09 に 6 から変更。実測の補完 11 回の最大は 1.37 秒） |
| `CHAT_ANSWER_BACKEND` | `gemini` | 回答の生成だけを切り替える試験用の設定。`workers_ai` で Cloudflare Workers AI に切り替える（下の「回答だけ Workers AI に切り替える（試験）」）。不正な値は起動を失敗させる。**本番では設定しない** |
| `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_API_TOKEN` | （空） | `CHAT_ANSWER_BACKEND=workers_ai` のとき必須（Workers AI の権限だけのトークン）。値はログ・応答に出さない |
| `WORKERS_AI_DAILY_NEURON_BUDGET` | `8000` | Workers AI の 1 日の予算（Neurons。UTC の日ごと・このプロセスの分だけ）。Free の無料枠 10,000 を超える値は 10,000 にする。達したら Cloudflare へ送らず止める |
| `WORKERS_AI_MAX_TOKENS` | `1500` | Workers AI の 1 回の回答の最大トークン数 |
| `WORKERS_AI_THINKING` | `default` | `off` で `chat_template_kwargs.enable_thinking=false` を送る（このモデルが受け付けるかは未確認）。それ以外は何も送らない |
| `GEMINI_THINKING_LEVEL` | （空） | 主モデルの `thinking_level`（`minimal`・`low`・`medium`・`high`）。空ならモデルの既定（送らない）。追質問の検索語の補完（待つ上限が短い）には渡さない。対応するモデルと値は未確認。不正値は無視する |
| `GEMINI_FALLBACK_THINKING_LEVEL` | （空） | フォールバックのモデルの `thinking_level`。主モデルとは別の変数 |
| `DB_BACKEND` | `d1` | DB の置き場。`pg`（Postgres。`app/pg.py`、検索は pgvector。**本番は 2026-11-08 から `pg`**）か、`d1`（廃止した旧経路。コードの既定とテストの偽 Worker のために残してあり、本番の D1 は無い。`d1` のときだけ `D1_API_URL` `D1_API_TOKEN` を使う）。`pg` のときは `DATABASE_URL` を使う。**本番の配信中のリビジョンは `DB_BACKEND=pg` を環境変数で明示している**（2026-11-20、gcloud の読み取り、A）。スキーマは `db/migrations/` |
| `DATABASE_URL` | （空） | `DB_BACKEND=pg` のときの Postgres の接続文字列（アプリはプール側、取り込みの CLI は直接のホスト）。**秘密情報**なので、コミットせず、ログにも出さない |
| `DATABASE_POOL_MAX_SIZE` | `3` | `DB_BACKEND=pg` のとき、1 プロセスの接続プールの上限（1 以上の整数。空は既定。不正な値は起動を失敗させる）。Cloud Run は、最大インスタンス数 × この値 + 同じ DB を使う Job・サービスの接続が、DB の上限（Prisma Free のプール側は 10）に収まるようにする。取り込みなどの CLI は、この値に関係なく 1 接続 |
| `PDF_STORE` | `local` | PDF 原本の置き場（`app/pdf_originals.py`）。`local` は `storage/pdf/`、`r2` は Cloudflare R2。`r2` で R2 を読めないときは、ローカルへは切り替えず 503 の固定文。**本番は `r2`**（配信中のリビジョンの環境変数、2026-11-20、gcloud の読み取り、A）。`GET /documents/{id}/chunks` の `original_pdf` は、取り込み側が DB に記録した確認（`documents.original_verified_at`。`python -m app.r2_store verify --record`）があれば R2 に聞かず、無いときだけその場で確かめる（`r2` では、照合結果をプロセス内にも控える。`app/pdf_originals.py` の `original_available`。環境変数は無く、定数。詳細は [api.md](api.md)） |
| `R2_ACCOUNT_ID` / `R2_BUCKET` / `R2_CREDENTIALS_FILE` | （空） | R2 を読むときに要る（`PDF_STORE=r2` の API、取り込み Job、`python -m app.r2_store`）。`R2_CREDENTIALS_FILE` は、Secret をボリュームで渡したキーの JSON のファイルで、呼ぶたびに読み直す（キーの入れ替えに追従）。`R2_CREDENTIALS_JSON`（または `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY`）でも渡せる。**秘密情報**なので、値はログ・応答に出さず、コミットしない（`app/r2_store.py`） |
| `SUGGEST_ENABLED` | （空 = 動かない） | `true` のときだけ、取り込みの後（`sync`・`queue_worker`）に `python -m app.ingestion.suggest --if-enabled` が、資料ごとの「続けて聞く」の質問を作る。**取り込み Job 2 本は `true`**（2026-11-20、gcloud の読み取り、A。Job 経由での生成の実行は未確認）。API のサービスには設定しない |
| `SUGGEST_MODEL` | `gemini-3.1-flash-lite` | 質問の生成に使うモデル。経路は埋め込みと同じ（`EMBEDDING_USE_VERTEXAI=true` なら Vertex AI の ADC、そうでなければ `GEMINI_API_KEY`） |
| `AUTH_MODE` | `off` | `required` で、`/chat`・`/chat/stream`・`/documents` にログイン（Better Auth が発行した JWT）を要求する。`off` は匿名のまま動く（**自分だけが使うローカル開発用**）。**他の人が届く環境では `required` にする**。知らない値は起動を失敗させる。下の「ログイン（認証）」 |
| `AUTH_BASE_URL` | （空） | `AUTH_MODE=required` のとき必須。Better Auth の公開オリジン（画面の Worker `docunavi` の URL。`https://<ホスト>` の形で、パスは付けない。`http` はローカルだけ）。JWT の公開鍵（`{AUTH_BASE_URL}/api/auth/jwks`）の取得先と、発行元（`iss`）の確認に使う |
| `AUTH_AUDIENCE` | `docunavi` | JWT の対象（`aud`）として受け付ける値 |
| `AUTH_JWKS_URL` | （空） | 公開鍵の取得先を上書きする（通常は使わない） |
| `ACCESS_MODE` | `off` | 利用者のロールごとに、見える資料グループを制限するか（下の「資料グループのアクセス制御」）。`off` は制限なし（DB も読まない）、`shadow` は制限せずに絞り込まれる件数をログに出す、`enforce` は実際に制限する。知らない値は起動を失敗させる。`shadow` と `enforce` は `DATABASE_URL` と、マイグレーション `20261026045921` の適用が要る |
| `ACCESS_CACHE_TTL_SECONDS` | `60` | 利用者ごとの見えるグループと、利用資格の控えを持つ秒数（`0` で無効。負・数でない値は起動を失敗させる） |
| `MEMBERSHIP_MODE` | `off` | ログインした利用者のうち、**アプリを使ってよい人**（`app_members` にいる人）だけに限るか（下の「利用資格（アプリを使ってよい人）」）。`off` は確認しない（ログインした全員が使える）、`shadow` は拒否せずログに出す、`enforce` は資格のない利用者を 403 にする。`ACCESS_MODE` とは独立。`shadow` と `enforce` は `AUTH_MODE=required`、`DATABASE_URL`、マイグレーション `0003` が要る。**本番では、未設定にせず値を明示する**（未設定で `AUTH_MODE=required` だと、起動時に警告が出る）。知らない値は起動を失敗させる |
| `SEARCH_HYBRID` | `on` | チャットの検索で、キーワード（BM25。`app/search/keyword.py`）の順位をベクトルの順位と RRF で合わせる。値は `on` / `off`（`1` / `0`、`true` / `false`、`yes` / `no` も可）。不正な値は 503（固定文）にする。黙って既定には戻さない。下の「資料の検索」 |
| `SEARCH_RERANK` | `on` | 候補を、質問との語の一致で並べ直す（`app/search/rerank.py`。外部のモデルも API も使わない）。値の書き方は `SEARCH_HYBRID` と同じ |
| `SEARCH_GRAPH` | `on` | 上位のチャンクが「第N条」と参照する先のチャンクを、追加の文脈に加える（GraphRAG。`app/search/graph.py`）。2026-11-01 に既定を on にした（[decisions/0007](decisions/0007-graph-rag-default-on.md)）。値の書き方は `SEARCH_HYBRID` と同じ |
| `SEARCH_CANDIDATES` | `20` | 1 次検索の候補の数（ベクトル・キーワードそれぞれ）。1〜100 の数。`top_k` より小さくはならない。範囲外・数でない値は 503 |
| `SEARCH_GRAPH_MAX_EXTRA` | `1` | `SEARCH_GRAPH` で加えるチャンクの上限。0〜3 の数（0 で加えない）。範囲外・数でない値は 503 |
| `SEARCH_CORPUS_TTL_SECONDS` | `60` | キーワード側・GraphRAG が読む資料の写し（範囲ごと）を持つ秒数。0〜3600 の数。範囲外・数でない値は 503。**本番は 600**（ロードマップの記録は 2026-11-01。配信中のリビジョンの環境変数でも 600、2026-11-20、gcloud の読み取り、A） |
| `SEARCH_SCOPE` | （空） | `scripts/bm25_baseline.py`（評価の基準線）だけが読む。アプリは読まない |

`SEARCH_HYBRID` `SEARCH_RERANK` `SEARCH_GRAPH` の 3 つが全部 `off` なら、`search_vector.search`（ベクトル検索だけ）をそのまま呼ぶ。上の 5 つ（`SEARCH_SCOPE` を除く）は `app/search/pipeline.py` が、検索のたびに読む。既定は、2026-11-18 に、そのファイルの `Flags.from_env` で確かめた。

## 資料の検索

チャットの検索（`search_documents`）の入口は `app/search/pipeline.py` です。**DB の `chunks` へのベクトル検索（`app/search/vector.py`）に、ハイブリッド（BM25 + RRF）・リランカー（語の一致）・GraphRAG（「第N条」の参照先）を、環境変数 `SEARCH_*`（上の表）で重ねます。3 つとも既定は on です**（コードの既定。2026-11-18 に確認）。本番の配信中のリビジョンには `SEARCH_HYBRID` `SEARCH_RERANK` `SEARCH_GRAPH` の環境変数が無く（2026-11-20、gcloud の読み取り、A）、コードの既定が効くとみられます（そのイメージのコードの既定が現行と同じかは未確認）。3 つとも off にすると、ベクトル検索だけになります。決めた理由と、見直す条件は [search-design.md](search-design.md)、測定は [evals/README.md](../evals/README.md) にあります。MCP（`ops/mcp_search/`）は、ベクトル検索（`search_vector.search`）だけを呼びます。

- **経路。** LLM が渡した検索クエリの埋め込みを 1 回作り（`gemini-embedding-2`、768 次元）、pgvector でコサイン類似度が高い順に取ります（ベクトル検索は常に走ります）。`SEARCH_HYBRID` が on なら、キーワード（BM25）の順位を RRF で合わせ、`SEARCH_RERANK` が on なら語の一致で並べ直し、`SEARCH_GRAPH` が on なら参照先のチャンクを `SEARCH_GRAPH_MAX_EXTRA`（1）件まで加えます。最終的に、上位 `TOP_K`（2）チャンクを返します。本文とメタデータも同じ Postgres から取ります。対象は `status = 'ready'` の文書の全チャンク（`collection` を指定したときは、そのグループだけ）で、PDF は読みません。
  返す形は `[番号] ファイル名\n見出し\n本文` です（番号は 1 から。回答の文末の引用 `[n]` が指す。[api.md](api.md) の「回答の文末の引用」）。
- **必要なもの。** 本物の LLM では `DB_BACKEND=pg` と `DATABASE_URL`、`GEMINI_API_KEY`（回答の生成と質問の埋め込み用。`GOOGLE_GENAI_USE_VERTEXAI=true` なら回答、`EMBEDDING_USE_VERTEXAI=true` なら埋め込みが Vertex AI で、それぞれキーは要らない）。Postgres に、取り込み・埋め込み済みであること。
  本番は、R2 の PDF を取り込み Job が入れます。`docunavi-ingest-sync`（`python -m app.ingestion.sync --apply`。取り込み〔`python -m app.ingestion`〕と埋め込み〔`python -m app.ingestion.embed`〕を続けて呼び、`SUGGEST_ENABLED=true` なら続けて聞く質問も作る）は、**週 1 回（日曜 00:00 JST）にする決定**です（2026-11-10〜11 に毎時から変更。[ADR 0012](decisions/0012-accept-prisma-free-limit-and-cut-operations.md)）。Scheduler `docunavi-ingest-sync-hourly`（名前は毎時のまま）の設定は、2026-11-20 にホストの Claude が読み、cron `0 0 * * 0`（日曜のみ）でした（ホストの報告。コンテナの閲覧用の権限では読めない）。`JST` と次回の 2026-11-22 00:00 は、Job の最終実行（2026-11-14 15:00 UTC）と ADR 0012 の記録からの推定です。
  Job の最終実行も 2026-11-14 15:00 UTC＝日曜 00:00 JST のままで、毎時ではありません（`gcloud run jobs list`、2026-11-20、A）。
  `docunavi-ingest-queue`（`python -m app.ingestion.queue_worker --apply`。R2 の通知を Queue から拾う）を 5 分ごとに起こす Scheduler `docunavi-ingest-queue-every-5min` は、一時停止の記録です（ADR 0012）。2026-11-20 にホストの Claude が PAUSED と読みました（ホストの報告）。ただし Job の最終実行は 2026-11-15 15:27 UTC（`gcloud run jobs list`、2026-11-20、A）で、記録された一時停止（2026-11-10〜11）より後です。Scheduler のログに 2026-11-11 以降の起動は無い（[r2-ingest-design.md](r2-ingest-design.md)）ので、手動などの別の経路の実行とみられます（未確認）。停止中（ホストの報告）のため、PDF を足しても、次の週 1 回の同期まで検索には出ません。R2 の最上位のプレフィックスが `documents.collection`（資料のグループ）になります（`hero/` は画像の置き場）。
- **検索の範囲。** `/chat` と `/chat/stream` は、任意の `collection` を受け付けます。会話ごとに検索の範囲は固定され（最初の発言で決まる）、同じ会話に違う範囲を送ると 409 になります。省略した場合は DB の全資料が対象です。仕様は [api.md](api.md) の「検索対象（`collection`）」。
- **モックモード。** `GEMINI_API_KEY` が未設定なら、資料の検索も回答もしない固定の返答を返します（画面と API の動作確認用）。
- **起動の検査。** 本物の LLM のとき、`DATABASE_URL` が無い、`GEMINI_API_KEY` が無い、検索できる資料（`ready`）が無い、埋め込みが無い・古い（モデル・次元・入力のハッシュが違う）チャンクがある、のどれかなら、起動を失敗させます。
  PDF を R2 に足す・差し替えたら、取り込みと埋め込みをやり直します（再起動は要りません）。
- **しきい値。** 類似度が 0.65（`app/search/vector.py` の `MIN_SIMILARITY`）未満のチャンクは返しません。粗い下限で、「資料にない」の判断は LLM に任せます（理由と評価は [search-design.md](search-design.md)）。変えるときは、評価をやり直します。
- **失敗したとき。** クエリの埋め込みや DB の問い合わせが失敗したら、別の経路には戻らず、`/chat`・`/chat/stream` が 503（固定文）を返し、WARNING を 1 行残します（例外の型の名前だけ）。埋め込みは 1 回だけ試し（SDK の再試行なし）、待つ上限は約 10 秒です。
- **評価用の PDF の写し。** `storage/pdf/cafe/` と `storage/pdf/guides/` の PDF は、`evals/corpora/` の同名のファイルと同じです（`tests/test_bm25_collections.py` が一致を確かめる）。差し替えるときは、両方を更新し、評価の baseline を取り直します。
  `storage/pdf/zahard/` の 3 冊は、元の .txt を PDF にしたものです（2026-11-15 から、表紙・目次・見出し・ページラベルを足し、題名を内容が分かる名前にしました。ファイル名は同じ。[evals/fixtures/zahard_pdf/README.md](../evals/fixtures/zahard_pdf/README.md)。見た目の目視は未確認）。
  2 段組みの読み順の組み直し（`pdf_parser._split_columns`）は、取り込みに組み込み済みです。試したのは、reportlab 製の 1 冊（`evals/fixtures/two_column/`）と、`storage/pdf/` の 90 ファイル・433 ページ（2 段と判定したページは 0 件。2026-11-20 に読み取りだけで確認）だけです。外部の道具で作った 2 段組みは未確認です。
- **BM25 の基準線。** ローカルの PDF を読む以前の BM25 は、アプリから外し、評価用に `scripts/bm25_baseline.py` に残しました（`SEARCH_SCOPE` はこの基準線だけが読む）。ハイブリッドのキーワード側は、別の実装（`app/search/keyword.py`。DB の `chunks` の写しを読む）で、アプリはこの基準線を import しません。
- **確かめていないこと。** 画面が使う `/chat/stream` を、本物の LLM と DB で通した確認。LLM が書く検索クエリでの精度（評価は質問文のまま）。質問ごとの追加の遅延と費用（評価では、埋め込みの API は 1.1〜1.4 秒）。

## ログイン（認証）

`AUTH_MODE=required` にすると、`/chat`・`/chat/stream`・`/documents` が `Authorization: Bearer <アクセストークン>` を要求します（`/health` は認証なし）。
トークンは Better Auth（Worker `docunavi-api` の `/api/auth/*`。Google ログイン）が発行する JWT で、バックエンド（`app/auth.py`）が検証します。`off`（既定）では何も確かめず匿名で動きます。**公開する前に `required` にしてください。**

- **検証すること:** 署名（`{AUTH_BASE_URL}/api/auth/jwks` の公開鍵。ES256 / RS256 だけ。`alg=none` と HS256 は受け付けない）、`exp` `iss`（`AUTH_BASE_URL`）`aud`（`AUTH_AUDIENCE`）`sub` が全部あること、`sub` が英数字・`_`・`-` の 8〜64 文字であること。
  失敗は、固定メッセージの 401（`WWW-Authenticate: Bearer`）。鍵を取得できないときは 503。
- **鍵が無いときは止まる:** 起動時に JWKS を取得し、公開鍵が 1 つも無ければ、**共有秘密の検証へは切り替えず、起動を失敗させます。** `AUTH_BASE_URL` が無い・不正な形・JWKS を取得できない場合も同じです。
- **鍵の取り直し:** 取得した鍵は 10 分使い、過ぎたら取り直します（失敗したら前の鍵で続ける）。知らない `kid` のトークンでは、60 秒に 1 回までしか取り直しません。
- **会話と利用者の紐づけ:** 履歴のキーを `<利用者 ID>:<thread_id>` にします。利用者 ID は、検証に通ったトークンの `sub` だけから取ります。`thread_id` は `:` を含められないので、他人の接頭辞を作って会話に届くことはできません。
  クライアントに返す `thread_id` は接頭辞なしです。**`off` のときの履歴（接頭辞なしのキー）には、`required` から届きません。**
- **会話の一覧と本人による削除**（`GET /threads`、`DELETE /threads/{thread_id}`。[api.md](api.md)）は、ログイン中のチャット画面の左サイドバーから使えます。運用者が `python -m app.history_admin --thread-id` で消すときは、保存されているキー（`<利用者 ID>:<thread_id>`）を渡します。
- **セッションの確認は、5 分間 Cookie の写しで済ませる:** Worker の Better Auth は `session.cookieCache`（`maxAge` 5 分）を有効にして、`get-session` と `/token` のたびに DB を引かない（2026-11-11。DB 操作は 22 → 12）。
  **サーバー側でセッションを失効させても、最大 5 分は有効に見える**（利用者自身のログアウトは Cookie も消すので、すぐ効く）。`refreshCache` は使わない。**配備は Worker のデプロイ（`deploy.yml`）が要る。** 2026-11-14 の実行（対象 `66e5ded`。この変更の `e74819f` を含む）で、認証用 Worker の配備のステップが成功している（`gh run view`、2026-11-20、A）ので、コードは配備済みとみられる。**未確認:** 5 分の写しが実際に効いていること（DB 操作の減り方）。
- ログにトークンは出しません。出すのは失敗の種類（例外のクラス名）だけです。

ブラウザー側は、`frontend` のビルド時に `NEXT_PUBLIC_AUTH_ENABLED` と `NEXT_PUBLIC_AUTH_BASE_URL` を渡すと有効になります（Worker `docunavi` のビルド時の環境変数。[frontend/README.md](../frontend/README.md)）。
有効でなければログイン画面は出ず、認証なしで動きます（その状態でバックエンドが `required` だと、チャットは 401）。
自動テスト（`tests/test_auth.py`、`frontend/src/auth/`）は、手元で作った鍵と偽の JWKS を使います。**未確認:** トークンの期限切れ後の更新（Better Auth のクライアントの実際の動作）の、記録に残る確認。

## 資料グループのアクセス制御

利用者ごとに、検索・回答・出典・本文・PDF・関係図・会話の表示が届く資料グループ（`documents.collection`）を決めます（ロードマップ ⑧。実装は `app/access.py` と `app/scope.py`）。
**コードの既定は `ACCESS_MODE=off`（制限なし）です。本番は、2026-10-26 から `enforce` で動いています**（`shadow` で観察してから切り替えた。配信中のリビジョンの環境変数でも `enforce`、2026-11-20、gcloud の読み取り、A）。本番の `user_roles` は 0 件（全員が `default` ロール）。
**本番で未確認:** 限定ロールの利用者での動作、`enforce` での `/chat` の検索経路（実 API の質問が要る）。

**見えるグループの決め方**

- 利用者のロール（`chatbot.user_roles`。`user_id` は JWT の `sub`）が持つグループ（`chatbot.role_collection_access`）の和集合。
- ロールが 1 つも割り当てられていない利用者は `default` ロール（初期データは `zahard` `cafe` `guides`）。`AUTH_MODE=off` の匿名も `default`。ほかのロールを 1 つでも割り当てると `default` は使われない（足したいときは `default` も割り当てる）。
- プロセス内に、利用者ごとの短い TTL の控えを持つ（`ACCESS_CACHE_TTL_SECONDS`。Prisma Postgres の無料枠が operations で数えられるため、2026-11-11 に利用者が決定）。**割り当ての変更が効くまでに、最大でこの秒数かかる**（インスタンスごとに別の控え。即時に効かせるには、リビジョンを入れ替える）。引けなかった結果は控えない。
- グループを持たない資料（`collection` が NULL）は、`enforce` では誰にも見えない。
- 権限の判断はサーバーだけで行う（LLM には任せない）。検索は、検索の前に SQL で範囲を絞る（取ってから消さない）。範囲を絞った検索は、返ってきた行も確かめ直す。

**`ACCESS_MODE`**

| 値 | 挙動 |
|---|---|
| `off`（既定） | 制限しない。ロールの表を読まない（マイグレーション前でも動く） |
| `shadow` | 制限しない。毎回ロールの表を引いて、`enforce` なら何件が絞り込まれるかを INFO ログに出す（件数だけ。グループ名は出さない）。引けなくても制限なしで続ける。新しい使い方を本番へ入れるときに、まずこれで観察する |
| `enforce` | 制限する。引けなければ 503 の固定文（制限なしには倒れない）。起動時に、ロールの表と `default` ロールを検査して、無ければ起動を失敗させる |

`shadow` のログは `アクセス制御(shadow): <経路> 全 N 件のうち M 件が enforce では絞り込まれる` の形。検索は、絞り込んだときに繰り上がる次点の結果までは見ない（実際の差はこれより小さいことがある）。

**経路ごとの挙動（`enforce`）**

| 経路 | 見えないグループの扱い |
|---|---|
| 検索（`search_vector.search`） | SQL で範囲に絞る。`scope` は必須の引数で、渡し忘れ・`None` は `TypeError`、`Scope.NONE` は何も返さない。全グループは `Scope.ALL` を明示したときだけ |
| `GET /documents` | 見えるグループの資料だけ |
| `GET /documents/{id}/chunks`・`/file`・`/graph`・`/impact`・`/hero` | 見えない資料は、存在しない資料と同じ 404（文も同じ） |
| `GET /collections` | 見えるグループだけ |
| `POST /chat`・`/chat/stream` | `collection` が見えない（存在しないグループも同じ）なら 403。続きの会話に保存された検索対象が見えなくなっていても 403。省略した検索対象（「すべて」）は、見えるグループすべて |
| `GET /threads/{id}/messages` | 会話は表示する。見えないグループの検索結果に基づく回答は固定文に置き換える。保存された検索対象が見えなければ `collection` は null |
| 上のすべて | 見えるグループが 0 件なら 403「利用できる資料がありません。」（会話の一覧・表示は止めない） |

エラーの文はすべて固定で、見えないグループの名前を載せません。

**過去の会話:** 会話自体と本人の発言は表示します。1 回の質問の中で、いま見えないグループが出典に入った検索結果があれば、その結果と、その後の最終回答を伏せます（画面にも、次の質問で LLM に渡す履歴にも出さない）。出典のグループが分からない検索結果は、範囲を絞っているときは伏せます。ユーザーの発言や、検索していない回答には触れません。

- **古い会話（`collection` の項目が無い出典）:** 出典に `collection` を入れ始めたのは 2026-10-26。それより前の会話の出典には、この項目が無い。見える範囲が**いま存在する全グループ**を含む利用者（`Scope.complete`）には、この項目の無い出典を伏せない。限定ロールの利用者は伏せる。値が null の出典は、全部見える利用者にも伏せる。
- **`complete` は会話の伏せ方だけに効く。** 検索・一覧・本文・PDF の絞り込み（`Scope.allows`）は変えない。判定は、見えるグループを引くのと同じ接続で全グループを 1 回引き、見えるグループが空でなく全グループを含むときだけ `complete`（引けなければ `complete` にしない。警告ログ）。
- **運用の注意（新しいグループを足すとき）:** 取り込みで新しいグループができると、`default` ロールに割り当てるまで `complete` が外れ、**古い会話が全員で伏せられる**（安全側の退行）。グループを足したら、`role_collection_access` で `default` にも割り当てる。

**検索の範囲の渡し方:** `config["configurable"]` の `access_scope` で検索ツールまで渡します。会話の状態には保存せず、LLM の引数にも出しません（`tests/test_access.py` が確かめる）。
**MCP（`docunavi-mcp`）:** 運用者専用で、利用者のロールを持たず、`Scope.ALL` を明示して**全グループ**を検索します。利用者には公開しません（`roles/run.invoker` を持つ運用者だけが呼べる）。

**ロールの割り当て:** 運用者が、`python -m app.access_admin show|assign|revoke`（既定は確認だけ。`--apply` で書き、`access_audit` に 1 行残す。2026-11-09 に追加）か、Postgres の `user_roles` への SQL で更新します。ロールの作成と、ロールが持つグループの編集も SQL です。API は DB を読むだけで、書き込みは運用者の権限（`DATABASE_URL` の接続）で行います。例:

```sql
-- ロールを作る → ロールが見るグループを決める → 利用者（JWT の sub = "user".id）に割り当てる
insert into roles (name, label) values ('cafe-staff', '店舗の担当');
insert into role_collection_access (role, collection) values ('cafe-staff', 'cafe');
insert into user_roles (user_id, role) values ('<"user".id>', 'cafe-staff');
```

利用者の ID は Postgres の `"user"` 表で確認します（メールとの対応は `"user".email`）。
**確かめた範囲:** `tests/test_access.py`（偽の DB。10 経路の漏れ、`default` ロールが `off` と同じ結果になること、`ACCESS_MODE` の 3 値、`scope` を渡し忘れても全件を検索しないこと、会話の伏せ方）。**未確認:** 本番の Postgres での `shadow` のログの観察結果、`access_audit` に書き込む手順。

## 利用資格（アプリを使ってよい人）

Google ログインは「だれか」を確かめるだけで、「その人に使わせてよいか」は別に決めます。`MEMBERSHIP_MODE` と表 `app_members`（マイグレーション `db/migrations/0003_app_members.sql`。空の表を作るだけで、利用者 ID は入れない）が、その判断です。**未実装の部分（利用量の枠）は、下の「利用量の制限」を参照。**

- **資料の権限とは独立。** ロール・グループ（上の「資料グループのアクセス制御」）は「どの資料が見えるか」、資格は「アプリを使ってよいか」。`default` に資料を足しても、ロールを付け替えても、資格は変わりません。逆に、資格があっても見える資料が 0 件なら、資料の経路は 403（`利用できる資料がありません。`）です。`MEMBERSHIP_MODE` と `ACCESS_MODE` は、片方が `off` でももう片方が効きます。
- **1 か所で確かめる。** 資料・チャット・会話を扱う全経路は `request_access`（`app/access.py`）を通り、会話の一覧・削除は `current_member` を通ります。`/health` だけが公開です。経路ごとに書き足さず、新しい経路が関門を通らなければ `tests/test_membership.py` が落ちます（ルートの一覧から自動で数える）。
- **断り方。** 資格がなければ、レスポンスを始める前に 403 で断ります（ストリーミングも HTTP の 403。LLM は呼ばれない）。本文は `{"detail": "このアカウントには利用許可がありません。", "code": "APP_MEMBERSHIP_REQUIRED"}`。資料の権限の 403 には `code` が付かないので、画面は区別できます（画面は、この `code` のときだけ「利用許可がありません」の画面にして、ログアウトを出します。申請や承認の仕組みは無いので、「許可待ち」とは書かない）。
- **DB が引けないとき。** `enforce` は 503（`利用資格を確認できませんでした。…`。`code` なし）で、許可には倒れません。`shadow` は拒否せずに続け、警告を 1 行残します。
- **`shadow`。** 拒否せず、`enforce` なら拒否される要求を、経路だけログに出します（`利用資格(shadow): <経路> は enforce では拒否される`）。ユーザー ID は出しません。
- **起動時。** `shadow` / `enforce` は `app_members` を 1 回読み、読めなければ起動を失敗させます（`AUTH_MODE=off` との組み合わせも失敗）。`enforce` で 0 件なら、全員が拒否されるので警告します。`off` は何も読みません。`AUTH_MODE=required` で `MEMBERSHIP_MODE` が未設定なら、「off 扱い」と分かる警告を出します（値を明示すれば出ない）。
- **取り消しの効き方。** 判定は、資料の権限と同じ TTL（`ACCESS_CACHE_TTL_SECONDS`。既定 60 秒）でプロセス内に控えます（許可も不許可も。引けなかった結果は控えない）。**新しいリクエストへの反映は、通常はこの TTL 以内**（Cloud Run はインスタンスごとに別の控えで、無効化の通信はしない。再起動すると控えは空）。**進行中の応答は止まりません**（確認はリクエストの開始時だけ）。付与も同じ遅れで効きます。JWT（15 分）や Cookie の写し（5 分）の寿命には依存しません（バックエンドが毎回確かめるため）。
- **許可外のユーザー行は消さない。** Google ログイン自体は通り（Better Auth のユーザー行はできる）、料金のかかる操作と資料には届きません。ログインの入口で止める（Worker の `user.create.before`）のは、今回は入れていません。

**運用（`python -m app.access_admin member …`）。** 既定は確認だけで、`--apply` で書き、`access_audit` に 1 行残します。何度流しても同じ結果です（冪等）。

```bash
python -m app.access_admin member show   --email <メール>
python -m app.access_admin member add    --email <メール> [--note <メモ>] --apply
python -m app.access_admin member remove --user-id <ID> --apply
python -m app.access_admin member list      # 人数だけ（メール・ID は出さない）
```

**本番へ入れる順序（それぞれ別に承認を得る）:** ① マイグレーション `0003` の適用 → ② 自分のアカウントに `member add` → ③ Cloud Run に `MEMBERSHIP_MODE=shadow`（ログで、拒否される要求と人数を確認）→ ④ `MEMBERSHIP_MODE=enforce`。自分が締め出されないよう、②が先です。**本番は `MEMBERSHIP_MODE=enforce`**（配信中のリビジョンの環境変数、2026-11-20、gcloud の読み取り、A）。**未確認（本番）:** 上の各段階（0003 の適用、`member add`、`shadow` の観察）をいつ行ったかの記録、`app_members` の中身。ローカルの検証は、使い捨ての Postgres と偽の DB だけです。

**確かめた範囲:** `tests/test_membership.py`（全経路の拒否と LLM に届かないこと、ストリームの 403、識別コード、`MEMBERSHIP_MODE` と `ACCESS_MODE` の独立、`shadow` / `off`、控えの TTL・期限切れ後の再照会・失敗を控えないこと、有効な JWT でも取り消しが効くこと、起動時の検査、運用コマンドと表〔`PG_TEST_URL` があるとき〕）。フロントは `AuthApp.test.tsx`・`authFetch.test.ts`・`chat.test.ts`。

### 利用量の制限（未実装）

利用資格は「だれが使えるか」で、「どれだけ使えるか」ではありません。利用者別・日次・全体の枠は、まだありません（既存の上限: Cloud Run の最大インスタンス数 2 と同時実行数 20〔配信中のリビジョン `docunavi-00091-juj` で確認、2026-11-20、gcloud の読み取り、A〕、中継の IP 別レート制限〔本番の経路に入っているかは未確認〕、予算の自動停止〔`docs/deploy.md` の G。ただし 2026-11-09 の読み取りでは `DRY_RUN=true` で、止める判断をログに出すだけ。現状は未確認〕、1 回の LLM 呼び出しの `LLM_MAX_ATTEMPTS`）。**コードで確かめた 1 リクエストの上限（2026-11-16）:** 質問は 2000 文字（`MAX_MESSAGE_LENGTH`）、リクエスト全体のタイムアウト 60 秒（`LLM_TIMEOUT_SECONDS`）、LLM の 1 試行は 30 秒（ヘッジなしは 15 秒）で最大 3 本（`LLM_MAX_ATTEMPTS`。ヘッジは 8 秒後）、検索は 1 質問に 2 回まで（`LLM_MAX_SEARCHES`）。**設定が見当たらないもの:** LangGraph の `recursion_limit`（コードでは未指定。インストール済みの 1.2.15 の既定は 10007〔環境変数 `LANGGRAPH_DEFAULT_RECURSION_LIMIT`〕で、実質、歯止めにならない。検索の回数は `LLM_MAX_SEARCHES` が別に抑える。なお、これはグラフのステップ数で、LLM の呼び出し回数や料金の上限ではない）、Gemini の最大出力トークン、会話履歴の切り詰め（長い会話では、毎回の入力が増える）。**公開デモにするとき、または限定運用の実測で必要になったときに追加する。** 共有の枠は、複数インスタンスで共有でき、競合しても上限を守れる仕組みが要る（Postgres の原子的な加算は候補。1 チャットに 1 本の書き込みが増える）。切り替えの前に、1 リクエスト全体の LLM・ツール呼び出しの上限、タイムアウト、既存の停止手段の稼働を確かめる。

## 対象と資料種別（`target` / `doc_type`）

2026-11-03 に実装（当時はローカルのみ）。**本番への適用の状態は、この文書では未確認**（2026-11-18 時点。`db/seeds/classification.sql` のコメントには「本番は 2026-11-04 に適用済み」とあるが、本番の DB は読んでいない）。決定は [decisions/0008](decisions/0008-document-target-and-type.md)。
資料に、`collection` とは別の分類を 2 つ足しました。画面の名前は「対象」「資料種別」、DB と API の名前は `target` / `doc_type` です。

| 項目 | 役割 | 保存先 |
|---|---|---|
| `collection` | 保存（R2 の配置）と**閲覧権限**の単位。変えない | `documents.collection` |
| `target` | 何についての資料か（例: ザーハード / オアシス珈琲）。**チャットの質問の範囲**になる | `documents.target` → `document_targets.name` |
| `doc_type` | 資料の性格（設定資料 / 店舗案内 / 規程 / 取扱説明書）。一覧の絞り込みだけに使う | `documents.doc_type` → `document_types.name` |

- 1 資料に、対象 1 つ・資料種別 1 つ（NULL は未分類）。取り込みは書かず、設定は運用者の SQL です。ファイル名からの自動分類はしません。
- 検索は **権限の範囲（`Scope`）∩ 対象**。対象を選んでも権限は広がりません。対象を指定しない検索は、これまでと同じ結果（未分類の資料も入る）です。
- 名前（`name`）の形は、画面・API・DB の CHECK で同じです: `[a-z0-9][a-z0-9-]*` で 1〜40 文字（英小文字・数字・ハイフン。`_` と先頭の `-` は不可。DB は `db/migrations/0008_classification_name_check.sql` から）。
- 名前（`name`）は変えられません（DB のトリガーが拒否）。使用中の対象・種別は消せません（外部キー）。
- 初期の語彙: `zahard` ザーハード / `minato-coffee` オアシス珈琲（2026-11-18 に「みなとコーヒー」から店名を書き換え。`name` は変えられないので、そのまま） / `school` 学校 / `lune` リューネ工房（2026-11-19 に足した。下の「対象のまとめ」）、`setting` 設定資料 / `store-guide` 店舗案内 / `regulation` 規程 / `manual` 取扱説明書（利用者が 2026-11-03 に承認）。

#### 対象のまとめ（2026-11-19）

画面の「対象」メニューを 4 行（ザーハード・オアシス珈琲・学校・リューネ工房）にするため、対象そのものを粗くした。階層は作らず、製品・学校ごとの絞り込みは検索欄で行う（ユーザーが承認したモック）。

- `school` = アルカ市の 4 校（ほしぞら幼稚園・アルカ第一小学校・アルカ中央中学校・オアシス高等学校）とザーハード大学（入寮規程を含む）。`lune` = 浮上ポッド FP-820 を含むリューネ工房の 5 製品。
- 合成テスト資料は、bible の `classify_as`（`school` か `lune`）で、マニフェストの `target` だけを付け替える。bible の識別名（`lune-fc410` `tsubasa-dorm` など）・PDF の置き場所・台帳は変えない（`bible_target` にマニフェストへ残す）。`classify_as` は bible の `version` に入れない。
- 旧い対象（`tsubasa-dorm` `aoba-aw820` `lune-*` `hoshizora-kg` `arca-*` `oasis-high`）はシードで作らない。既存の DB は、シードを流して新しい 2 対象を足し、資料の `target` を付け替え（`update documents set target = 'school' where target in (…)` と `'lune'` の同様の文）、0 件になったことを確かめてから、旧い対象の行を削除する（外部キーが使用中の削除を拒否する）。ローカルは 2026-11-19 に実施済み（学校 25 件・リューネ工房 25 件）。**検証環境・本番は未反映**（承認を得て、ホストで行う。保存済みの会話の範囲が旧い対象名のままだと使えなくなる）。


### チャットの指定（`POST /chat`・`/chat/stream`）

`target` と `collection`（旧方式。互換のために残す）の扱いです。会話の範囲は、最初の発言で決まり、チェックポイントに残ります。

| 送る値 | 新しい会話 | 続きの会話 |
|---|---|---|
| どちらも省略 | 絞らない | 保存された範囲を状態から復元する（広がらない） |
| `target` だけ | その対象で固定。見えない・存在しない・資料のない対象は **403**（同じ固定文。名前は載せない） | 保存された `target` と同じなら通す。違えば **409**（保存が「絞らない」・旧 `collection` の会話も 409） |
| `collection` だけ | 旧方式で固定 | 保存された `collection` と同じなら通す。違えば 409（保存が `target` の会話も 409） |
| 両方 | **422** | **422**（黙って片方を捨てない） |

- 旧 `collection` の会話は変換しません。`target` を足すと 409 になり、省略すれば旧 `collection` のまま探します（全資料には広がらない）。
- 続きの会話の対象は、確かめ直しません。資料が別の対象へ移って空になっても会話は続けられ、検索は 0 件になります。`GET /threads/{id}/messages` は、保存された範囲がいま見えない・資料が無いとき `target` / `collection` を null にして `scope_unavailable: true` を返します。
- 会話が固定するのは**対象の識別子だけ**で、資料の集合ではありません。続きの質問は、そのときの `documents.target` で探します。
- 回答の出典（`sources`）には、回答を作った時点の資料の `target` を記録します。あとで分類が変わっても、過去の出典の表示は変えません。

### 検索とキャッシュ

- ベクトル検索の SQL と、キーワード側（BM25）の資料の写しの SQL の両方に、同じ条件（`TARGET_FILTER_SQL`）を重ねます。GraphRAG の参照先は写しの中だけから探すので、対象の外には出ません。返った行の `target` も確かめます。
- 写しは `(範囲, collection, target)` ごとに `SEARCH_CORPUS_TTL_SECONDS` 秒持ちます。**対象を指定した検索は、写しを使う前に、その対象に入る資料の id を軽い SQL で毎回引き**、写しと違えば作り直します。運用者が SQL で分類を変えても、TTL を待たず、次の検索から効きます。

### 分類の変更（運用者の SQL）

```sql
-- 資料 6 を別の対象へ移す（存在しない名前は外部キーが弾く）
update chatbot.documents set target = 'minato-coffee' where id = 6;
```

変えたあと: 検索は次の検索から新しい分類に従う / 過去の出典は変わらない / 続きの会話は、保存された対象の識別子で、いまの分類を探す（移した先の資料は旧対象の会話から出ない）/ 対象が空になると、続きの会話は 200・0 件、`/targets` から消え、新しい会話で指定すると 403。

### ロールバックと配備の順序

**旧版（`target` を知らないバックエンド）へ戻すと危険です**（2026-11-03 に、一時 Postgres 17 で確認）。`target` 付きの会話を旧コードで続けると、(1) 検索に `target` が渡らず**全資料を探す**（範囲が広がる）、(2) その 1 ターンで保存されていた `target` が**チェックポイントから消える**。

- 新しい画面の公開を止める（Worker `docunavi` を前の版へ戻す）ことは安全です（バックエンドは旧 UI の `collection` だけの送信も受ける）。**バックエンドを旧版へ戻す**ことは別の操作です。
- 旧版へ戻してよいのは、`target` 付きの会話が 0 件のときだけです。戻す前に読み取りで確かめます: `select count(distinct thread_id) from chatbot.checkpoints where checkpoint->'channel_values'->>'target' is not null;` → 0 のときだけ。
  0 でないときは「`target` 対応の 1 つ前のリビジョン」へ戻すか、新しいリビジョンを直して出します。
- 配備の順序: ① DB のマイグレーション → ② バックエンド（Cloud Run。`GET /documents` が `target` 列を読むので①が先）→ ③ バックフィル（承認ごとに 1 回）→ ④ 画面（`/targets` が 404 の間は、画面は対象の機能を出さない）。

**確かめた範囲（2026-11-03、ローカルのみ）:** `tests/test_target_scope.py`（API の 409・422・403・復元・メタデータ・履歴の取得）、`tests/test_classification_postgres.py`（一時 Postgres 17 + pgvector。検索の本物の SQL・キャッシュ・enforce・チャットの端から端まで）。 <!-- check-docs: ignore -->
**未確認:** 本番の DB・Cloud Run・画面での動作、本物の埋め込みでの対象つきの検索の質、旧版の画面が新しいバックエンドに送る `collection` だけの会話の実機の確認。

## 会話履歴の保存先

DB の設定（`DB_BACKEND=pg` と `DATABASE_URL`）が無ければ、履歴はプロセス内メモリ（`MemorySaver`）に置きます。再起動で消え、インスタンス間で共有されません。設定すると、同じ `thread_id` の履歴を Postgres に保存し、再起動しても別のインスタンスでも続きから話せます
（checkpointer は `app/pg_saver.py` の `PgSaver`。これは `app/d1_saver.py` の `D1Saver`〔旧 D1 経路の実装〕を継承し、列の型だけ置き換えているので、`d1_saver.py` は消さない。接続は `app/history.py`。表 `checkpoints` `checkpoint_writes` は `db/migrations/` が作る）。`/health` の `history` が `pg` なら保存しています（`memory` なら、設定が届いていません）。

- **起動時:** DB へ接続を開き、開けなければ**起動を失敗させます**（メモリに切り替えると、履歴が黙って失われるため）。
- **実行中:** DB が使えないときの `/chat` は 503（固定メッセージ）で、LLM の失敗（502 など）とは区別します。`/health` は DB に触れません（DB の障害で、すべてのインスタンスが再起動されないようにするため）。
- **データの扱い:** 発言と回答の本文が Postgres に残ります。**保存期間の方針は、最後の動きから 7 日**です（2026-11-09 に利用者が決定。以前は 90 日）。運用者は次のコマンドで消せます（既定は件数の表示だけで、`--apply` を付けたときだけ削除。アプリ自体は実行しない）。
  定期実行は、Cloud Run Job `docunavi-history-cleanup`（Cloud Scheduler、週 1 回）です（[deploy.md](deploy.md) の D）。**2026-11-15 に `--apply` を戻しました。同日 03:00 JST の定期実行は `--apply` つきで動き、対象 0 件（「削除した会話: 0 件」）で終了しています（[deploy.md](deploy.md) の D の 2026-11-20 の訂正、gcloud のログの読み取り、A）。削除が起きうる最初は 2026-11-22 の定期実行で、DELETE 権限と、対象があったときの結果は未確認です。**

  ```bash
  python -m app.history_admin --older-than-days 7             # 7 日以上動きのない会話の数を表示（削除しない）
  python -m app.history_admin --older-than-days 7 --apply     # それらを削除する
  python -m app.history_admin --thread-id <thread_id> --apply # 1 件の会話を削除する
  python -m app.history_admin --backfill-titles                # 題名が未保存の会話の数を表示（書かない）
  python -m app.history_admin --backfill-titles --apply        # それらの題名を metadata の title へ書く（削除ではない。Go の読み取り API の `/threads` を使う前に流す）
  ```

  「動きのない」は、会話の最新のチェックポイントの時刻で決めます（続けて使われる会話は消えません）。表示するのは件数だけです。`AUTH_MODE=off` のあいだは、`thread_id` を知っていれば誰でも続きを書けます。`required` なら、履歴のキーに利用者 ID が付き、他の利用者の会話には届きません。本人からの削除要求には、API（`DELETE /threads/{thread_id}`）で応えられます。

## 検索の進め方（1 回の LLM 呼び出し）

従来は 1 回の質問で LLM が 2 回、直列に呼ばれました（1 回目: 検索するかを決めて `search_documents` を呼ぶ。2 回目: 結果を受けて回答する）。`CHAT_RETRIEVAL_MODE=direct`（既定）は、1 回目を省きます。

- 質問ごとに、グラフの `retrieve` ノードが**先に検索**し（検索語は質問そのまま）、LLM は 1 回だけ呼びます。
- 履歴には、従来と同じ形（`search_documents` の呼び出し＋結果＋回答）で残ります（アクセス制御の伏せが、結果の出典を見るため）。呼び出しの `id` はアプリが付けた作り物で、Gemini の thought signature は付きません。ライブラリが、署名の無い呼び出しに公式の回避値（`skip_thought_signature_validator`）を入れます（変換までをオフラインで確認。**実 API では未確認**）。
- **追質問だけ**、前の話題に頼るとき（短い質問〔12 文字未満〕や指示語「それ・その・もっと…」）に、LLM の短い 1 回で検索語を補います（`LLM_QUERY_REWRITE_TIMEOUT_SECONDS` まで。失敗・遅延のときは、直前の質問を足した検索語）。材料は、いま見えないグループの部分を伏せた履歴だけです。
  補完の LLM を呼んでいる間、画面の状態は `analyzing` になります（その後に `searching` → `generating`）。挨拶・お礼だけの発言は、会話の途中でも補完しません。
  既定では、補完せずに質問そのままを検索し、通常どおり `searching` → `generating` と進みます（`analyzing` は出ません）。`CHAT_SMALLTALK_SKIP=on` のときは検索も飛ばし、`analyzing` のまま答えます。
- 結果で答えられないときは、LLM が `search_documents` を呼び直せます（ツールは付けたまま。プロンプトは `DIRECT_SYSTEM_PROMPT`）。
- 主モデルが 503 を返すとき、重なって遅くなる再試行を避けるため、503 のあと主モデルを投げ直さずフォールバックをすぐ投げ（`LLM_EARLY_FALLBACK`）、最初のチャンクまでの総時間に上限があり（`LLM_FIRST_CHUNK_DEADLINE_SECONDS`）、LLM の呼び出しは通常 1 回です（2026-11-05 に、ローカルで確認）。
- **未確認（実 API の計測が要る）:** 最初の文字まで・完了までの短縮の大きさ、回答の品質（検索語が質問そのままになった影響）、`thinking_level` の効果と対応モデル、早期フォールバックでフォールバックに回る頻度（料金に響く）、補完の品質。

## LLM の遅延・失敗への対処

2026-10 に開発環境から観測した範囲では、Gemini（特に `gemini-3.1-flash-lite`）は、1〜3 秒で返る回と、10 秒を超える回・応答がないまま 60 秒で打ち切られる回が混在していました。待ち続けると 1 回の遅延で `/chat` が 504 になるため、遅い呼び出しは待たずに**同じ要求をもう一度投げて、最初に成功したものを採ります**（ヘッジ）。

- `LLM_HEDGE_DELAY_SECONDS` 秒たっても応答がなければ、追加の試行を投げます（`LLM_MAX_ATTEMPTS` 本まで）。成功したら残りは取り消します。
- 試行が失敗（無応答・接続の失敗・408/500/502/503/504）したときは、0.5 秒後に次を投げます。認証や不正なリクエストなど、投げ直しても同じ失敗は即座に返します。
- 429（レート制限）を受けたら、追加を止めて間隔（2 秒、4 秒…）を空けて再試行します。全て失敗したときは 429 を返します（上流が待ち時間を示していれば `Retry-After` が付く）。
- 追加・再試行が起きるとアプリのログに `WARNING` が出ます（`app.agents.resilience`）。頻発するなら上流（Gemini）が不安定です。
- クライアントが切断したら、追加の試行は投げず、進行中の試行を取り消します（下の「クライアントの切断」）。
- `/chat/stream` では、「最初に成功した試行」を「最初のチャンクが届いた試行」に読み替えます。採った後は、その試行が最後まで流れます（途中で止まっても、別の試行へは切り替えない。先に送った本文と食い違うため）。採らなかった試行のストリームは閉じます。
  **本物の Gemini でのストリーミング（2026-10-15、限られた範囲）:** `gemini-3.1-flash-lite` は、試した時間帯に 503 を返し続けて確かめられませんでした。`gemini-3.5-flash-lite` の 1 回では、200 で本文が最後まで流れました（最初の本文まで 1.8 秒）。**未確認:** 実機での途中切断、長い回答、ガードの発動、`gemini-3.1-flash-lite` での挙動。

実 API で同じ時間帯に交互に流した比較（各 12 回、Gemini が不安定だった時間帯）では、成功率はヘッジなし 5/12、ヘッジあり 8/12 でした。小さな標本なので目安です。

**コストの注意:** 遅い呼び出しでは、1 回の LLM 呼び出しに最大 `LLM_MAX_ATTEMPTS` 本のリクエストが投げられ、その分だけ入力トークンが増えます（取り消した試行の課金は Gemini 側の仕様次第）。速く返っているときは 1 本のままです。抑えたいときは `LLM_MAX_ATTEMPTS` を下げるか、`LLM_HEDGE_DELAY_SECONDS=0` で無効にします（その場合は SDK が最大 `LLM_MAX_ATTEMPTS` 回を順に試し、試行の上限は短い 15 秒になります）。
**容量の注意:** Gemini が全体に遅いときは、1 呼び出しあたり最大 `LLM_MAX_ATTEMPTS` 本が同時に飛びます。SDK の HTTP 接続プール（既定 100 接続）を超えると、追加の試行が待たされます。同時に処理する `/chat` の数 × `LLM_MAX_ATTEMPTS` が 100 を大きく超える環境（Cloud Run の同時実行数を上げるときなど）では、確認してください。

## チャットの指標（構造化ログ）

`/chat` と `/chat/stream` は、応答 1 回ごとに **1 行の JSON**（ロガー `app.chat_metrics`。`app/metrics.py`）を INFO で出します（2026-11-09）。この行だけは時刻・レベルの前置きなしの JSON そのままで、Cloud Run では `jsonPayload` になり、ログベース指標にできます。外部（LangSmith など）への送信は増えません。
**入れないもの:** 質問・回答・検索クエリ・検索結果の本文、埋め込み、API キー・トークン、ユーザー ID の生値。区分・数値・真偽だけを出します（`tests/test_chat_metrics.py` が確かめる）。

| 項目 | 意味 |
|---|---|
| `trace_id` / `request_id` | Cloud Run の `X-Cloud-Trace-Context` の TRACE_ID（無ければ新しい ID）/ 応答ごとの ID |
| `session_id` | クライアントの `thread_id`（利用者 ID は含まない） |
| `user_id_hash` | ユーザー ID の SHA-256 の先頭 16 桁。匿名（`AUTH_MODE=off`）は `anon` |
| `endpoint` / `stream` | `chat` / `chat_stream`、ストリームか |
| `provider` / `model` | `vertex` / `gemini_api` / `workers_ai` / `mock`、設定上のモデル名（実際のフォールバックは反映しない） |
| `status` / `error_type` | `ok`、失敗した HTTP ステータス、`gone`（切断）、`cancelled` / 失敗の例外のクラス名だけ（無ければ `null`） |
| `guardrail_blocked` / `timeout` | 入力ガードの拒否または出力ガードの置き換え / `status` が `504` または `TimeoutError` |
| `smalltalk` / `multi_turn` / `lang` | 挨拶・お礼だけの質問か / 2 ターン目以降か / 主な言語の目安（`ja` `en` `other`） |
| `ttft_ms` / `total_ms` | 最初の本文を送るまで（`/chat` は `null`。出力ガードが末尾 32 文字を保持するので、短い回答では総時間に近い）/ 受け付けてから終わるまで |
| `llm_ms` / `tool_ms` / `retrieval_ms` | LLM 呼び出し・ツール全体・`search_documents` の所要時間の合計（並行した試行は重ねて数えるので、`total_ms` を超えることがある） |
| `llm_calls` / `tool_calls` / `search_calls` / `retries` | 回数（補完・ヘッジ・フォールバックの試行も 1 回ずつ）/ 失敗に終わった LLM の試行の数（取り消したヘッジは除く） |
| `input_tokens` / `output_tokens` / `total_tokens` | LLM が返した使用量の合計（取り消した試行の分は取れない。返さなければ 0） |
| `retrieved_chunks` / `top_k` / `answer_chars` / `citation_count` | 検索で当たった件数 / 上限 / 回答の文字数 / 出典のファイル数 |
| `unrelated_source_mentioned` | 回答が検索結果の無関係さに触れた（「関係ありません」などの語で判定する規則ベースの近似） |

- golden set（`evals/golden/`）は、同じ `ChatMetrics` で測ります（本番と同じ数え方）。監視は Cloud Logging のログベース指標とアラートで行います（指標は `docs/roadmap.md` の「監視設定」の 4 つを 2026-11-09 に作成）。
  本番の Cloud Run で、この行が `jsonPayload`（`message="chat_metrics"`）として入ることを、2026-11-09 の実ログ 1 件で確認しました。**未確認:** 指標の値が増えること、失敗時の `status` の型、アラート（未作成。しきい値は実測の分布を見てから決める）。
- コールバックは同期・インライン（`run_inline = True`）で動かします。非同期にすると、切断との先後が変わり、`tests/test_chat_disconnect.py` が落ちます。OpenTelemetry は、次の段階の候補（未着手）です。

## temperature

アプリは `temperature` を指定しません（2026-10-15 に `temperature=0` の指定を外した）。

- 公式の [Gemini 3 のガイド](https://ai.google.dev/gemini-api/docs/gemini-3)は、`temperature` を既定の 1.0 のままにするよう強く推奨しています（1.0 未満は、ループや性能低下を招くことがある）。`gemini-3.5-flash-lite` では、指定しても無視されます。
- `langchain-google-genai`（4.4.1）は、Gemini 3 以降のモデルで未指定なら、リクエストに `temperature` を載せません。`tests/test_llm_config.py` がこの前提を確かめます。Gemini 3 より前のモデル（`GEMINI_MODEL` に 2.5 系を指定した場合）は、ライブラリの既定の 0.7 になります。
- 影響: 同じ質問でも、回答の言い回しが回ごとに変わりえます。回答の正確さへの影響は、実 API では比べていません。出力ガードは連続一致で判定するので、温度には依存しません。

## 主モデルが落ちたとき（フォールバック）

ヘッジと再試行は、同じモデルへ投げ直すだけです。モデル側の容量不足（`503 UNAVAILABLE`）が続くと、試行が全て失敗して 502 になります（2026-10-15 の開発環境では、`gemini-3.1-flash-lite` が 40 分以上これを続けた）。
そこで、`GEMINI_FALLBACK_MODEL` を設定したときだけ、主モデルの試行が尽きた後に（`/chat/stream` は、主モデルが黙っているあいだ並行して）、別のモデルで **1 回だけ** 試します。空（既定）なら、挙動もコストも従来と同じです。

```text
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
```

- **切り替える:** 主モデルの試行（ヘッジ・再試行、`LLM_MAX_ATTEMPTS` 本）が、全て一時的な失敗で終わったとき（408/500/502/503/504・無応答・接続の失敗・チャンクが 1 つも無い応答）。
- **切り替えない:** 429（従来どおり、間隔を空けて再試行し、尽きたら 429 を返す）と、認証・不正なリクエスト・モデルが使えない（400/401/403/404）。別モデルでも解決しないか、叩き続けるだけになるため。
- **回数:** フォールバック先は 1 回だけ（ヘッジ・再試行なし）。それも失敗したときは、主モデルの失敗を返します（フォールバック先の失敗の種類だけログに残す）。全体の上限 `LLM_TIMEOUT_SECONDS` の中で行うので、主モデルに時間を使い切ると、フォールバックの時間が残らないことがあります。
- **ストリーミング:** 最初のチャンクが届く前の失敗だけ切り替えます。送り始めた後の失敗は、先に送った本文と食い違うので切り替えません。
- **黙っている主モデルを待たない（`/chat/stream` だけ）:** 主モデルが `LLM_HEDGE_DELAY_SECONDS`（既定 8 秒）たっても最初のチャンクを返さないとき、主モデルの追加の試行の代わりに、フォールバックを 1 本だけ並行して投げます。先に最初のチャンクが届いた方を採り、負けた方は取り消します（この 1 本は `LLM_MAX_ATTEMPTS` の 1 本分に数える）。
  `LLM_HEDGE_DELAY_SECONDS=0` や `LLM_MAX_ATTEMPTS=1` のとき、429 を受けたあとは、並行して投げません。`/chat`（画面は使っていない）は並行して投げず、主モデルの試行が尽きてから 1 回だけ試します。
- **同じ質問の中では覚える:** 1 回の質問で LLM は 2 回呼ばれます。1 回目がフォールバックに切り替わったら、2 回目は主モデルを試さず、フォールバックから始めます（落ちている主モデルの失敗を二重に待たない。1 つの質問の中でモデルが混ざることもない）。次の質問には持ち越しません。
- **次の質問以降は、一定時間、主モデルを飛ばす（エラーのときだけ）:** 主モデルの試行が実際に失敗して（5xx・接続・タイムアウト・空の応答）フォールバックに切り替わってから `GEMINI_FALLBACK_HOLD_SECONDS`（既定 60 秒）の間は、どの質問も最初からフォールバックを呼びます（プロセスごとの状態）。
  満了したあとの最初の 1 件だけが主モデルを試し、応答が返れば元に戻ります。飛ばしている間にフォールバックが失敗したら、その場で主モデルを通常の経路で 1 回試し、飛ばすのをやめます。429 や設定の失敗では飛ばしません。
  **並行して投げたフォールバックが、遅いだけの主モデル（エラーが出る前）に勝ったときも飛ばしません**（主モデルはまだ生きているかもしれないため）。そのため、主モデルがエラーを返さず黙り続ける間は、質問ごとに約 8 秒待ってからフォールバックが答えます。
- **ログ:** 切り替えると `app.agents.resilience` が `WARNING` を出します（主モデルの失敗の種類とフォールバック先の名前。本文やキーは出さない）。主モデルを飛ばし始めたとき・満了して 1 件だけ試すとき・戻ったとき、並行して投げたとき（勝ったのがどちらか）も出します。
- **コスト:** 主モデルが成功する間は何も変わりません。切り替えが起きた回は、フォールバック先の料金で 1 回分が加わり、主モデルを飛ばしている間（既定 60 秒）は、全ての質問がフォールバック先の料金になります。並行して投げた回は 2 本が同時に走り、**負けた方を取り消したときの課金は確かめていません**（二重にならないとは言えない）。
  料金は[公式の料金表](https://ai.google.dev/gemini-api/docs/pricing)で確認します（2026-10-14 更新の表では、`gemini-3.1-flash-lite` が入力 $0.25 / 出力 $1.50、`gemini-3.5-flash-lite` が $0.30 / $2.50（100 万トークンあたり））。
- **接続の設定:** キー・Vertex AI・タイムアウトなどは主モデルと同じ。`temperature` はどちらにも渡しません。
- **注意:** フォールバック先には、主モデルで作られた会話履歴（ツール呼び出しと thought signature を含む）をそのまま渡します。公式の Thinking ガイドの記述が、このアプリが使う `generateContent` に当てはまるかは、下の「検証の状況」の実 API の確認で確かめました（限られた範囲）。

**実測（2026-10-15、開発環境、主モデルが部分的に落ちていた間。最初の文字が出るまで）:** 切り替えのみ（記憶なし）では、主モデルが 503 を返し続けた場面で約 22 秒（1 回目と 2 回目の両方で主モデルを待つため）でした。記憶と飛ばす仕組みを入れると、主モデルが速く失敗した場面で満了後の 1 問目が 8.6 秒、その直後の 2 問目が 2.2 秒（主モデルを呼ばない）でした。
主モデルが無応答の場面は約 43 秒（1 本が上限の 30 秒まで黙った）でした。**並行して投げる**場合（主モデルの沈黙は偽の LLM で再現し、フォールバックだけ実機の 3.5 を呼んだ。HTTP 経由ではない）は 9.5〜9.7 秒（8 秒 + 3.5 の最初のチャンク）で、主モデルが先に 503 を返す場合は 1 問目 10.1 秒 → 2 問目 2.0 秒でした。
条件（主モデルの失敗の仕方）が毎回違うので、同じ条件の比較ではありません。確かめられたのは、2 問目以降の待ちが消えることだけです。本物の `gemini-3.1-flash-lite` が黙った回では測っていません。

### 検証の状況

**本番での有効化（2026-10-21）:** `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite` を足したリビジョンを 0% で作り、環境変数が 1 つ増えただけであることを確かめてから 100% に移しました。昇格後に画面から 1 問が 200 で答え、起動ログに `LLM のフォールバック: gemini-3.5-flash-lite（…）` が出ました。
この 1 問は 40 秒かかりました（主モデルの 1・2 本目が失敗し、3 本目が約 27 秒かけて成功。**フォールバックは働いていない**。設計上、主モデルの試行が全部失敗したあとに働くので、3 本目が遅くても成功すれば切り替わらない）。

**実 API での履歴の引き継ぎの確認（2026-10-21、無料キーだけ、合計 15 リクエスト）:** アプリと同じクライアント・システムプロンプト・ツールのスキーマで、ツールの実行だけを偽にして、モデルをまたいで会話を続けました（使い捨てのスクリプト。リポジトリには置いていない）。

| ケース | 結果 |
|---|---|
| 3.1 → 3.5 → 3.1（ターンごとにモデルを替える。ツール呼び出しを含む） | 成功。400 なし |
| 3.5 → 3.1 | 成功 |
| 同じ質問の途中で替える（検索の判断は 3.1、回答は 3.5。本番のフォールバックと同じ形） | 成功 |
| 同じ質問の途中で替える（検索の判断は 3.5、回答は 3.1） | **未確定**（3.1 が 503 を 2 回返した。署名のエラーではない） |

全ての AI メッセージが thought signature を持ち、そのまま別のモデルに渡しても受け付けられ、回答は自然でした。この日、`gemini-3.1-flash-lite` は何度も 503 を返し、`gemini-3.5-flash-lite` は 0.7〜1.2 秒で安定していました。

**未検証:** 実際に切り替わった回（本番のログで `WARNING` が出た回。出たら、どのモデルが答えたか・応答時間・回答を確かめる）/ 上の表の最後のケース / 取り消した試行の課金 / 本物の検索結果・長い履歴・HTTP（`/chat/stream`）経由での引き継ぎ / 本物の主モデルが黙った回での並行投入 / 切り替えた回の回答の品質 /
3 本目が約 27 秒かかっても成功すれば切り替わらないこと（待ちを短くする設定は入れていない）。有効にしている間は、`WARNING` が出た回の応答を目で確かめます。

## 無料キーが 429 のとき（有料キーへの切り替え）

無料枠のキー（請求の無いプロジェクト）は、レート制限が厳しく、入力が製品改善に使われる扱いです。そこで `GEMINI_API_KEY_PAID`（予算ガード付きのプロジェクトのキー）を入れたときだけ、**無料キーが 429 で尽きた** ときに、同じモデルを有料キーで 1 回試します。空（既定）なら、挙動もコストも従来と同じです。
Gemini のレート制限はプロジェクト単位なので、同じプロジェクトでキーを増やしても余裕は増えません（無料キーと有料キーは別のプロジェクトのキーにする）。

- **切り替える:** 無料キーの試行（ヘッジ・429 の間隔を空けた再試行）が尽きて、429 を返したとき。**切り替えない:** 400/401/403/404 と、5xx・無応答（別のキーでは解決しない。5xx は別モデルへのフォールバックの担当）。
- **回数:** 有料キーは 1 回だけ。それも失敗したときは、無料キーの 429 を返します。ストリーミングは、最初のチャンクが届く前の 429 だけ切り替えます。
- **埋め込み:** 再試行しないので、429 ならすぐ有料キーで 1 回やり直します。LLM と埋め込みの切り替えの状態は別です（モデルごとに上限が違うため）。
- **保持:** 有料キーが成功してから `GEMINI_KEY_SWITCH_HOLD_SECONDS`（既定 60 秒）の間は、最初から有料キーを呼びます（成功するたびに延びる）。保持の間に有料キーが失敗したら、保持をやめて無料キーを試します。プロセスごとの状態です。
- **モデルと履歴:** 同じモデルなので、別モデルへのフォールバックで未検証の「履歴の引き継ぎ」の問題はありません。
- **ログ:** 切り替えると `app.agents.resilience` が `WARNING` を出します（`有料キーで応答しました（無料 N 回・有料 M 回）`）。キーの値は出しません。
- **コスト:** 有料キーに流れた分は、そのプロジェクトの予算（[deploy.md](deploy.md) の G）の対象です。無料キーで 429 になった試行は課金されません。有料キーの残高が尽きると 402 になり、切り替えは起きません。
- **未検証:** 本物の 429 での切り替え（偽の 429 で確かめただけ）。日次の上限と毎分の上限を区別して保持を変えること。無料キーの入力が製品改善に使われる点は、切り替えても変わらないので、他の人が個人情報を入れる段階になったら、無料キーを主にしません。

## 回答だけ Workers AI に切り替える（試験）

`CHAT_ANSWER_BACKEND=workers_ai` で、**回答の生成だけ**を Cloudflare Workers AI の `@cf/qwen/qwen3-30b-a3b-fp8`（追加学習なし）に切り替えられます（`app/agents/workers_ai.py`）。既定は Gemini のままで、本番は切り替えません。

- **変わらないもの:** 検索（質問の埋め込みは Gemini のまま）、履歴、入力・出力のガード、追質問の検索語の補完（Gemini）。LLM は 1 回です。
- **使わないもの:** ヘッジ・再試行・有料キー・`GEMINI_FALLBACK_MODEL`。失敗しても Gemini へ自動では切り替えず、固定メッセージの 429/500/504/502 になります。`<think>…</think>` は取り除きます。モデル名は固定です。
- **無料枠だけで使う。** Workers Free は 1 日 10,000 Neurons（UTC 0 時にリセット。公式の料金表、2026-11-05 に確認）。呼び出しのたびに応答の `usage` から数え、`WORKERS_AI_DAILY_NEURON_BUDGET`（既定 8,000）に達したら送らずに止めます。Cloudflare が枠切れを返したら、その日の終わりまで止めます。
  **数えるのはこのプロセスの分だけ**（再起動で 0 に戻る）。アカウントが Workers Paid だと、枠を超えた分は課金されます。Free プランであることは、使う前に利用者がダッシュボードで確かめます（API では確認できなかった）。
- **確認したこと（オフライン）:** `tests/test_llm_workers_ai.py`。**未確認（実 API が要る）:** 応答の実際の形（`usage`・`reasoning_content`・`stream_options` と `chat_template_kwargs` の受け付け）、速度、日本語の品質、履歴の「ツール呼び出し」を Qwen3 が正しく読めるか。
- 試験の手順: `CHAT_ANSWER_BACKEND=workers_ai CLOUDFLARE_ACCOUNT_ID=… CLOUDFLARE_API_TOKEN=…` を付けてローカルで `uvicorn` を起動します（トークンはシェルの履歴・ログ・ファイルに残さない）。

## 埋め込みを Vertex AI で呼ぶ

`EMBEDDING_USE_VERTEXAI=true` で、取り込み（`python -m app.ingestion.embed`）と質問の埋め込みの両方が Vertex AI になります（`app/ingestion/embedding.py` の `make_client`）。モデル（`gemini-embedding-2`）・次元（768）・入力の形は変えません。既定（空）では従来と同じです。

**使う場所（2026-11-20 の整理）:** ローカルの実 API の確認・測定は、無料の Gemini Developer キーだけで行います（2026-11-15 の決定。[dev-environment.md](../.claude/rules/dev-environment.md)、[development.md](development.md) の「LLM のモードと Gemini キー」）。Vertex AI（ADC）を使うのは、ローカル以外の構成（本番の Cloud Run と取り込み Job、検証環境。[architecture.md](architecture.md) の「検証環境（AlloyDB Express）」）です。ローカルの例外は、2026-11-20 に利用者が明示して承認した埋め込みの 1 回だけの実行で、この例外はリポジトリに記録が無く、一般化しません（権威ある規則は `dev-environment.md`）。以下の実測は日付つきの記録で、この決定の前後のものを含みます（2026-11-16 と 2026-11-18 のローカルでの Vertex の実行は、この決定より後です。承認の有無は、この文書では確かめていません）。

Vertex の `gemini-embedding-2` は 1 回に 1 本しか送れないので、取り込みのコマンドは、Vertex のとき既定で 8 本ずつ同時に送ります（`--concurrency N` で変更。1 なら順番に送る。2026-11-18 から。`app/ingestion/embedding.py` の `VERTEX_CONCURRENCY`）。呼び出し回数の上限（`--max-calls`）は、同時に送っても超えません。チャンクが上限より多いときは、上限の分だけ保存して終了コード 1 で終わり、もう一度実行すると続きから進みます。同時に送った組のうち 1 本でも失敗したら、成功した分を保存して止め、次の実行は続きから始まります。ローカル DB の 2,233 チャンク（Vertex、8 本ずつ）は 2 分 15 秒でした（2026-11-18 の実行。コミット `9330de1` の記録、証拠等級 A。レート制限は出ませんでした）。

- **実装・テスト済み（偽の SDK）:** 経路の切り替え、キー不要、ロケーション、有料キーへ切り替えないこと。
- **実測（2026-11-09、証拠等級 A、開発コンテナから各 1 回。`docunavi-app`・`global`・利用者本人の ADC）:** 取り込みの形（1 本ずつ 3 本）は返却 3 本・768 次元で合計 1.85 秒。質問 1 本は 0.35〜0.39 秒（上限 `EMBED_TIMEOUT_SECONDS` = 10 秒に収まる）。API キー経路とのコサイン類似度は 3 文とも 1.0000 で、保存済みのベクトルは作り直さずに使えます。
- **本番の設定（2026-11-20、gcloud の読み取り、A）:** Cloud Run `docunavi` の配信中のリビジョン `docunavi-00091-juj`（2026-11-17 02:42 JST 作成）と、取り込み Job `docunavi-ingest-sync`・`docunavi-ingest-queue` の環境変数に `EMBEDDING_USE_VERTEXAI=true` がある（Job は `GOOGLE_CLOUD_PROJECT` も持つ）。設定した時期と、実際の呼び出しが Vertex AI で通っていることは確かめていない（Cloud Run の質問の埋め込みが成功しているかは、ログを見ていない）。
- **未確認:** Cloud Run からの遅延、Cloud Run のサービスアカウント `docunavi-run` への `roles/aiplatform.user`（IAM の方針は、閲覧用の権限では読めなかった）、複数の `Content` を 1 回で渡したときの返り方（返らないと、取り込みは `EmbeddingError` で止まる。壊れた値は保存しない）。
- **確かめ方:** `python -m scripts.check_vertex_embedding --project <プロジェクト>`（Vertex AI だけ。実 API を 3 回呼ぶ。運用者が実行）。`--compare-api` を付けると、API キー経路とのベクトルの互換性も測ります（`GEMINI_API_KEY` が要る）。
- **互換性の実測（2026-11-16、証拠等級 A、開発コンテナから 1 回。`docunavi-app`・`global`・利用者本人の ADC。無料キー）:** 同じ入力 3 本のコサイン類似度は、API キー経路と Vertex で 1.0000・1.0000・1.0000 でした（小数第 4 位まで。3 本だけで、長い文や多数の入力は未確認）。資料のベクトルと質問のベクトルで経路が違っても、混ぜてよい範囲と見ています。
- **戻し方:** `EMBEDDING_USE_VERTEXAI` を外します（Cloud Run なら環境変数の更新）。ベクトルを作り直していなければ、データの戻しは要りません。

## クライアントの切断

クライアントが応答を待たずに切断したとき（タブを閉じる・リロードする・「新しい会話」で中断する・`curl` を Ctrl-C するなど）は、その LLM 呼び出しを取り消します。切断を検知したあとは新しい試行（ヘッジ・再試行）を投げず、進行中の試行を取り消し、通常は即座に戻ります。
クライアントには何も返りません。記録は `app.api.routes` ロガーの `INFO`（`クライアントが切断したため LLM 呼び出しを取り消しました`、`thread_id` と経過秒のみ）が 1 行です。uvicorn の既定のログ設定では `app.*` の `INFO` は出力されません（見たいときは、アプリ側でルートロガーを `INFO` にする）。

- すでに Gemini へ送った要求を、サーバー側が止めるか、出力した分だけが課金されるかは、クライアントからは確かめられません。課金されるものとして見積もってください（ヘッジで負けた試行と同じ扱い）。実測できたのは、取り消しから制御が戻るまで 0〜2 ミリ秒だったことだけです（2026-10-14、開発コンテナから 6 回）。Gemini 側の使用量に、取り消した分が出たかは未確認です。
- 切断がアプリまで届かない環境（途中のプロキシやロードバランサーが切断を伝えない場合）では、成功するか `LLM_TIMEOUT_SECONDS` に達するまで続きます。
- 取り消したターンのユーザーの発言は履歴に残ります。検索のあとで取り消したときは、そこまでのツール呼び出しと検索結果も残り、同じ `thread_id` で続けると次の発言と一緒に LLM へ渡ります（LLM が失敗・タイムアウトしたターンも同じ）。ただし、ツールの実行中に取り消されて結果が付かなかった呼び出しだけは、次のターンの先頭で履歴から外されます。
- リクエストを送ったあと、応答を待たずに閉じるクライアント（投げっぱなし）は、LLM の処理も止まります。応答が要るなら、接続を開いたまま待ってください。

`/chat/stream` も同じです。レスポンスはすぐ始めるので（2026-10-25 から）、切断は、Starlette が本体の生成を取り消して LLM 呼び出しを止めるか（`ストリームを中断し、LLM 呼び出しを取り消しました`）、アプリが切断を見つけて止めるか（`クライアントが切断したため…`）の、どちらかの `INFO` が 1 行です（どちらが出るかはタイミングによる。ログで探すときは両方の文言を見る）。
画面の「停止」は、このリクエストの切断です。それまでに届いた本文は画面に残り、履歴には、ユーザーの発言までが残ります。SSE が溜め込まれるプロキシ（応答をバッファする設定）では、本文が少しずつ届かなくなります。`x-accel-buffering: no` を付けていますが、Cloudflare や Cloud Run の前段に別のプロキシを置くときは確認してください。
