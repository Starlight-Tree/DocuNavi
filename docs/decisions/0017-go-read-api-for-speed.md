# 0017 読み取り API を Go のサービスに移す（速度を最優先にする）

- 状態: 実装済み（`main`。2026-11-26 に、移す経路〔段 A〜C〕の全部。未配備で、画面はまだ Python の API を使う。配備と本番の書き込みは、別の承認）
- 今と違う点（2026-12-26）: 見出しの「決定（案）」「検証（案）」「未決」は起案時のもので、承認済み。「未決」5 は、Go で R2 を読むことに決め、実装した（鍵は `r2-app-read`）。画面は、経路ごとに向き先を切り替えられる。`pgx` は `QueryExecModeExec`、`MaxConns` は `DATABASE_POOL_MAX_SIZE` の値を使う（`ops/read-api/store.go`。本番のプール越しの動作は未確認）。本番は 2026-12-25 に復旧したので、速さを測れる（未測定）。
- 日付と決めた人: 2026-11-25。利用者が、(1) 目的は速度で、最優先（学習・ポートフォリオの目的より上。「十分速くても、限界まで速くする」）、(2) API を Go へ移す、(3) **範囲と順序を承認**（読み取り系だけを画面から直接 Go へ。チャット・解析は Python。§3 の段 A→B→C、§4 の採否の基準を含む）を決めた。(4) `pgx` の追加（条件つき）、(5) 古い題名の補完（本番の再開後に 1 回だけ）、(6) サービス名 `docunavi-read`・最小台数 1・最大台数は接続枠に収まる値（2 程度から）を、おすすめどおりに承認した。**Go の実装・本番への配備・本番の DB への書き込みは、それぞれ実行の前に、改めて承認を得る。**
- 関係: [go-architecture-plan.md](../go-architecture-plan.md)（役割ごとの分解。この ADR は、その §3 の「今は決めない」を、速度の目的で決めに進めるもの）、[0005](0005-go-sse-relay-without-prod-limit.md)（Go の SSE 中継）、[0011](0011-db-connection-pool-limits.md)（接続プール）、[0012](0012-accept-prisma-free-limit-and-cut-operations.md)（Prisma の操作数）、[0016](0016-auth-bff-in-web-worker.md)（認証。この ADR は認証の方式を変えない）

## 背景

- 計画書 §0 は「Go の方が速いとは言えない」と書いていた（この製品で測っていないため）。今回の測定（下の「測ったこと」）で、**読み取り系の応答は、Python の処理そのものではなく、DB への往復・転送量・コールドスタートで決まっている**ことが分かった。Go に移して削れるのは、プロセスの起動と 1 要求ごとの処理の部分で、DB への往復は変わらない。
- それでも、利用者の方針は「限界まで速く」。そのため、順序を「効く順」にし、Go 化は**測って比べながら 1 経路ずつ**進める。

## 測ったこと（日付・条件つき）

