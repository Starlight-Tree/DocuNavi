# 取り込みの自動化（R2 → Queue → Cloud Run Job）

**状態: 第 1 版（突き合わせ）と第 2 版（Queue）の両方が、実装・配備済み。定期実行しているのは第 1 版だけで、第 2 版の Scheduler は一時停止中**（2026-12-26 に gcloud の読み取りで確認、証拠等級 A。Job の環境変数・Secret の固定などの細部は 2026-11-20 の読み取り、A）。
[roadmap.md](roadmap.md) の段階 4b。目的は、資料を R2 に置くだけで、検索に出るところまで進むようにすること。ただし実用上の必要は小さい（資料は運営者が置く共通のもので、頻度が低い。手動の取り込みは 2 コマンド）。主な価値はイベント駆動・キュー・リトライの学習。

```text
第 1 版（週 1 回。動いている）
  Scheduler docunavi-ingest-sync-hourly ──▶ Job docunavi-ingest-sync ──▶ R2 の全資料群を取り込み → 埋め込み → DB

第 2 版（Scheduler は一時停止中）
  R2 docunavi-documents ──通知の規則（.pdf）──▶ Queue docunavi-ingest
  Scheduler docunavi-ingest-queue-every-5min ──▶ Job docunavi-ingest-queue ──▶ Queue から pull → 取り込み → 埋め込み → DB
```

## いまの構成

| | 第 1 版（突き合わせ） | 第 2 版（Queue） |
|---|---|---|
| Job（asia-northeast1） | `docunavi-ingest-sync` | `docunavi-ingest-queue` |
| 入口 | `python -m app.ingestion.sync` | `python -m app.ingestion.queue_worker` |
| 引数 | `--apply --max-chunks 640 --max-calls 20` | `--apply --max-chunks 60` |
| SA | `docunavi-run`（サービスと同じ。必要な Secret にすでに届き、IAM の作業が増えない） | `docunavi-ingester`（専用） |
| Scheduler | `docunavi-ingest-sync-hourly`（名前は毎時のまま）。日曜 00:00 JST（cron `0 0 * * 0`） | `docunavi-ingest-queue-every-5min`（`*/5 * * * *`、Asia/Tokyo）。**一時停止**（削除せず、Job と Queue は残す） |
| 最近の実行 | 2026-12-06・12-13・12-20 の定期実行が成功 | 最後は 2026-11-16 00:27 JST（成功） |

- Scheduler は、2026-11-10〜11 の DB 操作の削減（[decisions/0012](decisions/0012-accept-prisma-free-limit-and-cut-operations.md)）で、毎時と 5 分おきから今の形に変えた。
- **イメージ:** 2 つとも `docunavi@sha256:ac66b077…`（2026-11-17 の本番のリビジョン `docunavi-00091-juj` と同じダイジェスト）のまま。本番のサービスの版（[deploy.md](deploy.md) の「本番のいま」）は、それより先に進んでいる。
- **環境変数（2 つとも）:** `DB_BACKEND=pg`、`EMBEDDING_USE_VERTEXAI=true`（埋め込みを Vertex AI で呼ぶ設定）、`SUGGEST_ENABLED=true`。
- **第 2 版の Job の設定:** タスク 1、並列 1（同じ文書を同時に処理しない）、`maxRetries` 0、タイムアウト 840 秒（可視時間 900 秒より短い）、CPU 1 / 512Mi。

第 2 版の部品:

| 部品 | 内容 |
|---|---|
| 通知の規則 | id `5db36367-…`。接尾辞 `.pdf`。対象は PutObject / CopyObject / CompleteMultipartUpload。**DeleteObject は入れない**（決めたこと 6） |
| Queue | `docunavi-ingest`。保持 86400 秒、配信の遅延 0 |
| consumer（http_pull） | `max_retries` 3、**DLQ なし**、`retry_delay` 0、`visibility_timeout_ms` 900000、`batch_size` 1。worker は呼び出しごとに、batch 5・可視時間 900 秒・再試行の待ち 60 秒を指定する |
| Job の Secret | `database-url`（バージョン 1 に固定）、`gemini-api-key`（`latest`）、`r2-app-read`（ファイルとして）、`ingest-queue-token`（**バージョン 2 に固定**。バージョン 1 は無効化） |
| pull トークン | `docunavi-ingest-queue-pull`（利用者が画面で作った）。Queues の Read + Write、この口座全体。期限は **2027-01-19 23:59 JST**。それまでに作り直し、Secret のバージョンを増やして Job の固定を付け替える |

