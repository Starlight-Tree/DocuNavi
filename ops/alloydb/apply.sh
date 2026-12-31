#!/usr/bin/env bash
# データベース・ユーザー・表を作る。setup.sh が呼ぶ（手元の Postgres で試すときは、これだけを流せる）。
#   ops/alloydb/apply.sh <127.0.0.1:5432 で DB が待っているコンテナの名前>
# 環境変数: PGPASSWORD（postgres）・MIGRATOR_PASSWORD・APP_PASSWORD・READONLY_PASSWORD。値は表示しない。
set -euo pipefail
cd "$(dirname "$0")/../.."
target="${1:?使い方: ops/alloydb/apply.sh <コンテナの名前>}"
: "${PGPASSWORD:?}" "${MIGRATOR_PASSWORD:?}" "${APP_PASSWORD:?}" "${READONLY_PASSWORD:?}"
export PGPASSWORD

{
  printf '\\set migrator_password %s\n' "'$MIGRATOR_PASSWORD'"
  printf '\\set app_password %s\n' "'$APP_PASSWORD'"
  printf '\\set readonly_password %s\n' "'$READONLY_PASSWORD'"
  cat ops/alloydb/create-db.sql
} | docker run --rm -i --network "container:$target" -e PGPASSWORD -e PGCONNECT_TIMEOUT=60 postgres:18-alpine \
  psql -h 127.0.0.1 -U postgres -d postgres -q -v ON_ERROR_STOP=1
echo "データベースとユーザーを用意しました。"

# 接続文字列は、コマンドの引数に載せない（-e は名前だけを渡す）
export MIGRATE_DATABASE_URL="postgresql://docunavi_migrator:${MIGRATOR_PASSWORD}@127.0.0.1:5432/docunavi?sslmode=disable"
psycopg="$(sed -n 's/^\(psycopg\[binary\]==[0-9.]*\).*/\1/p' requirements.txt)"
docker run --rm --network "container:$target" -v "$PWD/db:/db:ro" \
  -e MIGRATE_DATABASE_URL -e MIGRATE_TARGET=alloydb -e MIGRATE_APP_ROLE=docunavi_app -e MIGRATE_READONLY_ROLE=docunavi_readonly \
  -e MIGRATE_ALLOWED_HOST=127.0.0.1 -e MIGRATE_ALLOWED_DB=docunavi -e MIGRATE_ALLOWED_USER=docunavi_migrator \
  python:3.14-slim-trixie sh -c 'pip install -q --root-user-action=ignore --disable-pip-version-check "$0" && exec python /db/migrate.py --apply' "$psycopg"
