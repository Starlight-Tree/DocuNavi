"""scripts/prod_check.sh（本番の確認をテスト専用ユーザーで 1 コマンドにまとめる）。引数の検査は、何かを実行する前に終わること。
テスト用ログインは、通信 0% の確認用リビジョンだけで有効になり、失敗しても残らないこと（gcloud と docker は偽物。本番には触れない）。"""

import json
import os
import subprocess
import sys
from pathlib import Path

from ops.alloydb import attach_proxy

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "prod_check.sh"

# 認証サービスのリビジョンと通信の割り当てだけをまねる。状態は FAKE_STATE のファイルに持つ
FAKE_GCLOUD = f"""#!{sys.executable}
import json, os, sys
args, path = sys.argv[1:], os.environ["FAKE_STATE"]
s = json.load(open(path))
s["calls"].append(["gcloud", *args])
out, rc = "", 0
def value(flag):
    return next((a.split("=", 1)[1] for a in args if a.startswith(flag + "=")), args[args.index(flag) + 1] if flag in args else "")
containers = lambda rev: [{{"env": [{{"name": n}} for n in s["revisions"][rev]]}}]
if args[:3] == ["run", "services", "describe"]:
    traffic = spec_traffic = [{{"revisionName": s["live"], "percent": 100}}]
    if s["tagged"]:
        tag = {{"revisionName": s["tagged"], "tag": "test-login"}}
        spec_traffic = [*traffic, tag]
        if not s["broken"]:
            traffic = [*traffic, {{**tag, "url": "https://test-login---auth.example"}}]
    out = json.dumps({{"status": {{"traffic": traffic}}, "spec": {{"traffic": spec_traffic, "template": {{"spec": {{"containers": containers(s["latest"])}}}}}}}})
elif args[:3] == ["run", "services", "update"]:
    env = set(s["revisions"][s["latest"]]) | {{kv.split("=")[0] for kv in value("--update-secrets").split(",") if kv}}
    env -= set(value("--remove-secrets").split(","))
    s["latest"] = f"rev-{{len(s['calls'])}}"
    s["revisions"][s["latest"]] = sorted(env)
    if "--no-traffic" not in args:
        s["live"] = s["latest"]
    if "--tag" in args:
        s["tagged"] = s["latest"]
        rc = int(s["broken"])
elif args[:3] == ["run", "services", "update-traffic"]:
    s["tagged"] = None
elif args[:3] == ["run", "revisions", "list"]:
    out = json.dumps([{{"metadata": {{"name": r}}, "spec": {{"containers": containers(r)}}}} for r in s["revisions"]])
elif args[:3] == ["run", "revisions", "delete"]:
    if args[3] in (s["latest"], s["live"], s["tagged"]):
        rc = 1
    else:
        del s["revisions"][args[3]]
elif args[:2] == ["secrets", "describe"]:
    rc = int(args[2] not in s["secrets"])
elif args[:2] == ["auth", "print-access-token"] or args[:3] == ["secrets", "versions", "access"]:
    out = "fake-secret"
json.dump(s, open(path, "w"))
print(out)
sys.exit(rc)
"""
FAKE_DOCKER = f"""#!{sys.executable}
import json, os, signal, sys
args, path = sys.argv[1:], os.environ["FAKE_STATE"]
s = json.load(open(path))
s["calls"].append(["docker", *args])
json.dump(s, open(path, "w"))
if args[0] == "inspect":
    print("true")
elif args[0] == "exec" and "prod_smoke_chat.py" in args[-1]:
    print("sign-in: " + os.environ["FAKE_SIGN_IN"])
elif args[0] == "exec" and os.environ["FAKE_STOP_AT"] and os.environ["FAKE_STOP_AT"] in args[-1]:
    os.kill(os.getppid(), signal.SIGTERM)
    sys.exit(130)
elif args[0] == "exec" and "member remove" in args[-1]:
    sys.exit(130 if sum("member remove" in c[-1] for c in s["calls"]) <= int(os.environ["FAKE_REMOVE_FAILURES"]) else 0)
"""