| 何を | 結果 | 等級 |
|---|---|---|
| 本番の API のリクエスト遅延（Cloud Run のログ。2026-11-04〜16、直近 1,500 件の標本。コールドスタートを含む） | `/threads` p50 782 ms・p90 999 ms（n=260）。`/collections` `/targets` `/doc-types` p50 約 58 ms・p90 約 500 ms（各 n=130）。`/documents` p50 64 ms・p90 313 ms（n=99）。`/documents/{id}/file` p50 308 ms（n=57）。`/health` と `OPTIONS` の最大が 10〜20 秒。`/chat/stream` p50 9.3 s・p90 36.6 s（n=56） | A（読み取り。標本は偏りうる） |
| Cloud Run の設定（2026-11-25、`gcloud run services describe`。読み取り） | `docunavi`: 最小台数 0、最大 2、同時実行 20、CPU スロットリングあり、1 vCPU / 512 MiB、起動 CPU ブースト有効 | A |
| ローカルの Python API（loopback、ローカルの Postgres、認証 off、直列、各 300 回。2026-11-25） | `/health` 0.09 ms、`/targets` `/doc-types` `/collections` 約 0.9 ms、`/documents`（33 KB）2.2 ms、`/documents/1/chunks`（14 KB）2.0 ms（p50） | A（ローカル。本番の往復・JWT・ネットワークを含まない） |
| `/threads` の一覧のローカル（26 会話。同日） | SQL 2.2 ms＋全チェックポイントの復号 1.3 ms＝3.5 ms（p50）。本番の 782 ms は、この復号の CPU では説明できない（転送量・往復・SQL の全件走査が候補。**推定**） | A（ローカル）／推定（本番） |
| 認証の Worker の要求ごとのスキーマ検査（同日。Node、数える偽の DB） | 新しいインスタンスごとに DB 問い合わせ 2 本 → `validateSchema: false` で 0 本（`8053bd8`）。`betterAuth()` の組み立て自体は 0.05 ms | A（実 DB・Workers 上は未確認） |
| Python と Go の読み取り（`ops/read-api`、同じローカル DB・同じ要求、接続プール上限 2、認証 off。2026-11-25。`testdata/bench.py`。測る側が Python） | 直列（1,000 回）の p50: `/collections` 0.94 → 0.22 ms、`/targets` 0.73 → 0.25 ms、`/doc-types` 0.72 → 0.24 ms、`/health` 0.08 → 0.03 ms（p99 も 1.8 → 0.25 ms など）。同時 20（4,000 回）の p50: 約 10 ms → 約 2.4 ms、処理量 約 1,900 → 約 8,000 req/s（測る側の上限に近い）。`ACCESS_MODE=enforce`（控えあり）でも同じ傾向。起動から最初の 200 まで（5 回の中央値）: Python 0.57 s → Go 0.016 s | A（ローカル。**本番の往復・ネットワーク・CPU スロットリングを含まない**） |

限界: 本番の測定は 2026-11-04〜16 のもので、本番は Prisma の上限で止まっている（12 月まで）ので、いまは測り直せない。ローカルの測定は、本番より速い条件（同じ機械の DB、認証 off）。

## 決定（案）

### 1. 先にやること（言語に依らない。Go 化の前に効く）

1. `/threads` の題名を保存時に `checkpoints.metadata` へ入れ、一覧が本体を取らない形にする（**実装済み・`59074e2`**）。
2. 認証 Worker のスキーマ検査を止める（**実装済み・`8053bd8`**）。
3. 最小台数 1（`docunavi`）と、起動時に DB の接続・JWKS を温める。**本番の書き込みなので、利用者の実行・別承認。** 本番再開後に、前後を測る。

### 2. Go のサービス（案）

