# 検証環境（AlloyDB Express）の構築メモ（2026-12-31 に削除済み）

> **状態（2026-12-31）:** この環境（`docunavi-gcp-*`）は、利用者の決定で削除しました。環境は本番とローカルだけです。本番の DB は、同じ日に AlloyDB Express へ移しました（PSC は使わず、AlloyDB Auth Proxy でつなぐ。[ADR 0018](decisions/0018-alloydb-express-and-auth-on-cloud-run.md)）。作り方と落とし穴を、参考として残します。以下は、動いていたときの記録です。
>
> **消した理由:** ほとんど使っていないのに、Private Service Connect（PSC）の接続口が、使わなくても 1 時間 ¥1.592（月 約 ¥1,180。2026-12-31 の東京の単価からの計算）かかるためです。**次に作るときは PSC を使わず**、公開の DNS 名へ、IAM の権限と暗号化でつなぐ形（StoreChat はアプリの中のコネクター、MixSim は AlloyDB Auth Proxy）にします。

値（パスワード・接続 URL・プロジェクト ID・画面の URL）は書きません。Cloud SQL 版（`docunavi-gcp-db`）も作りましたが、2026-11-17 に削除しました。

## 確かめたこと（2026-11-17。認証の Node 版は 2026-11-21）

- **SSE:** Go の中継を通さず、ブラウザーが API に直接つなぐ形でも、Cloud Run を HTTP/2（h2c）にすれば逐次届きます（1.6 秒の応答が 7 個のチャンクに分かれて届いた）。クライアントを切ると、LLM の呼び出しも取り消されます（HTTP/1.1 のままだと最後まで走る）。
- **起動:** 20 分あけたあとの最初のアクセスでも、DB の応答は 0.3 秒ほどでした。
- **認証の Node 版:** `Dockerfile.node` で起動し、`/api/auth/jwks` が鍵を返しました（2026-11-21）。

## 目的と前提

- 本番の Prisma 上限に当たったときの代替と、別の PostgreSQL 互換 DB での動作確認です。データはダミーで、ローカルから同じマイグレーションで反映します。
- 接続は Private Service Connect（PSC）だけです（作成後に変えられない）。手元からは届かないので、SQL・マイグレーション・投入は Cloud Run Job で流します。

## リソース名（`docunavi-gcp-*`、東京）

| 種類 | 名前 |
|---|---|
| クラスタ / インスタンス | `docunavi-gcp-alloy` / `docunavi-gcp-alloy-primary`（Express、PostgreSQL 18.4、1 vCPU、ZONAL、バックアップなし、`ENCRYPTED_ONLY`） |
| PSC | サブネット `docunavi-gcp-subnet`、サービス接続ポリシー `docunavi-gcp-alloydb-psc`。API は `alloydb` `networkconnectivity` `dns` |
| DB / 拡張 | `docunavi` / `vector` 0.8.7.google-1 |
| Cloud Run | API `docunavi-gcp`（h2c）、認証 `docunavi-gcp-auth`。ともに Direct VPC egress。画面は Worker `docunavi-gcp-web` |
| Job | `docunavi-gcp-psql`（準備 SQL）、`docunavi-gcp-migrate`、`docunavi-gcp-ingest` |

API の `AUTH_BASE_URL`・`CORS_ORIGINS` は画面の origin、`AUTH_JWKS_URL` は認証サービス直です。

## サービスアカウントと Secret（名前だけ）

