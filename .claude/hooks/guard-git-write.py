#!/usr/bin/env python3
"""PreToolUse(Bash) の小さなガード: git commit / git push のフック回避と秘密の混入、gh の PR・issue コメントの投稿。

  - git commit / git push の --no-verify（commit の -n も）→ 拒否
  - git commit: ステージ済みの差分（-a のときは追跡中の未ステージ分も）の追加行、またはコマンド文字列に、秘密のパターン → 拒否
  - git commit: 件名が英語の Conventional Commits（72 文字以内）でない → 拒否（検査は scripts/check_commit_messages.py。
    -m と標準入力のヒアドキュメントの件名だけを見る。-F ファイルや --amend だけのときは見ない）
  - gh pr comment / pr review / issue comment / api（コメント・レビューの書き込み）→ 確認。本文に秘密のパターンがあれば拒否
  - git add と git commit を、1 つのコマンドに並べる → 拒否（フックは実行の前に動くので、これからステージする内容を検査できない。分けて流す）
    差分は、git -C と、同じコマンドの中の cd の行き先で見る。行き先のフォルダーが分からない commit → 拒否
拒否の理由には、パターン名とファイル名・行番号だけを出す（値は出さない）。

限界: コマンド文字列の解析なので、別名・スクリプト経由・シェルの変数展開は防げない。誤操作と軽い取り込みへの網で、
完全な防御ではない（権限の deny と併用する）。gcloud・gh の書き込み全般のガードは guard-cloud-cli.py の役割で、ここは重ねない。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

SECRET_PATTERNS = {
    "Google API キー": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "OpenAI 形式のキー": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "GitHub トークン": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
    "Slack トークン": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "AWS アクセスキー ID": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "秘密鍵": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}"),
}
GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
COMMIT_SHORT_WITH_VALUE = set("mFCctS")  # この文字の後ろは値（-nm "msg" の m 以降は走査しない）
GH_COMMENT_COMMANDS = {("pr", "comment"), ("pr", "review"), ("issue", "comment")}
SEPARATORS = re.compile(r"&&|\|\||;|\||\n")

Decision = tuple[str, str]  # ("deny" | "ask", 理由)


def segments(command: str) -> list[list[str]]:
    out: list[list[str]] = []
    for part in SEPARATORS.split(command):
        try:
            tokens = shlex.split(part, posix=True)
        except ValueError:
            tokens = part.split()
        while tokens and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tokens[0]) or tokens[0] in {"command", "env", "sudo"}):
            tokens = tokens[1:]
        if tokens:
            out.append(tokens)
    return out


def git_subcommand(tokens: list[str]) -> tuple[str | None, list[str]]:
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in GIT_GLOBAL_WITH_VALUE else 1
    return (tokens[i], tokens[i + 1 :]) if i < len(tokens) else (None, [])


def git_directory(tokens: list[str], cwd: str) -> str:
    """git を動かすフォルダー（-C は、書いた順に重なる）。"""
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] == "-C" and i + 1 < len(tokens):
            cwd = os.path.join(cwd, os.path.expanduser(tokens[i + 1]))
        i += 2 if tokens[i] in GIT_GLOBAL_WITH_VALUE else 1
    return cwd


def has_no_verify(args: list[str], *, short_n: bool) -> bool:
    for arg in args:
        if arg == "--":
            break
        if arg.startswith("--"):
            if arg.startswith("--no-v") and "--no-verify".startswith(arg.split("=")[0]):
                return True
        elif short_n and arg.startswith("-") and len(arg) > 1:
            for char in arg[1:]:
                if char in COMMIT_SHORT_WITH_VALUE:
                    break
                if char == "n":
                    return True
    return False


def secrets_in(text: str) -> list[str]:
    return [name for name, pattern in SECRET_PATTERNS.items() if pattern.search(text)]


def scan_diff(diff: str) -> list[str]:
    """追加行の秘密。『パターン名 ファイル:行』の一覧（値は含めない）。"""
    found: list[str] = []
    path, line = "?", 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[4:].removeprefix("b/")
        elif raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            line = int(match.group(1)) - 1 if match else 0
        elif raw.startswith("+"):
            line += 1
            found += [f"{name} {path}:{line}" for name in secrets_in(raw[1:])]
        elif not raw.startswith("-"):
            line += 1
    return found


COMMIT_ANCHOR = re.compile(r"\bgit\b[^\n;&|]*?\bcommit\b")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[ \t]*\n(?P<body>.*)", re.DOTALL)
CHECKER = Path(__file__).resolve().parents[2] / "scripts" / "check_commit_messages.py"


def first_line(text: str) -> str | None:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


def commit_subject(command: str) -> str | None:
    """git commit の件名。-m の最初の値、または標準入力のヒアドキュメントの最初の行。取れなければ None。"""
    anchor = COMMIT_ANCHOR.search(command)
    if not anchor:
        return None
    rest = command[anchor.end() :]
    heredoc = HEREDOC.search(rest)
    if heredoc and re.search(r"(^|\s)(-F|--file)(\s|=)", rest[: heredoc.start()]):
        return first_line(heredoc.group("body"))
    try:
        tokens = shlex.split(rest, posix=True)
    except ValueError:
        return None
    value: str | None = None
    for i, token in enumerate(tokens):
        if token in {"&&", "||", ";", "|"}:
            break
        if token.startswith("--message="):
            value = token.split("=", 1)[1]
        elif token == "--message" or re.fullmatch(r"-[a-zA-Z]*m", token):
            value = tokens[i + 1] if i + 1 < len(tokens) else None
        else:
            continue
        break
    if value is None:
        return None
    inner = HEREDOC.search(value)  # -m "$(cat <<'EOF' ... EOF)"
    return first_line(inner.group("body")) if inner else first_line(value)


def subject_problems(command: str) -> list[str]:
    """件名の違反。検査のスクリプトが読めない・件名が取れないときは空（判断しない）。"""
    subject = commit_subject(command)
    if subject is None or not CHECKER.is_file():
        return []
    try:
        spec = importlib.util.spec_from_file_location("check_commit_messages", CHECKER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return [f"「{subject}」: {problem}" for problem in module.check_subject(subject)]
    except Exception:  # noqa: BLE001 - 検査の失敗でコミットを止めない（ガードは補助）
        return []


def git_diff(cwd: str, *args: str) -> str:
    try:
        return subprocess.run(
            ["git", "diff", "-U0", "--no-color", *args], cwd=cwd, capture_output=True, text=True, timeout=20, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def check_segment(tokens: list[str], cwd: str, diff_for: Callable[..., str]) -> Decision | None:
    program = os.path.basename(tokens[0])
    if program == "git":
        sub, args = git_subcommand(tokens)
        if sub == "commit":
            if has_no_verify(args, short_n=True):
                return "deny", "git commit の --no-verify（-n）は使いません。フックが落ちた原因を直してください"
            cwd = git_directory(tokens, cwd)
            if not os.path.isdir(cwd):
                return "deny", "コミットするフォルダーが分からないので、差分の秘密を検査できません。cd と git -C には、変数や - でなく、そのままのパスを書いてください"
            hits = scan_diff(diff_for(cwd, "--staged"))
            if any(a in {"-a", "--all"} or (a.startswith("-") and not a.startswith("--") and "a" in a.split("m")[0]) for a in args):
                hits += scan_diff(diff_for(cwd))
            if hits:
                return "deny", "ステージ済みの差分に秘密のパターンがあります: " + "; ".join(sorted(set(hits))[:5])
        elif sub == "push" and has_no_verify(args, short_n=False):
            return "deny", "git push の --no-verify は使いません"
    elif program == "gh" and len(tokens) >= 3:
        pair = (tokens[1], tokens[2])
        writes_api = tokens[1] == "api" and any(
            t in {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"} for t in tokens[2:]
        ) and any(w in " ".join(tokens) for w in ("comments", "reviews"))
        if pair in GH_COMMENT_COMMANDS or writes_api:
            return "ask", f"{' '.join(tokens[:3])}: コメント・レビューの投稿は外部に公開されます。本文を確かめてから承認してください"
    return None


def decide(command: str, cwd: str = ".", diff_for: Callable[..., str] = git_diff) -> Decision | None:
    leaked = secrets_in(command)
    parts = segments(command)
    decision: Decision | None = None
    staged_here = False  # このコマンドの中で、先に git add している
    has_commit = False
    for tokens in parts:
        if tokens[0] == "cd":
            cwd = os.path.join(cwd, os.path.expanduser(tokens[1] if len(tokens) > 1 else "~"))
        found = check_segment(tokens, cwd, diff_for)
        if found and (decision is None or found[0] == "deny"):
            decision = found
        program = os.path.basename(tokens[0])
        subcommand = git_subcommand(tokens)[0] if program == "git" else None
        is_commit = subcommand == "commit"
        staged_here = staged_here or subcommand in {"add", "stage"}
        has_commit = has_commit or is_commit
        is_comment = program == "gh" and tuple(tokens[1:3]) in GH_COMMENT_COMMANDS
        if leaked and (is_commit or is_comment):
            return "deny", "コマンドの本文に秘密のパターンがあります: " + ", ".join(leaked)
        if is_commit and staged_here and not (decision and decision[0] == "deny"):
            decision = "deny", "git add と git commit は、別のコマンドに分けてください（1 つに並べると、ステージする内容の秘密を検査できません）"
    if has_commit and not (decision and decision[0] == "deny"):
        problems = subject_problems(command)
        if problems:
            return "deny", "コミットの件名が規約に合いません（scripts/check_commit_messages.py）: " + "; ".join(problems)
    return decision


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    command = (event.get("tool_input") or {}).get("command") or ""
    if event.get("tool_name") != "Bash" or not command:
        return 0
    result = decide(command, event.get("cwd") or ".")
    if result:
        decision, reason = result
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": decision,
                        "permissionDecisionReason": f"guard-git-write: {reason}",
                    }
                },
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
