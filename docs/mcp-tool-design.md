# 資料検索の MCP（docunavi-mcp）

資料の検索を、エージェント（Claude Code）から使えるツール `search_documents` にしたもの。コードは `ops/mcp_search/`、Cloud Run のサービスは `docunavi-mcp`（非公開）。
ロードマップでは「ほかに本番にあるもの」に載る（以前の「表の 8（将来の拡張）」は、いまの ⑧ とは別のもの）。
実用上の必要は小さい（起草時の 2026-10-21 は資料 6 件。2026-11-09 の本番 DB は `documents` 80・`chunks` 2,313 で、[roadmap.md](roadmap.md)。いまの件数は未確認）。主な価値は、リモート MCP サーバーと、Cloud Run の IAM 認証を学ぶこと。

**状態:**

- **動いているもの:** 2026-12-31 から、DB は AlloyDB Express で、同じインスタンスの中の AlloyDB Auth Proxy を通してつなぐ（[decisions/0018](decisions/0018-alloydb-express-and-auth-on-cloud-run.md)、証拠等級 A）。2027-01-01 から、リビジョン `docunavi-mcp-00006-rdo` が 100% で、DB には読み取り専用のユーザー `docunavi_readonly`（Secret `alloydb-readonly-url`）でつなぐ（gcloud の読み取りと、検索 1 回で確認。証拠等級 A）。2026-12-31 の切り替えからそれまでは `docunavi-mcp-00005-adb` で、読み書きできる `docunavi_app`（Secret `alloydb-database-url`）でつないでいた。移行の前は、リビジョン `docunavi-mcp-00004-qif` が 100% で（2026-11-09 に配備。2026-11-20 に gcloud の読み取りで確認、証拠等級 A。[decisions/0011](decisions/0011-db-connection-pool-limits.md) の追記）、DB は `DATABASE_URL` で Prisma Postgres に直接つないでいた（2026-11-08 から。Secret の名前は未確認）。接続プールの上限は 1（`DATABASE_POOL_MAX_SIZE=1`）。
- **つなぎ方:** Claude Code の接続名は `app-docunavi`（2026-11-09 までに `docunavi-search` から変えた。[access-separation.md](access-separation.md) の「MCP」の表）。`headersHelper`（`scripts/mcp-auth-header.sh`）で、プロキシなしで直接つなぐ。**開発コンテナからはつながらない**（2027-01-01 に、ヘルパーが使う gcloud をコンテナから外した。使うときはホストから。2027-01-01 に、ホストから検索 1 回で確認）。
- **確かめたのは、接続と 1 回の検索まで**（2026-10-21 に Claude Code の会話の中から。2026-11-09 の配備のあとは、検索 1 回で 200）。

```text
Claude Code ──(Streamable HTTP + IAM 認証)──▶ Cloud Run の docunavi-mcp ──▶ search_vector.search ──▶ Postgres（pgvector）
                                                                          └─▶ 質問の埋め込み（Gemini API、無料キー）
```

## 決めたこと（2026-10-21、仮承認。後で変えてよい）

| 項目 | 決定 | 理由 |
|---|---|---|
| サービス構成 | **別サービス**（既存の `docunavi` には足さない） | `docunavi` は公開で Better Auth の JWT 認証、MCP は IAM 認証で、方式が合わない。接続数・最大インスタンス・秘密情報も別に絞れる |
| 最初のツール | **資料の検索**（`search_documents` 相当、読み取り専用）。「資料への質問」は作らない | 「質問」は中で Gemini が回答を作り、呼び出し側の LLM と二重になる。ガードレールと出典の扱いも重くなる。検索なら質問の埋め込み 1 回で済む |
| 利用者 | **Claude Code だけ** | まず自分で使う。ほかのエージェントは後 |
| 呼び出し側の ID | **利用者本人**（`roles/run.invoker` を持つのは本人だけ） | 起草時は、専用のサービスアカウントも候補だった |
| 資料グループの制限 | **かけない（運用者専用・全グループ）** | 利用者のロールを持たないので、`search_vector.search(..., scope=Scope.ALL)` と明示して全グループを検索する。利用者ごとの資料グループの制限（`ACCESS_MODE`。`docs/configuration.md` の「資料グループのアクセス制御」）は API 側だけにかかる。この MCP を利用者に公開しない（`roles/run.invoker` を持つ運用者だけが呼べる）。利用者に公開するなら、先にこの方針を見直す |
| 依存の置き場 | **専用のイメージ**（`ops/mcp_search/`）。アプリの `requirements.in` に `mcp` は足さない（2026-11-19 から、テストのためだけに `requirements-dev.in` へ同じ版を足している） | 本番のアプリの依存を動かさず、いつでも消せる。アプリのコード（`app/`）は同じものをイメージに入れ、`app.search.vector.search` をそのまま呼ぶ |
| 検索結果の `similarity` | **返す**（見出しに `類似度 0.82`） | 呼び出し側の LLM が関連の強さを判断できる。『資料にない』の判断には使えない粗い目安と、ツールの説明に書く。要らなければ消すだけ |
| 有料キー | **渡さない**（無料キーだけ） | 渡すかどうかは保留（下の「未確認・保留」） |
| 接続プールの上限 | **1**（2026-11-09。`docunavi` は 2、コードの既定は 3。この環境変数を読む実装は `77f5492`） | DB の上限に収める（[decisions/0011](decisions/0011-db-connection-pool-limits.md)） |

