# ロードマップ

順序と状態だけを置く（2026-11-18 に圧縮。設計・測定は各文書、完了の経緯は Git の履歴）。決定は [decisions/](decisions/README.md)。
目的は、DB を使うアプリへ育てることと、Cloudflare・R2・Cloud Run などを実際に動かして学ぶこと。日付つきの数字は、その日付のまま。

## 現状（2026-12-26）

- **構成:** 画面は Worker `docunavi`、認証は Worker `docunavi-api`（Better Auth）、API は Cloud Run の FastAPI、DB は Prisma Postgres `docunavi-prod`（Free・東京・pgvector）、PDF 原本は R2。[architecture.md](architecture.md)。
- **本番の版:** 2026-12-26 の時点で、API・中継・画面・認証とも、2026-12-25 に配備したコミット `6184c12`。リビジョン・設定・画面で確かめたことは [deploy.md](deploy.md) の「本番のいま」。
- **PDF の保存名を資料名にする中継**（[decisions/0013](decisions/0013-pdf-via-same-origin-relay.md)）: 実装済み（2026-11-18）で、本番に出ている。本番の画面で PDF が開くことは、2026-12-25 に確かめた（作業の記録）。**未確認:** 保存名、`#page=N`、CPU・1102。
- **PDF ビューアの連続スクロール化:** 実装済みで、本番に出ている。中身とローカルの確認は [decisions/0014](decisions/0014-pdfjs-viewer.md) の「追記（2026-11-20）」。**未確認:** Safari・Firefox、スマホ、本番での見え方。
- **Prisma Free（月 200,000 操作）:** 2026-11-15 の Console で 197,536 / 200,000（利用者の貼り付け、等級 A）になり、2026-11-18 の引き継ぎの記録では本番 API は 503。停止は、2026-12-25 には解けていた（作業の記録）。止まることは利用者が受け入れ済み（[decisions/0012](decisions/0012-accept-prisma-free-limit-and-cut-operations.md)）。**未確認:** 更新後の使用量（下の「日付待ち」）、止まったときに認証も止まり画面から使えなくなるか、超過時が課金か停止か。未追跡のローカルメモ `ops/HANDOFF_prisma_usage.md` は記録として引用しない（2026-12-01 の後に削除する予定だったが、2026-12-26 にまだある）。
- **環境は本番とローカルだけ:** 検証環境 `docunavi-gcp-*`（AlloyDB Express）は、2026-12-31 に利用者の決定で削除した。次は、本番の DB を Prisma Postgres から AlloyDB Express へ移す（PSC は使わない）。認証は DB と同時に、画面はそのあとに Cloud Run へ移す（[decisions/0018](decisions/0018-alloydb-express-and-auth-on-cloud-run.md)）。検証環境の記録は [alloydb-test-env.md](alloydb-test-env.md)。
- **本番 DB の件数**（2026-11-09、読み取り、等級 A）: `documents` 80、`chunks` 2,313（すべて埋め込み済み）、`user` 2 行（人数ではない）。
- **取り込み:** 突き合わせ `docunavi-ingest-sync` は週 1 回（日曜 00:00 JST）で、2026-12-06・12-13・12-20 に成功。Queue の `docunavi-ingest-queue` の Scheduler は一時停止のまま（2026-12-26 の読み取り、等級 A。[r2-ingest-design.md](r2-ingest-design.md)）。「続けて聞く」の質問の自動生成は配備済みで有効（[architecture.md](architecture.md)。Job 経由の実行は未確認）。
- **履歴の削除:** 週 1 回（日曜 03:00 JST、7 日、`--apply`）。2026-12-06・12-13・12-20 の定期実行が成功し、削除した会話は 25 件・0 件・0 件（2026-12-26 の読み取り、等級 A）。会話が実際に消えることを確かめた。[deploy.md](deploy.md) の「D. 会話履歴の削除」。
- **バックアップ:** 週 1 回（日曜 00:00 JST）、R2 へ。2026-12-06・12-13・12-20 に成功（2026-12-26 の読み取り、等級 A）。手順・規則・復元は [pg-backup.md](pg-backup.md)。失敗の通知（アラート 2 本）は作成済みで有効、月次の保持のライフサイクル規則も入れ替え済み（2026-11-20、ホストの報告）。**未確認:** Prisma への復元（検証は別の pgvector まで）、期限削除、通知の到達。実行されなかった週は通知できないので、毎週月曜に最新のキーの日付を見る。
- **配備の経路:** `deploy/<タグ名>` の push で Cloud Build（承認必須）が 0% で配備し、100% への切り替えと戻しは `scripts/preview.sh`（利用者）。Worker は手動の `deploy.yml`。[deploy.md](deploy.md)。**未確認:** GitHub のタグ保護（未設定）。
- **`TEST_LOGIN_TOKEN`:** 使うときだけ入れて、終わったら削除する（2026-12-26 に利用者が決定。`scripts/prod_check.sh` の動きと同じ。[testing.md](testing.md)）。本番にいま設定されているかは未確認。
- **監視設定:** ログベース指標 4 つ（`chat_requests_total` `chat_failures_total` `chat_total_ms` `chat_smalltalk_total`）とアラート 2 本を 2026-11-09 に作成（利用者の報告。[deploy.md](deploy.md) の「保留中の運用の準備」6）。**未確認:** 通知の到達、指標の値が増えること。
- **接続数:** プール上限は docunavi=2・docunavi-mcp=1（2026-11-09、利用者の決定。根拠と測定は [decisions/0011](decisions/0011-db-connection-pool-limits.md)）。
- **速度（2026-11-09）:** 時間の約 78% は回答の LLM、約 19% は検索。補完モデルの変更は費用が約 25〜27% 増えるので不採用。

