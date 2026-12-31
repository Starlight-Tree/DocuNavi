# 0018 本番の DB を AlloyDB Express に、画面と認証を Cloud Run に移す（環境は本番とローカルだけ）

- 状態: 配備済み（2026-12-31 に、DB・認証・画面とも切り替えた。使わなくなった Cloudflare の Worker 2 つ・Hyperdrive・Prisma Postgres は、まだ消していない）
- 日付と決めた人: 2026-12-31（利用者）
- 関係: [0011](0011-db-connection-pool-limits.md)（接続プール）、[0012](0012-accept-prisma-free-limit-and-cut-operations.md)（Prisma の操作数の上限）、[0016](0016-auth-bff-in-web-worker.md)（認証の BFF。提案のまま）。0012 は、この決定で置き換え済み。0011 の接続数は、新しい DB では数え直していない

## 背景
- 環境が 3 つ（本番・検証・ローカル）あり、紛らわしかった。検証環境 `docunavi-gcp-*` は、直近 31 日で API の要求が 1 件しか無かった（2026-12-31、Cloud Monitoring、証拠等級 A）。
- その検証環境が、使わなくても費用を出していた。Private Service Connect（PSC）の接続口が 1 時間 ¥1.592、月 約 ¥1,180（東京の単価からの計算。請求の内訳は見ていない）。
- 本番の Prisma Postgres（Free）は月 200,000 操作で止まる。2026-11 に上限へ届き、12 月まで使えなかった（[0012](0012-accept-prisma-free-limit-and-cut-operations.md)）。

## 決定
1. **環境は本番とローカルだけにする。** 検証環境は削除した（2026-12-31。記録は [alloydb-test-env.md](../alloydb-test-env.md)）。
2. **本番の DB を AlloyDB Express（`docunavi-express`、東京、PostgreSQL 18）に移す。** StoreChat（別の個人プロジェクト）と同じ種類の DB。
3. **接続は AlloyDB Auth Proxy を通す。PSC は使わない。** Auth Proxy は、API などと同じ Cloud Run のインスタンスの中で動かし、アプリは `127.0.0.1:5432` につなぐ。暗号化とサーバーの確認は Auth Proxy が、誰がつないでよいかは IAM（`roles/alloydb.client`）と DB のパスワードが受け持つ。
4. **認証は、DB と同時に Cloud Run（`docunavi-auth`）へ移す。** それまでの認証（Worker `docunavi-api`）は Hyperdrive で DB につないでいて、Auth Proxy を動かせないため。Better Auth の設定（`workers/api/src/auth.ts`）は同じものを使う。
5. **画面も Cloud Run に移す。** DB と認証の切り替えのあとに行う。公開 URL が変わる。

進め方は、DB の作成 → コードの直し → データの写しと切り替え → 画面の移動と、使わなくなった物の片付け。本番への書き込みは、それぞれ実行の前に利用者の承認を得る。

## 採らなかった案
| 案 | 理由 |
|---|---|
| 検証環境の DB をそのまま本番にする | つなぎ方が PSC で、固定費が残る |
| Prisma Postgres のまま、検証環境だけ消す | 費用だけなら足りる。月の操作数の上限で止まる問題が残る |
| StoreChat・MixSim（別の個人プロジェクト）の DB に同居する | 権限をプロジェクトごとに分ける決まり（[access-separation.md](../access-separation.md)）に合わない |

## 結果と限界
- 費用は、DB が起きている間だけ 1 時間 約 ¥23、保存が 1 GiB あたり月 約 ¥61（2026-12-31、東京の単価、証拠等級 A）。固定の接続口の費用は無い。
- AlloyDB Express は Preview で、SLA と自動バックアップが無く、保存は 20 GB まで。週 1 回の `pg_dump`（[pg-backup.md](../pg-backup.md)）は、新しい DB へ向け直した（定期実行は未確認）。サーバーが 18 なので、バックアップのイメージの `pg_dump` を 18 にした。
- しばらく使わないと DB は眠る。検証環境では、20 分あけたあとの最初の応答は 0.3 秒ほどだった（2026-11-17）。
- Cloud Run の Job に Auth Proxy を付けて、新しい DB を読めた（2026-12-31、API のイメージ `6184c12`、証拠等級 A）。本体が終わると、Auth Proxy が動いたままでも Job は終わる（成功したときは約 11 秒、失敗したときもすぐ終わった。各 1 回）。公式の文書には書かれていない動き。
- 権限（`roles/alloydb.client`）は、付けた直後には効かない。約 1 分後は 403 で、約 1 分半後に通った（1 回）。
- 切り替え（2026-12-31、A）: API・MCP・認証は、Auth Proxy を通して新しい DB につながった。画面の URL の切り替えは、認証・API・中継の 3 つで 26 秒だった。
- **未確認:** 新しい DB での検索の速さ、週 1 回の Job（最初は 2027-01-03）。

## 出典
[alloydb-test-env.md](../alloydb-test-env.md)、[ops/alloydb/](../../ops/alloydb/)（DB にユーザーと表を作る道具と、Cloud Run に Auth Proxy を足す道具）、Cloud Billing の単価の一覧
