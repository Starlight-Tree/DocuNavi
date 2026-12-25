# テスト

| 種類 | 実行 | 確かめること | 課金 | CI |
|---|---|---|---|---|
| バックエンド | `pytest` | 質問の流れ・API・ガード・認証・検索 | なし | あり |
| フロントエンド | `npm test` | 画面の部品と処理（Vitest） | なし | あり |
| E2E | `npm run test:e2e` | ブラウザー・CORS・ストリームのつなぎ目 | なし | なし |
| 実 API の E2E | `npm run test:e2e:real-api` | 主モデルが落ちたときのフォールバック | あり | なし |
| 本番の `/chat` | `prod_smoke_chat.py --send` | 本番の認証つき `/chat` | あり | なし |

- `npm` は `frontend/` で実行します（型検査は `npm run typecheck`）。初回は `pip install -r requirements-dev.txt`。
- 課金は、本物の Gemini（実 API の E2E）か本番の LLM（本番の `/chat`）を呼ぶ試験です。実 API の E2E は承認制、本番の `/chat` は先に有効化が要ります（下の節）。
- 検索・回答の品質の評価は別で、[evals/README.md](../evals/README.md)。最新の結果は CI の実行履歴で見ます（件数はこの文書に書きません）。
- **確認できていないこと**（各節にも書いてあります）: 本物の Better Auth での更新と期限切れ、予算を入れた後の実 API での実行、`docker compose up` の CI での確認。

## バックエンドとフロントエンド（pytest・Vitest）

`tests/conftest.py` が `GEMINI_API_KEY` を空にしてからアプリを読み込むので、`.env` に実キーがあってもテストは常にモックモードで動きます。Gemini API も、DB も、埋め込みの API も使いません。差し替えは次のとおりです。

| 対象 | テストでの扱い |
|---|---|
| 資料の検索（`app/agents/tools.py` の `search_chunks_async`） | 偽の検索に差し替え（`tests/conftest.py`。`scripts/bm25_baseline.py` が `storage/pdf/` の PDF を BM25 で引く） |
| 「ツール呼び出し → 回答」の流れ | 偽の LLM `SearchingMockLLM`（`tests/fakes.py`。画面側は `searching_llm` フィクスチャ） |
| 本物の検索（`app/search/vector.py`） | `@pytest.mark.real_search` で差し替えを外し、DB と埋め込みはテスト側で偽物にする |

**ページラベルのテスト**（[decisions/0010](decisions/0010-physical-page-number-and-display-label.md)。2026-11-15）:

| 層 | 場所 | 確かめること |
|---|---|---|
| 読み取り・チャンク | `tests/test_ingestion.py`、`tests/pdf_fixtures.py`（`build_pdf(page_labels=…)`） | 表紙・目次・本文・付録のラベル、ラベル無し、壊れたラベルでも取り込みが止まらない、通し番号は変わらない |
| 保存 | `tests/test_d1.py` | 同じハッシュのチャンクにもラベルが入る（再埋め込みなし）。D1 は旧経路で、偽の Worker で確かめる |
| 検索・API | `tests/test_search_vector.py`、`tests/test_documents.py`、`tests/test_chat_stream.py` | 出典・チャンクの `page_label`、空白だけ・長すぎるラベルは `null`、列の無い古い行は `null` |
| 画面 | `frontend/src/lib/sources.test.ts`、`frontend/src/DocumentPanel.test.tsx` | 「p.i」「p.A-1」「表紙」の表記、ラベル無しは通し番号、不正な値は無視 |
| 関係図 | `tests/test_graph_api.py` | 表紙・目次の付いた入寮規程の PDF（実物）から、関係図が従来どおり作れる。表紙・目次を読み飛ばす処理（`_without_front_matter`）の**専用のテストは無い** |

- 本物の Postgres（`PG_TEST_URL`）のテストは、`db/migrations/` の全ファイルを番号順に適用した使い捨ての DB で動きます（`0002` を含む）。`PG_TEST_URL` が無ければ飛ばします（`scripts/verify.sh` でも）。CI では、使い捨ての Postgres で動かします（2026-11-15 に成功を確認）。ローカルで動かすときは、pgvector 入りの Postgres の接続文字列を渡します（例は `tests/test_history_pg_backend.py` の冒頭。ローカルで Postgres 込みで通した記録は [ux-research.md](ux-research.md)）。
- **確かめていないこと:** 表紙・目次の PDF の見た目（描画器が無い）、画面の実ブラウザーでの表示。

RAG の精度は `tests/rag_eval_cases.py`（関連 21 件・無関係 8 件）で回帰テストしています。2-gram 照合では拾えない言い換え（「気温差」→「温度差」など）は既知の取りこぼしです。

## CI