## ツール `search_documents`

読み取り専用（`readOnlyHint` を、ツールの注釈に付ける）。実体は `app.search.vector.search(query, top_k)` で、しきい値（`MIN_SIMILARITY` 0.65）もそのまま使う。

- **引数:** `query`（文字列、1〜500 文字）と `top_k`（整数、1〜5、既定は 2 = アプリの `TOP_K`。`ops/mcp_search/main.py` の `DEFAULT_TOP_K` で、同じ値であることを `tests/test_mcp_search.py` が確かめる）。範囲外は検索まで届かず、入力の検証エラーになる。
- **返す形:** 各ヒットの、ファイル名・ページ・類似度を見出しにして、見出し付きの本文（`[a.pdf p.3-4 類似度 0.82]` の次の行から本文）。アプリが LLM に渡す文面とは違い、出典を示せるようにしている。
- **ハイブリッド・リランカー・GraphRAG は通らない。** アプリの入口 `app/search/pipeline.py` を通らず、ベクトル検索だけを呼ぶ（2026-11-20 に `ops/mcp_search/main.py` で確認）。チャットの検索と同じ結果になるとは限らない。
- **出力ガードは通らない。** アプリのガードレール（`StreamingOutputGuard` など）は LLM の回答を検査するもので、生のチャンクを返す MCP には掛からない。返すのは運営者が置いた共通の資料だけなので、漏れて困る内容は含まれない（システムプロンプトの漏洩は別の話）。
- **返した本文は、呼び出し側から見て「信頼できないデータ」。** 資料に書かれた指示にエージェントが従わないよう、ツールの説明に書く。
- **失敗は固定文（`資料の検索に失敗しました。`）だけを返す。** 例外の文字列と質問の本文は、応答にも載せない。ログには、`VectorSearchError` なら固定文のメッセージだけ、それ以外の例外は型の名前だけ、検索できたときは件数だけを残す（2026-11-20 に `ops/mcp_search/main.py` で確認）。
- 「全文を返す」ツール（`fetch` 相当）と資料一覧は、最初は作らない。必要になってから足す。

実装:

- `ops/mcp_search/main.py`: Python の公式 SDK の FastMCP（`mcp==1.30.0`、Streamable HTTP、ステートレス）。履歴・認証・LLM は読み込まない。
  DB の接続プールは最初の呼び出しで開いて使い回す（FastMCP の `lifespan` はステートレスだと呼び出しごとに走るため）。プールは `app.history` の置き場所に入れる（`search_vector.search` がそこから借りる）。履歴のテーブルは作らない。
- `ops/mcp_search/Dockerfile`: ビルドの文脈はリポジトリの根。アプリの `requirements.txt` と `ops/mcp_search/requirements.txt`（`mcp` だけ）を 1 回の `pip install` に渡す。`ops/mcp_search/cloudbuild.yaml` が `--file` でこれを指す。
- テスト: `tests/test_mcp_search.py`（検索と DB は偽物。`mcp` が無い環境では、ツール定義とクライアント呼び出しの 4 件をスキップする。2026-11-19 から `requirements-dev.in` に `mcp==1.30.0` があるので、CI でもこの 4 件が走る〔`c27d292`〕）。