- `docunavi-gcp-run`（psql・migrate）: プロジェクトロールなし。`alloy-postgres-password` `alloy-migrator-url` `alloy-ca` の accessor だけ。
- `docunavi-gcp-auth`: プロジェクトロールなし。`alloy-app-url` `alloy-ca` `auth-secret` `google-client-id` `google-client-secret` の accessor だけ。
- `docunavi-gcp-api`（API・ingest）: `roles/aiplatform.user`（プロジェクト）と、`alloy-app-pg-url`・`alloy-ca` の accessor。
- SA の作成直後は binding が失敗するので、20 秒待って再実行します。
- Secret Manager の名前は接頭辞 `docunavi-gcp-`。`alloy-migrator-url`・`alloy-app-pg-url` は libpq 形式で、`sslmode=verify-ca` と `sslrootcert=/certs/ca.pem` を付ける。`alloy-app-url`（認証用）に問い合わせ文字列はない。
- Infisical prod（正本）: `GCP_ALLOYDB_POSTGRES_PASSWORD` `GCP_ALLOYDB_MIGRATOR_PASSWORD` `GCP_ALLOYDB_APP_PASSWORD` `GCP_BETTER_AUTH_SECRET`。Google のクライアントは prod の `GOOGLE_CLIENT_*` から作ります（`docunavi-local` は使わない）。
- **パスワードの複雑さ:** hex だけ（小文字と数字）は拒否されます。`A_` + hex 48 桁（50 文字）は通りました（2026-11-17、A）。
- リージョン Secret の癖（Cloud SQL の `execute-sql` で踏んだ。AlloyDB では使わない）: `--password-secret-version` はリージョン Secret だけで、作成には環境変数 `CLOUDSDK_API_ENDPOINT_OVERRIDES_SECRETMANAGER`（東京の `rep.googleapis.com`）と `--location` が要ります。

## TLS とサーバー CA

- 接続先は PSC の IP なので `verify-ca`（CA の署名だけ検証。ホスト名は見ない）です。[../db/migrate.py](../db/migrate.py) は `verify-ca` 以上と CA ファイルを必須にし、認証サービスは `DATABASE_CA_FILE` で同じ検証をします。`docunavi-gcp-psql` の準備 SQL だけは `sslmode=require` です。
- **CA の取得:** AlloyDB API の `POST …/clusters/docunavi-gcp-alloy:generateClientCertificate` に使い捨ての RSA 公開鍵を渡すと、応答の `caCert` が返ります（`root.alloydb`、期限 2036-11。`getConnectionInfo` に証明書チェーンはない）。CA は Secret に入れ、イメージには焼きません。

## ユーザーの分離と権限の検証

- `postgres`: 準備 SQL だけ。`docunavi_nopriv`: 権限なしの空ロール（`--db-roles` の受け皿）。
- `docunavi_migrator`: マイグレーション。`public` の USAGE+CREATE、表の所有者。
- `docunavi_app`: API・認証の実行時。表の DML・シーケンスだけ（DDL なし、所有者でない）。
- 作成: `gcloud alloydb users create <名前> --db-roles=docunavi_nopriv`。
- 準備 SQL（postgres）: `CREATE EXTENSION IF NOT EXISTS vector`（migrator は作れないので先に）、両ユーザーに `CONNECT`、`PUBLIC` の `CONNECT` を外す、migrator に `public` の `USAGE, CREATE`（PG15 以降は自動では付かない）、app に `USAGE`。
- 表の権限は `MIGRATE_APP_ROLE=docunavi_app` で `migrate.py --apply` が付けます（`schema_migrations` は外す）。**`GRANT … ON ALL TABLES` は使いません。** AlloyDB の内部表（`public`）で permission denied になるため、migrator 所有の表を名指しします。
- 検証（読み取り）: `pg_roles` の `rolsuper` 系 5 属性が migrator・app とも false、`pg_has_role(…, 'alloydbsuperuser', 'member')` が false、所属が `docunavi_nopriv` だけ、app は `public` に CREATE 不可（migrator は可）、app 所有の表が 0 行。結果（2026-11-17、A）: 0001〜0005 が通り、app は 18 表に DML（`schema_migrations` は不可）。

## Job と `gcloud run jobs update --args`

