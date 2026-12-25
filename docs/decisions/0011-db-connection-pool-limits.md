# 0011 DB の接続プールの上限を、docunavi=2・docunavi-mcp=1 にする

- 状態: 配備済み（2026-12-26 に、配信中のリビジョンの環境変数で確認、証拠等級 A。docunavi=2・docunavi-mcp=1）
- 今と違う点（2026-12-26）: 最大インスタンス数は、`docunavi` が 2、`docunavi-mcp` が 1（2026-12-26 に確認、A。追記の「未確認」は解けた）。Job の時刻と重なりは、下の「追記」が新しい。
- 日付と決めた人: 2026-11-09（利用者）

## 背景
本番 DB（Prisma Postgres Free）のプール側の接続上限は 10。Cloud Run の `docunavi`（最大 2 インスタンス）、`docunavi-mcp`、Cloud Run Job が同じ DB につなぐので、既定の `DATABASE_POOL_MAX_SIZE=3` のままだと、重なったときに上限を超えうる。

## 決定
- 本番の `DATABASE_POOL_MAX_SIZE` は、`docunavi`=2、`docunavi-mcp`=1。コードの既定（3）は変えない（[configuration.md](../configuration.md)）。取り込みなどの CLI は 1 接続。
- Hyperdrive（認証 Worker の接続）の接続先は、直接ホスト・上限 5 で余裕が無い。変更しない。
- 利用が少ないので（`chat_metrics` が 30 日で 2 件、2026-11-09）、これ以上の調整はしない。

## 根拠（2026-11-09、証拠等級 A）

**接続数:** 当時の最大は、日曜 03:00 JST の Job 3 本（`history-cleanup` `ingest-queue` `ingest-sync`）で、4 本は同時にならない。接続は docunavi 2 × 2 + mcp 1 + Job 3 本（各 1 と仮定）= 8 で、上限 10 に収まる。Job の重なりは実行履歴から読んだ（Scheduler の設定は、閲覧用の権限で読めない）。

**待ち時間:** 同時 2 件までは、上限 2 と 3 で差が小さい。エラーは 0。

| 同時の件数 | 上限 1 | 上限 2 | 上限 3 |
|---|---|---|---|
| 2 件まで（中央値） | — | 202 ms | 196 ms |
| 4 件 | — | 379 ms | 262 ms |
| 16 件 | 3029 ms | 1462 ms | 1199 ms |

測り方: 本番 DB（読み取り専用）への検索 1 回ぶんを、開発コンテナから 3 波ずつ流した。1 回ぶんは、KNN と軽い問い合わせの 2 回の借り出し（埋め込み API は呼ばない）。

**配備:** `docunavi`（`DATABASE_POOL_MAX_SIZE=2`）と `docunavi-mcp`（`=1`）を 0% で配備し、`/health`・環境変数・起動ログを確かめてから 100% にした。本番の `/chat` 1 回（200、`hit_count=2`）と MCP の検索 1 回（200）も確認した。

## 結果と限界
- **未確認:** Cloud Run 上での待ち時間（測ったのは開発コンテナから）、LLM を含む `/chat` の同時負荷、Job の接続数（各 1 は仮定）。
- Job の本数・実行時刻を変えたら、重なりと合計（上の 8）を計算し直す。

## 出典
[configuration.md](../configuration.md) の `DATABASE_POOL_MAX_SIZE`、[mcp-tool-design.md](../mcp-tool-design.md)、[roadmap.md](../roadmap.md) の「接続数」

## 追記（2026-11-20）: 根拠の前提が変わった点

決定の値は変わっていない。「根拠」のうち、Job の実行時刻の前提が変わった。数え直しても、接続数は上限 10 に収まる（計算。実測ではない）。

### 本番の値（gcloud の読み取り、証拠等級 A）

| サービス | 100% を受けているリビジョン | 接続プールの上限 |
|---|---|---|
| `docunavi` | `docunavi-00091-juj` | `DATABASE_POOL_MAX_SIZE=2` |
| `docunavi-mcp` | `docunavi-mcp-00004-qif` | `DATABASE_POOL_MAX_SIZE=1` |