- **新しい Cloud Run サービス**（仮の名前 `docunavi-read`。リージョン `asia-northeast1`）。`ops/` 配下の Go（標準ライブラリを先に使う。[ops/sse-relay/CLAUDE.md](../../ops/sse-relay/CLAUDE.md) の流儀）。**新しいサービス・言語を足す件は、CLAUDE.md の決まりどおり、利用者の承認を得る**（この ADR の承認が、それを兼ねる）。
- **入口は gateway にしない。** 画面が読み取り系だけを、この Go のサービスへ直接呼ぶ（`/chat/stream` を中継へ向ける `NEXT_PUBLIC_STREAM_BASE_URL` と同じ、経路ごとの向き先）。理由: gateway にすると、1 回の中継が足され（測定で 1〜2 ms）、止まったときに全部が止まる（計画書 §5 の 2）。**未確認:** 画面の API 呼び出しが、経路ごとに向き先を切り替えられる形か（`frontend/src/api/` を読んで確かめる）。
- **認証は Go でも検証する。** Go のサービスは公開（Cloud Run の `*.run.app`）なので、JWT を自分で検証する（JWKS の ES256/RS256、`exp` `iss` `aud` `sub` 必須。`app/auth.py` と同じ規則）。Python 側の検証は外さない（直接来る経路が残るため。計画書 §5 の 1）。標準ライブラリ（`crypto/ecdsa` `crypto/rsa`）で足りる見込み。1 回の検証は約 70 µs（Django 試作の測定。計画書 §5）。
- **DB は同じ Postgres。** 読み取り専用のロール（`database-url-readonly` と同じ考え）で接続し、接続数は [0011](0011-db-connection-pool-limits.md) の枠に収める。**Prisma の操作数（[0012](0012-accept-prisma-free-limit-and-cut-operations.md)）を増やさない**（同じ問い合わせを移すだけ。資料の範囲の確認と一覧を 1 本にまとめられれば減る）。
- **新しい依存は Postgres のドライバーだけ**（`github.com/jackc/pgx/v5` が候補。標準ライブラリには無い）。**追加は、実装の前に別の承認を得る。** R2 の読み出し（段 C）は、署名（SigV4）を標準ライブラリで書くか、依存を足すかを、その段で決める。
- **`pgx` を入れるときの条件（段 A の最初に確かめて、結果をここに書く）:**
  - 接続先がプーラー越しかを、実際に接続して確かめる。越しなら、プーラーの種類・版・準備済み文の設定（PgBouncer なら 1.21 以降の `max_prepared_statements`）を見る。標準のモードで通ればそのまま使う。通らないときは、`QueryExecModeSimpleProtocol` より先に `QueryExecModeExec` を試す。`QueryExecModeDescribeExec` は、トランザクション型のプーラーでは使わない。
  - **未確認:** 上の 2 点は、利用者が貼った別の AI の解説（根拠は解説記事と `pgx` の文書。私は原典を読んでいない）に基づく。Prisma Postgres・Hyperdrive が PgBouncer と同じ挙動かも未確認。段 A で、`pgx` の文書の該当節と実測で確かめる。
  - `MaxConns` は、[0011](0011-db-connection-pool-limits.md) の枠の実際の値で決めて、ここに書く。追加時に、ライセンスと、`go list -m all`・`go.sum` の差分を確かめる。

### 3. 移す順（1 経路ずつ。旧実装と並べて比べる）

| 段 | 経路 | 前提・注意 |
|---|---|---|
| A | `/health` `/collections` `/targets` `/doc-types` `/documents` `/documents/{id}/chunks` | SQL とアクセス制御（`app/access.py` 499 行・`app/scope.py`）の移植。**アクセス制御は認可の要で、本番は `enforce`。** Python と同じ入力に同じ出力が出ることを、契約テストで確かめる（下の「検証」）。これが最大のリスク |
| B | `/threads`（一覧だけ） | 題名が `metadata` にある行だけを返せる状態にする。**前提:** 古い行の題名を埋める（`python -m app.history_admin` に題名の補完を足す。本番の DB への書き込みなので、別承認）。Go は msgpack のチェックポイントを復号しない |
| C | `/documents/{id}/file` `/documents/{id}/hero`（R2 の素通し） | 現状 p50 308 ms（n=57）。範囲（Range）・`Content-Disposition`・ETag の扱いを Python と同じにする |
| 移さない | `/chat` `/chat/stream`、`/threads/{id}/messages`、`DELETE /threads/{id}`、`/documents/{id}/graph` `/impact`、取り込み | LangGraph・Gemini・検索・PDF 解析・msgpack の復号は Python に残す（計画書 §3）。`DELETE` は書き込みなので、読み取り専用のロールの Go には載せない |

### 4. 採否の基準（速度が目的なので、測って決める）

