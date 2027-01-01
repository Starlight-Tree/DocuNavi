"""scripts/prod_run.sh（本番の環境変数つきでコマンドを動かす）。今の本番の DB（AlloyDB）だけにつなぎ、移行前の接続文字列を渡さないこと。
gcloud・docker・infisical は偽物で、コンテナの中のシェルの行は本当に流す（本番には触れない）。"""

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "prod_run.sh"

FAKE_GCLOUD = """#!/bin/sh
case "$*" in
  *"versions access"*) for a in "$@"; do case "$a" in --secret=*) echo "url-of-${a#--secret=}" ;; esac; done ;;
  *) echo fake-token ;;
esac
"""
# exec は、-e の環境変数を足して、渡されたシェルの行を手元で流す
FAKE_DOCKER = f"""#!{sys.executable}
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps(args) + "\\n")
if args[0] == "run":
    sys.exit(int(os.environ["FAKE_PROXY_EXISTS"]))
if args[0] != "exec" or "curl" in args:
    sys.exit(0)
env = {{k: v for k, v in os.environ.items() if k != "PROD_DB_URL"}}
for flag, value in zip(args, args[1:]):
    if flag == "-e":
        name, sep, text = value.partition("=")
        env[name] = text if sep else os.environ[name]
line = args[-1].replace("cd /workspaces/docunavi ", "cd " + os.environ["FAKE_REPO"] + " ")
sys.exit(subprocess.run(["bash", "-c", line], env=env).returncode)
"""
# 本番の Infisical と同じく、移行前の DB の接続文字列を入れて、-- のあとのコマンドを動かす
FAKE_INFISICAL = """#!/bin/sh
while [ "$1" != -- ]; do shift; done
shift
echo "INF Injecting 3 Infisical secrets into your application process" >&2
DATABASE_URL=old-url DIRECT_URL=old-url AUTH_VALUE=from-infisical exec "$@"
"""
SHOW_ENV = "import json, os, sys; print(json.dumps([dict(os.environ), sys.argv[1:]]))"


def run(root: Path, *args: str, proxy_exists: bool = False) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    bin_dir, calls = root / "bin", root / "calls.jsonl"
    bin_dir.mkdir(parents=True)
    (root / ".dev-local").mkdir()
    (root / ".dev-local" / "infisical-ids.env").write_text("INFISICAL_PROJECT_ID_PROD=test\n", encoding="utf-8")
    for name, body in (("gcloud", FAKE_GCLOUD), ("docker", FAKE_DOCKER), ("infisical", FAKE_INFISICAL)):
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_REPO": str(root)}
    env |= {"FAKE_CALLS": str(calls), "FAKE_PROXY_EXISTS": str(int(proxy_exists))}
    result = subprocess.run([str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=30)
    lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return result, [json.loads(line) for line in lines]


def test_each_option_connects_as_its_own_user_and_the_old_urls_never_reach_the_command(tmp_path):
    for option, name, url in (
        ("--pg", "DATABASE_URL", "url-of-alloydb-database-url"),
        ("--migrate", "MIGRATE_DATABASE_URL", "url-of-alloydb-migrator-url"),
        (None, None, None),
    ):
        command = ["-e", "EXTRA=追加 1", sys.executable, "-c", SHOW_ENV, "引数 1", "$HOME"]
        result, calls = run(tmp_path / str(option), *([option] if option else []), *command)
        assert result.returncode == 0, result.stderr
        env, argv = json.loads(result.stdout)  # Infisical の情報行は、出力に混ざらない
        assert argv == ["引数 1", "$HOME"] and env["EXTRA"] == "追加 1" and env["AUTH_VALUE"] == "from-infisical"
        assert "old-url" not in env.values() and "PROD_DB_URL" not in env
        assert {k: v for k, v in env.items() if v.startswith("url-of-")} == ({name: url} if name else {})
        assert (env.get("DB_BACKEND") == "pg") == (option == "--pg")
        assert (env.get("MIGRATE_TARGET") == "alloydb") == (option == "--migrate")
        # 接続文字列とトークンは、コマンドの引数に載せない。Auth Proxy は、使うときだけ動かして消す
        assert "url-of-" not in json.dumps(calls) and "fake-token" not in json.dumps(calls)
        assert [c[0] for c in calls] == (["run", "exec", "exec", "rm"] if option else ["exec"])


def test_the_proxy_is_removed_and_the_exit_code_is_kept_when_the_command_fails(tmp_path):
    result, calls = run(tmp_path, "--pg", sys.executable, "-c", "raise SystemExit(3)")
    assert result.returncode == 3 and calls[-1][:2] == ["rm", "-f"]


def test_a_proxy_used_by_another_run_is_left_alone(tmp_path):
    result, calls = run(tmp_path, "--migrate", "true", proxy_exists=True)
    assert result.returncode == 2 and "docker rm -f" in result.stderr
    assert [c[0] for c in calls] == ["run"]


def test_bad_arguments_are_refused_before_anything_runs(tmp_path):
    for i, args in enumerate(((), ("--pg",), ("--pg", "--migrate", "true"), ("-e", "novalue", "true"), ("-e",))):
        result, calls = run(tmp_path / str(i), *args)
        assert result.returncode == 2 and not calls, args
