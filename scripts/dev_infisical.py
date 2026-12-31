"""scripts/dev.sh の `infisical_py` が呼ぶ、Infisical（docunavi-local）の読み取り。直接は実行しない。

値の受け渡しは環境変数だけ（INF_TOKEN INF_AUTH PROJECT_NAME PROJECT_ID INF_ENV REQUIRED OUT MODE）。MODE の意味は dev.sh のコメントにある。
トークンと Secret の値は、表示しない（MODE=llmkey の標準出力だけは値そのもので、呼び出し側が変数に受ける）。
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

B = "https://app.infisical.com"
tok = os.environ["INF_TOKEN"]


def die(msg):
    sys.exit("dev: " + msg)


def get(path, optional=False):
    # 既定の User-Agent（Python-urllib）は、Infisical の手前の Cloudflare が 403（error code: 1010）で弾く
    req = urllib.request.Request(B + path, headers={"Authorization": "Bearer " + tok, "User-Agent": "dev-local/1.0"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=20))
    except urllib.error.HTTPError as e:
        if optional:
            return {}
        if e.code in (401, 403):
            hint = (
                "マシン ID（~/.infisical/identity）の権限と Client Secret の期限（TTL 180 日）を確認してください（Infisical の docunavi-local に Viewer で入っているか）。"
                if os.environ["INF_AUTH"] == "マシン ID"
                else "infisical login をやり直してください。"
            )
            die(
                f"Infisical に拒否されました（HTTP {e.code}。認証: {os.environ['INF_AUTH']}）。{hint}（プロジェクト {os.environ['PROJECT_NAME']} の権限も確認）"
            )
        die(f"Infisical の応答が不正です（HTTP {e.code}）。")
    except Exception as e:  # 通信の失敗。URL・トークンは出さない
        die(f"Infisical につながりません（{type(e).__name__}）。")


name = os.environ["PROJECT_NAME"]
want_id = os.environ["PROJECT_ID"]
env = os.environ["INF_ENV"]
allp = get("/api/v1/workspace").get("workspaces", [])
projects = [p for p in allp if p.get("id") == want_id]
if not projects:
    # 「存在しない」と即断しない。何が見えているかを、値を出さずに示す（ログイン中の組織・プロジェクト・ID・環境・パス・権限）
    orgs = get("/api/v1/organization", optional=True)  # マシン ID では 403 になる
    org_names = [o.get("name") for o in orgs.get("organizations", [])] if isinstance(orgs, dict) else []
    same_name = [p["id"] for p in allp if p.get("name") == name]
    die(
        f"Infisical のプロジェクト {name}（ID {want_id}）が、認証（{os.environ['INF_AUTH']}）から見えません。\n"
        f"  確認の順: 1) 認証が {os.environ['INF_AUTH']} のとき: マシン ID が docunavi-local に入っているか（Viewer）。ユーザーのログインのとき: ログイン中の組織 {org_names or '取得できません'}（別のアカウント・組織でログインしていないか。infisical user get / infisical org。マシン ID では組織の一覧は 403 になる）\n"
        f"  2) 見えているプロジェクト: {[p.get('name') for p in allp]}（同じ名前の別 ID: {same_name or 'なし'}）\n"
        f"  3) 環境 {env}・パス / ・自分の権限（プロジェクトの Members に自分がいるか）。\n"
        "  新しい登録・追加・ローテーションは、自動では行いません。理由と影響を示して、ユーザーの承認を得てください。"
    )
if env not in [e["slug"] for e in projects[0].get("environments", [])]:
    die(f"プロジェクト {name} に環境 {env} がありません。")
pid = want_id

if os.environ["MODE"] == "id":
    print(pid)
    sys.exit(0)

q = urllib.parse.urlencode(
    {"workspaceId": pid, "environment": env, "secretPath": "/", "recursive": "false", "include_imports": "false"}
)
have = {s["secretKey"]: s["secretValue"] for s in get("/api/v3/secrets/raw?" + q).get("secrets", [])}
if os.environ["MODE"] == "llmkey":
    value = have.get("GEMINI_API_KEY", "")
    if not value:
        die(
            f"Infisical（{name} / {env} / /）に GEMINI_API_KEY がありません（いまあるキー: {' '.join(sorted(have)) or 'なし'}）。\n"
            "  .env の既存のキーを写すには、ユーザーが自分の端末で scripts/dev.sh register-gemini を実行してください。自動では登録せず、新しいキーも作りません。"
        )
    if any(c.isspace() for c in value) or value == "your_api_key_here":
        die("Infisical の GEMINI_API_KEY の値が不正です（空白・改行を含む、またはテンプレートのままです）。")
    sys.stdout.write(value)
    sys.exit(0)

required = os.environ["REQUIRED"].split()
missing = [k for k in required if not have.get(k)]
if missing:
    die(
        f"Infisical（{name} / {env} / /）に足りないキー: {' '.join(missing)}（いまあるキー: {' '.join(sorted(have)) or 'なし'}）。\n"
        "  環境・パス・権限（読めないキーは出ません）を確認してください。初回なら register で登録します。既存の値がある場合は、上書き・追加の前に承認を得てください。"
    )
bad = [k for k in required if "\n" in have[k] or "\r" in have[k]]
if bad:
    die(f"値に改行があるキー: {' '.join(bad)}（.dev.vars の 1 行形式にできません）。")
out = os.environ["OUT"]
tmp = out + ".tmp"
try:
    os.unlink(tmp)
except FileNotFoundError:
    pass
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as f:
    for k in required:
        f.write(f"{k}={have[k]}\n")
os.chmod(tmp, 0o600)
os.replace(tmp, out)
print(
    f"dev: {out} を Infisical（{name} / {env} / /）から作りました（{len(required)} キー、権限 600。値は表示していません）"
)