## 日付待ち

| 日付 | 内容 | 場所 |
|---|---|---|
| 2026-12-01（過ぎた） | Prisma Free の更新。更新後の使用量の測定は、2026-12-26 の時点で未確認 | [decisions/0012](decisions/0012-accept-prisma-free-limit-and-cut-operations.md) |
| **2027-01-19 23:59 JST** | トークン 2 つの期限切れ。① R2 の親トークン（作り直して保存する） ② Queue の pull トークン（作り直し、Secret のバージョンを増やして Job の固定を付け替える） | ① [r2-key-issuer.md](r2-key-issuer.md) ② [r2-ingest-design.md](r2-ingest-design.md) |
| 2027-01 中 | Cloudflare の API トークンの作り直し（期限 2027-02-06） | [.claude/rules/secrets.md](../.claude/rules/secrets.md)、[deploy.md](deploy.md) |
| 2027-05-17 ごろ | 開発コンテナのマシン ID の Client Secret の期限切れ（期限は計算。画面では未確認） | [.claude/rules/secrets.md](../.claude/rules/secrets.md) |
| 未定 | `budget-guard` の `DRY_RUN` を `false` に戻す時期 | 下の「予算ガード」 |

## 条件待ち・受動確認

- **条件待ち:** 利用者向けの SaaS 管理の要件（⑤）。署名付き URL は作らない方針（認証ヘッダー付きで取る）。
- **判断待ち（未着手。2026-11-20 に利用者の指示で記録）:** 利用者が自分の API キーを持ち込める機能（BYOK）と、接続ごとの利用状況の画面。**今は着手しない。** 回答の生成がサーバー側なので、利用者のキーを API が受け取る・預かる設計になる。接続ごとの記録は、Prisma Free の操作数の予算（[decisions/0012](decisions/0012-accept-prisma-free-limit-and-cut-operations.md)）を使う。始める前に [target-architecture.md](target-architecture.md) を読み、利用者に確認する。
- **受動確認（起きたときにログで見る）:** 新しい PDF の取り込みの書き込み、Better Auth のトークン期限切れ後の更新、有料キーへの切り替えと 60 秒の保持・別モデルへの切り替え（ログ `app.agents.resilience`）。

