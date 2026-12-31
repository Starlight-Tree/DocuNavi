#!/usr/bin/env bash
# 本番の DB（AlloyDB Express `docunavi-express`）に、データベース・ユーザー・表を作り、接続文字列を Secret Manager に入れる。
#   ops/alloydb/setup.sh    ホストで、本人の権限で流す（Docker と gcloud が要る。本番に書き込む）
# 何度流してもよい: 接続文字列の Secret があれば、その中のパスワードを使い、版は足さない。
# パスワードと接続文字列は、表示も保存もしない。決定の経緯は docs/decisions/0018。
set -euo pipefail
cd "$(dirname "$0")/../.."
project=docunavi-app
instance="projects/$project/locations/asia-northeast1/clusters/docunavi-express/instances/docunavi-express-primary"
proxy=docunavi-db-setup-proxy
health_port=19090

g() { env -u CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT gcloud "$@" --project="$project" --quiet; }

secrets="$(g secrets list --format='value(name.basename())')"
has_secret() { grep -qx -- "$1" <<<"$secrets"; }

# 接続文字列の Secret があれば、その中のパスワード。無ければ、新しく作る（AlloyDB は、大文字・小文字・数字・記号を求める）
password_for() {
  if has_secret "$1"; then
    g secrets versions access latest --secret="$1" | sed -E 's#^postgresql://[^:]+:([^@]+)@.*$#\1#'
  else
    printf '%sAa1-' "$(openssl rand -hex 24)"
  fi
}
save_url() { # <Secret> <ユーザー> <パスワード>
  if has_secret "$1"; then
    echo "$1 には値があります。変えません。"
  else
    printf 'postgresql://%s:%s@127.0.0.1:5432/docunavi?sslmode=disable' "$2" "$3" |
      g secrets create "$1" --replication-policy=automatic --data-file=- >/dev/null
    echo "$1 に接続文字列を入れました。"
  fi
}

# 手元から AlloyDB につなぐ Auth Proxy を、この実行のあいだだけ動かす
trap 'docker rm -f "$proxy" >/dev/null 2>&1 || true' EXIT
ALLOYDB_PROXY_TOKEN="$(g auth print-access-token)" docker run -d --name "$proxy" -e ALLOYDB_PROXY_TOKEN \
  -p "127.0.0.1:$health_port:9090" gcr.io/alloydb-connectors/alloydb-auth-proxy:1.18.0 \
  "$instance" --public-ip --health-check --http-address=0.0.0.0 >/dev/null
curl -fsS --noproxy '*' --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null "http://127.0.0.1:$health_port/startup" 2>/dev/null ||
  { echo "Auth Proxy が準備完了になりません。" >&2; exit 1; }

PGPASSWORD="$(g secrets versions access latest --secret=alloydb-postgres-password)"
MIGRATOR_PASSWORD="$(password_for alloydb-migrator-url)"
APP_PASSWORD="$(password_for alloydb-database-url)"
READONLY_PASSWORD="$(password_for alloydb-readonly-url)"
export PGPASSWORD MIGRATOR_PASSWORD APP_PASSWORD READONLY_PASSWORD
ops/alloydb/apply.sh "$proxy"
save_url alloydb-migrator-url docunavi_migrator "$MIGRATOR_PASSWORD"
save_url alloydb-database-url docunavi_app "$APP_PASSWORD"
save_url alloydb-readonly-url docunavi_readonly "$READONLY_PASSWORD"