`.github/workflows/ci.yml` は、`main` へのプッシュと PR で次を行います。デプロイは含みません。

- バックエンドの整形と lint（ruff）、テスト（Python 3.14。使い捨ての Postgres つき）
- フロントエンドの単体テスト・型検査・ビルド
- 認証 Worker の型検査とテスト
- Go（中継・疑似の上流・読み取り API）の `go vet` と `go test -race`
- ワークフローの静的検査（actionlint・zizmor）
- Docker イメージのビルドと起動確認（`/health`・`/chat`）
- コミット件名の検査

**`docker compose up` は CI では確かめていません**（CI は `docker build` したイメージを `docker run` するだけ）。

## E2E（Playwright）

`cd frontend && npm run test:e2e` は、実ブラウザー（Chromium）から、画面（Next.js）と本物のアプリ（FastAPI）を**別のポート**で立てて、質問を送ります。本番と同じ別オリジンで、確かめるのは、ブラウザー・CORS・ストリームの**つなぎ目**です。回答の中身は pytest / Vitest の役目です。

立てるもの（いずれも 127.0.0.1。ビルド・起動・停止は `playwright.config.ts` の `webServer` が行います）:

| 立てるもの | 内容 |
|---|---|
| API（8100） | `tests/e2e_server.py`。モックモード・メモリ履歴・認証なしに固定。検索と LLM は偽物（`tests/fakes.py`）。ポートは `E2E_PORT` で変更 |
| 画面・ログインなし（3100） | `npm run build:e2e` で作る `frontend/.next-e2e` |
| 画面・ログインあり（3101） | `npm run build:e2e:auth` で作る `frontend/.next-e2e-auth`。認証サーバーの URL は `https://auth.e2e.invalid` |

シナリオは 17 件（チャット 13、認証 4。2026-12-26 にコードで数えた）で、CI には入れていません。

- チャット（`frontend/e2e/chat.e2e.ts`）: 質問を送ると、回答と出典が画面に出る。ほかに、質問の対象と資料の選択、旧 URL（`?collection=`）、左のメニューとサイドバー、出典から開く右のパネル。
- 認証（`frontend/e2e/auth.e2e.ts`）: ① ログインして戻ると画面の状態が URL に戻る ② チャットが 401 を返すとトークンを 1 回だけ更新して送り直す ③ 更新できないとログイン画面に戻り、繰り返さない ④ ログインすると会話の履歴がサイドバーに出る（0 件と取得の失敗は別の表示で、再読み込みで取り直せる）。

仕組みと注意:

- 実 API（Gemini・埋め込み・DB・Google）は使いません。API の向き先は `http://127.0.0.1:8100` に固定で、CORS は画面の 2 つのオリジン（`E2E_WEB_ORIGINS`）だけに許します。`.next`（`.env.local` の本物の設定が入る）は使いません。
- 認証のシナリオは、認証サーバーへの通信をブラウザー側の `page.route`（`frontend/e2e/support/auth-mock.ts`）で偽物に差し替え、CORS のヘッダーを付けます。`.invalid` のホストと 127.0.0.1 以外への通信は止めて記録し、テストの最後に空であることを確かめます。**本物の Better Auth での更新・期限切れの挙動は、ここでは確かめていません。**
- 初回だけ Chromium を入れます: `cd frontend && npx playwright install chromium`（約 120MB。Playwright MCP 用の Chromium とは別の版）。
- Python は、リポジトリ直下の `.venv` があればそれを、無ければ PATH の `python` を使います（`E2E_PYTHON` で指定）。失敗時の成果物（`frontend/test-results/`・`frontend/playwright-report/`）は Git 管理外です。

### 実 API の検証（フォールバック）: `npm run test:e2e:real-api`

**本物の Gemini を呼びます（課金）。** 通常の `npm run test:e2e` と CI には入りません（`E2E_REAL_API=1` のときだけ別の構成）。手動で、必要なときだけ実行します（再試行はしません）。
確かめるのは、主モデルで始めた会話を、フォールバックのモデル（`gemini-3.5-flash-lite`）で続けられるか、主モデルに戻しても続くかです（[configuration.md](configuration.md) の「主モデルが落ちたとき」）。

- `tests/real_api_server.py`（127.0.0.1:8102）が、本物の Gemini でアプリを立てます。履歴はメモリ、認証なし、資料の検索は偽物なので、DB・埋め込みの API には触れません。キーが無いとモックモードなので、テストは理由を付けてスキップします。
- 本物の 503 は狙って起こせないので、**失敗だけを偽物**にします。主モデルへの要求だけを 503 に差し替え（`tests/real_api_faults.py`）、フォールバック先は本物を呼びます。本物との差は、ネットワークを通らないこと（待ち時間がほぼ 0 で、ヘッダーが無い）です。