- 各段で、**同じ DB・同じ入力**で Python と Go を並べて測る（p50・p90・p99、同時 1 と同時 20、コールドスタートを別に）。**Go が同等以上に速いことを確かめてから**、画面の向き先を切り替える。
- 切り替えは経路単位で、画面の向き先の値を戻すだけで元に戻せる（Python のルートは、一致が確かめられるまで消さない）。
- 本番の効果は、再開後に、本番ログの同じ指標（Cloud Run のリクエスト遅延）で前後を比べる。

## 検証（案）

- **契約テスト:** `tests/test_documents.py` `test_collections.py` `test_threads.py` `test_access.py` などが仕様。同じ HTTP の契約を、Go のサービスにも流す（言語に依らない形にして、両方に当てる）。応答の JSON・ステータス・ヘッダー・エラーの固定文が一致すること。
- **Go:** `go vet` と `go test -race -count=1`（CI の `go` ジョブに足す）。
- **アクセス制御:** ロール・グループ・対象・`document_ids` の組み合わせを、Python と Go の両方に流して、一致を確かめる（`ACCESS_MODE=off` / `shadow` / `enforce`）。

## 結果と限界（未確認）

- Go にした読み取りの速さ。**ローカルでは、同じ DB・同じ要求で測った**（上の表の最後の行。直列で 3〜4 倍、同時 20 でも約 4 倍、起動は 0.57 s → 0.016 s）。ただし、削れる絶対量は 1 要求あたり 0.5〜0.7 ms で、**本番では DB への往復（数 ms〜）が支配する**ので、効くのは主に、コールドスタートと、CPU スロットリング下の同時処理（1 vCPU・同時実行 20）の見込み。**本番は未測定**（再開後に、同じ指標で前後を測る）。
- **2026-11-26: 段 A の残り（`/documents/{id}/chunks`）・段 B（`/threads` の一覧）・段 C（`/file` `/hero`）を実装した**（`ops/read-api`、未配備）。R2 は Go で読む（未決 5 の (a)。標準ライブラリで SigV4 を署名。鍵は読み取り専用の `r2-app-read` だけ）。`/chunks` の `original_pdf` は、DB の `original_verified_at` を先に見て、記録が無ければその場で確かめる（結果の控えは Python と同じ時間）。`/threads` は題名を `metadata.title` からだけ読む（復号しない）ので、**画面を向ける前に `python -m app.history_admin --backfill-titles --apply` を流す**（本番の DB への書き込み。承認済みの項目 3。実行の前に、件数の確認と、改めての承認）。`Dockerfile` と `cloudbuild.yaml` を足した（配備はしない）。画面は `NEXT_PUBLIC_READ_BASE_URL`（一覧と本文）・`NEXT_PUBLIC_READ_THREADS_BASE_URL`（会話の一覧。補完のあとに設定）・`FILE_PROXY_TARGET`（PDF の中継）で、経路ごとに向き先を切り替える。**ローカルの検証（等級 A）:** Python と Go の応答が、認証・資格・権限の組み合わせ全部で一致した（実在の PDF の 200 / 409 / 404、`{id}` の 422、会話の一覧を含む）。SigV4 の署名は botocore と一致した。ローカルの測定（直列 p50。`ACCESS_MODE=off`）: `/documents/1/chunks` 1.57 → 0.41 ms、同時 20 で 22.3 → 4.8 ms、処理量 約 780 → 約 3,900 req/s。**未確認:** 実際の R2 への接続、本番の速さ、本番での `/threads`（補完の前後）。
- Go のサービスは `/health` `/collections` `/targets` `/doc-types` `/documents` まで実装済み（`ops/read-api`、未配備）。Python との応答の一致は、ローカルの固定データで確かめた（`ops/read-api/README.md` の「状態」）。`/documents` の直列 p50 は 0.87 → 0.31 ms、同時 20 で約 11.5 → 約 3 ms（ローカル）。
- 本番の遅さの主因。`/threads` の 782 ms の原因は推定のまま（`59074e2` の効果は、本番再開後に測る）。
- 画面が経路ごとに向き先を切り替えられるか。Cloud Run のサービスを足したときの課金・同時実行数・最大台数の設計。R2 の読み出しの実装方法。

