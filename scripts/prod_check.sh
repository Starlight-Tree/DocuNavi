#!/usr/bin/env bash
# 本番の確認を、テスト専用ユーザーで 1 コマンドにまとめる。**ホストのターミナルで、あなたの ID で実行する**
# （gcloud のログインが、ホストにしか無いため。コンテナでは動かない）。
#
#   ./scripts/prod_check.sh --chat                 # 資格なし 403 → 一時的に資格を付けて 200（scripts/prod_membership_check.sh）
#   ./scripts/prod_check.sh --stream               # /chat/stream で 1 回送り、出典と引用を検査（scripts/prod_smoke_chat.py --stream）
#   ./scripts/prod_check.sh --screen               # 本番の画面（Playwright）で、時刻・太字・色・吹き出しを見て、スクリーンショットを残す
#   ./scripts/prod_check.sh --stream --screen      # 続けて実行できる（--chat、--stream、--screen の順）
#   ./scripts/prod_check.sh --browse <名前>        # 本番の画面を、テスト専用ユーザーでログインして操作・撮影する（scripts/prod_scenarios/<名前>.cjs。何度でも指定できる）
#                                                  #   chat-2turns（2 往復。課金 2 回）、documents（資料一覧。課金なし）、screen-check（時刻・太字の検査。課金 1 回）
#                                                  #   画像の名前を変えるには --browse chat-2turns=readme-chat（.playwright-mcp/readme-chat.png）
#   --scenario-args '<JSON>'   --browse のシナリオへ渡す引数（全シナリオ共通）。--viewport 1280x800、--theme light|dark も指定できる
#   --question "…"   --stream / --screen / --browse の質問（既定: 寮の門限は何時ですか？）。質問は 1 回だけ（実 API・課金）
#   ./scripts/prod_check.sh --setup                # 最初の 1 回と、値を替えたとき: Infisical の TEST_LOGIN_EMAIL / TEST_LOGIN_TOKEN を Secret Manager に入れる
#   ./scripts/prod_check.sh --cleanup              # 片付けだけ（途中で止まって、確認用のリビジョンか利用資格が残ったとき）
#   -y               確認を省く（release.sh が、切り替え前の確認のあとに呼ぶ）
#   PREVIEW_DRY_RUN=1 ./scripts/prod_check.sh …   # 書き込みは実行せず、コマンドだけ表示（読み取りは実行する）
#
# 流れ: 認証サービス docunavi-auth に、通信 0% の確認用リビジョン（タグ test-login）を作り、そこだけでテスト用ログインを有効にする →
#   （--stream・--screen は）テストユーザーに利用資格を一時的に付ける → 確認 → 資格を外す → 確認用リビジョンを消す。
#   後始末は trap で、失敗・中断しても必ず行う。利用者が使う認証（100% のリビジョン）では、テスト用ログインは一度も有効にならない。
#   資格の付け外しは、開発コンテナの中で、AlloyDB Auth Proxy を通して本番の DB につなぐ（接続文字列は Secret Manager から渡す。表示しない）。
# 副作用: 本番 DB の app_members にテストユーザーの行を一時的に足して外す（access_audit に 2 行残る）。本番の LLM を 1 回ずつ呼ぶ（課金）。
#   docunavi-auth に、本番と同じ設定の 0% のリビジョンが 1 つ増える（テスト用ログインの設定を、次の配備に引き継がせないため）。
# 環境変数: DEVCONTAINER（既定 docunavi-devcontainer）、PROJECT_ID（既定 docunavi-app）、REGION（既定 asia-northeast1）、
#   AUTH_SERVICE（既定 docunavi-auth）、MEMBERSHIP_CHECK_EMAIL（既定 e2e-test@docunavi.invalid）
set -euo pipefail

# 書き込みは本人の ID で行う（コンテナの既定は閲覧専用のなりすまし）
unset CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT

DEVCONTAINER="${DEVCONTAINER:-docunavi-devcontainer}"
PROJECT_ID="${PROJECT_ID:-docunavi-app}"
REGION="${REGION:-asia-northeast1}"
AUTH_SERVICE="${AUTH_SERVICE:-docunavi-auth}"
AUTH_TAG=test-login
# Auth Proxy のイメージと接続先は、ops/alloydb/attach_proxy.py と同じ（tests/test_prod_check_script.py が確かめる）
DB_PROXY=docunavi-prod-check-proxy
DB_PROXY_IMAGE=gcr.io/alloydb-connectors/alloydb-auth-proxy:1.18.0
DB_INSTANCE=projects/docunavi-app/locations/asia-northeast1/clusters/docunavi-express/instances/docunavi-express-primary
EMAIL="${MEMBERSHIP_CHECK_EMAIL:-e2e-test@docunavi.invalid}"
DRY_RUN="${PREVIEW_DRY_RUN:-}"

