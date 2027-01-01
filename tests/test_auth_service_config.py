"""ops/alloydb/auth-service.yaml（認証サービス docunavi-auth の Cloud Run の設定）が、Node 版の認証と Auth Proxy の形に合うこと。"""

import json
import re
from pathlib import Path

import yaml

from ops.alloydb import attach_proxy
from scripts import prod_smoke_chat

ROOT = Path(__file__).parents[1]
CONFIG = yaml.safe_load((ROOT / "ops/alloydb/auth-service.yaml").read_text(encoding="utf-8"))
TEMPLATE = CONFIG["spec"]["template"]
APP, PROXY = TEMPLATE["spec"]["containers"]
ENV = {e["name"]: e for e in APP["env"]}


def test_proxy_is_the_same_as_the_api_and_starts_first():
    assert PROXY == attach_proxy.PROXY
    assert json.loads(TEMPLATE["metadata"]["annotations"][attach_proxy.DEPENDENCIES]) == {"app": ["proxy"]}
    assert ENV["DATABASE_URL"]["valueFrom"] == {"secretKeyRef": attach_proxy.DATABASE_SECRET}


def test_secrets_come_from_secret_manager_with_pinned_versions():
    names = {"BETTER_AUTH_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "DATABASE_URL"}
    assert {n for n, e in ENV.items() if "valueFrom" in e} == names
    assert all(ENV[n]["valueFrom"]["secretKeyRef"]["key"].isdigit() for n in names)


def test_issuer_is_the_public_web_url_and_test_login_stays_off():
    # 本番の画面の URL を持つ、確認用のスクリプト 2 本の既定値と同じであること（.cjs は実行せず、本文から取り出す）
    browse = (ROOT / "scripts/prod_browse.cjs").read_text(encoding="utf-8")
    browse_default = re.findall(r"^const WEB = \(process\.env\.WEB \|\| '([^']+)'\)", browse, re.M)
    assert [ENV["BETTER_AUTH_URL"]["value"]] == [prod_smoke_chat.DEFAULT_WEB] == browse_default
    assert ENV["JWT_AUDIENCE"]["value"] == "docunavi"
    assert not [n for n in ENV if n.startswith("TEST_LOGIN")]


def test_a_deploy_sends_all_traffic_to_the_new_revision():
    # 本番の確認（scripts/prod_check.sh）のあとは、通信が今のリビジョンに固定されている
    assert CONFIG["spec"]["traffic"] == [{"latestRevision": True, "percent": 100}]


def test_has_no_namespace_so_gcloud_needs_no_extra_api():
    assert "namespace" not in CONFIG["metadata"]


def test_scale_is_capped_and_the_service_has_its_own_account():
    assert TEMPLATE["metadata"]["annotations"]["autoscaling.knative.dev/maxScale"] == "2"
    assert TEMPLATE["spec"]["serviceAccountName"] == "docunavi-auth@docunavi-app.iam.gserviceaccount.com"