## 決めたこと

**確定** は承認済み、**仮承認** は私が置いた案を利用者が仮に承認したもの（後で変えてよい）。1〜6 は 2026-10-21、7〜9 は 2026-10-26。

| # | 項目 | 内容 | 状態 |
|---|---|---|---|
| 1 | 方式 | 第 1 版は突き合わせ方式。Queue は後から足す | 確定。両方とも実施済み |
| 2 | 実行間隔 | 週 1 回（日曜 00:00 JST）。突き合わせ方式では遅延が実害にならず、Scheduler の最短間隔の問題も出ない。資料を足した直後に反映したければ、Job を手動で実行する | 仮承認（1 時間おきから）。2026-11-10〜11 に週 1 回へ変更 |
| 3 | R2 の鍵 | 読み取りだけで足りる（取り込みは R2 を読むだけ）。`r2-app-read`（自動ローテーション。[r2-key-issuer.md](r2-key-issuer.md)）を共用する（Job の SA に Secret 単位で `secretAccessor`）。`r2-ingest-rw`（PDF を R2 に置くための鍵。2026-10-21 に発行済み）は使わない。共用で困るのは、アプリ用の鍵に問題があると取り込みも止まること。取り込み専用の権限分離は、将来の検討 | 仮承認 |
| 4 | Cloudflare の pull トークン | 第 1 版では**要らない**（Queue を使わない）。第 2 版で使う（上の表） | 確定・実施済み（期限前に更新が要る） |
| 5 | 埋め込みの自動実行 | 取り込みが成功したときだけ。**終了コード 0 に加えて 3 でも実行する**（理由は「第 1 版」の節。1・2 では実行しない）。上限は `--max-chunks` | 確定 |
| 6 | 削除の扱い | R2 から消えた PDF は、DB から消さず、ログで知らせるだけ。自動で消さない。消す運用が要るときに、別に決める | 仮承認 |
| 7 | DLQ | 置かない。突き合わせが、失敗した PDF を毎回やり直すことを前提にする（`sync.py` を読んで確認した） | 確定 |
| 8 | 突き合わせ | 残す。Queue 経路は、反映を早めるための追加であって、置き換えではない | 確定 |
| 9 | 同時実行 | 許容する（利用者の判断）。15 分の可視時間は、**同じ Queue メッセージの二重処理を防ぐ**。ただし、突き合わせと Queue の worker の同時実行では、別の経路からの重複処理が起こりうる。Scheduler の実行どうしも、1 回が最長 14 分続くので重なりうる。保存の段階は documents の行ロックで直列になる（テストで確認）。埋め込みは直列にしていないので、同じチャンクで API を二重に呼びうる（費用だけの問題。`content_hash` で守られ、壊れない） | 確定 |

## 第 1 版: 突き合わせ

入口は `app/ingestion/sync.py`（テストは `tests/test_ingestion_sync.py`）。資料群を巡って、既存の取り込みと埋め込みを呼ぶだけで、本体は書き換えない。

```text
Cloud Scheduler（週 1 回）──▶ Cloud Run Job docunavi-ingest-sync（SA: docunavi-run）
  ① R2 の資料群ごとに r2://<資料群> を取り込む（既存の取り込み。--apply）
  ② 全部終わって、終了コードがどれも 0 または 3 なら、1 回だけ埋め込む（既存の embed。--apply。--max-chunks で上限）
  ③ 1・2 があれば埋め込まず、WARNING 以上のログで知らせる
```