## 段階の状態（2026-10-13 の計画の番号のまま）

| 段階 | 内容 | 状態 |
|---|---|---|
| 0 | Cloud Run に 1 コンテナで配備 | 済み（2026-10-20）。`--max-instances`・予算アラート・閲覧用の ID も設定済み |
| 1 | Postgres と履歴の保存先 | 済み。2026-11-08 に旧 DB から Prisma Postgres へ移した（DB は `DATABASE_URL` だけに依存させていた） |
| 2 | 認証 | 済み。2026-11-08 から本番は Better Auth |
| 3 | Cloudflare の前段（独自ドメイン・レート制限） | 廃止（2026-11-09。[decisions/0009](decisions/0009-drop-custom-domain-and-worker-front.md)） |
| 4a | R2 に原本を置き、取り込む | 済み（2026-10-21。`PDF_STORE=r2`）。資料は全員共通（アップロードは作らない。作る段で見直す） |
| 4b | 取り込みの自動化 | 済み（2026-10-26。R2 通知 → Queue → Cloud Run Job）。[r2-ingest-design.md](r2-ingest-design.md) |
| 4c | ハイブリッド検索・リランカー・GraphRAG・引用 | 済み。検索の 3 つは配備済み（下の「検索」）。引用（文末の `[n]` と根拠の語句。[api.md](api.md)）は 2026-11-09 に配備（利用者が実行）。限界と未確認は表の下 |
| 5 | フロントの分離 | 済み。Next.js 化（2026-10-25）、Worker へ（2026-11-08） |

4c（引用）の限界と未確認:

1. **限界:** 本文の作り話は直らない。実 API の 5 問（各 1 回、等級 A）のうち 1 問で、本文に無い期限が作られた。
2. **未確認:** 本番の画面で、本文の引用（`[n]`）が消えて見えること（2026-11-17 に本番の画面を 1 回見たスクリーンショットには `[n]` が出ていないが、生の文に `[n]` があったかは分からない）。
3. **未確認:** 本番での、PDF 上の根拠の強調（[decisions/0014](decisions/0014-pdfjs-viewer.md)）。

## 実装順序 ①〜⑧ の状態

| 番 | 項目 | 状態 |
|---|---|---|
| ① | Next.js 化 | 完了（2026-10-25） |
| ② | 本番での切断 → LLM 取り消し | 確認済み（2026-10-25、等級 A）。h2c の本番（`docunavi-00016-ces`）で停止ボタンを押すとログに取り消しが出る。HTTP/1.1 のリビジョンでは効かない |
| ③ | Cloudflare Worker（`api.` → Worker → Cloud Run） | 廃止（2026-11-09。[decisions/0009](decisions/0009-drop-custom-domain-and-worker-front.md)） |
| ④ | Go の SSE 中継 | 完了（利用者の判断、2026-11-09）。本番に配備済み（2026-10-25。`/chat/stream` だけ。本文上限・レート制限・詰まった下流の切断は 2026-11-09）。確認と未確認は表の下 |
| ⑤ | Django（SaaS 管理） | 学習用の試作 `ops/django-saas/`（本番には入れない）。本番は条件待ち。`docunavi-admin` は 2026-11-08 に廃止（[decisions/0003](decisions/0003-django-only-for-operator-admin.md)） |
| ⑥ | `--use-http2` + hypercorn（h2c） | 本番に適用済み。SIGTERM で終わらない問題は `python -m app.serve`（Dockerfile の CMD）で直し、2026-11-09 に配備（`app/serve.py`）。**未確認:** 本番での SIGTERM の挙動（約 6 秒で終わるか） |
| ⑦ | （欠番） | 廃止。番号は参照のために残す |
| ⑧ | ロール別 PDF グループ制御 | フェーズ 1〜3 は完了。本番は 2026-10-26 から `ACCESS_MODE=enforce`（2026-12-26 の読み取りでも `enforce`、等級 A）。確認と限界は表の下 |

④（Go の SSE 中継。詳細は [ops/sse-relay/README.md](../ops/sse-relay/README.md)）:

