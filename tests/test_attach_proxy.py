"""ops/alloydb/attach_proxy.py（Cloud Run の設定に AlloyDB Auth Proxy を足す道具）。gcloud は呼ばず、設定の変換だけを確かめる。"""

import copy
import json

import pytest

from ops.alloydb import attach_proxy

OLD_URL = {"name": "DATABASE_URL", "valueFrom": {"secretKeyRef": {"key": "1", "name": "database-url"}}}
NEW_URL = {"name": "DATABASE_URL", "valueFrom": {"secretKeyRef": {"key": "1", "name": "alloydb-database-url"}}}
APP = {
    "image": "example/docunavi:abc1234",
    "env": [{"name": "AUTH_MODE", "value": "required"}, OLD_URL],
    "ports": [{"containerPort": 8080, "name": "h2c"}],
    "resources": {"limits": {"cpu": "1000m", "memory": "512Mi"}},
}
SERVICE = {
    "apiVersion": "serving.knative.dev/v1",
    "kind": "Service",
    "metadata": {
        "name": "docunavi",
        "namespace": "1",
        "uid": "u",
        "resourceVersion": "r",
        "generation": 101,
        "annotations": {"run.googleapis.com/ingress": "all", "run.googleapis.com/operation-id": "x"},
    },
    "spec": {
        "template": {
            "metadata": {"name": "docunavi-00100-viv", "annotations": {"autoscaling.knative.dev/maxScale": "2"}},
            "spec": {"containerConcurrency": 20, "containers": [APP], "serviceAccountName": "sa", "timeoutSeconds": 90},
        },
        "traffic": [
            {"percent": 100, "revisionName": "docunavi-00100-viv"},
            {"revisionName": "docunavi-00100-viv", "tag": "v20261225-3"},
        ],
    },
    "status": {"url": "https://example.test"},
}
JOB = {
    "apiVersion": "run.googleapis.com/v1",
    "kind": "Job",
    "metadata": {"name": "docunavi-history-cleanup", "namespace": "1", "annotations": {}},
    "spec": {
        "template": {
            "metadata": {"annotations": {"run.googleapis.com/execution-environment": "gen2"}},
            "spec": {
                "taskCount": 1,
                "template": {
                    "spec": {
                        "containers": [{"image": "example/job", "command": ["python"], "env": [OLD_URL]}],
                        "maxRetries": 1,
                    }
                },
            },
        }
    },
}


def containers(config: dict) -> list[dict]:
    spec = config["spec"]["template"]["spec"]
    return (spec["template"]["spec"] if config["kind"] == "Job" else spec)["containers"]


@pytest.mark.parametrize("config", [SERVICE, JOB], ids=["service", "job"])
def test_adds_the_proxy_and_switches_only_the_database_url(config) -> None:
    before = copy.deepcopy(config)
    out = attach_proxy.attach(config, tag="alloydb")
    assert config == before  # 渡した設定は書き換えない
    app, proxy = containers(out)
    original = containers(config)[0]
    assert app["name"] == "app"
    assert app["env"][-1] == NEW_URL
    assert app["env"][:-1] == original["env"][:-1]
    assert {k: v for k, v in app.items() if k not in ("name", "env")} == {
        k: v for k, v in original.items() if k != "env"
    }
    assert proxy["name"] == "proxy"
    assert proxy["args"][0].endswith("/clusters/docunavi-express/instances/docunavi-express-primary")
    assert {"--public-ip", "--lazy-refresh", "--port=5432", "--address=0.0.0.0"} <= set(proxy["args"])
    assert "ports" not in proxy  # 外からの入口は app だけ
    annotations = out["spec"]["template"]["metadata"]["annotations"]
    assert json.loads(annotations["run.googleapis.com/container-dependencies"]) == {"app": ["proxy"]}
    assert proxy["startupProbe"]["tcpSocket"] == {"port": 5432}  # 起動の順番は、この確認が無いと守られない


def test_the_search_mcp_gets_the_read_only_user() -> None:
    # 検索の MCP は読むだけ。読み書きできるユーザーの接続文字列を渡さない（docs/mcp-tool-design.md）
    config = copy.deepcopy(SERVICE)
    config["metadata"]["name"] = "docunavi-mcp"
    app, _ = containers(attach_proxy.attach(config, tag="alloydb"))
    assert app["env"][-1]["valueFrom"] == {"secretKeyRef": {"key": "1", "name": "alloydb-readonly-url"}}


def test_service_keeps_all_traffic_on_the_current_revision() -> None:
    out = attach_proxy.attach(SERVICE, tag="alloydb")
    new = out["spec"]["template"]["metadata"]["name"]
    assert new == "docunavi-00101-adb"  # scripts/preview.sh rollback が受け付ける形
    assert out["spec"]["traffic"] == [*SERVICE["spec"]["traffic"], {"revisionName": new, "tag": "alloydb"}]
    assert out["spec"]["template"]["metadata"]["annotations"]["autoscaling.knative.dev/maxScale"] == "2"


def test_drops_what_the_server_manages() -> None:
    out = attach_proxy.attach(SERVICE, tag="alloydb")
    assert "status" not in out
    # namespace を書くと、gcloud が Cloud Resource Manager API（このプロジェクトでは無効）を呼んで失敗する
    assert set(out["metadata"]) == {"name", "annotations"}
    assert out["metadata"]["annotations"] == {"run.googleapis.com/ingress": "all"}


def test_image_can_be_replaced() -> None:
    app, _ = containers(attach_proxy.attach(JOB, tag="alloydb", image="example/pg-backup:new"))
    assert app["image"] == "example/pg-backup:new"


def test_refuses_when_the_latest_revision_takes_traffic() -> None:
    # latestRevision に配分があると、置き換えた瞬間に新しいリビジョンが本番になる
    config = copy.deepcopy(SERVICE)
    config["spec"]["traffic"] = [{"latestRevision": True, "percent": 100}]
    with pytest.raises(attach_proxy.AttachError, match="latestRevision"):
        attach_proxy.attach(config, tag="alloydb")


def test_refuses_an_unexpected_shape() -> None:
    twice = attach_proxy.attach(SERVICE, tag="alloydb")
    with pytest.raises(attach_proxy.AttachError, match="container"):
        attach_proxy.attach(twice, tag="again")
    plain = copy.deepcopy(SERVICE)
    plain["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "DATABASE_URL", "value": "SHOULD-NOT-BE-SHOWN"}
    ]
    with pytest.raises(attach_proxy.AttachError, match="DATABASE_URL") as e:
        attach_proxy.attach(plain, tag="alloydb")
    assert "SHOULD-NOT-BE-SHOWN" not in str(e.value)
    used = copy.deepcopy(SERVICE)
    used["spec"]["traffic"].append({"revisionName": "docunavi-00099-abc", "tag": "alloydb"})
    with pytest.raises(attach_proxy.AttachError, match="tag"):
        attach_proxy.attach(used, tag="alloydb")
