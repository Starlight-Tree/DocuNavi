#!/usr/bin/env bash
# 本番の DB・資料を扱うコマンドを、開発コンテナの中で、Infisical の本番（prod）の環境変数つきで実行する。
# **ホストのターミナルで、あなたの ID で実行する**（gcloud のログインはホストに、Infisical のログインはコンテナの vscode ユーザーにある）。
#
#   scripts/prod_run.sh [--pg | --migrate] [-e NAME=VALUE]... <コンテナ内で実行するコマンド…>
#
#   --pg           アプリのユーザー（docunavi_app）で本番の DB につなぐ。app.* を動かすとき（DB_BACKEND=pg と DATABASE_URL を渡す）。
#   --migrate      マイグレーション用のユーザー（docunavi_migrator）でつなぐ。db/migrate.py を動かすとき（MIGRATE_* を渡す）。
#                  どちらも付けなければ、DB にはつながない。
#   -e NAME=VALUE  コンテナのコマンドに環境変数を足す（例: LOG_LEVEL=DEBUG）。値は秘密を入れない。
#
# 例（コマンドの中身が、読み取りか書き込みかは、コマンド次第。書き込みは、全文を見せて承認を得てから）:
#   scripts/prod_run.sh --migrate .venv/bin/python db/migrate.py            # マイグレーションの計画だけ（書かない）
#   scripts/prod_run.sh --migrate .venv/bin/python db/migrate.py --apply    # 適用（本番 DB への書き込み）
#   scripts/prod_run.sh --pg .venv/bin/python -m app.ingestion.suggest      # 質問の生成の確認だけ（API を呼ばない）
#
# DB へは、この実行のあいだだけ動かす AlloyDB Auth Proxy を通す。接続文字列は Secret Manager から読み、表示しない。
# 出力から Infisical の情報行（Injecting N Infisical secrets…）は除く。秘密の値はこのスクリプトも表示しない。
# 失敗の典型: root で docker exec すると、Infisical のログインが見えず「No valid login session」になる（-u vscode が要る）。
set -euo pipefail

# 本人の ID で読む（なりすましの設定が残っていても使わない）
unset CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT

DEVCONTAINER="${DEVCONTAINER:-docunavi-devcontainer}"
PROJECT_ID="${PROJECT_ID:-docunavi-app}"
. "$(dirname "$0")/prod_db.sh"

die() {
  echo "エラー: $*" >&2
  exit 2
}

usage() {
  sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
  exit 2
}

db=""
envs=()
while [ $# -gt 0 ]; do
  case "$1" in
    --pg | --migrate)
      [ -z "$db" ] || die "--pg と --migrate は、どちらか 1 つです"
      db="$1"
      shift
      ;;
    -e)
      [ $# -ge 2 ] || usage
      case "$2" in
        [A-Za-z_]*=*) envs+=(-e "$2") ;;
        *) die "-e は NAME=VALUE の形で渡してください" ;;
      esac
      shift 2
      ;;
    -h|--help) usage ;;
    --) shift; break ;;
    *) break ;;
  esac
done
[ $# -ge 1 ] || usage

# Infisical の本番には、移行前の DB（Prisma）の接続文字列が残っている。どのコマンドにも渡さない
setup='unset DATABASE_URL DIRECT_URL; '
case "$db" in
  --pg)
    secret=alloydb-database-url
    setup+='export DB_BACKEND=pg DATABASE_URL="$PROD_DB_URL"; '
    ;;
  --migrate)
    secret=alloydb-migrator-url
    # 値は ops/alloydb/apply.sh と同じ（権限を付ける相手も含む）
    setup+='export MIGRATE_DATABASE_URL="$PROD_DB_URL" MIGRATE_TARGET=alloydb MIGRATE_ALLOWED_HOST=127.0.0.1 MIGRATE_ALLOWED_DB=docunavi '
    setup+='MIGRATE_ALLOWED_USER=docunavi_migrator MIGRATE_APP_ROLE=docunavi_app MIGRATE_READONLY_ROLE=docunavi_readonly; '
    ;;
esac
setup+='unset PROD_DB_URL; exec "$@"'

if [ -n "$db" ]; then
  # 動いているほかの作業（prod_check.sh など）の接続を切らないよう、同じ名前のコンテナがあれば始めない
  start_db_proxy || die "AlloyDB Auth Proxy を動かせません。ほかの本番の作業が動いていなければ、残りを消してやり直す: docker rm -f $DB_PROXY"
  trap 'docker rm -f "$DB_PROXY" >/dev/null 2>&1 || true' EXIT
  trap 'exit 130' INT TERM HUP
  wait_db_proxy || die "AlloyDB Auth Proxy が準備完了になりません"
  PROD_DB_URL="$(read_db_url "$secret")" || die "本番の DB の接続文字列を読めません"
  export PROD_DB_URL
  envs+=(-e PROD_DB_URL) # 名前だけを渡す（値を引数に載せない）
fi

cmd="$(printf '%q' "$setup") prod_run"
for arg in "$@"; do cmd="$cmd $(printf '%q' "$arg")"; done

# macOS の bash 3.2 は、空の配列の展開が set -u で落ちるので、${envs[@]+...} で守る
docker exec -u vscode ${envs[@]+"${envs[@]}"} "$DEVCONTAINER" bash -lc \
  "set -o pipefail; cd /workspaces/docunavi && set -a && . .dev-local/infisical-ids.env && set +a && infisical run --silent --projectId \"\$INFISICAL_PROJECT_ID_PROD\" --env prod -- bash -c ${cmd} 2>&1 | awk '!/Injecting [0-9]+ Infisical secrets/'"