- **使い方:** `python -m app.ingestion.sync`。既定は確認だけ。`--apply` で保存し、実 API で埋め込む。`--max-chunks` `--max-calls` は埋め込みへそのまま渡す。
  要る環境変数は `R2_ACCOUNT_ID` `R2_BUCKET` `R2_CREDENTIALS_FILE`（または `R2_CREDENTIALS_JSON`）、`DATABASE_URL`、`GEMINI_API_KEY`。
- **取り込み（既存）:** `python -m app.ingestion --input r2://<資料群>/<ファイル名> --apply`（`app/ingestion/__main__.py`）。資料群は R2 のキーの先頭の名前（`store.collections()` で列挙）。形の検査（`COLLECTION_PATTERN`）と、サイズの上限（`MAX_ORIGINAL_BYTES`）もある。
  名前の形が合わないプレフィックスは、警告して飛ばす（取り込みが 2 で終わり、埋め込みを止めてしまうため）。名前そのものはログに出さない。
- **埋め込み（既存）:** `python -m app.ingestion.embed --apply`（実 API で課金）。埋め込みが無いチャンクだけを対象にするので、課金されるのは取り込みが終わった資料の分だけ。
- **冪等:** `documents` は内容のハッシュと状態、`chunks` は `UNIQUE (document_id, chunk_index)` の upsert。変わっていない PDF は「変わらない」で終わり、何度起動しても結果は同じ。通知の取りこぼしという問題が、そもそも無い。
- 毎回、全 PDF を R2 から取得して解析する。数件のうちは問題にならない。増えたら、R2 の一覧（キーとサイズ・ETag）と DB を先に比べて、変わったものだけ取り込む形に絞る。

終了コード:

| 段 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| 取り込み | 完了 | DB・R2 の一時的な失敗 | 設定の誤り | 読めない PDF が混ざった（`documents.status = 'failed'` と `failure_reason` に残る） |
| そのとき `sync` は | 埋め込む | 埋め込まない | 埋め込まない | 埋め込む |
| `sync` 自身 | 完了。**壊れた PDF が混ざっていても 0**（1 にすると Job の再試行が、同じ失敗を無駄に繰り返す。該当の資料群は標準エラーに出す） | 取り込み・埋め込み・R2 の一時的な失敗（想定外のコードも 1） | 設定・使い方の誤り | — |

- **終了コード 3（壊れた PDF が混ざった）でも埋め込む理由:** 壊れた PDF は取り込みのたびに同じく失敗し、終了コードは 3 のまま変わらない。
  3 で埋め込みを止めると、壊れた PDF 1 件のせいで、他の資料が検索に出なくなる。壊れた文書にはチャンクが無く、埋め込みの対象にもならない。1・2 は、まだ成功していない状態なので埋め込まない。
- **「R2 から消えた PDF」の検出は、sync には入れない。** 既存の `r2-verify`（`python -m app.r2_store verify`）が、DB の文書ごとに R2 の有無とハッシュを確かめる。決めたこと 6 の「ログで知らせる」は、これで足りる。
  `--record` を付けると、確かめた結果を DB の `documents.original_verified_at` にも書き、`/documents/{id}/chunks` の `original_pdf` が R2 に聞かずに済む（2026-11-25。[ADR 0017](decisions/0017-go-read-api-for-speed.md)）。PDF を R2 へ置いた・取り込んだあとは、`verify --record` をやり直す。

## 第 2 版: Queue

入口は `app/ingestion/queue_worker.py`（アプリと同じイメージ。取り込みと埋め込みの本体は呼ぶだけ）。遅延を減らすためと、学習としてイベント駆動を試すために足した。第 1 版の Job は、通知の取りこぼしを拾う定期の突き合わせとして残す。

```text
R2 docunavi-documents ──(規則: object-create, suffix .pdf)──▶ Queue docunavi-ingest（HTTP pull を有効化）
Cloud Scheduler（5 分おき。一時停止中）──▶ Cloud Run Job docunavi-ingest-queue（SA: docunavi-ingester）
  ① Queue から pull（batch 小さめ）
  ② メッセージごとに: bucket とキーを検査 → 取り込み → 埋め込み
  ③ 結果で ack / retry を決める → 空なら終了
```