die() {
  echo "エラー: $*" >&2
  exit 2
}

usage() {
  sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

confirm() {
  [[ "$assume_yes" == true || -n "$DRY_RUN" ]] && return 0
  local ans
  read -r -p "$1 [y/N] " ans
  [[ "$ans" == y || "$ans" == Y ]] || die "中止しました"
}

# ---- 引数（何かを実行する前に、すべて検査する）
do_chat=false
do_stream=false
do_screen=false
do_setup=false
do_cleanup=false
scenarios=""
scenario_args="{}"
viewport="1280x800"
theme="light"
assume_yes=false
question="寮の門限は何時ですか？"
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h | --help) usage 0 ;;
    --chat) do_chat=true ;;
    --stream) do_stream=true ;;
    --screen) do_screen=true ;;
    --setup) do_setup=true ;;
    --cleanup) do_cleanup=true ;;
    --browse)
      [[ $# -ge 2 && "$2" =~ ^[a-z0-9-]+(=[a-z0-9-]+)?$ ]] || die "--browse にはシナリオ名（小文字・数字・ハイフン。画像名を変えるなら 名前=画像名）が要ります"
      [[ -f "$(dirname "$0")/prod_scenarios/${2%%=*}.cjs" ]] || die "シナリオがありません: scripts/prod_scenarios/${2%%=*}.cjs"
      scenarios="$scenarios $2"
      shift
      ;;
    --scenario-args)
      [[ $# -ge 2 ]] || die "--scenario-args には JSON が要ります"
      scenario_args="$2"
      shift
      ;;
    --viewport)
      [[ $# -ge 2 && "$2" =~ ^[0-9]{3,4}x[0-9]{3,4}$ ]] || die "--viewport は 1280x800 の形です"
      viewport="$2"
      shift
      ;;
    --theme)
      [[ $# -ge 2 && ( "$2" == light || "$2" == dark ) ]] || die "--theme は light か dark です"
      theme="$2"
      shift
      ;;
    -y | --yes) assume_yes=true ;;
    --question)
      [[ $# -ge 2 && -n "$2" ]] || die "--question には質問文が要ります"
      question="$2"
      shift
      ;;
    *) die "知らない引数です: $1" ;;
  esac
  shift
done
do_checks=true
if [[ "$do_chat" == false && "$do_stream" == false && "$do_screen" == false && -z "$scenarios" ]]; then do_checks=false; fi
# --setup と --cleanup は、どちらも単独で使う
case "$do_setup $do_cleanup $do_checks" in
  "true false false" | "false true false" | "false false true") ;;
  *) usage 2 ;;
esac
python3 -c 'import json,sys; json.loads(sys.argv[1])' "$scenario_args" 2>/dev/null || die "--scenario-args が JSON ではありません"
[[ ${#question} -le 200 ]] || die "質問が長すぎます（200 文字まで）"
[[ "$EMAIL" =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || die "MEMBERSHIP_CHECK_EMAIL の形が違います"

for c in docker gcloud; do command -v "$c" >/dev/null || die "$c が見つかりません"; done
if [[ "$do_cleanup" == false ]]; then
  [[ "$(docker inspect -f '{{.State.Running}}' "$DEVCONTAINER" 2>/dev/null)" == true ]] || die "開発コンテナ $DEVCONTAINER が動いていません"
fi

login_origin="" # 確認用のリビジョンの URL
db_url=""       # 本番の DB の接続文字列
RUN_ID="$(date +%s)-$$"

# 開発コンテナで実行する（作業場所と Infisical の ID は、毎回ここで決める。作業フォルダーの違いによる事故を防ぐ）。
# 引数: コンテナで実行するシェルの 1 行と、docker exec に足す引数。質問は環境変数 QUESTION で渡す（シェルの引用符に混ぜない）。
cx() {
  local line="$1"
  shift
  docker exec -u vscode "$@" -e PROD_CHECK_RUN="$RUN_ID" -e AUTH_LOGIN_ORIGIN="$login_origin" -e QUESTION="$question" -e SHOT="${SHOT:-}" \
    -e SCENARIO_ARGS="$scenario_args" -e VIEWPORT="$viewport" -e THEME="$theme" "$DEVCONTAINER" bash -lc \
    "set -o pipefail; cd /workspaces/docunavi && set -a && . .dev-local/infisical-ids.env && set +a && $line"
}
# この実行がコンテナで始めた処理を、全部止める。docker exec は中断を伝えないので、止めないと、片付けのあとに資格を付けたり、質問を送ったりしうる
stop_container_jobs() {
  [[ -z "$DRY_RUN" ]] || return 0
  docker exec -u vscode "$DEVCONTAINER" bash -c \
    'for f in $(grep -lzx "PROD_CHECK_RUN=$0" /proc/[0-9]*/environ 2>/dev/null); do f="${f#/proc/}"; kill -KILL "${f%/environ}" 2>/dev/null; done; true' "$RUN_ID"
}
# 書き込み（DRY_RUN では表示だけ）
wcx() {
  if [[ -n "$DRY_RUN" ]]; then
    echo "+ （$DEVCONTAINER で）$1"
  else
    cx "$@"
  fi
}
# 本番の DB を使う書き込み。接続文字列は、コマンドの引数に載せない（-e は名前だけを渡す）
wcx_db() {
  DATABASE_URL="$db_url" wcx "$1" -e DATABASE_URL
}
admin_cmd() { # <member のサブコマンド…>
  echo "DB_BACKEND=pg .venv/bin/python -m app.access_admin member $*"
}
# gcloud・docker の書き込み（DRY_RUN では表示だけ）
w() {
  if [[ -n "$DRY_RUN" ]]; then
    printf '+'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@" >/dev/null
  fi
}

LOC=(--project "$PROJECT_ID" --region "$REGION" --quiet)

# 認証サービスのいま: 「100% のリビジョン（1 つに決まらなければ -） 確認用のタグの URL（リビジョンが動かず URL が無ければ pending、タグが無ければ -） 次の配備が引き継ぐ設定に TEST_LOGIN_* があるか（yes / no）」
auth_state() {
  gcloud run services describe "$AUTH_SERVICE" "${LOC[@]}" --format=json | python3 -c '
import json, sys
d = json.load(sys.stdin)
traffic = d["status"].get("traffic", [])
full = [t["revisionName"] for t in traffic if t.get("percent") == 100]
tagged = [t.get("url") or "pending" for t in traffic + d["spec"].get("traffic", []) if t.get("tag") == sys.argv[1]]
names = [e["name"] for c in d["spec"]["template"]["spec"]["containers"] for e in c.get("env", [])]
print(full[0] if len(full) == 1 else "-", tagged[0] if tagged else "-", "yes" if any(n.startswith("TEST_LOGIN_") for n in names) else "no")
' "$AUTH_TAG"
}
# テスト用ログインの設定を持つリビジョンの名前（1 行に 1 つ）
login_revisions() {
  gcloud run revisions list --service "$AUTH_SERVICE" "${LOC[@]}" --format=json | python3 -c '
import json, sys
for r in json.load(sys.stdin):
    if any(e["name"].startswith("TEST_LOGIN_") for c in r["spec"]["containers"] for e in c.get("env", [])):
        print(r["metadata"]["name"])
'
}
remove_tag() { w gcloud run services update-traffic "$AUTH_SERVICE" "${LOC[@]}" --remove-tags "$AUTH_TAG"; }
remove_login_settings() {
  w gcloud run services update "$AUTH_SERVICE" "${LOC[@]}" --no-traffic --container app --remove-secrets=TEST_LOGIN_EMAIL,TEST_LOGIN_TOKEN
}
delete_revision() { w gcloud run revisions delete "$1" "${LOC[@]}"; }

# 確認用のリビジョンを片付けて、残っていないことを確かめる。何度流してもよい。
# 順は、タグを外す（通信 0% でタグも無いリビジョンには、届く URL が無い）→ 設定を外した 0% のリビジョンを作る（次の配備が、いちばん新しい設定を引き継ぐため）→ 消す
disable_login() {
  local n state tag_url leftover revisions rev
  if [[ -n "$DRY_RUN" ]]; then
    remove_tag
    remove_login_settings
    delete_revision CHECK_REVISION
    return 0
  fi
  for n in 1 2 3 4; do
    if state="$(auth_state)" && revisions="$(login_revisions)"; then
      read -r _ tag_url leftover <<<"$state"
      if [[ "$tag_url" == - && "$leftover" == no && -z "$revisions" ]]; then
        echo "[片付け] テスト用ログインの確認用リビジョンは、残っていません（${AUTH_SERVICE}）"
        return 0
      fi
      if [[ "$n" != 4 ]]; then
        [[ "$tag_url" == - ]] || remove_tag
        [[ "$leftover" == no ]] || remove_login_settings
        for rev in $revisions; do delete_revision "$rev"; done
      fi
    fi
    sleep 3
  done
  echo "警告: $AUTH_SERVICE に、テスト用ログインの確認用リビジョンが残っています。もう一度: ./scripts/prod_check.sh --cleanup" >&2
  return 1
}

# ---- 後始末（trap。失敗・中断でも必ず行う）
login_touched=false
proxy_started=false
member_added=false

cleanup() {
  local rc=$?
  trap - EXIT
  trap '' INT TERM HUP # 片付けは、途中で止めさせない
  set +e
  # 端末の Ctrl-C は docker と gcloud にも届いて止まりうるので、失敗したらやり直す（何度流しても同じ結果）
  stop_container_jobs || stop_container_jobs
  if [[ "$member_added" == true ]]; then
    echo "[片付け] 利用資格を外す"
    for _ in 1 2 3; do
      if wcx_db "$(admin_cmd remove --email "$EMAIL" --apply) | tail -1"; then
        member_added=false
        break
      fi
    done
    if [[ "$member_added" == true ]]; then
      echo "警告: テストユーザーの利用資格を外せませんでした（app_members に残っています）。もう一度: ./scripts/prod_check.sh --cleanup" >&2
      rc=1
    fi
  fi
  if [[ "$login_touched" == true ]]; then
    disable_login || rc=1
    login_touched=false
  fi
  if [[ "$proxy_started" == true ]]; then
    w docker rm -f "$DB_PROXY"
    proxy_started=false
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# 本番の DB への接続（開発コンテナの 127.0.0.1:5432。この実行のあいだだけ）
open_db() {
  proxy_started=true
  if [[ -n "$DRY_RUN" ]]; then
    w docker run -d --name "$DB_PROXY" --network "container:$DEVCONTAINER" -e ALLOYDB_PROXY_TOKEN "$DB_PROXY_IMAGE" "$DB_INSTANCE" --public-ip --health-check
  else
    docker rm -f "$DB_PROXY" >/dev/null 2>&1 || true
    ALLOYDB_PROXY_TOKEN="$(gcloud auth print-access-token)" docker run -d --name "$DB_PROXY" --network "container:$DEVCONTAINER" \
      -e ALLOYDB_PROXY_TOKEN "$DB_PROXY_IMAGE" "$DB_INSTANCE" --public-ip --health-check >/dev/null
    cx "curl -fsS --noproxy '*' --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null http://127.0.0.1:9090/startup 2>/dev/null" \
      || die "AlloyDB Auth Proxy が準備完了になりません"
    db_url="$(gcloud secrets versions access latest --secret=alloydb-database-url --project "$PROJECT_ID")" || die "本番の DB の接続文字列を読めません"
  fi
}

if [[ "$do_cleanup" == true ]]; then
  echo "=== 片付け: $AUTH_SERVICE の確認用リビジョンとタグ ${AUTH_TAG}、テストユーザーの利用資格、DB への接続を片付ける（100% のリビジョンは変えない） ==="
  confirm "実行してよいですか?"
  login_touched=true
  member_added=true
  open_db
  exit 0 # 片付けは、後始末の trap が行う
fi

if [[ "$do_setup" == true ]]; then
  echo "=== 準備: Infisical（dev）の TEST_LOGIN_EMAIL / TEST_LOGIN_TOKEN を Secret Manager（${PROJECT_ID}）に入れ、$AUTH_SERVICE が読めるようにする ==="
  confirm "実行してよいですか?"
  for k in TEST_LOGIN_EMAIL TEST_LOGIN_TOKEN; do
    secret="$(tr 'A-Z_' 'a-z-' <<<"$k")"
    put=(secrets create "$secret" --replication-policy=automatic)
    if gcloud secrets describe "$secret" --project "$PROJECT_ID" >/dev/null 2>&1; then put=(secrets versions add "$secret"); fi
    if [[ -n "$DRY_RUN" ]]; then
      echo "+ （$DEVCONTAINER で Infisical dev の $k を読み、標準入力で）gcloud ${put[*]} --data-file=- --project $PROJECT_ID"
    else
      value="$(cx "infisical export --projectId \"\$INFISICAL_PROJECT_ID_DEV\" --env dev --path / --format json 2>/dev/null \
        | python3 -c 'import sys,json,os; d={e[\"key\"]:e[\"value\"] for e in json.load(sys.stdin)}; sys.stdout.write(d[os.environ[\"K\"]])'" -e K="$k")" \
        || die "Infisical から $k を読めません"
      [[ -n "$value" ]] || die "Infisical の $k が空です"
      printf %s "$value" | w gcloud "${put[@]}" --data-file=- --project "$PROJECT_ID" --quiet
      unset value
    fi
    w gcloud secrets add-iam-policy-binding "$secret" --project "$PROJECT_ID" --quiet \
      --member="serviceAccount:$AUTH_SERVICE@$PROJECT_ID.iam.gserviceaccount.com" --role=roles/secretmanager.secretAccessor
  done
  echo "終わりました"
  exit 0
fi

modes=""
[[ "$do_chat" == true ]] && modes="$modes --chat"
[[ "$do_stream" == true ]] && modes="$modes --stream"
[[ "$do_screen" == true ]] && modes="$modes --screen"
for s in $scenarios; do modes="$modes --browse $s"; done

# ---- 計画と確認
echo "=== 本番の確認${modes} ==="
echo "- 認証サービス $AUTH_SERVICE に、通信 0% の確認用リビジョン（タグ ${AUTH_TAG}）を作り、そこだけでテスト用ログインを有効にする（終わったら必ず消す）"
echo "- 本番 DB のテストユーザーに、利用資格を一時的に付けて外す（access_audit に記録が残る）"
if [[ "$do_chat" == true ]]; then echo "- --chat: 資格なしで 403 → 資格ありで 200（本番の LLM を 1 回呼ぶ）"; fi
if [[ "$do_stream" == true ]]; then echo "- --stream: /chat/stream に 1 回送る（質問: ${question}）"; fi
if [[ "$do_screen" == true ]]; then echo "- --screen: 本番の画面で 1 回送る（質問: ${question}）。スクリーンショットを .playwright-mcp/ に残す"; fi
for s in $scenarios; do
  case "${s%%=*}" in
    chat-2turns) echo "- --browse $s: 本番の画面で 2 往復する（質問: ${question} と、続けて聞く候補の 1 つ。実 API・課金が 2 回）。画像を .playwright-mcp/ に残す。ビューポート ${viewport}、テーマ ${theme}、引数 ${scenario_args}" ;;
    screen-check) echo "- --browse $s: 本番の画面で 1 回送る（質問: ${question}。実 API・課金が 1 回）。画像を .playwright-mcp/ に残す" ;;
    *) echo "- --browse $s: 本番の画面を操作して撮る（scripts/prod_scenarios/${s%%=*}.cjs を読んで、課金（実 API）が無いか確かめてから実行）。画像を .playwright-mcp/ に残す。ビューポート ${viewport}、テーマ ${theme}、引数 ${scenario_args}" ;;
  esac
done
confirm "実行してよいですか?"

state="$(auth_state)" || die "$AUTH_SERVICE の状態を読めません"
read -r live_rev tag_url leftover <<<"$state"
[[ "$live_rev" != - ]] || die "$AUTH_SERVICE の 100% のリビジョンが 1 つに決まりません"
[[ "$tag_url" == - && "$leftover" == no ]] || die "前の確認用リビジョンが残っています。先に: ./scripts/prod_check.sh --cleanup"
for secret in test-login-email test-login-token; do
  gcloud secrets describe "$secret" --project "$PROJECT_ID" >/dev/null 2>&1 \
    || die "Secret Manager の $secret を確かめられません。まだ入れていなければ、先に: ./scripts/prod_check.sh --setup"
done

open_db

# ---- テスト用ログインの有効化（通信 0% の確認用リビジョンだけ）
login_touched=true
w gcloud run services update "$AUTH_SERVICE" "${LOC[@]}" --no-traffic --tag "$AUTH_TAG" \
  --container app --update-secrets=TEST_LOGIN_EMAIL=test-login-email:latest,TEST_LOGIN_TOKEN=test-login-token:latest \
  || die "確認用のリビジョンを作れませんでした"
if [[ -z "$DRY_RUN" ]]; then
  state="$(auth_state)" || die "$AUTH_SERVICE の状態を読めません"
  read -r now_rev login_origin _ <<<"$state"
  [[ "$now_rev" == "$live_rev" ]] || die "100% のリビジョンが変わりました（$live_rev → ${now_rev}）。片付けて終わります"
  [[ "$login_origin" == https://* ]] || die "確認用のリビジョンの URL が分かりません。片付けて終わります"
fi
echo "[有効化] 確認用のリビジョンだけで、テスト用ログインを有効にしました（100% は $live_rev のまま）"

# ログインだけ試す（/chat は呼ばない。課金なし）。DB が眠っていると、起きるまで失敗することがある
if [[ -z "$DRY_RUN" ]]; then
  ready=false
  for i in 1 2 3 4 5 6; do
    out="$(cx "infisical sm run --silent --projectId \"\$INFISICAL_PROJECT_ID_DEV\" --env=dev -- python3 scripts/prod_smoke_chat.py 2>&1 | awk '!/ INF /'" || true)"
    if grep -q '^sign-in: 200' <<<"$out"; then
      ready=true
      break
    fi
    sleep 10
  done
  [[ "$ready" == true ]] || die "テスト用ログインでサインインできません。片付けて終わります"
fi

# ---- 確認
failed=0
check_not_member() {
  # 出力を変数に取ってから判定する（grep -q で打ち切ると、pipefail で SIGPIPE が失敗に見える）
  wcx_db "b=\$($(admin_cmd show --email "$EMAIL")); case \"\$b\" in *'利用資格: なし'*) ;; *) echo 'テストユーザーに資格が残っているか、DB を読めません。先に: ./scripts/prod_check.sh --cleanup'; exit 1 ;; esac"
}
add_member() {
  check_not_member
  member_added=true
  wcx_db "$(admin_cmd add --email "$EMAIL" --note prod-check --apply)"
}
remove_member() {
  [[ "$member_added" == true ]] || return 0
  wcx_db "$(admin_cmd remove --email "$EMAIL" --apply) | tail -1"
  member_added=false
}

if [[ "$do_chat" == true ]]; then
  echo
  echo "--- --chat（資格なし 403 → 資格あり 200）"
  check_not_member
  member_added=true # 資格は、このスクリプトが付けて外す。途中で止まったときは、こちらで外す
  if wcx_db "MEMBERSHIP_CHECK_EMAIL=$EMAIL bash scripts/prod_membership_check.sh"; then
    member_added=false
  else
    failed=1
    remove_member
  fi
fi

if [[ "$do_stream" == true || "$do_screen" == true || -n "$scenarios" ]]; then
  add_member
  # 資格の判定は各インスタンスが短時間（既定 60 秒）控える。直前に「資格なし」を控えていなければ待たなくてよい
fi

if [[ "$do_stream" == true ]]; then
  echo
  echo "--- --stream"
  wcx "infisical sm run --silent --projectId \"\$INFISICAL_PROJECT_ID_DEV\" --env=dev -- python3 scripts/prod_smoke_chat.py --stream --question \"\$QUESTION\" 2>&1 | awk '!/ INF /'" || failed=1
fi

if [[ "$do_screen" == true ]]; then
  echo
  echo "--- --screen"
  SHOT_NAME="prod-screen-check-$(date +%m%d-%H%M)"
  SHOT="/workspaces/docunavi/.playwright-mcp/${SHOT_NAME}.png"
  # 共通の実行部（--browse と同じ prod_browse.cjs）で、シナリオ screen-check を動かす
  wcx "cd frontend && NODE_PATH=\$PWD/node_modules SCENARIO=screen-check SHOT_NAME=$SHOT_NAME infisical sm run --silent --projectId \"\$INFISICAL_PROJECT_ID_DEV\" --env=dev -- node ../scripts/prod_browse.cjs 2>&1 | awk '!/ INF /'" || failed=1
  [[ -n "$DRY_RUN" ]] || echo "スクリーンショット: ${SHOT#/workspaces/docunavi/}（開発コンテナ・ホストの docunavi/ 直下）"
fi

for s in $scenarios; do
  echo
  echo "--- --browse $s"
  sname="${s%%=*}"
  sshot=""
  [[ "$s" == *=* ]] && sshot="${s#*=}"
  wcx "cd frontend && NODE_PATH=\$PWD/node_modules SCENARIO=$sname SHOT_NAME=$sshot infisical sm run --silent --projectId \"\$INFISICAL_PROJECT_ID_DEV\" --env=dev -- node ../scripts/prod_browse.cjs 2>&1 | awk '!/ INF /'" || failed=1
done

remove_member
echo
if [[ "$failed" == 0 ]]; then
  echo "結果: 合格"
else
  echo "結果: 不合格（上の出力を見てください）"
fi
exit "$failed"