- どちらも `DB_BACKEND=pg`。`docunavi-mcp` の値は、[mcp-tool-design.md](../mcp-tool-design.md) の 2026-11-09 の記録と同じ。
- リポジトリにも、`DATABASE_POOL_MAX_SIZE` の値をその後に変えた記録は無い（`app/pg.py`、[configuration.md](../configuration.md) を grep）。
- `docunavi` の最大インスタンス数 2 は、[configuration.md](../configuration.md) の同日の確認（A）による。
- **この追記では未確認:** `docunavi-mcp` の最大インスタンス数（1 は前提）と、Job の接続数（CLI は設定に関係なく 1 接続）。

### Job の時刻と重なり

「根拠」の 3 本は、2026-11-09 の実行履歴。その後、DB の操作数の削減で、同期とバックアップを週 1 回にし、`docunavi-ingest-queue` の定期実行を一時停止した（[0012](0012-accept-prisma-free-limit-and-cut-operations.md)）。

| Job | 文書の上の時刻 | 最後の実行 | Scheduler の設定 | 根拠（等級） |
|---|---|---|---|---|
| 同期 `docunavi-ingest-sync` | 週 1 回、日曜 00:00 JST | 2026-11-14 15:00 UTC（日曜 00:00 JST） | `docunavi-ingest-sync-hourly`: cron `0 0 * * 0` | 実行は [configuration.md](../configuration.md) の 2026-11-20 の記録（A） |
| バックアップ | 週 1 回、日曜 00:00 JST | この追記に記録なし | `docunavi-pg-backup-daily`: cron `0 0 * * 0` | 時刻は [pg-backup.md](../pg-backup.md) |
| `docunavi-ingest-queue` | 一時停止 | 2026-11-15 15:27 UTC | `docunavi-ingest-queue-every-5min`: PAUSED | 実行は [configuration.md](../configuration.md) |
| 履歴掃除 `docunavi-history-cleanup` | 週 1 回、日曜 03:00 JST | 2026-11-14T18:00:27Z（2026-11-15 03:00 JST。日曜）。完了、削除 0 件 | 読み取りなし | 時刻は [deploy.md](../deploy.md) の「D. 会話履歴の削除」の手順の記述。実行は gcloud の読み取り（2026-11-20、A） |

- Scheduler の設定は、コンテナの閲覧用の権限では読めない。表の値は、2026-11-20 にホストの Claude が読んだ報告で、この追記では再確認していない（[pg-backup.md](../pg-backup.md)、[roadmap.md](../roadmap.md)）。cron の `JST` は、Job の最終実行からの推定。
- `docunavi-ingest-queue` の最後の実行は、一時停止の記録より後（理由は未確認）。

時刻を変えたときに重なりを計算し直した記録は無い（未確認）。上の表の前提で数えると、次のとおり（Job は各 1 接続と仮定）。

- 日曜 00:00 JST: docunavi 2 × 2 + mcp 1 + Job 2 本（同期・バックアップ）= 7
- 日曜 03:00 JST: docunavi 2 × 2 + mcp 1 + Job 1 本（履歴掃除）= 6

### そのほか

- **操作数の上限:** 接続数とは別に、Prisma Free の月 200,000 operations が、本番 DB の制約として問題になった。使用量・受け入れの決定・未確認の点は [0012](0012-accept-prisma-free-limit-and-cut-operations.md)。
- **Hyperdrive:** `workers/api/wrangler.jsonc` は引き続き Hyperdrive を束縛し、`workers/api/src/index.ts` はリクエストごとに `max: 1` のプールを作る。「決定」の「直接ホスト・上限 5」は 2026-11-09 の値。Cloudflare 側の設定なのでリポジトリからは見えず、現在は未確認。
- **対象外:** 検証環境（[architecture.md](../architecture.md) の「検証環境（AlloyDB Express）」）は別の DB で、この決定の対象外。