- **方式は pull（Cloud Run Job が Queue を引く）。** Worker が Cloud Run を呼ぶ push と比べて、Cloud Run を認証必須のまま保てることと、Cloudflare 側に書くコードが無いことが理由。
- **Queue を使わない案**（Job が R2 の一覧と DB の `documents.content_hash` を比べて、足りない PDF だけを取り込む。第 1 版だけにするのも同じ）は、部品が少なく、通知の欠落（24 時間の保持切れ）にも強いが、イベント駆動とキューを学ぶ目的には合わない。どちらを採っても、「通知が欠けたとき」の備えとして、一覧の突き合わせは要る。
- **速さの言い方（5 分おきに動かすとき）:** 「通常は数分。通知が遅れたときは最大 10 分前後。取りこぼした分は、突き合わせが拾う」。「常に数分以内」とは書かない（通知の遅れは、約 6 分 15 秒を一度測った。下の「実測した通知」）。

### メッセージの扱い

キューの中身は、データとして検査する（入力は信用しない）。命令としては扱わない。

1. `bucket` が `docunavi-documents` でなければ、ack して捨てる。
2. `object.key` が `<資料群>/<ファイル名>.pdf` の形で、資料群が `COLLECTION_PATTERN` に合い、`..` や余分な階層を含まないこと。合わなければ ack して捨てる（警告のログ。再試行しても直らない）。
3. `object.size` が `MAX_ORIGINAL_BYTES` を超えるなら、取り込まずに ack し、ログに残す。
4. 取り込みは `r2://<資料群>/<ファイル名>` で呼ぶ。キーの文字列をシェルやパスにそのまま渡さない。

### 失敗の扱い

| 状況 | 判断 | 動き |
|---|---|---|
| 取り込み成功（終了コード 0） | 完了 | 埋め込みへ進み、成功したら ack |
| PDF が読めない（終了コード 3。`documents.status = 'failed'`） | 何度やっても同じ | **ack する**（失敗は DB の `failure_reason` に残る） |
| DB・R2・Gemini の一時的な失敗（終了コード 1） | 直るかもしれない | retry（遅延付き）。`max_retries` に達すると、DLQ が無いので消える（公式の記述。実測はしていない）。突き合わせが拾う |
| 設定の誤り（終了コード 2） | 直らない | ack せず、WARNING 以上のログで知らせる |
| R2 にオブジェクトが無い（削除済み・名前違い） | 再試行しても同じ | ack して捨てる |
| Job が途中で落ちた | 不明 | ack していないので、`visibility_timeout` 後に再配信される。冪等なので安全 |
| 同じ内容が重複して届いた | 想定内 | ハッシュが同じなので「変わらない」で終わる |
| 同じキーに別の内容が上書きされた | 更新 | ハッシュが変わり、チャンクが入れ替わる。埋め込みは新しいチャンクだけ作る |

通知は取りこぼしうる（無料プランの保持は 24 時間）ので、定期の突き合わせ（第 1 版）を別に持つ。**状態の持ち主は DB の `documents` で、Queue ではない。**

## 権限

| 主体 | 持たせるもの | 持たせないもの |
|---|---|---|
| `docunavi-ingester`（第 2 版の Job の SA） | 上の表の 4 つの Secret への `secretAccessor`（Secret 単位） | プロジェクト全体のロール、R2 への書き込み、有料キー。SA の JSON キーは作らない |
| `ingest-queue-scheduler`（第 2 版の Scheduler の SA） | この Job への `roles/run.invoker` だけ（これだけで足りた。`actAs` の 403 は出なかった）。Cloud Run の Jobs API の `:run` を、**OAuth アクセストークン認証**で呼ぶ（OIDC ID トークンは `run.googleapis.com` の Jobs API では拒否された） | — |
| Cloudflare の pull トークン | Queues の Read + Write（この口座全体） | R2 や他の製品の権限 |

- Claude の日常の ID（`docunavi-viewer`）には、Job を**実行する**権限までを検討する。作成・更新・IAM は、これまでどおりあなたが実行する。
- Cloudflare 側（Queue と通知の規則の作成）は書き込みなので、あなたの権限で行う。

## 費用

