#!/bin/sh
# 今の本番の DB（Prisma Postgres）のデータを、新しい DB（AlloyDB Express）へ写し、表ごとの件数を比べる（docs/decisions/0018）。
# Cloud Run の一度きりの Job で流す。何度流してもよい: 新しい DB の表を空にしてから写す。元の DB は読むだけ。
# 環境変数: OLD_URL（元）・NEW_URL（docunavi_migrator で、Auth Proxy 経由）。値は出さない。出すのは表の名前と件数だけ。
set -eu
case "$NEW_URL" in
  *@127.0.0.1:5432/*) ;;
  *) echo "NEW_URL must point at the Auth Proxy (127.0.0.1)" >&2; exit 2 ;;
esac

# つないだユーザーが持ち主の表だけを見る（AlloyDB は、public に自分の表を置く）
cat >/tmp/counts.sql <<'SQL'
select c.relname || ' ' || (xpath('/row/n/text()', query_to_xml(format('select count(*) n from public.%I', c.relname), false, true, '')))[1]
  from pg_class c join pg_namespace s on s.oid = c.relnamespace
 where s.nspname = 'public' and c.relkind = 'r' and c.relname <> 'schema_migrations'
   and c.relowner = (select oid from pg_roles where rolname = current_user)
 order by c.relname;
SQL
cat >/tmp/truncate.sql <<'SQL'
select 'truncate table ' || string_agg(format('public.%I', c.relname), ', ')
  from pg_class c join pg_namespace s on s.oid = c.relnamespace
 where s.nspname = 'public' and c.relkind = 'r' and c.relname <> 'schema_migrations'
   and c.relowner = (select oid from pg_roles where rolname = current_user) \gexec
SQL

pg_dump "$OLD_URL" --data-only --format=custom --no-owner --no-privileges --schema=public \
  --exclude-table-data=schema_migrations --file=/tmp/data.dump
psql "$NEW_URL" -X -q -v ON_ERROR_STOP=1 -f /tmp/truncate.sql
pg_restore --data-only --no-owner --single-transaction --exit-on-error --dbname="$NEW_URL" /tmp/data.dump

psql "$OLD_URL" -X -q -v ON_ERROR_STOP=1 -tA -f /tmp/counts.sql >/tmp/old.txt
psql "$NEW_URL" -X -q -v ON_ERROR_STOP=1 -tA -f /tmp/counts.sql >/tmp/new.txt
cat /tmp/new.txt
if diff /tmp/old.txt /tmp/new.txt; then
  echo "COPY OK: row counts match"
else
  echo "COPY NG: row counts differ" >&2
  exit 1
fi
