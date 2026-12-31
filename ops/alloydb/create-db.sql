-- データベース docunavi と、ユーザー 3 つを作る。何度流しても同じ結果になる。
-- 管理者（postgres）が、データベース postgres につないで流す。変数 migrator_password・app_password・readonly_password は、流す側が \set で渡す。
--   docunavi_migrator: 表を作る（表の持ち主）。docunavi_app: API・認証・Job が使う（表の読み書きだけ。権限は db/migrate.py が付ける）。
--   docunavi_readonly: 検索の MCP が使う（検索が読む表の SELECT だけ。権限は db/migrate.py が付ける）。
SELECT format('CREATE ROLE %I LOGIN', r) FROM unnest(ARRAY['docunavi_migrator', 'docunavi_app', 'docunavi_readonly']) AS r
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r) \gexec
ALTER ROLE docunavi_migrator PASSWORD :'migrator_password';
ALTER ROLE docunavi_app PASSWORD :'app_password';
ALTER ROLE docunavi_readonly PASSWORD :'readonly_password';
-- 表の権限（SELECT だけ）に加えて、書き込みの文をトランザクションの既定でも断る
ALTER ROLE docunavi_readonly SET default_transaction_read_only = on;
SELECT 'CREATE DATABASE docunavi'
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'docunavi') \gexec
REVOKE CONNECT, TEMPORARY ON DATABASE docunavi FROM PUBLIC;
GRANT CONNECT ON DATABASE docunavi TO docunavi_migrator, docunavi_app, docunavi_readonly;

\connect docunavi
-- 拡張は、管理者しか作れない
CREATE EXTENSION IF NOT EXISTS vector;
GRANT USAGE, CREATE ON SCHEMA public TO docunavi_migrator;
GRANT USAGE ON SCHEMA public TO docunavi_app, docunavi_readonly;