いずれも見積りで、公式で要再確認。

- Queues: 数分おきの pull は 1 日数百回。無料プランの 10,000 操作 / 日に収まる見込み。
- Cloud Scheduler: 1 ジョブあたり月 $0.10、無料枠は請求先アカウントあたり 3 ジョブ（すでに超えているので、1 つ足すと +$0.10/月の見込み）。ジョブ数ベースで、実行回数には依存しない（利用者が貼った情報。公式の料金表は未確認）。
- Cloud Run Job: 空の回は 10〜12 秒（2026-10-26 の実測）。無料枠の範囲の見込み（未確認）。
- 埋め込み: 資料を足したときだけ。上限は `embed` の `--max-chunks` `--max-calls` で抑える。いまの Job は Vertex AI で呼ぶ設定。
  無料のキー `GEMINI_API_KEY` で呼ぶ設定なら、無料枠の範囲で課金は出ないが、枠が尽きると 429 で止まり、埋め込みは終了コード 1 で終わる（次の実行が続きから進む）。有料キーは渡さない。
- GCP の無料クレジットは、Gemini API には使えない可能性が高い（公式の請求の説明を、利用者が AI Studio で確認した範囲。等級 B）。クレジットが払うとは考えない。

## 運用の注意

- **テスト用のキーは、バケット直下・スラッシュなし（例: `ingest-probe-1.txt`）にする。** `_ingest-test/` のようなプレフィックスは使わない。
  `docunavi-ingest-sync` は、バケット直下のプレフィックスをすべて「資料群」として扱う（`r2_store.collections()`。`hero/` だけは、2026-11-08 から `app/r2_store.py` の `NON_COLLECTION_PREFIXES` で除く）ので、`_ingest-test/x.pdf` は本番の検索に取り込まれて埋め込まれ、
  `_ingest-test/x.txt` は取り込みが終了コード 1 で終わって、その回の埋め込みを止める。直下のキーは資料群にならない。規則は `prefix=ingest-probe` で絞る。確認したら、テスト用のキーは消す。
- **Cloudflare MCP（`cloudflare`）で Queues と R2 の通知を扱うには、認可のやり直しが要る。** いまは user スコープの登録で、認可は無い（2026-11-15。[access-separation.md](access-separation.md) の「MCP」）。既定の Minimal では製品のスコープが無く、Queues・R2 は 403 になる（ゾーンも Workers も同じ）。
  `/mcp` の **Reconnect は保存済みのトークンを使い直す**ので効かない。手順: `/mcp` → `cloudflare` → **Clear authentication** → **Authenticate** → 最初の画面の **Advanced** → 「Edit base scopes」に
  `queues.write workers-r2.write`（スペース区切り。Minimal のまま）→ Continue → 次の画面の許可が 3 から 5 に増えたことを確かめて Authorize。
  次の画面の「Edit Permissions」には、最初の画面で要求した分しか出ないので、そこでは足せない。「Full access」は広すぎるので使わない。広げた認可を狭め直すかは、利用者が決める（R2 の write は広い。狭めるなら同じ手順の逆）。
  スコープ名は、403 のメッセージの「Reconnect and grant one of: …」に出る名前をそのまま使う。
- **通知は遅れることがあり、順番も保証されない**（下の「実測した通知」）。反映が数分遅れても壊れないこと（突き合わせの Job が最後の砦）、到着順に頼らず `eTag` や `eventTime` で新旧を決めること。

## 未確認

- **いまの設定で:** 埋め込みの呼び出しが実際に起きたか、Vertex AI で通っているか（2 つの Job とも、設定だけを確認。ログは見ていない）。
- **第 1 版の通し:** PDF を 1 件足して検索に出るまでと、壊れた PDF の分岐を、本番で確かめた記録が無い。
- **第 2 版の worker:**
  - 指定する再試行の待ち・batch・可視時間が、実際に効くか（切り替えの C3 は、再試行も batch の複数件も通っていない）。
  - `max_retries` を超えたメッセージの扱い（DLQ なしだと破棄される、という貼り付けの情報は等級 C）と、可視時間切れによる再配信が `max_retries` に数えられるか。
  - 通知が遅れたとき、何回の実行で拾えるか。
  - 埋め込みの同時実行は、実際には走らせていない。
