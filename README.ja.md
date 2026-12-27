# ドキュナビ（DocuNavi）

[![CI](https://github.com/Starlight-Tree/DocuNavi/actions/workflows/ci.yml/badge.svg)](https://github.com/Starlight-Tree/DocuNavi/actions/workflows/ci.yml)

[English](README.md) | 日本語

資料（PDF）を根拠に答える RAG チャットボットです（FastAPI、LangGraph、Gemini、Postgres + pgvector、Cloudflare Workers 上の Next.js）。回答の下の「N 件のソース」から、根拠の資料が開きます。
題材の資料（`storage/pdf/`）は架空のものです。

| 出典つきのチャット | 資料の一覧と絞り込み |
|---|---|
| <a href="docs/images/chat.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/chat-dark.png"><img alt="チャット画面。回答と、根拠の資料を開く「N 件のソース」ボタン" src="docs/images/chat.png"></picture></a> | <a href="docs/images/documents.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/documents-dark.png"><img alt="資料の一覧。検索・絞り込み・並び替えとページ送り" src="docs/images/documents.png"></picture></a> |

## 特徴

- **出典つきの回答。** 回答の下の「N 件のソース」から、根拠の資料とページを開けます。回答に使う資料を選べます。
- **測定した検索。** レイアウトを考慮したチャンク分割、ハイブリッド検索（BM25 + pgvector）、リランク、GraphRAG。構成ごとの効果は `evals/` で測っています（[docs/search-design.md](docs/search-design.md)）。
- **ガードレール。** 入力と回答を検査し、ストリーミング中の漏洩も止めます。ルールベースで、プロンプトインジェクションを完全には防ぎません（[docs/guardrails.md](docs/guardrails.md)）。
- **LLM の不安定さへの対処。** ヘッジ（遅いときに同じ要求を重ねて送る）、別モデルへのフォールバック、無料枠が尽きたときの有料キーへの切り替え（[docs/configuration.md](docs/configuration.md)）。
- **ロール別のアクセス制御とログイン。** 見える資料グループはロールで決まり、権限はサーバーが決めます。Better Auth（Google）の JWT を検証します。

## 開発方針

**AI 駆動開発です。AI への規則、ADR、テスト、評価で進め方を縛っています。**

- **AI への規則:** [CLAUDE.md](CLAUDE.md) に、承認が要る操作（プッシュ・デプロイ・クラウドへの書き込み）を書き、`.claude/hooks/` のフックが危ないコマンドを止めます。
- **設計の判断:** 重要な決定とその理由を、ADR に残します（[docs/decisions/](docs/decisions/README.md)）。
- **検証:** キーなしのモックで動くテスト（[docs/testing.md](docs/testing.md)）と、検索の構成ごとの評価（[evals/README.md](evals/README.md)）。

## クイックスタート

取り込んだ資料を Postgres（pgvector）で検索し、Gemini で回答します。環境変数 `DB_BACKEND=pg`、`DATABASE_URL`、`GEMINI_API_KEY` を読みます。設定の詳細は [docs/development.md](docs/development.md)、[docs/configuration.md](docs/configuration.md)。

```bash
# API（http://localhost:8000）
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# 画面（別のターミナル。http://localhost:3000）
cd frontend && npm ci
cp .env.example .env.local   # 初回だけ
npm run dev
```

## 仕組み

```mermaid
flowchart LR
    Q["質問"] --> I["入力ガード"]
    I --> AG["エージェント<br/>（ツール<br/>呼び出しの<br/>ループ）"]
    AG -->|"検索"| S["資料<br/>（BM25 + pgvector、<br/>リランク）"]
    S -->|"見つけた箇所"| AG
    AG --> O["出力ガード"]
    O --> R["出典つきの<br/>回答"]
```

質問は、入力ガード → エージェント（資料を検索するツール呼び出しのループ）→ 出力ガードの順に LangGraph で処理します。回答の下のボタンから、出典の資料とページを開けます。検索の設計と測り方は [docs/search-design.md](docs/search-design.md)。

## アーキテクチャ

### 本番（Prisma Postgres）

```mermaid
flowchart LR
    B[ブラウザー] --> W["Cloudflare Worker<br/>docunavi (Next.js)"]
    B -->|"/chat/stream (SSE)"| R["Go の SSE 中継<br/>Cloud Run"]
    B -->|"/chat ほか"| A
    R --> A["FastAPI + LangGraph<br/>Cloud Run"]
    B -->|ログイン| AU["Cloudflare Worker<br/>docunavi-api (Better Auth)"]
    A --> G[Gemini]
    A --> DB[("Postgres + pgvector<br/>Prisma Postgres")]
    AU --> DB
    R2[("Cloudflare R2<br/>PDF・<br/>バックアップ")] -.取り込み.-> DB
```

詳細は [docs/architecture.md](docs/architecture.md)。選んだ理由（学習のために入れた Go の中継を含む）は [docs/decisions/](docs/decisions/README.md)。

### 検証環境（AlloyDB Express）

`docunavi-gcp-*` は、テストと検証のための別スタックです。PostgreSQL 互換の AlloyDB Express と、本番とは異なる認証サービス・接続構成（Private Service Connect、SSE の中継なし）で、アプリが動くことを確かめます。本番（Prisma Postgres）とは独立していて、ダミーデータだけを使います。データの継続的な同期も、自動のフェイルオーバーもありません。この構成を本番に採用するかは未決定です。詳細と制限は [docs/architecture.md](docs/architecture.md#検証環境alloydb-express)。

```mermaid
flowchart LR
    B[ブラウザー] --> W["Cloudflare Worker<br/>docunavi-gcp-web"]
    W -->|"/api/auth/*"| AU["Cloud Run<br/>docunavi-gcp-auth"]
    B -->|"/chat, /chat/stream"| A["Cloud Run<br/>docunavi-gcp<br/>FastAPI + LangGraph"]
    A --> G[Gemini]
    A -->|PSC| DB[("AlloyDB Express")]
    AU -->|PSC| DB
```

チャット（SSE を含む）は、ブラウザーから API へ直接つなぎます（Go の中継は通しません）。

## ドキュメント

文書は日本語です。

### まず読む

| 文書 | 内容 |
|---|---|
| [docs/README.md](docs/README.md) | 全文書の索引 |
| [docs/features.md](docs/features.md) | 機能一覧（条件・制限つき） |

### 設計

| 文書 | 内容 |
|---|---|
| [docs/architecture.md](docs/architecture.md) | 処理の流れとディレクトリ構成 |
| [docs/configuration.md](docs/configuration.md) | 環境変数、LLM の遅延・失敗への対処 |
| [docs/api.md](docs/api.md) | API の仕様 |
| [docs/decisions/](docs/decisions/README.md) | 重要な決定と、その理由 |
| [CLAUDE.md](CLAUDE.md) | AI コーディングエージェント向けの規則 |

### 検証・記録

| 文書 | 内容 |
|---|---|
| [docs/testing.md](docs/testing.md) | テストの実行方法、主要シナリオ、未検証事項 |
| [evals/README.md](evals/README.md) | 評価の手順と結果 |

## このリポジトリについて

ポートフォリオとして公開している個人開発で、ガードレール、LLM の失敗への対処、ロール別の資料アクセス、測定した検索品質といった、本番運用の課題を試すために作りました。秘密情報と本番の資格情報は含みません。デプロイの仕組みを示すため、設定ファイルと運用の記録（`docs/deploy.md`）は含めています。パターンによる秘密の検査は、完全な保証ではありません。

## ライセンス

[MIT](LICENSE)