class Sandbox:
    """偽の gcloud・docker・sleep で prod_check.sh を動かす。"""

    def __init__(self, root: Path, *, tagged: bool = False, broken: bool = False, secrets: bool = True) -> None:
        self.state_file = root / "state.json"
        self.bin = root / "bin"
        self.bin.mkdir()
        for name, body in (("gcloud", FAKE_GCLOUD), ("docker", FAKE_DOCKER), ("sleep", "#!/bin/sh\n")):
            (self.bin / name).write_text(body, encoding="utf-8")
            (self.bin / name).chmod(0o755)
        revisions = {"prod": ["DATABASE_URL"]}
        if tagged:
            revisions["old-check"] = ["DATABASE_URL", "TEST_LOGIN_EMAIL", "TEST_LOGIN_TOKEN"]
        latest = list(revisions)[-1]
        state = {"revisions": revisions, "latest": latest, "live": "prod", "tagged": latest if tagged else None}
        # broken: 確認用のリビジョンが動かない（更新は失敗し、タグは spec にだけ残る）
        state |= {"broken": broken, "secrets": ["test-login-email", "test-login-token"] if secrets else []}
        self.state_file.write_text(json.dumps({**state, "calls": []}), encoding="utf-8")

    def run(
        self, *args: str, sign_in: str = "200", stop_at: str = "", remove_failures: int = 0
    ) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k != "PREVIEW_DRY_RUN"}
        env |= {
            "PATH": f"{self.bin}{os.pathsep}{env['PATH']}",
            "FAKE_STATE": str(self.state_file),
            "FAKE_SIGN_IN": sign_in,
            "FAKE_STOP_AT": stop_at,
            "FAKE_REMOVE_FAILURES": str(remove_failures),
        }
        return subprocess.run([str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)

    @property
    def state(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def calls(self, *words: str) -> list[list[str]]:
        return [c for c in self.state["calls"] if all(any(w in a for a in c) for w in words)]

    def assert_no_test_login_is_left(self) -> None:
        state = self.state
        assert state["live"] == "prod" and state["tagged"] is None
        assert not [r for r, env in state["revisions"].items() if any(n.startswith("TEST_LOGIN") for n in env)]


def run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PREVIEW_DRY_RUN": "1"}
    return subprocess.run([str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=30)


def test_bad_arguments_are_refused_before_anything_runs():
    for args in (
        (),
        ("--nope",),
        ("--chat", "extra"),
        ("--stream", "--question"),
        ("--screen", "--question", ""),
        ("--setup", "--chat"),
        ("--cleanup", "--setup"),
    ):
        result = run(*args)
        assert result.returncode == 2, args
        # 書き込みの表示（DRY_RUN では「+ …」）も、計画の表示も出ていない
        assert "+ " not in result.stdout, args
        assert "=== 本番の確認" not in result.stdout, args


def test_help_lists_the_three_modes_and_the_host_only_rule():
    result = run("--help")
    assert result.returncode == 0
    for word in ("--chat", "--stream", "--screen", "ホストのターミナル", "trap"):
        assert word in result.stdout, word


def test_the_login_is_open_only_on_a_revision_without_traffic_and_is_removed(tmp_path):
    box = Sandbox(tmp_path)
    result = box.run("--stream", "-y")
    assert result.returncode == 0, result.stdout + result.stderr
    box.assert_no_test_login_is_left()
    [opened] = box.calls("--update-secrets=")
    assert "--no-traffic" in opened and opened[opened.index("--tag") + 1] == "test-login"
    # ログインは確認用のリビジョンの URL で行い、資格は付けて外す
    assert all("AUTH_LOGIN_ORIGIN=https://test-login---auth.example" in c for c in box.calls("prod_smoke_chat.py"))
    assert len(box.calls("member add")) == 1 and len(box.calls("member remove")) == 1
    # 接続文字列とトークンは、コマンドの引数にも画面にも出さない
    assert "fake-secret" not in json.dumps(box.state["calls"]) + result.stdout + result.stderr
    assert box.calls("docker", "rm", "docunavi-prod-check-proxy")


def test_a_failed_sign_in_still_removes_the_login_and_never_adds_the_membership(tmp_path):
    box = Sandbox(tmp_path)
    result = box.run("--stream", "-y", sign_in="400")
    assert result.returncode == 2 and "サインインできません" in result.stderr
    box.assert_no_test_login_is_left()
    assert not box.calls("member add")


def test_a_revision_that_never_starts_is_removed_with_its_tag(tmp_path):
    box = Sandbox(tmp_path, broken=True)
    result = box.run("--stream", "-y")
    assert result.returncode == 2 and "作れませんでした" in result.stderr
    box.assert_no_test_login_is_left()
    assert not box.calls("member add")


def test_the_check_does_not_start_before_the_setup(tmp_path):
    box = Sandbox(tmp_path, secrets=False)
    result = box.run("--stream", "-y")
    assert result.returncode == 2 and "--setup" in result.stderr
    assert not box.calls("run", "services", "update") and not box.calls("docker", "run")


def test_an_interrupted_check_stops_its_jobs_and_removes_the_membership_before_the_database_is_closed(tmp_path):
    for mode, stop_at in (("--chat", "prod_membership_check.sh"), ("--stream", "member add")):
        root = tmp_path / mode.strip("-")
        root.mkdir()
        box = Sandbox(root)
        result = box.run(mode, "-y", stop_at=stop_at)
        assert result.returncode == 130, result.stdout + result.stderr
        box.assert_no_test_login_is_left()
        calls = [" ".join(c) for c in box.state["calls"]]
        steps = [next(i for i, c in enumerate(calls) if word in c) for word in (stop_at, "kill -KILL", "member remove")]
        closed = max(i for i, c in enumerate(calls) if c.startswith("docker rm"))
        assert [*steps, closed] == sorted([*steps, closed])
        # 止める対象は、この実行の目印を持つ処理だけ。止める命令そのものには、目印を付けない
        started, stopped = box.calls(stop_at)[0], box.calls("kill -KILL")[0]
        assert f"PROD_CHECK_RUN={stopped[-1]}" in started
        assert not [a for a in stopped if a.startswith("PROD_CHECK_RUN=")]


def test_removing_the_membership_is_tried_again_and_a_failure_is_reported(tmp_path):
    for failures, tries, code in ((1, 2, 130), (9, 3, 1)):
        root = tmp_path / str(failures)
        root.mkdir()
        box = Sandbox(root)
        result = box.run("--stream", "-y", stop_at="member add", remove_failures=failures)
        assert result.returncode == code and len(box.calls("member remove")) == tries
        assert ("app_members に残っています" in result.stderr) == (code == 1)
        box.assert_no_test_login_is_left()


def test_a_leftover_revision_stops_the_check_until_it_is_cleaned_up(tmp_path):
    box = Sandbox(tmp_path, tagged=True)
    result = box.run("--chat", "-y")
    assert result.returncode == 2 and "--cleanup" in result.stderr
    assert not box.calls("--update-secrets=") and box.state["tagged"] == "old-check"
    result = box.run("--cleanup", "-y")
    assert result.returncode == 0, result.stdout + result.stderr
    box.assert_no_test_login_is_left()
    # 途中で止まった確認が残した利用資格も外し、DB への接続を閉じる
    assert len(box.calls("member remove")) == 1 and box.state["calls"][-1][:2] == ["docker", "rm"]


def test_the_database_proxy_is_the_same_as_the_one_in_production():
    text = SCRIPT.with_name("prod_db.sh").read_text(encoding="utf-8")
    assert f"DB_PROXY_IMAGE={attach_proxy.PROXY['image']}\n" in text
    assert f"DB_INSTANCE={attach_proxy.INSTANCE}\n" in text