- **通知:** 切り替えの C4 で、最初の通知が消えた原因。2026-10-25 に遅れた理由（規則の作成直後の初回だけか、配信の揺れか）。ダッシュボードのアップロードで届くか（未試験）。
- **公式に書かれていないこと:** 通知が少なくとも 1 回届くのか（重複や欠落）、順序の保証、`suffix` が大文字小文字を区別するか、pull トークンを 1 つのキューに絞れるか、アカウントが Workers の無料・有料のどちらか、Cloud Scheduler の最短間隔（5 分おきは動いた。1 分刻みが許されるかは、公式で確認できていない）。

## 記録

進め方の段（0〜5）と実施:

| 段 | 内容 | 実施 |
|---|---|---|
| 0 | この文書。決めたことを埋める | 済み |
| 1 | 第 1 版の入口を、偽の取り込みと偽の埋め込みで実装し、テストする（終了コードごとの分岐、0・3 で埋め込む、1・2 で埋め込まない、を網羅） | 済み（2026-10-21） |
| 2 | Job・SA・Secret を作り、手動で 1 回実行して確かめる | Job は実在する（実施日の記録は無い） |
| 3 | PDF を 1 件 R2 に足して Job を手動実行し、検索に出るまでを通しで確かめる。壊れた PDF の分岐も 1 回通す | 記録が無い（上の「未確認」） |
| 4 | Scheduler を作って定期実行にする | 動いている（`docunavi-ingest-sync-hourly` は 2026-10-30 のログに起動の記録） |
| 5 | 第 2 版: Queue と通知の規則を足す | 済み（2026-10-25〜26。下の 2 つの節） |

### 公式で確かめたこと（Cloudflare、2026-10-21 に資料を検索）

| 項目 | 内容 |
|---|---|
| イベント | `object-create`（`PutObject` `CopyObject` `CompleteMultipartUpload`）と `object-delete`。メッセージは `account` `action` `bucket` `object.key` `object.size` `object.eTag` `eventTime`（`copySource` は `CopyObject` だけ） |
| 絞り込み | 規則に `prefix` / `suffix` を付けられる（正規表現は不可）。バケットあたり 100 規則まで。重なる規則は作れない |
| pull | HTTP の POST で pull と ack。短いポーリング（空なら空の応答がすぐ返る）。`batch_size` 既定 5・最大 100、`visibility_timeout` 既定 30 秒・最大 12 時間。ack しないと `visibility_timeout` 後に再配信。`retries` で明示的に戻せ、遅延も指定できる |
| 認証 | Queues の `read` と `write` の**両方**が要る（ack がキューの状態を書き換えるため）。公式の手順は「アカウントの Queues の編集」で、1 つのキューに絞れるかは確認できなかった |
| 再試行 | `max_retries`（既定 3）に達したメッセージは、DLQ が無ければ**消える**。DLQ は同じ管轄のキュー。消費者が無い DLQ のメッセージは 4 日で消える |
| 無料プラン | Queues は無料プランにも付き、1 日 10,000 操作（読み・書き・削除の合計）。**保持は最長 24 時間**（有料は 14 日） |
| 料金（有料時） | pull の操作は 100 万回あたり $0.40 |

### 実測した通知（2026-10-25、証拠等級 A）

- **メッセージの形。** Cloudflare の API（`PUT /accounts/{id}/r2/buckets/{bucket}/objects/{key}`）で置いた約 6 秒後に、Queue（`http_pull`、`batch_size` 1）から 1 件取れた。
  本文は JSON の**文字列**（`body` を `JSON.parse` する）で、キーは `account` `bucket` `eventTime` `action` `object`（`key` `size` `eTag`）。例（`account` は伏せた）:
  `{"account":"<伏せた>","bucket":"docunavi-documents","eventTime":"2026-10-24T20:12:23.200Z","action":"PutObject","object":{"key":"ingest-probe-1.txt","size":15,"eTag":"…"}}`。
  メタデータは `CF-Content-Type: json` だけ（`CF-sourceMessageSource` は無い。API で直接入れたメッセージにだけ付く）。`attempts` は 0 から。時刻は UTC。