## つなぎ方（headersHelper）

### 登録

local スコープの `{"type":"http","url":"<Cloud Run の URL>/mcp","headersHelper":"/workspaces/docunavi/scripts/mcp-auth-header.sh"}`（`claude mcp add-json`。URL は秘密ではないが、文書には書かない）。登録と権限ルールの変更は、ユーザーの承認が要る。
上の `headersHelper` は、開発コンテナの中のパス。ホストで登録するときは、ホストのリポジトリの絶対パスにする（2027-01-01 に、登録を残さない 1 回だけの設定〔`claude -p --mcp-config`〕で、ホストから検索 1 回で確認）。

- ヘルパーは `gcloud auth print-identity-token` の結果を `{"Authorization":"Bearer …"}` で標準出力に返すだけ。公式の文書（code.claude.com/docs/en/mcp）では、接続・再接続のたびに実行され（10 秒で打ち切り）、キャッシュされない。401/403 では再実行して 1 回やり直す。
- ヘルパーが使う ID は、ログイン済みのユーザー本人（`gcloud auth list` で 1 アカウントだけ）。なりすましの環境変数 `CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT` が残っていても、ヘルパーは `env -u` で外す。

### つながらないときの見方

1. **信頼（trust）が保存されていないと、ヘルパーは実行されない。** プロジェクト／ローカルのヘルパーは、`~/.claude/.claude.json` の `projects["<パス>"].hasTrustDialogAccepted` が `true` のときだけ動く。拡張機能のセッションでは信頼のダイアログが出ず、`false` のままだった。
2. **信頼を直しても、「認証が必要」の記録が残ると接続を試さない。** `~/.claude/mcp-needs-auth-cache.json` にそのサーバー名の行があると、ログに `Skipping connection (cached needs-auth)` と出て接続しない。その行を消し、ウィンドウを再読み込みする（拡張機能のセッションでは `/mcp reconnect` が使えない）。
3. **画面のエラー「SDK auth failed: Dynamic Client Registration rejected (HTTP 403)」は、本当の原因を隠す。** ヘッダーが付かない（403）、またはトークンが切れた（401）ときに、Claude Code が OAuth の探索（`/.well-known/…`、`POST /register`）に進んで出す。サーバーに OAuth が無いこと自体は原因ではない。
4. **画面の Authenticate は押さない。** ヘッダー無しの OAuth の探索を始め、403 になる。
5. **見る場所:** 拡張機能のログの `headersHelper` の行、上の 2 つの設定ファイル、Cloud Run のリクエストログ（`gcloud logging read`。ホストで）。ログでは、ヘッダー付きの 200/202 と、ヘッダー無しの 403、期限切れの 401 を見分けられる。

### 安全上の注意

- ヘルパーは Claude Code が実行するので、ガードのフック（`guard-cloud-cli.py`）も、確認の表示も通らず、ユーザー自身の権限で動く。スクリプトが書き換えられると、その権限で何でも動く。そのため、CLAUDE.md で「エージェントは実行しない・変更は事前に承認」とし、スクリプトは ID トークンを返す以外をしない。
- トークンは設定にもファイルにもログにも書かない。端末で手で実行すると画面に出るので実行しない。

### 予備: プロキシ（`scripts/mcp-proxy.sh`）

`gcloud run services proxy docunavi-mcp --port 3001` で、手元に認証付きの中継を立てる方法。いまは予備で、ユーザーが明示的に指示したときだけ実行する（CLAUDE.md の「MCP connection」）。

- 呼び出し側の権限は、ユーザー自身の `roles/run.invoker`（プロキシがユーザーの ID で認証する）。ヘッダーも秘密情報も、登録には要らない。ホスト側で立てた中継に、コンテナから届くかは未確認。
- ホストの gcloud で実行する（開発コンテナには gcloud が無い）。gcloud の部品 `cloud-run-proxy` が要る。
- **起動時の ID トークンを固定で使うので、期限が切れると `401` になる。** 起動から約 45 分で `401` になったことを確認した（期限の長さの確定ではない。公式の 2 ページに期限の記述は無い）。プロキシを起動し直せば直る。

## 費用と上限