1. **確かめた（2026-11-09、各 1 回、等級 A）:** 本番の中継への認証なしの POST で、2 MiB の本文が 413、12 回目の連続 POST が 429 を返した（コミット `b959801` の記録。LLM は呼んでいない）。
2. **本番に同時数の上限は適用しない**（[decisions/0005](decisions/0005-go-sse-relay-without-prod-limit.md)）。
3. **未確認:** 100 本超の負荷、長い回答での逐次表示、2 台のときの数え方。

⑧（ロール別 PDF グループ制御。計画は [access-control-plan.md](access-control-plan.md)、仕様は [configuration.md](configuration.md)）:

1. 割り当ては `python -m app.access_admin`（既定は確認だけ、`--apply` で書く）。
2. 2026-10-26 という日付は、コミット `dae006b` の記録による（切り替えの操作そのものの記録は無い）。
3. 2026-11-09 に本番で範囲の確認を各 1 回行った（テスト用ログインで、Google ログインの利用者ではない）。結果と限界は [decisions/0002](decisions/0002-role-based-collection-access.md) の「追記（2026-11-20）」。

番号の無い項目:

- **読み取り API の Go 化**（[decisions/0017](decisions/0017-go-read-api-for-speed.md)）: 採用（2026-11-25）。実装とローカルの検証は済みで、未配備（2026-11-26 の記録。[ops/read-api/README.md](../ops/read-api/README.md)）。配備と本番の DB への書き込みは、それぞれ承認を得てから。
- **認証の BFF**（[decisions/0016](decisions/0016-auth-bff-in-web-worker.md)）: 提案（2026-11-21）。利用者の判断待ちで、コード・設定は未着手。

ほかに本番にあるもの: MCP `docunavi-mcp`（[mcp-tool-design.md](mcp-tool-design.md)）、別モデルへのフォールバック（実際に切り替わった回は未見）、有料キーへの切り替え（本物の 429 は未見）、予算ガード。

## 検索（設計は [search-design.md](search-design.md)）

- ハイブリッド（BM25 + RRF）・リランカー・GraphRAG は、3 つとも本番で既定 on（2026-11-01。[0007](decisions/0007-graph-rag-default-on.md)）。MCP はベクトル検索のまま。
- 実 API での比較（2026-11-01）は、[search-design.md](search-design.md) の「現状」。
- **限界・未確認:** RRF の重みとリランカーの配合は結果を見る前に固定した値のまま。GraphRAG は本番の資料で辺が 0 本で、効果は評価専用の資料でしか測っていない。チャンクが数千を超えたら、DB の全文索引への移行を測る。

## 予算ガード（2026-11-09 の読み取り。現在値は未確認）

- 月 ¥3,000。`budget-guard` は `DRY_RUN=true`（等級 A）。**この間は、上限に届いても課金を外さない。** 過去に `false` で外れた記録がある（2026-10-31〜11-01）。`false` に戻す時期は未決。条件と確認は [deploy.md](deploy.md) の「保留中の運用の準備」5。`false` への切り替えは、課金の再開が実際に確認できるまで行わない。
- 課金の再開用の `budget-guard-disarm` は、2026-12-19 に `imagen-app-2026` と一緒に削除した（[access-separation.md](access-separation.md)）。
- 未確認: 前払い ¥800 が費用に数えられるか、発動時の費用の内訳。

## 方針

- 1 段ずつ足し、毎回「動く状態」を保つ（`pytest`・`npm test`・`docker compose up`）。先回りしてリファクタしない。
- 設定が空なら従来どおり動く（モックモード）。DB は普通の Postgres + pgvector で、`DATABASE_URL` だけに依存する。

## 今はやらないこと

- `app/api/routes.py` の LLM エラー分類の分離（分ける理由が出るまで保留）。
- 環境変数の読み取りの集約（settings）。変数群がさらに増えたときに行う（数値の読み取りだけは、2026-12-25 に `app/env.py` へ共通にした。`d4866fd`）。