- **`object.key` は生の UTF-8 の文字列で、パーセントエンコードは無い**（`tests/test_ingestion_queue_worker.py` のコメントに、実測の記録。日付は書かれていない。上の例は ASCII のみ）。`eTag` と `size` は、突き合わせ（DB の登録済みの版との比較）に使える。
- **遅れと順番。** wrangler の `r2 object put --remote` で置いた分（`eventTime` 20:07:05Z、6 バイト）は、約 3 分待った pull 4 回がすべて空で、**約 6 分 15 秒後（20:13:20Z ごろ）にようやく Queue に入った**。
  その間に API で置いた分（20:12:23Z）は約 6 秒で届いていて、**後に置いた方が先に着いた**。wrangler の経路が通知の対象外ということではない。
- Queue に直接入れたメッセージ（`POST .../messages`）の pull と ack は正常だった。

### 本番への切り替え（2026-10-26）

第 2 版を本番に切り替えた。時刻はすべて JST。確認は 1 回ずつの実測（証拠等級 A）。当時の Job のイメージは `docunavi-ingest:8a9ba33` で、Scheduler は第 2 版が 5 分おき、第 1 版が毎時 0 分。ほかの設定は、上の「いまの構成」と同じ。

| 段 | 時刻 | 結果 |
|---|---|---|
| C1 | 00:18 | `--apply` なしで Job を実行。設定の確認が通り、終了コード 0（イメージに `queue_worker` があり、Secret を読めた） |
| C2 | 00:19 | 空の Queue で実行。取り込み 0 件、ack 0 件、終了コード 0（トークンと Queue に届く） |
| C3 | 00:21 | 9 バイトの `.txt` を置いた約 19 秒後に Job が pull。キーが不正として取り込まずに捨て、ack 1 件、終了コード 0。置いたオブジェクトは削除した |
| D1 | 00:26 | 本番の規則を作成（上の「いまの構成」）。作る前に、検証用の規則（接頭辞 `ingest-probe`）を先に削除した（重なる規則は拒否される、という公式の API 仕様〔証拠等級 B〕による）。読み戻して、規則が 1 件だけであることを確かめた |
| C4 | 00:26〜 | 合成の PDF（英語 1 ページ、2 チャンク）を `ingest-probe/ingest-probe-c4-20261026.pdf` に置いた。キュー経由で取り込まれ、検索（`search_documents`）で合言葉が見つかった。**Job は計 3 回実行した。最初の通知は消えていた**（最初に置いたときのメッセージが届かなかった。原因は未特定。「起きたこと」は等級 A、理由の説明は等級 C）ので、1 回余計に実行した。後始末として、R2 のオブジェクトと DB の文書 1 件を、利用者の承認のうえで削除した |
| D2 | 01:15 | Scheduler が 01:15:00 に Job を起動。実行 `docunavi-ingest-queue-47ggh` が `docunavi-ingester` で動き、1/1 完了。空の実行は 10〜12 秒。01:20 の回は読んでいない |

**その後の起動の記録（2026-11-20 の gcloud の読み取り、A）:**

- Scheduler のログでは、`docunavi-ingest-queue-every-5min` の最後の起動は 2026-11-11 09:45 JST（それ以降は 2026-11-20 まで無い）、`docunavi-ingest-sync-hourly` は 2026-11-11 09:00 JST のあと 2026-11-15 00:00 JST だけ。
- `docunavi-ingest-queue` の最後の実行（`docunavi-ingest-queue-s2v7x`、2026-11-16 00:27 JST）には、`EMBEDDING_USE_VERTEXAI` の設定がある。
- `docunavi-ingest-sync` の 2026-11-15 00:00 JST の実行（`docunavi-ingest-sync-q7b99`）には、`EMBEDDING_USE_VERTEXAI` が無く、イメージも今の Job の定義と別のダイジェスト。2026-12 の 3 回の実行の設定は見ていない。