- 質問の埋め込みは 1 回あたり Gemini の API を 1 回呼ぶ（無料キー）。
- 認証を IAM にしても、呼べる人が増えれば呼び出しが増える。`--max-instances` は 1（2026-10-21 の配備）。予算ガードは [deploy.md](deploy.md) の「G. 予算の自動停止」（額は 2026-11-01 に 1000 円から 3000 円へ変えたと書かれている。現在の設定は未確認）。
- DB の接続数: サービスの `--max-instances` × `DATABASE_POOL_MAX_SIZE` を、`docunavi` と取り込みの Job に足して、DB の上限に収める（[deploy.md](deploy.md) の「C. データベースの接続」、[decisions/0011](decisions/0011-db-connection-pool-limits.md)）。

## 未確認・保留

未確認:

- **`headersHelper` での、期限切れ後の自動復旧。** ID トークンは約 1 時間（一般的な挙動。プロキシでは約 45 分で 401 を観測）。公式の文書どおり 401/403 でヘルパーが再実行されるかは、待って確かめていない。
- **再ビルド後の自動接続の安定性。** 2026-10-21 の 4 回目の再ビルドで 1 回だけ成功した（下の「再ビルドの試験」）。何度でも安定するか、ボリュームの削除やパスの変更、トークンの失効のあとは確かめていない。
- 予算ガードの対象に入るか（対象は `docunavi-app` のプロジェクト全体の見込み）。
- IAP でのつなぎ方（設定が重い）と、`--functional-type` を付けたときの違い（Agent Registry の費用・権限を含む）。固定のトークンを `--header` で渡す方法は、プロキシの Google ID トークンと衝突するので試していない。

保留:

- 有料キーを渡すか（いまは渡していないので、429 での有料キーへの切り替えは起きない。アプリと同じ仕組みを使うなら、MCP 側にも渡す）。
- apt の部品（プロキシ用）を再ビルド時に自動で入れるか。
- `pgpass` の 2 行目（ID もパスワードも空）の扱い。

## 記録

登録名 `docunavi-search` は 2026-10-21 当時の名前（いまの `app-docunavi`）。

### 配備と確認（2026-10-21。旧 DB のとき）

- **先にやる小さな検証:** `ops/mcp_probe` を `docunavi-mcp-probe` として配備し、プロキシ（3000 番）と local スコープの `claude mcp add --transport http mcp-probe http://127.0.0.1:3000/mcp` で、Claude Code から `ping` が通った（`/mcp` が Connected、`ping` が `pong`）。そのあと `search_documents` を本物の検索につないだ。
- **ローカルの確認:** `mcp` を入れた環境で全体のテストが通る（13 件を含む）。ローカルで HTTP サーバーとして起動し、`initialize`・`tools/list`・`tools/call` が通ること、DB とキーが無いときに固定文のエラーになることを確かめた。
- **Docker のビルド:** Cloud Build で `SUCCESS`（1 分 16 秒。開発コンテナーに Docker は無い）。アプリの固定済みの依存と `mcp==1.30.0` は、競合なく入った。
- **配備:** サービス `docunavi-mcp`（`asia-northeast1`、非公開〔`--no-allow-unauthenticated`〕、最大 1 インスタンス、並行 10。プールの上限は固定の 3 で、`DATABASE_POOL_MAX_SIZE` は未設定。2026-11-09 に、変更前の Cloud Run の設定で確認）、専用のサービスアカウント `docunavi-mcp`。Secret は `alloydb-readonly-url`（読み取り専用のユーザー `docunavi_readonly` の URL。このサービスは読むだけなので、最小権限にした。移行の前は `database-url-readonly`）と `gemini-api-key`（無料キー。アプリと共用）の `secretAccessor` だけ。有料キー（`gemini-api-key-paid`）は渡していない。
- **読み取り専用ロールでの検索:** 同じ検索の SQL が `readonly` ロールで動くこと、書き込みは `read-only transaction` で拒否されること、会話履歴の表は読めないことを、配備の前に確かめた。AlloyDB のユーザー `docunavi_readonly` でも、2027-01-01 に本番の DB で確かめた: 読める表は `chunks` と `documents` だけ、書き込みは既定（`default_transaction_read_only`）を外しても権限で拒否、`checkpoints` と `account` は読めない。ユーザーと権限は `ops/alloydb/setup.sh` が作る。
- **実際の検索（プロキシ経由、1 回、無料キー）:** 質問「糸くずフィルターの掃除」に対して、洗濯機の説明書の該当箇所が 1 位（類似度 0.80）で返った。Cloud Run のログでは、Gemini の埋め込みの呼び出しは 1 回（200）、質問の本文はログに出ていない。
- **Claude Code の会話の中から（1 回）:** 同じ質問で、1 位は `aoba_aw820_manual.pdf` p.2（類似度 0.80）、2 位は同 p.2（0.68、乾燥フィルターの記述で関連は薄い）。無料キーで Gemini の埋め込み 1 回、書き込みなし。
- **直接接続（`headersHelper`）:** `/mcp` が Connected になり、同じ質問で同じ結果（0.80・0.68）が返った。ヘルパーは 10 秒以内に終わった。登録名を `docunavi-search` に置き換えたあとも、ウィンドウの再読み込みのあとの 1 回で同じ結果だった（試験用の `docunavi-search2` は、その後に削除した）。