1 つの会話で 3 ターンです。結果は `frontend/test-results/real-api-fallback.json` に残ります（各ターンのステータス・秒数・モデル・エラー・予算。キーや本文の全体は残さない）。

1. 主モデルで答える（検索のツール呼び出しを含む）
2. 主モデルを 503 にして続ける
3. 主モデルに戻して続ける

**1 回の実行の予算**（`tests/real_api_budget.py`）:

| 上限 | 既定 | 天井 | 環境変数 |
|---|---|---|---|
| 外部 API 呼び出しの総数 | 20 回 | 20 回 | `REAL_API_MAX_CALLS` |
| 質問 | 10 件 | 10 件 | `REAL_API_MAX_QUESTIONS` |
| 実行全体 | 300 秒 | 600 秒 | `REAL_API_MAX_SECONDS` |

- 呼び出しの数には、再試行・ヘッジの追加を含み、偽の 503 は含みません。上限に達したら、送信の前に止めて結果を報告します。環境変数で変えられますが、天井は超えられません。
- `LLM_MAX_ATTEMPTS=2`、1 試行 30 秒、全体 60 秒に固定します。概算費用は約 $0.11 以下（トークン数は未測定）。

**実行のしかた（承認制）:** 目的を `REAL_API_PURPOSE` に書かないと起動しません。`REAL_API_PURPOSE='…' bash scripts/dev-local.sh with-key -- npm run test:e2e:real-api`（`frontend/` で）。`ack-gemini` の承認が無いとキーを渡しません。質問文・回数・費用を示して承認を得てから実行します。

**確かめられたこと・まだのこと（2026-10-20、実行 2 回）:**

- 主モデルが本物の 503 を返し続けた回で、フォールバックが 200 で答えるところまで確認しました。
- 主モデルが作った履歴を別モデルが続けられるかは、この 2 回では確かめられず、2026-10-21 に別の方法で確認しました（[configuration.md](configuration.md) の「検証の状況」）。
- 予算の実装は、モックだけで確認しました（`tests/test_real_api_budget.py`）。**予算を入れた後の実 API での実行は、まだしていません。**

## 本番の /chat の自動テスト（テスト専用ユーザー）

**まとめて実行するなら、ホストで `./scripts/prod_check.sh --chat | --stream | --screen`**（`PREVIEW_DRY_RUN=1` で書き込みを実行せず確認できる）。
テスト用ログインの有効化、利用資格の一時付与、確認、撤去、ログインの削除までを 1 コマンドで行い、後始末は失敗・中断でも行う（2026-11-17 に追加）。

| モード | 確かめること | スクリプトでの通しの実行 |
|---|---|---|
| `--chat` | `/chat` が、資格なしで 403、付けて 200 | **確認済み**（2026-11-17、`release.sh` から。403 → 200、LLM 1 回。[deploy.md](deploy.md) の「タグ push で 0% 配備する」） |
| `--stream` | `/chat/stream` の応答と、出典・引用 | **確認済み**（2026-11-17。200・出典 2 件・引用は原文どおり、資格とログインの撤去まで確認） |
| `--screen` | 本番の画面を Playwright で開き、時刻・太字・色・吹き出しを見てスクリーンショットを残す | 未確認（同じ手順を手で実行して確認済み） |

以下は、その中身。

本番は `AUTH_MODE=required` で、`/chat` は Better Auth の JWT が要ります（Google ログインだけでは自動で叩けない）。そこで Worker `docunavi-api`（[workers/api/src/auth.ts](../workers/api/src/auth.ts)）に、**テスト専用のメール + パスワード認証**を、既定で無効のまま足してあります。

| 項目 | 内容 |
|---|---|
| 有効になる条件 | Secret `TEST_LOGIN_TOKEN`（32 文字以上）と `TEST_LOGIN_EMAIL` の両方があるときだけ。外すと Google ログインだけに戻る（入口は 400 `EMAIL_PASSWORD_DISABLED`） |
| 有効な間の制限 | 登録・ログインとも、`TEST_LOGIN_EMAIL` の 1 アドレス**かつ**ヘッダー `x-test-login-token` が一致するときだけ（違えば 403）。一般の登録は開かない。メールは実在しないドメイン（例: `e2e-test@docunavi.invalid`） |
| 権限 | ロールなしの `default`（`zahard` `cafe` `guides`）。Google ログインの一般の利用者と同じ |
| JWT | `GET /api/auth/token`（ES256、15 分、`aud=docunavi`）を、Cloud Run の `/chat` に `Authorization: Bearer` で送る |
| スクリプト | [scripts/prod_smoke_chat.py](../scripts/prod_smoke_chat.py)。既定はログインして JWT を取るだけ。`--send` で `/chat` を 1 回だけ叩く（本番の LLM・埋め込みを使う。課金）。`--create` は初回だけ |

