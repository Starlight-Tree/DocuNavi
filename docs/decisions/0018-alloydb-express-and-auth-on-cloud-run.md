# 0018 本番の DB を AlloyDB Express に、画面と認証を Cloud Run に移す（環境は本番とローカルだけ）

- 状態: 決定（DB は空で作成済み。接続のコードは `main` にある。本番はまだ Prisma Postgres と Cloudflare Worker で動いている）
- 日付と決めた人: 2026-12-31（利用者）
- 関係: [0011](0011-db-connection-pool-limits.md)（接続プール）、[0012](0012-accept-prisma-free-limit-and-cut-operations.md)（Prisma の操作数の上限）、[0016](0016-auth-bff-in-web-worker.md)（認証の BFF。提案のまま）。切り替えが済んだら、0012 は置き換え済みにし、0011 の接続数は数え直す

## 背景
- 環境が 3 つ（本番・検証・ローカル）あり、紛らわしかった。検証環境 `docunavi-gcp-*` は、直近 31 日で API の要求が 1 件しか無かった（2026-12-31、Cloud Monitoring、証拠等級 A）。
- その検証環境が、使わなくても費用を出していた。Private Service Connect（PSC）の接続口が 1 時間 ¥1.592、月 約 ¥1,180（東京の単価からの計算。請求の内訳は見ていない）。
- 本番の Prisma Postgres（Free）は月 200,000 操作で止まる。2026-11 に上限へ届き、12 月まで使えなかった（[0012](0012-accept-prisma-free-limit-and-cut-operations.md)）。

## 決定
1. **環境は本番とローカルだけにする。** 検証環境は削除した（2026-12-31。記録は [alloydb-test-env.md](../alloydb-test-env.md)）。
2. **本番の DB を AlloyDB Express（`docunavi-express`、東京、PostgreSQL 18）に移す。** StoreChat と同じ種類の DB。
3. **接続は AlloyDB Auth Proxy を通す。PSC は使わない。** Auth Proxy は、API などと同じ Cloud Run のインスタンスの中で動かし、アプリは `127.0.0.1:5432` につなぐ。暗号化とサーバーの確認は Auth Proxy が、誰がつないでよいかは IAM（`roles/alloydb.client`）と DB のパスワードが受け持つ。
4. **認証は、DB と同時に Cloud Run（`docunavi-auth`）へ移す。** 今の認証（Worker `docunavi-api`）は Hyperdrive で DB につないでいて、Auth Proxy を動かせないため。Better Auth の設定（`workers/api/src/auth.ts`）は同じものを使う。
5. **画面も Cloud Run に移す。** DB と認証の切り替えのあとに行う。公開 URL が変わる。

進め方は、DB の作成 → コードの直し → データの写しと切り替え → 画面の移動と、使わなくなった物の片付け。本番への書き込みは、それぞれ実行の前に利用者の承認を得る。

## 採らなかった案
| 案 | 理由 |
|---|---|
| 検証環境の DB をそのまま本番にする | つなぎ方が PSC で、固定費が残る |
| Prisma Postgres のまま、検証環境だけ消す | 費用だけなら足りる。月の操作数の上限で止まる問題が残る |
| StoreChat・MixSim の DB に同居する | 権限をプロジェクトごとに分ける決まり（[access-separation.md](../access-separation.md)）に合わない |

## 結果と限界
- 費用は、DB が起きている間だけ 1 時間 約 ¥23、保存が 1 GiB あたり月 約 ¥61（2026-12-31、東京の単価、証拠等級 A）。固定の接続口の費用は無い。
- AlloyDB Express は Preview で、SLA と自動バックアップが無く、保存は 20 GB まで。週 1 回の `pg_dump`（[pg-backup.md](../pg-backup.md)）を新しい DB へ向け直す。サーバーが 18 なので、バックアップのイメージの `pg_dump` を 18 にした。
- しばらく使わないと DB は眠る。検証環境では、20 分あけたあとの最初の応答は 0.3 秒ほどだった（2026-11-17）。
- **未確認:** 本番の DB への Auth Proxy 経由の接続。定期 Job に Auth Proxy を付けたとき、本体が終わると Job も終わるか（公式の文書に書かれていない。2026-12-31 に確認）。切り替えにかかる停止の時間。

## 出典
[alloydb-test-env.md](../alloydb-test-env.md)、[ops/alloydb/](../../ops/alloydb/)（DB にユーザーと表を作る道具）、Cloud Billing の単価の一覧
