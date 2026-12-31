"""Cloud Run のサービス・Job の設定に、AlloyDB Auth Proxy のコンテナを足す（docs/decisions/0018）。

いまの設定を読み、DATABASE_URL の Secret を新しい DB のものに差し替え、Auth Proxy を足した設定を標準出力へ書く。
検索の MCP（docunavi-mcp）は読むだけなので、読み取り専用のユーザーの Secret にする。
Cloud Run には触れない。反映は、出力を見てから `gcloud run services replace` / `jobs replace` で行う。

  gcloud run services describe docunavi --format=json … | python3 -I ops/alloydb/attach_proxy.py --tag alloydb > new.json
  gcloud run services replace new.json …

- ほかの環境変数・Secret・CPU・メモリ・イメージ（--image が無いとき）は、そのまま引き継ぐ。
- サービスのトラフィックは動かさない。新しいリビジョンは 0% で、--tag の URL だけから見られる。100% への切り替えは scripts/preview.sh promote。
- Job は、置き換えた時点で次の実行から新しい DB を使う（配分が無い）。
- 出力には環境変数の値が入る。画面に出さず、ファイルに書いて、使い終わったら消す。
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from typing import Any

INSTANCE = (
    "projects/docunavi-app/locations/asia-northeast1/clusters/docunavi-express/instances/docunavi-express-primary"
)
PROXY = {
    "name": "proxy",
    "image": "gcr.io/alloydb-connectors/alloydb-auth-proxy:1.18.0",
    # --public-ip: 公開の DNS 名でつなぐ（専用の接続口 PSC は使わない）。--lazy-refresh: 要求が無い間は CPU が止まるので、つなぐときに証明書を取る。
    # --address: 起動の確認がコンテナの外から来るので 0.0.0.0 が要る。外からの入口（ports）は無いので、インスタンスの外からは届かない。
    "args": [INSTANCE, "--public-ip", "--lazy-refresh", "--port=5432", "--address=0.0.0.0"],
    "resources": {"limits": {"cpu": "1", "memory": "128Mi"}},
    "startupProbe": {"tcpSocket": {"port": 5432}, "periodSeconds": 2, "timeoutSeconds": 1, "failureThreshold": 15},
}
DATABASE_SECRET = {"key": "1", "name": "alloydb-database-url"}
# 読むだけのサービスには、読み書きできるユーザーの接続文字列を渡さない（docs/mcp-tool-design.md）
READONLY_SECRET = {"key": "1", "name": "alloydb-readonly-url"}
READONLY_SERVICES = frozenset({"docunavi-mcp"})
DEPENDENCIES = "run.googleapis.com/container-dependencies"
# サーバーが付ける注釈。置き換えには渡さない
SERVER_ANNOTATIONS = re.compile(
    r"^(serving\.knative\.dev/(creator|lastModifier)"
    r"|run\.googleapis\.com/(creator|lastModifier|operation-id|urls|ingress-status|client-name|client-version))$"
)


class AttachError(Exception):
    """想定と違う設定。環境変数の値は入れない。"""


def _switch_database(env: list[dict[str, Any]], secret: dict[str, str]) -> None:
    urls = [e for e in env if e["name"] == "DATABASE_URL"]
    if len(urls) != 1 or "secretKeyRef" not in urls[0].get("valueFrom", {}):
        raise AttachError("DATABASE_URL must come from exactly one Secret")
    urls[0]["valueFrom"] = {"secretKeyRef": dict(secret)}


def _keep_traffic(config: dict[str, Any], tag: str) -> None:
    """新しいリビジョンに名前を付け、タグだけで見られるようにする。いまの配分は変えない。"""
    template, traffic = config["spec"]["template"]["metadata"], config["spec"].get("traffic", [])
    if not traffic or any(t.get("latestRevision") and t.get("percent") for t in traffic):
        raise AttachError("latestRevision takes traffic; pin the current revision first")
    if any(t.get("tag") == tag for t in traffic):
        raise AttachError(f"tag {tag} is already in use")
    current = re.fullmatch(r"(.+)-(\d{5})-[a-z0-9]{3}", template.get("name", ""))
    if current is None:
        raise AttachError("the current revision has an unexpected name")
    template["name"] = f"{current[1]}-{int(current[2]) + 1:05d}-adb"
    traffic.append({"revisionName": template["name"], "tag": tag})


def attach(config: dict[str, Any], *, tag: str, image: str | None = None) -> dict[str, Any]:
    if config.get("kind") not in ("Service", "Job"):
        raise AttachError("expected a Cloud Run Service or Job")
    source = config["metadata"]
    annotations = {k: v for k, v in source.get("annotations", {}).items() if not SERVER_ANNOTATIONS.match(k)}
    out = {
        "apiVersion": config["apiVersion"],
        "kind": config["kind"],
        "metadata": {"name": source["name"], "annotations": annotations},
        "spec": copy.deepcopy(config["spec"]),
    }
    template = out["spec"]["template"]
    spec = template["spec"]["template"]["spec"] if out["kind"] == "Job" else template["spec"]
    if len(spec["containers"]) != 1:
        raise AttachError("expected exactly one container (is the proxy already attached?)")
    app = spec["containers"][0]
    app["name"] = "app"
    if image:
        app["image"] = image
    _switch_database(app.get("env", []), READONLY_SECRET if source["name"] in READONLY_SERVICES else DATABASE_SECRET)
    spec["containers"].append(copy.deepcopy(PROXY))
    template["metadata"].setdefault("annotations", {})[DEPENDENCIES] = json.dumps({"app": ["proxy"]})
    if out["kind"] == "Service":
        _keep_traffic(out, tag)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Cloud Run の設定に AlloyDB Auth Proxy を足す（標準入力 → 標準出力）")
    parser.add_argument("--tag", default="alloydb", help="サービスの新しいリビジョンに付けるタグ")
    parser.add_argument("--image", help="アプリのイメージも替えるとき")
    args = parser.parse_args()
    try:
        out = attach(json.load(sys.stdin), tag=args.tag, image=args.image)
    except AttachError as e:
        print(f"attach_proxy: {e}", file=sys.stderr)
        return 2
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