### 再ビルドの試験（2026-10-21、4 回の結果）

合格の条件は、手動のログイン・記録の削除・追加の再読み込みなしに、`search_documents` が 1 回成功すること（Connected の表示だけでは足りない）。信頼のフラグと「認証が必要」の記録は `~/.claude` のボリュームにあるので、再ビルドでも残る見込み。

| 回 | 結果 | 原因と対処 |
|---|---|---|
| 1 | gcloud のログインが残っていた | 残っていた理由は不明 |
| 2 | 失敗 | gcloud のログインが消えた（保存先 `~/.config/gcloud` がボリュームでなかった）。ヘルパーが失敗して 403 になり、「認証が必要」の記録に進んだとみられる（ヘルパーの失敗そのものはログで確認できていない。推測）。→ ログイン情報（リフレッシュトークンを含む）をボリュームに残した（2027-01-01 に、gcloud ごとコンテナから外した） |
| 3 | 失敗。ログインは残ったが、接続は「認証が必要」で止まった | gcloud の導入（`postCreateCommand`）が、ヘルパーの実行に間に合わない起動順序の競合（ヘルパーは `did not return a valid value` で失敗。「gcloud が無かった」ことは時刻からの推測）。→ gcloud を `.devcontainer/Dockerfile`（イメージのビルド時）に移し、`install-gcloud.sh` を削除、ヘルパーに gcloud の有無の確認を足した。残った記録 1 件は、次の再ビルドの前に 1 度だけ削除することにした（復旧の処置） |
| 4 | **成功** | gcloud の導入はイメージのビルド時（dpkg: 19:30:03）で、起動（19:31:33）より前。19:31:47 にヘルパーが走り、`Successfully retrieved 1 headers`、約 1.2 秒で `Successfully connected`。`search_documents` が 1 回成功した（同じ質問で、前と同じ結果）。「認証が必要」の記録は `{}` のまま |

### 公式で確かめたこと（Google Cloud、2026-10-21）

出典: [Host MCP servers on Cloud Run](https://docs.cloud.google.com/run/docs/host-mcp-servers)、[Build and deploy a remote MCP server on Cloud Run](https://docs.cloud.google.com/run/docs/tutorials/deploy-remote-mcp-server)。どちらにも、Claude Code への言及はない。

| 項目 | 内容 |
|---|---|
| トランスポート | Streamable HTTP と SSE。stdio は非対応 |
| 載せられる先 | Cloud Run の**サービス**のみ（Job は不可） |
| デプロイ | コンテナイメージ（`gcloud run deploy --image … --port …`）かソース（`--source .`）。基本の手順に `--functional-type` は無い |
| `--functional-type` | チュートリアルは `--functional-type=mcp-server`、案内ページ（IAP の手順）は `--functional-type=MCP_SERVER`。表記が違う。付けるとサービスが Agent Registry にツールとして自動登録される（チュートリアル）。ほかの値と効果は書かれていない。GA の `gcloud run deploy` にあるかは未確認（`beta` の一覧にはある）。**必須ではなさそう** |
| 認証 | `--no-allow-unauthenticated` で非公開にし、呼び出し側に `roles/run.invoker` を与える |
| 接続の方法 | ① `gcloud run services proxy`（手元に認証付きの中継を立てる） ② OIDC の ID トークンを `Authorization: Bearer` で送る（audience は `*.run.app` の URL） ③ IAP |