**運用（決定 2026-11-09、2026-12-26 に利用者が確定。スクリプトの内容は 2026-11-18 に読んで確認）:** テストユーザーは DB に**残し**、本番 Worker の `TEST_LOGIN_TOKEN` は**使うときだけ**入れて、終わったら**削除**します（平時は無効）。認証情報の原本は Infisical（`INFISICAL_PROJECT_ID_DEV` のプロジェクト、環境 `dev`）の `TEST_LOGIN_EMAIL` `TEST_LOGIN_PASSWORD` `TEST_LOGIN_TOKEN` です。JWT は保存せず、毎回サインインして取ります。
有効にして無効に戻す経路は 2 つで、どちらもホストの利用者が実行します（Worker の Secret は本番への書き込みなので、エージェントは実行しない）。

| 経路 | 有効にする | 無効に戻す |
|---|---|---|
| `./scripts/prod_check.sh`（`--chat` `--stream` `--screen` `--browse`） | `TEST_LOGIN_EMAIL` と `TEST_LOGIN_TOKEN` の両方を `wrangler secret put` | 終了時に**必ず**、両方を `secret delete` し、`secret list` に `TEST_LOGIN` が残っていないことを確かめる（最大 3 回。残れば警告）。**実行前から有効だった場合も、終わると無効になる** |
| `bash workers/api/test-login.sh on` / `off`（手で実行） | `on`: 同じ 2 つを入れる | `off`: `TEST_LOGIN_TOKEN` だけを削除する（`TEST_LOGIN_EMAIL` は残るが、トークンが無ければ無効） |

**本番 Worker にいま設定されているかは、2026-12-26 の時点で未確認です**（ホストで `bash workers/api/test-login.sh status` を実行すると、Secret の名前だけが見える）。

手順（`test-login.sh` を使う場合。運用者がホストのターミナルで）:

1. 有効にする: `bash workers/api/test-login.sh on`（Infisical の値を `wrangler secret put` に標準入力で渡す。要 `wrangler login --device`）。
2. テストする: `infisical sm run --silent --projectId "$INFISICAL_PROJECT_ID_DEV" --env=dev -- python scripts/prod_smoke_chat.py --send`（ユーザーが無いときだけ `--create`）。
3. **終わったら無効にする:** `bash workers/api/test-login.sh off`（`TEST_LOGIN_TOKEN` を削除。入口は 400 に戻る）。`status` で Secret の名前を確かめられます。`prod_check.sh` を使った場合は、スクリプトが無効に戻します（上の表）。
4. テストユーザーを消すとき（復元できない）: 本番 DB の `user` `account` `session` の該当行を SQL で削除します。

**利用資格（`MEMBERSHIP_MODE=enforce`）の自動確認:** 開発コンテナで `bash scripts/prod_membership_check.sh`（`--deny-only` なら、手順 1 だけで課金なし）。テストユーザーで、次を行います。

1. 資格なしは `/chat` が 403
2. 一時的に `member add`
3. 65 秒待って 200
4. 必ず `member remove`（途中で失敗しても外す）

- **待つ理由:** 各インスタンスが判定を `ACCESS_CACHE_TTL_SECONDS`（既定 60 秒）控え、「資格なし」の控えは付与で消えないため。
- **課金:** 手順 3 は本番の LLM を 1 回呼ぶ。
- **前提:** 上の `TEST_LOGIN_TOKEN` が有効なこと（`prod_check.sh --chat` は、有効化から後始末までを自分で行う）。
- **結果:** 本番で合格を確認した（2026-11-16）。
- **確かめていない:** 実際の Google ログインの経路。大きな変更のあとだけ、本人が画面でチャットを 1 回送って確かめる（決定 2026-11-16。パスワードの一般公開や保存済みセッションは足さない）。

テスト用ログインの限界と検証:

- **限界:** Workers のレート制限はメモリ上で、インスタンス間では効きません。総当たりへの備えは、長いパスワードと、テストの間だけ有効にすることに頼っています。
- **検証の状況:** ローカル（2026-11-08）で、無効時は 400、有効時はトークン無し・違うトークン・別のメールが 403、正しい組み合わせで登録・ログイン・JWT 取得、その JWT をアプリ（`AUTH_MODE=required`）が受理することを確認しました。**本番でも確認しました（2026-11-09）:** 登録・ログイン・JWT 発行・`/chat` 200。
- **注意:** Python 既定の User-Agent は Cloudflare に弾かれる（error code 1010。403 に見える）ので、スクリプトは名前つきの User-Agent を送ります。