- **イメージ:** `scripts/preview.sh build`（ビルドと push だけ）を migrate と ingest で使い、認証は `SERVICE=docunavi-gcp-auth BUILD_CONFIG=cloudbuild-auth.yaml` つきの同じ `build` です。タグ配備（`deploy/*`）は本番に版を作るので使いません。
- **`docunavi-gcp-psql`:** `postgres:18-alpine`、`PGPASSWORD` は Secret。`--args` は `-c` の重複を拒否するので、`sh -c 'psql … -c … -c …'` の 1 本に包みます。
- **区切り:** `--args` はカンマ区切りです。引数にカンマ（SQL など）があれば、先頭で区切りを宣言します（`--args='^@^…@…'`。本文に `@` があれば `^#^`）。
- **`-` で始まる値:** `--args -m,…` は別フラグと解釈されます。`--command=python '--args=-m,app.ingestion.embed,…'` と `=` 形式にします。
- `docunavi-gcp-migrate` は `db/migrate.py --apply`。`docunavi-gcp-ingest` は `-m app.ingestion.embed --apply --max-calls N`、続けて `-m app.ingestion.suggest --apply`。**埋め込みは 1 件 1 回の呼び出しなので、1 回で終えるには `--max-calls` を件数以上に**（足りないときは上限の分だけ進み、再実行で続きから入る）。Vertex の 429 は途中で止まり、再実行で続きから入ります（`suggest` に待って再試行する処理は無い。429 は実行を止める設計）。429 の原因は未確認です（本文は設計上ログに出さない。2026-11-18 の呼び出しは毎分約 16 回・1 回数百トークンで、`gemini-3.1-flash-lite` の固定の上限〔global の入力トークン 25,000,000／分。`gcloud beta quotas info list` で確認〕には遠く、Vertex 側の一時的な混雑という推測にとどまる）。

## 作り直す順序

1. API 有効化、PSC、クラスタ・インスタンス（Express と PSC の併用は可、2026-11-17、A）。
2. パスワードを Infisical と Secret Manager に作り、CA を取得して Secret に入れる。
3. `docunavi-gcp-psql` で準備 SQL と検証、イメージをビルドして `docunavi-gcp-migrate`、`docunavi-gcp-ingest`。
4. 認証サービスと API を、利用者本人の権限で作る（`agent-deployer` はこのプロジェクトに無い。`/health` が 200、無認証の `/chat` が 401）。
5. 画面の Worker を、ホストで配備する（開発コンテナには Cloudflare の資格情報が無い）。`frontend/deploy-web.sh` の既定値は本番なので使わない。
   - 実行前に `wrangler whoami` でアカウントを確かめる。
   - `frontend/` を別の場所へコピーしてビルドする（2026-11-20 は `git archive` の展開）。`frontend/.env.local` を持ち込まないよう `.env*` は除く。元の `frontend/node_modules` は開発コンテナと共有する Linux 用なので、そこで `npm ci` をしない。
   - ビルドの環境変数: `NEXT_PUBLIC_AUTH_ENABLED=1`、`NEXT_PUBLIC_API_BASE_URL` と `NEXT_PUBLIC_STREAM_BASE_URL` はどちらも Cloud Run `docunavi-gcp` の URL（中継なし）、`AUTH_PROXY_TARGET` は `docunavi-gcp-auth` の URL、`FILE_PROXY_TARGET`（PDF の中継 `/api/documents/*/file` が API を呼ぶ先。ビルド時に埋め込む。空だと 404）は `docunavi-gcp` の URL。値は、配備済みの画面の中身から割り出した推定（以前の配備の記録は無い）。
   - コピーの中で `npm ci` → `npm run build:cf` → `wrangler deploy --name docunavi-gcp-web` を実行する（`--name` で本番の `docunavi` には触れない）。
   - 配備後に、`/`・`/api/auth/ok`・`/api/auth/get-session` が 200 で、ビルドに検証用の URL だけが入っている（本番と `localhost` の URL が無い）ことを確かめる。前の版は `wrangler deployments list --name docunavi-gcp-web` で確かめる。
6. Google OAuth の承認済みリダイレクト URI に、画面の origin の `/api/auth/callback/google` を足す（ユーザーの操作）。`app_members` に本人を入れ、`MEMBERSHIP_MODE=enforce` にする。

検証環境の URL は README・About に載せません。