## 未決（利用者の判断）

1. ~~この案（読み取り系だけを、画面から直接 Go へ。チャットと解析は Python）でよいか。~~ **承認済み（2026-11-25）。**
2. ~~段 A の前に、`pgx` の追加を承認するか。~~ **承認済み（2026-11-25。上の「`pgx` を入れるときの条件」つき）。**
3. ~~古い会話の題名の補完（段 B の前提。本番の DB への書き込み）を、本番再開後にやるか。~~ **承認済み（2026-11-25）。** 本番の再開後に 1 回だけ。`app.history_admin` に補完を足し、先に件数だけ出す確認（dry-run）をして、実行の前に改めて承認を得る。
4. ~~サービス名と、Cloud Run の設定。~~ **承認済み（2026-11-25）。** 名前は `docunavi-read`、最小台数 1（段 A の最初に起動時間を測って、効果を確かめる）、最大台数は、台数 × `MaxConns` が [0011](0011-db-connection-pool-limits.md) の枠に収まる値（2 程度から）。配備と設定の書き込みは、コマンドを示して承認を得てから。

5. **（2026-11-25 に判明）`GET /documents/{id}/chunks` の `original_pdf`。** Python は、本番（`PDF_STORE=r2`）で、この経路の**毎回**、R2 の資料群を列挙し、PDF を取り、sha256 を `content_hash` と照合して決めている（`app/pdf_originals.py`）。Go に移すには、R2 の読み出し（署名 SigV4 を標準ライブラリで書く）と、R2 の読み取り鍵（Secret `r2-app-read`）を、読み取り用の新しいサービスに渡す必要がある。選択肢: (a) Go で R2 を読む（鍵の渡し先が 1 つ増える）。(b) **先に Python 側で、`(source, content_hash)` ごとの照合結果をプロセス内に控える**（PDF は内容のハッシュで決まるので、控えても安全。言語に依らない。R2 への往復と照合が、2 回目から消える見込み。**本番の `/chunks` の遅さは未測定**）。(c) `original_pdf` を DB の列にして、取り込み時に決める（スキーマの変更）。**おすすめは (b) を先に、そのあとで Go へ。** → **(b) は承認済み・実装済み（2026-11-25。`app/pdf_originals.py` の `original_available`。返せた 600 秒・見つからない 60 秒・読めなかったときは控えない）。さらに利用者が (c)（読む側の確認を、書く側へ移す）を決定し、実装した（同日。マイグレーション `0007`〔`documents.original_verified_at`、NULL 可〕、`python -m app.r2_store verify --record`〔結果を DB へ記録〕、取り込みでハッシュが変わったら消去、`/chunks` は記録があれば R2 に聞かない・無ければ (b) の確認）。** 本番の効果は未測定。**本番の手順（利用者）:** 0007 を適用してから API を配備し、そのあと `verify --record` を 1 回流す（DB への書き込み）。**Go の `/chunks` は、`verify --record` で全資料を記録したあとなら、DB の列だけで同じ答えを返せる**（記録が無い行を Go は「偽」と答えるので、記録の前に移すと Python と食い違う。R2 の鍵は、読み取り専用のサービスに渡さずに済む）。

未決は、5 の続き（Go で R2 を読むか）だけ。残りは、各段の実装・配備・測定の承認。

## 出典

[go-architecture-plan.md](../go-architecture-plan.md) の §2・§3・§5・§6、[target-architecture.md](../target-architecture.md)、[0005](0005-go-sse-relay-without-prod-limit.md)、`app/api/threads.py`・`app/thread_title.py`・`app/d1_saver.py`、`workers/api/src/auth.ts`。測定は 2026-11-25（本番ログの読み取り、`gcloud run services describe` の読み取り、開発コンテナのローカル測定）。
