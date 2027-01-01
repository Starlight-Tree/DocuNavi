# 本番の DB（AlloyDB Express）へ、開発コンテナからつなぐ部品。prod_check.sh と prod_run.sh が読み込む（単独では実行しない）。
# 呼ぶ側が DEVCONTAINER と PROJECT_ID を決めておく。つなぐ先は、開発コンテナの 127.0.0.1:5432。使い終わったら、呼ぶ側が DB_PROXY のコンテナを消す。

# イメージと接続先は、ops/alloydb/attach_proxy.py と同じ（tests/test_prod_check_script.py が確かめる）
DB_PROXY=docunavi-prod-check-proxy
DB_PROXY_IMAGE=gcr.io/alloydb-connectors/alloydb-auth-proxy:1.18.0
DB_INSTANCE=projects/docunavi-app/locations/asia-northeast1/clusters/docunavi-express/instances/docunavi-express-primary

start_db_proxy() {
  ALLOYDB_PROXY_TOKEN="$(gcloud auth print-access-token)" docker run -d --name "$DB_PROXY" --network "container:$DEVCONTAINER" \
    -e ALLOYDB_PROXY_TOKEN "$DB_PROXY_IMAGE" "$DB_INSTANCE" --public-ip --health-check >/dev/null
}
wait_db_proxy() {
  docker exec -u vscode "$DEVCONTAINER" \
    curl -fsS --noproxy '*' --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null http://127.0.0.1:9090/startup 2>/dev/null
}
# 接続文字列を標準出力へ書く。変数に取り、表示しない
read_db_url() { # <Secret の名前>
  gcloud secrets versions access latest --secret="$1" --project "$PROJECT_ID"
}
